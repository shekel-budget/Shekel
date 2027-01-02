"""The reader of what a rendered form posts, as a browser posts it.

Moved out of ``tests/_test_helpers.py`` (task#3125), which was over the
1,000-line ceiling (ruling R-IR), so the reader can grow beside the tests that
read it.  :func:`rendered_form_controls` is what a route test posts instead of
a hand-picked payload; :class:`FormControls` is the parser, which a package
that needs a browser's other rules subclasses
(``tests/test_routes/test_template_amount_history/_helpers.py``).
:func:`press` takes a full-edit popup and a button's words instead, and builds
what pressing that button sends (step#5160).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

from werkzeug.datastructures import MultiDict


#: What a select is left on that opens on a disabled option: nothing it would post.
_NOTHING_PICKED = object()


class FormControls(HTMLParser):
    """Every control of the ONE form posting to *action*, as a browser submits it.

    Repeated names (the stub form's one-off rows) keep every value in order;
    an ``<input>`` submits its ``value`` and a ``<select>`` its ``selected``
    option, else its first that is not disabled, and a select with no option,
    or opened on a disabled one ("Choose one"), submits nothing.  A checkbox or
    radio submits its ``value`` (``on`` when it states none) only while
    ``checked``, and every one, checked or not, is listed in
    :attr:`choices`, so a test can tick one the form renders and never one it
    does not (task#3125, the raise form's Recur box and end-year
    answer).  A control without a name submits nothing.  It reads only those
    shapes: any other control inside the form -- an input of any type but
    hidden, text, number, date, checkbox or radio, a ``<textarea>``, a named
    button, a disabled input, a disabled or multiple select, an option of a
    named select that has no ``value``
    (a browser posts such an option's text), or a disabled ``<fieldset>`` or
    ``<optgroup>`` -- fails the reading loudly rather than being posted as a
    browser would not post it.  A disabled fieldset fails whole, even a
    control in its first legend, which a browser does post: the safe side.
    The reader of the pay stub form's and the stub setting's route suites
    (plan step salary:S11-c-2b, its delta review's LOW-3 and LOW-4).
    """

    #: Input types a browser posts by their ``value`` alone.
    _PLAIN_INPUTS = frozenset({"hidden", "text", "number", "date"})
    #: Input types a browser posts only while ``checked``.
    _CHECKED_INPUTS = frozenset({"checkbox", "radio"})

    def __init__(self, action):
        super().__init__()
        self.action = action
        self.controls: "dict[str, list[str]]" = {}
        #: Every checkbox's and radio's value by name, checked or not.
        self.choices: "dict[str, list[str]]" = {}
        self._inside = False
        self._select = None
        self._chosen = None

    def handle_starttag(self, tag, attrs):
        """Open the form, record an input, or read a select's options."""
        attributes = dict(attrs)
        if tag == "form":
            self._inside = attributes.get("action") == self.action
        elif self._inside and tag in ("textarea", "button") and attributes.get("name"):
            raise AssertionError(f"the reader does not post a named <{tag}>")
        elif self._inside and tag in ("fieldset", "optgroup") and "disabled" in attributes:
            raise AssertionError(f"the reader does not post a disabled <{tag}>")
        elif self._inside and tag == "input" and attributes.get("name"):
            kind = attributes.get("type", "text")
            if kind in self._CHECKED_INPUTS and "disabled" not in attributes:
                self._read_checked_input(attributes)
                return
            if kind not in self._PLAIN_INPUTS or "disabled" in attributes:
                raise AssertionError(f"the reader does not post {attributes}")
            self.controls.setdefault(attributes["name"], []).append(attributes.get("value") or "")
        elif self._inside and tag == "select":
            if "disabled" in attributes or "multiple" in attributes:
                raise AssertionError(f"the reader does not post {attributes}")
            self._select, self._chosen = attributes.get("name"), None
        elif self._select is not None and tag == "option":
            if "value" not in attributes:
                raise AssertionError(f"the reader does not post the option {attributes}")
            if "disabled" in attributes:
                # A browser offers it to nobody, and opens the list on one only where the page
                # says to: "Choose one", which posts nothing.
                self._chosen = _NOTHING_PICKED if "selected" in attributes else self._chosen
                return
            if self._chosen is None or "selected" in attributes:
                self._chosen = attributes["value"]

    def _read_checked_input(self, attributes):
        """List a checkbox or radio among the choices, and post it if checked."""
        value = attributes.get("value", "on")
        self.choices.setdefault(attributes["name"], []).append(value)
        if "checked" in attributes:
            self.controls.setdefault(attributes["name"], []).append(value)

    def handle_endtag(self, tag):
        """Close a select, submitting its choice, or close the form."""
        if tag == "select" and self._select is not None:
            if self._chosen not in (None, _NOTHING_PICKED):
                self.controls.setdefault(self._select, []).append(self._chosen)
            self._select = None
        elif tag == "form":
            self._inside = False


def rendered_form_controls(html, action):
    """What the form posting to *action* submits, read off the rendered *html*.

    A route test posts this rather than a hand-picked payload, so a control
    the template renders is posted as a browser posts it.

    Args:
        html: A rendered page.
        action: The form's ``action``, as the page renders it.

    Returns:
        ``{name: [value, ...]}``, a repeated name's values in order.
    """
    reader = FormControls(action)
    reader.feed(html)
    assert reader.controls, f"no form posts to {action}"
    return reader.controls


def rendered_form_choices(html, action):
    """The checkboxes and radios of the form posting to *action*, checked or not.

    The half of a form :func:`rendered_form_controls` cannot show: a browser
    posts an unticked box as nothing, so a test that ticks one asks this
    first that the form renders it, with the value it would post.

    Args:
        html: A rendered page.
        action: The form's ``action``, as the page renders it.

    Returns:
        ``{name: [value, ...]}``: each box's value, a radio group's in order.
    """
    reader = FormControls(action)
    reader.feed(html)
    assert reader.controls, f"no form posts to {action}"
    return reader.choices


class EnabledFormControls(FormControls):
    """The shared form reader, leaving out a disabled control as a browser does.

    A browser posts no disabled ``<input>`` or ``<select>``, and some edit
    forms render them: a loan's standing payment's destination (ruling
    **R-R76**) and the recurrence controls the loan locks, and a card's
    worked-out payment's destination (task#4046).  :class:`FormControls`
    fails on any disabled control rather than model one.  This models those
    two shapes exactly: the control is not posted, and nor are a disabled
    select's options.  A disabled ``<fieldset>`` or ``<optgroup>`` still
    fails, since a browser's rule there has an exception (a fieldset's first
    legend) these forms do not need.  Moved here from
    ``tests/test_routes/test_template_amount_history/_helpers.py`` when a
    second package came to read it (task#4046).
    """

    def handle_starttag(self, tag, attrs):
        """Skip a disabled input or select in the form; read the rest as the shared one does."""
        if self._inside and tag in ("input", "select") and "disabled" in dict(attrs):
            return
        super().handle_starttag(tag, attrs)


def enabled_form_controls(html, action):
    """What the form posting to *action* submits, read off *html*, disabled controls left out.

    Args:
        html: A rendered page.
        action: The form's ``action``, as the page renders it.

    Returns:
        ``{name: [value, ...]}``, a repeated name's values in order.
    """
    reader = EnabledFormControls(action)
    reader.feed(html)
    assert reader.controls, f"no form posts to {action}"
    return reader.controls


class BrowserHoldsThePress(AssertionError):
    """A required box is empty, or a box is outside its bounds: the press sends nothing."""


@dataclass(frozen=True)
class Press:
    """What one press of a popup's button sends.

    Attributes:
        method: The client's method, ``patch`` for a popup's form.
        door: The URL.
        posted: ``{name: [value, ...]}``, a repeated name's values in order.
    """

    method: str
    door: str
    posted: "dict[str, list[str]]"

    def send(self, client, headers=None):
        """Send the press through *client*, with what the page's script adds, if anything."""
        return getattr(client, self.method)(
            self.door, data=MultiDict(self.posted), headers=headers,
        )


class _Presses(HTMLParser):
    """Every button of a page that sends a form, in page order: its form, name, value and words.

    A submit, and a button that names a form and carries a request of its own
    (the paid page's Undo, step#6229): htmx sends the form's values with that
    request, and checks none of its boxes.  A button's form is the one its
    ``form`` attribute names, else the one it stands in.  A disabled one is left
    out, as a browser presses none.  A submit with ``formnovalidate`` is never
    held for what a box holds.  A button of an icon alone says its ``aria-label``.  What
    stands under a button's name in a ``<small>`` says what it does, and is not its name.
    """

    def __init__(self):
        super().__init__()
        self.found: "list[dict]" = []
        self._form = None
        self._open = None
        self._explains = False

    def handle_starttag(self, tag, attrs):
        """Follow the form a button stands in, and open a submit."""
        attributes = dict(attrs)
        self._explains = self._explains or tag == "small"
        if tag == "form":
            self._form = attributes.get("id")
        elif tag == "button" and "disabled" not in attributes:
            submits = attributes.get("type", "submit") == "submit"
            if not submits and not {"form", "hx-patch"} <= attributes.keys():
                return
            self._open = {
                "form": attributes.get("form", self._form), "says": "",
                "label": attributes.get("aria-label", ""),
                "name": attributes.get("name"), "value": attributes.get("value", ""),
                "submits": submits, "holds": submits and "formnovalidate" not in attributes,
                "door": None if submits else attributes["hx-patch"],
            }
            self.found.append(self._open)

    def handle_data(self, data):
        """Add to what the open button says."""
        if self._open is not None and not self._explains:
            self._open["says"] = " ".join(f"{self._open['says']} {data}".split())

    def handle_endtag(self, tag):
        """Close a button, what it explains, or a form."""
        if tag == "small":
            self._explains = False
        elif tag == "button":
            if self._open is not None:
                self._open["says"] = self._open["says"] or self._open["label"]
            self._open = None
        elif tag == "form":
            self._form = None


class _Held:
    """What a popup's boxes ask for before the browser sends a press.

    Attributes:
        boxes: Each box that is ``required`` or has bounds, by name, as it was drawn.
    """

    def __init__(self):
        """Start with no box read."""
        self.boxes: "dict[str, dict[str, str | None]]" = {}
        #: The answers that wait for Paid, and the Yeses that are one.
        self._waits_for_paid: "set[str]" = set()
        self._marks_paid: "set[tuple[str, str]]" = set()

    def read(self, attributes):
        """Take in one box as the popup draws it."""
        if "data-held-by-paid" in attributes:
            self._waits_for_paid.add(attributes["name"])
        if "data-marks-paid" in attributes:
            self._marks_paid.add((attributes["name"], attributes["value"]))
        if attributes.keys() & {"required", "min", "max"}:
            self.boxes[attributes["name"]] = attributes

    def marks_paid(self, controls):
        """Whether an answer in *controls* is a Yes that marks the transfer Paid."""
        return any(says in controls.get(name, []) for name, says in self._marks_paid)

    def hold(self, controls, pressed):
        """Refuse to send *controls* where a browser would ask for a box to be put right.

        *pressed* is the value of the button pressed.
        """
        pays = pressed == "paid" or self.marks_paid(controls)
        required = {name for name, box in self.boxes.items() if "required" in box}
        required = (required - self._waits_for_paid) | (self._waits_for_paid if pays else set())
        empty = {name for name in required if not any(controls.get(name, []))}
        if empty:
            raise BrowserHoldsThePress(f"the browser asks for {sorted(empty)} first")
        outside = {
            name for name in self.boxes
            if any(self._is_outside(name, value) for value in controls.get(name, []))
        }
        if outside:
            raise BrowserHoldsThePress(f"{sorted(outside)} is outside the bounds its box states")

    def _is_outside(self, name, value):
        """Whether *value* is past the ``min`` or ``max`` of the box *name*, an empty one never."""
        box = self.boxes[name]
        read = Decimal if box.get("type") == "number" else date.fromisoformat
        return bool(value) and (
            bool(box.get("min")) and read(value) < read(box["min"])
            or bool(box.get("max")) and read(value) > read(box["max"])
        )


class _Fieldsets:
    """The fieldsets a popup's control stands in, and which of them are shut to it."""

    def __init__(self, typed):
        """Start in none; *typed* is what a test types, by a box's name."""
        self._typed = typed
        #: Of each open here, innermost last: whether it is shut, and whether a Change
        #: button opens it.
        self._here: "list[tuple[bool, bool]]" = []
        #: The ids of those a Change button read so far opens.
        self._changeable: "set[str | None]" = set()

    def enter(self, attributes, is_opened, *, gives_way):
        """Go into one, saying whether what is typed has a script open it, or shut it."""
        behind_change = "id" in attributes and attributes["id"] in self._changeable
        follows = attributes.keys() & {"data-shown-by", "data-asks-payer"}
        self._here.append((
            gives_way
            or bool(follows or "disabled" in attributes) and not behind_change and not is_opened,
            behind_change,
        ))

    def leave(self):
        """Come out of the innermost."""
        self._here.pop()

    def shut(self, attributes):
        """Whether the control drawn with *attributes* here is shut.

        One behind a Change button is open only to a test that types in it.  A Change button
        itself is noted as it is read, and stands above the fieldset it opens.
        """
        self._changeable.add(attributes.get("data-changes-answer"))
        return any(is_shut for is_shut, _ in self._here) or (
            any(behind_change for _, behind_change in self._here)
            and attributes.get("name") not in self._typed
        )


class _PopupControls(EnabledFormControls):
    """What a popup's form posts once *typed* is typed over what it drew.

    :class:`EnabledFormControls` by the form's ``id``, with what a popup draws
    and that reader refuses: named buttons (a button posts only when pressed,
    which :func:`press` adds), a disabled option (not offered, and a list that opens on
    one, "Choose one", posts nothing until another is picked), a control
    outside the form that names it, and the balance question's disabled
    fieldsets, one inside the other, which ``static/js/balance_question.js``
    opens and shuts: the question while the box it names holds another amount than
    it was drawn with, what a Yes gives while that Yes is chosen, and what is asked of
    the paying account while the day in the box it names is by that account's balance.
    The script also makes an answer required while the box it names holds another amount.

    The window's own box for the day is there until that amount opens the question.

    **And what ``static/js/opening_question.js`` does** (step#7251): an answer that waits for
    Paid is required while the press is one, by its button or by a Yes that marks the transfer
    Paid; and a question shut behind a Change button opens for a test that types in it.
    """

    def __init__(self, form_id, typed):
        super().__init__(action=None)
        self.typed = typed
        self.form: "dict[str, str]" = {"id": form_id}
        self.offered: "dict[str, list[str]]" = {}
        self.held = _Held()
        self._boxes: "dict[str, tuple[str, str]]" = {}
        self._fieldsets = _Fieldsets(typed)

    def handle_starttag(self, tag, attrs):
        """Read one control by the browser's rules, or pass over it."""
        attributes = dict(attrs)
        if tag == "form":
            self._inside = attributes.get("id") == self.form["id"]
            self.form = attributes if self._inside else self.form
            return
        if tag == "fieldset":
            self._fieldsets.enter(
                attributes, self._opens(attributes),
                gives_way=self._types_another(attributes.get("data-gives-way-to-amount")),
            )
            return
        if self._fieldsets.shut(attributes) or tag == "button":
            assert "selected" not in attributes, f"a browser posts no {attributes}"
            return
        if tag == "option" and "disabled" in attributes:
            super().handle_starttag(tag, attrs)
            return
        stands_in = self._inside
        if "form" in attributes:
            self._inside = attributes["form"] == self.form["id"]
        if self._inside and attributes.get("name") and "disabled" not in attributes:
            self._boxes[attributes.get("id")] = (attributes["name"], attributes.get("value"))
            if self._types_another(attributes.get("data-held-by-amount")):
                attributes = {**attributes, "required": None}
            self.held.read(attributes)
        super().handle_starttag(tag, attrs)
        self._inside = stands_in
        if tag == "option" and self._select is not None:
            self.offered.setdefault(self._select, []).append(attributes["value"])

    def handle_endtag(self, tag):
        """Close a fieldset, and the rest as the shared reader does."""
        if tag == "fieldset":
            self._fieldsets.leave()
        super().handle_endtag(tag)

    def _opens(self, attributes):
        """Whether the script has opened this fieldset, by the control it names."""
        if "data-shown-by" in attributes:
            # None where the radio stands in a question still shut, which is unread.
            return self._picks(attributes["data-shown-by"])
        if "data-asks-payer" in attributes:
            after, under = attributes.get("data-asks-after"), attributes.get("data-asks-under")
            return (
                (under is None or self._picks(under))
                and self._is_by(attributes)
                # One not read is shut: its question is answered No, or not asked.
                and (after is None or after not in self._boxes or self._picks(after))
            )
        return self._types_another(attributes.get("data-asks-of-amount"))

    def _picks(self, answer_id):
        """Whether the radio *answer_id* names is chosen as the form is sent."""
        name, says = self._boxes.get(answer_id, (None, None))
        if name in self.typed:
            return self.typed[name] == says
        return says in self.controls.get(name, [])

    def _is_by(self, attributes):
        """Whether the day in the box a payer's question names is by its balance's, if any."""
        if "data-shown-while-day" not in attributes:
            return True
        name, drawn = self._boxes.get(attributes["data-shown-while-day"], (None, None))
        day = self.typed.get(name, drawn)
        return bool(day) and day <= attributes["data-is-by"]

    def _types_another(self, amount_id):
        """Whether what is typed in the box *amount_id* names is not what it was drawn with."""
        if amount_id is None:
            return False
        name, drawn = self._boxes.get(amount_id, (None, None))
        return name in self.typed and Decimal(self.typed[name]) != Decimal(drawn)

    def with_typed(self):
        """The controls with *typed* over them, refusing what the popup does not offer."""
        controls = dict(self.controls)
        for name, value in self.typed.items():
            values = value if isinstance(value, list) else [value]
            pickable = self.offered.get(name) or (
                self.choices[name] + controls.get(name, []) if name in self.choices else None
            )
            assert name in controls or pickable, f"the popup offers no enabled {name!r}"
            assert pickable is None or set(values) <= set(pickable), (
                f"the popup's {name!r} offers {pickable}, not {values}"
            )
            controls[name] = values
        return controls


def presses_of(html):
    """Every button of a popup that sends its form, in page order (:class:`_Presses`).

    Args:
        html: The rendered popup.
    """
    buttons = _Presses()
    buttons.feed(html)
    return buttons.found


def press(html, says, **typed):
    """What pressing a popup's button sends, with *typed* typed over what it drew.

    A test names the button by its words and the boxes by their names, so it
    holds what the template emits rather than what its writer believes it does:
    a button that is no submit of the form, or a box the form leaves out, fails.

    Args:
        html: The rendered popup.
        says: The button's words, "Mark paid"; or ``None`` for Enter in a box of
            Save's form, which presses that form's first submit in the page.
        **typed: What a person put in each named box: its value, or every value
            a ticked box posts with its hidden "false".

    Returns:
        The :class:`Press`.

    Raises:
        BrowserHoldsThePress: A required box is empty, or a box is outside its bounds,
            and neither the button carries ``formnovalidate`` nor its form ``novalidate``.
        AssertionError: No one button says *says*, or the popup does not offer
            what was typed.
    """
    drawn = presses_of(html)
    named = [button for button in drawn if button["says"] == (says or "Save")]
    assert len(named) == 1, (
        f"{len(named)} buttons say {says or 'Save'!r}; the page's: {drawn}"
    )
    button = named[0] if says else next(
        found for found in drawn
        if found["submits"] and found["form"] == named[0]["form"]
    )
    reader = _PopupControls(button["form"], typed)
    reader.feed(html)
    posted = reader.with_typed()
    if button["holds"] and "novalidate" not in reader.form:
        reader.held.hold(posted, button["value"])
    if button["name"]:
        posted[button["name"]] = [*posted.get(button["name"], []), button["value"]]
    if button["door"]:
        return Press("patch", button["door"], posted)
    method = "patch" if "hx-patch" in reader.form else "post"
    return Press(method, reader.form[f"hx-{method}"], posted)


__all__ = [
    "BrowserHoldsThePress",
    "EnabledFormControls",
    "FormControls",
    "Press",
    "enabled_form_controls",
    "press",
    "rendered_form_choices",
    "rendered_form_controls",
]
