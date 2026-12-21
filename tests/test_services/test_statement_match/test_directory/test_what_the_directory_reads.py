"""What the directory reads and what it leaves out: the shared row producer, the merchants a review
pass cannot reach, the ask itself, and no money figure.
"""

from dataclasses import fields
from datetime import date
from decimal import Decimal

from app.services.statement_match import DIRECTORY_LIMIT, DirectoryAsk, MerchantWanted
from app.services.statement_match._directory import NOT_SAID

from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_merchant,
    a_rule,
    a_transaction,
    an_import,
)

from ._helpers import _CARD_PAYMENT, _directory, _named, _says


class TestWhatTheRowInheritsFromTheSharedProducer:
    """The facts the control needs, which three surfaces read one producer for.

    :func:`~._section.merchant_summary` is that producer, and the directory
    composes it rather than restating it -- so a merchant the door would
    refuse a spending answer for says so HERE too, without this module knowing
    ruling **R-GJ** exists.
    """

    def test_a_merchant_that_pays_an_account_says_so_on_its_row(
        self, app, db, seed_user,
    ):
        """Ruling **R-GJ**, inherited rather than restated.

        A merchant a SOURCE files as a payment to an account the owner holds
        has two of its four answers refused by the door, and a control that
        did not say so would be the *chooser whose submission can never
        succeed* shape this package has closed five times.
        """
        with app.app_context():
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="-500.00",
                merchant="Capital One Mobile Pmt",
                source_category=_CARD_PAYMENT,
            )
            db.session.commit()

            entry = next(
                one for one in _directory(seed_user).entries
                if one.summary.merchant == "Capital One Mobile Pmt"
            )

            assert entry.summary.pays_an_account is True

    def test_the_option_list_is_the_one_the_door_checks_against(
        self, app, db, seed_user,
    ):
        """The control cannot offer what :func:`state_rules` would refuse.

        An INCOME template is not a place spending can be filed, so it is not
        an offerable answer -- and offering it here would be a chooser whose
        submission can never succeed.
        """
        with app.app_context():
            envelope = a_transaction(
                seed_user, name="Groceries", amount="500.00",
                is_envelope=True,
            )
            a_merchant(seed_user, "Walmart")
            db.session.commit()

            assert _directory(seed_user).templates == (
                (envelope.template_id, "Groceries"),
            )


class TestWhatTheDirectorySeesThatAPassCannot:
    """The merchants a review pass is structurally unable to reach.

    **RENAMED from `TestTheDerivationCosts`**, which named a COST and measured
    a VISIBILITY: its case asserted only that a pre-calendar merchant appears,
    so a `merchant_directory` that built a `ReviewScope` and threw it away
    passed.  The cost claim lives in the module's own docstring with the
    statement census behind it; what is testable here is the CONSEQUENCE --
    this page reaches merchants no pass can.
    """

    def test_a_merchant_the_pay_calendar_cannot_reach_is_still_listed(
        self, app, db, seed_user,
    ):
        """It builds on an account whose pay calendar reaches no line.

        **The firing control for the independence claim.**  ``review_set``
        narrows by the pay calendar (:class:`~._gaps.ReviewBounds`), so a
        merchant whose only line predates the calendar is invisible to a pass
        -- and this page still has to be able to ask about it.
        """
        with app.app_context():
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="-40.00",
                posted_on=date(2001, 1, 2), merchant="Speedway",
            )
            db.session.commit()

            assert "Speedway" in _named(_directory(seed_user))

    def test_a_render_after_a_WRITE_reflects_the_write(
        self, app, db, seed_user,
    ):
        """The derivation reads the state that survives, not a cached one.

        **This replaces `test_two_renders_of_one_state_agree`**, which compared
        two calls to ONE producer over unchanged state -- an equality whose two
        sides come from the same place, which this project's own lessons name
        as a gate that measures nothing.  No mutation in a fourteen-item
        program could kill it.

        What is worth asserting is the direction that can actually fail: a
        second render must SEE a write made between the two, which is what the
        POST's re-render depends on.
        """
        with app.app_context():
            a_merchant(seed_user, "Walmart")
            db.session.commit()

            before = _says(_directory(seed_user), "Walmart")
            a_rule(seed_user, "Walmart", always_ask=True)
            db.session.commit()
            after = _says(_directory(seed_user), "Walmart")

            assert before == NOT_SAID
            assert after == "Ask me every time"


class TestTheAskItself:
    """The value a route builds, and the two questions it answers."""

    def test_its_defaults_are_the_whole_account_under_the_ceiling(self):
        """A caller wanting every merchant states nothing."""
        asked = DirectoryAsk()

        assert asked.wanted is MerchantWanted.ALL
        assert asked.text == ""
        assert asked.opened is None
        assert asked.limit == DIRECTORY_LIMIT

    def test_the_needle_is_folded_once(self):
        """Folded on the ask rather than per row.

        62 comparisons cannot each fold it differently, and the value the box
        redisplays stays exactly what was typed.
        """
        asked = DirectoryAsk(text="  DUKE Energy  ")

        assert asked.needle == "duke energy"
        assert asked.text == "  DUKE Energy  "


class TestTheAmountsItDoesNotState:
    """What this page deliberately does NOT say, and why that is a control.

    **It MOVES NO MONEY and states no money.**  A figure on a page whose only
    act is a preference would invite reading it as a balance, and the sum of a
    merchant's BANK lines is not the sum of the owner's rows for it.
    """

    def test_no_row_carries_a_money_figure(self, app, db, seed_user):
        """The firing control: an amount added here fails this.

        **It reads the DATACLASS rather than a list of fields written here**,
        and the difference is the whole of it.  The first draft named three
        fields whose declared types can never be a ``Decimal``, so it could
        only ever pass -- and it was structurally blind to the one thing it
        exists to catch, which is a NEW field.  Measured by an adversarial
        mutation 2026-08-31: adding ``spent: Decimal`` to
        :class:`MerchantEntry` and populating it left the whole suite green.

        Walks the composed values too, because a figure would as readily be
        added to the activity as to the row.
        """
        with app.app_context():
            statement = an_import(seed_user)
            a_bank_line(
                seed_user, statement, amount="-1234.56", merchant="Speedway",
            )
            db.session.commit()

            entry = next(
                one for one in _directory(seed_user).entries
                if one.summary.merchant == "Speedway"
            )

            carried = []
            for value in (entry, entry.activity):
                for field in fields(value):
                    carried.append(
                        (field.name, getattr(value, field.name)),
                    )

            assert [
                name for name, value in carried
                if isinstance(value, Decimal)
            ] == []
            # And the figure is not smuggled in as text, which is the other
            # way a money value reaches a row that states it holds none.
            assert "1234.56" not in entry.says
