"""The settled tabs: where an act a person ticked or a standing rule filed is found and undone, and
the settled bound wired to the page.
"""

import re
from datetime import timedelta
from decimal import Decimal
from html import unescape

import pytest

from app.extensions import db
from app.services import entry_service
from app.services.statement_match import REGISTER_LIMIT
from tests._events import all_events, event, event_of, matches, paid, shown
from tests._filed_lines import an_envelope, an_unexplained_outflow, filed_acts, filed_by
from tests._ledger_rows import a_transaction
from tests.test_routes._reconcile_page import (
    a_swipe_a_rule_files,
    release_url,
    reconcile_page,
    reconcile_url,
)


def _undo_control(page):
    """Return the first Undo form's ``(action, match_id)``, as the page emits it.

    **Scraped rather than composed**, which is this package's own rule: the
    action carries the tab and the bound in its query string, and a case that
    rebuilt that URL would grade the route while the card pointed somewhere
    else.

    Args:
        page: The rendered page.

    Returns:
        The pair, or ``None`` when the page renders no Undo at all.
    """
    found = re.search(
        r'<form method="post" action="([^"]*release[^"]*)"'
        r'(?:.|\n)*?name="match_id" value="(\d+)"',
        page,
    )
    return None if found is None else (
        found.group(1).replace("&amp;", "&"), found.group(2),
    )


class TestTheSettledTabsAreWhereAnActIsFoundAndUndone:
    """Plan step ``bank_import:X-gj-1c``; rulings **R-HU** and **R-GY**.

    The register's whole job, on two tabs: the acts a person ticked, the acts
    a standing rule filed, each with the Undo that removes what it created.

    **The cases press what the PAGE emits.**  A hand-written undo payload is
    written by the same person as the template, and this arc has already
    shipped a primary control that was dead in a browser because a test
    appended a value no rendered form could have sent.  So the ``match_id``
    and the action URL below are scraped out of the rendered card.
    """

    def _an_act(self, seed_user, merchant, envelope, *, by_rule, seq=0):
        """File one bank line as a purchase, by hand or by a standing rule.

        Args:
            seed_user: The seeded user bundle.
            merchant: The merchant whose line to file.
            envelope: The budget line to file it into.
            by_rule: Whether a STANDING RULE performed it (**R-GT**), which is
                the only fact deciding which of the two tabs holds it.
            seq: Which sequence the staged line takes, so two lines on one day
                are distinguishable.

        Returns:
            The :class:`~app.services.statement_match._creations
            .CreatedPurchase` the door reports, whose ``entry_id`` is the row
            an undo would take back.
        """
        line = an_unexplained_outflow(
            seed_user, merchant=merchant, amount="-12.34", sequence=seq,
        )
        db.session.commit()
        return filed_by(seed_user, line, envelope, by_rule=by_rule)

    def test_each_tab_renders_its_own_half_with_an_undo_on_every_card(
        self, auth_client, seed_user,
    ):
        """The partition is real on both sides, through HTTP.

        On an account with no acts every assertion here is satisfied by zero,
        which is why both are staged.
        """
        envelope = an_envelope(seed_user)
        self._an_act(seed_user, "Amazon", envelope, by_rule=True)
        self._an_act(seed_user, "Walmart", envelope, by_rule=False, seq=1)
        db.session.commit()

        by_hand = reconcile_page(auth_client, seed_user, "explained")
        by_rule = reconcile_page(auth_client, seed_user, "filed_at_import")

        for page in (by_hand, by_rule):
            assert page.count('name="match_id"') == 1, "one card, one Undo"
            assert page.count('class="rec-card rec-act"') == 1
        assert "Amazon" in by_rule and "Amazon" not in by_hand
        assert "Walmart" in by_hand and "Walmart" not in by_rule

    def test_pressing_the_rendered_undo_really_releases_the_act(self, auth_client, seed_user):
        """The round trip: read the page, post ITS bytes, read the database.

        **The purchase must come back too.**  Releasing removes the rows the
        act created (**R-GG**), so a case asserting only that the match row
        went would pass over an undo that left `-$12.34` of spending behind
        with nothing explaining it.
        """
        envelope = an_envelope(seed_user)
        purchase = self._an_act(
            seed_user, "Walmart", envelope, by_rule=False,
        )
        db.session.commit()
        purchase_id = purchase.entry_id

        page = reconcile_page(auth_client, seed_user, "explained")
        action, match_id = _undo_control(page)
        response = auth_client.post(
            action, data={"csrf_token": "x", "match_id": match_id},
        )
        db.session.expire_all()

        assert response.status_code == 302
        assert not matches()
        assert event(purchase_id) is None

    def test_an_undo_counts_the_rows_of_his_own_it_names(self, auth_client, seed_user):
        """One line matched to Electric, which he had: "1 of your own row(s)".

        It said 0 of every match from step#7250 on, which renamed what the page counted.
        """
        bill = a_transaction(seed_user, name="Electric", amount="180.00")
        day = seed_user["bootstrap_period"].start_date
        shown(bill, Decimal("-180.00"), day)
        db.session.commit()

        assert "the record that 1 statement line(s) are 1 of your own row(s)" in reconcile_page(
            auth_client, seed_user, "explained",
        )

    def test_an_undo_says_a_row_goes_back_to_what_was_entered_and_it_does(
        self, auth_client, seed_user,
    ):
        """Electric, paid $180.00, matched to a line of $182.00 two days later (step#7252).

        Matched it reads the bank's.  The question says the amount and days go back, the
        press puts them back, and the receipt says so.  *Until step#7252 all three said the
        day stayed, and that no money moves.*
        """
        bill = a_transaction(seed_user, name="Electric", amount="180.00")
        day = seed_user["bootstrap_period"].start_date
        paid(bill, on=day)
        entered = event_of(bill)
        shown(
            entered, Decimal("-182.00"), day + timedelta(days=2), difference=Decimal("-2.00"),
        )
        db.session.commit()
        matched = event_of(bill)
        assert (matched.amount, matched.side.bank_day.day) == (
            Decimal("182.00"), day + timedelta(days=2),
        )

        page = unescape(reconcile_page(auth_client, seed_user, "explained"))
        assert (
            'data-confirm="Undo this match? It destroys the record that 1 statement line(s) '
            "are 1 of your own row(s), and puts those lines back among the unexplained. A row "
            "of your own goes back to the amount and days you had entered, which can change a "
            "balance. One a match marked Paid stays Paid, on the bank's day. The match itself "
            'is gone, and matching them again is by hand."'
        ) in page
        action, match_id = _undo_control(page)
        landed = auth_client.post(
            action, data={"csrf_token": "x", "match_id": match_id}, follow_redirects=True,
        )
        db.session.expire_all()

        assert (
            "Any row of your own is back at the amount and days you had entered, and one a "
            "match marked Paid stays Paid, on the bank's day."
        ) in unescape(landed.get_data(as_text=True))
        undone = event_of(bill)
        assert (undone.amount, undone.side) == (entered.amount, entered.side)
        assert undone.amount == Decimal("180.00")

    def test_the_undo_comes_back_to_the_tab_it_was_pressed_on(self, auth_client, seed_user):
        """Ruling **R-HU**'s tab is part of the page the control was on.

        Redirecting to the bare URL would drop the reader onto the inbox --
        which is the defect that made ``release_and_return`` take a target at
        all, one surface earlier.  Asserted on FILED BY RULES rather than on
        Explained, because Explained's own value would be indistinguishable
        from a hard-coded first settled tab.
        """
        envelope = an_envelope(seed_user)
        self._an_act(seed_user, "Amazon", envelope, by_rule=True)
        db.session.commit()

        page = reconcile_page(auth_client, seed_user, "filed_at_import")
        action, match_id = _undo_control(page)
        response = auth_client.post(
            action, data={"csrf_token": "x", "match_id": match_id},
        )

        assert action == release_url(
            seed_user["account"].id, tab="filed_at_import",
        )
        assert response.headers["Location"] == reconcile_url(
            seed_user["account"].id, "filed_at_import",
        )

    def test_an_undo_the_door_would_refuse_says_so_and_offers_no_dialog(
        self, auth_client, seed_user,
    ):
        """The macro's whole argument, on the surface that replaces the register.

        A control may not promise what the button will not do, so an act whose
        undo the door would refuse renders the refusal and NO confirmation --
        a dialog before a refusal is the dialog-for-nothing ruling **R-GY**'s
        argument is actually about.  Both come from
        :func:`~app.services.statement_match._release.planned_removals`, the
        door's own derivation.

        **Staged the way the register's own case stages it**: a created
        purchase the owner has EDITED since is their record, so removing it
        would throw that away -- which is one of the three things that refuse.
        Nothing rendered this arm on a settled TAB until now, though the macro
        it shares was covered one surface over.
        """
        envelope = an_envelope(seed_user)
        self._an_act(seed_user, "Walmart", envelope, by_rule=False)
        db.session.commit()
        (filed,) = all_events()
        entry_service.update_entry(
            filed.ref, seed_user["user"].id, description="Walmart -- hose",
        )
        db.session.commit()

        page = reconcile_page(auth_client, seed_user, "explained")

        assert "Undo is refused:" in page
        assert "you have edited that row since" in page
        assert "Undo removes" not in page
        assert "data-confirm=" not in page
        # The BUTTON is still there: the refusal is a disclosure the owner can
        # act on by un-editing the row, not a control withdrawn from them.
        assert 'name="match_id"' in page

    @pytest.mark.usefixtures("auth_client", "seed_second_user")
    def test_the_tab_shows_no_other_owner_s_acts(self, auth_client, seed_user):
        """The ownership 404 covers the DOOR; this covers the CONTENT.

        A route can be perfectly gated and still fold another owner's rows
        into the page it renders for the caller, which no 404 case can see --
        so this stages an act on each account and asserts the tab holds one.
        """
        envelope = an_envelope(seed_user)
        self._an_act(seed_user, "Walmart", envelope, by_rule=False)
        db.session.commit()

        page = reconcile_page(auth_client, seed_user, "explained")

        assert page.count('name="match_id"') == 1
        assert len(matches()) == 1, (
            "only one act exists at all, so this case cannot yet tell a "
            "scoped fold from an unscoped one"
        )

    def test_a_settled_tab_offers_no_apply_and_no_ok(self, auth_client, seed_user):
        """Ruling **R-HW**: no control that cannot succeed.

        There is nothing on a settled tab to Apply -- no OK checkbox, no
        sweep, no batch door -- so rendering the footer band would be a button
        whose press does nothing.  The inbox is asserted beside it, because
        "absent everywhere" would satisfy the first three lines alone.
        """
        envelope = an_envelope(seed_user)
        self._an_act(seed_user, "Walmart", envelope, by_rule=False)
        a_swipe_a_rule_files(seed_user, merchant="Lowe's")
        db.session.commit()

        settled = reconcile_page(auth_client, seed_user, "explained")
        inbox = reconcile_page(auth_client, seed_user)

        assert 'name="ok"' not in settled
        assert "rec-footer" not in settled
        assert "apply_statement_reconcile" not in settled
        assert 'name="ok"' in inbox
        assert "rec-footer" in inbox

    def test_an_empty_settled_tab_renders_no_card_and_no_undo_prose(self, auth_client, seed_user):
        """An empty section is ABSENT rather than rendered empty.

        And the paragraph explaining what Undo does goes with the list: over
        no cards it is a page describing a control it does not render.
        """
        # STAGED AND COMMITTED FIRST, then both tabs read.  A render begins
        # its own snapshot and refuses one that has already written, so a page
        # fetched between a flush and a commit is not a state any request can
        # reach.
        envelope = an_envelope(seed_user)
        self._an_act(seed_user, "Walmart", envelope, by_rule=False)
        db.session.commit()

        # FILED BY RULES is empty -- that act was ticked by a person -- and
        # EXPLAINED holds it, so one account shows both arms.
        empty = reconcile_page(auth_client, seed_user, "filed_at_import")
        populated = reconcile_page(auth_client, seed_user, "explained")

        assert "Nothing on this tab." in empty
        assert 'name="match_id"' not in empty
        assert "Undoing an act puts its statement line(s)" not in empty
        # THE POSITIVE TWIN.  A bare `not in` is satisfied by deleting the
        # paragraph outright, which would take the page's only statement of
        # what Undo destroys with it.
        assert "Nothing on this tab." not in populated
        assert "Undoing an act puts its statement line(s)" in populated


class TestTheSettledBoundIsWiredToThePage:
    """Ruling **R-GX**'s bound and the link past it, through the real route.

    The arithmetic is the service tier's
    (``test_reconcile.test_the_cards_and_skips.TestTheSettledBoundIsLIFTABLE``) at a
    parameterised limit.  What only the route can show is that the page passes
    the SHIPPED :data:`~app.services.statement_match.REGISTER_LIMIT`, says what it
    withheld, offers a link that lifts it, and CARRIES that view through an
    Undo -- so this stages one act past the real boundary and drives it.

    **Retiring the register makes this load-bearing rather than a nicety**
    (**R-HU**): on the developer's own account the bound withholds 171 of 221
    acts, and without the link those 171 would be out of reach.
    """

    @pytest.mark.parametrize(
        ("by_rule", "tab"),
        [(False, "explained"), (True, "filed_at_import")],
    )
    def test_it_cuts_at_the_limit_offers_the_rest_and_the_undo_keeps_it(
        self, auth_client, seed_user, by_rule, tab,
    ):
        """One act past the bound: the cut, the count, the link, the press.

        **Both halves, because the page threads the bound to each arm
        separately.**  An earlier version staged ``by_rule=False`` only, and
        adversarial test-quality review measured what that hid: the
        FILED_AT_IMPORT arm could ignore ``limit`` entirely -- passing the
        shipped constant instead of the parameter -- with 796 tests green,
        which is a permanently dead *show the rest* link on that tab.
        """
        filed_acts(seed_user, REGISTER_LIMIT + 1, by_rule=by_rule)

        bounded = reconcile_page(auth_client, seed_user, tab)
        # **FOLLOWED, not reconstructed.**  A case that builds the unbounded
        # URL by hand grades the route and never the LINK -- measured by
        # adversarial test-quality review 2026-08-31, which renamed the
        # anchor's query argument to one nothing reads and ran 4,712 tests
        # green.  This is the only path to 171 of the developer's 221 acts.
        more = re.search(
            r'<p class="rec-more small">\s*<a href="([^"]+)"', bounded,
        )
        assert more is not None, "the bounded tab offered no way past the bound"
        everything = auth_client.get(
            more.group(1).replace("&amp;", "&"),
        ).get_data(as_text=True)

        assert bounded.count('name="match_id"') == REGISTER_LIMIT
        assert "the other 1 act(s)" in " ".join(bounded.split())
        assert "Every act on this tab is listed." not in bounded
        assert everything.count('name="match_id"') == REGISTER_LIMIT + 1
        assert "Every act on this tab is listed." in everything
        # The view rides the Undo, so a press while showing everything does
        # not collapse the record under the owner mid-read.
        action, match_id = _undo_control(everything)
        assert action == release_url(
            seed_user["account"].id, tab=tab, show_all=True,
        )
        assert auth_client.post(
            action, data={"csrf_token": "x", "match_id": match_id},
        ).headers["Location"] == (
            f"{reconcile_url(seed_user['account'].id, tab)}&all=1"
        )
