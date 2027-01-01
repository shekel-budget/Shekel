"""Architecture test: nothing ships invisible with no rule that can reveal it.

Plan step **bank_import:X-gj-1b**.

What the property is
--------------------

Two pages render controls that a browser cannot see until something else acts:

* **what a line of the Reconcile page folds away** (step#7759) -- its choices
  and the words *Never mind*, until its No is pressed; the envelopes, until he
  says a line is none of the items it could be; and the list to match it to,
  until he says it is one of them.  No script decides any of it:
  ``static/css/reconcile.css`` reads the control he pressed;
* **what only the script can show there** -- a list that is empty, the one Yes
  over a list of fewer than two, and the hint of what the keys do, each drawn
  with ``hidden``.  ``static/js/statement_reconcile.js`` takes it off;
* **the merchant-rule control's new-envelope fields** (plan step
  ``bank_import:X-gj-1c``, finding **N-403**) -- the name and category boxes
  that belong to ONE option of the answer select, `display: none` until that
  option is chosen.  ``static/css/accounts.css`` hides and reveals them, and
  both halves sit inside one ``@supports`` guard.

Why this test exists, and what it caught
----------------------------------------

**A reveal rule is measured by nothing else.**  The markup is correct either
way, so a rename or a typo in a selector alone ships the control permanently
invisible with every route test green.  Adversarial review measured both
halves of it on 2026-08-30 and 2026-08-31: a marker deleted from the script's
selector left 49 tests passing, and so did deleting the whole ``@supports``
block.

**The third family is here because its predecessor was the defect.**  Those
fields were hidden by a CLASS the server emitted and revealed by a script --
so with nothing running the answer could not be completed and the door refused
it every time, on three surfaces, for as long as the control had existed.

**It grades the RENDERED page against the shipped assets**, which is the shape
:mod:`.test_the_confirm_guard_binds_first` already keeps for the same reason:
the property is a relationship between a document and a file, and an assertion
against either alone grades the wrong thing.  A control added to a template
with no reveal rule fails here without its author knowing this file exists.
"""

import pathlib
import re

import pytest

from app.extensions import db
from tests._filed_lines import an_envelope, an_unexplained_outflow
from tests._ledger_rows import a_purchase, a_transaction
from tests._statement_rows import a_merchant

#: The assets whose rules this grades.
_JS = pathlib.Path("app/static/js/statement_reconcile.js")
_CSS = pathlib.Path("app/static/css/accounts.css")
_RECONCILE_CSS = pathlib.Path("app/static/css/reconcile.css")

#: Every opening tag in a rendered page, with its attributes.
_TAG = re.compile(r"<[a-z][a-z0-9]*\b[^>]*>", re.I)


def _reconcile_page(auth_client, seed_user):
    """Return the Reconcile page over a line with a suggestion and one that could be his.

    A $35.72 bill and its line, whose No opens its choices; and $60.00 he wrote
    down at Kroger beside the bank's $41.10 there, which asks if it is that one.

    Args:
        auth_client: The logged-in client.
        seed_user: The seeded user bundle.

    Returns:
        The rendered page.
    """
    a_purchase(seed_user, an_envelope(seed_user), amount="60.00", description="Kroger")
    a_transaction(seed_user, name="Water", amount="35.72")
    an_unexplained_outflow(seed_user, merchant="Town of Clayton", amount="-35.72")
    an_unexplained_outflow(seed_user, merchant="Kroger", amount="-41.10", sequence=1)
    db.session.commit()

    response = auth_client.get(
        f"/accounts/{seed_user['account'].id}/statements/reconcile",
    )
    assert response.status_code == 200
    return response.get_data(as_text=True)


def _of_class(page, name):
    """Return the opening tags of *page* that carry the class *name*."""
    return [
        tag for tag in _TAG.findall(page)
        if name in (re.search(r'class="([^"]*)"', tag) or ["", ""])[1].split()
    ]


def _hiding(css, name):
    """Return each selector of *css* that gives an element of class *name* no box."""
    bare = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [
        " ".join(one.split())
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", bare)
        if re.search(r"display:\s*none", body)
        for one in selectors.split(",") if one.split()[-1] == f".{name}"
    ]


class TestWhatALineFoldsAwayIsShownByWhatHePresses:
    """The stylesheet reads the control itself, so each pairing is a control and a part."""

    @pytest.mark.parametrize(("part", "control", "hidden_by"), [
        ("bank-choices", "bank-tick", ".bank-line:has(.bank-tick:checked) .bank-choices"),
        ("bank-never-mind", "bank-tick", ".bank-tick:checked + .bank-quiet .bank-never-mind"),
        ("bank-no", "bank-tick", ".bank-tick:not(:checked) + .bank-quiet .bank-no"),
        (
            "bank-adds", "bank-held-none",
            ".bank-choices:has(.bank-held-none:not(:checked)) .bank-adds",
        ),
    ])
    def test_a_part_is_hidden_only_by_its_own_control(
        self, auth_client, seed_user, part, control, hidden_by,
    ):
        """One rule hides it, in one state of a control the page draws and he can press."""
        page = _reconcile_page(auth_client, seed_user)

        assert _of_class(page, part), f"no line drew {part}, so nothing here is graded"
        assert _hiding(_RECONCILE_CSS.read_text(encoding="utf-8"), part) == [hidden_by]
        pressed = _of_class(page, control)
        assert pressed
        for tag in pressed:
            assert re.search(r'type="(checkbox|radio)"', tag), tag
            assert " disabled" not in tag

    def test_no_and_never_mind_stand_directly_after_the_tick_they_read(
        self, auth_client, seed_user,
    ):
        """The rule reads the tick beside them, so anything between would show both words."""
        page = _reconcile_page(auth_client, seed_user)

        assert re.search(
            r'<input[^>]*class="bank-tick[^>]*>\s*<label class="bank-quiet"[^>]*>'
            r'<span class="bank-no">No</span><span class="bank-never-mind">', page,
        )

    def test_it_is_this_one_shows_what_to_match_it_to(self, auth_client, seed_user):
        """Hidden from the first, so the rule that shows it is all that ever does."""
        page = _reconcile_page(auth_client, seed_user)
        css = _RECONCILE_CSS.read_text(encoding="utf-8")

        assert _hiding(css, "bank-held-match") == [".bank-held-match"]
        assert re.search(
            r"\.bank-held:has\(\.bank-held-is:checked\) \.bank-held-match[^{}]*"
            r"\{\s*display:\s*(?!none)", css,
        ), "nothing shows the list once he says the line is one of his items"
        held = page[page.index('class="bank-held"'):]
        assert _of_class(held, "bank-held-is") and _of_class(held, "bank-held-match")


class TestWhatOnlyTheScriptCanShow:
    """Drawn with ``hidden``: the script takes it off, and nothing else does."""

    def test_the_script_names_everything_the_page_draws_hidden(self, auth_client, seed_user):
        """A class the script does not name stays hidden for good."""
        page = _reconcile_page(auth_client, seed_user)
        source = _JS.read_text(encoding="utf-8")

        own = page[page.index('class="bank-page'):page.index("</main>")]
        drawn = [
            re.search(r'class="([^"]*)"', tag)[1].split()[-1]
            for tag in _TAG.findall(own)
            if re.search(r"\shidden(?=[\s>])", tag)
        ]
        assert {"bank-keys", "bank-section", "bank-yes-all"} == set(drawn)
        for name in drawn:
            assert f'(".{name}")' in source, f"the script never shows .{name}"

    @pytest.mark.usefixtures("auth_client")
    def test_the_hint_of_the_keys_is_shown_as_the_script_starts(self):
        """The keys are the script's, so where it does not run they are not promised."""
        assert 'page.querySelector(".bank-keys").hidden = false;' in _JS.read_text(
            encoding="utf-8",
        )


def _merchants_page(auth_client, seed_user):
    """Return the merchants page with one UNANSWERED merchant's row open.

    **Unanswered is the state the defect lived in**: the class was emitted
    only where the row had no rule, so a page showing an answered merchant
    would grade the arm that was never broken.

    Args:
        auth_client: The logged-in client.
        seed_user: The seeded user bundle.

    Returns:
        The rendered page.
    """
    merchant = a_merchant(seed_user, "Walmart")
    db.session.commit()

    response = auth_client.get(
        f"/accounts/{seed_user['account'].id}/statements/merchants"
        f"?edit={merchant.id}",
    )
    assert response.status_code == 200
    return response.get_data(as_text=True)


class TestTheNewEnvelopeFieldsHaveARuleThatShowsThem:
    """Finding **bank_import:N-403**: hide and reveal are one pairing.

    The hide rule alone is the defect.  So this grades that BOTH exist, that
    both name what the page actually emits, and that neither can be left
    outside the ``@supports`` guard -- which is the arrangement that makes a
    browser unable to read a select's chosen option fall back to showing the
    fields rather than to hiding them forever.
    """

    #: The guarded block, as one string.  Read rather than asserted on in
    #: pieces, because what this grades is a RELATIONSHIP between two rules and
    #: a guard, and three separate searches would pass over any pair of them.
    def _guarded(self):
        """Return the body of the ``@supports`` block that owns this pairing.

        Returns:
            The block's text.
        """
        css = _CSS.read_text(encoding="utf-8")
        found = re.search(
            r"@supports\s+selector\([^)]*:has\([^)]*\)[^)]*\)\s*\{"
            r"(?P<body>(?:[^{}]|\{[^{}]*\})*)\}",
            css,
        )
        assert found is not None, (
            "accounts.css carries no @supports selector(...:has(...)) block, "
            "so the new-envelope reveal has moved and this gate must move "
            "with it"
        )
        return found.group("body")

    def test_the_page_renders_the_fields_at_all(self, auth_client, seed_user):
        """Every arm below is satisfied by zero without this."""
        page = _merchants_page(auth_client, seed_user)

        assert page.count("data-rule-new-field") == 2, (
            "the merchants page rendered no new-envelope field pair, so "
            "every arm in this class is grading an empty set"
        )

    def test_no_class_hides_them_any_more(self, auth_client, seed_user):
        """The defect itself: the server emitted ``d-none`` and a script lifted it.

        Asserted on the rendered page rather than on the macro, because what
        broke was what a browser received.
        """
        page = _merchants_page(auth_client, seed_user)

        assert not re.search(
            r'class="[^"]*\bd-none\b[^"]*"[^>]*data-rule-new-field', page,
        ), "a new-envelope field container is hidden by a class again"

    @pytest.mark.usefixtures("auth_client")
    def test_the_stylesheet_both_hides_and_reveals_them(self):
        """One rule without the other is the defect, in one direction or none.

        Hide with no reveal is N-403 restored -- invisible in every browser
        that can apply the hide.  Reveal with no hide is merely untidy: the
        fields are always visible and the answer still lands.  So both are
        required and the FAILURE MESSAGE says which is missing.
        """
        body = self._guarded()

        hides = re.search(
            r"\[data-rule-new-field\][^{}]*\{[^{}]*display:\s*none", body,
        )
        reveals = re.search(
            r':has\([^{}]*option\[value="new"\]:checked[^{}]*\)'
            r'[^{}]*\[data-rule-new-field\][^{}]*\{[^{}]*display:\s*(?!none)',
            body,
        )
        assert hides is not None, (
            "nothing hides the new-envelope fields; if that is deliberate, "
            "this gate and the macro's comment both have to say so"
        )
        assert reveals is not None, (
            "the fields are hidden and NO rule pairs the answer select's "
            "`new` option with them, so choosing a new envelope reveals "
            "nothing -- which is finding N-403 exactly"
        )

    @pytest.mark.usefixtures("auth_client")
    def test_the_hide_never_ships_outside_the_guard(self):
        """The arrangement the comment calls load-bearing, graded.

        A browser that cannot read a select's chosen option applies NEITHER
        rule and shows both fields, which still saves.  Hoisting the hide out
        of the guard -- a plausible tidying edit -- leaves exactly the old
        defect in exactly the browsers that cannot fix it.
        """
        css = _CSS.read_text(encoding="utf-8")
        guarded = self._guarded()
        outside = css.replace(guarded, "")

        assert not re.search(
            r"\[data-rule-new-field\][^{}]*\{[^{}]*display:\s*none",
            outside,
        ), (
            "a rule hiding the new-envelope fields sits OUTSIDE the @supports "
            "guard, so a browser that cannot reveal them still hides them"
        )

    def test_both_selectors_name_what_the_page_emits(self, auth_client, seed_user):
        """A rename on either side, caught from whichever side moved.

        The reveal pairs three things the template emits -- the row wrapper,
        the answer select and its ``new`` option -- and a selector naming one
        the page has stopped rendering reaches nothing while reading as
        coverage.
        """
        page = _merchants_page(auth_client, seed_user)
        body = self._guarded()

        for token, rendered in (
            ("data-rule-row", "data-rule-row"),
            ("data-rule", " data-rule"),
            ('option[value="new"]', 'value="new"'),
            ("data-rule-new-field", "data-rule-new-field"),
        ):
            assert token in body, (
                f"the reveal no longer names {token!r}; either the control "
                f"was renamed and this rule was left behind, or the pairing "
                f"has been narrowed"
            )
            assert rendered in page, (
                f"the stylesheet pairs on {token!r} and the page emits no "
                f"{rendered!r}; the selector is carrying a name a rename left "
                f"behind"
            )
