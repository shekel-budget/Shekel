"""The template's two flags, and a user's role and linked owner."""

import pytest
import sqlalchemy.exc

from app import ref_cache
from app.enums import RoleEnum
from app.extensions import db
from app.models.ref import TransactionType, UserRole
from app.models.transaction_template import TransactionTemplate
from app.models.user import User
from app.services.auth_service import hash_password
from tests._test_helpers import is_an_envelope, leftover_answer_for


class TestTemplateFlagsDefault:
    """Verify default values for the new template boolean columns."""

    def test_template_flags_default_false(self, app, seed_user):
        """New templates default to is_envelope=False and companion_visible=False.

        Both columns have server_default='false' and Python default=False,
        so templates created without explicit values must have both False.
        """
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            template = TransactionTemplate(
                user_id=seed_user["user"].id,
                newest_account_id=seed_user["account"].id,
                category_id=seed_user["categories"]["Rent"].id,
                transaction_type_id=expense_type.id,
                leftover_answer_id=leftover_answer_for(),
                name="Default Template",
            )
            db.session.add(template)
            db.session.commit()

            # Re-read from database to verify server_default took effect.
            db.session.expire(template)
            assert is_an_envelope(template) is False
            assert template.companion_visible is False

    def test_template_flags_explicit_true(self, app, seed_user):
        """Templates can be created with tracking and visibility flags set to True.

        Verifies the columns accept True values and persist them correctly.
        """
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            template = TransactionTemplate(
                user_id=seed_user["user"].id,
                newest_account_id=seed_user["account"].id,
                category_id=seed_user["categories"]["Rent"].id,
                transaction_type_id=expense_type.id,
                name="Tracking Template",
                leftover_answer_id=leftover_answer_for(is_envelope=True),
                companion_visible=True,
            )
            db.session.add(template)
            db.session.commit()

            db.session.expire(template)
            assert is_an_envelope(template) is True
            assert template.companion_visible is True


# ── User Role Tests ────────────────────────────────────────────────────


class TestUserRoleDefault:
    """Verify user role_id defaults and linked_owner_id behavior."""

    def test_user_role_default_owner(self, app, seed_user):
        """Users created without explicit role_id default to the owner role.

        The server_default='1' maps to the 'owner' row in ref.user_roles.
        The seed_user fixture creates a User without specifying role_id.
        """
        with app.app_context():
            # Re-query from database to pick up server_default.
            user = db.session.get(User, seed_user["user"].id)
            assert user.role_id == ref_cache.role_id(RoleEnum.OWNER)

    def test_user_linked_owner_nullable(self, app, seed_user):
        """Owner users have linked_owner_id=None by default.

        The linked_owner_id column is nullable and has no default, so
        regular owner users should have None.
        """
        with app.app_context():
            # Re-query from database to verify persisted value.
            user = db.session.get(User, seed_user["user"].id)
            assert user.linked_owner_id is None

    def test_companion_linked_to_owner(self, app, seed_companion, seed_user):
        """Companion users have linked_owner_id pointing to the owner.

        The seed_companion fixture creates a companion with role_id=2
        and linked_owner_id=seed_user.id.
        """
        with app.app_context():
            companion = seed_companion["user"]
            assert companion.role_id == ref_cache.role_id(RoleEnum.COMPANION)
            assert companion.linked_owner_id == seed_user["user"].id


class TestUserRoleForeignKey:
    """Verify the role_id FK constraint enforcement."""

    def test_user_role_fk_constraint(self, app):
        """Setting role_id to a nonexistent value raises IntegrityError.

        The FK from auth.users.role_id to ref.user_roles.id must reject
        invalid references.
        """
        with app.app_context():
            user = User(
                email="badrole@shekel.local",
                password_hash=hash_password("testpass"),
                display_name="Bad Role User",
                role_id=999,
            )
            db.session.add(user)
            with pytest.raises(sqlalchemy.exc.IntegrityError):
                db.session.flush()
            db.session.rollback()


# ── Ref Table and Cache Tests ──────────────────────────────────────────


class TestUserRoleRefTable:
    """Verify the user_roles ref table is properly seeded."""

    def test_user_role_ref_table_seeded(self, app):
        """The ref.user_roles table contains exactly 2 rows: owner and companion.

        These are seeded at app startup and must be present for
        ref_cache.role_id() to function.
        """
        with app.app_context():
            roles = db.session.query(UserRole).order_by(UserRole.id).all()
            assert len(roles) == 2
            assert roles[0].name == "owner"
            assert roles[0].id == 1
            assert roles[1].name == "companion"
            assert roles[1].id == 2

    def test_role_enum_cache_loaded(self, app):
        """ref_cache.role_id() returns integer IDs for both RoleEnum members.

        The cache is initialized during app setup.  Both OWNER and
        COMPANION must resolve to valid integer PKs from ref.user_roles.
        """
        with app.app_context():
            owner_id = ref_cache.role_id(RoleEnum.OWNER)
            companion_id = ref_cache.role_id(RoleEnum.COMPANION)
            assert isinstance(owner_id, int)
            assert isinstance(companion_id, int)
            assert owner_id != companion_id

    def test_user_role_relationship_joined(self, app, seed_user):
        """User.role relationship loads the UserRole via lazy='joined'.

        Verifies that user.role returns the correct UserRole object
        with the expected name attribute.
        """
        with app.app_context():
            # Re-query to get a fresh instance attached to the session.
            user = db.session.get(User, seed_user["user"].id)
            assert user.role is not None
            assert user.role.name == "owner"
