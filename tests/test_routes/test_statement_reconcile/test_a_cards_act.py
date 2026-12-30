"""What Apply does with a card is one control of the card's own (step#1928, ruling#7666).

The page's script presses it for an edit, which no test here can run: the drive
``tests/manual/verify_reconcile_card_acts.py`` does. What is graded here is what it presses, and
that the control holds with no script at all.
"""

import re
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.statement_match import skip_line
from tests._events import all_events, matches
from tests._filed_lines import an_envelope, an_unexplained_outflow
from tests._statement_forms import (
    card_markup,
    choosing,
    pressing,
    reconcile_form_fields,
    reconcile_offerable,
)
from tests._statement_rows import a_rule
from tests.test_routes._reconcile_page import (
    apply_action,
    press_apply,
    reconcile_page,
    words_of,
)


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """The envelope the rule names."""
    return an_envelope(seed_user)


@pytest.fixture(name="line")
def _line(seed_user, groceries):
    """A `$35.72` charge a rule files in Groceries, so its card carries an OK."""
    line = an_unexplained_outflow(seed_user, merchant="Lowe's", amount="-35.72")
    a_rule(seed_user, "Lowe's", template_id=groceries.template_id)
    db.session.commit()
    return line


@pytest.fixture(name="page")
def _page(request, auth_client, seed_user):
    """The page as it is drawn over *line*."""
    request.getfixturevalue("line")
    return reconcile_page(auth_client, seed_user)


def _tags(markup, name):
    """Return every opening *name* tag of *markup*."""
    return re.findall(rf"<{name}\b[^>]*>", markup)


def _attribute(tag, name):
    """Return one attribute of an opening tag, or ``None``."""
    found = re.search(rf'\s{name}="([^"]*)"', tag)
    return None if found is None else found.group(1)


class TestTheControl:
    """Its members, and everything on the card that presses one."""

    def test_it_is_drawn_on_no_act_and_offers_each_open_verb(self, line, page):
        """No TRANSFER: the owner holds no other account, so that verb is shut."""
        acts = {
            value for name, value in reconcile_offerable(page) if name == f"act-{line.id}"
        }

        assert acts == {"", "match", "add", "skip"}
        assert (f"act-{line.id}", "") in reconcile_form_fields(page)

    def test_every_label_of_a_card_names_a_control_that_is_there(self, line, page):
        """A label for nothing does nothing, with nothing to say so."""
        card = card_markup(page, line.id)
        ids = {_attribute(tag, "id") for tag in re.findall(r"<[a-z][^>]*>", card)}
        named = [_attribute(tag, "for") for tag in _tags(card, "label")]

        assert named and None not in named
        assert set(named) <= ids

    def test_what_states_the_act_and_what_takes_it_back(self, line, page):
        """The OK and each panel button name a verb; Leave out and the pressed control, none."""
        labels = _tags(card_markup(page, line.id), "label")

        def _named(cls):
            """Return what each label of *cls* presses."""
            return [_attribute(tag, "for") for tag in labels if cls in _attribute(tag, "class")]

        act, verbs = f"act-{line.id}", ("match", "add", "skip")
        assert _named("rec-ok-btn") == [f"{act}-add"]
        assert _named("rec-cta") == [f"{act}-{verb}" for verb in verbs]
        assert _named("rec-told") == [f"{act}-none"] * len(verbs)
        assert _named("rec-leave") == [f"{act}-none"]


class TestTheTabIsNotTheAct:
    """Which tab a card shows says nothing about what Apply does with it."""

    @pytest.mark.parametrize("tab", ("match", "skip"))
    def test_an_add_looked_at_elsewhere_is_still_added(
        self, auth_client, seed_user, line, page, tab,
    ):
        """OK, then another tab opened to look: `$35.72` is added to Groceries."""
        fields = choosing(
            pressing(reconcile_form_fields(page), line.id), f"tab-{line.id}", tab,
        )

        response = press_apply(auth_client, seed_user, fields, page)

        assert "Recorded $35.72" in words_of(response.get_data(as_text=True))
        [bought] = all_events()
        assert bought.amount == Decimal("35.72")

    def test_a_tab_looked_at_alone_writes_nothing(self, auth_client, seed_user, line, page):
        """SKIP opened and left: the line is still in the inbox."""
        fields = choosing(reconcile_form_fields(page), f"tab-{line.id}", "skip")

        response = press_apply(auth_client, seed_user, fields, page)

        assert f'id="rec-card-{line.id}"' in response.get_data(as_text=True)
        assert not matches()


@pytest.mark.usefixtures("line")
def test_enter_in_a_box_presses_no_button(page):
    """A browser answers Enter by the form's first submit button, and that one is off.

    With it off the form is not sent at all (HTML, implicit submission), script or none.
    """
    form = page[page.index(f'action="{apply_action(page)}"'):]
    submits = [
        tag for tag in _tags(form[:form.index("</form>")], "button")
        if _attribute(tag, "type") == "submit"
    ]

    assert [" disabled" in tag for tag in submits] == [True, False]
    assert "data-rec-apply" in submits[1]


class TestPressedWithNothingPicked:
    """The cards the press did nothing for are named as their owner knows them."""

    @staticmethod
    def _lines(seed_user):
        """Two charges no rule files, so ADD opens on nothing picked."""
        lines = [
            an_unexplained_outflow(seed_user, merchant=merchant, amount=amount)
            for merchant, amount in (("Public Library", "-5.99"), ("Food Lion", "-54.12"))
        ]
        db.session.commit()
        return lines

    def test_two_cards_are_named_in_one_sentence(self, auth_client, seed_user, line):
        """And the card pressed beside them is applied."""
        library, food = self._lines(seed_user)
        page = reconcile_page(auth_client, seed_user)
        fields = pressing(reconcile_form_fields(page), line.id)
        for one in (library, food):
            fields = pressing(fields, one.id, "add")

        said = words_of(press_apply(
            auth_client, seed_user, fields, page,
        ).get_data(as_text=True))

        assert "Recorded $35.72" in said
        assert "their buttons were pressed with nothing picked." in said
        named = said[said.index("Nothing was recorded for"):].split(": their", 1)[0]
        assert sorted(named.removeprefix("Nothing was recorded for ").split(" and ")) == [
            f"Food Lion ({food.posted_on})", f"Public Library ({library.posted_on})",
        ]

    def test_a_line_that_is_gone_is_not_asked_about(self, auth_client, seed_user):
        """Skipped from another page since this one was drawn, it has nothing left to pick."""
        library, _food = self._lines(seed_user)
        page = reconcile_page(auth_client, seed_user)
        fields = pressing(reconcile_form_fields(page), library.id, "add")
        skip_line(library.id, seed_user["user"].id, seed_user["account"].id)
        db.session.commit()

        said = words_of(press_apply(
            auth_client, seed_user, fields, page,
        ).get_data(as_text=True))

        assert "Nothing was recorded for" not in said
