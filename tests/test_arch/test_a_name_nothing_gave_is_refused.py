"""A page that uses a name nothing gave it fails the test that draws it (step#7646).

The app prints such a name as nothing, with no error.  The credit card box in an item's popup
lost its words that way, 31,495 tests passed, and it shipped.  So every app built in a test's
own process refuses one (``tests/_app_fixtures.py``, which says what is let by), but for asking
whether it is there.
"""

import pytest
from jinja2 import UndefinedError

from app import create_app


@pytest.mark.parametrize("source", [
    "{{ nobody_gave }}",
    "{{ given.nobody_gave }}",
    "{% for each in nobody_gave %}{% endfor %}",
    "{{ nobody_gave | length }}",
    "{{ 7 in nobody_gave }}",
    "{{ nobody_gave == 7 }}",
])
def test_using_one_is_refused_by_name(app, source):
    """Printed, looped over, counted, looked in or compared: the error says which name."""
    with pytest.raises(UndefinedError, match="nobody_gave"):
        app.jinja_env.from_string(source).render(given={"id": 7})


@pytest.mark.parametrize("source", [
    "{% if nobody_gave %}given{% else %}not{% endif %}",
    "{% if nobody_gave and nobody_gave.id == 7 %}given{% else %}not{% endif %}",
    "{{ nobody_gave or 'not' }}",
    "{{ nobody_gave | default('not') }}",
    "{{ 'given' if nobody_gave is defined else 'not' }}",
])
def test_asking_whether_one_is_there_is_answered(app, source):
    """Every page that asks about what its route may leave out goes on working."""
    assert app.jinja_env.from_string(source).render() == "not"


def test_the_apps_own_rule_prints_one_as_nothing(apps_own_jinja):
    """The app's own names are there, and the suite's rule is not."""
    source = "{{ nobody_gave }}{{ 'the app' if STATUS_PROJECTED else 'bare' }}"
    assert apps_own_jinja.from_string(source).render() == "the app"


def test_an_app_a_test_builds_refuses_one_too():
    """Many tests build an app of their own, and draw pages with it."""
    built = create_app("testing")
    with pytest.raises(UndefinedError, match="nobody_gave"):
        built.jinja_env.from_string("{{ nobody_gave }}").render()
