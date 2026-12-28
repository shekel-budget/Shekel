"""Which rows a render draws: the three filters, the search, the one open row, and the ceiling."""

import pytest

from app.extensions import db
from app.models.account import Account
from app.services.statement_match import DIRECTORY_LIMIT, DirectoryAsk, MerchantWanted

from tests._empty import EMPTY_TUPLE
from tests.test_services.test_statement_match._builders import a_merchant, a_rule, the_merchant_id

from ._helpers import _directory, _named


class TestTheThreeFilters:
    """Which merchants a render is about, and what the counts beside them say.

    **The counts are over the WHOLE account and never over what is drawn**,
    which is the property that lets the bar be read while a search narrows the
    list: it answers *what do I still owe*, not *what did I just type*.
    """

    @pytest.fixture()
    def _two_of_each(self, seed_user):
        """Stage two answered merchants and two with no answer."""
        a_rule(seed_user, "Walmart", always_ask=True)
        a_rule(seed_user, "Capital One Credit Card")
        a_merchant(seed_user, "Audible")
        a_merchant(seed_user, "Duke Energy")
        db.session.commit()

    @pytest.mark.usefixtures("_two_of_each")
    def test_all_draws_every_merchant_ascending_by_name(self, app, seed_user):
        """The default, and the order a directory is read in.

        Ascending by NAME and not by key: a surrogate id sorts by when the
        bank first showed each merchant, which is not an order anyone reading
        a list of merchants is looking for.
        """
        with app.app_context():
            assert _named(_directory(seed_user)) == [
                "Audible", "Capital One Credit Card", "Duke Energy", "Walmart",
            ]

    @pytest.mark.usefixtures("_two_of_each")
    def test_unanswered_draws_only_the_merchants_still_owed_an_answer(self, app, seed_user):
        """The filter that answers "what is left"."""
        with app.app_context():
            directory = _directory(
                seed_user, DirectoryAsk(wanted=MerchantWanted.UNANSWERED),
            )

            assert _named(directory) == ["Audible", "Duke Energy"]

    @pytest.mark.usefixtures("_two_of_each")
    def test_answered_draws_only_the_merchants_already_decided(self, app, seed_user):
        """The other half of the partition."""
        with app.app_context():
            directory = _directory(
                seed_user, DirectoryAsk(wanted=MerchantWanted.ANSWERED),
            )

            assert _named(directory) == ["Capital One Credit Card", "Walmart"]

    @pytest.mark.usefixtures("_two_of_each")
    def test_the_counts_are_of_the_account_and_not_of_what_was_drawn(self, app, seed_user):
        """The firing control for the bar.

        Counting the RENDERED rows would make every filter read its own size,
        so the bar would say *You have not said 2* while showing 2 answered
        merchants -- and the one number the owner reads it for, how much is
        left, would be unavailable from the filter they are not on.
        """
        with app.app_context():
            directory = _directory(
                seed_user, DirectoryAsk(wanted=MerchantWanted.ANSWERED),
            )

            assert {
                count.wanted: count.count for count in directory.counts
            } == {
                MerchantWanted.ALL: 4,
                MerchantWanted.UNANSWERED: 2,
                MerchantWanted.ANSWERED: 2,
            }

    @pytest.mark.usefixtures("_two_of_each")
    def test_the_two_narrow_filters_partition_the_account(self, app, seed_user):
        """Answered and unanswered sum to all, with nothing in both.

        A merchant is answered exactly when a rule row exists for it, so the
        two filters cannot overlap and cannot leave a gap -- and a count that
        did not sum would mean one of them was reading something else.
        """
        with app.app_context():
            counts = {
                count.wanted: count.count
                for count in _directory(seed_user).counts
            }

            assert (
                counts[MerchantWanted.UNANSWERED]
                + counts[MerchantWanted.ANSWERED]
                == counts[MerchantWanted.ALL]
            )

    def test_every_filter_has_a_label(self):
        """The totality control for the bar's own words.

        :attr:`MerchantWanted.label` reads a mapping, so a member added
        without one raises here rather than rendering an empty tab.
        """
        assert {member: member.label for member in MerchantWanted} == {
            MerchantWanted.ALL: "All",
            MerchantWanted.UNANSWERED: "You have not said",
            MerchantWanted.ANSWERED: "Answered",
        }


class TestTheSearch:
    """Finding one merchant by name, which is the only thing a person types."""

    @pytest.fixture()
    def _three_merchants(self, seed_user):
        """Stage three merchants with one shared substring."""
        a_merchant(seed_user, "Duke Energy")
        a_merchant(seed_user, "Dollar Tree")
        a_merchant(seed_user, "Kindle Unlimited")
        db.session.commit()

    @pytest.mark.usefixtures("_three_merchants")
    def test_it_matches_a_substring_of_the_name(self, app, seed_user):
        """A bank name is long, so the box matches part of it."""
        with app.app_context():
            assert _named(
                _directory(seed_user, DirectoryAsk(text="energy")),
            ) == ["Duke Energy"]

    @pytest.mark.usefixtures("_three_merchants")
    def test_it_ignores_case_and_surrounding_space(self, app, seed_user):
        """Bank names are shouted, typed names are not.

        The developer's own record holds ``TOWN OF CLAYTON PAYROLL`` beside
        ``Duke Energy``, so a case-sensitive box would answer nothing for half
        of what is on the page.
        """
        with app.app_context():
            assert _named(
                _directory(seed_user, DirectoryAsk(text="  DUKE  ")),
            ) == ["Duke Energy"]

    def test_it_narrows_inside_a_filter_rather_than_replacing_it(self, app, seed_user):
        """The two narrowings compose; neither overrides the other.

        **The firing control**: a search that ignored the filter would return
        an answered merchant while the owner was looking at what they still
        owe, and pressing its Edit would leave the filter behind.
        """
        with app.app_context():
            a_rule(seed_user, "Duke Energy", always_ask=True)
            a_merchant(seed_user, "Duke Power")
            db.session.commit()

            assert _named(
                _directory(
                    seed_user,
                    DirectoryAsk(
                        wanted=MerchantWanted.UNANSWERED, text="duke",
                    ),
                ),
            ) == ["Duke Power"]

    @pytest.mark.usefixtures("_three_merchants")
    def test_a_search_that_matches_nothing_draws_nothing(self, app, seed_user):
        """An empty result is empty, and the counts still say what is there."""
        with app.app_context():
            directory = _directory(seed_user, DirectoryAsk(text="zzzz"))

            assert directory.entries == EMPTY_TUPLE
            assert directory.matched_count == 0
            assert directory.total == 3


class TestTheOpenRow:
    """Which row's control is showing, and why it outranks the narrowing."""

    def test_the_named_merchant_is_the_only_open_row(self, app, seed_user):
        """One control on the page, which is what one-per-press means."""
        with app.app_context():
            a_merchant(seed_user, "Audible")
            target = a_merchant(seed_user, "Duke Energy")
            db.session.commit()

            directory = _directory(
                seed_user, DirectoryAsk(opened=target.id),
            )

            assert [
                entry.summary.merchant for entry in directory.entries
                if entry.is_open
            ] == ["Duke Energy"]
            assert directory.opened.summary.merchant == "Duke Energy"

    def test_the_open_row_survives_a_filter_that_excludes_it(self, app, seed_user):
        """**The firing control for the override.**

        An owner on *You have not said* opens a merchant to answer it.  If the
        filter decided membership alone, the row the answer is being given in
        would be the row the filter is about to remove -- so the control would
        vanish under the press that used it.
        """
        with app.app_context():
            answered = a_rule(seed_user, "Walmart", always_ask=True)
            db.session.commit()

            directory = _directory(
                seed_user,
                DirectoryAsk(
                    wanted=MerchantWanted.UNANSWERED,
                    opened=answered.merchant_id,
                ),
            )

            assert _named(directory) == ["Walmart"]
            assert directory.opened is not None

    def test_the_open_row_survives_a_search_that_excludes_it(self, app, seed_user):
        """The same override, against the other narrowing."""
        with app.app_context():
            target = a_merchant(seed_user, "Audible")
            a_merchant(seed_user, "Duke Energy")
            db.session.commit()

            directory = _directory(
                seed_user, DirectoryAsk(text="duke", opened=target.id),
            )

            assert set(_named(directory)) == {"Audible", "Duke Energy"}

    def test_a_merchant_this_account_has_never_seen_opens_nothing(self, app, seed_user):
        """What the route's 404 rests on.

        A well-formed id that names no merchant of this account has no row, so
        the directory reports that it opened nothing rather than silently
        rendering the page with no control -- which is what would let a stale
        or crafted URL look like a working page.
        """
        with app.app_context():
            a_merchant(seed_user, "Audible")
            db.session.commit()

            assert _directory(
                seed_user, DirectoryAsk(opened=9_999_999),
            ).opened is None

    def test_another_accounts_merchant_opens_nothing(self, app, seed_user):
        """The ownership half of the same control.

        A merchant is per ACCOUNT, so a well-formed id belonging to a sibling
        account of the same owner is as unopenable here as a stranger's --
        which is what makes the route's 404 an answer about THIS account
        rather than about this user.
        """
        with app.app_context():
            sibling = Account(
                user_id=seed_user["user"].id,
                account_type_id=seed_user["account"].account_type_id,
                name="Second Checking",
            )
            db.session.add(sibling)
            db.session.flush()
            elsewhere = a_merchant(seed_user, "Audible", account=sibling)
            db.session.commit()

            assert _directory(
                seed_user, DirectoryAsk(opened=elsewhere.id),
            ).opened is None


class TestTheCeiling:
    """The bound on how many rows one render draws, and saying that it bound.

    **A truncated list that does not say so is a page claiming to be the whole
    record**, which is the disclosure ruling **bank_import:R-GX** already
    requires of the accepted register.
    """

    @pytest.fixture()
    def _more_merchants_than_the_ceiling(self, seed_user):
        """Stage one merchant past :data:`DIRECTORY_LIMIT`.

        Returns:
            How many were staged.
        """
        for ordinal in range(DIRECTORY_LIMIT + 1):
            a_merchant(seed_user, f"Merchant {ordinal:04d}")
        db.session.commit()
        return DIRECTORY_LIMIT + 1

    @pytest.mark.usefixtures("_more_merchants_than_the_ceiling")
    def test_it_draws_no_more_than_the_ceiling(self, app, seed_user):
        """The bound itself."""
        with app.app_context():
            assert len(_directory(seed_user).entries) == DIRECTORY_LIMIT

    def test_it_says_how_many_it_did_not_draw(
        self, app, seed_user, _more_merchants_than_the_ceiling,
    ):
        """The disclosure, which is what makes the bound honest.

        **Derived from the two numbers beside it** rather than counted again,
        so the footer cannot disagree with the list above it.
        """
        with app.app_context():
            directory = _directory(seed_user)

            assert directory.matched_count == (
                _more_merchants_than_the_ceiling
            )
            assert directory.withheld_count == (
                _more_merchants_than_the_ceiling - DIRECTORY_LIMIT
            )

    def test_the_ceiling_can_be_lifted(self, app, seed_user, _more_merchants_than_the_ceiling):
        """The escape hatch the footer links to."""
        with app.app_context():
            directory = _directory(seed_user, DirectoryAsk(limit=None))

            assert len(directory.entries) == (
                _more_merchants_than_the_ceiling
            )
            assert directory.withheld_count == 0

    @pytest.mark.usefixtures("_more_merchants_than_the_ceiling")
    def test_the_open_row_survives_the_ceiling(self, app, seed_user):
        """**The axis no case varied**, and it produced a wrong 404.

        `DirectoryAsk.shows` exempts the open row from the filter and the
        search; nothing exempted it from the ceiling, and
        `MerchantDirectory.opened` scans the DRAWN rows -- so opening a
        merchant that sorts past the limit answered `None`, and the route
        refused it with the sentence it reserves for *this account has never
        seen it*.  Found on re-read and by three independent adversarial
        reviews, 2026-08-31.
        """
        with app.app_context():
            last = the_merchant_id(
                seed_user, f"Merchant {DIRECTORY_LIMIT:04d}",
            )

            directory = _directory(seed_user, DirectoryAsk(opened=last))

            assert directory.opened is not None
            assert directory.opened.summary.merchant_id == last
            # It is DRAWN, not merely resolvable: the page has to render the
            # control, and one extra row is what the ceiling gives up for it.
            assert last in {
                entry.summary.merchant_id for entry in directory.entries
            }

    @pytest.mark.usefixtures("_more_merchants_than_the_ceiling")
    def test_the_ceiling_still_binds_around_the_open_row(self, app, seed_user):
        """The pairing: keeping the open row must not lift the bound.

        Without this, "always draw the open row" could be satisfied by drawing
        everything -- which is the ceiling deleted rather than exempted.
        """
        with app.app_context():
            last = the_merchant_id(
                seed_user, f"Merchant {DIRECTORY_LIMIT:04d}",
            )

            directory = _directory(seed_user, DirectoryAsk(opened=last))

            assert len(directory.entries) == DIRECTORY_LIMIT + 1
            assert directory.withheld_count == 0

    @pytest.mark.usefixtures("_more_merchants_than_the_ceiling")
    def test_the_ceiling_counts_what_matched_and_not_the_account(self, app, seed_user):
        """The bound falls on the narrowed list, which is what is drawn.

        **The firing control**: a ceiling applied before the search would draw
        a search result cut to rows the search never reached, so typing a name
        that matches one merchant past row 200 would find nothing.
        """
        with app.app_context():
            directory = _directory(
                seed_user, DirectoryAsk(text="Merchant 0200"),
            )

            assert _named(directory) == ["Merchant 0200"]
            assert directory.withheld_count == 0
