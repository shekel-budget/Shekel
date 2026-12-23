"""
Shekel Budget App -- Card route package: what the Card terms form holds and says.

One form (``accounts/_card_terms_form.html``, developer ruling **R-CC24**) is
drawn four ways: blank for a card with no terms, filled from the terms in force
today, filled from the version an Edit button names, and again as it was sent
when its save is refused (step#6149, its Decision 14).  Every one is a
:class:`TermsForm`: the text of each control by name, wherever it came from, and
the refusal where there is one.  So the template asks each control one question,
what it holds, and no control asks whether this is a refusal.

**What the form says about itself is worked out from the day it holds and the
terms the card has**, never from which button opened it
(:attr:`TermsForm.corrects`): a save on a day the card's terms already start on
corrects that version, and one with no day the starting terms
(:func:`app.services.card_terms.set_terms`), so that is what the form says its
save will do.  A refused form is described the same way, with nothing carried
through the post to say what it was.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from app.jinja_filters import to_percent
from app.models.credit_card_params import CreditCardParams
from app.services.card_statement import statement_to_copy, terms_in_effect

#: The control that states the day the terms start, which the form of a card's
#: starting terms does not draw (**ruling#6321**, **ruling#6358**).
_DAY_CONTROL = "effective_date"

#: What the blank form holds: no cash back, a value rather than a missing one,
#: so the box is never sent empty by a card that has none.
_BLANK = {"cashback_rate": "0.00"}


@dataclass(frozen=True)
class RefusedSave:
    """Why a save was refused, as its form says it.

    Attributes:
        sentence: What the box above the controls says.
        errors: Each control at fault, by name, with its messages, drawn beside
            it; empty where the refusal is of no control.
    """

    sentence: str
    errors: Mapping[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class TermsForm:
    """The Card terms form as it is drawn.

    Attributes:
        values: What each control holds, by name.  A control with no entry is
            empty, but for the day's, which is then not drawn
            (:attr:`asks_the_day`).
        corrects: The version a save of the form as it stands corrects, or
            ``None`` where it would add one.
        refused: Why the save that sent these values was refused, or ``None``
            for a form that has not been sent.
    """

    values: Mapping[str, str]
    corrects: CreditCardParams | None
    refused: RefusedSave | None = None

    @property
    def asks_the_day(self) -> bool:
        """Whether the form draws "Effective from": it holds one, if a blank one."""
        return _DAY_CONTROL in self.values

    @property
    def is_a_first_save(self) -> bool:
        """Whether the form states starting terms the card does not have yet.

        Its two statement dates are then copied off a statement by the owner;
        every other form had them filled in from saved terms.
        """
        return self.corrects is None and not self.asks_the_day


def _day_of(version: CreditCardParams) -> str | None:
    """Return the day *version* starts as the form's control holds it, or ``None``.

    Args:
        version: One of the card's versions.

    Returns:
        The ISO date, or ``None`` for the starting terms, whose form holds none.
    """
    if version.effective_date is None:
        return None
    return version.effective_date.isoformat()


def _filled_from(
    versions: list[CreditCardParams], version: CreditCardParams, today: date,
) -> dict[str, str]:
    """Return what the controls hold for *version*'s terms, its day left out.

    Two of the seven terms are shown as the two statement dates that say them
    (:func:`~app.services.card_statement.statement_to_copy`), so an untouched
    form changes neither; rates are entered as percents (E-28); and a term that
    is not set is an empty control.

    Args:
        versions: The card's versions, *version* among them.
        version: The version the form starts from.
        today: The day the form is drawn.

    Returns:
        The text of each control but the day's.
    """
    statement = statement_to_copy(versions, version, today)
    return {
        "statement_closes_on": statement.closes.isoformat(),
        "payment_due_on": statement.due.isoformat(),
        "min_payment_percent": f"{to_percent(version.min_payment_percent):.2f}",
        "min_payment_floor": str(version.min_payment_floor),
        "cashback_rate": f"{to_percent(version.cashback_rate):.2f}",
        "auto_redeem_threshold": (
            "" if version.auto_redeem_threshold is None
            else str(version.auto_redeem_threshold)
        ),
        "credit_limit": (
            "" if version.credit_limit is None else str(version.credit_limit)
        ),
    }


def form_on_the_page(versions: list[CreditCardParams], today: date) -> TermsForm:
    """Return the form the card's page opens with.

    Blank for a card with no terms, with no day asked for (**ruling#6321**).
    Otherwise filled from the terms in force today with the day left blank, as
    the APR's is: a change of terms must name its day, and a filled-in one would
    turn a forgotten edit into a correction that re-cuts the past.

    Args:
        versions: The card's terms versions; empty for a dormant card.
        today: The page's day.

    Returns:
        The :class:`TermsForm`.
    """
    if not versions:
        return TermsForm(_BLANK, corrects=None)
    in_force = terms_in_effect(versions, today)
    return TermsForm(
        {_DAY_CONTROL: "", **_filled_from(versions, in_force, today)}, corrects=None,
    )


def form_correcting(
    versions: list[CreditCardParams], version: CreditCardParams, today: date,
) -> TermsForm:
    """Return the form a version's Edit button opens: that version's terms and day.

    Args:
        versions: The card's terms versions, *version* among them.
        version: The version to correct.
        today: The day the form is drawn.

    Returns:
        The :class:`TermsForm`, with no day control for the starting terms.
    """
    day = _day_of(version)
    held = {} if day is None else {_DAY_CONTROL: day}
    return TermsForm(
        {**held, **_filled_from(versions, version, today)}, corrects=version,
    )


def form_sent_back(
    versions: list[CreditCardParams], posted: Mapping[str, str], refused: RefusedSave,
) -> TermsForm:
    """Return a refused form again, every control holding what was sent.

    Args:
        versions: The card's terms versions as they stand, the refused save
            having written nothing.
        posted: The form as posted (``request.form``): raw text, which the
            template escapes.  What it holds besides the form's own controls
            (the CSRF token, an answered question about moved payments) is
            drawn by none.
        refused: Why.

    Returns:
        The :class:`TermsForm`.
    """
    day = posted.get(_DAY_CONTROL)
    return TermsForm(
        posted,
        corrects=next((each for each in versions if _day_of(each) == day), None),
        refused=refused,
    )
