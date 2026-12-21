"""Which merchants the bars name: the owner's own *never a purchase* answer, what a source files
as a payment to an account the owner holds, and which source's words are read.
"""

from datetime import datetime, timezone

from app.enums import StatementSourceEnum
from app.services.statement_match import CreationBar
from app.services.statement_match._vocabulary import SOURCE_WORDS

from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_bars,
    a_merchant,
    a_rule,
    a_sighting,
    a_transaction,
    an_import,
    the_merchant_id,
)

from ._helpers import (
    CARD_MERCHANT,
    CARD_PAYMENT,
    OLD_CARD_MERCHANT,
    _a_card_payment,
    _a_swipe,
    the_bar,
)


class TestWhichMerchantsAreBarred:
    """The partition, read from the database the screen and the door share."""

    def test_a_NEVER_answer_bars_the_merchant(self, app, db, seed_user):
        """The owner's own decision, which until X-ga was a caption.

        A row with all three columns NULL is the *never a purchase* answer
        (``ck_merchant_rules_one_answer``'s third shape).  Before this
        step it withheld a sweep value and nothing else.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT)
        db.session.flush()

        bars = a_bars(seed_user)

        assert the_bar(
            bars, the_merchant_id(seed_user, CARD_MERCHANT),
        ) is CreationBar.NEVER_A_PURCHASE

    def test_a_line_that_PAYS_AN_ACCOUNT_is_barred_with_no_answer_at_all(
        self, app, db, seed_user,
    ):
        """The bar that asks nothing, because there is nothing to ask.

        This is the half that reaches a card the owner has never seen before --
        the case a merchant-keyed answer cannot cover, because there is no
        answer yet to key.  Paying an account you hold is not spending whoever
        is asked, so the app states it rather than putting it to them.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        db.session.flush()

        bars = a_bars(seed_user)

        assert the_bar(bars, the_merchant_id(seed_user, CARD_MERCHANT)) is (
            CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD
        )

    def test_NO_answer_lifts_it_not_even_the_one_that_double_booked(
        self, app, db, seed_user,
    ):
        """THE FIRING CONTROL for the hole two adversarial reviews measured.

        A first version made this bar an *unanswered* state that any answer
        lifted.  The answer that lifts it is ``a new envelope`` -- which is the
        answer the developer had actually saved for ``Capital One Credit
        Card``, and the one that booked `$7,412.94` through a single sweep
        click.  Restore ``if merchant in self.answered: return None`` between
        the two arms of :meth:`~._bars.CreationBars.bar_for` and this case
        fails.

        The reason it may not lift is not caution: there is no answer that
        would make a payment to an account you hold into spending.  The money
        was spent somewhere else and the budget already holds it there.
        """
        envelope = a_transaction(seed_user, name="Groceries", is_envelope=True)
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        a_rule(seed_user, CARD_MERCHANT, template_id=envelope.template_id)
        db.session.flush()

        assert the_bar(a_bars(seed_user), the_merchant_id(seed_user, CARD_MERCHANT)) is (
            CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD
        )

    def test_a_NEVER_answer_still_bars_a_merchant_the_bank_never_flagged(
        self, app, db, seed_user,
    ):
        """The two bars are independent, and the first is the owner's alone.

        An insurance premium the owner records as a bill is not a card payment
        and no source says it is; saying *never a purchase* about it must still
        close the door, because the double count it prevents is the same one.
        """
        statement = an_import(seed_user)
        _a_swipe(seed_user, statement, merchant="Geico")
        a_rule(seed_user, "Geico")
        db.session.flush()

        assert the_bar(a_bars(seed_user), the_merchant_id(seed_user, "Geico")) is (
            CreationBar.NEVER_A_PURCHASE
        )

    def test_an_ordinary_unanswered_merchant_is_NOT_barred(
        self, app, db, seed_user,
    ):
        """The control that keeps the whole step from being a blanket refusal.

        74 of the developer's 91 unexplained outflows are ordinary card swipes
        worth `$3,383.49`, and every one of them must keep its create arm --
        that arm is what ruling **R-FS** exists for.
        """
        statement = an_import(seed_user)
        _a_swipe(seed_user, statement)
        db.session.flush()

        assert the_bar(a_bars(seed_user), the_merchant_id(seed_user, "Food Lion")) is None

    def test_a_line_naming_NO_merchant_puts_NOTHING_in_the_bars(
        self, app, db, seed_user,
    ):
        """THE FIRING CONTROL for the ``merchant.isnot(None)`` filter.

        A source naming no merchant keys no rule, so there is nothing the
        owner could ever have said about it -- and a bar that fired on ``None``
        would refuse every such line on every source that truncates its
        descriptions.  SECU's own OFX cuts 326 of 361 to the same 32
        characters.

        **The line here carries the card-payment category AND no merchant**,
        which is what makes this a control rather than an assertion: delete the
        ``isnot(None)`` filter at :func:`~._bars._card_payment_merchants` and
        ``None`` enters ``account_payments``, at which point every merchant-less
        line on the account is barred.  Two adversarial reviews 2026-08-24
        measured the case this replaces -- it staged nothing, so every set was
        empty and it asserted ``None is None`` while a redundant ``merchant is
        None`` branch in :meth:`bar_for` made the filter ungradeable from the
        other side too.  That branch is gone; this is the one guard and this is
        its control.
        """
        statement = an_import(seed_user)
        a_bank_line(
            seed_user, statement, amount="-793.23",
            description="ACH DEBIT CAPITAL ONE      MOBILE PMT",
            merchant=None, source_category=CARD_PAYMENT,
        )
        db.session.flush()

        bars = a_bars(seed_user)

        assert bars.filed.account_payments == frozenset()
        assert the_bar(bars, None) is None
        assert bars.pays_an_account(None) is False


class TestTheSourcesLabelOnlyASKS:
    """Where the bank's own words are read, and how far they reach.

    ``SOURCE_WORDS`` is keyed by :class:`~app.enums.StatementSourceEnum`, so a
    word means what it means only for the adapter that wrote it.  That keying
    had no firing control while the app read one bank (measured by mutation
    2026-08-24: the ``source_id`` clause deleted, this whole package stayed
    green); the credit card's OFX is the second adapter, and
    :meth:`test_ANOTHER_sources_identical_words_mean_nothing` is the control.
    """

    def test_EVERY_source_declares_its_own_card_payment_vocabulary(self):
        """THE FIRING CONTROL for the registry's fail-OPEN.

        A source absent from ``SOURCE_WORDS`` contributes no clause
        to the query, so no line it recorded is ever barred -- silently, with
        every test green.  ``statement_import._adapters``, which that map
        mirrors, fails LOUD in the same position by design; an adversarial
        review 2026-08-24 measured this one failing open.

        This is what makes adding an adapter a DECISION about what its words
        mean rather than an omission: a new member cannot land without an
        entry here, empty or not.  An empty set is a legitimate answer -- the
        credit card's OFX states no category, so it files nothing as a payment
        to another account -- and stating it is the point.
        """
        assert set(SOURCE_WORDS) == set(StatementSourceEnum)

    def test_the_category_is_read_from_the_SOURCE_that_recorded_it(
        self, app, db, seed_user,
    ):
        """``source_category`` is one source's private vocabulary.

        The model rules it "kept as provenance and never read as logic", and
        the reading here is the narrow exception the developer ruled: it may
        require an answer and may never supply one.  Keyed by the ADAPTER, so a
        second source's identical spelling of a different meaning cannot fire
        this one's rule -- which is why the join to ``statement_imports`` is
        part of the derivation rather than an assumption.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        db.session.flush()

        assert a_bars(seed_user).filed.account_payments == frozenset(
            {a_merchant(seed_user, CARD_MERCHANT).id},
        )

    def test_ANOTHER_sources_identical_words_mean_nothing(
        self, app, db, seed_user,
    ):
        """THE FIRING CONTROL for the ``source_id`` clause, both ways round.

        SECU's category on a line the credit card's OFX brought says nothing
        about an account payment, and the OFX's payment name on a line SECU
        brought is not a payment to this account: SECU's statement is a
        checking account's, and a line there reading so is money leaving for a
        card.  Read either word without asking whose it is and one of these
        sets fills.
        """
        _a_card_payment(
            seed_user,
            an_import(
                seed_user, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
            ),
        )
        a_bank_line(
            seed_user, an_import(seed_user), amount="-800.00",
            merchant="CAPITAL ONE MOBILE PYMT", sequence_in_group=1,
        )
        a_bank_line(
            seed_user, an_import(seed_user), amount="15.00",
            merchant="CASH BACK", sequence_in_group=2,
        )
        db.session.flush()

        filed = a_bars(seed_user).filed

        assert filed.account_payments == frozenset()
        assert filed.payments_received == frozenset()
        assert filed.cash_back == frozenset()

    def test_another_category_from_the_same_source_is_not_one(
        self, app, db, seed_user,
    ):
        """The firing control for the category comparison itself.

        Widen it to "any Financial Services category" and this fails: the
        developer's own statement carries `$13,376.65` of funds transfers and
        `$2,250.00` of Fidelity investing under that prefix, none of them a
        card payment.
        """
        statement = an_import(seed_user)
        a_bank_line(
            seed_user, statement, amount="-1910.95", merchant="Funds Transfer",
            source_category="Financial Services/Transfers",
        )
        db.session.flush()

        assert a_bars(seed_user).filed.account_payments == frozenset()

    def test_a_second_spelling_of_one_payee_is_a_second_merchant(
        self, app, db, seed_user,
    ):
        """Measured: SECU renamed this payee mid-year, and both are flagged.

        Three of the developer's 15 Capital One lines read
        ``Capital One Mobile Pmt`` and twelve read ``Capital One Credit
        Card``; the string changed between 2026-02-17 and 2026-02-27.  A guard
        that keyed only on what the owner had answered would have missed the
        three, and this is the half of the design that does not: the source
        files BOTH under its card-payment category, so both are asked about.
        """
        statement = an_import(seed_user)
        _a_card_payment(seed_user, statement)
        _a_card_payment(
            seed_user, statement, amount="-1149.53", sequence=1,
            merchant=OLD_CARD_MERCHANT,
        )
        db.session.flush()

        bars = a_bars(seed_user)

        assert bars.filed.account_payments == frozenset({
            a_merchant(seed_user, CARD_MERCHANT).id,
            a_merchant(seed_user, OLD_CARD_MERCHANT).id,
        })
        assert the_bar(bars, the_merchant_id(seed_user, OLD_CARD_MERCHANT)) is (
            CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD
        )

    def test_ANOTHER_accounts_lines_do_not_reach_this_accounts_bars(
        self, app, db, seed_user, seed_second_user,
    ):
        """The scope, which the composite join is what makes structural.

        A rule is stated per account
        (``uq_merchant_rules_account_merchant``) and so is the
        evidence behind it: a card payment recorded on another account says
        nothing about what this account's lines are.  The join carries the
        account on BOTH sides (``fk_bank_statement_lines_import_account``), so
        the narrowing is the key rather than a filter a reader could forget.
        """
        other = an_import(seed_second_user)
        _a_card_payment(seed_second_user, other)
        db.session.flush()

        assert a_bars(seed_user).filed.account_payments == frozenset()
        assert a_bars(seed_second_user).filed.account_payments == frozenset({
            a_merchant(
                seed_second_user, CARD_MERCHANT,
                account=seed_second_user["account"],
            ).id,
        })

    def test_the_set_holds_the_LINES_merchant_not_the_filing_sightings(
        self, app, db, seed_user,
    ):
        """A line filed as a card payment by one sighting, named by another.

        The set feeds :meth:`~app.services.statement_match.CreationBars
        .bar_for`, which is asked of a LINE's merchant -- the earliest
        surviving sighting that names one (ruling **R-BI16**) -- so the
        merchant it must hold is that one, whichever sighting carried the
        card-payment category.  Here the EARLIEST sighting names
        ``Capital One Credit Card`` and files under no category; a LATER
        sighting of the same line files under SECU's card-payment words and
        names ``Capital One Mobile Pmt``.  The line's merchant is the first;
        the set must hold the first, and only the first.

        **THE FIRING CONTROL for the read's correlation.**  This reader
        encloses the line's merchant subquery in a statement that joins the
        sightings and the imports itself; a subquery whose sightings
        correlate to the OUTER joined row reads the filing one, and the set
        holds ``Capital One Mobile Pmt``.  Measured 2026-09-18: rewrite
        ``_stated_by_the_naming_sighting`` with an implicit ``FROM`` (the
        tables named only in its ``WHERE``) and no
        ``.correlate(BankStatementLine)``, and this reads
        ``frozenset({<Mobile Pmt>}) == frozenset({<Credit Card>})``; either
        defence alone -- the explicit join chain, or the correlate -- keeps
        it green, and the correlate is the one that holds under both forms.
        """
        earlier = an_import(
            seed_user, created_at=datetime(2026, 3, 1, 12, tzinfo=timezone.utc),
        )
        later = an_import(
            seed_user, created_at=datetime(2026, 3, 2, 12, tzinfo=timezone.utc),
        )
        line = a_bank_line(
            seed_user, earlier, amount="-793.23",
            description="ACH DEBIT CAPITAL ONE (Capital One Credit Card)",
            merchant=CARD_MERCHANT, source_category=None,
        )
        a_sighting(
            seed_user, later, line,
            description="CAPITAL ONE MOBILE PMT", merchant=OLD_CARD_MERCHANT,
            source_category=CARD_PAYMENT,
        )
        db.session.flush()

        bars = a_bars(seed_user)

        assert line.merchant_id == a_merchant(seed_user, CARD_MERCHANT).id
        assert bars.filed.account_payments == frozenset({line.merchant_id})
        assert the_bar(bars, line.merchant_id) is (
            CreationBar.PAYS_AN_ACCOUNT_YOU_HOLD
        )
