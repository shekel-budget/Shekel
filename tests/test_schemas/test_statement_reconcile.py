"""What the RECONCILE page's form submits, and what the schemas make of it.

Plan step **bank_import:X-gj-1b**.  The readers under test move a browser's
body into the payloads :class:`~app.schemas.validation.statements
.StatementBatchSchema` and :class:`~app.schemas.validation.statements
.StatementMatchSchema` already grade -- so what is asserted here is the FORM's
own contract, and never a second set of money rules.

**The load-bearing case is the one that posts a whole rendered page with
nothing pressed.**  Ruling **R-HS** pre-fills a justified suggestion and then
says *an untouched card is not submitted*, and those two can only both hold
because the reader keys on the card's own act, which every card is drawn
without.
"""

from datetime import date
from decimal import Decimal

import pytest
from marshmallow import ValidationError
from werkzeug.datastructures import MultiDict

from app.schemas.validation.statement_reconcile import (
    reconcile_match_payload,
    reconcile_payload,
)
from app.schemas.validation.statements import StatementBatchSchema
from app.services.statement_match import (
    LoanMonthAnswer,
    ReviewedLine,
    ReviewedRow,
    RowKind,
)
from tests._empty import EMPTY_LIST, EMPTY_TUPLE


def _form(pairs):
    """Return *pairs* as the ``MultiDict`` a request carries."""
    return MultiDict(pairs)


class TestACardDoesWhatItsActSays:
    """Rulings **R-FP** and **R-HS**, at the grain of the reader."""

    def test_a_pre_filled_destination_alone_is_not_an_act(self):
        """The whole reason this reader exists beside the retired
        ``batch_payload``.

        On the review queue the destination select WAS the tick, so a rule's
        remembered destination may not arrive selected.  Here it does, and
        the act is the tick -- so a card nobody edited or pressed, whose act
        is the blank one, contributes nothing.
        """
        payload, silent = reconcile_payload(_form([
            ("act-7", ""),
            ("tab-7", "add"),
            ("destination-7", "42"),
            ("envelope_name-7", "Lowe's"),
            ("category_id-7", "3"),
        ]))

        assert payload == {
            "matches": [], "creations": [], "incomes": [], "skips": [],
            "bill_charges": [], "transfers": [],
        }
        assert silent == EMPTY_TUPLE

    def test_a_pressed_add_card_becomes_a_creation(self):
        """The same body with ADD its act."""
        payload, silent = reconcile_payload(_form([
            ("act-7", "add"),
            ("destination-7", "42"),
            ("envelope_name-7", "Lowe's"),
            ("category_id-7", "3"),
        ]))

        assert payload["creations"] == [{
            "line_id": "7", "destination": "42",
            "envelope_name": "Lowe's", "category_id": "3",
        }]
        assert silent == EMPTY_TUPLE

    def test_a_pressed_match_card_becomes_a_match_with_its_rows(self):
        """One card, its line AS THE SCREEN SHOWED IT, and the rows ticked.

        The line travels as the card's own ``line-<line>`` token (plan step
        ``bank_import:X-f6b-2``, ruling **bank_import:R-BI14**) and never
        as the key: the key locates the card's controls, the token is the
        line's identity and reviewed day as one value.
        """
        payload, _ = reconcile_payload(_form([
            ("act-7", "match"),
            ("line-7", "7:2026-06-10"),
            ("rows-7", "transaction:1:100.00:2"),
            ("rows-7", "transaction:2:2473.38:2"),
            ("consent-7", "0.04@transaction:2:2473.38:2"),
        ]))

        assert payload["matches"] == [{
            "line": "7:2026-06-10",
            "rows": ["transaction:1:100.00:2", "transaction:2:2473.38:2"],
            "consent": "0.04@transaction:2:2473.38:2",
        }]

    def test_a_match_card_carrying_no_line_token_names_no_line(self):
        """Fail closed: a page drawn before the token posts none.

        The reader does not fall back to the key -- that would submit a
        line nobody reviewed under a day nobody saw -- so the item names no
        line and the door refuses it as an empty side.
        """
        payload, _ = reconcile_payload(_form([
            ("act-7", "match"),
            ("rows-7", "transaction:1:100.00:2"),
        ]))

        assert payload["matches"] == [{"rows": ["transaction:1:100.00:2"]}]

    def test_a_pressed_income_card_becomes_an_income(self):
        """Ruling **bank_import:R-GW**: one id and nothing to unpack."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", "income"),
        ]))

        assert payload["incomes"] == [{"line_id": "7"}]
        assert payload["creations"] == EMPTY_LIST

    def test_a_line_put_with_a_paid_bill_is_that_bills_charge(self):
        """step#8039: the bill's id, and no purchase."""
        payload, silent = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", "bill:42"),
        ]))

        assert payload["bill_charges"] == [{"line_id": "7", "transaction_id": "42"}]
        assert payload["creations"] == EMPTY_LIST
        assert silent == EMPTY_TUPLE

    @pytest.mark.parametrize("bill", ["", "-3", "042", "x", "42 "])
    def test_a_bill_no_page_named_is_refused(self, bill):
        """The door never sees an id ``RowId`` would not take."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", f"bill:{bill}"),
        ]))

        with pytest.raises(ValidationError):
            StatementBatchSchema().load(payload)


class TestAnAddCardCarriesWhatItShowed:
    """The line as shown, and the rows the owner answered are not it (ruling#5151)."""

    _ROWS = "purchase:4:-50.00:1,transaction:9:-180.00:3"

    @pytest.mark.parametrize(("destination", "kind"), [
        ("42", "creations"), ("income", "incomes"), ("bill:42", "bill_charges"),
    ])
    def test_each_add_arm_carries_the_line_and_the_rows(self, destination, kind):
        """The box's one value comes apart into one row each."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("line-7", "7:2026-06-10"),
            ("destination-7", destination), ("separate-7", self._ROWS),
        ]))

        [item] = StatementBatchSchema().load(payload)[kind]

        assert item["reviewed_line"] == ReviewedLine(
            line_id=7, happened_on=date(2026, 6, 10),
        )
        assert item["separate_from"] == [
            ReviewedRow(
                kind=RowKind.PURCHASE, row_id=4,
                cash_amount=Decimal("-50.00"), version_id=1,
            ),
            ReviewedRow(
                kind=RowKind.TRANSACTION, row_id=9,
                cash_amount=Decimal("-180.00"), version_id=3,
            ),
        ]

    @pytest.mark.parametrize(("destination", "kind"), [
        ("42", "creations"), ("income", "incomes"), ("bill:42", "bill_charges"),
    ])
    def test_an_unticked_box_costs_no_other_act_its_place_in_the_pass(
        self, destination, kind,
    ):
        """What one card did not answer is the door's to refuse, for that card.

        A schema error refuses the whole payload, so the pass must still LOAD
        with the answer and the line's own token both missing, beside a match
        that has nothing wrong with it.
        """
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", destination),
            ("act-8", "match"), ("line-8", "8:2026-06-10"),
            ("rows-8", "transaction:1:-100.00:2"),
        ]))

        loaded = StatementBatchSchema().load(payload)

        [item] = loaded[kind]
        assert "reviewed_line" not in item
        assert "separate_from" not in item
        assert len(loaded["matches"]) == 1

    def test_a_value_no_page_wrote_is_refused(self):
        """A row list with one row that does not read is not read as fewer."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", "42"),
            ("separate-7", "purchase:4:-50.00:1,purchase:NaN"),
        ]))

        errors = StatementBatchSchema().validate(payload)

        assert "separate_from" in errors["creations"][0]


class TestAPressIsNeverLeftUnanswered:
    """A card pressed with nothing picked is REPORTED rather than dropped.

    It is reachable from a browser, so it may not be a pass-level refusal
    (**R-FZ(a)**, which would cost every other card on the page) and it may not
    be silent.
    """

    def test_an_add_with_no_destination_chosen_is_named(self):
        """The ADD tab's own button, pressed before the select was moved."""
        payload, silent = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", ""),
        ]))

        assert payload == {
            "matches": [], "creations": [], "incomes": [], "skips": [],
            "bill_charges": [], "transfers": [],
        }
        assert silent == ("7",)

    def test_a_transfer_with_no_account_picked_is_named(self):
        """The Transfer pane's picker opens on no account (**R-HS**).

        Its button pressed before it was moved names no act, and it gets an answer
        rather than silence, as ADD's with no destination does above.

        *It graded TRANSFER as a verb with no door, and SKIP with it until
        plan step ``bank_import:X-gj-4b``*; step#5047 lit TRANSFER (task#5274,
        the developer's word 2026-12-21), and a card pressed on it with an
        account is graded by ``TestTheTRANSFERVerbReachesTheSchema``.
        """
        payload, silent = reconcile_payload(_form([
            ("act-7", "transfer"),
        ]))

        assert payload == {
            "matches": [], "creations": [], "incomes": [], "skips": [],
            "bill_charges": [], "transfers": [],
        }
        assert silent == ("7",)

    def test_an_act_that_is_no_verb_is_named(self):
        """A card draws no such button, so this is a crafted body."""
        _, silent = reconcile_payload(_form([("act-7", "keep")]))

        assert silent == ("7",)


class TestTheOrderIsTheBankLinesAndNotTheFieldNames:
    """The receipt this order becomes is meant to read down the page."""

    def test_line_100_does_not_sort_between_10_and_2(self):
        """Lexical order put line 100 between 10 and 2 once already."""
        payload, _ = reconcile_payload(_form([
            ("act-100", "add"), ("destination-100", "1"),
            ("act-2", "add"), ("destination-2", "1"),
            ("act-10", "add"), ("destination-10", "1"),
        ]))

        assert [item["line_id"] for item in payload["creations"]] == [
            "2", "10", "100",
        ]

    @pytest.mark.parametrize("second", ("add", "skip"))
    def test_a_repeated_act_names_its_line_once(self, second):
        """A crafted body cannot make one card into two acts."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("act-7", second), ("destination-7", "1"),
        ]))

        assert len(payload["creations"]) == 1
        assert payload["skips"] == EMPTY_LIST

    @pytest.mark.parametrize("tab", ("match", "add", "transfer", "skip"))
    def test_the_tab_a_card_is_left_on_is_not_its_act(self, tab):
        """Josh's ruling#7666: looking at another tab changes nothing.

        An ADD already pressed stays one with any tab showing: the tab was the
        act of a card once, so a look at MATCH turned the ADD into a match.
        """
        payload, silent = reconcile_payload(_form([
            ("act-7", "add"), ("tab-7", tab), ("destination-7", "42"),
        ]))

        assert [item["destination"] for item in payload["creations"]] == ["42"]
        assert payload["matches"] == payload["skips"] == payload["transfers"] == EMPTY_LIST
        assert silent == EMPTY_TUPLE

    @pytest.mark.parametrize("token, why", [
        ("\N{SUPERSCRIPT TWO}", "isdigit() is True and int() raises"),
        ("\N{ARABIC-INDIC DIGIT ONE}\N{ARABIC-INDIC DIGIT TWO}",
         "a non-ASCII digit script int() DOES convert, to another id"),
        ("9" * 4301, "past CPython's 4,300-digit conversion limit"),
    ])
    def test_a_line_that_str_isdigit_accepts_does_not_raise(self, token, why):
        """The same tolerance ``order_token_key`` gives every other reader.

        **All three arms, because only one of them reaches the length
        clause.**  ``str.isdigit()`` is true for 888 characters, 128 of which
        make ``int()`` raise, and true for a digit run longer than CPython will
        convert -- so
        :func:`~app.schemas.validation._helpers.order_token_key` guards on
        ``is_ascii_digits(raw) and len(raw) <= MAX_ORDER_DIGITS``, and
        ``app/error_handlers.py`` registers no ``ValueError`` arm.  A body
        carrying ``act-999...9`` past that limit would be an unhandled 500 on
        the door that applies a whole pass.

        *These three rode the retired ``batch_payload``'s ``apply`` key until
        plan step ``bank_import:X-gi-3``, whose first draft deleted them with
        it and left only the superscript arm covered -- so the LENGTH clause,
        and the non-ASCII script ``int()`` silently converts to a DIFFERENT
        id, were graded by nothing.  Adversarial review 2026-09-06.  This is
        the live reader's own key, which is where the guard now has to hold.*

        Args:
            token: A spelling ``str.isdigit`` accepts.
            why: What is wrong with it, for the failure message.
        """
        payload, silent = reconcile_payload(_form([(f"act-{token}", "add")]))

        assert payload == {
            "matches": [], "creations": [], "incomes": [], "skips": [],
            "bill_charges": [], "transfers": [],
        }, why
        assert silent == (token,), why


class TestWhatTheReadersHandTheSchemasIsWhatTheSchemasGrade:
    """The readers validate nothing; the schemas refuse everything."""

    def test_a_forged_destination_is_the_schema_s_refusal(self):
        """A destination that names no row is graded where ids are."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", "007"),
        ]))

        assert StatementBatchSchema().validate(payload)

    def test_a_well_formed_pass_loads(self):
        """The ordinary body, through the door's own grader."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "add"), ("destination-7", "42"),
            ("envelope_name-7", "Lowe's"), ("category_id-7", "3"),
        ]))

        loaded = StatementBatchSchema().load(payload)

        assert loaded["creations"][0]["line_id"] == 7
        assert loaded["creations"][0]["destination"] == 42


class TestTheMatchReaderIsSharedByThePassAndThePanel:
    """Two callers, one reading of one body.

    The panel prices what is ticked and the pass applies it, so the figure on
    screen and the figure the door compares against are one derivation.
    """

    def test_an_untouched_consent_is_omitted_rather_than_sent_as_empty(self):
        """The schema's own ``load_default`` is the one statement of absence.

        The panel renders the scriptless box ``value=""`` and ``disabled`` in
        lockstep, so a browser cannot send one -- but a body that does must
        not 400 the whole pass over a field nobody filled in.
        """
        item = reconcile_match_payload(
            _form([("rows-7", "transaction:1:100.00:2"), ("consent-7", "")]),
            "7",
        )

        assert "consent" not in item

    def test_it_reads_the_same_fields_the_pass_does(self):
        """One reader, so the two cannot disagree about a card's rows."""
        body = _form([
            ("act-7", "match"),
            ("rows-7", "transaction:1:100.00:2"),
            ("consent-7", "0.04"),
        ])

        assert reconcile_payload(body)[0]["matches"] == [
            reconcile_match_payload(body, "7"),
        ]


class TestTheSKIPVerbReachesTheSchema:
    """Plan step ``bank_import:X-gj-4b``, ruling **bank_import:R-JG**.

    The fourth act class on the wire.  A card whose act is SKIP
    submits its verb and nothing else, because a skip is filed against no
    container and no row -- so what these cases grade is that the reader turns
    that into an ITEM rather than into a silent drop.
    """

    def test_a_pressed_card_on_skip_becomes_a_skip_item(self):
        """SKIP's button, pressed."""
        payload, silent = reconcile_payload(_form([
            ("act-7", "skip"),
        ]))

        assert payload["skips"] == [{"line_id": "7"}]
        assert payload["matches"] == EMPTY_LIST
        assert payload["creations"] == EMPTY_LIST
        assert payload["incomes"] == EMPTY_LIST
        assert silent == EMPTY_TUPLE

    def test_a_card_only_looked_at_on_skip_submits_nothing(self):
        """Ruling **R-HS**: the button is the consent, and the tab is not.

        Every card renders all four tabs, so a body carrying ``tab-7=skip``
        with a blank act is what an owner who opened a card, looked at the
        SKIP tab and left it alone actually sends.
        """
        payload, silent = reconcile_payload(_form([("act-7", ""), ("tab-7", "skip")]))

        assert payload["skips"] == EMPTY_LIST
        assert silent == EMPTY_TUPLE

    def test_a_skip_is_not_reported_as_a_press_with_no_act(self):
        """FIRING CONTROL against the arm this verb used to fall through to.

        Before the verb was lit, a card pressed on SKIP produced no item and was
        reported as pressed with nothing picked -- false of an owner who chose.
        """
        _, silent = reconcile_payload(_form([
            ("act-7", "skip"),
        ]))

        assert silent == EMPTY_TUPLE, (
            "a card pressed on SKIP was reported as naming no act, which is the "
            "sentence that is false of an owner who chose the verb"
        )

    def test_the_batch_schema_loads_what_this_reader_produced(self):
        """The loop neither half closes alone: a Jinja field name, this
        reader's key and a Marshmallow field name have no compile-time
        relationship."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "skip"),
        ]))

        loaded = StatementBatchSchema().load(payload)

        assert loaded["skips"] == [{"line_id": 7}]

    def test_a_forged_line_id_is_refused_by_the_schema(self):
        """The one thing :class:`StatementSkipSchema` exists for: the door
        never sees an id ``RowId`` would not take."""
        payload, _ = reconcile_payload(_form([
            ("act--3", "skip"),
        ]))

        errors = StatementBatchSchema().validate(payload)

        assert "skips" in errors


class TestTheBOUNDCountsSkipsToo:
    """The ceiling is on the SUM over every act class, stated ONCE.

    Plan step ``bank_import:X-gj-4b``.  Four lists each carrying their own
    ceiling would admit FOUR TIMES what the bound says, which is the defect
    ``StatementBatchSchema`` records a per-list ``Length`` having been.  *An
    earlier draft of this paragraph said "twice again" and contradicted the
    comment it mirrors.*
    Built through :func:`reconcile_payload` rather than by hand, so what is
    graded is what the page can actually submit.
    """

    def test_a_skip_only_pass_over_the_ceiling_is_refused(self):
        """FIRING CONTROL: drop ``skips`` from the sum and this passes."""
        pairs = []
        for line_id in range(1, 502):
            pairs += [(f"act-{line_id}", "skip")]
        payload, _ = reconcile_payload(_form(pairs))

        errors = StatementBatchSchema().validate(payload)

        assert "501 answers at once" in str(errors)

    def test_skips_and_deposits_are_bounded_together(self):
        """The sum, across two act classes that reach different doors."""
        pairs = []
        for line_id in range(1, 301):
            pairs += [(f"act-{line_id}", "skip")]
        for line_id in range(1000, 1300):
            pairs += [
                (f"act-{line_id}", "add"),
                (f"destination-{line_id}", "income"),
            ]
        payload, _ = reconcile_payload(_form(pairs))

        errors = StatementBatchSchema().validate(payload)

        assert len(payload["skips"]) == 300
        assert len(payload["incomes"]) == 300
        assert "600 answers at once" in str(errors)

    def test_a_pass_at_the_ceiling_still_loads(self):
        """The bound is a ceiling, not an off-by-one."""
        pairs = []
        for line_id in range(1, 501):
            pairs += [(f"act-{line_id}", "skip")]
        payload, _ = reconcile_payload(_form(pairs))

        loaded = StatementBatchSchema().load(payload)

        assert len(loaded["skips"]) == 500


class TestTheTRANSFERVerbReachesTheSchema:
    """task#5274 of step#5047: the Transfer pane's controls, on the wire.

    A card pressed on TRANSFER submits the account its picker names, the box
    saying the line is separate from the transfers it may be, and a loan's
    month.  What these grade is the reader's key against the schema's field
    names, which no compile-time relationship ties together.
    """

    def test_a_pressed_card_with_an_account_becomes_a_transfer_item(self):
        """The account is the one value the pane asks for."""
        payload, silent = reconcile_payload(_form([
            ("act-7", "transfer"), ("other_account-7", "42"),
        ]))

        assert payload["transfers"] == [
            {"line_id": "7", "other_account_id": "42"},
        ]
        assert payload["creations"] == EMPTY_LIST and payload["skips"] == EMPTY_LIST
        assert silent == EMPTY_TUPLE

    def test_a_card_left_out_submits_nothing_of_its_transfer(self):
        """Ruling **R-HS**: the act is the consent, and the picker is not.

        Leave out clears a card's act and nothing it was filled in with.
        """
        payload, silent = reconcile_payload(_form([
            ("act-7", ""), ("tab-7", "transfer"), ("other_account-7", "42"),
        ]))

        assert payload["transfers"] == EMPTY_LIST
        assert silent == EMPTY_TUPLE

    @pytest.mark.parametrize("token,installment", (
        ("2026-02-22", date(2026, 2, 22)), ("principal", None),
    ))
    def test_the_batch_schema_loads_the_loan_month_the_pane_wrote(
        self, token, installment,
    ):
        """Both answers the pane's radio can send read back as what it showed."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "transfer"), ("other_account-7", "42"),
            ("loan_month-7", token),
        ]))

        (loaded,) = StatementBatchSchema().load(payload)["transfers"]

        assert loaded["line_id"] == 7
        assert loaded["other_account_id"] == 42
        assert loaded["loan_month"] == LoanMonthAnswer(installment=installment)
        assert loaded["loan_month"].token == token

    @pytest.mark.parametrize("token", ("2026-2-22", "Principal", "", "22"))
    def test_a_loan_month_no_page_wrote_is_refused(self, token):
        """Only what :attr:`LoanMonthAnswer.token` spells is read."""
        with pytest.raises(ValidationError):
            StatementBatchSchema().load({
                "matches": [], "creations": [], "incomes": [], "skips": [],
                "transfers": [{
                    "line_id": "7", "other_account_id": "42",
                    "loan_month": token,
                }],
            })

    def test_a_forged_account_id_is_refused_by_the_schema(self):
        """The door never sees an id ``RowId`` would not take."""
        payload, _ = reconcile_payload(_form([
            ("act-7", "transfer"), ("other_account-7", "-3"),
        ]))

        with pytest.raises(ValidationError):
            StatementBatchSchema().load(payload)
