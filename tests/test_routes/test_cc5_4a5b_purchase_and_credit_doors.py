"""Plan step ``credit_card:CC-5-4a-5b``: the purchase X and the Credit doors say what they free.

Ruling **R-CC80** (developer 2026-09-23, "Every door warns"): *"The purchase X
and all three card-payback buttons name the bank line before you press, using
the same data the button acts on, as the popovers do. Mark Paid stays the only
silent door. [The] X would ask: 'Delete [the purchase] [its figure]? The
bank's 9/21 -[figure] line will be unexplained again on your statement
screen.'"*  Ruling **R-CC127** (2026-09-30): each warning sends back the lines
it named and the act compares them.  Ruling **R-CC132** (2026-10-04, "Refuse,
shown first"): *"On the companion page a matched purchase has no X; in its
place: 'Matched to the bank statement: only the account owner can delete
it.' A page drawn before the match still shows the X; pressing it is
refused: 'Kroger is matched to a line on the bank statement, so only the
account owner can delete it.'"*  Its last-card-purchase case went with the
CC payback at step#1034.

What is graded is what each control POSTS -- read off the rendered page (the
X's ``hx-confirm`` and ``hx-vals``, the edit form's controls, the popover's
buttons and form), never a hand-picked payload -- and what the door does with
it, read back after a commit.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from decimal import Decimal
from urllib.parse import parse_qsl

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.statement_match import StatementMatchMember
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import (
    credit_workflow,
    entry_service,
    match_withdrawal,
)
from tests._test_helpers import generate_row_of, make_expense_template, typed
from tests.test_routes._statement_forms import ReconcileFormReader
from tests.test_routes.test_cc5_4a3_captions import (
    _claimed,
    _day,
    _form_fields,
    _popover,
)
from tests.test_routes.test_cc5_4a5_popover_presses import _vals
# Pylint: ``shekel-private-module-import`` -- the statement-match builders are
# the one way a test stages a bank line, a scope and an accepted act as the
# app does; the convention ``test_statement_reconcile`` keeps.
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_purchase_in_a_minted_envelope,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
)
from app.services.statement_match import accept_match, release_match
from tests._cards import add_card
from tests._legacy_credit import plant_old_credit

#: The bank's own words for the Kroger line -- distinct from the purchase's
#: description, so a page that leaked the line would be caught naming it.
_KROGER_LINE = "KROGER #4471 ATLANTA GA"

def _committed():
    """End the request's work and read everything afresh, as a new page would."""
    db.session.commit()
    db.session.expire_all()


def _accept(seed_user, line, *, entries=(), transactions=()):
    """Accept *line* against *entries* / *transactions*, as the statement screen does."""
    scope = a_scope(seed_user)
    accept_match(
        a_submission(
            scope, lines=[line], entries=list(entries),
            transactions=list(transactions),
        ),
        scope,
    )
    db.session.commit()


def _groceries(seed_user, *, companion_visible=False):
    """A Projected $300.00 Groceries envelope on checking."""
    template = make_expense_template(
        db.session, seed_user, amount="300.00", name="Groceries",
        category_key="Groceries", is_envelope=True,
        companion_visible=companion_visible,
    )
    txn = generate_row_of(template, seed_user["bootstrap_period"])
    db.session.commit()
    return txn


def _purchase(seed_user, txn, amount, description):
    """Record a purchase on *txn* through the add door."""
    entry = entry_service.create_entry(
        txn.id, seed_user["user"].id, entry_service.EntryDetails(
            figure=typed(Decimal(amount)), description=description,
            purchased_on=_day(seed_user),
        ),
    )
    db.session.commit()
    return entry


def _matched_kroger(seed_user, *, companion_visible=False):
    """Groceries holding a $12.34 Kroger purchase matched to the bank's -$12.34 line."""
    txn = _groceries(seed_user, companion_visible=companion_visible)
    kroger = _purchase(seed_user, txn, "12.34", "Kroger")
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-12.34",
        posted_on=_day(seed_user), description=_KROGER_LINE,
    )
    db.session.commit()
    _accept(seed_user, line, entries=[kroger])
    return txn, kroger, line


def _credit_row_matched(seed_user):
    """A $200.00 bill marked Credit, its payback's payment matched to the card payment line."""
    source = a_transaction(
        seed_user, name="Rogue Equipment", amount="200.00", template=False,
    )
    db.session.flush()
    a_later_period(seed_user)
    plant_old_credit(source)
    db.session.commit()
    payback = credit_workflow.get_active_payback(source.id)
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-200.00",
        posted_on=_day(seed_user), description="CARD PAYMENT",
    )
    db.session.commit()
    _accept(seed_user, line, transactions=[payback])
    return source, payback, line


def _list(client, txn_id, *, editing=None):
    """The purchase list as the popover and the phone card draw it."""
    query = {"editing": editing} if editing is not None else {}
    response = client.get(
        f"/transactions/{txn_id}/entries", query_string=query,
    )
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _x(page, txn_id, entry_id):
    """The X button's tag for *entry_id*, or ``None`` when the list draws none."""
    tag = re.search(
        rf'<button[^>]*hx-delete="[^"]*/transactions/{txn_id}/entries/'
        rf'{entry_id}(?:\?[^"]*)?"[^>]*>',
        page, re.S,
    )
    return tag.group(0) if tag else None


def _x_press(page, txn_id, entry_id):
    """What pressing the X sends: its path and its query.

    The query is the URL's own (``?host=``) with the X's ``hx-vals`` added,
    as htmx sends a DELETE's values.  Returns ``(path, query, vals)``, *vals*
    being the ``hx-vals`` alone (``{}`` for a button carrying none).
    """
    tag = _x(page, txn_id, entry_id)
    assert tag is not None, "the list draws no X for this purchase"
    url = html_lib.unescape(re.search(r'hx-delete="([^"]*)"', tag).group(1))
    path, _sep, query = url.partition("?")
    found = re.search(r"hx-vals='([^']*)'", tag)
    vals = json.loads(found.group(1)) if found else {}
    return path, {**dict(parse_qsl(query, keep_blank_values=True)), **vals}, vals


def _confirm(tag):
    """The sentence the X's browser confirm asks."""
    return html_lib.unescape(re.search(r'hx-confirm="([^"]*)"', tag).group(1))


def _edit_form(page):
    """What a browser submits for the inline edit form, control by control."""
    start = page.index("<form hx-patch")
    reader = ReconcileFormReader()
    reader.feed(page[start:page.index("</form>", start)])
    return list(reader.fields), re.search(
        r'hx-patch="([^"]*)"', page[start:],
    ).group(1)


def _add_form(page, txn_id):
    """The add-purchase form's controls as rendered, and its URL."""
    start = page.index(f'hx-post="/transactions/{txn_id}/entries')
    start = page.rindex("<form", 0, start)
    reader = ReconcileFormReader()
    reader.feed(page[start:page.index("</form>", start)])
    url = html_lib.unescape(re.search(r'hx-post="([^"]*)"', page[start:]).group(1))
    return list(reader.fields), reader.offerable, url


def _line_day(seed_user):
    day = _day(seed_user)
    return f"{day.month}/{day.day}"


class TestTheOwnersXNamesWhatItFrees:
    """The owner's X: R-CC80's sentence, the lines sent back, the act comparing them."""

    def test_the_x_names_the_purchases_line_and_its_press_withdraws_it(
        self, app, auth_client, seed_user,
    ):
        """Kroger's X asks in R-CC80's words, sends the line, and the press frees it."""
        with app.app_context():
            txn, kroger, line = _matched_kroger(seed_user)

            page = _list(auth_client, txn.id)
            tag = _x(page, txn.id, kroger.id)
            assert _confirm(tag) == (
                f"Delete Kroger $12.34? The bank's {_line_day(seed_user)} "
                "-$12.34 line will be unexplained again on your statement "
                "screen."
            )
            path, query, vals = _x_press(page, txn.id, kroger.id)
            assert vals == {"shown_lines": str(line.id)}

            response = auth_client.delete(path, query_string=query)

            assert response.status_code == 200
            _committed()
            assert db.session.get(TransactionEntry, kroger.id) is None
            assert not _claimed(seed_user, line)

    def test_an_unmatched_purchase_asks_as_before_and_sends_nothing(
        self, app, auth_client, seed_user,
    ):
        """A purchase no match names: "Delete this entry?", an empty field, the press goes ahead."""
        with app.app_context():
            txn = _groceries(seed_user)
            plain = _purchase(seed_user, txn, "8.00", "Publix")

            page = _list(auth_client, txn.id)
            assert _confirm(_x(page, txn.id, plain.id)) == "Delete this entry?"
            path, query, vals = _x_press(page, txn.id, plain.id)
            assert vals == {"shown_lines": ""}

            assert auth_client.delete(path, query_string=query).status_code == 200
            _committed()
            assert db.session.get(TransactionEntry, plain.id) is None

    def test_a_list_drawn_before_the_match_is_refused_and_drawn_again(
        self, app, auth_client, seed_user,
    ):
        """The X read before another tab matched Kroger: refused, redrawn, the redrawn X goes ahead."""
        with app.app_context():
            txn = _groceries(seed_user)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            stale_path, stale_query, stale_vals = _x_press(
                _list(auth_client, txn.id), txn.id, kroger.id,
            )
            assert stale_vals == {"shown_lines": ""}
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-12.34",
                posted_on=_day(seed_user), description=_KROGER_LINE,
            )
            db.session.commit()
            _accept(seed_user, line, entries=[kroger])

            refused = auth_client.delete(stale_path, query_string=stale_query)

            assert refused.status_code == 400
            assert refused.headers["Shekel-Designed-Fragment"] == "1"
            body = refused.get_data(as_text=True)
            assert "Nothing was saved: this page was out of date." in body
            assert "Here it is as it is now; press again to go ahead." in body
            assert "Reload the page" not in body, "the list below IS current"
            _committed()
            assert db.session.get(TransactionEntry, kroger.id) is not None
            assert _claimed(seed_user, line)

            path, query, vals = _x_press(body, txn.id, kroger.id)
            assert vals == {"shown_lines": str(line.id)}
            assert auth_client.delete(path, query_string=query).status_code == 200
            _committed()
            assert not _claimed(seed_user, line)

    def test_a_request_naming_no_line_is_refused(
        self, app, auth_client, seed_user,
    ):
        """A DELETE carrying no field named nothing (R-CC127), so it frees nothing."""
        with app.app_context():
            txn, kroger, line = _matched_kroger(seed_user)
            path, query, vals = _x_press(
                _list(auth_client, txn.id), txn.id, kroger.id,
            )
            assert vals == {"shown_lines": str(line.id)}
            query.pop("shown_lines")

            refused = auth_client.delete(path, query_string=query)

            assert refused.status_code == 400
            _committed()
            assert db.session.get(TransactionEntry, kroger.id) is not None
            assert _claimed(seed_user, line)


class TestACompanionIsNeverShownTheOwnersLines:
    """Ruling R-CC132 ("Refuse, shown first"), and R-CC130 before it."""

    def test_a_matched_purchase_has_no_x_and_says_why(
        self, app, companion_client, seed_user,
    ):
        """No X over Kroger, the ruling's note in its place, and the line named nowhere."""
        with app.app_context():
            txn, kroger, _line = _matched_kroger(
                seed_user, companion_visible=True,
            )
            publix = _purchase(seed_user, txn, "8.00", "Publix")

            page = companion_client.get(
                f"/companion/period/{txn.pay_period_id}",
            ).get_data(as_text=True)

            assert _x(page, txn.id, kroger.id) is None
            assert (
                "Matched to the bank statement: only the account owner can "
                "delete it." in " ".join(page.split())
            )
            assert _KROGER_LINE not in page
            assert "unexplained" not in page
            plain = _x(page, txn.id, publix.id)
            assert plain is not None, "an unmatched purchase keeps its X"
            assert _confirm(plain) == "Delete this entry?"
            assert "hx-vals" not in plain, "no companion surface names a line"

    def test_a_companions_x_is_refused_with_the_rulings_sentence(
        self, app, companion_client, seed_user,
    ):
        """A page drawn before the match still shows the X: the press is refused.

        Posting the right line id changes nothing: a companion's field is
        dropped, never read.
        """
        with app.app_context():
            txn = _groceries(seed_user, companion_visible=True)
            kroger = _purchase(seed_user, txn, "12.34", "Kroger")
            page = companion_client.get(
                f"/companion/period/{txn.pay_period_id}",
            ).get_data(as_text=True)
            path, query, vals = _x_press(page, txn.id, kroger.id)
            assert not vals
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-12.34",
                posted_on=_day(seed_user), description=_KROGER_LINE,
            )
            db.session.commit()
            _accept(seed_user, line, entries=[kroger])

            refused = companion_client.delete(
                path, query_string={**query, "shown_lines": str(line.id)},
            )

            assert refused.status_code == 400
            body = refused.get_data(as_text=True)
            assert (
                "Kroger is matched to a line on the bank statement, so only "
                "the account owner can delete it." in body
            )
            assert _KROGER_LINE not in body
            _committed()
            assert db.session.get(TransactionEntry, kroger.id) is not None
            assert _claimed(seed_user, line)

    def test_a_companions_card_refund_goes_on_the_owners_card(
        self, app, companion_client, seed_user,
    ):
        """A companion's card refund, posted from the rendered form, goes on the owner's card.

        It was refused (R-CC132) while the add form's card refund could bring
        an old flagged line's card total to zero and delete the payback whose
        payment a match named.  Since task#2930 the form's CC tick files the
        refund ON the owner's card (ruling#2888), a credit on the card; the
        old line and its payback went at step#1034, so the envelope here holds
        one plain $60.00 purchase beside it.
        """
        with app.app_context():
            txn = _groceries(seed_user, companion_visible=True)
            card = _purchase(seed_user, txn, "60.00", "Kroger")
            visa = add_card(seed_user, "Visa")
            db.session.commit()
            page = companion_client.get(
                f"/companion/period/{txn.pay_period_id}",
            ).get_data(as_text=True)
            fields, offerable, url = _add_form(page, txn.id)
            assert ("is_credit", "true") in offerable
            posted = dict(fields)
            posted.update(
                amount="60.00", direction="refund", description="Return",
                is_credit="true",
            )

            admitted = companion_client.post(url, data=posted)

            assert admitted.status_code == 200
            _committed()
            refund = next(
                e for e in db.session.get(Transaction, txn.id).purchases
                if e.id != card.id
            )
            assert (refund.account_id, refund.amount, refund.is_credit) == (
                visa.id, Decimal("-60.00"), False,
            )

    def test_a_crafted_phone_card_draws_no_line_for_a_companion(
        self, app, companion_client, seed_user,
    ):
        """The phone card's ``can_edit`` comes back from the browser; it decides nothing here.

        A companion's Mark Paid crafted with ``can_edit=1`` and a bad figure
        answers the re-drawn phone card (422).  Its purchase list is drawn
        for the SESSION's user, so Kroger's X stays withheld and no line is
        named or posted (rulings R-CC130 / R-CC132).
        """
        with app.app_context():
            txn, kroger, _line = _matched_kroger(
                seed_user, companion_visible=True,
            )

            response = companion_client.post(
                f"/transactions/{txn.id}/mark-done",
                data={
                    "render": "mobile_card", "card_prefix": "tp",
                    "can_edit": "1", "settled_amount": "-5",
                },
            )

            assert response.status_code == 422
            body = response.get_data(as_text=True)
            assert "Kroger" in body, "the card and its purchase list are drawn"
            assert _x(body, txn.id, kroger.id) is None
            assert (
                "Matched to the bank statement: only the account owner can "
                "delete it." in " ".join(body.split())
            )
            assert "shown_lines" not in body
            assert "unexplained" not in body
            assert _KROGER_LINE not in body

class TestLeavingCreditNamesThePaybacksLine:
    """Undo CC and the popover's Status leaving Credit (R-CC80)."""

    def test_the_card_names_the_line_and_undo_cc_sends_it(
        self, app, auth_client, seed_user,
    ):
        """The caption beside Undo CC; the button's line; the press frees it."""
        with app.app_context():
            source, payback, line = _credit_row_matched(seed_user)

            page = _popover(auth_client, source.id)
            assert f'id="payback-withdraws-{source.id}"' in page
            assert (
                "Undo CC, or setting Status back to Projected, deletes this "
                "row's CC payback and withdraws 1 accepted match, so 1 bank "
                "line is unexplained again on your statement screen: "
                f"{_line_day(seed_user)} CARD PAYMENT -$200.00."
                in " ".join(page.split())
            )
            path = f"/transactions/{source.id}/unmark-credit"
            vals = _vals(page, "delete", path)
            assert vals == {"shown_lines": str(line.id)}

            response = auth_client.delete(path, query_string=vals)

            assert response.status_code == 200, response.get_data(as_text=True)
            _committed()
            assert db.session.get(Transaction, payback.id) is None
            assert db.session.get(Transaction, source.id).status_id == (
                ref_cache.status_id(StatusEnum.PROJECTED)
            )
            assert not _claimed(seed_user, line)

    def test_an_undo_cc_from_a_card_drawn_before_the_match_is_redrawn(
        self, app, auth_client, seed_user,
    ):
        """The card read before the match: refused, the card redrawn naming the line."""
        with app.app_context():
            source = a_transaction(
                seed_user, name="Rogue Equipment", amount="200.00",
                template=False,
            )
            db.session.flush()
            a_later_period(seed_user)
            plant_old_credit(source)
            db.session.commit()
            path = f"/transactions/{source.id}/unmark-credit"
            stale = _vals(_popover(auth_client, source.id), "delete", path)
            assert stale == {"shown_lines": ""}
            payback = credit_workflow.get_active_payback(source.id)
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-200.00",
                posted_on=_day(seed_user), description="CARD PAYMENT",
            )
            db.session.commit()
            _accept(seed_user, line, transactions=[payback])

            refused = auth_client.delete(path, query_string=stale)

            assert refused.status_code == 400
            body = refused.get_data(as_text=True)
            assert "Here it is as it is now; press again to go ahead." in body
            assert f'id="payback-withdraws-{source.id}"' in body
            _committed()
            assert db.session.get(Transaction, payback.id) is not None
            assert _claimed(seed_user, line)
            assert _vals(body, "delete", path) == {"shown_lines": str(line.id)}

    def test_status_leaving_credit_posts_the_line_and_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """The popover's Save, Status set to Projected: the form posts the line, the payback goes."""
        with app.app_context():
            source, payback, line = _credit_row_matched(seed_user)
            fields = _form_fields(_popover(auth_client, source.id))
            assert fields["shown_lines"] == str(line.id)
            fields["status_id"] = str(ref_cache.status_id(StatusEnum.PROJECTED))

            response = auth_client.patch(
                f"/transactions/{source.id}", data=fields,
            )

            assert response.status_code == 200, response.get_data(as_text=True)
            _committed()
            assert db.session.get(Transaction, payback.id) is None
            assert not _claimed(seed_user, line)


def _undone_in_another_tab(seed_user, line):
    """Another tab undoes the act naming *line*: the Undo's service door, ``release_match``."""
    match_id = db.session.query(StatementMatchMember.match_id).filter(
        StatementMatchMember.bank_statement_line_id == line.id,
    ).scalar()
    release_match(match_id, seed_user["user"].id, seed_user["account"].id)
    db.session.commit()
    assert not _claimed(seed_user, line)


class TestALineAnotherTabFreedRedrawsTheDoor:
    """R-CC135: *"a warning naming a line another tab has already freed now redraws"*.

    Each door's page is drawn while the match stands, so its warning names
    the line and posts it; another tab then undoes that match.  The press
    frees nothing, which is not what its page named, so the save's close
    refuses it and nothing changes.  These doors refused it before leaf
    5c-2b too, by the per-call comparison inside their one match step: the
    four here and the delete dialog's
    ``test_cc5_4a5_delete_dialog::...::test_a_delete_naming_a_line_another_tab_freed_is_redrawn``
    all pass on the pre-leaf tree, measured.  Since that leaf the CLOSE
    refuses it, and these are the cases that grade the close at those five
    doors.
    """

    def test_the_x_is_refused_and_the_redrawn_x_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """Kroger's X named its line; the line is unexplained already: redrawn, then deleted."""
        with app.app_context():
            txn, kroger, line = _matched_kroger(seed_user)
            path, query, vals = _x_press(
                _list(auth_client, txn.id), txn.id, kroger.id,
            )
            assert vals == {"shown_lines": str(line.id)}
            _undone_in_another_tab(seed_user, line)

            refused = auth_client.delete(path, query_string=query)

            assert refused.status_code == 400
            body = refused.get_data(as_text=True)
            assert "Nothing was saved: this page was out of date." in body
            _committed()
            assert db.session.get(TransactionEntry, kroger.id) is not None

            path, query, vals = _x_press(body, txn.id, kroger.id)
            assert vals == {"shown_lines": ""}
            assert auth_client.delete(path, query_string=query).status_code == 200
            _committed()
            assert db.session.get(TransactionEntry, kroger.id) is None

    def test_undo_cc_is_redrawn_and_the_redrawn_press_goes_ahead(
        self, app, auth_client, seed_user,
    ):
        """The card named the CARD PAYMENT line beside Undo CC; that match is gone."""
        with app.app_context():
            source, payback, line = _credit_row_matched(seed_user)
            path = f"/transactions/{source.id}/unmark-credit"
            vals = _vals(_popover(auth_client, source.id), "delete", path)
            assert vals == {"shown_lines": str(line.id)}
            _undone_in_another_tab(seed_user, line)

            refused = auth_client.delete(path, query_string=vals)

            assert refused.status_code == 400
            body = refused.get_data(as_text=True)
            assert "Here it is as it is now; press again to go ahead." in body
            _committed()
            assert db.session.get(Transaction, payback.id) is not None

            again = _vals(body, "delete", path)
            assert again == {"shown_lines": ""}
            assert auth_client.delete(path, query_string=again).status_code == 200
            _committed()
            assert db.session.get(Transaction, payback.id) is None

    def test_status_leaving_credit_is_redrawn(self, app, auth_client, seed_user):
        """The popover's Save, Status set to Projected, posted the line; that match is gone."""
        with app.app_context():
            source, payback, line = _credit_row_matched(seed_user)
            fields = _form_fields(_popover(auth_client, source.id))
            assert fields["shown_lines"] == str(line.id)
            fields["status_id"] = str(ref_cache.status_id(StatusEnum.PROJECTED))
            _undone_in_another_tab(seed_user, line)

            refused = auth_client.patch(f"/transactions/{source.id}", data=fields)

            assert refused.status_code == 400
            assert "Here it is as it is now; press again to go ahead." in (
                refused.get_data(as_text=True)
            )
            _committed()
            assert db.session.get(Transaction, payback.id) is not None
            assert db.session.get(Transaction, source.id).status_id == (
                ref_cache.status_id(StatusEnum.CREDIT)
            )


class TestOneReadAnswersManyRemovals:
    """``match_withdrawal.pending_for_each``: the grid's one read is each removal's own."""

    def test_each_answer_is_the_single_reads(self, app, seed_user):
        """Two purchases, one matched: each key answers as ``pending_for_movements`` alone."""
        with app.app_context():
            txn, kroger, line = _matched_kroger(seed_user)
            publix = _purchase(seed_user, txn, "8.00", "Publix")

            each = match_withdrawal.pending_for_each(
                {"kroger": [kroger], "publix": [publix]},
            )

            assert each["kroger"] == match_withdrawal.pending_for_movements(
                [kroger],
            )
            assert each["kroger"].line_ids == frozenset({line.id})
            assert each["publix"] == match_withdrawal.pending_for_movements(
                [publix],
            )
            assert not each["publix"].frees_a_line

    def test_a_row_leaving_with_its_movements_is_not_counted_as_kept(
        self, app, seed_user,
    ):
        """``rows_leaving`` parity: a minted envelope deleted with its purchase is not "kept".

        The answer the act gives a press that deletes the row too
        (``take_out_of_matches(rows_leaving=...)``, the read
        ``pending_for_rows`` makes for a row delete): the creation naming the
        envelope stays only while the envelope does.
        """
        with app.app_context():
            _line, created = a_purchase_in_a_minted_envelope(seed_user)
            db.session.commit()
            purchase = db.session.get(TransactionEntry, created.entry_id)
            envelope = db.session.get(Transaction, created.transaction_id)

            alone = match_withdrawal.pending_for_each({"x": [purchase]})["x"]
            leaving = match_withdrawal.pending_for_each(
                {"x": [purchase]}, {"x": [envelope]},
            )["x"]

            assert alone.kept_rows == 1, "the envelope stays"
            assert leaving.kept_rows == 0
            assert leaving == match_withdrawal.pending_for_rows([envelope])
