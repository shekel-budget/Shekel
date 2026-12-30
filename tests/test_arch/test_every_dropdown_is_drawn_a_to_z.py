"""Architecture test: a template draws every dropdown of names A to Z (step#6377).

The rule
--------
A dropdown of names reads A to Z, whatever its capitals, and is sorted in the loop that draws it,
with Jinja's own ``sort`` (step#6377's Decision 1).  No producer's order can do it: PostgreSQL
compares text by byte here, every capital before every small letter, and Python takes "the first"
of several of those lists.  So a loop that draws its producer's order is a dropdown nobody can find
a name in, and it looks right on any database whose names happen to arrive in order.

What this reads
---------------
Every template, laid flat: each branch of an ``if`` one after another, each loop's body once.  In
each dropdown it holds four things:

* a loop sorts, plainly (small letters among capitals, forwards), by the words its line begins
  with: one sorted by a field it does not draw is no more A to Z than one not sorted.  Fixed text
  that opens every line of a loop ("income: ") changes no order, so it is looked past;
* lines written by hand stand A to Z among themselves;
* the names come from ONE place, since two lists each A to Z are not A to Z together;
* a "choose one" line stands first, and an action ("a new envelope") apart from the names.

``render_select`` draws its own loop, so holding the macro holds every page that calls it.  A menu
is held as a select is, but its hand-written lines are all actions: the menu of jobs is a loop, and
"New profile" stands after it.

What may stay as it is
----------------------
:data:`UNSORTED` and :data:`FIRST_LINES`, each entry with its reason, and each still needed: an
entry whose loop is gone, or sorted since, fails here.  A list of dates or numbers belongs there,
April coming before January by letter.  A list of names does not.

It reads text, so it is a fence.  One macro that drew every dropdown would leave no loop here to
forget the sort; the card for it, step#6424, was dropped with the steps that add nothing for Josh
(ruling#7036), and it lists what this cannot see.  What the pages draw is
``tests/test_routes/test_every_dropdown_reads_a_to_z.py``'s.
"""

import re

import pytest
from jinja2 import Environment, nodes

from tests._dropdowns import Dropdown, Line, read_dropdowns
from tests._repo_root import REPO_ROOT

_TEMPLATES = REPO_ROOT / "app" / "templates"

_BY_DATE = "paychecks, months, years or days of a month, in the order they come"
_BY_NUMBER = "numbers, in the order they count"

#: Each loop that draws lines unsorted, as ``(template, loop)``, and why it may.
UNSORTED = {
    ("_leftover_macros.html", "start in state.starts"): _BY_DATE,
    ("_recurrence_fields.html", "option in picker.nominal_days"): _BY_DATE,
    ("_recurrence_fields.html", "option in picker.weekday_readings"): _BY_DATE,
    ("_recurrence_fields.html", "p in periods"): _BY_DATE,
    ("analytics/_income_statement.html", "p in periods"): _BY_DATE,
    ("analytics/_income_statement.html", "m in range(1, 13)"): _BY_DATE,
    ("analytics/_income_statement.html", "y in available_years"): _BY_DATE,
    ("analytics/_taxes.html", "y in available_years"): _BY_DATE,
    ("debt_strategy/dashboard.html", "i in range(debt_accounts|length)"): _BY_NUMBER,
    ("grid/_mobile_this_period.html", "p in all_periods"): _BY_DATE,
    ("grid/_transaction_full_edit.html", "p in periods"): _BY_DATE,
    ("grid/grid.html", "p in all_periods"): _BY_DATE,
    ("settings/_pay_periods_manage.html", "row in pp_periods"): _BY_DATE,
    ("templates/unplanned_form.html", "start in starts"): _BY_DATE,
    ("transfers/_transfer_full_edit.html", "p in periods"): _BY_DATE,
}

#: Each line that stands first though it posts a value, as ``(template, words)``, and why it may.
FIRST_LINES = {
    ("investment/dashboard.html", "None"): "it says there is none, as an empty first line does",
}

#: What :class:`_Flat` writes where a template prints an expression: its place in
#: ``_Flat.printed``, between two characters no template holds.
_PRINTED = re.compile("\ue000(\\d+)\ue001")
_FOR = re.compile(r"\{%-?\s*for\s+(.*?)\s*-?%\}", re.DOTALL)
_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
#: What :func:`_written_straight_in` puts for a printed expression, and for any other statement.
_PRINTS, _DECIDES = "\ue002", "\ue003"
#: A line whose words are fixed text, or none, and then what the loop prints.
_OPENS_ALIKE = re.compile(f"<option[^>]*>[^<{_PRINTS}{_DECIDES}]*{_PRINTS}")
#: Placeholders and actions, then the names together, then actions.
_NAMES_TOGETHER = re.compile("[pa]*n*a*")


class _Flat:
    """One template laid flat as HTML, with what it prints and the loops it is drawn by.

    Attributes:
        html: The template's markup.  Every tag carries ``data-loops``, the loops around it as
            places in :attr:`loops`, and every printed expression is a :data:`_PRINTED` mark.
        printed: The printed expressions.
        loops: Each loop as written (``acct in accounts|sort(attribute='name')``) and its node.
    """

    def __init__(self, source: str) -> None:
        """Lay the template *source* flat."""
        self.html = ""
        self.printed: "list[nodes.Node]" = []
        self.loops: "list[tuple[str, nodes.For]]" = []
        # The tree is walked in the source's own order, so its loops and these pair off.
        written = _FOR.findall(_COMMENT.sub("", source))
        self._written = iter(written)
        self._lay(Environment().parse(source), ())
        assert len(self.loops) == len(written), "a loop is written where the parser sees none"

    def _lay(self, node: nodes.Node, inside: "tuple[int, ...]") -> None:
        """Append what *node* draws, *inside* being the loops around it."""
        if isinstance(node, nodes.For):
            inside = (*inside, len(self.loops))
            self.loops.append((" ".join(next(self._written).split()), node))
        for child in node.iter_child_nodes():
            if isinstance(child, nodes.TemplateData):
                self.html += re.sub(
                    r"<([a-z][a-z0-9]*)\b",
                    rf'<\1 data-loops="{" ".join(map(str, inside))}"', child.data,
                )
            elif isinstance(node, nodes.Output):
                self.html += f"\ue000{len(self.printed)}\ue001"
                self.printed.append(child)
            elif isinstance(child, nodes.Stmt):
                self._lay(child, inside)

    def loops_of(self, line: Line, dropdown: Dropdown) -> "list[int]":
        """The loops that draw *line* inside *dropdown*, outermost first."""
        around = dropdown.attributes["data-loops"].split()
        return [int(place) for place in line.attributes["data-loops"].split()[len(around):]]

    def begins_with(self, line: Line, loop: nodes.For) -> str:
        """The expression *line*'s words begin with, spelled; empty where they begin with text.

        Text that opens every line *loop* draws is not a beginning: it moves none of them.
        """
        body = _written_straight_in(loop)
        alike = len(_OPENS_ALIKE.findall(body)) == body.count("<option") > 0
        mark = _PRINTED.search(line.text) if alike else _PRINTED.match(line.text)
        return _spelled(self.printed[int(mark.group(1))]) if mark else ""


def _written_straight_in(loop: nodes.For) -> str:
    """Return what *loop*'s body writes on every turn, with a mark where it prints or decides.

    What stands inside an ``if`` is left out, a mark in its place: some lines have it and some do
    not, so it can move one.
    """
    return "".join(
        "".join(
            child.data if isinstance(child, nodes.TemplateData) else _PRINTS
            for child in statement.nodes
        ) if isinstance(statement, nodes.Output) else _DECIDES
        for statement in loop.body
    )


def _spelled(expression: nodes.Node) -> str:
    """Return *expression* as a template spells it, without the filters that change no order.

    ``title`` and ``capitalize`` change capitals, which the sort ignores, and an underscore drawn
    as a space sorts before every letter as it did.  Anything but a name, or an attribute or item
    of one, is given as its node's kind, which matches no sort.
    """
    match expression:
        case nodes.Name(name=name):
            return name
        case nodes.Getattr(node=inner, attr=attribute):
            return f"{_spelled(inner)}.{attribute}"
        case nodes.Getitem(node=inner, arg=nodes.Const(value=key)):
            return f"{_spelled(inner)}.{key}"
        case nodes.Filter(name="title" | "capitalize", node=inner):
            return _spelled(inner)
        case nodes.Filter(
            name="replace", node=inner, args=[nodes.Const(value="_"), nodes.Const(value=" ")],
        ):
            return _spelled(inner)
    return type(expression).__name__


def _sorted_by(loop: nodes.For) -> "str | None":
    """Return what *loop* sorts its lines by, spelled as its body would draw it.

    ``None`` where the loop's last filter is not a plain ``sort``: with ``reverse`` or
    ``case_sensitive`` it is a sort, and not A to Z.
    """
    match loop.iter:
        case nodes.Filter(name="sort", args=[], kwargs=[]):
            return _spelled(loop.target)
        case nodes.Filter(name="sort", args=[], kwargs=[nodes.Keyword(key="attribute", value=by)]):
            field = by.as_const()
            if isinstance(loop.target, nodes.Tuple) and isinstance(field, int):
                return _spelled(loop.target.items[field])
            return f"{_spelled(loop.target)}.{field}"
    return None


def _kind(line: Line, first_lines: "set[str]") -> str:
    """Return ``p`` for a "choose one" line, ``a`` for an action, ``n`` for a name.

    A "+" line is an action whatever it posts: "+ Add new group" posts a blank, the group it asks
    for being typed in the box beside it (step#4991).  So is the line that divides a transfer
    between the names, told by its mark, ``data-splits`` (ruling#7676).  A blank "--" line is a
    "choose one" line.
    """
    if line.text.startswith("+") or "data-splits" in line.attributes:
        return "a"
    if line.attributes.get("value") == "" or line.text in first_lines:
        return "p"
    return "a" if line.text.startswith("--") else "n"


def _loop_fault(flat: _Flat, line: Line, places: "list[int]") -> "str | None":
    """Return what is wrong with the order of the loop at *places* drawing *line*, or ``None``."""
    written, loop = flat.loops[places[-1]]
    if len(places) > 1:
        return f"`for {written}` is a loop in a loop, which this test cannot judge"
    by, drawn = _sorted_by(loop), flat.begins_with(line, loop)
    if by is None:
        return f"`for {written}` does not sort what it draws"
    if by != drawn:
        return f"`for {written}` sorts by {by} and its line begins with {drawn or 'other words'}"
    return None


def _group_faults(
    flat: _Flat, dropdown: Dropdown, lines: "list[Line]", exempt: "set[str]",
    first_lines: "set[str]",
) -> "list[str]":
    """Return what keeps *lines*, one group of *dropdown*, from reading A to Z.

    An exempt loop's lines are left out, and the rest are judged as though they stood alone.

    Args:
        flat: The template.
        dropdown: The dropdown they stand in.
        lines: The lines of one ``<optgroup>``, or those outside any.
        exempt: The template's loops that may stay unsorted.
        first_lines: The template's lines that stand first though they post a value.

    Returns:
        One sentence a fault.
    """
    faults, by_hand, sources, kinds = [], [], set(), ""
    for line in lines:
        places = flat.loops_of(line, dropdown)
        if places and flat.loops[places[-1]][0] in exempt:
            continue
        if places:
            faults.append(_loop_fault(flat, line, places))
            sources.add(places[-1])
            kinds += "n"
        else:
            kinds += "a" if dropdown.is_menu else _kind(line, first_lines)
            if kinds[-1] == "n":
                by_hand.append(_PRINTED.sub("...", line.text))
    if by_hand and (sources or len(by_hand) > 1 and "..." in "".join(by_hand)):
        faults.append(f"{by_hand} stand beside names printed from elsewhere")
    elif by_hand != sorted(by_hand, key=str.lower):
        faults.append(f"{by_hand} are not A to Z")
    if len(sources) > 1:
        faults.append("two loops draw its names")
    if not _NAMES_TOGETHER.fullmatch(kinds):
        faults.append("a \"choose one\" line or an action stands among its names")
    return [fault for fault in faults if fault]


def _faults(source: str, exempt: "set[str]", first_lines: "set[str]") -> "list[str]":
    """Return every dropdown of the template *source* that does not read A to Z, and why."""
    flat = _Flat(source)
    read = read_dropdowns(flat.html)
    faults = [
        f"a line outside any dropdown: {_PRINTED.sub('...', line.text)}" for line in read.strays
    ]
    for dropdown in read.dropdowns:
        for group in dict.fromkeys(line.group for line in dropdown.lines):
            lines = [line for line in dropdown.lines if line.group == group]
            faults += [
                _PRINTED.sub("...", f"{dropdown.name or 'an unnamed dropdown'}: {fault}")
                for fault in _group_faults(flat, dropdown, lines, exempt, first_lines)
            ]
    return faults


def _templates() -> "dict[str, str]":
    """Return every template's source by its name under ``app/templates``."""
    return {
        path.relative_to(_TEMPLATES).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(_TEMPLATES.rglob("*.html"))
    }


def _of(entries: "dict[tuple[str, str], str]", template: str) -> "set[str]":
    """Return the second half of each of *entries*' keys that names *template*."""
    return {what for name, what in entries if name == template}


class TestEveryTemplate:
    """The application's own templates."""

    def test_every_dropdown_of_names_is_drawn_a_to_z(self):
        """No template draws names in another order, but the entries that say why."""
        faults = [
            f"{name}: {fault}"
            for name, source in _templates().items()
            for fault in _faults(source, _of(UNSORTED, name), _of(FIRST_LINES, name))
        ]
        assert not faults, (
            "sort each list of names where it is drawn, `|sort(attribute='name')`; a list of "
            "dates or numbers goes in UNSORTED with its reason:\n" + "\n".join(faults)
        )

    def test_every_entry_is_still_needed(self):
        """An entry names a loop or a line its template draws in a dropdown, and is needed there.

        Without its entries a template is at fault once a loop or line they name; a leftover entry
        would let the next loop written in its place go unsorted.
        """
        templates = _templates()
        unneeded = [
            (name, what) for entries in (UNSORTED, FIRST_LINES) for name, what in entries
            if _faults(templates[name], _of(UNSORTED, name), _of(FIRST_LINES, name))
            == _faults(templates[name], _of(UNSORTED, name) - {what},
                       _of(FIRST_LINES, name) - {what})
        ]
        assert not unneeded

    def test_it_reads_every_option_a_template_writes(self):
        """The reader sees each ``<option`` of each template, counted without it.

        A reader that lost a dropdown would find no fault in it.
        """
        written = {
            name: _COMMENT.sub("", source).count("<option")
            for name, source in _templates().items()
        }
        read = {
            name: sum(
                len(dropdown.lines)
                for dropdown in read_dropdowns(_Flat(source).html).dropdowns
                if not dropdown.is_menu
            )
            for name, source in _templates().items()
        }
        assert read == written
        assert any(written.values())


_LINE = "<option>{{ a.name }}</option>{% endfor %}"
_ACCOUNTS = "{% for a in accounts|sort(attribute='name') %}" + _LINE


class TestTheReader:
    """What the reader refuses and what it lets stand, a template of one dropdown each."""

    @pytest.mark.parametrize("lines, fault", [
        ("{% for a in accounts %}" + _LINE, "does not sort"),
        ("{% for a in accounts|sort(attribute='id') %}" + _LINE,
         "sorts by a.id and its line begins with a.name"),
        ("{% for a in accounts|sort(attribute='name', reverse=true) %}" + _LINE, "does not sort"),
        ("{% for a in accounts|sort(attribute='name', case_sensitive=true) %}" + _LINE,
         "does not sort"),
        ("{% for a in accounts|sort(attribute='name')|reverse %}" + _LINE, "does not sort"),
        ("{% for key, word in pairs|sort(attribute=0) %}<option>{{ word }}</option>{% endfor %}",
         "sorts by key and its line begins with word"),
        (_ACCOUNTS.replace("<option>", "<option>{{ a.kind }}: "), "begins with a.kind"),
        (_ACCOUNTS.replace("<option>", "<option>{% if a.old %}old: {% endif %}"),
         "begins with other words"),
        (_ACCOUNTS.replace("<option>", "<option>of {{ a.kind }}: "), "begins with a.kind"),
        (_ACCOUNTS.replace("a.name", "a.name|length"), "begins with Filter"),
        (_ACCOUNTS + "<option value='7'>{{ stale }} (archived)</option>",
         "printed from elsewhere"),
        (_ACCOUNTS + _ACCOUNTS, "two loops draw its names"),
        (_ACCOUNTS + "<option value=''>Pick one</option>", "stands among its names"),
        (_ACCOUNTS + "<option value=''>-- None --</option>", "stands among its names"),
        ("<option>Boat</option><option data-splits>Split it</option><option>Car</option>",
         "stands among its names"),
        ("<option>Boat</option><option>-- a new one --</option><option>Car</option>",
         "stands among its names"),
        ("<option>Name</option><option>Amount</option>", "are not A to Z"),
        ("{% for g in groups %}{% for a in g|sort(attribute='name') %}" + _LINE + "{% endfor %}",
         "a loop in a loop"),
    ])
    def test_it_refuses(self, lines, fault):
        """Each shape that is not A to Z, named in the one fault it gives."""
        faults = _faults(f"<select name='box'>{lines}</select>", set(), set())
        assert len(faults) == 1, faults
        assert faults[0].startswith("box: ") and fault in faults[0]

    @pytest.mark.parametrize("lines", [
        _ACCOUNTS,
        "{% for g in groups|sort %}<option>{{ g }}</option>{% endfor %}",
        "{% for key, word in pairs|sort(attribute=1) %}<option>{{ word }}</option>{% endfor %}",
        "{% for pair in pairs|sort(attribute=1) %}<option>{{ pair[1] }}</option>{% endfor %}",
        "{% for t in types|sort(attribute='name') %}<option>{{ t.name|replace('_', ' ')|title }} "
        "({{ t.id }})</option>{% endfor %}",
        _ACCOUNTS.replace(
            "<option>", "<option value='{{ a.id }}'{% if a.on %} selected{% endif %}>income: ",
        ),
        "<option value=''>Pick one</option>" + _ACCOUNTS + "<option>+ Add one</option>",
        _ACCOUNTS + "<option value=''>+ Add one</option>",
        _ACCOUNTS + "<option value='split' data-splits>Split it</option>",
        "<option>amount</option><option>Name</option>",
        "{% for d in days %}<option>{{ d }}</option>{% endfor %}<option>No days</option>",
        "<optgroup label='Cash'>" + _ACCOUNTS + "</optgroup>"
        "<optgroup label='Cards'>" + _ACCOUNTS + "</optgroup>",
    ])
    def test_it_lets_stand(self, lines):
        """Each shape a template of this app may draw, the loop over ``days`` an exempt one."""
        assert not _faults(f"<select name='box'>{lines}</select>", {"d in days"}, set())

    def test_an_exempt_loop_excuses_no_other(self):
        """A second loop in the dropdown is still held."""
        days = "{% for d in days %}<option>{{ d }}</option>{% endfor %}"
        names = "{% for a in accounts %}<option>{{ a.name }}</option>{% endfor %}"
        assert _faults(f"<select name='box'>{days}{names}</select>", {"d in days"}, set()) == [
            "box: `for a in accounts` does not sort what it draws",
        ]

    def test_a_loop_around_the_dropdown_draws_no_line(self):
        """A dropdown in each row of a table is judged by its own loop, not the table's."""
        row = "{% for row in rows %}<select name='box'>" + _ACCOUNTS + "</select>{% endfor %}"
        assert not _faults(row, set(), set())

    def test_a_menu_is_held_by_its_loop(self):
        """A menu's loop sorts as a select's does; its hand-written lines are actions."""
        menu = (
            "<ul class='dropdown-menu'>{{% for p in profiles{sort} %}}"
            "<li><a class='dropdown-item'>{{{{ p.name }}}}</a></li>{{% endfor %}}"
            "<li><a class='dropdown-item'>New profile</a></li>"
            "<li><button class='dropdown-item'>Log out</button></li></ul>"
        )
        assert not _faults(menu.format(sort="|sort(attribute='name')"), set(), set())
        assert _faults(menu.format(sort=""), set(), set()) == [
            "an unnamed dropdown: `for p in profiles` does not sort what it draws",
        ]

    def test_a_macro_of_lines_alone_is_refused(self):
        """Lines drawn outside a dropdown are judged nowhere, so they are at fault themselves."""
        macro = "{% macro lines(accounts) %}" + _ACCOUNTS + "{% endmacro %}"
        assert _faults(macro, set(), set()) == ["a line outside any dropdown: ..."]
