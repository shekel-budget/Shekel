"""Two answers pressed one after the other record what one Apply of both did (step#7759).

**The example**: Lowe's, $30.00 the bank took two days into the paycheck and $45.00 five days
in, each answered *a new envelope called Home Improvement*.  One Apply put both in one envelope,
closed on the fifth day.  That memory lasts one request, so two presses would make two
envelopes, and one filled by two presses would say it closed before the bank took its second
purchase.  So the door asks the records: which envelope he has of that name, in this paycheck or
another, and what day the one a bank line made has come to.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.money_writer import HandEdit
from app.services.pay_calendar import no_period_refusal
from app.services.statement_match import NewEnvelope, PurchaseCreation
from tests._events import bought, events_of, match_on, reopened, unmatched
from tests._filed_lines import a_one_off_envelope, add_purchase
from tests._plans import day_of
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import a_later_period, an_entered_day

from ._helpers import _batch, _creation, _what_moved

NAME = "Home Improvement"
STORE = "Lowe's"


@pytest.fixture(name="statement")
def _statement(seed_user):
    """The import the lines came in."""
    return an_import(seed_user)


def _line(seed_user, statement, amount, days_in, ordinal=0):
    """One Lowe's line, posted *days_in* days into the paycheck."""
    return a_bank_line(
        seed_user, statement, amount=f"-{amount}", posted_on=day_of(seed_user, days_in),
        merchant=STORE, description=f"LOWES {amount}", sequence_in_group=ordinal,
    )


def _answer(seed_user, name=NAME):
    """*A new envelope called Home Improvement*, under Groceries."""
    return NewEnvelope(name=name, category_id=seed_user["categories"]["Groceries"].id)


def _press(seed_user, line, **where):
    """Record one line as its own press does, and commit it."""
    recorded = add_purchase(seed_user, PurchaseCreation(
        line_id=line.id, **(where or {"new_envelope": _answer(seed_user)}),
    ))
    db.session.commit()
    db.session.expire_all()
    return recorded


def _named(name=NAME):
    """The envelopes of one name, oldest first."""
    db.session.expire_all()
    return db.session.query(Transaction).filter_by(name=name).order_by(Transaction.id).all()


def _held_by(envelope):
    """What each purchase in *envelope* came to, smallest first."""
    return sorted(one.amount for one in events_of(envelope))


def _recorded():
    """The envelopes there are, how many they are in all, and every event."""
    return (
        [
            (one.pay_period_id, one.status_id, one.closed_on, _held_by(one))
            for one in _named()
        ],
        db.session.query(TransactionTemplate).filter_by(name=NAME).count(),
        _what_moved(),
    )


def _by_one_apply(seed_user, lines):
    """What one Apply of a new envelope for each of *lines* records, taken back again."""
    together = db.session.begin_nested()
    _batch(seed_user, creations=[
        _creation(line, new_envelope=_answer(seed_user)) for line in lines
    ])
    db.session.flush()
    recorded = _recorded()
    together.rollback()
    db.session.expire_all()
    return recorded


class TestOneEnvelope:
    """The second press goes in the envelope the first one made."""

    @pytest.mark.parametrize("days", [(2, 5), (5, 2), (2, 2)])
    def test_the_same_rows_the_same_money_and_the_same_day(self, seed_user, statement, days):
        """Whichever line is answered first: one envelope holding $75.00, closed on day max."""
        lines = [
            _line(seed_user, statement, "30.00", days[0]),
            _line(seed_user, statement, "45.00", days[1], ordinal=1),
        ]
        db.session.flush()
        one_apply = _by_one_apply(seed_user, lines)

        for line in lines:
            _press(seed_user, line)

        assert _recorded() == one_apply
        (envelope,) = _named()
        assert _held_by(envelope) == [Decimal("30.00"), Decimal("45.00")]
        assert envelope.closed_on == day_of(seed_user, max(days))

    def test_of_two_paychecks_it_is_one_envelope_in_each(self, seed_user, statement):
        """No rule names it.  $30.00 of this paycheck and $45.00 of a later one: each holds its
        own, and they are one Home Improvement, which *Another envelope* then lists once."""
        later = a_later_period(seed_user)
        lines = [
            _line(seed_user, statement, "30.00", 2),
            a_bank_line(
                seed_user, statement, amount="-45.00", posted_on=later.start_date, merchant=STORE,
            ),
        ]
        db.session.flush()
        one_apply = _by_one_apply(seed_user, lines)

        first, second = (_press(seed_user, line) for line in lines)

        assert _recorded() == one_apply
        assert (first.envelope_created, second.envelope_created) == (True, True)
        assert second.template_id == first.template_id
        assert [(one.pay_period_id, _held_by(one)) for one in _named()] == [
            (seed_user["bootstrap_period"].id, [Decimal("30.00")]),
            (later.id, [Decimal("45.00")]),
        ]

    @pytest.mark.parametrize("ruled, which", [(False, 1), (True, 0)])
    def test_of_several_alike_it_is_the_rules_else_the_newest(
        self, seed_user, statement, ruled, which,
    ):
        """He has made Home Improvement twice, both in this paycheck; the line is of a later one.

        *Another envelope* lists the same one.
        """
        made = [a_one_off_envelope(seed_user, name=NAME) for _ in range(2)]
        if ruled:
            a_rule(seed_user, STORE, template_id=made[0].template_id)
        later = a_later_period(seed_user)

        recorded = _press(seed_user, a_bank_line(
            seed_user, statement, amount="-45.00", posted_on=later.start_date, merchant=STORE,
        ))

        assert recorded.template_id == made[which].template_id
        assert db.session.get(Transaction, recorded.transaction_id).pay_period_id == later.id

    def test_one_of_another_category_in_another_paycheck_is_not_it(self, seed_user, statement):
        """Home Improvement under Rent is another envelope, so a new one is made."""
        his = a_one_off_envelope(
            seed_user, name=NAME, category=seed_user["categories"]["Rent"],
        )
        later = a_later_period(seed_user)

        recorded = _press(seed_user, a_bank_line(
            seed_user, statement, amount="-45.00", posted_on=later.start_date, merchant=STORE,
        ))

        assert recorded.template_id != his.template_id

    def test_a_line_made_before_his_first_paycheck_is_refused_as_ever(self, seed_user, statement):
        """Posted on that paycheck's first day and made three days before: no paycheck holds it,
        so neither an envelope he has nor a new one can be put in one."""
        a_one_off_envelope(seed_user, name=NAME)
        posted = day_of(seed_user, 0)
        made = posted - timedelta(days=3)

        with pytest.raises(ValidationError) as refused:
            _press(seed_user, a_bank_line(
                seed_user, statement, amount="-45.00", posted_on=posted, transaction_on=made,
                merchant=STORE,
            ))

        assert str(refused.value).startswith(no_period_refusal(made, "this purchase"))

    def test_one_he_made_at_the_grid_is_the_one(self, seed_user, statement):
        """He has an open Home Improvement in this paycheck: it goes in that, which stays open."""
        his = a_one_off_envelope(seed_user, name=NAME)

        recorded = _press(seed_user, _line(seed_user, statement, "30.00", 2))

        assert (recorded.transaction_id, recorded.envelope_created) == (his.id, False)
        assert [one.id for one in _named()] == [his.id]
        assert db.session.get(Transaction, his.id).closed_on is None

    def test_one_of_another_category_is_not_it(self, seed_user, statement):
        """The name alone is no answer: it would put the money under a category he did not pick."""
        his = a_one_off_envelope(
            seed_user, name=NAME, category=seed_user["categories"]["Rent"],
        )

        recorded = _press(seed_user, _line(seed_user, statement, "30.00", 2))

        assert recorded.envelope_created
        assert [one.id for one in _named()] == [his.id, recorded.transaction_id]

    def test_with_two_of_the_name_he_is_asked_to_pick(self, seed_user, statement):
        """Nothing says which, and a third is no answer.  Picked, it goes in that one."""
        first, second = (a_one_off_envelope(seed_user, name=NAME) for _ in range(2))
        line = _line(seed_user, statement, "30.00", 2)
        before = _what_moved()

        with pytest.raises(ValidationError) as refused:
            _press(seed_user, line)
        assert str(refused.value) == (
            "This paycheck already has 2 envelopes called Home Improvement.  Pick the one "
            "this goes in.  Nothing was changed."
        )
        assert _what_moved() == before
        assert [one.id for one in _named()] == [first.id, second.id]

        assert _press(
            seed_user, line, transaction_id=second.id,
        ).transaction_id == second.id

    def test_the_stores_rule_names_it_in_the_next_paycheck(self, seed_user, statement):
        """The first press made the envelope the rule now names; a page drawn before it says
        *a new one* for a line of a later paycheck, which gets that envelope's own row."""
        a_rule(
            seed_user, STORE, envelope_name=NAME,
            category_id=seed_user["categories"]["Groceries"].id,
        )
        later = a_later_period(seed_user)
        first = _press(seed_user, _line(seed_user, statement, "30.00", 2))
        line = a_bank_line(
            seed_user, statement, amount="-45.00", posted_on=later.start_date, merchant=STORE,
        )

        second = _press(seed_user, line)

        assert second.envelope_created
        assert second.template_id == first.template_id
        assert [one.pay_period_id for one in _named()] == [
            seed_user["bootstrap_period"].id, later.id,
        ]
        assert db.session.query(TransactionTemplate).filter_by(name=NAME).count() == 1

    @pytest.mark.parametrize("ruled", [True, False])
    def test_an_envelope_put_in_the_paycheck_is_found_there_by_the_next_line(
        self, seed_user, statement, ruled,
    ):
        """Two lines of one page, each given Home Improvement, which the paycheck has none of.

        By the store's rule, or picked under *Another envelope*: the second was drawn before the
        first put it there.
        """
        made = a_one_off_envelope(seed_user, name=NAME)
        if ruled:
            a_rule(seed_user, STORE, template_id=made.template_id)
        later = a_later_period(seed_user)
        lines = [
            a_bank_line(
                seed_user, statement, amount=amount, posted_on=later.start_date,
                merchant=STORE, sequence_in_group=ordinal,
            )
            for ordinal, amount in enumerate(("-30.00", "-45.00"))
        ]

        first, second = (
            _press(seed_user, line, template_id=made.template_id) for line in lines
        )

        assert (first.envelope_created, second.envelope_created) == (True, False)
        assert second.transaction_id == first.transaction_id


class TestTheDayItCloses:
    """The latest day of what it holds, while that is still the bank's to say."""

    @pytest.fixture(name="filled")
    def _filled(self, seed_user, statement):
        """The envelope one line made, $30.00 on day 2, closed that day."""
        line = _line(seed_user, statement, "30.00", 2)
        envelope = db.session.get(
            Transaction, _press(seed_user, line).transaction_id,
        )
        assert envelope.closed_on == day_of(seed_user, 2)
        return envelope.id

    def _joined_by(self, seed_user, statement, envelope_id, days_in):
        """Put $45.00 of another day in it, picked by hand, and return the day it then says."""
        self._joins(seed_user, statement, envelope_id, days_in)
        return db.session.get(Transaction, envelope_id).closed_on

    @staticmethod
    def _joins(seed_user, statement, envelope_id, days_in):
        """Put $45.00 of another day in it, picked by hand, and return its line's id."""
        line = _line(seed_user, statement, "45.00", days_in, ordinal=1)
        _press(seed_user, line, transaction_id=envelope_id)
        return line.id

    @staticmethod
    def _he_closes(envelope_id, day):
        """He gives it another closing day, as its popup saves one."""
        envelope = db.session.get(Transaction, envelope_id)
        transaction_service.apply_requested_status(
            envelope, envelope.status_id, settle_day=an_entered_day(day),
        )
        db.session.commit()

    def test_picked_from_the_list_it_follows_too(self, seed_user, statement, filled):
        """Which button put it there makes no difference to what the envelope holds."""
        assert self._joined_by(seed_user, statement, filled, 6) == day_of(seed_user, 6)

    def test_an_undo_gives_the_day_back(self, seed_user, statement, filled):
        """$45.00 of day 6 undone: it holds the $30.00 of day 2 and says so again."""
        second = self._joins(seed_user, statement, filled, 6)

        unmatched(match_on(second))
        db.session.commit()
        db.session.expire_all()

        assert db.session.get(Transaction, filled).closed_on == day_of(seed_user, 2)

    def test_one_he_closed_on_a_day_of_his_own_keeps_it(self, seed_user, statement, filled):
        """Closed by him on day 9, which is no purchase's day."""
        self._he_closes(filled, day_of(seed_user, 9))

        assert self._joined_by(seed_user, statement, filled, 10) == day_of(seed_user, 9)

    def test_the_joining_line_does_not_make_his_day_the_banks(self, seed_user, statement, filled):
        """It holds days 2 and 6, he closed it on day 4, and the line joining it is of day 4.

        Until that line no purchase was of day 4, so the day was his.
        """
        self._joins(seed_user, statement, filled, 6)
        self._he_closes(filled, day_of(seed_user, 4))

        assert self._joined_by(seed_user, statement, filled, 4) == day_of(seed_user, 4)

    def test_one_he_opened_again_stays_open(self, seed_user, statement, filled):
        """He means to spend from it, so no line closes it."""
        reopened(db.session.get(Transaction, filled))
        db.session.commit()

        assert self._joined_by(seed_user, statement, filled, 6) is None

    def test_one_he_renamed_is_his(self, seed_user, statement, filled):
        """Its day goes with it."""
        envelope = db.session.get(Transaction, filled)
        with HandEdit.before(envelope):
            envelope.name = "The garden"
        db.session.commit()

        assert self._joined_by(seed_user, statement, filled, 6) == day_of(seed_user, 2)

    def test_one_he_made_and_closed_is_his(self, seed_user, statement):
        """His own envelope, closed on the very day of his purchase: no line moves his record."""
        his = a_one_off_envelope(seed_user, name=NAME)
        bought(his, Decimal("20.00"), day_of(seed_user, 2), description="Paint")
        transaction_service.settle_transaction(
            his, settle_day=an_entered_day(day_of(seed_user, 2)),
        )
        db.session.commit()

        assert self._joined_by(seed_user, statement, his.id, 6) == day_of(seed_user, 2)
