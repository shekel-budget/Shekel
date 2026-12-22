"""What the receipt says when a file's balance and the record disagree, and the way out.

task#5054 and **ruling#5117**.  A first import has nothing to be checked against,
so one whose own stated balance is a cent out is recorded.  A card's file states
which day its balance is for, so every right file after it is recorded too, and
the receipt says how far apart they are.  A checking export's day is worked out
against what is recorded, so every right file after it is refused a place, and the
receipt also says how the owner can tell which of the two is wrong and what to do
then.  It must not say something is missing where nothing is (**finding#4905**).

Read off the receipt itself (:func:`~._helpers._flash_toasts`), through the
upload door a browser uses.
"""

import html
import re
from datetime import date
from decimal import Decimal

import pytest

from app.models.statement_import import StatementImport
from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_import import _csv_builder as build
from tests.test_services.test_statement_import import _ofx_builder as ofx

from ._helpers import _flash_toasts, _placed_on, _upload


def _receipt(response):
    """Return the one receipt's ``(category, text)``, spaces collapsed."""
    [(category, message)] = _flash_toasts(response.get_data(as_text=True))
    return category, " ".join(html.unescape(message).split())


def _csv(entries, stated, *, proved_from=None):
    """Return a SECU export stating *stated* as of its last line's day."""
    return build.build(
        build.chained(
            proved_from or "0.00", entries,
            with_running=proved_from is not None,
        ),
        stated_balance=stated,
        balance_as_of=entries[-1][0].strftime("%m/%d/%Y"),
    )


def _on(day, amount, name):
    """Return one March line."""
    return (date(2026, 3, day), amount, f"POS DEBIT ({name})")


def _import_named(db, account_id, file_name):
    """Return the newest import of *file_name*."""
    return (
        db.session.query(StatementImport)
        .filter_by(account_id=account_id, file_name=file_name)
        .order_by(StatementImport.id.desc()).first()
    )


@pytest.fixture(name="card_id")
def _card_id(db, seed_user):
    """The owner's credit card, beside the seeded Checking account."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=Decimal("0.00"),
    )
    db.session.commit()
    return card.id


def _send_card(auth_client, card_id, name, lines, days, balance, as_of):
    """Import one card file and return its receipt.

    *days* is the first and last it covers, and *as_of* the balance's moment, in
    UTC as the bank writes it.
    """
    return _receipt(_upload(
        auth_client, card_id,
        ofx.build(
            lines, start=days[0], end=days[1], balance=balance, as_of=as_of,
        ),
        source="capital_one_card_ofx", filename=name,
    ))


def _badge(auth_client, account_id):
    """Return the title of the statements page's one *not placed* badge."""
    page = auth_client.get(
        f"/accounts/{account_id}/statements",
    ).get_data(as_text=True)
    [title] = re.findall(r'title="([^"]*)">not placed</span>', page)
    return " ".join(html.unescape(title).split())


class TestACardsBalanceIsKeptWhereItDisagrees:
    """**ruling#5117**: the file states the balance's own day, so it goes there,
    and the receipt says what it disagrees with.

    Purchases of 40.00 and 23.70, the 63.70 paid, then 8.00 more: the card owes
    63.70 on 08-04, 0.00 on 08-16 and 8.00 on 08-21.  *This class pinned the way
    out of a refusal until then: delete the wrong first file, import the right
    ones again, and then the first.*
    """

    _FOOD = ofx.line(date(2026, 8, 1), "-40.00", "FOOD LION")
    _SHELL = ofx.line(date(2026, 8, 3), "-23.70", "SHELL")
    _PAID = ofx.line(date(2026, 8, 14), "63.70", "CAPITAL ONE MOBILE PYMT")
    _ACE = ofx.line(date(2026, 8, 20), "-8.00", "ACE")

    def test_the_owner_does_nothing_and_the_third_file_settles_it(
        self, auth_client, db, card_id,
    ):
        """The first states 63.71, a cent out, and nothing can show it.  The
        second is a cent from it and says so.  The third agrees with the second,
        and Books vs bank walks from those two."""
        category, message = _send_card(
            auth_client, card_id, "aug04.ofx", [self._SHELL, self._FOOD],
            (date(2026, 8, 1), date(2026, 8, 4)), "-63.71",
            "20260805012500.000",
        )
        # Its day is stated and not guessed, so nothing here is a warning.
        assert category == "success"
        assert "Nothing has confirmed its stated balance" in message
        assert "Its day was taken from the file" not in message

        category, message = _send_card(
            auth_client, card_id, "aug16.ofx", [self._PAID, self._SHELL],
            (date(2026, 8, 2), date(2026, 8, 16)), "0.00",
            "20260817012500.000",
        )
        assert category == "warning"
        assert (
            "aug04.ofx states -63.71, its balance for 2026-08-04, which the "
            "lines carry to -0.01 on 2026-08-16: 0.01 apart. Both balances are "
            "kept, and Books vs bank shows which one the app goes by." in message
        )
        assert "delete that import" not in message

        category, message = _send_card(
            auth_client, card_id, "aug21.ofx", [self._ACE, self._PAID],
            (date(2026, 8, 10), date(2026, 8, 21)), "-8.00",
            "20260822012500.000",
        )
        assert category == "success"
        assert "agrees to the cent with another statement" in message
        assert " apart" not in message

        for name, day in (("aug04.ofx", 4), ("aug16.ofx", 16), ("aug21.ofx", 21)):
            assert _placed_on(
                card_id, _import_named(db, card_id, name).id,
            ) == date(2026, 8, day)
        page = " ".join(auth_client.get(
            f"/accounts/{card_id}/statements/agreement",
        ).get_data(as_text=True).split())
        assert "-$8.00</span> on 2026-08-21 (aug21.ofx)" in page
        assert "-$63.71</span> for 2026-08-04 (aug04.ofx)" in page
        assert page.count("off by $0.01</span>") == 1

    def test_a_balance_dated_after_the_files_last_day(
        self, auth_client, db, card_id,
    ):
        """January's charges, downloaded on March 20: the 175.00 is March's.  No
        missing span would place it, and the page's badge gives the same
        reason."""
        category, message = _send_card(
            auth_client, card_id, "january.ofx",
            [ofx.line(date(2026, 1, 10), "-100.00", "FOOD LION")],
            (date(2026, 1, 1), date(2026, 1, 31)), "-175.00",
            "20260320160000.000",
        )

        assert category == "warning"
        assert message.startswith("Recorded 1 new line(s)")
        assert (
            "It states -175.00 as of 2026-03-20, later than any day this file "
            "covers (it ends on 2026-01-31), so it does not say what the account "
            "held on any of them and no balance was recorded from it. A file "
            "whose days run to the day you download it states one that can be "
            "recorded." in message
        )
        assert "Importing the span that is missing" not in message
        assert _placed_on(
            card_id, _import_named(db, card_id, "january.ofx").id,
        ) is None
        assert _badge(auth_client, card_id) == (
            "This balance is as of a day later than any this file covers, so it "
            "does not say what the account held on any of them."
        )


class TestACheckingExportsFirstBalanceIsACentOut:
    """SECU's day is worked out against what is recorded, so a wrong first
    balance holds the right ones back and the receipt says what to do."""

    def test_every_receipt_names_it_and_its_steps_put_it_right(
        self, auth_client, db, seed_user,
    ):
        """965.01 on 03-10 is a cent out: 962.00 on 03-12 and 955.00 on 03-20 are
        right.  Each receipt is 0.01 from it, which is how the owner knows it is
        the wrong one, and the steps it gives end with the right two
        confirmed."""
        account_id = seed_user["account"].id
        big_cheese, shell, lowes, ace = (
            _on(5, "-10.00", "Big Cheese"), _on(10, "-5.00", "Shell"),
            _on(12, "-3.00", "Lowes"), _on(20, "-7.00", "Ace"),
        )
        files = {
            "wrong.csv": _csv([big_cheese, shell], "965.01"),
            "two.csv": _csv([shell, lowes], "962.00"),
            "three.csv": _csv([lowes, ace], "955.00"),
        }

        def _send(name):
            return _receipt(_upload(
                auth_client, account_id, files[name], filename=name,
            ))

        assert _send("wrong.csv")[0] == "warning"
        for name, comes_to, on in (
            ("two.csv", "962.01", "2026-03-12"),
            ("three.csv", "955.01", "2026-03-20"),
        ):
            category, message = _send(name)
            assert category == "warning"
            assert (
                f"wrong.csv states 965.01, its balance for 2026-03-10, which the "
                f"lines carry to {comes_to} on {on}: 0.01 apart." in message
            )
            assert (
                "Nothing has confirmed the balance in wrong.csv, so either file "
                "may be the one that is wrong. If a later statement is 0.01 "
                "apart from it too, it is wrong.csv: delete that import, import "
                "this file again, and then import wrong.csv again to put back "
                "any line only it held." in message
            )
        assert "Importing the file again says which" in " ".join(auth_client.get(
            f"/accounts/{account_id}/statements",
        ).get_data(as_text=True).split())

        auth_client.post(
            f"/accounts/{account_id}/statements/delete",
            data={"import_id": _import_named(db, account_id, "wrong.csv").id},
            follow_redirects=True,
        )
        _category, message = _send("three.csv")
        assert "Nothing has confirmed its stated balance" in message
        _category, message = _send("wrong.csv")
        # Its own line of 03-05 is back, and its cent is now its own.
        assert message.startswith("Recorded 1 new line(s)")
        assert "three.csv states 955.00, its balance for 2026-03-20" in message
        assert "965.00 on 2026-03-10: 0.01 apart." in message
        category, message = _send("two.csv")
        assert category == "info"
        assert "agrees to the cent with another statement" in message

        # Two agree against it now, so the receipt offers no delete of either.
        _category, message = _send("wrong.csv")
        assert "0.01 apart." in message
        assert "delete that import" not in message


class TestTheBalanceItDisagreedWithIsNotInDoubt:
    """The way out deletes an import, so it is offered only where it is one."""

    def test_a_PROVED_balance_is_named_and_no_delete_is_offered(
        self, auth_client, db, seed_user,
    ):
        """965.00 is proved by its own file's lines.  962.01 on 03-12 is a cent
        from the 962.00 it comes to, and it is not the 965.00 that is wrong."""
        account_id = seed_user["account"].id
        _upload(
            auth_client, account_id,
            _csv(
                [_on(5, "-10.00", "Big Cheese"), _on(10, "-5.00", "Shell")],
                "965.00", proved_from="980.00",
            ),
            filename="proved.csv",
        )

        category, message = _receipt(_upload(
            auth_client, account_id,
            _csv([_on(12, "-3.00", "Lowes")], "962.01"),
            filename="next.csv",
        ))

        # 03-11 was imported by nobody, so this one is the gap's sentence.
        assert category == "warning"
        assert "Importing the span that is missing" in message

        category, message = _receipt(_upload(
            auth_client, account_id,
            _csv([_on(10, "-5.00", "Shell"), _on(12, "-3.00", "Lowes")], "962.01"),
            filename="overlaps.csv",
        ))

        assert category == "warning"
        assert (
            "proved.csv states 965.00, its balance for 2026-03-10, which the "
            "lines carry to 962.00 on 2026-03-12: 0.01 apart." in message
        )
        assert "delete that import" not in message
        assert "may be the one that is wrong" not in message

    def test_one_this_import_WITHDREW_is_said_to_be_gone(
        self, auth_client, db, seed_user,
    ):
        """The second file adds -9.00 on 03-02, a day the first's 97.00 was
        worked out over, so that balance goes with this very import.  Telling
        the owner to delete the file would be an act with nothing to gain."""
        account_id = seed_user["account"].id
        _upload(
            auth_client, account_id,
            _csv([_on(2, "-1.00", "A"), _on(3, "-2.00", "B")], "97.00"),
            filename="one.csv",
        )
        two = _csv(
            [_on(1, "-4.00", "Z"), _on(2, "-1.00", "A"), _on(2, "-9.00", "Q")],
            "50.00",
        )

        category, message = _receipt(
            _upload(auth_client, account_id, two, filename="two.csv"),
        )

        # 97.00 on 03-03 less its -2.00 is 99.00 on 03-02 over the lines one.csv
        # was worked out with; less the -9.00 this file adds that day, 90.00.
        assert category == "warning"
        assert "one.csv states 97.00, its balance for 2026-03-03" in message
        assert (
            "This file adds a line that balance was worked out without, so it "
            "no longer stands: import this file again" in message
        )
        assert "delete that import" not in message

        # And that is the way out.
        _category, message = _receipt(
            _upload(auth_client, account_id, two, filename="two.csv"),
        )
        assert "Nothing has confirmed its stated balance" in message
        assert _placed_on(
            account_id, _import_named(db, account_id, "two.csv").id,
        ) == date(2026, 3, 2)


class TestAGuessedDayNeverSaysTheDaysBeforeItAreMissing:
    """**finding#4905**."""

    def test_a_file_that_follows_straight_on_from_recorded_days(
        self, auth_client, db, seed_user,
    ):
        """03-01, 03-02 and 03-03 are all recorded, and no balance stands on
        any of them: 97.00 was withdrawn and 50.00 was placed nowhere.  So the
        file of 03-04 has its day taken from it, and what it lacked was a
        balance, not a line."""
        account_id = seed_user["account"].id
        for name, entries, stated in (
            ("one.csv", [_on(2, "-1.00", "A"), _on(3, "-2.00", "B")], "97.00"),
            (
                "two.csv",
                [_on(1, "-4.00", "Z"), _on(2, "-1.00", "A"),
                 _on(2, "-9.00", "Q")],
                "50.00",
            ),
        ):
            _upload(
                auth_client, account_id, _csv(entries, stated), filename=name,
            )

        category, message = _receipt(_upload(
            auth_client, account_id, _csv([_on(4, "-3.00", "C")], "40.00"),
            filename="three.csv",
        ))

        assert category == "warning"
        assert (
            "Its day was taken from the file rather than worked out: this "
            "account held no balance from another statement to check it "
            "against." in message
        )
        assert "reaches back" not in message


class TestABalanceDatedBeforeTheFilesOwnDays:
    """**finding#5090**: it failed as "something went wrong", and on a first
    import the owner had no second file to try."""

    #: The badge on the statements page, whose title is what a hover says.
    _BADGE = "as of a day earlier than any this file covers"

    def _refuses_nothing_and_says_so(self, auth_client, db, account_id, sent):
        """Import *sent* and check the receipt, the lines and the page."""
        category, message = _receipt(
            _upload(auth_client, account_id, **sent),
        )

        assert category == "warning"
        assert message.startswith("Recorded 1 new line(s)")
        assert "earlier than any day this file covers (it starts on" in message
        assert "no balance was recorded from it" in message
        # Not the gap's sentence, and no other file is blamed.
        assert "Importing the span that is missing" not in message
        assert " apart" not in message
        assert _placed_on(
            account_id, _import_named(db, account_id, sent["filename"]).id,
        ) is None
        page = " ".join(auth_client.get(
            f"/accounts/{account_id}/statements",
        ).get_data(as_text=True).split())
        assert page.count(self._BADGE) == 1
        assert "Importing the file again says which" not in page

    @pytest.mark.parametrize("proved_from", [None, "100.00"])
    def test_a_first_checking_export(
        self, auth_client, db, seed_user, proved_from,
    ):
        """One line on 03-05 and a balance as of 03-01, with and without a
        running balance beside the line."""
        self._refuses_nothing_and_says_so(
            auth_client, db, seed_user["account"].id, {
                "payload": build.build(
                    build.chained(
                        proved_from or "0.00", [_on(5, "-5.00", "Shell")],
                        with_running=proved_from is not None,
                    ),
                    stated_balance="500.00", balance_as_of="03/01/2026",
                ),
                "filename": "early.csv",
            },
        )

    def test_a_first_card_file(self, auth_client, db, card_id):
        """It declares 08-05 to 08-09 and states its balance as of 08-01."""
        self._refuses_nothing_and_says_so(auth_client, db, card_id, {
            "payload": ofx.build(
                [ofx.line(date(2026, 8, 6), "-12.00", "SHELL")],
                start=date(2026, 8, 5), end=date(2026, 8, 9),
                balance="-90.00", as_of="20260802012500.000",
            ),
            "filename": "early.ofx", "source": "capital_one_card_ofx",
        })
