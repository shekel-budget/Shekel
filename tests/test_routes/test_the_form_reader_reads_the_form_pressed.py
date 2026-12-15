"""
Shekel Budget App -- the form reader reads the one form a browser would post

Ruling **plan#4560** (task plan#4191): :func:`tests.test_routes._statement_forms.form_fields`
reads exactly one form, named by its whole action and, where several post to
one door, by the id of an element around it; a page where those name none or
several is refused, its forms listed.  These are its own cases, on pages
written here, so what each names is in front of it.
"""

import pytest

from tests.test_routes._statement_forms import form_fields

#: The door every statement warning's form on the card's page posts to.
_DOOR = "/accounts/7/card/statement-payment"

#: Two warnings, each with its form posting to the one door, as the card's page
#: draws two statements short by their due dates.
_TWO_WARNINGS = f"""
<div id="card-statement-2026-01-27">
  <p>The statement closing Jan 5 needs at least $25.00 by Jan 27.</p>
  <form method="POST" action="{_DOOR}">
    <input type="hidden" name="due_on" value="2026-01-27">
    <input type="radio" name="choice" value="minimum">
    <input type="number" name="amount">
  </form>
</div>
<div id="card-statement-2026-02-27">
  <p>The statement closing Feb 5 needs at least $25.00 by Feb 27.</p>
  <form method="POST" action="{_DOOR}">
    <input type="hidden" name="due_on" value="2026-02-27">
    <input type="radio" name="choice" value="minimum" checked>
  </form>
</div>
"""


class TestSeveralFormsAtOneDoor:
    """The element around a form names it; unnamed, the page is refused."""

    def test_each_warning_names_its_own_form(self):
        """Each warning's form posts its own fields and none of the other's."""
        assert form_fields(
            _TWO_WARNINGS, _DOOR, within="card-statement-2026-01-27",
        ) == [("due_on", "2026-01-27"), ("amount", "")]
        assert form_fields(
            _TWO_WARNINGS, _DOOR, within="card-statement-2026-02-27",
        ) == [("due_on", "2026-02-27"), ("choice", "minimum")]

    def test_two_forms_unnamed_are_refused_and_listed(self):
        """No browser posts both, so the refusal names each by its warning."""
        with pytest.raises(AssertionError) as refused:
            form_fields(_TWO_WARNINGS, _DOOR)

        message = str(refused.value)
        assert message.startswith(
            f"2 forms on this page have action={_DOOR!r}, and a browser submits "
            "exactly one, so name it with within=, the id of an element around it.",
        )
        assert "inside ['card-statement-2026-01-27']" in message
        assert "inside ['card-statement-2026-02-27']" in message

    def test_a_warning_holding_no_such_form_is_refused(self):
        """A due date the page draws no warning for names no form."""
        with pytest.raises(
            AssertionError, match="^0 forms .* inside id='card-statement-2026-03-27'",
        ):
            form_fields(_TWO_WARNINGS, _DOOR, within="card-statement-2026-03-27")

    def test_the_forms_own_id_names_it(self):
        """A form carrying an id is named by it as by an element around it."""
        page = (
            f'<form id="first" action="{_DOOR}"><input name="n" value="1"></form>'
            f'<form id="second" action="{_DOOR}"><input name="n" value="2"></form>'
        )

        assert form_fields(page, _DOOR, within="second") == [("n", "2")]


class TestTheActionIsMatchedWhole:
    """Part of an address names no form: ``/templates/5`` is inside ``/templates/5/archive``."""

    _PAGE = (
        '<form action="/templates/5"><input name="name" value="Rent"></form>'
        '<form action="/templates/5/archive"><input name="confirm" value="1"></form>'
    )

    def test_the_whole_address_reads_its_form_alone(self):
        """``/templates/5`` reads the edit form, not the archive form beside it."""
        assert form_fields(self._PAGE, "/templates/5") == [("name", "Rent")]

    def test_part_of_an_address_is_refused(self):
        """``/templates`` is part of both addresses and the whole of neither."""
        with pytest.raises(AssertionError, match="^0 forms on this page have action='/templates'"):
            form_fields(self._PAGE, "/templates")

    def test_no_form_at_all_is_refused(self):
        """A page with no form says so, rather than reading as an empty payload."""
        # pytest's assertion rewriting appends the failed comparison on a line
        # of its own, so the sentence ends at a newline or the message's end.
        with pytest.raises(AssertionError, match="The page's forms: none(\n|$)"):
            form_fields("<p>Nothing to press.</p>", "/templates/5")


class TestWhatIsAroundAForm:
    """Containment is the elements still open at the form, not the text before it."""

    def test_an_element_closed_before_the_form_is_not_around_it(self):
        """A warning that ends before the form does not name it."""
        page = (
            '<div id="card-statement-2026-01-27"><p>Paid in full.</p></div>'
            f'<form action="{_DOOR}"><input name="due_on" value="2026-02-27"></form>'
        )

        with pytest.raises(AssertionError, match="^0 forms"):
            form_fields(page, _DOOR, within="card-statement-2026-01-27")
        assert form_fields(page, _DOOR) == [("due_on", "2026-02-27")]

    def test_a_void_tag_with_an_id_opens_nothing(self):
        """An ``<input>`` with an id is not around the form after it; its box is.

        A void tag has no end tag, so a reader counting it as open would read
        every later form as inside it.
        """
        page = (
            '<div id="box"><input id="search" name="q" value="">'
            f'<form action="{_DOOR}"><input name="n" value="1"></form></div>'
        )

        with pytest.raises(AssertionError, match="^0 forms"):
            form_fields(page, _DOOR, within="search")
        assert form_fields(page, _DOOR, within="box") == [("n", "1")]

    def test_a_form_inside_a_form_is_refused(self):
        """HTML allows none, and a browser drops the inner tag, so neither reading is sent."""
        page = (
            f'<form action="{_DOOR}"><input name="n" value="1">'
            '<form action="/other"><input name="m" value="2"></form></form>'
        )

        with pytest.raises(AssertionError, match="^a form opens inside the form"):
            form_fields(page, _DOOR)

    def test_a_form_never_closed_reads_to_the_end(self):
        """A browser ends an unclosed form with the document, its controls to the end posted."""
        page = (
            f'<form action="{_DOOR}"><input name="n" value="1">'
            '<p>x</p><input name="m" value="2">'
        )

        assert form_fields(page, _DOOR) == [("n", "1"), ("m", "2")]
