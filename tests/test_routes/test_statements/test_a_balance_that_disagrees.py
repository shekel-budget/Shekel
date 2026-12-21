"""What the receipt says when a file's balance and the record disagree, and the way out.

task#5054.  A first import has nothing to be checked against, so one whose own
stated balance is a cent out is recorded, and every right file after it is
refused a place.  The receipt names the file it disagreed with, by how much, how
the owner can tell which of the two is wrong and what to do then.  It also must
not say something is missing where nothing is (**finding#4905**).

Read off the receipt itself (:func:`~._helpers._flash_toasts`), through the
upload door a browser uses.
"""

import html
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


class TestACardsFirstBalanceIsACentOut:
    """A card's file states no balance beside its lines, so nothing in it can
    show that its own figure is wrong."""

    #: Purchases of 40.00 and 23.70, the 63.70 paid, then 8.00 more: the card
    #: owes 63.70 on 08-04, 0.00 on 08-16 and 8.00 on 08-21.
    _FOOD = ofx.line(date(2026, 8, 1), "-40.00", "FOOD LION")
    _SHELL = ofx.line(date(2026, 8, 3), "-23.70", "SHELL")
    _PAID = ofx.line(date(2026, 8, 14), "63.70", "CAPITAL ONE MOBILE PYMT")
    _ACE = ofx.line(date(2026, 8, 20), "-8.00", "ACE")

    def _files(self):
        """Return the three files, the first of them stating 63.71 owed."""
        return {
            "aug04.ofx": ofx.build(
                [self._SHELL, self._FOOD],
                start=date(2026, 8, 1), end=date(2026, 8, 4),
                balance="-63.71", as_of="20260805012500.000",
            ),
            "aug16.ofx": ofx.build(
                [self._PAID, self._SHELL],
                start=date(2026, 8, 2), end=date(2026, 8, 16),
                balance="0.00", as_of="20260817012500.000",
            ),
            "aug21.ofx": ofx.build(
                [self._ACE, self._PAID],
                start=date(2026, 8, 10), end=date(2026, 8, 21),
                balance="-8.00", as_of="20260822012500.000",
            ),
        }

    def test_every_receipt_names_it_and_its_steps_put_it_right(
        self, auth_client, db, seed_user,
    ):
        """The first is taken at face value and says so.  The next two are each
        0.01 from it, which is how the owner knows it is the wrong one; and the
        steps the receipt gives end with the right two confirmed."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()
        card_id = card.id
        files = self._files()

        def _send(name):
            return _receipt(_upload(
                auth_client, card_id, files[name],
                source="capital_one_card_ofx", filename=name,
            ))

        category, message = _send("aug04.ofx")
        assert category == "warning"
        assert "Nothing has confirmed its stated balance" in message
        assert "Another statement whose balance agrees with it" in message
        # The card's file declares its days, so the day is the window's end
        # (08-04) and not its last line's (08-03).
        assert "Its day was taken from the file rather than worked out" in message
        assert "last line" not in message

        for name, comes_to, on in (
            ("aug16.ofx", "-0.01", "2026-08-16"),
            ("aug21.ofx", "-8.01", "2026-08-21"),
        ):
            category, message = _send(name)
            assert category == "warning"
            assert (
                f"aug04.ofx states -63.71 on 2026-08-04, which the lines carry "
                f"to {comes_to} on {on}: 0.01 apart." in message
            )
            assert (
                "Nothing has confirmed the balance in aug04.ofx, so either file "
                "may be the one that is wrong. If a later statement is 0.01 "
                "apart from it too, it is aug04.ofx: delete that import, import "
                "this file again, and then import aug04.ofx again to put back "
                "any line only it held." in message
            )

        auth_client.post(
            f"/accounts/{card_id}/statements/delete",
            data={"import_id": _import_named(db, card_id, "aug04.ofx").id},
            follow_redirects=True,
        )
        category, message = _send("aug21.ofx")
        assert "Nothing has confirmed its stated balance" in message
        category, message = _send("aug04.ofx")
        # Its own line of 08-01 is back, and its cent is now its own.
        assert message.startswith("Recorded 1 new line(s)")
        assert "aug21.ofx states -8.00 on 2026-08-21" in message
        assert "-63.70 on 2026-08-04: 0.01 apart." in message
        category, message = _send("aug16.ofx")
        assert category == "info"
        assert "agrees to the cent with another statement" in message

        for name, day in (("aug16.ofx", 16), ("aug21.ofx", 21)):
            assert _placed_on(
                card_id, _import_named(db, card_id, name).id,
            ) == date(2026, 8, day)

        # Two agree against it now, so the receipt offers no delete of either.
        _category, message = _send("aug04.ofx")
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
            "proved.csv states 965.00 on 2026-03-10, which the lines carry to "
            "962.00 on 2026-03-12: 0.01 apart." in message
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
        assert "one.csv states 97.00 on 2026-03-03" in message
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

    def test_a_first_card_file(self, auth_client, db, seed_user):
        """It declares 08-05 to 08-09 and states its balance as of 08-01."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Everyday Card",
            anchor_balance=Decimal("0.00"),
        )
        db.session.commit()

        self._refuses_nothing_and_says_so(auth_client, db, card.id, {
            "payload": ofx.build(
                [ofx.line(date(2026, 8, 6), "-12.00", "SHELL")],
                start=date(2026, 8, 5), end=date(2026, 8, 9),
                balance="-90.00", as_of="20260802012500.000",
            ),
            "filename": "early.ofx", "source": "capital_one_card_ofx",
        })
