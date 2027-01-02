"""What a BROWSER would submit from a statement form, read off the page itself.

Plan step ``bank_import:X-gf-2`` moved this out of
``test_statement_matches.py`` so the merchant-rule control's two surfaces could
share one reader.

**A browser submits every control it renders, at the value it renders**, and
that is the fact a hand-written payload cannot check: it is written by the same
person as the template, so the two agree about a mistake as readily as about
the truth.  This arc has paid for that twice -- a hand-picked subset shipped a
destination arm that was DEAD in a browser at plan step X-f6a-3b, found by
three adversarial reviews.

**IT IS ALL READERS NOW.**  It carried payload BUILDERS too -- ``match_item``,
``hand_match``, ``record_line``, ``rule_item`` and ``one_pass`` -- which spelled
the field names the review queue's and the workbench's forms emitted.  Plan
step ``bank_import:X-gi-2`` deleted both pages and the three test modules that
called them, leaving every one of those five with no caller, so they went in
the same commit rather than being left as a shape a later author would copy.
A page is scraped rather than spelled (:class:`ReconcileFormReader`), which is
the stronger form of the same rule; :func:`choosing` then sets a scraped control
as its owner would, and names none of its own.  The Reconcile page, where every
answer is a form of its own, has a reader of its own (:mod:`tests._bank_page`).

**And a browser submits ONE form, the one pressed** (**ruling#4560**,
task#4191): :func:`form_fields` reads exactly one, named by its whole
action and, where several post to one door, by the element around it, and
refuses a page where those name none or several.
"""

import re
from dataclasses import dataclass
from html.parser import HTMLParser


def with_the_banks_boxes_open(page):
    """Return *page* with the boxes a bank line fills turned on again.

    A matched item's amount and day are drawn turned off, so a browser posts neither
    (**ruling#7314**), and a page left open since before the match is mostly refused for its
    age.  The save refuses a changed one whatever sent it (**ruling#563**), and that is what a
    test posting this grades.

    Args:
        page: A paid item's page, or a purchase's edit form.

    Returns:
        The page; as it was where no line fills a box.
    """
    return re.sub(r'bank-locked"\s+disabled\b', 'bank-locked"', page)


class RuleFormReader(HTMLParser):
    """Collect the rule form's controls and their RENDERED values.

    **A browser submits every control it renders, at the value it renders**, and
    that is the fact a hand-written payload cannot check -- it is written by the
    same person as the template, so the two agree about a mistake as readily as
    about the truth.  This reads the page instead.

    A ``<select>`` submits the option carrying ``selected``, and its FIRST
    option when none does; an ``<input>`` submits its ``value``.  Only controls
    whose name begins with ``rule`` are collected, because a page carrying this
    control carries other forms beside it and a browser posts one at a time.
    """

    def __init__(self, prefixes=("rule",)):
        super().__init__()
        self.prefixes = prefixes
        self.controls = {}
        self._select = None
        self._first = None

    def _mine(self, name):
        """Return whether *name* belongs to the form being read."""
        return any(name.startswith(prefix) for prefix in self.prefixes)

    def handle_starttag(self, tag, attrs):
        """Record an input's value, or open a select and read its options."""
        attributes = dict(attrs)
        name = attributes.get("name", "")
        if tag == "input" and self._mine(name):
            if attributes.get("type") == "checkbox" and (
                "checked" not in attributes
            ):
                # An unticked checkbox submits NOTHING, which is the whole
                # point of the default this screen rests on.
                return
            self.controls[name] = attributes.get("value", "")
        elif tag == "select" and self._mine(name):
            self._select, self._first = name, None
        elif tag == "option" and self._select is not None:
            value = attributes.get("value", "")
            if self._first is None:
                self._first = value
            if "selected" in attributes:
                self.controls[self._select] = value

    def handle_endtag(self, tag):
        """Close a select, defaulting it to its first option if none was set."""
        if tag == "select" and self._select is not None:
            self.controls.setdefault(self._select, self._first or "")
            self._select = None


def rule_form_controls(page):
    """Return what a browser would submit for the merchant-rule form."""
    reader = RuleFormReader()
    reader.feed(page)
    return reader.controls


class ReconcileFormReader(HTMLParser):
    """Collect a page's controls, exactly as a browser would.

    Plan step ``bank_import:X-gj-1b``.  **A browser submits every control it
    renders, at the value it renders**, and that is the fact a hand-written
    payload cannot check -- it is written by the same person as the template,
    so the two agree about a mistake as readily as about the truth.  This arc
    has paid for that twice.

    **It keeps REPEATED names**, unlike :class:`RuleFormReader`: a list of
    ticks shares one name, and that is exactly where a multi-value defect
    hides.

    **An unticked checkbox and an unchecked radio contribute NOTHING**, and a
    ``disabled`` control is dropped too.

    **So is every control inside a ``disabled`` fieldset**, which the balance
    question is until a script opens it (``static/js/balance_question.js``).

    **It also records what a browser COULD submit, not only what it would.**
    :attr:`offerable` holds every control the page rendered -- an unticked
    checkbox and an unchecked radio included -- as the ``(name, value)`` pair
    that control would send if the owner pressed it, or as ``(name, None)``
    for a field whose value the owner supplies.  A case refuses its payload
    against that set, because of a defect a green suite hid: 31 of the
    developer's 248 cards had a button pointing at an element not in the
    document, and no test could see it because the tests posted a value no
    browser could produce.

    **The pair and not the name**: a check that only asked for the name would
    pass a value no browser could send under it.
    """

    def __init__(self):
        super().__init__()
        self.fields = []
        self.offerable = set()
        #: Whether each fieldset open here is disabled, innermost last.
        self._fieldsets = []
        self._select = None
        self._first = None
        self._chosen = None
        self._opens_on_none = False

    def handle_starttag(self, tag, attrs):
        """Record every control this page would submit."""
        attributes = dict(attrs)
        # **An ``<option>`` carries no name of its own**, so it is read before
        # any test on one -- a first version guarded on ``name`` up here and
        # every select therefore submitted its FIRST option, which read as a
        # template that had stopped pre-filling.  Found by running it.
        if tag == "option":
            if self._select is not None:
                value = attributes.get("value", "")
                if "disabled" in attributes:
                    # Offered to nobody.  A list that opens on one, "Choose one", sends nothing.
                    self._opens_on_none = self._opens_on_none or "selected" in attributes
                    return
                if self._first is None:
                    self._first = value
                if "selected" in attributes:
                    self._chosen = value
            return
        if tag == "fieldset":
            self._fieldsets.append("disabled" in attributes)
        name = attributes.get("name", "")
        if not name or "disabled" in attributes:
            return
        if tag == "input":
            kind = attributes.get("type", "text")
            # A ticked box or radio that states no value submits ``on``, which is
            # what a browser sends; an empty string is what a door reads as unticked.
            value = attributes.get(
                "value", "on" if kind in {"checkbox", "radio"} else "",
            )
            # **What this control COULD send.**  A checkbox or radio sends its
            # own value or nothing, so the pair is what a browser can produce;
            # any other field carries whatever the owner types, so only the
            # name is fixed.
            self.offerable.add(
                (name, value) if kind in {"checkbox", "radio"}
                else (name, None)
            )
            if kind in {"checkbox", "radio"} and "checked" not in attributes:
                return
            if not any(self._fieldsets):
                self.fields.append((name, value))
        elif tag == "select":
            self.offerable.add((name, None))
            self._select, self._first, self._chosen = name, None, None

    def handle_endtag(self, tag):
        """Close a fieldset, or a select, on its first option if none was set."""
        if tag == "fieldset" and self._fieldsets:
            self._fieldsets.pop()
        if tag == "select" and self._select is not None:
            chosen = self._chosen
            if chosen is not None or not self._opens_on_none:
                self.fields.append(
                    (self._select, self._first or "" if chosen is None else chosen),
                )
            self._select = self._first = self._chosen = None
            self._opens_on_none = False


#: Tags that never carry an end tag, so a reader counting open elements must not
#: count them.  **Without this the counter only ever goes up**: ``<input>`` is
#: the most common tag in these fragments and every one of them left the
#: subtree looking one level deeper than it was, so the trigger element never
#: appeared to close and everything after it read as inside.  Measured by
#: mutation 2026-08-30 -- the case using :class:`_TriggerSubtreeReader` passed
#: with the consent box on either side of the boundary.  :class:`_FormsReader`
#: keeps its stack of open elements by the same list.
_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})


class _TriggerSubtreeReader(HTMLParser):
    """Collect the control names inside the element that carries ``hx-trigger``.

    Plan step ``bank_import:X-gj-1b``.  **Containment is a DEPTH question and
    string indices cannot answer it.**  A first version of the case that uses
    this sliced from the tag carrying ``hx-trigger`` to the next ``</div>``,
    which closes whichever nested element came first -- so the slice stopped
    long before the consent control and the assertion passed whatever the
    markup said.  Measured by mutation on 2026-08-30: moving the consent box
    back inside the trigger left the case GREEN.

    This tracks the open-element depth instead, so what it reports is the
    element's real subtree.
    """

    def __init__(self):
        super().__init__()
        self.inside = set()
        self._depth = None

    def handle_starttag(self, tag, attrs):
        """Open a tag, arming on the one that carries ``hx-trigger``."""
        attributes = dict(attrs)
        if self._depth is not None:
            name = attributes.get("name")
            if name:
                self.inside.add(name)
            if tag not in _VOID:
                self._depth += 1
        elif "hx-trigger" in attributes and tag not in _VOID:
            self._depth = 0

    def handle_endtag(self, tag):
        """Close a tag, disarming when the trigger's own element closes."""
        if self._depth is None:
            return
        if self._depth == 0:
            self._depth = None
        else:
            self._depth -= 1


def controls_inside_the_trigger(fragment):
    """Return the control names inside the element carrying ``hx-trigger``.

    Args:
        fragment: The rendered fragment, as text.

    Returns:
        The set of ``name`` attributes in that element's subtree.

    Raises:
        AssertionError: When the fragment carries no ``hx-trigger`` at all,
            which would make every containment claim over it vacuous.
    """
    assert "hx-trigger" in fragment, (
        "this fragment carries no hx-trigger, so nothing about what its "
        "subtree contains can be graded"
    )
    reader = _TriggerSubtreeReader()
    reader.feed(fragment)
    return reader.inside


def reconcile_form_fields(page):
    """Return what every control of a page or fragment would submit, verbatim.

    Args:
        page: The rendered page or body, as text.

    Returns:
        A list of ``(name, value)`` pairs, repeats kept and in document order.
    """
    reader = ReconcileFormReader()
    reader.feed(page)
    return reader.fields


@dataclass(frozen=True)
class _ScrapedForm:
    """One form on a page: its tag's attributes, the ids around it, what it posts.

    Attributes:
        attributes: The ``<form>`` tag's attributes.
        around: The form's own id, then the id of every element enclosing it,
            innermost first; elements with no id are left out.
        fields: What a browser submits from it, by
            :class:`ReconcileFormReader`'s rules: ``(name, value)`` pairs,
            repeats kept, in document order.
    """

    attributes: dict[str, str]
    around: tuple[str, ...]
    fields: tuple[tuple[str, str], ...]

    def described(self, attribute: str) -> str:
        """Return the form as a refusal lists it: its *attribute* and its ids."""
        return f"{attribute}={self.attributes.get(attribute)!r} inside {list(self.around)}"


class _FormsReader(HTMLParser):
    """Split a page into its forms, each with the ids of the elements around it.

    **ruling#4560** (task#4191).  It replaced ``_OneFormReader``,
    which collected from every form whose attribute merely CONTAINED the
    action into one list: the card's page draws a form per short statement,
    all posting to the one door, so two of them read as one payload no
    browser can send (the door reads the first value of each repeated name,
    and a case's ``dict`` the last).  Plan step ``bank_import:X-gj-1b`` had
    made it for a page of two forms with different actions.

    **Containment is read off a stack of open elements**, as
    :class:`_TriggerSubtreeReader` reads its subtree, never off string
    indices: a void tag opens nothing, and an end tag closes the innermost
    open element of its name with any left open inside it.

    **A form opened inside another is refused**: HTML allows none, and a
    browser drops the inner tag, its controls posting with the outer form, so
    no reading of that page as two forms is what a browser sends.
    """

    def __init__(self):
        super().__init__()
        self.forms: list[_ScrapedForm] = []
        self._open: list[tuple[str, str | None]] = []
        self._form: tuple[dict[str, str], tuple[str, ...], ReconcileFormReader] | None = None

    def handle_starttag(self, tag, attrs):
        """Open a form, or hand a control inside one to its reader."""
        attributes = dict(attrs)
        if tag == "form":
            assert self._form is None, (
                f"a form opens inside the form {self._form[0]!r}, which HTML "
                f"does not allow: a browser drops the inner tag {attributes!r}"
            )
            own = attributes.get("id")
            enclosing = tuple(
                found for _name, found in reversed(self._open) if found
            )
            self._form = (
                attributes,
                (own, *enclosing) if own else enclosing,
                ReconcileFormReader(),
            )
        elif self._form is not None:
            self._form[2].handle_starttag(tag, attrs)
        if tag not in _VOID:
            self._open.append((tag, attributes.get("id")))

    def handle_endtag(self, tag):
        """Close a form, or let its reader close a select."""
        if tag == "form":
            self._finish()
        elif self._form is not None:
            self._form[2].handle_endtag(tag)
        if tag in _VOID:
            return
        for depth in range(len(self._open) - 1, -1, -1):
            if self._open[depth][0] == tag:
                del self._open[depth:]
                return

    def close(self):
        """Read what is left, and keep a form the page never closed.

        A browser ends an unclosed form with the document, so its controls to
        the end are what it posts.
        """
        super().close()
        self._finish()

    def _finish(self):
        """Keep the form being read, if one is open."""
        if self._form is None:
            return
        attributes, around, controls = self._form
        self.forms.append(_ScrapedForm(attributes, around, tuple(controls.fields)))
        self._form = None


def form_fields(page, action, *, attribute="action", within=None):
    """Return what a browser would submit from ONE form on *page*.

    **ruling#4560**: a browser submits the one form pressed, so this
    reads exactly one, and refuses where the page holds none or several that
    the arguments name, rather than merging them or taking the first.  Where
    several forms post to one door (the card's page draws one per short
    statement), *within* names the one pressed by the element around it,
    which leaves what that form posts, its ``due_on`` among it, a fact the
    case can check rather than the key it was picked by.

    Args:
        page: The rendered page or body, as text.
        action: The whole value of the form's *attribute*, as the page
            renders it: matched whole, since ``/templates/5`` is a part of
            ``/templates/5/archive``.
        attribute: The form attribute that names it -- ``action`` for a
            plain form, ``hx-patch`` for the grid popover's HTMX form (plan
            step ``balance:X-bi-7b``, whose door tests post what that card
            renders).
        within: The id of the form or of an element around it, naming which
            of several forms with that *action*; ``None`` where the page holds
            one.

    Returns:
        Its ``(name, value)`` pairs, repeats kept, in document order.

    Raises:
        AssertionError: When no form, or more than one, has that *action*
            (inside *within*, where it is named), listing every form on the
            page: none would make every assertion over the result vacuous,
            and several would be a payload no browser sends.
    """
    reader = _FormsReader()
    reader.feed(page)
    reader.close()
    matched = [
        form for form in reader.forms
        if form.attributes.get(attribute) == action
        and (within is None or within in form.around)
    ]
    assert len(matched) == 1, (
        f"{len(matched)} forms on this page have {attribute}={action!r}"
        + ("" if within is None else f" inside id={within!r}")
        + ", and a browser submits exactly one"
        + (", so name it with within=, the id of an element around it"
           if len(matched) > 1 else "")
        + ". The page's forms: "
        + ("; ".join(form.described(attribute) for form in reader.forms) or "none")
    )
    return list(matched[0].fields)


def reconcile_offerable(page):
    """Return every control a page rendered, pressed or not.

    The universe a browser's submission is drawn from, as
    :attr:`ReconcileFormReader.offerable` builds it: ``(name, value)`` for a
    checkbox or radio, which can only ever send its own value, and
    ``(name, None)`` for a field whose value the owner supplies.

    Args:
        page: The rendered page or body, as text.

    Returns:
        The set.
    """
    reader = ReconcileFormReader()
    reader.feed(page)
    return reader.offerable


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
