"""Shekel Budget App -- the pay stub entry door's printed-GROSS check.

What a stub's figures must add up to against the gross it prints (ruling
**R-SAL99**, "Check the gross too", closing finding **SAL-590**; on a job
whose stub's gross also holds the after-tax earnings, ruling **R-SAL102**,
closing **SAL-592**; the "Taxed, not paid to you" amounts, which the stub
counts in its gross and never in its net, step#2638 and **ruling#5262**),
and how a miss is worded (ruling **R-SAL106**, one rule read off the net,
amending R-SAL104; R-SAL108, R-SAL110 and R-SAL111 name causes it had left
out, R-SAL112 asks for the figure that tells two of them apart, R-SAL119
drops the question where that figure cannot be and R-SAL120 has both typed
totals checked first, R-SAL114 to R-SAL117 put every message in plain
words, and **ruling#5392** names the amounts taxed but not paid to you).
One rule of :mod:`app.services.pay_stub_service`'s door, held in its own
module because that module reached pylint's 1000-line cap (plan step
salary:S11-c-2b): the door asks :func:`gross_refusals` from ``_refuse``
beside the printed-net check, and the entry form's route reads
:func:`gross_counts` for the line under the gross box, so the two say what
the check counts from one spelling of each phrase.

The printed-NET miss's words are here too (:func:`net_refusal`), since
ruling#5392: an amount taxed but not paid to you invites two slips that
leave the gross exact, so only the net sees them, and telling them apart
reads the gross beside the net, as a gross miss's words read the net
beside the gross.

Flask-free and query-free: it takes the stub's derived totals, its printed
ones, its figures and the job's yes/no, and returns words.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.services.paycheck_line_kinds import LABELS
from app.utils.money import ZERO

if TYPE_CHECKING:
    from app.services.pay_stub_service import PrintedTotals
    from app.services.paycheck_calculator import StubTotals


#: The "Taxed, not paid to you" amounts in the plain words of **ruling#5392**:
#: what the check counts beside base pay and the earnings, since the stub
#: counts them in its Gross Pay (step#2638, **ruling#5262**).
_NOT_PAID = "amounts taxed but not paid to you"


def _earnings(includes_after_tax: bool) -> str:
    """Word which earnings the printed-gross check adds to base pay.

    ``"taxable earnings"`` (ruling **R-SAL99**), or ``"earnings, taxable and
    untaxed,"`` on a job whose stub's gross also holds its after-tax earnings
    (ruling **R-SAL102**), in the plain words of rulings **R-SAL114** and
    **R-SAL117**.  The second carries its own closing comma, so either can
    stand before a verb or before ``" and "`` the amounts taxed but not paid.
    """
    return "earnings, taxable and untaxed," if includes_after_tax else "taxable earnings"


def gross_counts(includes_after_tax: bool) -> str:
    """Word everything the printed-gross check may add to base pay: the entry form's line.

    The earnings (:func:`_earnings`) and ``"any amounts taxed but not paid to
    you"`` (**ruling#5392**): the line under the gross box states the whole
    rule, whatever the stub being typed holds.  A refusal names what ITS
    figures counted instead (:func:`_counted`), from the same two phrases.

    Args:
        includes_after_tax: The job's ``stub_gross_includes_after_tax``.

    Returns:
        The phrase, to stand between "Base pay plus your" and "should equal it".
    """
    return f"{_earnings(includes_after_tax)} and any {_NOT_PAID}"


def _counted(includes_after_tax: bool, not_paid: Decimal) -> str:
    """Word what a refusal's figures counted, to stand between "Base pay plus your" and "come to".

    The earnings (:func:`_earnings`), and the amounts taxed but not paid to
    you only where the stub records one (**ruling#5392**: a stub without one
    reads as it did before the kind existed).

    Args:
        includes_after_tax: The job's ``stub_gross_includes_after_tax``.
        not_paid: The stub's not-paid total
            (:attr:`~app.services.paycheck_calculator.PayTotals.not_paid`).
    """
    earnings = _earnings(includes_after_tax)
    return f"{earnings} and {_NOT_PAID}" if not_paid > ZERO else earnings


def checked_gross(totals: StubTotals, *, includes_after_tax: bool) -> Decimal:
    """Return the Gross Pay a stub's figures add up to, as the printed-gross check reads it.

    Base pay plus every taxable earning (ruling **R-SAL99**) and every amount
    taxed but not paid to you (``pay.taxed_gross``: the stub counts
    them in its gross, step#2638, **ruling#5262**), and on a job whose stub's
    gross also holds its after-tax earnings, those too (ruling **R-SAL102**):
    the words :func:`gross_counts` gives.  The ONE spelling of that rule
    (ruling **R-SAL127**): :func:`gross_refusals` checks a typed stub with it,
    :func:`net_refusal` asks whether the gross is exact with it, and the
    rehearsal of plan step salary:S11-d's old-calibration drop adds up a saved
    stub's Gross Pay with it.

    Args:
        totals: What the stub's figures add up to.
        includes_after_tax: The job's ``stub_gross_includes_after_tax``.

    Returns:
        The Gross Pay the figures make.
    """
    return totals.pay.taxed_gross + (totals.pay.after_tax if includes_after_tax else ZERO)


#: The refusal key that names the job's setting beside a printed-gross refusal
#: (rulings R-SAL104 and R-SAL106): the setting's own field name.  Its message
#: is the opening of the sentence that ends in a link to the setting, which
#: the entry form completes with "change that on your salary profile" and a
#: full stop (rulings R-SAL114 and R-SAL115), because this module cannot build
#: a URL.
SETTING_KEY = "stub_gross_includes_after_tax"


def gross_refusals(
    base_pay: Decimal, totals: StubTotals, printed: PrintedTotals,
    *, includes_after_tax: bool,
) -> dict[str, str]:
    """Return why the stub's figures miss its printed gross: empty when they make it.

    Ruling **R-SAL99**, "Check the gross too" (finding **SAL-590**), reads the
    printed gross as base pay plus every taxable earning, a line's and a
    one-off's alike (:func:`~app.services.pay_stub_service.totals_of`), and
    since step#2638 every amount taxed but not paid to you, which the stub
    counts in its gross and never in its net (**ruling#5262**).  On a
    job whose stub's gross also holds the after-tax earnings (the profile's
    ``stub_gross_includes_after_tax``, ruling **R-SAL102**, closing finding
    **SAL-592**) the check adds those too.  **What "yes" costs, which the
    ruling accepted:** on such a job the gross cannot tell a taxable earning
    from an after-tax one, and the net never could (an earning joins it
    either way), so an earning entered under the wrong one of the two passes
    both checks.  Only the saved stub's page shows it: a line's kind beside
    its paycheck line's, flagged when they differ, and a one-off's kind as
    entered, with nothing to compare it against.

    **How a miss is worded: ONE rule, read off the net** (ruling
    **R-SAL106**, "One rule by the net", which amends R-SAL99's wording and
    R-SAL104's trigger; **R-SAL108** and **R-SAL110** name the typed gross
    wherever the net is exact, **R-SAL111** the earning the stub does not
    print beside the Base pay box, and **R-SAL112** asks the stub's base pay
    to tell those two apart; **R-SAL114** to **R-SAL117** word every message
    in plain words, changing neither what it checks nor when it appears;
    **ruling#5392** names the amounts taxed but not paid to you).  The first
    sentence names those amounts only where the stub records one.
    The door checks two printed totals, and
    each single typing mistake moves them as a pair -- the gross miss (what
    the checked lines make less the printed gross) and the net miss (the
    lines' net less the printed net).  A refusal names the single-mistake
    causes its pair allows:

    * **net exact** -- if one mistake is all there is, every amount the net
      holds is right, so the gross is off in what it holds or in how it was
      typed, and the typed gross is named every time (R-SAL108, R-SAL110: a
      typo in the gross box makes this pair at any amount).  On a "no" job
      short by exactly the after-tax total, R-SAL104's question beside it (an
      earning the stub taxes entered as after-tax) and the setting (a gross
      that holds the after-tax earnings: the job should be "yes"); on a "yes"
      job over by exactly that total, the setting (a gross that leaves them
      out: on a "yes" job no heading moves the gross).  Otherwise the words
      "Your amounts match the stub's Net Pay": on a "no" job, which earnings
      are taxable and which after-tax, and on either job an amount taxed but
      not paid to you, which the gross holds and the net never does
      (ruling#5392, :func:`_not_paid_check`): where the stub records one, a
      typo in it makes this pair at any amount too; where it records none
      and the figures come to less, the stub may list one left out.  The
      ruling's text gives that closing to this message alone, so R-SAL104's
      two end on the untaxed earnings they name;
    * **net off by the same** -- an amount the gross counts is off: base pay,
      an earning's amount, an earning left out or added.  When base pay
      equals the printed gross -- the gross can then only be over -- the two
      single mistakes that make that pair are both asked: the gross typed
      into the Base pay box (R-SAL99's slip) and an earning of a kind the
      check counts, entered on a stub that prints none (R-SAL111).  Once the
      two typed totals are checked (R-SAL120), they are told apart by the
      base pay the stub shows (R-SAL112): base pay less the miss for the
      first, base pay itself for the second.  Where base pay less the miss
      is ``$0.00`` or less the first cannot be (a stub's base pay is above
      zero), so only the second is named (R-SAL119);
    * **net off by twice** -- one amount on the wrong side: a deduction
      entered as an earning (gross over) or an earning entered as a
      deduction (gross short);
    * **anything else** -- no single mistake makes it: the difference alone.

    **A pair can belong to more than one cause, and two mistakes can make a
    single mistake's pair.**  Where one pair has several single-mistake
    causes, the wording asks after each and the owner tells which.  Where
    two mistakes offset into a single mistake's pair, the wording names that
    mistake's causes and not theirs, so a wording that states a cause --
    "One amount is wrong" (R-SAL106, worded by R-SAL114), R-SAL112's two
    answers and R-SAL119's "you entered extra pay this stub doesn't list" --
    can then be false:

    * base pay and a tax off by the same amount read as net exact, and no
      cause a net exact wording names is theirs;
    * both printed totals typed off by the same read as an amount.  Where
      the gross box then holds the base pay -- and the net box is off by the
      earnings the check counts -- those earnings read as extra pay.  Each
      such wording first has the owner check both typed totals (R-SAL120),
      which finds both slips; only an owner who passes them as right goes on
      to remove the earnings the check counts, real ones the stub DOES list
      among them, and that SAVES the stub without them (R-SAL112's second
      answer, read with the stub's base pay right, and R-SAL119's only one);
    * base pay and a tax both off by exactly the after-tax total make the
      pair the setting's exit answers, and taking that exit then saves both
      mistakes.

    The submit with one of them fixed reads true.
    **A tax left out** is no gross figure but shifts the net miss by its
    amount: ``$0.00`` left out changes nothing, so every wording is as right
    as with every tax typed; a non-zero one moves the pair, which then reads
    as "anything else" unless the shift happens to match, and the submit
    with the tax typed reads true.

    Args:
        base_pay: The base pay typed.
        totals: What the stub's figures add up to.
        printed: The gross and net the stub prints.
        includes_after_tax: The job's ``stub_gross_includes_after_tax``.

    Returns:
        ``{"printed_gross": message}``, with a :data:`SETTING_KEY` message
        beside it when the wording names the setting; empty when the
        figures make the printed gross.
    """
    checked = checked_gross(totals, includes_after_tax=includes_after_tax)
    gross_miss = checked - printed.gross
    if gross_miss == ZERO:
        return {}
    opening = (
        f"Base pay plus your {_counted(includes_after_tax, totals.pay.not_paid)} come to "
        f"${checked:,.2f}, but the stub's Gross Pay is ${printed.gross:,.2f}"
    )
    net_miss = totals.net - printed.net
    if net_miss == ZERO:
        return _net_exact(opening, gross_miss, totals, includes_after_tax)
    return {"printed_gross": _amount_miss(
        opening, gross_miss, net_miss, base_pay=base_pay, printed_gross=printed.gross,
    )}


def _net_exact(
    opening: str, gross_miss: Decimal, totals: StubTotals, includes_after_tax: bool,
) -> dict[str, str]:
    """Word a gross miss beside an exact net: how the gross was typed, or what it holds.

    The first bullet of :func:`gross_refusals`' rule (rulings R-SAL104,
    R-SAL106, R-SAL108, R-SAL110; worded by R-SAL114 to R-SAL116).  Of its
    three messages, the one that says "Your amounts match the stub's Net Pay"
    alone is closed by :func:`_not_paid_check`, with or without its headings
    clause (ruling#5392's text).  R-SAL104's two, a miss of exactly the
    untaxed earnings, name the typed gross and that total, and end as they
    did before the "Taxed, not paid to you" kind.  The choices it names are
    the kind select's own labels (R-SAL116: "the exact words on the form"),
    read from their one home.
    """
    taxable = LABELS[PaycheckLineKindEnum.TAXABLE_EARNING]
    after_tax = totals.pay.after_tax
    if not includes_after_tax and gross_miss == -after_tax:
        return {
            "printed_gross": (
                f"{opening}: ${-gross_miss:,.2f} less, the same as your untaxed "
                f"earnings.  Check the Gross Pay you typed.  If it's right, is one of "
                f"those earnings taxed on your stub?  Then choose {taxable} for it."
            ),
            SETTING_KEY: "Or, if your stub counts untaxed pay in its Gross Pay,",
        }
    if includes_after_tax and gross_miss == after_tax:
        return {
            "printed_gross": (
                f"{opening}: ${gross_miss:,.2f} more, the same as your untaxed "
                f"earnings.  Check the Gross Pay you typed."
            ),
            SETTING_KEY: "If it's right, your stub leaves untaxed pay out of its Gross Pay:",
        }
    headings = "" if includes_after_tax else (
        f", and which earnings you marked {taxable} and which "
        f"{LABELS[PaycheckLineKindEnum.AFTER_TAX_EARNING]}"
    )
    not_paid = _not_paid_check(gross_miss, totals.pay.not_paid)
    return {"printed_gross": (
        f"{opening} (${abs(gross_miss):,.2f} apart).  Your amounts match the stub's "
        f"Net Pay, so check the Gross Pay you typed{headings}.{not_paid}"
    )}


def _not_paid_check(gross_miss: Decimal, not_paid: Decimal) -> str:
    """Word the cause only the gross can see beside an exact net: an amount taxed but not paid.

    **ruling#5392**: the stub's net never holds such an amount, so a typo in
    one, or one left out, misses the gross alone, at any amount, and the
    gross check is the only one that can catch it.  The sentence closing the
    one of :func:`_net_exact`'s messages that says "Your amounts match the
    stub's Net Pay", in both its variants (the ruling's text): R-SAL104's two
    messages beside it, which name the untaxed earnings the miss equals, do
    not carry it.  The sentence:

    * the stub records one: check what is marked "Taxed, not paid to you";
    * it records none and the figures come to LESS than the printed gross:
      ask whether the stub lists one (a stub saved before the kind existed
      records none though its printed gross holds one, so correcting it
      meets this first);
    * it records none and the figures come to more: none can be the cause,
      so nothing is added.

    Args:
        gross_miss: What the checked lines make less the printed gross, not ``$0.00``.
        not_paid: The stub's not-paid total
            (:attr:`~app.services.paycheck_calculator.PayTotals.not_paid`).

    Returns:
        The sentence with its two leading spaces, or ``""``.
    """
    label = LABELS[PaycheckLineKindEnum.IMPUTED_INCOME]
    if not_paid > ZERO:
        return f"  Check what you marked {label} too: the Net Pay can't catch a typo there."
    if gross_miss < ZERO:
        return (
            f"  Or does the stub list an amount it taxes but doesn't pay you, such as "
            f"imputed income?  Enter it and choose {label} for it."
        )
    return ""


def _amount_miss(
    opening: str, gross_miss: Decimal, net_miss: Decimal, *,
    base_pay: Decimal, printed_gross: Decimal,
) -> str:
    """Word a gross miss beside a net miss: an amount off, on the wrong side, or several.

    The last three bullets of :func:`gross_refusals`' rule (rulings R-SAL99,
    R-SAL106, R-SAL111, R-SAL112, R-SAL119, R-SAL120; worded by R-SAL114 and
    R-SAL117).
    """
    if net_miss == gross_miss:
        if base_pay == printed_gross:
            totals_first = (
                f"{opening}.  Check the Gross Pay and Net Pay you typed.  If they're right,"
            )
            stub_base = base_pay - gross_miss
            if stub_base <= ZERO:
                return f"{totals_first} you entered extra pay this stub doesn't list.  Remove it."
            return (
                f"{totals_first} what base pay does the stub show?  ${stub_base:,.2f}: "
                f"you typed the Gross Pay into Base pay.  Type ${stub_base:,.2f} "
                f"there instead.  ${base_pay:,.2f}: you entered extra pay this stub "
                f"doesn't list.  Remove it."
            )
        return (
            f"{opening} (${abs(gross_miss):,.2f} apart), and your amounts are "
            f"${abs(net_miss):,.2f} apart from its Net Pay too.  One amount is wrong: "
            f"check Base pay and each earning."
        )
    if net_miss == 2 * gross_miss:
        if gross_miss > ZERO:
            return (
                f"{opening}: ${gross_miss:,.2f} more, and your amounts come to "
                f"${net_miss:,.2f} more than its Net Pay.  Is a deduction marked as "
                f"an earning?  Check the kind chosen beside each amount."
            )
        return (
            f"{opening}: ${-gross_miss:,.2f} less, and your amounts come to "
            f"${-net_miss:,.2f} less than its Net Pay.  Is an earning marked as a "
            f"deduction?  Check the kind chosen beside each amount."
        )
    return f"{opening} (${abs(gross_miss):,.2f} apart).  Check each amount against the stub."


def net_refusal(
    totals: StubTotals, printed: PrintedTotals, kinded: Iterable, *,
    includes_after_tax: bool,
) -> str:
    """Word why the stub's figures miss the net it prints.

    The printed-net check is ruling **R-SAL42**'s, and the door asks for these
    words only when the lines' net differs from the printed one over a
    complete set of taxes.  Its general words name the difference and send
    the owner to every figure.  **ruling#5392** gives words of their own to
    two slips an amount taxed but not paid to you invites.  Each leaves the
    gross exact, since the gross counts it either way, so only the net sees
    it, and each is asked only beside an exact gross (with the gross off too
    there are two mistakes or neither slip):

    * the amount entered as a taxable earning: the net is over by it.  Asked
      when the net is over by exactly an amount marked "Taxable earning", a
      line's or a one-off's, which the words quote.
    * the stub's line that takes the amount back out entered too, as a
      deduction: the net is short by exactly what is marked "Taxed, not paid
      to you".  Asked then, beside the other slip that makes the same pair:
      a taxable earning marked "Taxed, not paid to you" by mistake, when it
      is all that is marked so.

    Either pair also arises from a tax or a deduction typed off by the same
    amount, so both are worded as questions, and the first ends by sending
    the owner to every figure.

    Args:
        totals: What the stub's figures add up to.
        printed: The gross and net the stub prints.
        kinded: Every line figure and one-off of the stub, each with a
            ``paycheck_line_kind_id`` and an ``amount``, as
            :func:`~app.services.paycheck_calculator.stub_totals` takes them.
        includes_after_tax: The job's ``stub_gross_includes_after_tax``.

    Returns:
        The message.
    """
    net_miss = totals.net - printed.net
    opening = (
        f"The lines add up to ${totals.net:,.2f}, but the stub prints "
        f"${printed.net:,.2f} (a difference of ${abs(net_miss):,.2f})"
    )
    taxable = LABELS[PaycheckLineKindEnum.TAXABLE_EARNING]
    not_paid_label = LABELS[PaycheckLineKindEnum.IMPUTED_INCOME]
    gross_exact = checked_gross(totals, includes_after_tax=includes_after_tax) == printed.gross
    if gross_exact and net_miss > ZERO and net_miss in _marked_taxable(kinded):
        return (
            f"{opening}.  Is the ${net_miss:,.2f} you marked {taxable} paid to you?  "
            f"If the stub takes it back out after the deductions, choose "
            f"{not_paid_label} for it.  If it is paid to you, check each figure "
            f"against the stub."
        )
    not_paid = totals.pay.not_paid
    if gross_exact and not_paid > ZERO and net_miss == -not_paid:
        return (
            f"{opening}, the same as what you marked {not_paid_label}.  Did you also "
            f"enter the stub's line that takes it back out, as a deduction?  Remove "
            f"that line: the app already keeps it out of your Net Pay.  Or is it "
            f"paid to you?  Then choose {taxable} for it."
        )
    return f"{opening}.  Check each figure against the stub."


def _marked_taxable(kinded: Iterable) -> set[Decimal]:
    """Return the amounts of the figures marked "Taxable earning", lines and one-offs alike.

    Args:
        kinded: Figures with a ``paycheck_line_kind_id`` and an ``amount``.
            The door refuses a kind the ref cache does not hold before it
            words a refusal, so each id names a member.
    """
    return {
        figure.amount for figure in kinded
        if ref_cache.paycheck_line_kind_member(figure.paycheck_line_kind_id)
        is PaycheckLineKindEnum.TAXABLE_EARNING
    }


__all__ = [
    "SETTING_KEY",
    "checked_gross",
    "gross_counts",
    "gross_refusals",
    "net_refusal",
]
