"""The recurrence form harness: what a card does to the transfer form (CC-6).

Three things, each the browser's to decide, so rendered HTML cannot show them
(plan step credit_card:CC-6):

* **A repeat on each statement's due date** (task#2788).  Only a transfer
  into a configured card may repeat by it, so the form offers the unit exactly
  while the chosen destination has due dates: an option hidden by a script, a
  box that is read-only and still posts, and a selection the script must NOT
  move all look the same in rendered HTML.
* **The extra-payment sentence** (task#4046), shown exactly while the
  chosen destination is a card with a payment of its own.  A card whose terms
  are not set has that payment and no due dates, so it shows the sentence and
  is not offered the unit: the script reads the two facts apart.
* **The edit form of that payment** (task#4046), which renders no
  recurrence control: the script finds nothing to link, and a real
  ``FormData`` states neither a repeat nor a destination, which the update
  door would refuse.  Under ``VERIFY_WRITE=1`` it is saved as it opened, and
  its destination, its repeat and its rows read back unchanged.

Needs two cards on the database the app is pointed at, one with its terms set
and one without, and for the edit-form arm a stored repeat that is not a card's
own payment; each arm prints SKIPPED rather than passing on nothing.  Create
them through the app on a clone: each card on the new account form (its payment
is made with it), one's terms on its account page, then this form.
"""
import time
from urllib.parse import urlsplit

from _recurrence_form_closed_day import _check_closed_day
from _recurrence_form_kit import (
    CARD_PAYMENTS,
    NEWEST_TERMS,
    DEV_BASE_URL,
    MARK,
    POST_SPACING_SECONDS,
    _check,
    _may_write,
    _posted_intervals,
    _said,
    _select_unit_by_id,
    _selectable_unit,
    _settle,
    _sql,
    _unit_ids,
    _visible,
)

#: The label the unit's option carries (``recurrence._picker._UNIT_LABELS``).
DUE_DATES_LABEL = "statement due dates"

#: The extra-payment sentence's element on the transfer form.
EXTRA_PAYMENT_NOTE = "to-account-extra-payment"


def _owner_ids() -> dict[str, str | None]:
    """Return the session owner's accounts and definitions these drives use.

    Read off the database THE APP IS POINTED AT, for the owner of the oldest
    active definition, as ``_edit_form_ids`` reads its own.

    Returns:
        Each ``None`` when the copy holds no such row: ``card``, a card with
        its terms set; ``unset_card``, one without; ``non_card``, any other
        account; ``repeat``, a stored repeat on due dates that is not a card's
        own payment; ``payment``, a card's own payment.
    """
    owner = _sql(
        "SELECT user_id FROM budget.transfer_templates WHERE archived_on IS NULL "
        "ORDER BY id LIMIT 1"
    )
    if not owner:
        return dict.fromkeys(("card", "unset_card", "non_card", "repeat", "payment"))
    cards = (
        "SELECT a.id FROM budget.accounts a "
        "JOIN ref.account_types t ON t.id = a.account_type_id "
        f"WHERE a.user_id = {owner[0]} AND a.is_active AND t.has_revolving_credit"
    )
    terms = "(SELECT account_id FROM budget.credit_card_params)"
    card = _sql(f"{cards} AND a.id IN {terms} ORDER BY a.id LIMIT 1")
    unset_card = _sql(f"{cards} AND a.id NOT IN {terms} ORDER BY a.id LIMIT 1")
    non_card = _sql(
        f"SELECT id FROM budget.accounts WHERE user_id = {owner[0]} AND is_active "
        f"AND id NOT IN ({cards}) ORDER BY id LIMIT 1"
    )
    repeat = _sql(
        "SELECT t.id FROM budget.transfer_templates t "
        "JOIN budget.recurrence_rules r ON r.transfer_template_id = t.id "
        f"JOIN {NEWEST_TERMS} s ON s.rule_id = r.id "
        "JOIN ref.recurrence_units u ON u.id = s.unit_id "
        f"WHERE t.user_id = {owner[0]} AND t.archived_on IS NULL AND u.name = 'due_date' "
        f"AND t.id NOT IN {CARD_PAYMENTS} ORDER BY t.id LIMIT 1"
    )
    payment = _sql(
        f"SELECT id FROM budget.transfer_templates WHERE user_id = {owner[0]} "
        f"AND archived_on IS NULL AND id IN {CARD_PAYMENTS} ORDER BY id LIMIT 1"
    )
    return {
        "card": card[0] if card else None,
        "unset_card": unset_card[0] if unset_card else None,
        "non_card": non_card[0] if non_card else None,
        "repeat": repeat[0] if repeat else None,
        "payment": payment[0] if payment else None,
    }


def _choose_destination(page, account_id: str) -> None:
    """Choose the destination, firing the change the script listens for.

    Args:
        page: The Playwright page.
        account_id: The account to choose.
    """
    page.select_option("#to_account_id", account_id)
    _settle(page)


def _posted_units(page) -> list[str]:
    """Return every value the form would post under ``recurrence_unit``."""
    return page.evaluate(
        """() => new FormData(document.getElementById('recurrence_unit').form)
                 .getAll('recurrence_unit')"""
    )


def _interval_read_only(page) -> bool:
    """Return whether the interval box refuses typing."""
    return page.evaluate("() => document.getElementById('interval_n').readOnly")


def _drive_the_extra_payment_sentence(
    page, ids: dict[str, str | None], units: dict[str, str],
) -> None:
    """Grade the sentence against the destination, with no repeat chosen.

    Nothing here is paced: the script re-links as the choice changes and
    fetches no preview until a repeat is chosen, so these checks spend none of
    the preview's hourly limit (``_recurrence_form_kit.FIELD_SPACING_MS``).

    Args:
        page: On the transfer create form, with no unit chosen.
        ids: :func:`_owner_ids`'s answer, with a card and a non-card.
        units: The form's offered units.
    """
    for label, account_id, shown in (
            ("beside a non-card", ids["non_card"], False),
            ("beside a card with its own payment", ids["card"], True),
            ("back on the non-card", ids["non_card"], False),
            ("on the card again", ids["card"], True)):
        page.select_option("#to_account_id", account_id)
        _check(f"{label} the extra-payment sentence is {'shown' if shown else 'hidden'}",
               _visible(page, EXTRA_PAYMENT_NOTE) is shown,
               f"visible={_visible(page, EXTRA_PAYMENT_NOTE)}")
    words = page.inner_text(f"#{EXTRA_PAYMENT_NOTE}")
    _check("it says the transfer is an extra payment",
           "A transfer into a card is an extra payment" in words, words)

    if ids["unset_card"] is None:
        print("   SKIPPED (a card with no terms): every card here has its terms set")
        return
    page.select_option("#to_account_id", ids["unset_card"])
    _check("a card with no terms set shows the sentence: it has a payment",
           _visible(page, EXTRA_PAYMENT_NOTE) is True)
    _check("and is not offered the unit: it has no due dates",
           _selectable_unit(page, units, DUE_DATES_LABEL) is None)


def _drive_the_offer(page, ids: dict[str, str | None], units: dict[str, str]) -> None:
    """Grade the offer against the destination, the fixed interval and the rows.

    Args:
        page: On the transfer create form.
        ids: :func:`_owner_ids`'s answer, with a card and a non-card.
        units: The form's offered units.
    """
    due_dates = units[DUE_DATES_LABEL]
    _choose_destination(page, ids["non_card"])
    _check("beside a non-card the unit is not on offer",
           _selectable_unit(page, units, DUE_DATES_LABEL) is None)
    _check("beside a non-card with nothing chosen no sentence shows",
           not _visible(page, "unit-needs-a-card"))

    _choose_destination(page, ids["card"])
    _check("beside a configured card the unit is on offer",
           _selectable_unit(page, units, DUE_DATES_LABEL) == due_dates)

    # A typed interval comes back when the unit that fixed it is left.
    _select_unit_by_id(page, units["months"])
    page.fill("#interval_n", "3")
    _settle(page)
    _select_unit_by_id(page, due_dates)
    _check("the interval box is fixed at 1 and posts it",
           _interval_read_only(page) and _posted_intervals(page) == ["1"],
           f"read-only={_interval_read_only(page)} posted={_posted_intervals(page)}")
    placements = page.evaluate(
        """() => Array.from(document.getElementById('recurrence_placement').options)
                 .filter(o => !o.hidden && !o.disabled).map(o => o.textContent.trim())"""
    )
    _check("one funding choice: the paycheck covering the date",
           placements == ["The paycheck that covers the date"], str(placements))
    _check("the funding row stays on screen, explaining itself",
           _visible(page, "field-placement"))
    _check("no per-month ceiling beside it", not _visible(page, "field-max-per-month"))
    _check("no 'repeating on' day beside it", not _visible(page, "field-nominal-day"))
    help_text = page.inner_text("#starts-on-help")
    _check("Starts on says what the date means for this unit",
           "next statement due date" in help_text, help_text)
    _check("no sentence beside a card", not _visible(page, "unit-needs-a-card"))
    _check_closed_day(page, "into a card", False)
    preview = page.inner_text("#recurrence-preview")
    _check("the preview lists the paychecks covering the dates",
           "occurrences" in preview, preview)

    # Moved off a card, the choice stays and says why it cannot be saved.
    _choose_destination(page, ids["non_card"])
    _check("the chosen unit is NOT moved when the destination stops being a card",
           page.input_value("#recurrence_unit") == due_dates
           and _posted_units(page) == [due_dates],
           f"posted={_posted_units(page)}")
    _check("the sentence says why", _visible(page, "unit-needs-a-card"))

    _select_unit_by_id(page, units["months"])
    _check("leaving the unit retires its option",
           _selectable_unit(page, units, DUE_DATES_LABEL) is None)
    _check("leaving the unit retires the sentence",
           not _visible(page, "unit-needs-a-card"))
    _check("leaving the unit hands the box and its typed interval back",
           not _interval_read_only(page) and _posted_intervals(page) == ["3"],
           f"read-only={_interval_read_only(page)} posted={_posted_intervals(page)}")
    _check_closed_day(page, "into a non-card", True)


def _drive_the_edit_form(page, repeat_id: str, due_dates: str) -> None:
    """Grade that an edit form opens on its stored repeat, as an extra payment.

    Args:
        page: The Playwright page.
        repeat_id: A stored repeat on due dates.
        due_dates: The unit's ref id.
    """
    page.goto(f"{DEV_BASE_URL}/transfers/{repeat_id}/edit",
              wait_until="domcontentloaded")
    _settle(page)
    _check("an edit form preselects a stored repeat",
           _posted_units(page) == [due_dates], str(_posted_units(page)))
    _check("its interval box is fixed and posts 1",
           _interval_read_only(page) and _posted_intervals(page) == ["1"],
           f"posted={_posted_intervals(page)}")
    _check("it opens saying it is an extra payment into its card",
           _visible(page, EXTRA_PAYMENT_NOTE) is True)


def _payment_image(payment_id: str) -> list[str]:
    """Return what an unchanged save must leave: the payment's card, repeat and rows.

    Args:
        payment_id: The card payment's definition.

    Returns:
        The destination and the whole stored rule with each set of its terms, then each live row's
        paycheck and date.
    """
    return _sql(
        "SELECT t.to_account_id, to_jsonb(r), to_jsonb(s) FROM budget.transfer_templates t "
        "JOIN budget.recurrence_rules r ON r.transfer_template_id = t.id "
        "JOIN budget.recurrence_stretches s ON s.rule_id = r.id "
        f"WHERE t.id = {int(payment_id)} ORDER BY s.from_place"
    ) + _sql(
        "SELECT pay_period_id, due_date FROM budget.transfers "
        f"WHERE transfer_template_id = {int(payment_id)} AND NOT is_deleted "
        "ORDER BY pay_period_id, due_date"
    )


def _drive_the_card_payments_form(
    page, payment_id: str, recurrence_names: set[str],
) -> None:
    """Grade the edit form of a card's own payment, and save it as it opened.

    Its destination and its repeat are set on the card's page, and the update
    door refuses a submission stating either, so the form must state neither
    (:data:`~app.routes.transfers._helpers.CARD_PAYMENT_REPEAT_IS_SET_ON_ITS_CARD`).

    Args:
        page: The Playwright page.
        payment_id: A card's own payment.
        recurrence_names: The name of every recurrence control the transfer
            create form renders.
    """
    page.goto(f"{DEV_BASE_URL}/transfers/{payment_id}/edit",
              wait_until="domcontentloaded")
    _check("a card payment's form has no repeat control",
           page.locator("#recurrence_unit").count() == 0)
    _check("it says how the payment repeats, and where that is set",
           page.inner_text("#card-payment-repeat").strip() != ""
           and "own payment, so when it is paid is set on"
           in page.inner_text("#card-payment-repeat-help"),
           page.inner_text("#card-payment-repeat-help"))
    _check("its destination is disabled, saying it pays that card only",
           page.locator("#to_account_id").is_disabled()
           and "pays that card only" in page.inner_text("#to-account-help"),
           page.inner_text("#to-account-help"))
    _check("it is not called an extra payment: it is the card's own",
           page.locator(f"#{EXTRA_PAYMENT_NOTE}").count() == 0)
    posted = set(page.evaluate(
        """() => Array.from(
               new FormData(document.getElementById('to_account_id').form).keys())"""
    ))
    _check("precondition: the create form's repeat controls were read",
           {"recurrence_unit", "starts_on", "recurrence_end_mode"} <= recurrence_names,
           str(sorted(recurrence_names)))
    _check("it posts its name, no destination and no part of a repeat",
           "name" in posted
           and not posted & (recurrence_names | {"to_account_id"}),
           str(sorted(posted)))

    if not _may_write("a card payment saved as it opened"):
        return
    before = _payment_image(payment_id)
    with page.expect_navigation():
        page.click("form:has(#to_account_id) button[type=submit]")
    said = _said(page)
    _check("saved as it opened, it lands on the Recurring page",
           urlsplit(page.url).path == "/templates", f"{page.url}; it said: {said}")
    _check("and says it was updated", "updated." in said, said)
    after = _payment_image(payment_id)
    _check("its card, its repeat and its rows are as they were",
           len(before) > 1 and after == before,
           f"{len(before)} -> {len(after)} lines; differ: "
           f"{sorted(set(before) ^ set(after))[:4]}")
    time.sleep(POST_SPACING_SECONDS)


def _drive_the_refusal(context, page, ids: dict[str, str | None], due_dates: str) -> None:
    """Grade the door behind the affordance: a crafted POST into a non-card.

    Args:
        context: The Playwright browser context, whose request client posts.
        page: On the transfer create form, read for the controls it posts.
        ids: :func:`_owner_ids`'s answer.
        due_dates: The unit's ref id.
    """
    form = page.evaluate(
        """() => Object.fromEntries(
               new FormData(document.getElementById('recurrence_unit').form))"""
    )
    # Both accounts are named (step#5006).  From opens on the owner's primary
    # account, which can be the very non-card posted as To, and one account on
    # both sides is refused for that and not for the unit.
    source = page.evaluate(
        """(destination) => Array.from(
               document.getElementById('from_account_id').options
           ).map(o => o.value).find(v => v && v !== destination)""",
        ids["non_card"],
    )
    if source is None:
        print("   SKIPPED  the refusal: this owner has one account a transfer may leave")
        return
    response = context.request.post(
        f"{DEV_BASE_URL}/transfers",
        form={
            **form,
            "name": f"{MARK}-DUE-DATES",
            "amount": "1.00",
            "from_account_id": source,
            "to_account_id": ids["non_card"],
            "recurrence_unit": due_dates,
            "interval_n": "1",
        },
        headers={"Referer": f"{DEV_BASE_URL}/transfers/new"},
    )
    _check("the door refuses it in plain words",
           "so it has no statement due dates" in response.text(),
           f"status={response.status}")
    made = _sql("SELECT count(*) FROM budget.transfer_templates "
                f"WHERE name LIKE '{MARK}-DUE-DATES%'")[0]
    _check("the refusal wrote nothing", made == "0", f"{made} rows")
    time.sleep(POST_SPACING_SECONDS)


def _drive_card_destination(context, page) -> None:
    """Grade what a card does to both forms.

    Args:
        context: The Playwright browser context.
        page: The Playwright page.
    """
    print("\n=== a card: the due-date repeat, the extra payment, its own payment ===")
    page.goto(f"{DEV_BASE_URL}/templates/new", wait_until="domcontentloaded")
    _settle(page)
    _check("the transaction form never offers the unit",
           DUE_DATES_LABEL not in _unit_ids(page), str(_unit_ids(page)))

    page.goto(f"{DEV_BASE_URL}/transfers/new", wait_until="domcontentloaded")
    _settle(page)
    units = _unit_ids(page)
    _check("the transfer form's control carries the unit", DUE_DATES_LABEL in units,
           str(units))
    recurrence_names = set(page.evaluate(
        """() => Array.from(document.querySelectorAll('.form-section--accent [name]'))
                 .map(control => control.name)"""
    ))
    ids = _owner_ids()
    if ids["card"] is None or ids["non_card"] is None:
        print("   SKIPPED  the offer: this database holds no configured card")
    else:
        _drive_the_extra_payment_sentence(page, ids, units)
        _drive_the_offer(page, ids, units)
        _drive_the_refusal(context, page, ids, units[DUE_DATES_LABEL])
    if ids["repeat"] is None:
        print("   SKIPPED  the edit form: this database holds no stored repeat")
    else:
        _drive_the_edit_form(page, ids["repeat"], units[DUE_DATES_LABEL])
    if ids["payment"] is None:
        print("   SKIPPED  a card payment's form: this database holds no card payment")
    else:
        _drive_the_card_payments_form(page, ids["payment"], recurrence_names)
