"""When an account's newest import ran, and what imports filed with no press.

The Reconcile page's Done lists what was answered since the first, and the
statements page lists the second with an Undo each (ruling **R-GH**).

**The subject is the narrowings**, because each is a way either could be true
of the wrong thing: the newest import rather than any, this account's rather
than another's, and what an import filed rather than what a person pressed.
"""

from datetime import datetime, timezone

from app.extensions import db
from app.services.statement_match import import_filed_acts
from app.services.statement_match._last_import import newest_import_at
from tests._empty import EMPTY_LIST
from tests._filed_lines import an_envelope, filed_by
from tests._statement_rows import a_bank_line, an_import


def _ran(day, hour=12):
    """Return *hour* o'clock UTC on *day* of August 2026."""
    return datetime(2026, 8, day, hour, 0, tzinfo=timezone.utc)


def _filed(seed_user, statement, envelope, *, merchant, sequence, by_rule):
    """Record one of *statement*'s lines as a purchase, by a rule or by a press.

    Args:
        seed_user: The seeded user bundle.
        statement: The import that recorded the line.
        envelope: The envelope it is put in.
        merchant: What the bank names the merchant.
        sequence: The ordinal completing the line's identity.
        by_rule: Whether a STANDING RULE did it as the import ran (**R-GT**).

    Returns:
        What was created, which says its match.
    """
    line = a_bank_line(
        seed_user, statement, amount="-57.96",
        posted_on=seed_user["bootstrap_period"].start_date,
        description=f"POINT OF SALE DEBIT L340 THING ({merchant})",
        merchant=merchant, sequence_in_group=sequence,
    )
    db.session.commit()
    created = filed_by(seed_user, line, envelope, by_rule=by_rule)
    db.session.commit()
    return created


class TestWhenTheNewestImportRan:
    """An account is imported into repeatedly, so *the newest* is an order first."""

    def test_the_later_instant_is_the_one_and_is_carried_whole(self, seed_user):
        """9 PM on Aug 30 here is Aug 31 in UTC, so a day alone would be the wrong one."""
        an_import(seed_user, created_at=_ran(31, hour=1))
        an_import(seed_user, created_at=_ran(24))
        db.session.commit()

        assert newest_import_at(seed_user["account"].id) == _ran(31, hour=1)

    def test_it_reads_no_other_accounts_import(self, seed_user, seed_second_user):
        """And an account nobody has imported into has none."""
        an_import(seed_user, created_at=_ran(24))
        db.session.commit()

        assert newest_import_at(seed_second_user["account"].id) is None


class TestWhatImportsFiledWithNoPress:
    """An act a person pressed is not what a rule did by itself (**R-GT**)."""

    def test_only_the_acts_an_import_performed_newest_first(self, seed_user):
        """One line filed on Aug 1, and on Aug 24 one filed and one pressed."""
        envelope = an_envelope(seed_user)
        older = an_import(seed_user, created_at=_ran(1))
        newer = an_import(seed_user, created_at=_ran(24))
        first = _filed(
            seed_user, older, envelope, merchant="Amazon", sequence=0, by_rule=True,
        )
        second = _filed(
            seed_user, newer, envelope, merchant="Lowe's", sequence=1, by_rule=True,
        )
        _filed(
            seed_user, newer, envelope, merchant="Walmart", sequence=2, by_rule=False,
        )

        owner_id, account_id = seed_user["user"].id, seed_user["account"].id
        assert [act.match_id for act in import_filed_acts(owner_id, account_id)] == [
            second.match_id, first.match_id,
        ]
        assert [act.match_id for act in import_filed_acts(owner_id, account_id, 1)] == [
            second.match_id,
        ]

    def test_another_owner_reads_none_of_them(self, seed_user, seed_second_user):
        """Narrowed by owner AND account, as every reader beside it is."""
        _filed(
            seed_user, an_import(seed_user), an_envelope(seed_user),
            merchant="Amazon", sequence=0, by_rule=True,
        )

        assert import_filed_acts(
            seed_second_user["user"].id, seed_user["account"].id,
        ) == EMPTY_LIST
