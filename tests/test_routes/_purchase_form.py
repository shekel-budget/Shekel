"""What the companion's page and the owner's phone page each say of an add form's day.

Each page has a test of its own, since each route hands the form its own ``today``;
what is true of the form either way is asserted here, once.
"""

from datetime import date


def assert_the_day_is_empty_and_ends_on(html, last):
    """The form was drawn, takes no day after *last*, and holds no day yet.

    The day is drawn EMPTY (step#7082's Decision): the door dates a purchase with
    none, so a page left open overnight posts no stale one.

    Args:
        html: What was rendered, the add form in it.
        last: The day the route's clock was made to answer, which no real clock does.
    """
    assert 'name="purchased_on"' in html, (
        "the add-purchase form must actually have rendered"
    )
    assert f'value="{last.isoformat()}"' not in html
    assert f'max="{last.isoformat()}"' in html
    assert date.today().isoformat() not in html
