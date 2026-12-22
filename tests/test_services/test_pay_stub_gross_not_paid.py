"""
Shekel Budget App -- the pay stub door and an amount taxed but not paid to you (step#2638).

What task#5277 makes the door do with the "Taxed, not paid to you" kind
(**ruling#5262**: the stub counts such an amount in the Gross Pay it prints
and never in its Net Pay), in the words of **ruling#5392**:

* the printed-gross check counts it, on either answer of the job's setting,
  and a refusal's first sentence names it only where the stub records one;
* beside an exact net, where it is the one amount the net cannot see, the
  message that says "Your amounts match the stub's Net Pay" closes on it:
  check what is marked so where the stub records one, ask whether the stub
  lists one where it records none and the figures come to less.  R-SAL104's
  two messages, a miss of exactly the untaxed earnings, do not;
* beside an exact gross, the printed-net check asks after the two slips it
  invites: entered as a taxable earning (the net over by an amount marked
  Taxable earning), and the stub's take-back line entered too, as a
  deduction (the net short by exactly what is marked Taxed, not paid to you),
  which a taxable earning marked so by mistake makes as well.

The worked example (``tests/test_services/_pay_stub_example.py``) plus a
one-off "Group life" of $4.14 marked "Taxed, not paid to you":

    gross (paid)  = 2884.62 + 60.00 + 55.00               = 2999.62
    taxed gross   = 2999.62 + 4.14                        = 3003.76
    net           = 2999.62 - 315.00 - 472.00 - 110.00    = 2102.62

The stub prints that taxed gross as its Gross Pay and that net as its Net Pay:
the taxes are typed, so the amount moves the net only through them, and the
typed taxes already hold it.
"""

import dataclasses
from decimal import Decimal

import pytest

from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.exceptions import PayStubRefused
from app.extensions import db
from app.models.pay_stub import PayStub
from app.services.pay_stub_service import OneOffFigure

# Pylint: ``unused-import`` -- importing ``world_fixture`` IS its use: pytest
# finds the ``world`` fixture by the module-level name.
from tests.test_services._pay_stub_example import (  # pylint: disable=unused-import
    example_figures as _figures,
    kind_id as _kind,
    record_example as _record,
    tax_id as _tax,
    world_fixture,
)

#: The Gross Pay the stub prints: the worked example's 2999.62 + Group life 4.14.
_PRINTED_GROSS = Decimal("3003.76")

#: Every message that closes on what is marked "Taxed, not paid to you".
_CHECK_IT = (
    "  Check what you marked Taxed, not paid to you too: the Net Pay can't catch a typo there."
)

#: Every message that asks whether the stub lists one the figures left out.
_LISTS_ONE = (
    "  Or does the stub list an amount it taxes but doesn't pay you, such as "
    "imputed income?  Enter it and choose Taxed, not paid to you for it."
)

#: The general words of a net miss (ruling R-SAL42's check).
_EACH_FIGURE = "  Check each figure against the stub."

#: The Net Pay of :func:`_reimbursed_with_group_life`'s figures, on either job.
_REIMBURSED_NET = Decimal("2067.62")


def _group_life(world, *, kind=PaycheckLineKindEnum.IMPUTED_INCOME, amount="4.14", extra=()):
    """The worked example with a one-off "Group life" of *amount* marked *kind*, and *extra*.

    Retro pay ($55.00, taxable) stays the first one-off; *extra* are more
    one-offs after Group life.
    """
    return _figures(world, one_offs=(
        OneOffFigure("Retro pay", _kind(PaycheckLineKindEnum.TAXABLE_EARNING), Decimal("55.00")),
        OneOffFigure("Group life", _kind(kind), Decimal(amount)),
        *extra,
    ))


def _reimbursed_with_group_life(world):
    """The worked example with a $20.00 after-tax "Reimbursement" and Group life, $4.14.

    Retro pay is not among them.  Checked: "no" 2884.62 + 60.00 + 4.14 =
    2948.76; "yes" adds the 20.00, 2968.76.  Net, either job: 2944.62 -
    315.00 - 472.00 - 110.00 + 20.00 = 2067.62 (:data:`_REIMBURSED_NET`).
    """
    return _figures(world, one_offs=(
        OneOffFigure("Reimbursement", _kind(PaycheckLineKindEnum.AFTER_TAX_EARNING),
                     Decimal("20.00")),
        OneOffFigure("Group life", _kind(PaycheckLineKindEnum.IMPUTED_INCOME),
                     Decimal("4.14")),
    ))


def _with_federal(figures, amount):
    """*figures* with this paycheck's federal income tax typed as *amount*, its year's kept."""
    return dataclasses.replace(figures, withholdings={
        **figures.withholdings,
        _tax(WithholdingKindEnum.FEDERAL_INCOME): dataclasses.replace(
            figures.withholdings[_tax(WithholdingKindEnum.FEDERAL_INCOME)],
            amount=Decimal(amount),
        ),
    })


def _in_entry_order(stub):
    """The stub's one-offs in the order they were entered, as the service reads them (by id)."""
    return sorted(stub.one_offs, key=lambda row: row.id)


def _say_yes(world):
    """Set the world's job to "my stub's gross includes after-tax earnings" (R-SAL102)."""
    world["profile"].stub_gross_includes_after_tax = True
    db.session.commit()


def _refusal(world, figures, *, printed_gross=_PRINTED_GROSS, printed_net=Decimal("2102.62")):
    """Record *figures* against the printed totals; return the refusals."""
    with pytest.raises(PayStubRefused) as refused:
        _record(world, figures, printed_net=printed_net, printed_gross=printed_gross)
    db.session.rollback()
    return refused.value.errors


class TestTheGrossHoldsIt:
    """The printed-gross check counts the amount, and its words know the kind (ruling#5392)."""

    def test_a_stub_whose_gross_holds_it_saves(self, world):
        """Gross Pay 3003.76 = 2999.62 + 4.14, Net Pay 2102.62: saved, the amount kept."""
        stub = _record(world, _group_life(world), printed_gross=_PRINTED_GROSS)
        assert [
            (one_off.name, one_off.paycheck_line_kind_id, one_off.amount)
            for one_off in _in_entry_order(stub)
        ] == [
            ("Retro pay", _kind(PaycheckLineKindEnum.TAXABLE_EARNING), Decimal("55.00")),
            ("Group life", _kind(PaycheckLineKindEnum.IMPUTED_INCOME), Decimal("4.14")),
        ]

    def test_a_gross_typed_without_it_names_it(self, world):
        """Gross Pay typed as 2999.62: the figures make 3003.76, $4.14 over, the net exact.

        The first sentence names the amounts taxed but not paid, since the stub
        records one, and the message closes on checking it.
        """
        assert _refusal(world, _group_life(world), printed_gross=Decimal("2999.62")) == {
            "printed_gross": (
                "Base pay plus your taxable earnings and amounts taxed but not paid to you "
                "come to $3,003.76, but the stub's Gross Pay is $2,999.62 ($4.14 apart).  "
                "Your amounts match the stub's Net Pay, so check the Gross Pay you typed, "
                "and which earnings you marked Taxable earning and which After-tax "
                "earning." + _CHECK_IT
            ),
        }
        assert db.session.query(PayStub).count() == 0

    def test_a_typo_in_it_is_caught_by_the_gross_alone(self, world):
        """Group life typed 4.41: 2999.62 + 4.41 = 3004.03 against 3003.76, $0.27 over.

        The net never holds the amount, so it stays exact (2102.62) and only
        the gross refuses.
        """
        assert _refusal(world, _group_life(world, amount="4.41")) == {
            "printed_gross": (
                "Base pay plus your taxable earnings and amounts taxed but not paid to you "
                "come to $3,004.03, but the stub's Gross Pay is $3,003.76 ($0.27 apart).  "
                "Your amounts match the stub's Net Pay, so check the Gross Pay you typed, "
                "and which earnings you marked Taxable earning and which After-tax "
                "earning." + _CHECK_IT
            ),
        }

    def test_one_left_out_is_asked_about(self, world):
        """A stub saved before the kind existed, corrected with its real Gross Pay, 3003.76.

        Its figures record nothing taxed but not paid and make 2999.62, $4.14
        short with the net exact, so the first sentence is as it always was
        and the message asks whether the stub lists one.
        """
        assert _refusal(world, _figures(world)) == {
            "printed_gross": (
                "Base pay plus your taxable earnings come to $2,999.62, but the stub's "
                "Gross Pay is $3,003.76 ($4.14 apart).  Your amounts match the stub's Net "
                "Pay, so check the Gross Pay you typed, and which earnings you marked "
                "Taxable earning and which After-tax earning." + _LISTS_ONE
            ),
        }

    def test_a_yes_job_counts_it_beside_the_untaxed_earnings(self, world):
        """"yes", a $20.00 after-tax Reimbursement for Retro pay, and Group life.

        Checked: 2884.62 + 60.00 + 4.14 + 20.00 = 2968.76.  Net: 2944.62 -
        315.00 - 472.00 - 110.00 + 20.00 = 2067.62.  Typed as 2964.62, the
        gross is $4.14 over with the net exact; typed as 2968.76, it saves.
        """
        _say_yes(world)
        figures = _reimbursed_with_group_life(world)
        assert _refusal(
            world, figures, printed_gross=Decimal("2964.62"), printed_net=_REIMBURSED_NET,
        ) == {
            "printed_gross": (
                "Base pay plus your earnings, taxable and untaxed, and amounts taxed but "
                "not paid to you come to $2,968.76, but the stub's Gross Pay is $2,964.62 "
                "($4.14 apart).  Your amounts match the stub's Net Pay, so check the Gross "
                "Pay you typed." + _CHECK_IT
            ),
        }
        stub = _record(
            world, figures, printed_net=_REIMBURSED_NET, printed_gross=Decimal("2968.76"),
        )
        assert [one_off.name for one_off in _in_entry_order(stub)] == [
            "Reimbursement", "Group life",
        ]

    @pytest.mark.parametrize(("yes", "printed_gross", "errors"), [
        (False, "2968.76", {
            "printed_gross": (
                "Base pay plus your taxable earnings and amounts taxed but not paid to "
                "you come to $2,948.76, but the stub's Gross Pay is $2,968.76: $20.00 "
                "less, the same as your untaxed earnings.  Check the Gross Pay you typed."
                "  If it's right, is one of those earnings taxed on your stub?  Then "
                "choose Taxable earning for it."
            ),
            "stub_gross_includes_after_tax": (
                "Or, if your stub counts untaxed pay in its Gross Pay,"
            ),
        }),
        (True, "2948.76", {
            "printed_gross": (
                "Base pay plus your earnings, taxable and untaxed, and amounts taxed but "
                "not paid to you come to $2,968.76, but the stub's Gross Pay is $2,948.76: "
                "$20.00 more, the same as your untaxed earnings.  Check the Gross Pay you "
                "typed."
            ),
            "stub_gross_includes_after_tax": (
                "If it's right, your stub leaves untaxed pay out of its Gross Pay:"
            ),
        }),
    ], ids=["no-job-short", "yes-job-over"])
    def test_the_settings_messages_do_not_close_on_it(self, world, yes, printed_gross, errors):
        """Group life recorded, the gross off by exactly the $20.00 untaxed: no closing sentence.

        "no": checked 2948.76 against 2968.76, $20.00 short; "yes": checked
        2968.76 against 2948.76, $20.00 over; the net exact on both
        (2067.62).  ruling#5392 gives the closing sentence to the message
        that says "Your amounts match the stub's Net Pay" alone, so R-SAL104's
        two messages (the setting's, R-SAL106) end as they did before the kind
        existed, though the stub records an amount taxed but not paid to you.
        :meth:`test_the_match_message_closes_on_it_on_the_same_stub` is the
        same stub with a miss of any other amount.
        """
        if yes:
            _say_yes(world)
        assert _refusal(
            world, _reimbursed_with_group_life(world),
            printed_gross=Decimal(printed_gross), printed_net=_REIMBURSED_NET,
        ) == errors

    @pytest.mark.parametrize(("yes", "printed_gross", "message"), [
        (False, "2948.77", (
            "Base pay plus your taxable earnings and amounts taxed but not paid to you "
            "come to $2,948.76, but the stub's Gross Pay is $2,948.77 ($0.01 apart).  "
            "Your amounts match the stub's Net Pay, so check the Gross Pay you typed, "
            "and which earnings you marked Taxable earning and which After-tax "
            "earning." + _CHECK_IT
        )),
        (True, "2968.77", (
            "Base pay plus your earnings, taxable and untaxed, and amounts taxed but "
            "not paid to you come to $2,968.76, but the stub's Gross Pay is $2,968.77 "
            "($0.01 apart).  Your amounts match the stub's Net Pay, so check the Gross "
            "Pay you typed." + _CHECK_IT
        )),
    ], ids=["no-job", "yes-job"])
    def test_the_match_message_closes_on_it_on_the_same_stub(
        self, world, yes, printed_gross, message,
    ):
        """The same stub, the gross typed a cent high: the figures $0.01 less, the net exact.

        "no": 2948.76 against 2948.77; "yes": 2968.76 against 2968.77.  The
        message that says "Your amounts match" closes on what is marked Taxed,
        not paid to you, in both its variants (the headings clause on "no",
        none on "yes"), and asks to check it rather than whether the stub
        lists one, though the figures come to less: the stub records one.
        """
        if yes:
            _say_yes(world)
        assert _refusal(
            world, _reimbursed_with_group_life(world),
            printed_gross=Decimal(printed_gross), printed_net=_REIMBURSED_NET,
        ) == {"printed_gross": message}


class TestTheNetSeesTwoSlips:
    """The printed-net check asks after the kind's two slips beside an exact gross (ruling#5392).

    Each slip leaves the gross exact, since the gross counts the amount
    either way, so only the net sees it.
    """

    def test_it_entered_as_a_taxable_earning_is_asked_about(self, world):
        """Group life marked Taxable earning: the gross is still 3003.76, the net $4.14 over.

        Net: 3003.76 - 315.00 - 472.00 - 110.00 = 2106.76 against 2102.62.
        """
        figures = _group_life(world, kind=PaycheckLineKindEnum.TAXABLE_EARNING)
        assert _refusal(world, figures) == {
            "printed_net": (
                "The lines add up to $2,106.76, but the stub prints $2,102.62 (a difference "
                "of $4.14).  Is the $4.14 you marked Taxable earning paid to you?  If the "
                "stub takes it back out after the deductions, choose Taxed, not paid to you "
                "for it.  If it is paid to you, check each figure against the stub."
            ),
        }

    def test_a_line_marked_taxable_is_read_too(self, world):
        """The worked example with federal typed 90.00: the net $60.00 over, Phone's own amount.

        Net: 2999.62 - 315.00 - 412.00 - 110.00 = 2162.62.  Phone Allowance
        is a paycheck LINE printed as a taxable earning, so the question names
        its $60.00, as it would a one-off's.
        """
        assert _refusal(
            world, _with_federal(_figures(world), "90.00"), printed_gross=Decimal("2999.62"),
        ) == {
            "printed_net": (
                "The lines add up to $2,162.62, but the stub prints $2,102.62 (a difference "
                "of $60.00).  Is the $60.00 you marked Taxable earning paid to you?  If the "
                "stub takes it back out after the deductions, choose Taxed, not paid to you "
                "for it.  If it is paid to you, check each figure against the stub."
            ),
        }

    def test_a_net_over_by_no_taxable_amount_keeps_the_general_words(self, world):
        """Federal typed 145.86: the net $4.14 over, which no taxable amount (60.00, 55.00) is.

        Net, from the gross paid: 2999.62 - 315.00 - 467.86 - 110.00 = 2106.76.
        The gross is exact, 3003.76, and Group life is marked Taxed, not paid
        to you, so its $4.14 is no taxable amount.
        """
        figures = _with_federal(_group_life(world), "145.86")
        assert _refusal(world, figures) == {
            "printed_net": (
                "The lines add up to $2,106.76, but the stub prints $2,102.62 (a difference "
                "of $4.14)." + _EACH_FIGURE
            ),
        }

    def test_the_take_back_line_entered_too_is_asked_about(self, world):
        """Group life, and its take-back entered as a $4.14 post-tax one-off too.

        The gross is 3003.76, exact; the net 2102.62 - 4.14 = 2098.48, short
        by exactly what is marked Taxed, not paid to you.
        """
        figures = _group_life(world, extra=(
            OneOffFigure("Group life offset",
                         _kind(PaycheckLineKindEnum.POST_TAX_DEDUCTION), Decimal("4.14")),
        ))
        assert _refusal(world, figures) == {
            "printed_net": (
                "The lines add up to $2,098.48, but the stub prints $2,102.62 (a difference "
                "of $4.14), the same as what you marked Taxed, not paid to you.  Did you "
                "also enter the stub's line that takes it back out, as a deduction?  Remove "
                "that line: the app already keeps it out of your Net Pay.  Or is it paid to "
                "you?  Then choose Taxable earning for it."
            ),
        }

    def test_a_taxable_earning_marked_not_paid_makes_the_same_pair(self, world):
        """Retro pay ($55.00, paid) marked Taxed, not paid to you: the same words.

        The gross counts it either way, 2884.62 + 60.00 + 55.00 = 2999.62,
        exact; the net leaves it out, 2944.62 - 897.00 = 2047.62, short by
        $55.00, all that is marked so.  The words' last question is this slip's.
        """
        figures = _figures(world, one_offs=(
            OneOffFigure("Retro pay", _kind(PaycheckLineKindEnum.IMPUTED_INCOME),
                         Decimal("55.00")),
        ))
        assert _refusal(world, figures, printed_gross=Decimal("2999.62")) == {
            "printed_net": (
                "The lines add up to $2,047.62, but the stub prints $2,102.62 (a difference "
                "of $55.00), the same as what you marked Taxed, not paid to you.  Did you "
                "also enter the stub's line that takes it back out, as a deduction?  Remove "
                "that line: the app already keeps it out of your Net Pay.  Or is it paid to "
                "you?  Then choose Taxable earning for it."
            ),
        }

    def test_a_short_net_with_nothing_marked_not_paid_keeps_the_general_words(self, world):
        """Federal typed 154.14, nothing marked so: the net $4.14 short, the general words.

        Net: 2999.62 - 315.00 - 476.14 - 110.00 = 2098.48.
        """
        assert _refusal(
            world, _with_federal(_figures(world), "154.14"), printed_gross=Decimal("2999.62"),
        ) == {
            "printed_net": (
                "The lines add up to $2,098.48, but the stub prints $2,102.62 (a difference "
                "of $4.14)." + _EACH_FIGURE
            ),
        }

    def test_the_taxable_slip_is_not_asked_beside_a_gross_miss(self, world):
        """Group life marked Taxable earning AND the Gross Pay typed 2999.62: two mistakes.

        The gross makes 3003.76, $4.14 over, and the net 2106.76, $4.14 over:
        the gross's own words for that pair, and the net's general ones.
        """
        figures = _group_life(world, kind=PaycheckLineKindEnum.TAXABLE_EARNING)
        errors = _refusal(world, figures, printed_gross=Decimal("2999.62"))
        assert errors["printed_net"] == (
            "The lines add up to $2,106.76, but the stub prints $2,102.62 (a difference "
            "of $4.14)." + _EACH_FIGURE
        )
        assert errors["printed_gross"] == (
            "Base pay plus your taxable earnings come to $3,003.76, but the stub's Gross "
            "Pay is $2,999.62 ($4.14 apart), and your amounts are $4.14 apart from its Net "
            "Pay too.  One amount is wrong: check Base pay and each earning."
        )

    def test_the_take_back_slip_is_not_asked_beside_a_gross_miss(self, world):
        """Group life, its take-back as a post-tax one-off, AND the Gross Pay typed 2999.62.

        The gross makes 3003.76, $4.14 over, and the net 2098.48, $4.14 short
        by what is marked Taxed, not paid to you: two mistakes, so the net's
        general words, and the gross's for a pair no single mistake makes.
        """
        figures = _group_life(world, extra=(
            OneOffFigure("Group life offset",
                         _kind(PaycheckLineKindEnum.POST_TAX_DEDUCTION), Decimal("4.14")),
        ))
        assert _refusal(world, figures, printed_gross=Decimal("2999.62")) == {
            "printed_gross": (
                "Base pay plus your taxable earnings and amounts taxed but not paid to you "
                "come to $3,003.76, but the stub's Gross Pay is $2,999.62 ($4.14 apart).  "
                "Check each amount against the stub."
            ),
            "printed_net": (
                "The lines add up to $2,098.48, but the stub prints $2,102.62 (a difference "
                "of $4.14)." + _EACH_FIGURE
            ),
        }
