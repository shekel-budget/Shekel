"""A malformed open never outlives the door, a ticked row stays rendered, the dates a human
verifies by, and the hero's records line.
"""

import re
from datetime import date, timedelta

import pytest
from werkzeug.datastructures import MultiDict

from app.enums import SettledDayBasisEnum, StatementBalanceEvidenceEnum
from app.models.transaction_entry import TransactionEntry
from app.services import pay_calendar
from tests.test_routes._statement_forms import reconcile_form_fields
from tests.test_services.test_outstanding_difference import _opened_on, _settle
from tests.test_services.test_statement_import.test_anchor import _seed_import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_purchase,
    a_transaction,
    an_import,
)

from ._helpers import (
    _url,
    _match_url,
    _page,
    _a_swipe_a_rule_files,
    _row_tokens,
    _token_for,
    _open,
    _card_markup,
)


class TestAMalformedOpenNeverOutLIVESTheDoor:
    """A reader of the request runs BEFORE the door, or it grades a write.

    Found by adversarial review 2026-09-05.  ``?open=`` was read inside the
    page's context builder, and
    :func:`~app.routes.accounts._statement_doors.run_statement_fragment_door`
    calls that builder AFTER ``db.session.commit()`` -- so a POST carrying a
    malformed ``open`` APPLIED the pass, COMMITTED it, and answered a bare 404
    with no receipt and no way for the owner to know their money had moved.
    """

    def _a_pass_that_really_writes(self, auth_client, seed_user, db):
        """Return the body a browser would submit for one applying card.

        **A faithful scrape**, for the reason :func:`_post` refuses anything
        else: a hand-picked payload is written by the same person as the
        template, so the two agree about a mistake as readily as the truth.

        Returns:
            ``(fields, line)``.
        """
        _envelope, line = _a_swipe_a_rule_files(seed_user, db)
        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page) + [("ok", str(line.id))]
        assert any(
            name == f"destination-{line.id}" for name, _ in fields
        ), "the page rendered no destination, so this body writes nothing"
        return fields, line

    def test_a_bad_open_on_the_APPLY_door_writes_nothing(
        self, auth_client, db, seed_user,
    ):
        """The refusal must precede the write, not follow it."""
        fields, _line = self._a_pass_that_really_writes(
            auth_client, seed_user, db,
        )
        before = db.session.query(TransactionEntry).count()

        refused = auth_client.post(
            _url(seed_user["account"].id) + "?open=nonsense",
            data=MultiDict(fields),
        )

        assert refused.status_code == 404
        assert db.session.query(TransactionEntry).count() == before, (
            "a request answered 404 committed a money pass anyway -- the "
            "owner is told nothing and their records moved"
        )

    @pytest.mark.parametrize("spelling", ["0", "-5", "007", "+5"])
    def test_an_open_that_names_no_row_is_the_same_404_before_the_door(
        self, auth_client, db, seed_user, spelling,
    ):
        """``int()`` reads these as ids; nothing names a row with them.

        Plan step ``bank_import:X-gi-2a`` made the reader load-bearing: the
        Apply door grades the open card's fields as a match item, whose
        ``line_ids`` member :class:`~app.schemas.validation._helpers.RowId`
        refuses at ``0`` and ``-5`` -- so a lax ``asked_to_open`` answered
        ``?open=0`` with a 400 over the WHOLE PASS naming a field the body
        never carried, where the query string is this reader's to answer.
        One spelling per id, read through ``parse_row_id``, and the answer
        is the 404 the malformed case above already gets.
        """
        fields, _line = self._a_pass_that_really_writes(
            auth_client, seed_user, db,
        )
        before = db.session.query(TransactionEntry).count()

        refused = auth_client.post(
            _url(seed_user["account"].id) + f"?open={spelling}",
            data=MultiDict(fields),
        )

        assert refused.status_code == 404
        assert db.session.query(TransactionEntry).count() == before

    def test_the_same_body_WITHOUT_the_bad_open_really_writes(
        self, auth_client, db, seed_user,
    ):
        """The control, without which the case above grades a dead payload.

        A 404 over a body that could never have written anything grades the
        404 and not the ORDER, which is the whole finding.
        """
        fields, _line = self._a_pass_that_really_writes(
            auth_client, seed_user, db,
        )
        before = db.session.query(TransactionEntry).count()

        applied = auth_client.post(
            _url(seed_user["account"].id), data=MultiDict(fields),
        )

        assert applied.status_code == 200
        assert db.session.query(TransactionEntry).count() == before + 1, (
            "this payload records nothing even on the happy path, so the "
            "ordering case beside it is quantified over a dead body"
        )


class TestATickedRowStillOfferedIsRenderedWhateverListIsShowing:
    """Plan step ``bank_import:X-gi-1``, second clause.

    **A checkbox that is not in the document is not submitted.**  The pane
    renders one list at a time -- a pay period, or a search -- and a row the
    owner has ticked can fall outside the next one.  Without this rule,
    ticking a payback found by one search and then searching for the second
    takes the first silently out of the act, which is the very group a card
    payment needs; and it is what would make the scriptless render's wider
    list unsafe on a browser that DOES have scripting, where the first
    re-price swaps the period's rows back in.
    """

    def test_a_ticked_row_survives_a_search_that_does_not_match_it(
        self, auth_client, db, seed_user,
    ):
        """Tick one row, then search for another; the first must still be there."""
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="2573.42",
            posted_on=seed_user["bootstrap_period"].start_date,
            description="ACH DEPOSIT TOWN OF CLAYTON PAYROLL",
        )
        a_transaction(
            seed_user, name="Data Manager", amount="2473.38", income=True,
        )
        a_transaction(
            seed_user, name="Health Insurance Allowance", amount="100.00",
            income=True,
        )
        db.session.commit()

        first = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        ).get_data(as_text=True)
        tokens = _row_tokens(first, line.id)
        assert len(tokens) == 2, (
            f"the pane offered {len(tokens)} rows, not the two staged"
        )
        # The row the owner ticks FIRST is the one the search below excludes.
        held = _token_for(first, line.id, "Health Insurance Allowance")

        # THE CONTROL, and without it this case cannot tell the union from
        # the search: the same query with NOTHING ticked must not offer the
        # held row, or its presence below would prove nothing.
        control = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data=MultiDict([("csrf_token", "x"), (f"q-{line.id}", "Data")]),
        ).get_data(as_text=True)

        assert "Data Manager" in control, "the search returned nothing"
        assert "Health Insurance Allowance" not in control, (
            "the search matched the row this case was written to exclude"
        )

        narrowed = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data=MultiDict([
                ("csrf_token", "x"),
                (f"rows-{line.id}", held),
                (f"q-{line.id}", "Data"),
            ]),
        ).get_data(as_text=True)

        assert re.search(
            rf'value="{re.escape(held)}"\s+checked>', narrowed,
        ), (
            "the row the owner had ticked is missing from the narrowed pane, "
            "or is rendered unticked -- either way a browser drops it from "
            "the act without saying so"
        )


class TheMatchPaneShowsTheDatesAHumanVerifiesBy:
    """Plan step ``bank_import:X-gz``, ruling **R-BI9**, finding **BI-498**.

    A base rather than a test class: the two surfaces that render the pane --
    the live fragment and the ``?open=`` page -- share the staging and the
    assertions, and each subclass names its own render.  The staged case is
    the finding's own: a `$47.61` fuel purchase made three days BEFORE the
    paycheck its envelope is budgeted in opened, settled by a balance true-up
    thirty-three days later, offered against a bank line posted the day after
    it was made.  The pane labelled that row "2026-08-18" and the developer
    stopped the first production matching session at 22 of 172 lines.
    """

    def _the_finding_s_case(self, seed_user, db):
        """Stage entry 68 against line 303, on the seeded calendar.

        Returns:
            ``(line, purchase, later)`` -- the bank line, the purchase a tier
            will propose for it, and the paycheck the purchase is budgeted in.
        """
        later = a_later_period(seed_user)
        made_on = later.start_date - timedelta(days=3)
        asserted_for = later.start_date + timedelta(days=33)
        envelope = a_transaction(
            seed_user, name="Gas", is_envelope=True, period=later,
        )
        purchase = a_purchase(
            seed_user, envelope, amount="47.61", description="Bjs",
            purchased_on=made_on, settled_on=asserted_for,
            settle_day_basis=SettledDayBasisEnum.ASSERTED,
        )
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="-47.61",
            posted_on=made_on + timedelta(days=1),
            description="POINT OF SALE DEBIT L343 BJS FUEL #9151",
        )
        db.session.commit()
        return line, purchase, later

    def _render(self, auth_client, seed_user, line, query=None):
        """Return the surface under test, with *line*'s pane in it."""
        raise NotImplementedError

    @staticmethod
    def _labelled(label, text):
        """Return the pattern one labelled date renders as."""
        return rf'{label}\s*<span class="font-mono">{re.escape(text)}</span>'

    def test_a_purchase_prints_its_day_its_paycheck_and_the_gap_and_not_the_stamp(
        self, auth_client, db, seed_user,
    ):
        """The finding, end to end through the real door."""
        line, purchase, later = self._the_finding_s_case(seed_user, db)
        paycheck = pay_calendar.calendar_for(
            seed_user["user"].id,
        ).period_by_id(later.id).label
        made = purchase.purchased_on.strftime("%m/%d")
        stamp_iso = purchase.settled_on.isoformat()
        stamp = purchase.settled_on.strftime("%m/%d")

        pane = self._render(auth_client, seed_user, line)

        assert re.search(self._labelled("purchased", made), pane), (
            f"the pane does not print 'purchased {made}' for the fuel purchase"
        )
        assert re.search(self._labelled("budgeted", paycheck), pane), (
            f"the pane does not print 'budgeted {paycheck}' for the fuel purchase"
        )
        assert "the bank posted it 1 day after the purchase" in pane
        assert stamp_iso not in pane, (
            f"the true-up stamp {stamp_iso} is still printed on the pane"
        )
        assert re.search(self._labelled(r"\w+", stamp), pane) is None, (
            f"the true-up stamp {stamp} is printed as a labelled date"
        )
        assert "not recorded" not in pane

    def test_a_bill_prints_its_paycheck_and_the_gap_and_no_purchase_day(
        self, auth_client, db, seed_user,
    ):
        """An unsettled transaction: budgeted in a paycheck, made on no day."""
        period = seed_user["bootstrap_period"]
        a_transaction(seed_user, name="Electricity", amount="180.00")
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="-180.00",
            posted_on=period.start_date + timedelta(days=5),
        )
        db.session.commit()
        paycheck = pay_calendar.calendar_for(
            seed_user["user"].id,
        ).period_by_id(period.id).label

        pane = self._render(auth_client, seed_user, line)

        assert re.search(self._labelled("budgeted", paycheck), pane), (
            f"the pane does not print 'budgeted {paycheck}' for the bill"
        )
        assert "the bank posted it inside that pay period" in pane
        # A direct pattern: ``_labelled`` escapes its text, so a character
        # class handed to it would be matched literally and never found.
        assert re.search(r'purchased\s*<span class="font-mono">', pane) is None, (
            "a bill has no purchase day, yet the pane prints one"
        )
        assert "not recorded" not in pane


class TestTheLiveFragmentShowsTheDatesAHumanVerifiesBy(
    TheMatchPaneShowsTheDatesAHumanVerifiesBy,
):
    """The scripted surface: ``POST .../line/<id>/match``."""

    def _render(self, auth_client, seed_user, line, query=None):
        data = {"csrf_token": "x"}
        if query is not None:
            data[f"q-{line.id}"] = query
        return auth_client.post(
            _match_url(seed_user["account"].id, line.id), data=data,
        ).get_data(as_text=True)

    def test_the_CANDIDATE_list_prints_the_same_labels_as_the_proposed_one(
        self, auth_client, db, seed_user,
    ):
        """The copy a change forgets is the candidates' (the searched list).

        A second purchase no tier proposes -- a different figure -- is a
        CANDIDATE and renders through the same macro, so its dates are
        labelled too.  Asserted on the candidate row's own control id, which
        only the candidate list emits.  It is made on the bank's own day,
        because the search reaches only rows the recorded statement could
        have shown (``_reads._could_have_been_shown``) and the account holds
        one recorded line.
        """
        line, _, later = self._the_finding_s_case(seed_user, db)
        envelope = a_transaction(
            seed_user, name="Groceries", is_envelope=True, period=later,
        )
        other = a_purchase(
            seed_user, envelope, amount="31.07", description="Food Lion",
            purchased_on=line.posted_on,
        )
        db.session.commit()
        made = other.purchased_on.strftime("%m/%d")

        pane = self._render(auth_client, seed_user, line, query="Food")

        candidate = re.search(
            rf'id="row-{line.id}-purchase-{other.id}"(.*?)</label>', pane, re.S,
        )
        assert candidate is not None, "the search did not offer Food Lion"
        assert re.search(
            self._labelled("purchased", made), candidate.group(1),
        ), f"the candidate list does not print 'purchased {made}'"
        assert "the bank posted it on the purchase day" in candidate.group(1)


class TestTheScriptlessPageShowsTheDatesAHumanVerifiesBy(
    TheMatchPaneShowsTheDatesAHumanVerifiesBy,
):
    """The ``?open=<line_id>`` render, which puts the pane in the document."""

    def _render(self, auth_client, seed_user, line, query=None):
        return _card_markup(_open(auth_client, seed_user, line.id), line.id)


class TestTheHeroSaysHowFarTheRecordsRun:
    """Finding **BAL-651**, ruling plan#2346, through a real render.

    On the books and statement ruling **R-BAL286**'s service test reaches
    Done with (``test_reconcile``'s
    ``test_the_statement_the_opening_was_TYPED_FROM_can_be_done``): an
    account opened Feb 2 at ``$500.00`` from a statement stating ``$500.00``
    that day, both its lines inside the opening, so nothing is off and
    nothing waits to be explained.  A row settled after the statement is
    then the one difference between the page that reads Done and the page
    that refuses it.
    """

    #: The page's Done line, which only a Done page renders.
    _DONE = "Done: your books and your bank agree"

    def _body(self, auth_client, db, seed_user, seed_periods, late):
        """Render the Reconcile page for the fixture, a row settled on *late*.

        Args:
            auth_client: The logged-in client.
            db: The session fixture.
            seed_user: The seeded user bundle.
            seed_periods: The seeded pay periods.
            late: The day a ``$40.00`` row settles after the statement, or
                ``None`` for no such row.

        Returns:
            The rendered page, as text.
        """
        account = _opened_on(seed_user, date(2026, 2, 2))
        _seed_import(
            db, account, stated="500.00", effective_on=date(2026, 2, 2),
            evidence=StatementBalanceEvidenceEnum.FILE_CHAIN,
            lines=[(date(2026, 1, 30), "-25.00"),
                   (date(2026, 2, 2), "-10.00")],
        )
        if late is not None:
            _settle(seed_user, db, seed_periods[4], "40.00", late,
                    account=account)
        db.session.commit()
        response = auth_client.get(_url(account.id))
        assert response.status_code == 200, (
            f"the page did not render: {response.status_code}"
        )
        return response.get_data(as_text=True)

    def test_with_no_record_past_the_statement_the_page_reads_DONE(
        self, auth_client, db, seed_user, seed_periods,
    ):
        """The control: the same books and statement, nothing after Feb 2."""
        body = self._body(auth_client, db, seed_user, seed_periods, None)

        assert self._DONE in body
        assert "This comparison is priced through" not in body

    def test_records_past_the_last_statement_refuse_DONE_and_are_named(
        self, auth_client, db, seed_user, seed_periods,
    ):
        """The page says how far it is priced and how far the records run.

        A row settles Feb 15, so the comparison is priced through Feb 2
        while the records run through Feb 15: Feb 3 through Feb 15 is 13
        unpriced days, and the page that read Done without it does not.
        """
        body = self._body(
            auth_client, db, seed_user, seed_periods, date(2026, 2, 15),
        )

        assert self._DONE not in body, "the page read Done over Feb 3 - Feb 15"
        assert re.search(
            r"This comparison is priced through 2026-02-02,\s+and your records"
            r" run through 2026-02-15;\s+13 later day\(s\)",
            body,
        ), "the hero did not name how far the records run"
