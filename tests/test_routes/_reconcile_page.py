"""The Reconcile page: its URLs, the bank lines staged for it, and an owner working it.

**A browser submits only what a page rendered**, so a press is made of controls read off the
page and refuses any other (:func:`press_apply`).  :class:`ReconcilePage` is the page as its
owner has it with the script running: a card's MATCH pane redrawn where :class:`PaneSpan` finds
it, rows ticked, questions answered (:func:`card_answer`), Apply pressed.
"""

import re
from html import unescape
from html.parser import HTMLParser

from werkzeug.datastructures import MultiDict

from app.enums import StatementSourceEnum
from app.extensions import db
from app.services.statement_match import skip_line
from app.services.transfer_service import BalanceAnswer
from tests._filed_lines import an_envelope, an_unexplained_outflow
from tests._ledger_rows import a_transaction
from tests._statement_forms import card_markup, reconcile_form_fields, reconcile_offerable
from tests._statement_rows import a_bank_line, a_rule, an_import

#: What SECU files a card payment under, which ruling **R-GJ** reads.
CARD_PAYMENT = "Financial Services/Credit Card Payment"


def reconcile_url(account_id, tab=None):
    """Return the Reconcile page's URL for *account_id*."""
    suffix = "" if tab is None else f"?tab={tab}"
    return f"/accounts/{account_id}/statements/reconcile{suffix}"


def _release_url(account_id, tab=None, show_all=False):
    """Return the UNDO door's URL for *account_id*.

    Args:
        account_id: The account.
        tab: Which tab the control was pressed on, or ``None`` for the bare
            URL the default render emits.
        show_all: Whether the render had lifted the bound on settled acts.

    Returns:
        The URL, spelled as the template spells it.
    """
    query = "&".join(
        part for part in (
            None if tab is None else f"tab={tab}",
            "all=1" if show_all else None,
        ) if part is not None
    )
    return (
        f"/accounts/{account_id}/statements/reconcile/release"
        + (f"?{query}" if query else "")
    )


def match_url(account_id, line_id):
    """Return the MATCH pane's own read endpoint."""
    return (
        f"/accounts/{account_id}/statements/reconcile/line/{line_id}/match"
    )


def reconcile_page(auth_client, seed_user, tab=None):
    """Return the rendered Reconcile page for the seeded account."""
    response = auth_client.get(reconcile_url(seed_user["account"].id, tab))
    assert response.status_code == 200, (
        f"the page did not render: {response.status_code}"
    )
    return response.get_data(as_text=True)


def choosing(fields, name, value):
    """Return *fields* with *name* set to *value*, replacing what was there.

    **Replacing rather than appending**, because a browser sends one value per
    control and ``request.form.get`` keeps the FIRST: a case that appended its
    choice beside the page's own default would post the default and grade the
    do-nothing arm while claiming to grade the act.  Found by running it.

    Args:
        fields: What the page rendered.
        name: The control to set.
        value: What the owner picked.

    Returns:
        The fields, in document order, with that one control replaced.
    """
    replaced = [pair for pair in fields if pair[0] != name]
    return replaced + [(name, value)]


def _apply_url(seed_user, page, *, opened=None, account=None):
    """Return the URL an Apply press from *page* posts to.

    Args:
        seed_user: The seeded user bundle.
        page: The rendered page the press is made on.
        opened: The bank line the page was opened on with ``?open=``, or
            ``None``.  **The form's own action carries it** (plan step
            ``bank_import:X-gi-1``), so a press from an opened page posts to
            that URL and not to the bare one -- and since plan step
            ``bank_import:X-gi-2a`` the difference is what the answer prices
            the pane from.  **The URL is SCRAPED from the page's Apply form
            and asserted to name that line**, rather than composed here
            (adversarial review 2026-09-11): a re-drawn page whose action had
            dropped ``open=`` would otherwise be pressed at a URL it never
            rendered, and the door reads the rows and consent from the body
            either way, so nothing else would notice.
        account: The account whose page *page* is, or ``None`` for the
            seeded checking one, as :func:`~tests._review_pass.a_scope`
            takes it.  It names the URL an unopened page posts to; an opened
            one posts to the action it rendered, which names its own account.
    """
    if opened is None:
        return reconcile_url((seed_user["account"] if account is None else account).id)
    target = apply_action(page)
    assert target.endswith(f"?open={opened}"), (
        f"the page's Apply form posts to {target!r}, which does not name "
        f"the card it was opened on"
    )
    return target


def press_apply(auth_client, seed_user, fields, page, pane=None, **where):
    """Post *fields* to Apply, refusing anything the owner could not have sent.

    **The refusal is the point, and it is structural rather than a rule to
    remember.**  Every acting case here appended ``("ok", str(line.id))`` to
    what it had scraped, and that value is one a browser could not produce for
    most cards: the ``ok-<line>`` checkbox is rendered only where a card
    suggests a verb whose door exists, so 31 of the developer's 248 cards
    carried a panel button pointing at an element that was not in the
    document -- a primary control, dead in a browser, with every server test
    green.  A helper that accepts whatever a caller appends turns a faithful
    scrape back into a hand-picked payload, and the next author in a hurry
    re-abuses it; this one cannot be.

    **It is asked as a PAIR for a checkbox or radio.**  ``ok`` is one name
    shared by every card and keyed by its value, so a check that only asked
    whether the page renders ``ok`` anywhere would pass exactly the payload
    that hid the defect.

    A case that genuinely needs to post an unrendered control -- a crafted
    body, a stale page -- posts through ``auth_client`` directly and says so,
    which is the moment the question gets asked out loud.

    Args:
        auth_client: The logged-in client.
        seed_user: The seeded user bundle.
        fields: The ``(name, value)`` pairs to submit, scraped and then
            pressed.
        page: The rendered page they were scraped from.
        pane: A MATCH pane htmx has SWAPPED INTO that page, or ``None``.

            **The pane's controls are the page's once it has loaded**, and
            that is the document a browser submits: the fragment replaces the
            placeholder inside the card, so its rows, its attribution select
            and its consent box are all inside the cards form.  Without this
            the refusal above would reject the very payload a browser sends
            for the one act that needs the pane open -- a group whose
            difference the owner directed at a member (plan step
            ``bank_import:X-gj-3a``).

            It is a SECOND document rather than a flag, so the universe stays
            *what was actually rendered* rather than *what a caller says is
            allowed*: a control in neither document is still refused.
        **where: The ``opened`` line and the ``account`` the page is for, as
            :func:`_apply_url` takes them.

    Returns:
        The response.

    Raises:
        AssertionError: When a field names a control neither document
            rendered, or gives a checkbox or radio a value it could not have
            sent.
    """
    offerable = reconcile_offerable(page)
    if pane is not None:
        offerable = offerable | reconcile_offerable(pane)
    for name, value in fields:
        if name == "csrf_token":
            continue
        assert (name, value) in offerable or (name, None) in offerable, (
            f"({name!r}, {value!r}) is not something this page rendered, so a "
            f"browser could never submit it -- post it through auth_client "
            f"directly if the case is about a crafted or stale body"
        )
    return auth_client.post(
        _apply_url(seed_user, page, **where),
        data=MultiDict([("csrf_token", "x")] + list(fields)),
    )


def apply_action(page):
    """Return the Apply form's ``action``, exactly as the page emits it.

    Scraped rather than composed, which is the rule
    ``test_the_settled_tabs.py``'s :func:`_undo_control` follows for the Undo
    form one door over.

    Args:
        page: The rendered page or body.

    Returns:
        The URL.

    Raises:
        AssertionError: When the page renders no Apply form at all.
    """
    found = re.search(
        r'<form method="post"\s+action="([^"]*/statements/reconcile[^"]*)"',
        page,
    )
    assert found is not None, "the page renders no Apply form"
    return found.group(1).replace("&amp;", "&")


def _unskip_url(account_id, tab=None, show_all=False):
    """Return the SKIP undo door's URL for *account_id*.

    Args:
        account_id: The account.
        tab: Which tab the control was pressed on, or ``None`` for the bare
            URL.
        show_all: Whether the render had lifted the bound on recorded skips.

    Returns:
        The URL, spelled as the template spells it.  **It takes ``all`` exactly
        as :func:`_release_url` does** (**R-JW**): the tab
        bounds at ``REGISTER_LIMIT`` and offers a link past it, so an undo
        pressed while showing everything has a view to come back to.
    """
    query = "&".join(
        part for part in (
            None if tab is None else f"tab={tab}",
            "all=1" if show_all else None,
        ) if part is not None
    )
    return (
        f"/accounts/{account_id}/statements/reconcile/unskip"
        + (f"?{query}" if query else "")
    )


def _a_skipped_line(seed_user, merchant="Target", amount="-9.99"):
    """Stage one outflow and record a skip of it through the door.

    Args:
        seed_user: The seeded user bundle.
        merchant: What the bank names the merchant.
        amount: Signed, negative OUT of the account.

    Returns:
        ``(line, SkippedLine)``.
    """
    line = an_unexplained_outflow(
        seed_user, merchant=merchant, amount=amount,
    )
    db.session.commit()
    recorded = skip_line(
        line.id, seed_user["user"].id, seed_user["account"].id,
    )
    db.session.commit()
    return line, recorded


def _a_swipe_a_rule_files(seed_user, merchant="Lowe's"):
    """Stage one outflow whose merchant the owner has answered for.

    Returns:
        The envelope the rule names, so a case can assert what it recorded.
    """
    envelope = an_envelope(seed_user, name="Home Improvement")
    line = an_unexplained_outflow(
        seed_user, merchant=merchant, amount="-35.72",
    )
    db.session.commit()
    a_rule(
        seed_user, merchant,
        template_id=envelope.template_id,
    )
    db.session.commit()
    return envelope, line


def _line_token(document, line_id):
    """Return the ONE ``line-<line_id>`` token *document* rendered.

    Plan step ``bank_import:X-f6b-2``, ruling **bank_import:R-BI14**: a
    card carries the bank line AS THE SCREEN SHOWED IT as a hidden input
    beside the day its header prints, and a browser submits it with every
    press and every re-price (``hx-include="closest .rec-card"``).  The MATCH
    pane carries none (task#5055), so it is read off the PAGE.  A case that
    posts a fragment body by hand reads the token off the page it rendered
    rather than spelling one, for :func:`press_apply`'s reason: a hand-picked
    payload is the shape that hid a dead control once.

    Args:
        document: The rendered page, as text.
        line_id: The bank line.

    Returns:
        The token's value.

    Raises:
        AssertionError: Unless the document carries exactly one.
    """
    tokens = [
        value for name, value in reconcile_form_fields(document)
        if name == f"line-{line_id}"
    ]
    assert len(tokens) == 1, (
        f"the document carries {len(tokens)} line-{line_id} tokens: {tokens}"
    )
    return tokens[0]


def row_tokens(pane, line_id):
    """Return every candidate-row token the pane rendered, ticked or not.

    :func:`~tests._statement_forms.reconcile_form_fields` keeps
    only what a browser would SUBMIT, which is the right reader for a form and
    the wrong one for "what did this pane offer" -- an unticked box submits
    nothing.  This reads the offer.

    Args:
        pane: The rendered MATCH pane.
        line_id: The bank line it is about.

    Returns:
        The reviewed-row tokens, in document order.
    """
    return re.findall(
        rf'name="rows-{line_id}" value="([^"]+)"', pane,
    )


def a_payroll_deposit(seed_user, amount="2573.43"):
    """Stage one deposit against a salary row and a flat allowance.

    Args:
        seed_user: The seeded user bundle.
        amount: What the bank deposited.  The two rows always come to
            `$2,573.38`, so the default leaves the `$0.05` gap and an
            exactly-equal figure leaves none.

    Returns:
        ``(line, salary, allowance)``.
    """
    statement = an_import(seed_user)
    line = a_bank_line(
        seed_user, statement, amount=amount,
        posted_on=seed_user["bootstrap_period"].start_date,
        description="ACH DEPOSIT TOWN OF CLAYTON PAYROLL",
    )
    salary = a_transaction(
        seed_user, name="Data Manager", amount="2473.38", income=True,
    )
    allowance = a_transaction(
        seed_user, name="Health Insurance Allowance", amount="100.00",
        income=True,
    )
    db.session.commit()
    return line, salary, allowance


def priced_pane(auth_client, seed_user, line, rows=(), chosen=None):
    """Render the MATCH pane as it stands with *rows* ticked.

    Args:
        auth_client: The logged-in client.
        seed_user: The seeded user bundle.
        line: The bank line whose card is open.
        rows: The reviewed-row tokens the owner has ticked.
        chosen: The consent value the owner's tick submits, or ``None``.

    Returns:
        The rendered pane, as text.
    """
    # The line AS THE SCREEN SHOWED IT travels with every re-price
    # (ruling R-BI14); it is read off the page rather than spelled here,
    # as :func:`_line_token` says.
    page = reconcile_page(auth_client, seed_user)
    body = [("csrf_token", "x"), (f"line-{line.id}", _line_token(page, line.id))]
    body += [(f"rows-{line.id}", token) for token in rows]
    if chosen is not None:
        body.append((f"consent-{line.id}", chosen))
    return auth_client.post(
        match_url(seed_user["account"].id, line.id),
        data=MultiDict(body),
    ).get_data(as_text=True)


def opened_url(account_id, line_id, tab=None):
    """Return the Reconcile page's URL with one card's MATCH pane in the document."""
    query = f"?open={line_id}" if tab is None else f"?tab={tab}&open={line_id}"
    return f"/accounts/{account_id}/statements/reconcile{query}"


def opened_page(auth_client, seed_user, line_id, tab=None):
    """Return the Reconcile page with one card's MATCH pane in the document.

    Args:
        auth_client: The logged-in client.
        seed_user: The seeded user bundle.
        line_id: The bank line to open.
        tab: Which tab, or ``None`` for the inbox.

    Returns:
        The rendered page, as text.
    """
    response = auth_client.get(
        opened_url(seed_user["account"].id, line_id, tab),
    )
    assert response.status_code == 200, (
        f"the page did not render: {response.status_code}"
    )
    return response.get_data(as_text=True)


class PaneSpan(HTMLParser):
    """Find where one card's MATCH pane stands in a page.

    **The pane is what htmx swaps, start tag to end tag**: the card's one
    element of class ``rec-match``, which is first the placeholder the page
    renders (``verb_pane`` in ``accounts/_statement_reconcile_macros.html``)
    and then each pane that replaces it (``accounts/_statement_reconcile_match
    .html``), every one swapped ``outerHTML``.

    Attributes:
        line_id: The bank line the card is about.
        span: ``(start, end)`` of the pane in the page's text, ``end`` ``None``
            until its end tag is read; ``None`` while no pane is found.
    """

    def __init__(self, line_id: int, html: str):
        super().__init__(convert_charrefs=True)
        self.line_id = line_id
        self.span: "tuple[int, int | None] | None" = None
        self._html = html
        # Lines counted as the parser counts them, at each "\n" only
        # (``_markupbase.ParserBase.updatepos``): ``splitlines`` also breaks at
        # "\r", "\f", "\u2028" and others, which a row's name can carry, and
        # would put every offset after one a line early.
        self._lines = [0]
        for line in html.split("\n")[:-1]:
            self._lines.append(self._lines[-1] + len(line) + 1)
        self._in_card = False
        self._divs = 0
        self.feed(html)
        self.close()

    def _at(self) -> int:
        """Return where the tag being read starts, in the page's text."""
        line, column = self.getpos()
        return self._lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        """Enter the card, start its pane, or count a div inside it."""
        attr = dict(attrs)
        if tag == "details":
            self._in_card = attr.get("id") == f"rec-card-{self.line_id}"
        elif tag == "div" and self._divs:
            self._divs += 1
        elif tag == "div" and self._in_card and self.span is None \
                and "rec-match" in (attr.get("class") or "").split():
            self.span, self._divs = (self._at(), None), 1

    def handle_endtag(self, tag):
        """Leave the card, or close a div of the pane and, with its last, the pane."""
        if tag == "details":
            self._in_card = False
        elif tag == "div" and self._divs:
            self._divs -= 1
            if not self._divs:
                self.span = (self.span[0], self._html.index(">", self._at()) + 1)


def payment_on_the_cards_statement(seed_user, card, on):
    """The $200.00 as the card's own statement shows it."""
    shown = a_bank_line(
        seed_user, an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
        amount="200.00", posted_on=on, description="CAPITAL ONE MOBILE PYMT",
        merchant="CAPITAL ONE MOBILE PYMT",
    )
    db.session.commit()
    return shown


def words_of(page):
    """What *page* says, its spaces and entities read as a browser does."""
    return " ".join(unescape(page).split())


class ReconcilePage:
    """An account's Reconcile page as its owner has it, script running.

    Attributes:
        page: What the browser holds now.
    """

    def __init__(self, client, account, tab=None):
        """Open *account*'s page."""
        self.client = client
        self.account_id = account.id
        response = client.get(reconcile_url(account.id, tab))
        assert response.status_code == 200
        self.page = response.get_data(as_text=True)

    def _card_fields(self, line):
        """What a redraw of *line*'s pane posts: its whole card (``closest .rec-card``)."""
        return reconcile_form_fields(card_markup(self.page, line.id))

    def _choose(self, fields, name, value):
        """*fields* with *name* on *value*, which the page must offer."""
        offered = reconcile_offerable(self.page)
        assert (name, value) in offered, f"the page does not offer {name}={value}"
        return choosing(fields, name, value)

    def picks(self, line, *amounts, **said):
        """Open *line*'s MATCH tab with exactly the rows of *amounts* ticked.

        Args:
            line: The bank line.
            amounts: The rows' amounts as the page signs them.
            said: Fields to choose before the redraw, ``__`` for ``-``.
        """
        self.redraws(line)
        tokens = [
            token for token in row_tokens(self.page, line.id)
            if token.split(":")[2] in amounts
        ]
        assert len(tokens) == len(amounts), row_tokens(self.page, line.id)
        fields = [
            pair for pair in self._card_fields(line) if pair[0] != f"rows-{line.id}"
        ] + [(f"rows-{line.id}", token) for token in tokens]
        self.redraws(line, fields, **said)
        return self

    def redraws(self, line, fields=None, **said):
        """Put the pane the server answers *line*'s card with where htmx puts it."""
        fields = self._card_fields(line) if fields is None else fields
        for name, value in said.items():
            fields = self._choose(fields, name.replace("__", "-"), value)
        response = self.client.post(
            match_url(self.account_id, line.id),
            data=MultiDict([("csrf_token", "x")] + fields),
        )
        assert response.status_code == 200, response.get_data(as_text=True)[:400]
        start, end = PaneSpan(line.id, self.page).span
        self.page = self.page[:start] + response.get_data(as_text=True) + self.page[end:]

    def pane(self, line):
        """What *line*'s card says."""
        return words_of(card_markup(self.page, line.id))

    def applies(self, *lines, script=True, **said):
        """OK *lines* on MATCH with *said* chosen, press Apply, and hold what answers.

        Returns:
            What the page says.
        """
        fields = reconcile_form_fields(self.page)
        for line in lines:
            fields = self._choose(fields, f"verb-{line.id}", "match")
            assert ("ok", str(line.id)) in reconcile_offerable(self.page)
            fields.append(("ok", str(line.id)))
        for name, value in said.items():
            fields = self._choose(fields, name.replace("__", "-"), value)
        response = self.client.post(
            apply_action(self.page), data=MultiDict([("csrf_token", "x")] + fields),
            headers={"HX-Request": "true"} if script else {},
        )
        assert response.status_code == 200, response.get_data(as_text=True)[:400]
        self.page = response.get_data(as_text=True)
        db.session.expire_all()
        return words_of(self.page)


def card_answer(line, payment, balance, already_in):
    """What choosing Yes or No about the card's *balance* posts on *line*'s card."""
    return {
        f"balance_answer__{line.id}__{payment.id}": BalanceAnswer(balance, already_in).posted,
    }


def checking_answer(line, payment, balance, already_out):
    """What the answer about checking's *balance* posts there."""
    return {
        f"paying_balance_answer__{line.id}__{payment.id}":
            BalanceAnswer(balance, already_out).posted,
    }
