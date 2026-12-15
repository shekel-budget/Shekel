"""Which doors the Reconcile page serves and refuses, what an untouched page writes, and OK then
Apply moving money as the pane prices it.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app.models.account import Account
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.user import User, UserSettings
from app.services import auth_service
from app.services.statement_match import Tab, place_token
from tests.test_routes._statement_forms import reconcile_form_fields
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_one_off_envelope,
    a_rule,
    a_transaction,
    an_envelope,
    an_import,
    an_unexplained_outflow,
    filed_acts,
    filed_by,
)

from ._helpers import (
    _CARD_PAYMENT,
    _url,
    _merchants_url,
    _release_url,
    _match_url,
    _page,
    _post,
    _unskip_url,
    _a_skipped_line,
    _a_swipe_a_rule_files,
    _row_tokens,
)


class TestTheOwnershipRefusalIsPairedWithTheURLStillRouting:
    """A 404 from the URL MAP and a 404 from the gate look identical.

    So each refusal below stands beside a case proving the same URL answers
    200 for the owner -- without which moving or renaming this route would
    leave every IDOR case here green and guarding nothing.
    """

    @pytest.fixture()
    def _someone_elses_account(self, db, seed_user):
        """Return an account id belonging to a DIFFERENT user."""
        stranger = User(
            email="reconcilestranger@shekel.local",
            password_hash=auth_service.hash_password("otherpass"),
            display_name="Stranger",
        )
        db.session.add(stranger)
        db.session.flush()
        db.session.add(UserSettings(user_id=stranger.id))
        db.session.flush()
        account = Account(
            user_id=stranger.id,
            account_type_id=seed_user["account"].account_type_id,
            name="Stranger Checking",
        )
        db.session.add(account)
        # COMMITTED, not flushed (plan step balance:X-i3): a query request
        # opens a transaction of its OWN, so a row this fixture only flushed
        # is one the request cannot see -- and the 404 asserted below must be
        # the OWNERSHIP gate refusing a real account rather than a missing
        # row, which is the whole point of the pairing.
        db.session.commit()
        return account.id

    def test_the_page_is_404_for_an_account_that_is_not_yours(
        self, auth_client, db, seed_user, _someone_elses_account,
    ):
        """The security response rule: 404 for both refusals."""
        assert auth_client.get(
            _url(_someone_elses_account)
        ).status_code == 404

    def test_the_page_URL_still_routes_for_the_owner(
        self, auth_client, db, seed_user,
    ):
        """The pairing: the refusal above is the GATE's, not the map's."""
        assert auth_client.get(
            _url(seed_user["account"].id)
        ).status_code == 200

    def test_apply_is_404_for_an_account_that_is_not_yours(
        self, auth_client, db, seed_user, _someone_elses_account,
    ):
        """The money door's own gate."""
        assert auth_client.post(
            _url(_someone_elses_account), data={"csrf_token": "x"},
        ).status_code == 404

    def test_the_apply_URL_still_routes_for_the_owner(
        self, auth_client, db, seed_user,
    ):
        """The pairing for the door that writes."""
        assert auth_client.post(
            _url(seed_user["account"].id), data={"csrf_token": "x"},
        ).status_code == 200

    def test_the_match_pane_is_404_for_an_account_that_is_not_yours(
        self, auth_client, db, seed_user, _someone_elses_account,
    ):
        """The read endpoint is gated exactly as the doors are."""
        assert auth_client.post(
            _match_url(_someone_elses_account, 1), data={"csrf_token": "x"},
        ).status_code == 404

    def test_the_match_pane_URL_still_routes_for_the_owner(
        self, auth_client, db, seed_user,
    ):
        """The pairing, on a line this account really holds."""
        _, line = _a_swipe_a_rule_files(seed_user, db)

        assert auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        ).status_code == 200

    def test_the_rules_door_is_404_for_an_account_that_is_not_yours(
        self, auth_client, db, seed_user, _someone_elses_account,
    ):
        """The standing-rule door is gated exactly as the money doors are.

        Added with the door itself (ruling **bank_import:R-IB**), because this
        class's own reason for existing is that a 404 from the URL MAP and a
        404 from the gate look identical -- so a door landing without its pair
        is a door whose ownership control nothing holds in place.
        """
        assert auth_client.post(
            _merchants_url(_someone_elses_account), data={"csrf_token": "x"},
        ).status_code == 404

    def test_the_rules_door_URL_still_routes_for_the_owner(
        self, auth_client, db, seed_user,
    ):
        """The pairing: the same URL answers 200 for the account's owner."""
        assert auth_client.post(
            _merchants_url(seed_user["account"].id),
            data={"csrf_token": "x"},
        ).status_code == 200

    def test_the_release_door_is_404_for_an_account_that_is_not_yours(
        self, auth_client, db, seed_user, _someone_elses_account,
    ):
        """The UNDO is gated exactly as the money doors are.

        Added with the door itself (plan step ``bank_import:X-gj-1c``).  It
        DESTROYS rows an act created, which is the shape a moved route leaves
        passing and guarding nothing -- so it stands beside its pair below.
        """
        assert auth_client.post(
            _release_url(_someone_elses_account), data={"csrf_token": "x"},
        ).status_code == 404

    def test_the_release_URL_still_routes_for_the_owner(
        self, auth_client, db, seed_user,
    ):
        """The pairing: the same URL answers for the account's owner.

        A body naming no match is refused by the schema and redirected with a
        flash, which is a 302 -- what this asserts is that the URL RESOLVES,
        which is the only thing the refusal above could otherwise be.
        """
        assert auth_client.post(
            _release_url(seed_user["account"].id), data={"csrf_token": "x"},
        ).status_code == 302

    def test_the_unskip_door_is_404_for_an_account_that_is_not_yours(
        self, auth_client, db, seed_user, _someone_elses_account,
    ):
        """The SKIP undo is gated exactly as the other doors are.

        Added with the door itself (plan step ``bank_import:X-gj-4c-2``).  It
        destroys the owner's own decision, and a moved or renamed route would
        leave this case green while guarding nothing -- so it stands beside
        its pair below.
        """
        assert auth_client.post(
            _unskip_url(_someone_elses_account), data={"csrf_token": "x"},
        ).status_code == 404

    def test_the_unskip_URL_still_routes_for_the_owner(
        self, auth_client, db, seed_user,
    ):
        """The pairing: the same URL answers for the account's owner.

        A body naming no skip is refused by the schema and redirected with a
        flash, which is a 302 -- what this asserts is that the URL RESOLVES,
        which is the only thing the refusal above could otherwise be.
        """
        assert auth_client.post(
            _unskip_url(seed_user["account"].id), data={"csrf_token": "x"},
        ).status_code == 302

    def test_the_match_pane_refuses_a_line_this_pass_never_offered(
        self, auth_client, db, seed_user,
    ):
        """The membership test IS the authorisation.

        A line belonging to someone else, one another match already claims,
        and one that exists nowhere are all refused by the same intersection
        against the pass's own unexplained set -- rather than by a second
        ownership check written here that could drift from it.
        """
        _a_swipe_a_rule_files(seed_user, db)

        assert auth_client.post(
            _match_url(seed_user["account"].id, 999999),
            data={"csrf_token": "x"},
        ).status_code == 404


class TestEveryTabTheServiceBuildsIsServed:
    """Ruling **R-HW**, applied to the bar rather than to a verb.

    **This class graded the OPPOSITE until plan step ``X-gj-1c``**, and both
    readings are the same rule: a tab bar may not offer what the build cannot
    render.  ``X-gj-1b`` shipped the three tabs whose cards are bank lines and
    404'd the two whose cards are ACTS, because they did not exist; both exist
    now, so the route's ``_TABS_SERVED`` tuple was equal to the whole enum and
    was DELETED rather than widened.  What holds now is the stronger claim --
    every member of :class:`~app.services.statement_match.Tab` answers 200 and
    the bar names every one of them -- which is why the cases are driven from
    the enum rather than from a list written here that could fall behind it.
    """

    def test_every_tab_renders(self, auth_client, db, seed_user):
        """Driven from the enum, so a sixth tab is a failure and not a gap."""
        for tab in Tab:
            assert auth_client.get(
                _url(seed_user["account"].id, tab.value)
            ).status_code == 200, tab

    def test_the_release_door_404s_a_tab_that_names_nothing(
        self, auth_client, db, seed_user,
    ):
        """The door reads the tab through the page's own reader, so it refuses
        the same way.

        A crafted body naming no tab must not redirect somewhere the reader
        cannot follow; ``_reconcile_query.requested_tab`` is one function
        and this holds the door to it.
        """
        assert auth_client.post(
            f"{_release_url(seed_user['account'].id)}?tab=nonsense",
            data={"csrf_token": "x"},
        ).status_code == 404

    def test_a_value_naming_no_tab_at_all_is_404(
        self, auth_client, db, seed_user,
    ):
        """A tampered or stale request: not a rendered apology.

        **The one refusal left**, and it is the only one there ever should have
        been: nothing composes this URL by hand, so a value that resolves to no
        tab is a crafted or stale request rather than a person mid-edit.
        """
        assert auth_client.get(
            _url(seed_user["account"].id, "nonsense")
        ).status_code == 404

    def test_every_tab_RENDERS_THE_CONTROL_ITS_KIND_CARRIES(
        self, auth_client, db, seed_user,
    ):
        """Plan step ``bank_import:X-gj-4c-2``: three kinds, three arms.

        **This is what holds the body's three `if` arms complete.**  They are
        rendered one per :class:`~app.services.statement_match._cards.CardKind`
        with NO ``else``, so a kind whose arm was never written draws a blank
        tab and raises nothing -- the state a 200 alone cannot tell from a
        correct one.  Every tab is given a real card and asked for the control
        its kind carries, driven from the enum so a sixth tab fails here.

        The three markers are the ones the kinds do not share: a bank line's
        Apply form, an act's release door, a skip's unskip door.
        """
        envelope = an_envelope(seed_user)
        matched = an_unexplained_outflow(
            seed_user, merchant="Walmart", amount="-12.34",
        )
        an_unexplained_outflow(
            seed_user, merchant="Lowe's", amount="-35.72", sequence=1,
        )
        an_unexplained_outflow(
            seed_user, merchant="Capital One Credit Card", amount="-793.23",
            sequence=2, source_category=_CARD_PAYMENT,
        )
        db.session.commit()
        filed_by(seed_user, matched, envelope, by_rule=False)
        filed_acts(seed_user, 1, by_rule=True)
        _a_skipped_line(seed_user, db)

        #: What only ONE card kind puts in the document -- the Apply form a
        #: bank line's OK submits, the release door an act's Undo posts to,
        #: and the unskip door a skip's Undo posts to.
        markers = ("data-rec-form", "reconcile/release", "reconcile/unskip")
        for tab in Tab:
            page = _page(auth_client, seed_user, tab.value)
            present = [said for said in markers if said in page]

            assert "rec-card" in page, f"{tab} rendered no card at all"
            # **EXACTLY ONE**, which is the template's three-arm partition
            # asserted without restating WHICH kind each tab holds.  That
            # mapping has one home -- ``_tab_sections``, graded by
            # ``test_reconcile.TestWhichKindOfCARDAPageHoldsIsSTATEDByWhatBuiltThem``
            # -- and a copy of it here would be the second home this step
            # exists to delete.  Zero markers is the blank tab a missing arm
            # draws; two is an arm rendering over another's cards.
            assert len(present) == 1, (tab, present)
        # The tab this step BUILT, named once, so the sweep above cannot go
        # green on a page that renders the wrong control everywhere equally.
        assert "reconcile/unskip" in _page(auth_client, seed_user, "skipped")

    def test_the_bar_names_every_tab_and_each_link_answers(
        self, auth_client, db, seed_user,
    ):
        """The bar is the whole of ``page.counts``, and each href routes.

        Asserting the bar NAMES a tab is not the same claim as the tab
        answering, and a bar drawn from a narrowed set would satisfy the first
        while the enum grew past it -- so this follows each link it finds.
        """
        page = _page(auth_client, seed_user)

        for tab in Tab:
            assert f"tab={tab.value}" in page, tab
            assert auth_client.get(
                _url(seed_user["account"].id, tab.value)
            ).status_code == 200, tab


class TestAnUntouchedPageWritesNothing:
    """Rulings **R-FP** and **R-HS**, and the collision they would otherwise
    have.

    R-HS pre-fills a justified suggestion -- the destination a standing rule
    names arrives SELECTED -- and then says *an untouched card is not
    submitted*.  On the review queue's form those two cannot both hold,
    because there the select IS the tick.  Here the OK checkbox is the tick,
    so this posts the page's own bytes with nothing pressed and asserts the
    books did not move.
    """

    def test_the_page_pre_fills_the_rule_s_destination(
        self, auth_client, db, seed_user,
    ):
        """The premise: without the pre-fill this case grades nothing."""
        envelope, _ = _a_swipe_a_rule_files(seed_user, db)
        page = _page(auth_client, seed_user)

        assert f'value="{envelope.id}" selected' in page

    def test_posting_it_back_untouched_records_nothing(
        self, auth_client, db, seed_user,
    ):
        """Every control the page renders, at the value it renders."""
        _a_swipe_a_rule_files(seed_user, db)
        before = db.session.query(Transaction).count()
        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page)

        assert not any(name == "ok" for name, _ in fields), (
            "a card arrived OK'd, so this case cannot grade the default"
        )
        response = _post(auth_client, seed_user, fields, page)

        assert response.status_code == 200
        assert db.session.query(StatementMatch).count() == 0
        assert db.session.query(Transaction).count() == before


class TestOKThenApplyIsWhatMovesMoney:
    """What the card and the footer emit is what the door accepts.

    The loop nothing else closes: a Jinja field name and a Marshmallow field
    name have no compile-time relationship, so this scrapes the page and posts
    exactly what it found.
    """

    def test_an_OK_D_card_becomes_a_purchase_in_the_rule_s_envelope(
        self, auth_client, db, seed_user,
    ):
        """The one-click case ruling **R-HS** exists for."""
        envelope, line = _a_swipe_a_rule_files(seed_user, db)
        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page)

        assert any(
            name == f"destination-{line.id}" for name, _ in fields
        ), "the page rendered no destination for this line"
        response = _post(
            auth_client, seed_user, fields + [("ok", str(line.id))], page,
        )

        assert response.status_code == 200
        assert db.session.query(StatementMatch).count() == 1
        # The act is a PURCHASE against that envelope, which is an entry row
        # rather than anything on the envelope itself.
        entry = db.session.query(TransactionEntry).one()
        assert entry.transaction_id == envelope.id
        assert entry.amount == Decimal("35.72")

    def test_a_deposit_OK_D_on_ADD_becomes_an_income_row(
        self, auth_client, db, seed_user,
    ):
        """Ruling **bank_import:R-GW**'s door, reached through this screen.

        The arm is STATED by the form (``destination-<line>=income``) rather
        than inferred from a missing destination, which is the defect plan
        step X-f6a-3c-2 corrected on the purchase side.
        """
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="2573.42",
            posted_on=seed_user["bootstrap_period"].start_date,
            description="ACH DEPOSIT TOWN OF CLAYTON PAYROLL",
        )
        db.session.commit()
        before = db.session.query(Transaction).count()
        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page)

        assert (f"destination-{line.id}", "income") in fields, (
            "the deposit's ADD tab named no arm, so this grades nothing"
        )
        response = _post(
            auth_client, seed_user, fields + [("ok", str(line.id))], page,
        )

        assert response.status_code == 200
        assert db.session.query(Transaction).count() == before + 1
        assert db.session.query(StatementMatch).count() == 1

    def test_a_card_OK_D_with_nothing_chosen_is_REPORTED(
        self, auth_client, db, seed_user,
    ):
        """A press may not go unanswered, and may not cost the other cards.

        It is reachable from a browser -- pressing the ADD tab's own button
        with the select still on *choose where this goes* -- so it may not be
        a pass-level refusal (**R-FZ(a)**) and may not be a silent drop.
        """
        an_envelope(seed_user)
        line = an_unexplained_outflow(
            seed_user, merchant="Public Library", amount="-5.99",
        )
        db.session.commit()
        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page)

        response = _post(
            auth_client, seed_user, fields + [("ok", str(line.id))], page,
        )
        body = response.get_data(as_text=True)

        assert response.status_code == 200
        assert db.session.query(StatementMatch).count() == 0
        assert "without choosing what to do with them" in body
        assert str(line.id) in body


class TestARuleNamingAOneOffEnvelopePlacesItsRowFromThisPage:
    """Leaf 7b-3 of balance:X-bi-7b (ruling R-BAL24): the PLACE option, end to end.

    A standing TEMPLATE answer names a one-off envelope's DEFINITION, and the
    line falls in a paycheck holding no row of it.  The card offers ONE
    option for that -- the placement's own token -- and OK then Apply places
    the definition's row there and records the purchase into it.  Kept in
    its own class: ``bank_import:X-gz`` lands its cases in this module too.
    """

    def test_the_card_offers_the_place_option_and_apply_places_the_row(
        self, auth_client, db, seed_user,
    ):
        """Rendered selected, posted as rendered, placed by the door."""
        existing = a_one_off_envelope(seed_user, name="Amazon")
        definition_id = existing.template_id
        later = a_later_period(seed_user)
        statement = an_import(seed_user)
        line = a_bank_line(
            seed_user, statement, amount="-22.10",
            posted_on=later.start_date + timedelta(days=2),
            description="POINT OF SALE DEBIT L340 (Amazon)", merchant="Amazon",
        )
        db.session.commit()
        a_rule(seed_user, "Amazon", template_id=definition_id)
        db.session.commit()

        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page)
        token = place_token(definition_id)
        assert (f"destination-{line.id}", token) in fields, (
            "the card did not render the PLACE option selected for this line"
        )
        assert "placed in this paycheck" in page

        response = _post(
            auth_client, seed_user, fields + [("ok", str(line.id))], page,
        )

        assert response.status_code == 200
        rows = (
            db.session.query(Transaction)
            .filter_by(template_id=definition_id, is_deleted=False)
            .order_by(Transaction.id).all()
        )
        assert [row.id for row in rows][0] == existing.id and len(rows) == 2
        placed = rows[1]
        assert placed.pay_period_id == later.id
        entry = db.session.query(TransactionEntry).one()
        assert entry.transaction_id == placed.id
        assert entry.amount == Decimal("22.10")


class TestTheMatchPanePricesWhatIsTicked:
    """Ruling **R-FN**: a difference is a transaction the owner ACCEPTS.

    The pane runs the accept door's own reads and refusals without the
    writes, so the figure on screen and the figure the door compares against
    are one derivation.
    """

    def _a_payroll_deposit_and_its_two_rows(self, seed_user, db):
        """Stage finding **salary:N-391**'s own case.

        N-239 until `balance:X-aw` retired that row on 2026-08-30 and split
        its bank half off as N-391; the planning ledger held no N-239 row
        after it.
        """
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
        return line

    def test_it_names_the_rows_the_lines_own_period_holds(
        self, auth_client, db, seed_user,
    ):
        """The list a card opens on."""
        line = self._a_payroll_deposit_and_its_two_rows(seed_user, db)

        pane = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        ).get_data(as_text=True)

        assert "Data Manager" in pane
        assert "Health Insurance Allowance" in pane

    def test_ticking_both_prices_the_gap_and_offers_the_consent(
        self, auth_client, db, seed_user,
    ):
        """`$2,473.38` + `$100.00` against `$2,573.42` is `$0.04`."""
        line = self._a_payroll_deposit_and_its_two_rows(seed_user, db)
        first = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        ).get_data(as_text=True)
        tokens = [
            value for name, value in reconcile_form_fields(first)
            if name == f"rows-{line.id}"
        ]
        # The reader keeps only CHECKED boxes, so the tokens come off the
        # rendered values rather than from the pane's own state.
        tokens = _row_tokens(first, line.id)

        assert len(tokens) >= 2, "the pane offered fewer than two rows"
        priced = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data=MultiDict(
                [("csrf_token", "x")]
                + [(f"rows-{line.id}", token) for token in tokens]
            ),
        ).get_data(as_text=True)

        assert "$0.04" in priced
        assert f'name="consent-{line.id}"' in priced
        assert 'value="0.04"' in priced

    def test_a_search_reaches_a_row_outside_the_lines_period(
        self, auth_client, db, seed_user,
    ):
        """The half that keeps a card payment groupable."""
        line = self._a_payroll_deposit_and_its_two_rows(seed_user, db)

        pane = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x", f"q-{line.id}": "Data"},
        ).get_data(as_text=True)

        assert "Data Manager" in pane
        assert "Health Insurance Allowance" not in pane
