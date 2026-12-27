"""Whose page it is, what its address may ask, and what it shows of each merchant."""

import re

import pytest

from app.models.account import Account
from app.models.user import User, UserSettings
from app.services import auth_service
from app.routes.accounts.statement_merchants import SEARCH_MAX_LENGTH
from app.services.statement_match import DIRECTORY_LIMIT
from app.services.statement_match._directory import NOT_SAID
from tests.test_routes._statement_forms import rule_form_controls
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_merchant,
    a_rule,
    a_transaction,
    an_import,
    the_merchant_id,
)

from ._helpers import (
    _CARD_PAYMENT,
    _url,
    _page,
    _filters,
    _edit_links,
    _save_action,
    _search_url,
    _rows,
    _rule_of,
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
            email="merchantstranger@shekel.local",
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
        # COMMITTED, not flushed: a request opens a transaction of its OWN, so
        # a row this fixture only flushed is one the request cannot see -- and
        # the 404 asserted below must be the OWNERSHIP gate refusing a real
        # account rather than a missing row, which is the whole point.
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

    def test_the_answer_door_is_404_for_an_account_that_is_not_yours(
        self, auth_client, db, seed_user, _someone_elses_account,
    ):
        """The write door's own gate."""
        assert auth_client.post(
            _url(_someone_elses_account), data={"csrf_token": "x"},
        ).status_code == 404

    def test_the_answer_door_URL_still_routes_for_the_owner(
        self, auth_client, db, seed_user,
    ):
        """The pairing for the door that writes."""
        assert auth_client.post(
            _url(seed_user["account"].id), data={"csrf_token": "x"},
        ).status_code == 200


class TestTheQueryArgumentsAreRefusedRatherThanIgnored:
    """A value that names nothing is a tampered or stale request.

    **404 rather than a rendered apology**, which is the answer
    ``_reconcile_query.requested_tab`` already gives for the same shape:
    nothing composes these URLs by hand, so silently falling back to the
    default would let a broken link look like a working page.
    """

    def test_a_filter_that_names_no_filter_is_404(
        self, auth_client, db, seed_user,
    ):
        """The firing control for the filter's own refusal."""
        assert auth_client.get(
            _url(seed_user["account"].id, show="nonsense"),
        ).status_code == 404

    def test_every_link_the_filter_bar_renders_answers_200(
        self, auth_client, db, seed_user,
    ):
        """The pairing: the refusal above is about the VALUE, not the page.

        **It FOLLOWS the bar's own hrefs** rather than composing what it
        expects them to be.  A filter renamed in the service without its link
        being rebuilt ships a tab that 404s, and a case that built the URLs
        itself would agree with the mistake instead of finding it.
        """
        a_merchant(seed_user, "Audible")
        db.session.commit()
        page = _page(auth_client, seed_user["account"].id)

        bar = _filters(page)

        assert set(bar) == {"All", "You have not said", "Answered"}
        for label, (href, _) in bar.items():
            assert auth_client.get(href).status_code == 200, (
                f"the {label} tab leads to a page that does not render"
            )

    @pytest.mark.parametrize("spelling", ["abc", "0", "-3", "007", "%C2%B2"])
    def test_an_open_row_that_names_no_well_formed_id_is_404(
        self, auth_client, db, seed_user, spelling,
    ):
        """The id half is exactly as strict as every other id on this screen.

        Through :func:`~app.utils.digit_strings.parse_row_id`, which is what
        refuses ``'0'``, ``'007'`` and a non-ASCII digit -- the last of which
        was a 500 on a sibling door before that function was applied there.
        """
        assert auth_client.get(
            _url(seed_user["account"].id, edit=spelling),
        ).status_code == 404

    def test_an_open_row_this_account_has_never_seen_is_404(
        self, auth_client, db, seed_user,
    ):
        """Well-formed and unknown is still a 404, not a page with no control.

        **The firing control for the route's own check.**  Without it the page
        would render normally with every row closed, so a stale link would
        look like a working page that had simply forgotten the request.
        """
        a_merchant(seed_user, "Audible")
        db.session.commit()

        assert auth_client.get(
            _url(seed_user["account"].id, edit=9_999_999),
        ).status_code == 404

    def test_a_merchant_of_ANOTHER_account_cannot_be_opened(
        self, auth_client, db, seed_user,
    ):
        """The ownership half, on a sibling account of the SAME owner.

        A merchant is per ACCOUNT, so this is a 404 about THIS account rather
        than about this user -- which a check written against the owner alone
        would have missed.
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

        assert auth_client.get(
            _url(seed_user["account"].id, edit=elsewhere.id),
        ).status_code == 404

    def test_the_open_row_URL_still_routes_for_a_merchant_it_holds(
        self, auth_client, db, seed_user,
    ):
        """The pairing for both refusals above."""
        merchant = a_merchant(seed_user, "Audible")
        db.session.commit()

        assert auth_client.get(
            _url(seed_user["account"].id, edit=merchant.id),
        ).status_code == 200


class TestOnlyOneMerchantIsEverOnTheWire:
    """The structural claim of the step, read off the rendered markup.

    The register renders one control per merchant and submits all of them, and
    three defects of the shape *saving one merchant changed or refused a
    second* have been found on that form: a deactivated template made a select
    fall onto *I have not said* and the next Save WITHDREW a rule; an archived
    category made another fall onto the empty option, so a Save aimed at one
    merchant printed a refusal for a merchant the owner never touched; and the
    incomplete-new-envelope short-circuit reported "nothing changed" for a
    third.

    **A page carrying one merchant makes all three unconstructible.**
    """

    @pytest.fixture()
    def _three_merchants(self, db, seed_user):
        """Stage three merchants, one of them answered.

        Returns:
            The merchant row the cases open.
        """
        a_merchant(seed_user, "Audible")
        target = a_merchant(seed_user, "Duke Energy")
        a_rule(seed_user, "Walmart", always_ask=True)
        db.session.commit()
        return target

    def test_a_page_with_no_row_open_submits_NOTHING(
        self, auth_client, db, seed_user, _three_merchants,
    ):
        """A closed list carries no control at all.

        **The firing control for the whole design.**  Were the rows rendered
        as controls and merely styled shut, this would find them -- and the
        blast radius the step exists to remove would still be there.
        """
        page = _page(auth_client, seed_user["account"].id)

        assert rule_form_controls(page) == {}

    def test_an_OPEN_page_submits_exactly_one_merchant(
        self, auth_client, db, seed_user, _three_merchants,
    ):
        """One merchant's fields, and only that merchant's.

        Read as what a BROWSER would submit -- every control the page renders,
        at the value it renders -- rather than as a search for markup.
        """
        page = _page(
            auth_client, seed_user["account"].id,
            edit=_three_merchants.id,
        )

        controls = rule_form_controls(page)

        assert set(controls) == {
            f"rule_merchant-{_three_merchants.id}",
            f"rule-{_three_merchants.id}",
            f"rule_name-{_three_merchants.id}",
            f"rule_category-{_three_merchants.id}",
        }
        assert controls[f"rule_merchant-{_three_merchants.id}"] == str(
            _three_merchants.id,
        )

    def test_the_other_merchants_are_still_LISTED(
        self, auth_client, db, seed_user, _three_merchants,
    ):
        """Opening one row does not hide the rest.

        The pairing for the case above: a page that submitted one merchant by
        rendering only one merchant would satisfy it and would not be a
        directory.
        """
        page = _page(
            auth_client, seed_user["account"].id,
            edit=_three_merchants.id,
        )

        assert "Audible" in page
        assert "Walmart" in page
        assert "Duke Energy" in page

    def test_saving_one_merchant_leaves_every_other_answer_untouched(
        self, auth_client, db, seed_user, _three_merchants,
    ):
        """The property all three historic defects violated, measured.

        Posting the page's OWN bytes for one merchant must not write, refuse,
        or withdraw an answer for any other.
        """
        answered = the_merchant_id(seed_user, "Walmart")
        before = _rule_of(db, answered)
        assert before is not None and before.never_a_purchase is False

        page = _page(
            auth_client, seed_user["account"].id,
            edit=_three_merchants.id,
        )
        payload = dict(rule_form_controls(page))
        payload[f"rule-{_three_merchants.id}"] = "never"
        payload["csrf_token"] = "x"

        response = auth_client.post(_save_action(page), data=payload)

        assert response.status_code == 200
        assert _rule_of(db, _three_merchants.id).never_a_purchase is True
        # Walmart is untouched: still stored, still *ask me every time*.
        after = _rule_of(db, answered)
        assert after is not None
        assert after.never_a_purchase is False
        assert after.template_id is None


class TestWhatThePageStates:
    """What a closed row says, and what the page says about the whole account."""

    def test_an_unanswered_merchant_says_so_and_offers_to_be_answered(
        self, auth_client, db, seed_user,
    ):
        """The row X-gk exists for: no answer, no waiting line, still askable."""
        merchant = a_merchant(seed_user, "Duke Energy")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id)

        # **ASSERTED ON THE ROW, NOT ON THE PAGE.**  `NOT_SAID` and the
        # UNANSWERED filter's own label are the SAME STRING, and the filter bar
        # renders it on every page -- so `"You have not said" in page` was
        # satisfied by the tab whatever the row said.  Measured by an
        # adversarial mutation 2026-08-31: changing what `says_of` returns for
        # an unanswered merchant to nonsense left this case green.
        assert _rows(page)["Duke Energy"].says == NOT_SAID
        assert "Duke Energy" in _edit_links(page)
        assert f"edit={merchant.id}" in _edit_links(page)["Duke Energy"]

    def test_an_answered_merchant_states_its_answer_without_a_control(
        self, auth_client, db, seed_user,
    ):
        """A closed answered row is a SENTENCE, not a select showing it."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="500.00", is_envelope=True,
        )
        a_rule(seed_user, "Walmart", template_id=envelope.template_id)
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id)

        assert "Groceries" in page
        assert rule_form_controls(page) == {}

    def test_the_activity_column_states_the_count_and_the_day(
        self, auth_client, db, seed_user,
    ):
        """What makes a bank abbreviation answerable."""
        statement = an_import(seed_user)
        day = seed_user["bootstrap_period"].start_date
        a_bank_line(
            seed_user, statement, amount="-18.00", posted_on=day,
            merchant="Fid Bkg Svc Llc Moneyline",
        )
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id)

        # **THE FIGURE, not just the day.**  This asserted the name and the
        # date and never the number, so printing `99` for every merchant left
        # it green (adversarial mutation 2026-08-31) -- and the count is
        # precisely what the design says turns a bank abbreviation into a
        # merchant somebody recognises.  A wrong count is a wrong answer shown
        # to the owner.
        row = _rows(page)["Fid Bkg Svc Llc Moneyline"]

        assert row.lines == "1"
        assert row.last_seen == str(day)

    def test_an_account_with_no_merchants_says_where_they_come_from(
        self, auth_client, db, seed_user,
    ):
        """The empty state points at the act that fills the page."""
        page = _page(auth_client, seed_user["account"].id)

        assert "have not named a merchant" in page

    def test_a_merchant_that_pays_an_account_warns_on_its_open_row(
        self, auth_client, db, seed_user,
    ):
        """Ruling **R-GJ**, inherited from the shared row producer.

        Two of the four answers are refused by the door for such a merchant,
        and the control says so rather than letting the refusal be the first
        the owner hears of it.
        """
        statement = an_import(seed_user)
        a_bank_line(
            seed_user, statement, amount="-500.00",
            merchant="Capital One Mobile Pmt",
            source_category=_CARD_PAYMENT,
        )
        db.session.commit()
        merchant_id = the_merchant_id(seed_user, "Capital One Mobile Pmt")

        page = _page(auth_client, seed_user["account"].id, edit=merchant_id)

        assert "payment to an account you hold" in page


class TestTheCeilingIsSaidOnTheScreen:
    """A truncated list that does not say so is a page claiming to be whole."""

    @pytest.fixture()
    def _past_the_ceiling(self, db, seed_user):
        """Stage one merchant past :data:`DIRECTORY_LIMIT`."""
        for ordinal in range(DIRECTORY_LIMIT + 1):
            a_merchant(seed_user, f"Merchant {ordinal:04d}")
        db.session.commit()

    def test_the_page_says_how_many_it_withheld(
        self, auth_client, db, seed_user, _past_the_ceiling,
    ):
        """The disclosure, and the link that lifts the bound."""
        page = _page(auth_client, seed_user["account"].id)

        assert f"Showing {DIRECTORY_LIMIT} of {DIRECTORY_LIMIT + 1}" in page
        assert "all=1" in page

    def test_the_lifted_page_says_nothing_about_a_bound(
        self, auth_client, db, seed_user, _past_the_ceiling,
    ):
        """The pairing: the footer appears only when the ceiling BINDS."""
        page = _page(auth_client, seed_user["account"].id, all=1)

        assert "Showing" not in page

    def test_a_complete_list_says_nothing_about_a_bound(
        self, auth_client, db, seed_user,
    ):
        """The other pairing: an account under the ceiling sees no footer."""
        a_merchant(seed_user, "Audible")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id)

        assert "Showing" not in page


class TestTheSearchBoxActuallySearches:
    """The GET form's controls, and the defect that froze it on one term.

    **`_view_args` carries `q` and the form renders a visible control named
    `q`**, so hidden-inputting the whole view submitted the argument TWICE.
    ``request.values.get`` takes the FIRST, which is the OLD term -- so typing
    a new merchant name re-ran the previous search forever, and clearing the
    box did not clear it.  Every link on the page carries `q` forward, so there
    was no control that escaped a search once entered.

    Found by adversarial review 2026-08-31; introduced by this step while
    removing a string comparison from the template.
    """

    @pytest.fixture()
    def _two_merchants(self, db, seed_user):
        """Stage two merchants with no shared substring."""
        a_merchant(seed_user, "Duke Energy")
        a_merchant(seed_user, "Walmart")
        db.session.commit()

    def test_the_form_emits_exactly_one_control_named_q(
        self, auth_client, db, seed_user, _two_merchants,
    ):
        """The firing control for the defect itself.

        Counted on a page that ALREADY has a search, because that is the only
        state in which the duplicate was rendered -- a first search from the
        bare page emitted one either way, which is why every existing case
        passed over it.
        """
        page = _page(auth_client, seed_user["account"].id, q="duke")

        assert page.count('name="q"') == 1

    def test_a_second_search_finds_the_SECOND_term(
        self, auth_client, db, seed_user, _two_merchants,
    ):
        """What the owner actually experiences, end to end.

        **It submits the FORM rather than a hand-built URL**, and that is the
        only way this case can see the defect: a GET form serialises every
        control it renders, so the duplicate `q` rode along in document order
        and the server read the first.  A test client told to fetch
        ``?q=walmart`` sends exactly that and would pass over the whole thing.
        Measured: with the duplicate control restored, a hand-built URL left
        this case green and only the markup count died.
        """
        account_id = seed_user["account"].id
        first = _page(auth_client, account_id, q="duke")
        assert list(_rows(first)) == ["Duke Energy"]

        second = auth_client.get(_search_url(first, account_id, "walmart"))

        assert list(_rows(second.get_data(as_text=True))) == ["Walmart"]

    def test_the_box_redisplays_what_was_typed(
        self, auth_client, db, seed_user, _two_merchants,
    ):
        """A search box that forgets the term reads as a failed search."""
        page = _page(auth_client, seed_user["account"].id, q="duke")

        assert 'value="duke"' in page

    def test_CLEAR_clears_the_search(
        self, auth_client, db, seed_user, _two_merchants,
    ):
        """`close_url` keeps the view; the Clear link must not.

        It is rendered only when there is something to clear, and it pointed at
        `close_url` -- which drops the open row and keeps `q`, so the one
        control whose whole job is to clear the search reloaded it.
        """
        page = _page(auth_client, seed_user["account"].id, q="duke")
        clear = re.search(r'href="([^"]+)"[^>]*>Clear<', page)
        assert clear is not None, "the page rendered no Clear link"

        landed = auth_client.get(clear.group(1).replace("&amp;", "&"))

        assert set(_rows(landed.get_data(as_text=True))) == {
            "Duke Energy", "Walmart",
        }

    def test_the_WHOLE_LIST_link_escapes_a_search_that_matched_nothing(
        self, auth_client, db, seed_user, _two_merchants,
    ):
        """The only way out of an empty result, and it used to lead back in.

        The sentence says *whole list* and prints the ALL count, so its link
        drops the search AND the filter.  It pointed at `close_url`, which
        keeps both.
        """
        page = _page(
            auth_client, seed_user["account"].id,
            show="unsaid", q="zzzznothing",
        )
        assert _rows(page) == {}
        escape = re.search(r'href="([^"]+)"[^>]*>whole list</a>', page)
        assert escape is not None, "the empty state offered no way out"

        landed = auth_client.get(escape.group(1).replace("&amp;", "&"))

        assert set(_rows(landed.get_data(as_text=True))) == {
            "Duke Energy", "Walmart",
        }

    def test_a_search_longer_than_the_control_can_send_is_404(
        self, auth_client, db, seed_user, _two_merchants,
    ):
        """`maxlength` is a browser courtesy; the server bounds it too.

        A value this page's own control cannot produce is a tampered or stale
        request, and takes the same 404 the two sibling arguments take.
        """
        assert auth_client.get(
            _url(seed_user["account"].id, q="a" * (SEARCH_MAX_LENGTH + 1)),
        ).status_code == 404

    def test_a_search_AT_the_bound_still_answers(
        self, auth_client, db, seed_user, _two_merchants,
    ):
        """The pairing: the refusal above is about the LENGTH, not the box."""
        assert auth_client.get(
            _url(seed_user["account"].id, q="a" * SEARCH_MAX_LENGTH),
        ).status_code == 200


class TestTheCeilingDoesNotHideTheRowYouAsked:
    """The ceiling x open-row axis, which no case varied.

    `TestTheOpenRow` never set a limit and `TestTheCeilingIsSaidOnTheScreen`
    never set `edit`, so a merchant sorting past the ceiling answered 404 with
    the sentence reserved for *this account has never seen it*.
    """

    @pytest.fixture()
    def _the_last_merchant(self, db, seed_user):
        """Stage one merchant past the ceiling, and return the LAST by name."""
        last = None
        for ordinal in range(DIRECTORY_LIMIT + 1):
            last = a_merchant(seed_user, f"Merchant {ordinal:04d}")
        db.session.commit()
        return last

    def test_opening_a_row_past_the_ceiling_still_answers(
        self, auth_client, db, seed_user, _the_last_merchant,
    ):
        """The refusal was about the CEILING while claiming to be about the
        account, which is a 404 that means something false."""
        assert auth_client.get(
            _url(seed_user["account"].id, edit=_the_last_merchant.id),
        ).status_code == 200

    def test_and_it_renders_that_row_s_control(
        self, auth_client, db, seed_user, _the_last_merchant,
    ):
        """The pairing: a 200 with no control would satisfy the case above."""
        page = _page(
            auth_client, seed_user["account"].id,
            edit=_the_last_merchant.id,
        )

        assert f"rule-{_the_last_merchant.id}" in rule_form_controls(page)
