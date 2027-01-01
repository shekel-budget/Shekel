"""What Done lists of the lines he skipped, when it is asked for those alone."""

from decimal import Decimal

from app.extensions import db
from app.services.statement_match import Listed, skip_line, unskip_line
from app.services.statement_match._done import done_lines
from tests._empty import EMPTY_TUPLE
from tests._events import matched
from tests._plans import a_plan
from tests._statement_rows import a_bank_line, a_sighting, an_import

from ._helpers import _owner, _skip


def _a_skipped_line(seed_user, **fields):
    """Stage one line, skip it, and return the line and the act."""
    line = a_bank_line(seed_user, an_import(seed_user), **fields)
    db.session.flush()
    return line, _skip(seed_user, line)


def _put_aside(seed_user):
    """What Done holds for Checking when it is asked for the skipped lines alone."""
    db.session.commit()
    return done_lines(*_owner(seed_user), Listed.SKIPPED)


def test_its_undo_names_the_act_the_door_takes(seed_user):
    """The door is called with what the list says, so the pairing itself is what is held.

    Undoing deletes the record (ruling R-JG), so the list is empty after it.
    """
    line, recorded = _a_skipped_line(seed_user)

    (listed,) = _put_aside(seed_user).lines

    assert (listed.is_skip, listed.act_id) == (True, recorded.skip_id)
    assert unskip_line(listed.act_id, *_owner(seed_user)) == line.id
    assert _put_aside(seed_user).lines == EMPTY_TUPLE


def test_a_line_two_imports_show_is_listed_once(seed_user):
    """Two skipped lines, each in both of two files: two lines, in the second file's words.

    What each file called a line is read beside it, so a list of joined records would hold four.
    """
    lines = [
        _a_skipped_line(
            seed_user, amount="-9.99", sequence_in_group=number, description=f"LINE {number}",
        )[0]
        for number in range(2)
    ]
    again = an_import(seed_user)
    for number, line in enumerate(lines):
        a_sighting(seed_user, again, line, description=f"LINE {number} AGAIN")

    done = _put_aside(seed_user)

    assert [one.line.description for one in done.lines] == ["LINE 1 AGAIN", "LINE 0 AGAIN"]
    assert done.left_out_count == 0


def test_it_carries_what_the_bank_said_of_the_line(seed_user):
    """What the page prints of it, the store among them, which is not the line's own column."""
    line, _recorded = _a_skipped_line(
        seed_user, amount="-9.99", merchant="Target",
        description="POINT OF SALE DEBIT L340 TARGET",
        source_category="Retail/Department Store",
    )

    (listed,) = _put_aside(seed_user).lines

    assert (listed.line.line_id, listed.line.merchant_id) == (line.id, line.merchant_id)
    assert (listed.line.merchant, listed.line.amount) == ("Target", Decimal("-9.99"))
    assert listed.line.posted_on == line.posted_on
    assert listed.line.description == "POINT OF SALE DEBIT L340 TARGET"
    assert listed.line.source_category == "Retail/Department Store"


def test_what_he_matched_is_left_out_and_counted(seed_user):
    """Two skips and a match: the two skips, the newest press first, and one more in Done."""
    first, _one = _a_skipped_line(seed_user, amount="-9.99", sequence_in_group=0)
    db.session.commit()
    power = a_bank_line(
        seed_user, an_import(seed_user), amount="-180.00", sequence_in_group=1,
    )
    matched(power, a_plan(seed_user, "Electricity", "180.00"))
    db.session.commit()
    second, _two = _a_skipped_line(seed_user, amount="-8.88", sequence_in_group=2)

    done = _put_aside(seed_user)

    assert [one.line.line_id for one in done.lines] == [second.id, first.id]
    assert done.left_out_count == 1


def test_another_owners_are_never_listed(seed_user, seed_second_user):
    """Each has a skip, so a list that asked by account alone would hold the other's.

    The second question is his id with the other's account: it is answered with nothing, not
    with the lines on that account and not with how many there are.
    """
    mine, _recorded = _a_skipped_line(seed_user)
    theirs = a_bank_line(seed_second_user, an_import(seed_second_user))
    db.session.flush()
    skip_line(theirs.id, *_owner(seed_second_user))

    done = _put_aside(seed_user)
    crossed = done_lines(
        seed_user["user"].id, seed_second_user["account"].id, Listed.SKIPPED,
    )

    assert [one.line.line_id for one in done.lines] == [mine.id]
    assert done.left_out_count == 0
    assert (crossed.lines, crossed.left_out_count) == (EMPTY_TUPLE, 0)
