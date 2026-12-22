"""Architecture test: every payroll line kind's bar on the salary cockpit is painted.

Step#2638.  The cockpit's "Lines this paycheck" card draws each line as a bar
whose class is ``sal-ded-bar--<kind>``, the suffix the kind's
:class:`~app.enums.PaycheckLineKindEnum` value
(:func:`app.services.salary_cockpit_service.build_line_rows`, generated in
``salary/_anatomy.html``, never compared).  The base ``.sal-ded-bar`` rule
gives a bar no paint, so a kind with no rule of its own in
``app/static/css/salary.css`` draws nothing: an empty track beside its
amount, with every test green.  The sixth kind, "Taxed, not paid to you",
shipped that way (task#5276) until task#5278 gave it its style; a kind added
after it fails here, not in a browser.

**What this reads**: each member's class must be a SELECTOR of a rule, its
own or a grouped one, whose block declares a ``background`` or a
``box-shadow``, the two ways the sheet paints a bar.  The sheet is
comment-stripped first, so a kind named in a comment satisfies nothing (the
lesson ``tests/test_integration/test_net_worth_band_vocabulary.py`` records).
It does not prove the paint is visible, or distinct from another kind's:
that is the screen's, which the card's review drives in a browser.
"""

import re

from app.enums import PaycheckLineKindEnum
from tests._repo_root import REPO_ROOT

_SHEET = REPO_ROOT / "app" / "static" / "css" / "salary.css"

#: A rule with no nested block: its selector list and its declarations.
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")

#: A declaration that paints a bar.
_PAINT = re.compile(r"(?:^|;)\s*(?:background(?:-color)?|box-shadow)\s*:", re.MULTILINE)


def _painted_selectors(css):
    """Return every selector of a rule in *css* whose block paints, comments ignored."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    return {
        selector.strip()
        for selectors, block in _RULE.findall(css)
        if _PAINT.search(block)
        for selector in selectors.split(",")
    }


class TestEveryKindHasABarStyle:
    """The sheet paints a bar for each line kind."""

    def test_each_kinds_bar_class_is_painted(self):
        """Each line kind's ``.sal-ded-bar--<value>`` is a painted selector."""
        painted = _painted_selectors(_SHEET.read_text(encoding="utf-8"))
        unpainted = [
            member.value for member in PaycheckLineKindEnum
            if f".sal-ded-bar--{member.value}" not in painted
        ]
        assert not unpainted, f"salary.css paints no bar for these kinds: {unpainted}"


class TestTheGateItself:
    """The reader cannot be satisfied by a comment, a rule that paints nothing, or a near name."""

    def test_a_kind_named_only_in_a_comment_is_not_painted(self):
        """``/* .sal-ded-bar--x { background: red } */`` paints nothing."""
        assert not _painted_selectors("/* .sal-ded-bar--x { background: red; } */")

    def test_a_rule_that_paints_nothing_does_not_count(self):
        """A rule declaring only a width is not a painted bar."""
        assert ".sal-ded-bar--x" not in _painted_selectors(".sal-ded-bar--x { min-width: 2px; }")

    def test_a_grouped_selector_and_a_shadow_count(self):
        """Both selectors of a grouped rule are painted, and so is a box-shadow alone."""
        assert _painted_selectors(
            ".sal-ded-bar--a,\n.sal-ded-bar--b {\n  background: red;\n}\n"
            ".sal-ded-bar--c {\n  box-shadow: inset 0 0 0 1px red;\n}\n"
        ) == {".sal-ded-bar--a", ".sal-ded-bar--b", ".sal-ded-bar--c"}

    def test_a_longer_class_does_not_stand_for_a_kind(self):
        """``.sal-ded-bar--imputed_income_x`` does not paint ``imputed_income``."""
        painted = _painted_selectors(".sal-ded-bar--imputed_income_x { background: red; }")
        assert ".sal-ded-bar--imputed_income" not in painted
