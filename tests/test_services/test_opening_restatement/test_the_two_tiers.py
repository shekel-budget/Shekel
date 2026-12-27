"""The service refuses exactly what the database constraint refuses."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app import ref_cache
from app.enums import AccountOpeningSourceEnum
from app.exceptions import ValidationError
from app.models.account_opening import AccountOpening
from app.services.cash_ledger import account_opening_fact, earliest_recorded_movement_day
from app.services.opening_service import BooksOpening, apply_opening_restatement
from tests._events import bought, paid, payment_of
from tests._test_helpers import (
    add_txn,
    create_settled_cash_transaction,
    refused_by_database_rule,
)

from ._helpers import (
    _ONE_DAY,
    _OPENED_ON_IN_SQL,
    _openings,
    _cash_account,
    _opening_count,
    _paid_and_deleted,
)


class TestTheTwoTiersAgree:
    """The service refuses EXACTLY what the database constraint refuses, of the days stored.

    It refuses one more: a day worked out for a transfer's side nobody gave one, which no
    column holds (step#7250, ``test_a_transfers_day_nobody_gave.py``).

    Graded rather than trusted, and the reason is the failure mode: a service
    predicate NARROWER than the trigger's lets a submission through the door
    and aborts it at COMMIT with a driver message no surface can render,
    while a WIDER one refuses acts the database would allow.  Both tiers read
    one SQL statement (``opening_infrastructure.RECORDED_DAYS_SQL``); these
    cases plant the rows they could most plausibly disagree about.
    """

    def test_a_deleted_bill_bounds_nothing(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """Its payment went with it, so there is no money for the opening to have inside.

        Both tiers counted the day it was paid until step#6236, while its row stayed
        with a settle day of its own, and refused these books over a bill no page shows.
        Since step#5217 the row is gone, and the month brought back is unpaid.
        """
        with app.app_context():
            account = _cash_account(seed_user, "SoftDeleted")
            paid_on = _paid_and_deleted(seed_user, seed_periods[1], account)
            db.session.commit()

            assert earliest_recorded_movement_day(account.id) is None
            apply_opening_restatement(
                account=account,
                opening=BooksOpening(paid_on, Decimal("1.00"), rewards=None),
            )
            # The database's own check runs here.
            db.session.commit()
            assert account_opening_fact(account.id).opened_on == paid_on

    def test_a_POSTED_PURCHASE_bounds_the_books_too(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """A purchase the bank has shown is money as a payment is (ruling **R-FM**).

        The purchase is dated EARLIER than the day its envelope closed, so the
        answer can only be the purchase's.
        """
        with app.app_context():
            account = _cash_account(seed_user, "PostedPurchase")
            opened_on = account_opening_fact(account.id).opened_on
            parent = add_txn(
                db.session, seed_user, seed_periods[1], "Envelope", "40.00",
                account=account, is_envelope=True,
            )
            purchase_day = opened_on + timedelta(days=2)
            bought(
                parent, Decimal("10.00"), purchase_day, bank_day=purchase_day,
                description="A posted purchase",
            )
            paid(parent, on=opened_on + timedelta(days=5))

            assert purchase_day < parent.closed_on
            assert earliest_recorded_movement_day(account.id) == purchase_day
            with pytest.raises(ValidationError, match=r"already records money"):
                apply_opening_restatement(
                    account=account,
                    opening=BooksOpening(purchase_day, Decimal("1.00"), rewards=None),
                )

    def test_the_DATABASE_refuses_a_posted_purchase_too(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The tier the case above does NOT reach.

        Adversarial review, 2026-08-31: it asserts
        ``earliest_recorded_movement_day`` and then that the service refuses
        -- and the service's refusal IS a call to that same function, so it
        asks the DATABASE nothing.

        It goes around the door on purpose -- a direct ``AccountOpening``
        INSERT -- because the point is what the deferred constraint trigger
        does when the service is not there to have refused first.  The refusal
        arrives at COMMIT, which is why the flush alone is not enough.
        """
        with app.app_context():
            account = _cash_account(seed_user, "DatabaseTier")
            purchase_day = account_opening_fact(account.id).opened_on + timedelta(days=2)
            bought(
                add_txn(
                    db.session, seed_user, seed_periods[1], "Envelope", "40.00",
                    account=account, is_envelope=True,
                ),
                Decimal("10.00"), purchase_day, bank_day=purchase_day,
            )
            db.session.commit()

            db.session.add(AccountOpening(
                account_id=account.id,
                opened_on=purchase_day,
                opening_equity=Decimal("1.00"),
                source_id=ref_cache.account_opening_source_id(
                    AccountOpeningSourceEnum.USER_DECLARED,
                ),
            ))
            with refused_by_database_rule(r"counted twice"):
                db.session.commit()
            db.session.rollback()

    def test_the_service_refuses_BEFORE_the_database_has_to(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The pairing's whole purpose: a sentence, not a COMMIT abort.

        ``ValidationError`` is a 400 a date box renders verbatim; the trigger's
        ``RAISE EXCEPTION`` arrives as a driver error at COMMIT, after the
        request has already decided it succeeded.  Asserting the TYPE is what
        distinguishes the two, and asserting the session is clean afterwards is
        what proves the refusal came first.
        """
        with app.app_context():
            account = _cash_account(seed_user, "ServiceFirst")
            txn = create_settled_cash_transaction(
                seed_user, seed_periods[1], Decimal("25.00"),
                account=account, name="A movement",
            )
            db.session.flush()
            db.session.commit()
            before = _opening_count(account)

            with pytest.raises(ValidationError, match=r"already records money"):
                apply_opening_restatement(
                    account=account,
                    opening=BooksOpening(
                        payment_of(txn).happened_on, Decimal("1.00"), rewards=None,
                    ),
                )

            # Nothing staged, so the transaction is still usable -- which it
            # would not be had the database raised.
            assert _opening_count(account) == before
            assert db.session.execute(
                sa.text(_OPENED_ON_IN_SQL), {"a": account.id},
            ).scalar() == account_opening_fact(account.id).opened_on

    def test_the_LATER_ROW_governs_even_when_its_instant_is_EARLIER(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The governing order is ``id``, and ``created_at`` would invert it.

        **The defect this pins is a silent no-op on the level every balance
        rests on** (adversarial review, 2026-08-31).  The order led on
        ``created_at`` until then, justified as "set by the database on INSERT
        and therefore monotone in recording order".  It is not:
        :class:`~app.models.mixins.CreatedAtMixin` defaults it to
        ``db.func.now()``, and PostgreSQL's ``now()`` is
        ``transaction_timestamp()`` -- the instant the transaction BEGAN.
        ``loan_anchor_service._governing_loan_anchor`` already said so about the
        loan twin; this table never carried it across.

        Two tabs produce it: B's transaction opens, A's opens later, A takes
        the owner's write lock first and commits, B then blocks, appends, and
        commits SECOND carrying the EARLIER instant.  Under ``created_at DESC``
        B's restatement sorts below the row it was meant to supersede -- the
        owner is told "Books restated" and nothing moves.

        **It is SIMULATED rather than raced**, because the two orders are
        indistinguishable on anything a single transaction writes: every row
        shares one ``now()`` there, so ``id`` carries the whole answer and a
        reverted build passes.  The instants are supplied explicitly, inverted
        against the ids, exactly as ``test_books_boundary``'s own
        ``_record_two_restatements`` does.
        """
        with app.app_context():
            account = _cash_account(seed_user, "InvertedInstants")
            source_id = account_opening_fact(account.id).source_id
            db.session.commit()

            # Two appends, ids ascending, instants DESCENDING: the second row
            # is the one the owner recorded last and the one that must govern.
            db.session.execute(sa.text("""
                INSERT INTO budget.account_openings
                       (account_id, opened_on, opening_equity, source_id,
                        created_at)
                VALUES (:a, :first_day, 111.00, :s, now() + interval '2 second'),
                       (:a, :second_day, 222.00, :s, now() + interval '1 second')
            """), {
                "a": account.id,
                "s": source_id,
                "first_day": date(2026, 1, 5),
                "second_day": date(2026, 1, 6),
            })
            db.session.commit()

            rows = _openings(account)
            newest = max(rows, key=lambda row: row.id)
            assert newest.opened_on == date(2026, 1, 6), (
                "the fixture did not write the rows in the order this case "
                "needs"
            )
            oldest_of_the_pair = min(
                (row for row in rows if row.opened_on in {
                    date(2026, 1, 5), date(2026, 1, 6),
                }),
                key=lambda row: row.id,
            )
            assert oldest_of_the_pair.opened_on == date(2026, 1, 5)

            # BOTH tiers must name the LATER-INSERTED row.  Under
            # ``created_at DESC`` both would name 2026-01-05 instead.
            assert account_opening_fact(account.id).opened_on == (
                date(2026, 1, 6)
            )
            assert db.session.execute(
                sa.text(_OPENED_ON_IN_SQL), {"a": account.id},
            ).scalar() == date(2026, 1, 6)

    def test_the_python_reader_and_the_SQL_function_name_one_row(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """After a restatement both tiers agree which row governs.

        The two order by ``(created_at DESC, id DESC)`` from one stated
        constant (``opening_infrastructure.GOVERNING_ORDER_SQL``); a
        restatement recorded in the same transaction as the row it supersedes
        shares its ``now()``, so only ``id`` can break the tie and the two
        implementations have to break it the same way.
        """
        with app.app_context():
            account = _cash_account(seed_user, "OneGoverningRow")
            standing = account_opening_fact(account.id)
            apply_opening_restatement(
                account=account,
                opening=BooksOpening(
                    standing.opened_on - _ONE_DAY, Decimal("77.00"),
                    rewards=None,
                ),
            )

            in_sql = db.session.execute(
                sa.text(_OPENED_ON_IN_SQL), {"a": account.id},
            ).scalar()
            assert in_sql == account_opening_fact(account.id).opened_on
            assert in_sql == standing.opened_on - _ONE_DAY
