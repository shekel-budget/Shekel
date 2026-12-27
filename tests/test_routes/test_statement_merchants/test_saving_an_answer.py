"""Saving one merchant's answer: the door, the view it returns to, and what it refuses."""

from app.models.account import Account
from tests.test_routes._statement_forms import rule_form_controls
from tests.test_services.test_statement_match._builders import (
    a_merchant,
    a_rule,
    a_transaction,
    the_merchant_id,
)

from ._helpers import _url, _page, _counts, _edit_links, _save_action, _rows, _rule_of


class TestTheAnswerDoor:
    """One merchant in, one sentence out, and nothing else changed."""

    def test_it_records_the_answer_the_page_submitted(
        self, auth_client, db, seed_user,
    ):
        """The round trip: read the page, post its bytes, read the row."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
        )
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = f"t:{envelope.template_id}"
        payload["csrf_token"] = "x"

        response = auth_client.post(_save_action(page), data=payload)

        assert response.status_code == 200
        assert _rule_of(db, merchant.id).template_id == envelope.template_id

    def test_its_answer_IS_the_screen_and_carries_the_receipt(
        self, auth_client, db, seed_user,
    ):
        """The POST re-renders the body, so a swap cannot drift from a reload."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
        )
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = f"t:{envelope.template_id}"
        payload["csrf_token"] = "x"

        body = auth_client.post(
            _save_action(page), data=payload,
        ).get_data(as_text=True)

        assert "Walmart goes in Groceries." in body
        assert 'id="statement-merchants-body"' in body

    def test_a_recorded_answer_CLOSES_the_row(
        self, auth_client, db, seed_user,
    ):
        """The control is done with, and the row states what it now says.

        **The firing control for the fresh derivation**: re-rendering from the
        pass's own BEFORE value would leave the row open showing the answer it
        had before the write.
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = "never"
        payload["csrf_token"] = "x"

        body = auth_client.post(
            _save_action(page), data=payload,
        ).get_data(as_text=True)

        assert rule_form_controls(body) == {}
        assert "Never a purchase" in body

    def test_the_counts_MOVE_with_the_answer(
        self, auth_client, db, seed_user,
    ):
        """The filter bar is re-derived, not carried over from the render.

        **The firing control for re-deriving after the write.**  A pass that
        answered with the state it replaced would leave the bar reading
        *You have not said 1* over a merchant that had just been answered for.
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = "never"
        payload["csrf_token"] = "x"

        before = _counts(_page(auth_client, seed_user["account"].id))
        after = _counts(
            auth_client.post(_save_action(page), data=payload)
            .get_data(as_text=True)
        )

        assert before == {"All": 1, "You have not said": 1, "Answered": 0}
        assert after == {"All": 1, "You have not said": 0, "Answered": 1}

    def test_a_REFUSED_answer_is_a_designed_400_that_keeps_the_row_open(
        self, auth_client, db, seed_user,
    ):
        """A refusal is fixed in the control that was being used.

        htmx leaves a 4xx non-swapping unless the response is marked, and a
        refusal that renders NOTHING reads as a broken button -- so the body
        comes back carrying the sentence, with the control still there.
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        payload = dict(rule_form_controls(page))
        # A NEW ENVELOPE stated by halves: a name with no category, which the
        # door refuses by its own rule.
        payload[f"rule-{merchant.id}"] = "new"
        payload[f"rule_name-{merchant.id}"] = "Fuel"
        payload[f"rule_category-{merchant.id}"] = ""
        payload["csrf_token"] = "x"

        response = auth_client.post(_save_action(page), data=payload)
        body = response.get_data(as_text=True)

        assert response.status_code == 400
        assert "needs both a name and a category" in body
        assert rule_form_controls(body) != {}
        assert _rule_of(db, merchant.id) is None

    def test_an_answer_is_RESTATED_and_never_withdrawn(
        self, auth_client, db, seed_user,
    ):
        """Ruling **R-GS**: this door cannot empty the directory.

        The control renders no *I have not said* option for an answered
        merchant, so there is no submission that means *forget what I said* --
        and a crafted body saying it changes nothing rather than deleting the
        row.
        """
        a_rule(seed_user, "Walmart", always_ask=True)
        db.session.commit()
        merchant_id = the_merchant_id(seed_user, "Walmart")

        response = auth_client.post(
            _url(seed_user["account"].id, edit=merchant_id),
            data={
                "csrf_token": "x",
                f"rule_merchant-{merchant_id}": str(merchant_id),
                f"rule-{merchant_id}": "unset",
            },
        )

        assert response.status_code == 200
        assert _rule_of(db, merchant_id) is not None


class TestTheViewSurvivesEveryPress:
    """The filter, the search and the ceiling ride every link and the door.

    Without that, a Save pressed under *You have not said* answers with the
    whole list and the page the owner was working reorganises under them --
    which is the register's own reason for putting its ``all`` flag on its
    door's URL.
    """

    def test_the_edit_link_carries_the_filter(
        self, auth_client, db, seed_user,
    ):
        """Opening a row from a filtered list stays in the filter."""
        merchant = a_merchant(seed_user, "Duke Energy")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, show="unsaid")

        href = _edit_links(page)["Duke Energy"]

        assert f"edit={merchant.id}" in href
        assert "show=unsaid" in href

    def test_the_edit_link_carries_the_search(
        self, auth_client, db, seed_user,
    ):
        """And the search, for the same reason."""
        a_merchant(seed_user, "Duke Energy")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, q="duke")

        assert "q=duke" in _edit_links(page)["Duke Energy"]

    def test_the_search_form_carries_the_filter_as_a_control(
        self, auth_client, db, seed_user,
    ):
        """A GET form serialises its own controls and drops its action's query.

        **The firing control for the hidden inputs.**  Without them, searching
        from inside a filter would silently drop back to *All*.
        """
        a_merchant(seed_user, "Duke Energy")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, show="unsaid")

        assert 'name="show" value="unsaid"' in page

    def test_a_save_answers_with_the_filter_it_was_pressed_under(
        self, auth_client, db, seed_user,
    ):
        """The door's own action URL carries the view.

        Answered under *You have not said*, the merchant leaves that filter --
        which is right, and it is only legible because the filter survived.
        """
        merchant = a_merchant(seed_user, "Walmart")
        a_merchant(seed_user, "Audible")
        db.session.commit()

        body = auth_client.post(
            _url(seed_user["account"].id, show="unsaid", edit=merchant.id),
            data={
                "csrf_token": "x",
                f"rule_merchant-{merchant.id}": str(merchant.id),
                f"rule-{merchant.id}": "never",
            },
        ).get_data(as_text=True)

        assert "Walmart is never a purchase." in body
        # Still on the unanswered filter, which no longer holds Walmart.
        assert "Audible" in body


class TestTheSaveFormCarriesWhereItCameFrom:
    """The door's action, which is what a refusal re-renders from.

    **This is the half of `_recorded_nothing` that did not ship.**  Its
    docstring says the row stays open so the owner can fix the answer they were
    giving; `save_action` was built from `_view_args`, which deliberately omits
    the open row, so every real POST read `edit` as absent and the 400 body
    rendered the whole list with no control at all.
    """

    def test_the_action_names_the_row_being_edited(
        self, auth_client, db, seed_user,
    ):
        """Read off the page, because that is what a browser posts to."""
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        action = _save_action(
            _page(auth_client, seed_user["account"].id, edit=merchant.id),
        )

        assert f"edit={merchant.id}" in action

    def test_the_action_carries_the_filter_and_the_search(
        self, auth_client, db, seed_user,
    ):
        """So a save answers with the view the owner was working in.

        Graded nowhere before: `TestTheViewSurvivesEveryPress` reads the EDIT
        links and the search form's hidden inputs, and never the one place the
        view reaches the PRESS.
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        action = _save_action(
            _page(
                auth_client, seed_user["account"].id,
                show="unsaid", q="wal", edit=merchant.id,
            ),
        )

        assert "show=unsaid" in action
        assert "q=wal" in action
        assert f"edit={merchant.id}" in action

    def test_a_refusal_posted_to_that_action_keeps_the_control(
        self, auth_client, db, seed_user,
    ):
        """The whole point, exercised the way a browser would.

        The half-typed envelope name is still on the page, in a control the
        owner can correct -- rather than a sentence over a list they have to
        re-navigate.
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()
        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = "new"
        payload[f"rule_name-{merchant.id}"] = "Fuel"
        payload[f"rule_category-{merchant.id}"] = ""
        payload["csrf_token"] = "x"

        body = auth_client.post(
            _save_action(page), data=payload,
        ).get_data(as_text=True)

        assert f"rule-{merchant.id}" in rule_form_controls(body)
        assert "needs both a name and a category" in body

    def test_an_answered_merchant_LEAVES_the_unanswered_filter(
        self, auth_client, db, seed_user,
    ):
        """What the save's own filter is FOR, asserted as absence.

        The case that named this claim asserted the receipt sentence and a
        second merchant's presence, both of which are true under every filter.
        An adversarial mutation that made the save forget the filter left it
        green.
        """
        merchant = a_merchant(seed_user, "Walmart")
        a_merchant(seed_user, "Audible")
        db.session.commit()
        page = _page(
            auth_client, seed_user["account"].id,
            show="unsaid", edit=merchant.id,
        )
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = "never"
        payload["csrf_token"] = "x"

        body = auth_client.post(
            _save_action(page), data=payload,
        ).get_data(as_text=True)

        assert "Walmart" not in _rows(body)
        assert "Audible" in _rows(body)


class TestTheDoorRefusesWhatItCannotAnswerFor:
    """The write door's own refusals, at the door rather than one tier down."""

    def test_a_merchant_of_ANOTHER_account_is_refused_not_500(
        self, auth_client, db, seed_user,
    ):
        """A crafted body naming a merchant this account has never seen.

        Covered at the service and at a sibling door; this door's own
        400-rather-than-500 was unpinned.  ``_refuse_unknown_merchants`` runs
        before any name lookup, so the refusal is a sentence rather than an
        ``IntegrityError`` escaping the item's savepoint.
        """
        sibling = Account(
            user_id=seed_user["user"].id,
            account_type_id=seed_user["account"].account_type_id,
            name="Second Checking",
        )
        db.session.add(sibling)
        db.session.flush()
        elsewhere = a_merchant(seed_user, "Audible", account=sibling)
        db.session.commit()

        response = auth_client.post(
            _url(seed_user["account"].id),
            data={
                "csrf_token": "x",
                f"rule_merchant-{elsewhere.id}": str(elsewhere.id),
                f"rule-{elsewhere.id}": "never",
            },
        )

        assert response.status_code == 400
        assert _rule_of(db, elsewhere.id) is None

    def test_a_submission_naming_NO_merchant_prints_no_receipt(
        self, auth_client, db, seed_user,
    ):
        """``StatedRules((), (), 0)`` is truthy, so the card rendered anyway.

        It fell into the no-op arm and told the owner *"that was already your
        answer"* about a submission that named nobody.  Crafted-request-only,
        so the cost is a misleading sentence rather than a wrong write.
        """
        a_merchant(seed_user, "Audible")
        db.session.commit()

        body = auth_client.post(
            _url(seed_user["account"].id), data={"csrf_token": "x"},
        ).get_data(as_text=True)

        assert "already your answer" not in body
        assert "What that recorded" not in body
