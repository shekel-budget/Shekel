"""The Reconcile page as a browser holds it: what its lines say, and what a press of one sends.

step#7759.  Every answer on the page is a form of its own, so what a press sends is that form's
controls as the page drew them, with what its owner typed, and nothing else.  A payload written
by hand agrees with the template about a mistake as readily as about the truth, so a case here
says which line and which button, and this reads the rest off the page.

With script a press is answered with the lines it pressed, and without it with a page
(:meth:`BankPage.press`'s *script*).  Either is a :class:`BankPage`, read the same way.  The list
of his items under *On my grid already* is fetched when he looks at it (:meth:`BankPage.look`),
and what comes back stands where it would in the browser, inside the line's own form.
"""

from dataclasses import dataclass
from functools import cached_property

from flask import url_for
from flask.testing import FlaskClient
from werkzeug.datastructures import MultiDict

from tests._form_controls import BrowserHoldsThePress
from tests.figures.page import Element, parsed

#: What an ``<input>`` of these types sends only while it is ticked.
_TICKED = frozenset({"checkbox", "radio"})

#: What a form sends, or is sent by.
_CONTROLS = frozenset({"input", "select", "textarea", "button"})


@dataclass(frozen=True)
class _Control:
    """One control of a page: its element, the form it is sent with, and whether it is off."""

    element: Element
    form: "str | int | None"
    is_off: bool

    @property
    def name(self) -> "str | None":
        """The name it is sent under."""
        return self.element.attributes.get("name")

    @property
    def value(self) -> str:
        """The value it holds as drawn: a list's is its picked option's, else its first's."""
        attributes = self.element.attributes
        if self.element.tag != "select":
            return attributes.get("value") or ("on" if self.is_a_tick else "")
        options = self.options
        picked = [one for one in options if "selected" in one.attributes] or options[:1]
        return picked[0].attributes.get("value", "") if picked else ""

    @property
    def options(self) -> "list[Element]":
        """A list's options, in order."""
        return [one for one in _all(self.element) if one.tag == "option"]

    @property
    def is_a_tick(self) -> bool:
        """Whether it is a box or one of several to choose between."""
        return self.element.attributes.get("type") in _TICKED

    @property
    def is_ticked(self) -> bool:
        """Whether it is drawn ticked."""
        return "checked" in self.element.attributes


@dataclass(frozen=True)
class BankPage:
    """A drawn Reconcile page, or the lines a press was answered with.

    Attributes:
        client: Who is looking at it.
        html: What the browser was last sent.
        status: That response's status.
        fetched_into: The page a list of his items was fetched into, and the element it took the
            place of, or ``None`` for a page as the server drew it.
    """

    client: FlaskClient
    html: str
    status: int
    fetched_into: "tuple[Element, Element] | None" = None

    @classmethod
    def opened(cls, client, account, **asked) -> "BankPage":
        """Return the page of *account* as a GET draws it.

        Args:
            client: The signed-in client.
            account: Whose statement.
            **asked: The query arguments of its address.
        """
        return cls.answering(client, client.get(
            url_for("accounts.statement_reconcile", account_id=account.id, **asked),
        ))

    @classmethod
    def answering(cls, client, response) -> "BankPage":
        """Return what *response* drew."""
        return cls(client, response.get_data(as_text=True), response.status_code)

    @cached_property
    def tree(self) -> Element:
        """The page's elements, which must nest, each label being some control's.

        A label of none does nothing when he presses it, and nothing says so.
        """
        drawn = parsed(self.html)
        if self.fetched_into is not None:
            page, place = self.fetched_into
            drawn = _with(page, place, drawn)
        idle = _labels_of_nothing(drawn)
        assert not idle, f"labels of no control: {idle}"
        return drawn

    def ids(self, name: str) -> "list[int]":
        """Return the bank lines in the list called *name*, in the page's order."""
        return [
            int(one.attributes["id"].removeprefix("line-"))
            for one in _all(self.tree)
            if one.tag == "li" and "bank-line" in one.classes
            and one.attributes.get("data-list") == name
        ]

    def named(self, name: str) -> Element:
        """Return the one element whose id is *name*, failing where there are more or none."""
        found = [one for one in _all(self.tree) if one.attributes.get("id") == name]
        assert len(found) == 1, f"{len(found)} elements have the id {name!r}"
        return found[0]

    def line(self, line_id: int) -> Element:
        """Return one bank line of the page."""
        return self.named(f"line-{line_id}")

    def says(self, line_id: int) -> str:
        """Return everything one line says, open or folded."""
        return self.line(line_id).text()

    def row(self, line_id: int) -> str:
        """Return what one line says before anything on it is opened."""
        (row,) = self.line(line_id).inside("bank-row")
        return row.text()

    def refusals(self, line_id: int) -> "list[str]":
        """Return why the last press of one line was refused, as the line says it."""
        return [one.text() for one in self.line(line_id).inside("bank-refusal")]

    def buttons(self, line_id: int) -> "list[str]":
        """Return the words of every button of one line that sends an answer, in order."""
        return [
            _words(one) for one in _all(self.line(line_id))
            if one.tag == "button" and one.attributes.get("type", "submit") == "submit"
        ]

    def offers(self, line_id: int, name: str) -> "dict[str, str]":
        """Return what the list named *name* on one line offers: each value by its words."""
        within = {id(one) for one in _all(self.line(line_id))}
        (picker,) = [
            one for one in self._controls
            if one.name == name and one.element.tag == "select" and id(one.element) in within
        ]
        return {
            one.text(): one.attributes["value"] for one in picker.options
            if one.attributes["value"]
        }

    def boxes(self, line_id: int, name: str) -> "list[str]":
        """Return the value of each box or choice named *name* on one line he may tick."""
        within = {id(one) for one in _all(self.line(line_id))}
        return [
            one.value for one in self._controls
            if one.name == name and one.is_a_tick and not one.is_off and id(one.element) in within
        ]

    def ticked(self, line_id: int, name: str) -> "list[str]":
        """Return the value of each box or choice named *name* on one line drawn ticked."""
        return [one.value for one in self._ticks(line_id, name) if one.is_ticked]

    def choices(self, line_id: int, name: str) -> "dict[str, str]":
        """Return what each choice named *name* on one line says, by what picking it sends.

        One he may not pick is among them, with why.
        """
        labels = {
            one.attributes["for"]: one.text() for one in _all(self.line(line_id))
            if one.tag == "label" and "for" in one.attributes
        }
        return {
            one.value: labels[one.element.attributes["id"]] for one in self._ticks(line_id, name)
        }

    def _ticks(self, line_id: int, name: str) -> "list[_Control]":
        """Return one line's boxes and choices named *name*, off or not."""
        within = {id(one) for one in _all(self.line(line_id))}
        return [
            one for one in self._controls
            if one.name == name and one.is_a_tick and id(one.element) in within
        ]

    def look(self, line_id, *, typed=None, account=None) -> "BankPage":
        """Fetch the list of his items one line could be, as looking at it does.

        It sends the line's own form with what was *typed* in it, and the account picked under
        *Transfer*.  Nothing holds it back: only a press asks that a box be filled.

        Args:
            line_id: The line.
            typed: As :meth:`press` takes it: a search, or the items left ticked.
            account: The account picked under *Transfer* since the page was drawn, if one was.

        Returns:
            The page with the list in it, or with why it was refused.
        """
        (place,) = self.line(line_id).inside("bank-items")
        (asks,) = [one for one in (place, *_all(place)) if "hx-post" in one.attributes]
        form = next(one.form for one in self._controls if one.name == f"act-{line_id}"
                    and id(place) in {id(held) for held in _all(self._forms[one.form])})
        elsewhere = [
            (one.name, one.value if account is None else str(account)) for one in self._controls
            if one.name == f"other_account-{line_id}"
        ]
        response = self.client.post(
            asks.attributes["hx-post"],
            data=MultiDict(self._filled(form, dict(typed or {}), holds=False) + elsewhere),
            headers={"HX-Request": "true"},
        )
        return BankPage(
            self.client, response.get_data(as_text=True), response.status_code,
            fetched_into=(self.tree, place),
        )

    def pick_account(self, line_id: int, account_id) -> "BankPage":
        """Pick an account under one line's *Transfer*, and put what that asks under the list."""
        name, asked = f"other_account-{line_id}", f"transfer-question-{line_id}"
        (picker,) = [one for one in self._controls if one.name == name]
        response = self.client.post(
            picker.element.attributes["hx-post"],
            data=MultiDict(self._filled(picker.form, {name: account_id}, holds=False)),
            headers={"HX-Request": "true"},
        )
        return BankPage(
            self.client, f'<div id="{asked}">{response.get_data(as_text=True)}</div>',
            response.status_code, fetched_into=(self.tree, self.named(asked)),
        )

    def tick(self, name, line_id) -> "BankPage":
        """Tick the item called *name* in a list :meth:`look` fetched, and return it redrawn."""
        ticked = [one.value for one in self._items(line_id) if one.is_ticked]
        return self.look(
            line_id, typed={f"rows-{line_id}": [*ticked, self.items(line_id)[name]]},
        )

    def items(self, line_id: int) -> "dict[str, str]":
        """Return what each item in one line's list sends when it is ticked, by its name."""
        return {one.name: one.value for one in self._items(line_id)}

    def _items(self, line_id: int) -> "list[_Item]":
        """Return his items in one line's list, in order."""
        return [_Item(one) for one in self.line(line_id).inside("bank-item")]

    def press(self, words, line_id=None, *, typed=None, script=True) -> "BankPage":
        """Press one button, and return what it was answered with.

        Args:
            words: What the button says, without what stands under its name in small.
            line_id: The line it is on, or ``None`` for the page's own.
            typed: What its owner changed first, by the control's name: a box's text, a list's
                pick, or the values left ticked of the boxes sharing a name.
            script: Whether the page's script sends it, or htmx.

        Returns:
            The :class:`BankPage` it was answered with.

        Raises:
            BrowserHoldsThePress: When a control that must hold something holds nothing.
        """
        door, posted = self.sent(words, line_id, typed=typed, script=script)
        return self.answering(self.client, self.client.post(
            door, data=MultiDict(posted), headers={"HX-Request": "true"} if script else {},
        ))

    def sent(self, words, line_id=None, *, typed=None, script=True):
        """Return ``(address, fields)``: what a press of one button sends, and where.

        Args:
            words: As :meth:`press` takes it.
            line_id: Likewise.
            typed: Likewise.
            script: Likewise.
        """
        within = self.tree if line_id is None else self.line(line_id)
        held = {id(one.element): one for one in self._controls}
        pressed = [
            one for one in _all(within)
            if one.tag == "button" and _words(one) == words
            and one.attributes.get("type", "submit") == "submit"
        ]
        assert len(pressed) == 1, f"{len(pressed)} buttons say {words!r}, and he presses one"
        button = held[id(pressed[0])]
        fields = self._filled(button.form, dict(typed or {}))
        if button.name is not None:
            fields.append((button.name, button.value))
        sends = self._forms[button.form].attributes
        return sends.get("hx-post", sends["action"]) if script else sends["action"], fields

    def _filled(self, form, typed, *, holds=True) -> "list[tuple[str, str]]":
        """Return what the controls of one form send, with what was *typed* in them.

        Args:
            form: Which form.
            typed: What its owner changed, by name; every name must be one the form has.
            holds: Whether a control that must hold something is held to it.
        """
        controls = [
            one for one in self._controls
            if one.form == form and one.name and not one.is_off and one.element.tag != "button"
        ]
        unknown = typed.keys() - {one.name for one in controls}
        assert not unknown, f"the form has no {sorted(unknown)} to type in"
        fields, wanting = [], {}
        for one in controls:
            values = _values(one, typed)
            fields += [(one.name, value) for value in values]
            if "required" in one.element.attributes:
                wanting.setdefault(one.name, []).append(any(values))
        empty = sorted(name for name, answers in wanting.items() if not any(answers))
        if holds and empty:
            raise BrowserHoldsThePress(f"{empty} must hold something")
        return fields

    @cached_property
    def _forms(self) -> "dict[str | int, Element]":
        """Every form of the page, by its id, or by itself where it has none."""
        return {
            one.attributes.get("id") or id(one): one
            for one in _all(self.tree) if one.tag == "form"
        }

    @cached_property
    def _controls(self) -> "list[_Control]":
        """Every control of the page, in its order."""
        return list(_controls_in(self.tree, None, False))


@dataclass(frozen=True)
class _Item:
    """One of his items in the list a line could be."""

    element: Element

    @property
    def name(self) -> str:
        """What it is called."""
        return next(self.element.inside("bank-item-name")).text()

    @property
    def _box(self) -> Element:
        """Its tick box."""
        return next(one for one in _all(self.element) if one.tag == "input")

    @property
    def value(self) -> str:
        """What its tick sends."""
        return self._box.attributes["value"]

    @property
    def is_ticked(self) -> bool:
        """Whether it is drawn ticked."""
        return "checked" in self._box.attributes


def _with(element, place, drawn) -> Element:
    """Return *element* with what *drawn* holds where *place* stood in it, itself unchanged."""
    held = []
    for one in element.held:
        if one is place:
            held.extend(drawn.held)
        else:
            held.append(one if isinstance(one, str) else _with(one, place, drawn))
    return Element(element.tag, element.attributes, held)


def _all(element):
    """Yield every element inside *element*, at any depth, in the page's order."""
    for child in element.children:
        yield child
        yield from _all(child)


def _labels_of_nothing(page) -> "list[str]":
    """Return what each label of *page* says that neither names a control nor holds one."""
    controls = [one for one in _all(page) if one.tag in _CONTROLS]
    named = {one.attributes.get("id") for one in controls}
    return [
        one.text() for one in _all(page)
        if one.tag == "label" and not (
            one.attributes["for"] in named if "for" in one.attributes
            else any(held.tag in _CONTROLS for held in _all(one))
        )
    ]


def _words(button) -> str:
    """Return what a button says, without the small words that say what it does.

    The shared Yes holds what it says once a line is taken out of it too, which the stylesheet
    shows in place of the rest.
    """
    said = [
        held if isinstance(held, str)
        else "" if held.tag == "small" or "bank-the-others" in held.classes
        else held.text()
        for held in button.held
    ]
    return " ".join("".join(said).split())


def _controls_in(element, form, is_off):
    """Yield each control inside *element*, knowing the form and the fieldsets around it.

    Args:
        element: The element.
        form: The form it stands in, or ``None``.
        is_off: Whether a fieldset around it is turned off.
    """
    for child in element.children:
        attributes = child.attributes
        inside = (attributes.get("id") or id(child)) if child.tag == "form" else form
        off = is_off or "disabled" in attributes
        if child.tag in _CONTROLS:
            yield _Control(child, attributes.get("form", inside), off)
        yield from _controls_in(child, inside, off)


def _values(control, typed) -> "list[str]":
    """Return what one control sends: nothing, or its one value.

    Args:
        control: The control.
        typed: What its owner changed, by name.  A pick must be one the list offers, and a tick
            one of the boxes drawn.
    """
    if control.is_a_tick:
        ticked = (
            control.value in typed[control.name] if control.name in typed else control.is_ticked
        )
        return [control.value] if ticked else []
    if control.name not in typed:
        return [control.value]
    value = str(typed[control.name])
    if control.element.tag == "select":
        assert value in [one.attributes.get("value", "") for one in control.options], (
            f"{control.name} offers no {value!r}"
        )
    return [value]
