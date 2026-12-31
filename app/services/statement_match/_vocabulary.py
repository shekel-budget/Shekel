"""What a SOURCE's own words say one merchant's lines are.

Plan step ``bank_import:X-ga``, ruling **R-GJ**, and task#5052 of
``bank_import:X-hf`` (card step#1242).  A source has its own words for a line --
a category, or a name -- and translating them into a fact the rest of the app
can act on is the adapter layer's knowledge (ruling **R-FP**'s seam).  Three
facts are translated here and no other:

* a line PAID ANOTHER ACCOUNT the owner holds rather than bought something,
  which SECU says by category on a checking statement;
* a line is A PAYMENT MADE TO THIS ACCOUNT, which Capital One says by name on
  the card's own statement;
* a line is CASH BACK the card gave, said the same way.

**The first two are the two ends of one movement, told apart because a line
with no transfer to match means something different at each end.**  A card's
payment line is offered the card side of its transfer among the card's other
rows, and still needs the owner without one.  Checking's line is suggested only a
transfer into a card or a loan (ruling#5793), and without one it is listed apart,
off the count of what needs the owner, because the account it paid may not be in
the app yet (ruling#5257).

**Several modules ask it and none may import another**, which is why it is a
leaf.  :mod:`._bars` asks it of a LINE, to decide which act could record it;
:mod:`._stating` asks it of a SUBMISSION, to refuse an answer such a merchant
cannot take; :mod:`._skipping` asks it before a skip.  A second spelling of
*which words mean this* across those is the duplication a money rule may least
afford.

**It would live beside the adapter if it could.**  ``statement_import`` is
where a source's own words are read, and that package imports this one
(``_undo`` takes ``release_matches``), so the edge back would be a cycle.
The layering is inverted there rather than here; step#5952 moves the adapters
below both packages and the words onto them, not worked around by a private
import.

**It is CODE and not a table** (step#1034's Decision on question#2424,
2026-12-22).  The words are how one bank writes its file, which the adapter
that reads the file knows, and no screen edits them: a table would be filled
from here, a second home for each word, and would compare text with the bank's
text as this does.

**It is READ from the words and never stored beside them.**  The words are
stored, on the sighting, so a word added here answers for every line already
imported; a stored verdict would leave those lines behind.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a
frozen value out, no Flask import, no clock read.  It READS and never writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app import ref_cache
from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.account import Account
from app.models.merchant import Merchant
from app.models.statement_import import (
    BankStatementLine,
    StatementImport,
    StatementLineSighting,
)
from app.services.account_projection import is_revolving

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from collections.abc import Callable

    from sqlalchemy.sql import ColumnElement


@dataclass(frozen=True)
class SourceWords:
    """The words ONE source writes for the three facts this module translates.

    **No field has a default**, so an adapter cannot be added without saying,
    for each fact, which words mean it or that none do.

    Attributes:
        account_payment_categories: The category strings, verbatim, that say a
            line paid another account the owner holds.
            **The word is a card-payment one and the assertion is wider, and
            that is the correction rather than sloppiness.**  A first version
            read SECU's as *this is a credit card payment*, which is false of 7
            of the 22 lines SECU files under it -- they are the `$531.94` Van
            Loan car payment.  What is true of all 22 is that the money went to
            an account the owner holds, and that is the only fact this rests
            on: neither a card payment nor a loan payment is spending.
        payment_received_names: ``LIKE`` patterns over the name a source gives
            a line that is a payment made TO the account its statement is for.
        cash_back_names: The same, for cash back the card gave.
    """

    account_payment_categories: "frozenset[str]"
    payment_received_names: "tuple[str, ...]"
    cash_back_names: "tuple[str, ...]"


#: Each SOURCE's own words.  Keyed by the adapter rather than by the string
#: alone, because a word is a source's private vocabulary: two banks may spell
#: one meaning differently and one spelling differently, and a set unioned
#: across sources would quietly apply one bank's meaning to another's words.
#:
#: **SECU** says it by category, verbatim, measured on the developer's
#: 2026-08-16 export: 22 of the 378 recorded lines carry it.  Its statement is
#: a checking account's, so nothing on it is a payment to that account.
#:
#: **Capital One** states no category in its card's OFX, so it says it by name.
#: Measured 2026-12-21 over the three real files: every payment is named
#: ``CAPITAL ONE``, one word for how it was made (``MOBILE`` or ``ONLINE``),
#: then ``PYMT``; the word in the middle is left open, because a payment made
#: another way is still a payment, and one this missed would be offered as a
#: refund to file in an envelope.  Cash back is one of two names, stated whole:
#: one this missed is asked about like any other money coming in, and records
#: nothing by itself.  The CSV of the same download cannot tell the two apart
#: -- it files both under one category.
#:
#: **It must name EVERY member of the enum, including with nothing**, and
#: the reason is a fail-open an adversarial review 2026-08-24 measured: a
#: source absent from this map contributes no clause, so no line it recorded is
#: ever barred and no test fails.  ``statement_import._adapters`` -- which this
#: mirrors -- fails LOUD in the same position ("a member that gains no entry
#: here fails at the lookup below with a message naming it"), and a registry
#: that fails open beside one that fails loud is the asymmetry that lets
#: an adapter silently retire a bar.  ``TestTheSourcesLabelOnlyASKS`` (``test_bars``)
#: asserts the totality, so adding a member without deciding its words breaks
#: the suite rather than the guard.
SOURCE_WORDS = {
    StatementSourceEnum.SECU_CHECKING_CSV: SourceWords(
        account_payment_categories=frozenset({
            "Financial Services/Credit Card Payment",
        }),
        payment_received_names=(),
        cash_back_names=(),
    ),
    StatementSourceEnum.CAPITAL_ONE_CARD_OFX: SourceWords(
        account_payment_categories=frozenset(),
        payment_received_names=("CAPITAL ONE % PYMT",),
        cash_back_names=("CASH BACK", "CREDIT-CASH BACK REWARD"),
    ),
}


@dataclass(frozen=True)
class FiledMerchants:
    """This account's merchants whose lines its sources say something about.

    Every set holds merchant ROW IDS (plan step ``bank_import:X-gd-1``).  A line
    naming no merchant contributes to none -- a rule cannot be keyed on it, so
    neither can a bar, and every reader is total over ``None`` BECAUSE of that
    rather than beside it.

    Attributes:
        account_payments: Whose lines paid ANOTHER account the owner holds.
        payments_received: Whose lines are payments made TO this account.
        cash_back: Whose lines are cash back this card gave, or took back.
            Empty where the account is no card (:meth:`redeems_cash_back`).
    """

    account_payments: "frozenset[int]"
    payments_received: "frozenset[int]"
    cash_back: "frozenset[int]"

    def redeems_cash_back(self, merchant_id: "int | None") -> bool:
        """Return whether this merchant's lines are this card's cash back.

        **The one test of it**, asked by the routing and the ADD doors through
        :meth:`~._bars.CreationBars.redeems_cash_back` and by MATCH and
        TRANSFER through the pass (:attr:`~._scope.ReviewScope.filed`,
        task#6256).

        **On a card only.**  A source's words say the line is cash back, and
        only a credit card holds cash back (:mod:`app.card_only_infrastructure`):
        the same words on another account's import name nothing this app can
        hold, so such a line is the ordinary deposit it always was.

        Args:
            merchant_id: The line's merchant row, or ``None``, which no set
                here holds.

        Returns:
            Whether it is one.
        """
        return merchant_id in self.cash_back


def _named_like(patterns: "tuple[str, ...]"):
    """Return the clause admitting a sighting whose merchant's name fits one.

    Args:
        patterns: ``LIKE`` patterns, possibly none.

    Returns:
        The clause; ``FALSE`` for no pattern.
    """
    return db.or_(db.false(), *(Merchant.name.like(one) for one in patterns))


def _said_by_its_source(clause_for: "Callable[[SourceWords], ColumnElement]"):
    """Return the clause: the sighting's own source says it, in its own words.

    Args:
        clause_for: What one source's :class:`SourceWords` ask of a sighting.

    Returns:
        The clause over every source in :data:`SOURCE_WORDS`, each asked only
        of the sightings that source recorded.
    """
    return db.or_(*(
        db.and_(
            StatementImport.source_id == ref_cache.statement_source_id(source),
            clause_for(words),
        )
        for source, words in SOURCE_WORDS.items()
    ))


def filed_merchants(account_id: int) -> FiledMerchants:
    """Return the merchants this account's sources say something about.

    ONE statement over the account's whole recorded history rather than over
    this pass's leftovers, and the reason is the reason
    :func:`~._rules.account_merchants` spans the whole account too: a merchant
    whose every line is already matched is still one the owner may want to
    answer for, and the next statement will bring more of it.

    The SOURCE is joined rather than assumed, because its words are its private
    vocabulary and an account may hold lines from several (ruling **R-FP**'s
    adapter seam).  **A line is filed by a SIGHTING of it** since plan step
    ``bank_import:X-f6b-1``: the read walks line -> sighting -> import, and a
    line qualifies when ANY import of a source said so in that source's words.
    **The merchant it answers with is the LINE's** -- the earliest surviving
    sighting's, the read
    :attr:`~app.models.statement_import.BankStatementLine.merchant_id` is
    (ruling **R-BI16**) -- and not the filing sighting's, because the bar
    this set feeds is asked of a line's merchant
    (:meth:`~._bars.CreationBars.bar_for`); the two are one sighting's
    except where two sources named a known line two words, and the line's
    answer is the one the bar is asked about.  **What narrows the read to this
    account is the explicit filter on the LINE**, not the joins: an
    adversarial review 2026-08-24 measured a first version of this sentence
    claiming a composite key made the narrowing structural, and reducing the
    join to the bare id left the account test green.  The composite halves
    are still stated, because a join that could pair a line with another
    account's sighting or import would be wrong even where a filter saves it
    -- but the filter is the guard, and
    ``test_another_accounts_lines_do_not_reach_this_accounts_bars`` is what
    grades it.

    Args:
        account_id: The account being reviewed.

    Returns:
        The :class:`FiledMerchants`.
    """
    pays_another = _said_by_its_source(
        lambda words: StatementLineSighting.source_category.in_(
            sorted(words.account_payment_categories),
        ),
    )
    received = _said_by_its_source(
        lambda words: _named_like(words.payment_received_names),
    )
    cash_back = _said_by_its_source(
        lambda words: _named_like(words.cash_back_names),
    )
    rows = (
        db.session.query(
            BankStatementLine.merchant_id,
            # A category is NULL where a source states none and a name is where
            # it names no merchant, and NULL is not "filed as nothing".
            db.func.coalesce(pays_another, db.false()),
            db.func.coalesce(received, db.false()),
            db.func.coalesce(cash_back, db.false()),
        )
        .join(StatementLineSighting, StatementLineSighting.of_its_line())
        .join(StatementImport, StatementLineSighting.of_its_import())
        .outerjoin(Merchant, db.and_(
            Merchant.id == StatementLineSighting.merchant_id,
            Merchant.account_id == StatementLineSighting.account_id,
        ))
        .filter(
            BankStatementLine.account_id == account_id,
            BankStatementLine.merchant_id.isnot(None),
            db.or_(pays_another, received, cash_back),
        )
        .distinct()
        .all()
    )
    return FiledMerchants(
        account_payments=frozenset(row[0] for row in rows if row[1]),
        payments_received=frozenset(row[0] for row in rows if row[2]),
        cash_back=(
            frozenset(row[0] for row in rows if row[3])
            if is_revolving(db.session.get(Account, account_id))
            else frozenset()
        ),
    )
