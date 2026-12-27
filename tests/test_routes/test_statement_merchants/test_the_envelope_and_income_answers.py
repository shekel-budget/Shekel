"""The new-envelope and the income answers, each given from the page as a browser gives it."""

import re

from app.models.category import Category
from tests.test_routes._statement_forms import rule_form_controls
from tests.test_services.test_statement_match._builders import a_merchant, a_rule

from ._helpers import _page, _save_action, _rows, _rule_of


class TestTheNewEnvelopeAnswerNeedsNOTHINGToRun:
    """Finding **bank_import:N-403**, plan step ``bank_import:X-gj-1c``.

    **A chooser whose submission can never succeed** -- the shape this package
    has now closed six times -- surviving in the one state nothing scripted a
    check for.  The shared macro rendered the new-envelope name and category
    boxes inside containers marked ``d-none`` on a merchant with no rule, and
    ``statement_rules.js`` was the only thing that could ever un-hide them.
    With scripting off the owner could pick *a new envelope*, never see the
    category box, and be refused by the door every time.

    **Measured on this page 2026-08-31 before the fix**, by scraping it and
    posting its own bytes: containers ``col-12 col-lg-4 d-none`` and
    ``col-12 col-lg-3 d-none``, a scrape carrying ``rule_category-1=''``, and a
    designed 400 reading *needs both a name and a category*.  Three of the four
    answers landed fine; this one could not.

    **The refusal itself is CORRECT and stays.**  A new envelope stated by
    halves is unwritable (``ck_merchant_rules_one_answer``), so
    ``_reject_incomplete_new_envelope`` turning that into a sentence is right.
    What changed is that the owner can now reach the half they were missing:
    the stylesheet expresses the dependency, and a browser that cannot read it
    shows both boxes always.

    **The cases post what THIS PAGE RENDERS**, which is the whole reason the
    defect survived: a scraper cannot see whether a control is visible, so a
    payload naming the category directly would have been green throughout.
    """

    def _category_offered(self, page, merchant_id):
        """Return a category id the page's own picker offers, and its label.

        Args:
            page: The rendered page.
            merchant_id: Whose row to read.

        Returns:
            ``(value, label)`` for the first real option, or ``None`` when the
            picker offers nothing but its empty opening state.
        """
        select = re.search(
            rf'name="rule_category-{merchant_id}"(?:.|\n)*?</select>', page,
        )
        assert select is not None, "the category picker is not on the page"
        options = re.findall(
            r'<option value="(\d+)"[^>]*>\s*([^<]+?)\s*</option>',
            select.group(0),
        )
        return options[0] if options else None

    def test_neither_field_is_hidden_by_a_class(
        self, auth_client, db, seed_user,
    ):
        """FIRING CONTROL: both containers carried ``d-none`` before the fix.

        Asked of a merchant with NO rule, which is the state the class was
        emitted for -- an answered merchant's row rendered them visible all
        along, so a case over one would have passed throughout.
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)

        assert page.count("data-rule-new-field") == 2
        assert not re.search(
            r'class="[^"]*\bd-none\b[^"]*"[^>]*data-rule-new-field', page,
        )
        assert "js/statement_rules.js" not in page

    def test_the_answer_LANDS_from_what_a_no_script_browser_can_send(
        self, auth_client, db, seed_user,
    ):
        """The whole round trip, with every value taken off the page.

        The category is set to one the page's OWN picker offers, because that
        is exactly what an owner does now that they can see it.

        **This case would pass on the PRE-FIX markup**, and that is stated
        rather than left to be discovered: setting the category by hand is what
        an owner does with a visible box and also what a script-driven page
        did, so the reveal is not what it measures.  What it measures is that
        the round trip WORKS -- the answer, the prefilled name and the chosen
        category reach the door and land as the new-envelope arm.  The reveal's
        own firing controls are
        :meth:`test_neither_field_is_hidden_by_a_class` above and the
        stylesheet gate in
        ``tests/test_arch/test_a_control_rendered_invisible_has_a_rule_that_shows_it.py``.
        Measured by adversarial test-quality review 2026-08-31.
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        category_id, _ = self._category_offered(page, merchant.id)
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = "new"
        payload[f"rule_category-{merchant.id}"] = category_id
        payload["csrf_token"] = "x"

        response = auth_client.post(_save_action(page), data=payload)
        rule = _rule_of(db, merchant.id)

        assert response.status_code == 200, response.get_data(as_text=True)
        assert rule is not None
        # The NEW-ENVELOPE arm on the row itself: a name and a category and no
        # template, which is one of the three shapes
        # ``ck_merchant_rules_one_answer`` admits.
        assert rule.template_id is None
        assert rule.envelope_name == "Walmart"
        assert rule.category_id == int(category_id)

    def test_the_name_the_page_PREFILLS_is_what_lands(
        self, auth_client, db, seed_user,
    ):
        """The scraped name is the merchant's, and it is not hard-coded here.

        Reading it back off the page rather than asserting the literal is what
        keeps this case honest if the prefill ever changes: the claim is that
        what the owner SEES is what is recorded.
        """
        merchant = a_merchant(seed_user, "Food Lion")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        scraped = rule_form_controls(page)
        category_id, _ = self._category_offered(page, merchant.id)
        payload = dict(scraped)
        payload[f"rule-{merchant.id}"] = "new"
        payload[f"rule_category-{merchant.id}"] = category_id
        payload["csrf_token"] = "x"

        auth_client.post(_save_action(page), data=payload)

        assert scraped[f"rule_name-{merchant.id}"] == "Food Lion"
        assert _rule_of(db, merchant.id).envelope_name == "Food Lion"

    def test_a_new_envelope_stated_by_HALVES_is_still_refused(
        self, auth_client, db, seed_user,
    ):
        """The door's own rule, unchanged: the fix reveals, it does not admit.

        Posting the page's bytes with only the ANSWER changed is what a person
        does who picks *a new envelope* and chooses no category -- now a
        visible omission rather than an invisible one -- and it must still be
        refused, because the row is unwritable
        (``ck_merchant_rules_one_answer``).
        """
        merchant = a_merchant(seed_user, "Walmart")
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id, edit=merchant.id)
        payload = dict(rule_form_controls(page))
        payload[f"rule-{merchant.id}"] = "new"
        payload["csrf_token"] = "x"

        response = auth_client.post(_save_action(page), data=payload)

        assert response.status_code == 400
        assert "needs both a name and a category" in response.get_data(
            as_text=True,
        )
        assert _rule_of(db, merchant.id) is None


class TestTheINCOMEAnswerIsReachableFromABrowser:
    """Ruling **R-HT(a)**, plan step ``bank_import:X-gj-2a``, through the page.

    **The control is what makes the answer sayable, and this arc has shipped
    four answers whose control was broken in a way no service test could see.**
    N-403 and N-404 were arms hidden behind a ``d-none`` only scripting
    removed; the stale-template and archived-category options were arms with no
    ``selected`` value, so the select submitted its FIRST and a Save silently
    restated a rule the owner never touched.  So the income answer is graded
    the way those were finally graded: by reading what a BROWSER would submit
    and posting exactly that back.
    """

    def _open(self, auth_client, seed_user, merchant_id):
        """Return the page with one merchant's row open for editing."""
        return _page(
            auth_client, seed_user["account"].id, edit=merchant_id,
        )

    def test_the_page_OFFERS_an_income_category_option(
        self, auth_client, db, seed_user,
    ):
        """An answer with no option is one no owner can ever give.

        This is the check that would have caught N-403 and N-404 on their own
        surfaces: the service can store the answer perfectly and the page can
        still make it unreachable.
        """
        merchant_id = a_merchant(seed_user, "Dividend Earned").id
        category = seed_user["categories"]["Salary"]
        db.session.commit()

        page = self._open(auth_client, seed_user, merchant_id)

        # **The option's own value and its own LABEL.**  Asserting
        # ``category.display_name in page`` alone proves nothing here: the
        # new-envelope arm's category select renders every category's display
        # name, so that half passes even if the income optgroup carries no
        # label at all.
        assert re.search(
            rf'<option value="i:{category.id}"[^>]*>\s*income: '
            + re.escape(category.display_name),
            page,
        ), "the income option is not offered with its category named"

    def test_posting_what_the_page_EMITS_stores_the_income_answer(
        self, auth_client, db, seed_user,
    ):
        """The whole round trip, in the direction a browser drives it.

        **The WHOLE payload is what the page emits, and the ACTION is the
        page's own.**  A first version scraped only the option value, hand-wrote
        the other three fields and posted to a URL built here -- which is
        verbatim the two anti-patterns this module was rewritten after (a
        hand-picked body that omitted controls the page renders, and a
        hand-built URL that the real save form does not carry).  Measured
        2026-08-31: a browser submits FOUR fields, not the three that version
        sent.  ``rule_form_controls`` reads every control at the value it
        renders, and ``_save_action`` reads the form's own target, so this case
        can no longer pass over a page that emits something else.
        """
        merchant_id = a_merchant(seed_user, "Dividend Earned").id
        category = seed_user["categories"]["Salary"]
        db.session.commit()
        page = self._open(auth_client, seed_user, merchant_id)
        controls = rule_form_controls(page)
        assert f'value="i:{category.id}"' in page, (
            "the page emitted no income option to select"
        )
        # The owner picks the income answer; every other control keeps the
        # value the page rendered.
        controls[f"rule-{merchant_id}"] = f"i:{category.id}"

        response = auth_client.post(
            _save_action(page), data={"csrf_token": "x", **controls},
        )

        assert response.status_code == 200
        stored = _rule_of(db, merchant_id)
        assert stored.income_category_id == category.id
        # ...and no OTHER answer's column came with it, which is what the
        # widened CHECK makes unwritable and what a shared field would have
        # made possible.
        assert stored.template_id is None
        assert stored.envelope_name is None
        assert stored.category_id is None
        assert stored.never_a_purchase is False

    def test_a_STORED_income_answer_renders_back_SELECTED(
        self, auth_client, db, seed_user,
    ):
        """The defect class this arc has paid for three times.

        A select whose stored value carries no ``selected`` option displays --
        and submits -- its FIRST.  On this control that is *I have not said*,
        so opening the row and pressing Save would silently restate a money
        rule as no answer at all.
        """
        merchant_id = a_merchant(seed_user, "Dividend Earned").id
        category = seed_user["categories"]["Salary"]
        a_rule(
            seed_user, "Dividend Earned", income_category_id=category.id,
        )
        db.session.commit()

        page = self._open(auth_client, seed_user, merchant_id)

        assert re.search(
            rf'<option value="i:{category.id}" selected>', page,
        ), "the stored income answer rendered without SELECTED"

    def test_an_ARCHIVED_income_answer_still_round_trips_from_the_browser(
        self, auth_client, db, seed_user,
    ):
        """The option with no ``selected`` value, on the newest arm.

        **This is the defect this class's own docstring names, and the class
        had no case for it** (mutation review 2026-08-31).  With
        `Unofferable.income_category` suppressed, a browser on a merchant whose
        stored answer is *income under Salary* -- after Salary is archived --
        submits ``rule-N='new'`` with an empty category, an incomplete
        new-envelope answer the door refuses. The owner would read a refusal
        about an answer they never gave, for a merchant they did not touch.

        Read through ``rule_form_controls``, which is what a BROWSER would
        send, rather than by searching the markup.
        """
        merchant_id = a_merchant(seed_user, "Dividend Earned").id
        category_id = seed_user["categories"]["Salary"].id
        a_rule(
            seed_user, "Dividend Earned", income_category_id=category_id,
        )
        db.session.get(Category, category_id).is_active = False
        db.session.commit()

        controls = rule_form_controls(
            self._open(auth_client, seed_user, merchant_id),
        )

        assert controls[f"rule-{merchant_id}"] == f"i:{category_id}"

    def test_the_row_SAYS_the_income_answer_without_opening_it(
        self, auth_client, db, seed_user,
    ):
        """A closed row states its answer, or the page cannot be read.

        It is the arm ``says_of`` fell through on: before this step a stored
        income rule printed *Ask me every time* -- the answer the owner did not
        give -- on the one page whose whole subject is what they said.
        """
        a_rule(
            seed_user, "Dividend Earned",
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        db.session.commit()

        page = _page(auth_client, seed_user["account"].id)

        # **Read as a ROW and stated in FULL.**  Asserting only the prefix
        # *Deposits are income under* passes on the `-- archived` phrasing too,
        # which a mutation review demonstrated by making `_income_phrase`
        # always return it: 959 tests stayed green while every LIVE income
        # answer on the page described itself as archived.
        said = _rows(page)["Dividend Earned"].says
        assert said == (
            f"Deposits are income under "
            f"{seed_user['categories']['Salary'].display_name}"
        ), said
