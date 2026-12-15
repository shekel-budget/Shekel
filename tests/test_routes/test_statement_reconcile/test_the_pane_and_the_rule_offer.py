"""The MATCH pane's caveat on a row the bank never shows alone, the receipt's standing-rule offer,
and a proposed card applied from the page.
"""

from datetime import date
from decimal import Decimal

from werkzeug.datastructures import MultiDict

from app.enums import SettledDayBasisEnum, StatusEnum
from app.models.category import Category
from app.models.merchant_rule import MerchantRule
from app.models.statement_match import StatementMatch
from app.services import transaction_service
from app.services.row_valuation import settled_figure
from app.services.settle_day import SettleDay
from tests.test_routes._statement_forms import (
    controls_inside_the_trigger,
    form_fields,
    reconcile_form_fields,
)
from tests._test_helpers import payback_row_of
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_transaction,
    an_envelope,
    an_import,
    an_unexplained_outflow,
    the_merchant_id,
)

from ._helpers import _url, _match_url, _page, _choosing, _post, _a_swipe_a_rule_files


class TestThePaneTagsARowTheBankNeverShowsAloneOnItsOwn:
    """Plan step ``bank_import:X-gc``: the caveat, on the surface that renders it.

    A row whose figure is not its own -- a CC payback, or a container priced
    from the purchases inside it -- can never be a bank line by itself, so the
    pane tags it and says why (:data:`~app.services.statement_match._caveat
    .NOT_SHOWN_ALONE`).  The row STAYS tickable, because ruling **R-GJ** leaves
    grouping it against the line that does carry its money as a parked card
    payment's one remaining arm.

    **These two cases are here because plan step ``bank_import:X-gi-2`` deleted
    the pair that graded the render.**  They lived on the hand-build workbench
    (``test_statement_workbench.TestTheNeverShowedPanel``), which was the only
    other surface that listed candidate rows; ``tests/test_services
    /test_statement_match/test_candidates.py`` grades the DERIVATION and cannot
    see a template.  Deleting a page must not silently delete the coverage of a
    disclosure the surviving page still renders, which is exactly what an
    adversarial review of that step measured happening.

    **Asserted inside the PANE and not page-wide**, which is the discipline the
    deleted pair kept for the same reason: this page renders many badges, and a
    body-wide search would be graded by whatever else says the same words.

    **Both cases pin the row into the CANDIDATE loop by its rendered ``id``,
    and that is a correctness fix rather than thoroughness.**  The pane has TWO
    row lists -- a tier's PROPOSAL (``id="proposed-<line>-..."``) and the
    candidate list this caveat is rendered in (``id="row-<line>-..."``) -- and
    only the second carries the badge at all.  A first version of the
    discriminating case gave its row the line's own figure, so a tier proposed
    it and it rendered in the FIRST list: the case passed with the badge forced
    on unconditionally, because the block under test never ran.  Measured by
    mutation.  So the figures here are deliberately unequal.
    """

    def _a_card_payment_line(self, seed_user, db, description):
        """Record one unexplained outflow on the owner's first day.

        Args:
            seed_user: The seeded user bundle.
            db: The session.
            description: What the bank called it.

        Returns:
            The :class:`~app.models.statement_import.BankStatementLine`.
        """
        return a_bank_line(
            seed_user, an_import(seed_user), amount="-500.00",
            posted_on=seed_user["bootstrap_period"].start_date,
            description=description,
        )

    def test_the_pane_TAGS_a_payback_and_still_offers_it(
        self, auth_client, db, seed_user,
    ):
        """A CC payback is listed, tickable, AND tagged.

        All three halves matter together: X-gc's plan text said the panel
        should "stop listing rows the bank could never show", and taken
        literally that removes the paybacks -- the only thing a parked card
        payment can be grouped against.  So the row is listed, its token is
        rendered, and only the CLAIM is withdrawn.
        """
        bank_day = seed_user["bootstrap_period"].start_date
        line = self._a_card_payment_line(
            seed_user, db, "ACH DEBIT CAPITAL ONE      MOBILE PMT",
        )
        envelope = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
        )
        a_later_period(seed_user)
        # The payback through its own producer (plan step balance:X-bi-7c),
        # then settled on the bank's day as the owner would settle it.
        payback = payback_row_of(
            db.session, seed_user, envelope, Decimal("60.00"), bank_day,
        )
        transaction_service.settle_transaction(
            payback,
            settle_day=SettleDay(day=bank_day, basis=SettledDayBasisEnum.ENTERED),
        )
        db.session.commit()

        pane = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        ).get_data(as_text=True)

        assert "CC Payback: Groceries" in pane, (
            "the payback was not offered at all, so the tag assertions below "
            "would be quantified over a pane that lists nothing"
        )
        # A settled row renders as its PAYMENT (plan step
        # ``credit_card:CC-5-4a-1``, ruling **R-CC43**): the candidate's id
        # carries the covering movement's kind and id, where through
        # ``CC-5-3`` it carried ``transaction-<row id>``.
        (payment,) = payback.covering_movements
        assert f'id="row-{line.id}-settlement-{payment.id}"' in pane, (
            "the payback did not render in the CANDIDATE list, so this case "
            "is not exercising the block that carries the caveat"
        )
        assert "not a line of its own" in pane
        assert "never shows it as a line by itself" in pane

    def test_the_pane_does_NOT_tag_a_row_the_bank_would_have_shown(
        self, auth_client, db, seed_user,
    ):
        """The discriminating half, without which the pair grades nothing.

        A tag on every row would withdraw the alarm from the payments the bank
        really did fail to make, which is the half of ruling **R-FP** this
        list exists for.  The two cases have DISJOINT expectations on the same
        two strings, so a render that tagged unconditionally fails here and a
        render that tagged nothing fails above.
        """
        bank_day = seed_user["bootstrap_period"].start_date
        line = self._a_card_payment_line(
            seed_user, db, "ACH DEBIT NOTHING EXPLAINS THIS",
        )
        # **NOT the line's own `-$500.00`.**  A row that matches the figure is
        # PROPOSED, and a proposal renders in the pane's other list, which
        # carries no caveat markup at all -- so the case would pass however
        # this block behaved.  See the class docstring.
        ghost = a_transaction(
            seed_user, name="Ghost Payment", amount="123.45",
            status=StatusEnum.DONE, settled_on=bank_day,
        )
        db.session.commit()

        pane = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        ).get_data(as_text=True)

        # As its payment (ruling **R-CC43**; the case above says why).
        (payment,) = ghost.covering_movements
        assert f'id="row-{line.id}-settlement-{payment.id}"' in pane, (
            "the row was not offered in the CANDIDATE list, so the absence "
            "assertions below would pass over a block that never ran"
        )
        assert "not a line of its own" not in pane
        assert "never shows it as a line by itself" not in pane


class TestTheReceiptOffersOneStandingRulePerMerchant:
    """Ruling **bank_import:R-IB** (developer, 2026-08-30).

    The card carried an *always, for this merchant* checkbox until that
    ruling. A standing rule is ONE fact per merchant and a card is one LINE,
    so on the developer's own pass the page asked one question **86 times** --
    Amazon 26, Walmart 13, Food Lion 12. The offer is on the RECEIPT now,
    once per merchant, about what the door actually APPLIED.
    """

    @staticmethod
    def _ok_a_swipe(auth_client, seed_user, line, envelope):
        """OK one card into *envelope* and return the answering body."""
        page = _page(auth_client, seed_user)
        chosen = _choosing(
            reconcile_form_fields(page),
            f"destination-{line.id}", str(envelope.id),
        )
        response = _post(
            auth_client, seed_user, chosen + [("ok", str(line.id))], page,
        )
        assert response.status_code == 200
        return response.get_data(as_text=True)

    def test_the_receipt_offers_the_rule_the_pass_actually_filed(
        self, auth_client, db, seed_user,
    ):
        """The offer names the merchant, the count and where it went."""
        envelope, line = _a_swipe_a_rule_files(seed_user, db)

        body = self._ok_a_swipe(auth_client, seed_user, line, envelope)

        assert "Should any of these stand?" in body
        assert "Always file Lowe&#39;s in" in body
        assert f'name="rule_merchant-{the_merchant_id(seed_user, "Lowe\'s")}"' in body

    def test_pressing_it_records_the_rule(
        self, auth_client, db, seed_user,
    ):
        """The offer's own bytes go back to the shipped rule door."""
        envelope, line = _a_swipe_a_rule_files(seed_user, db)
        merchant_id = the_merchant_id(seed_user, "Lowe's")
        body = self._ok_a_swipe(auth_client, seed_user, line, envelope)
        db.session.query(MerchantRule).delete()
        db.session.commit()

        offered = form_fields(
            body,
            f"/accounts/{seed_user['account'].id}/statements/reconcile/merchants",
        )
        chosen = _choosing(
            offered, f"rule-{merchant_id}", f"t:{envelope.template_id}",
        )
        response = auth_client.post(
            f"/accounts/{seed_user['account'].id}"
            f"/statements/reconcile/merchants",
            data=MultiDict([("csrf_token", "x")] + chosen),
        )

        assert response.status_code == 200
        rule = db.session.query(MerchantRule).filter_by(
            merchant_id=merchant_id,
        ).one()
        assert rule.template_id == envelope.template_id

    def test_the_offer_OPENS_on_not_now_and_writes_nothing_unpressed(
        self, auth_client, db, seed_user,
    ):
        """Nothing is pre-selected: the owner has not said it yet.

        The destination they picked is a fact about THIS purchase; whether it
        should stand is a different question about the future, and a radio
        group arriving on the answer would make Save record something nobody
        chose.
        """
        envelope, line = _a_swipe_a_rule_files(seed_user, db)
        merchant_id = the_merchant_id(seed_user, "Lowe's")
        body = self._ok_a_swipe(auth_client, seed_user, line, envelope)
        db.session.query(MerchantRule).delete()
        db.session.commit()

        offered = form_fields(
            body,
            f"/accounts/{seed_user['account'].id}/statements/reconcile/merchants",
        )
        assert (f"rule-{merchant_id}", "unset") in offered, (
            "the offer arrived pre-selected, so Save would record an answer "
            "the owner never gave"
        )

        response = auth_client.post(
            f"/accounts/{seed_user['account'].id}"
            f"/statements/reconcile/merchants",
            data=MultiDict([("csrf_token", "x")] + offered),
        )

        assert response.status_code == 200
        assert db.session.query(MerchantRule).count() == 0

    def test_ONE_offer_however_many_lines_that_merchant_has(
        self, auth_client, db, seed_user,
    ):
        """The grain the ruling corrects, at the smallest size that shows it.

        Two Lowe's swipes filed into the same envelope are ONE answer, not
        two: a rule keys on ``template_id``, so every pay period's copy of an
        envelope is the same rule. On the developer's own data this is why the
        contradiction rate is zero across 10 repeated merchants.
        """
        envelope, first = _a_swipe_a_rule_files(seed_user, db)
        second = an_unexplained_outflow(
            seed_user, merchant="Lowe's", amount="-12.10",
        )
        db.session.commit()
        merchant_id = the_merchant_id(seed_user, "Lowe's")

        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page)
        for line in (first, second):
            fields = _choosing(
                fields, f"destination-{line.id}", str(envelope.id),
            )
        response = _post(auth_client, seed_user, fields + [
            ("ok", str(first.id)), ("ok", str(second.id)),
        ], page)

        body = response.get_data(as_text=True)
        assert body.count(f'name="rule_merchant-{merchant_id}"') == 1, (
            "one merchant was asked about more than once"
        )
        assert "You filed 2 <strong>Lowe&#39;s</strong>" in body


class TestTheROUTEHandsTheOfferWhatTheDoorAPPLIED:
    """The SEAM, graded where the two derivations differ.

    ``rules_worth_offering`` takes the APPLIED items as a PARAMETER (the
    id set ``applied_line_ids`` until plan step ``bank_import:X-gx``, the
    items themselves since), so a service test can only grade what a caller
    passes -- and an adversarial review proved the gap by hand: replacing the
    route's

        frozenset(l for item in outcome.applied for l in item.line_ids)

    with the pre-ruling ``frozenset(item["line_id"] for item in creations)``
    left **11,969 tests green**, shipping the exact regression ruling
    **bank_import:R-IB** exists to make unconstructible.  The route hands
    ``outcome.applied`` now, and the equivalent regression is an item built
    from the submission rather than from the door.

    **Choosing the refusal is the whole difficulty**, because
    ``rules_worth_offering`` has more than one way to drop a line and only
    one of them is the seam. A destination the pass does not offer is dropped
    by its own arm, and since plan step ``bank_import:X-gx`` a line no applied
    item names a merchant for -- not applied, or merchant-less -- is dropped
    by the other (a line that was not ``creatable`` had an arm of its own
    until then; an answer the rule door would refuse is not dropped but
    carried as ``blocked``). The refusal used here trips none of them: a line
    past the saved pay calendar
    IS creatable, is filed to a NEW envelope under an ACTIVE category -- an
    answer the rule door takes -- and the create door refuses it by name at
    ``scope.period_holding``. So the only thing that can keep it out of the
    offer is the narrowing this class is about.
    """

    def test_a_line_the_door_REFUSED_is_not_in_the_receipts_offer(
        self, auth_client, db, seed_user,
    ):
        """One merchant lands, one is refused; only the lander is offered."""
        envelope, lands = _a_swipe_a_rule_files(seed_user, db)
        db.session.query(MerchantRule).delete()
        far = a_bank_line(
            seed_user, an_import(seed_user), amount="-40.00",
            posted_on=date(2031, 3, 4), merchant="Faraway Co",
        )
        db.session.commit()
        category = db.session.query(Category).filter(
            Category.user_id == seed_user["user"].id,
            Category.is_active.is_(True),
        ).first()

        # **Posted directly and not through ``_post``**, and deliberately: the
        # far line's ADD tab is SHUT (its ``withheld`` names the missing pay
        # period), so no card renders a destination for it and no browser
        # could send this. A stale page is how it arises -- the calendar is
        # extended, the page is drawn, the schedule is rolled back -- and the
        # per-item SAVEPOINT is what this is about either way.
        response = auth_client.post(
            _url(seed_user["account"].id),
            data=MultiDict([
                ("csrf_token", "x"),
                ("ok", str(lands.id)),
                (f"verb-{lands.id}", "add"),
                (f"destination-{lands.id}", str(envelope.id)),
                ("ok", str(far.id)),
                (f"verb-{far.id}", "add"),
                (f"destination-{far.id}", "new"),
                (f"envelope_name-{far.id}", "Faraway"),
                (f"category_id-{far.id}", str(category.id)),
            ]),
        )

        assert response.status_code == 200
        body = response.get_data(as_text=True)
        assert "No pay period covers 2031-03-04" in body, (
            "the door did not refuse the far line, so this grades nothing"
        )
        assert f'name="rule_merchant-{the_merchant_id(seed_user, "Lowe\'s")}"' \
            in body, "the merchant that LANDED earned no offer"
        assert 'name="rule_merchant-' + str(
            the_merchant_id(seed_user, "Faraway Co"),
        ) + '"' not in body, (
            "a purchase the door REFUSED earned a standing-rule offer -- the "
            "next import would auto-file that merchant with no press"
        )


class TestAProposedCardAppliesFromThisPageAndItsPaneLoads:
    """The near tier's own act, walked end to end on the Reconcile page.

    **Both halves were ungraded and an adversarial review measured it**: with
    the page's hidden ``residual-<line>`` (``consent-<line>`` since plan step
    ``bank_import:X-gp``) deleted the whole tracked suite
    stayed green at 4,516 passed, while the same mutation on the review
    queue's own input fails a case by name.  One of the two emission sites
    was checked and the other was not, and it is the newer one that a browser
    now depends on: the accept door exempts no shape since plan step
    ``bank_import:X-gj-1b``, so a proposal that states no figure REFUSES.
    """

    @staticmethod
    def _near_miss(seed_user, db):
        """Stage the developer's own Geico case: a bill settled 3 cents off.

        Returns:
            ``(line, txn)`` -- the bank line and the row a tier will pair it
            with, three cents apart, which is what makes the proposal a NEAR
            MISS rather than an exact match.
        """
        an_envelope(seed_user)
        line = an_unexplained_outflow(
            seed_user, merchant="Geico", amount="-178.29",
        )
        txn = a_transaction(
            seed_user, name="Geico", amount="178.32",
            status=StatusEnum.DONE, settled_on=line.posted_on,
        )
        db.session.commit()
        return line, txn

    def test_the_page_emits_the_figure_the_proposal_states(
        self, auth_client, db, seed_user,
    ):
        """The control the mutation deleted, asserted by name and value.

        It is a HIDDEN input, so it is not something a case can discover by
        pressing: nothing else in this file would notice it going away.
        """
        line, _ = self._near_miss(seed_user, db)

        fields = reconcile_form_fields(_page(auth_client, seed_user))

        assert (f"consent-{line.id}", "0.03") in fields, (
            "the card stated no difference, so the door would refuse the "
            "very act this tier exists to offer"
        )

    def test_OK_on_a_proposed_card_REPRICES_the_row(
        self, auth_client, db, seed_user,
    ):
        """Scrape the page, press OK, and check the money moved.

        The loop the file's own header asks for: the page's bytes go back to
        the door, so the figure the owner agreed to and the figure the door
        wrote are the same derivation rather than two that agree by reading.
        """
        line, txn = self._near_miss(seed_user, db)
        page = _page(auth_client, seed_user)
        fields = reconcile_form_fields(page)

        assert (f"verb-{line.id}", "match") in fields, (
            "the card did not open on MATCH, so this grades the wrong verb"
        )
        response = _post(
            auth_client, seed_user, fields + [("ok", str(line.id))], page,
        )

        assert response.status_code == 200
        db.session.expire_all()
        assert db.session.query(StatementMatch).count() == 1
        assert settled_figure(txn) == Decimal("178.29"), (
            "the row must book what the BANK took"
        )

    def test_the_MATCH_pane_LOADS_for_a_proposed_card(
        self, auth_client, db, seed_user,
    ):
        """The pane a proposal card asks for on its first open.

        **It answered 404 for every proposal until plan step
        ``bank_import:X-gj-1b``**, because the route resolved the line in
        ``review.unmatched`` and ``_unexplained`` takes a proposal's line out
        of that list before it exists -- 137 of the developer's 137 proposal
        cards, each a spinner that never resolved.  htmx does not swap a 4xx,
        so the owner saw *Finding the rows this could be...* for ever.
        """
        line, _ = self._near_miss(seed_user, db)

        response = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        )

        assert response.status_code == 200, (
            "a proposed card's MATCH pane must load like any other"
        )
        assert f'name="rows-{line.id}"' in response.get_data(as_text=True), (
            "the pane rendered none of the proposal's own rows"
        )

    def test_the_TRIGGER_does_not_contain_the_control_it_replaces(
        self, auth_client, db, seed_user,
    ):
        """The consent box may not sit inside the element that re-renders it.

        **The workbench carries this control and this pane shipped without
        it**, which is how the same defect arrived twice: ticking the consent
        fired the re-render, and the swap replaced it with a fresh unticked
        one, so the owner could never keep it ticked and Apply carried no
        figure -- with every server test green.  Asserted over the MARKUP,
        because the defect is a containment relation and nothing else in the
        tree can see one.

        The rows must be INSIDE, which is the other half and is what makes
        unticking a proposed row re-price at all: a change event bubbles to
        ancestors only.
        """
        line, _ = self._near_miss(seed_user, db)
        pane = auth_client.post(
            _match_url(seed_user["account"].id, line.id),
            data={"csrf_token": "x"},
        ).get_data(as_text=True)

        inside = controls_inside_the_trigger(pane)

        assert f"rows-{line.id}" in inside, (
            "the row checkboxes are outside the element whose change "
            "re-prices them, so unticking one changes the submission and "
            "re-prices nothing"
        )
        assert f"consent-{line.id}" not in inside, (
            "the consent control is inside the element that replaces it, so "
            "ticking it discards the tick"
        )
