"""Where recording a bank line would put it: the four homes the double-count question asks of.

:func:`~._already_held.already_held` asks which rows could already be one bank
line, and a row counts for being where recording the line would put it.  Each
home here answers that for one kind of act, and carries the words its
sentences need: a charge or a refund goes in an envelope
(:class:`EnvelopeHome`), a deposit joins the income (:class:`IncomeHome`), a
card's cash back goes under its Cash back item (:class:`RedemptionHome`), and a
TRANSFER makes one more transfer between two accounts (:class:`TransferHome`).

They share no base class: they are four values with the same attributes, and
the one reader takes their union.  *They stood in :mod:`._already_held` until
task#6256*, which took that module to the 1,000-line ceiling.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in,
frozen dataclasses out, no Flask import, no query.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ._cash_back_lines import CashBackLines
    from ._offers import BankLine
    from ._subjects import CandidateRow


#: :attr:`EnvelopeHome.not_twice` for both homes ADD records a line in.
_DO_NOT_ADD = "do not add it too"


@dataclass(frozen=True)
class EnvelopeHome:
    """The envelopes recording a charge or a refund would put it in.

    Attributes:
        envelopes: What each is called, by its DEFINITION's id, which names an
            envelope across pay periods (``transactions.template_id``).  A
            definition and not one period's row, because the day on a purchase
            logged by hand is a guess that crosses paydays.  Empty where no
            rule names an envelope and the owner has picked none.
    """

    envelopes: "dict[int, str]"

    #: What the glyph's title adds about where the rows were found.
    glyph_where: ClassVar[str] = (
        ", named for this merchant or inside its envelope"
    )

    #: What the owner must not do where the line is money they have already
    #: written down on another account, after "If this line is that money".
    not_twice: ClassVar[str] = _DO_NOT_ADD

    #: Whether a row on ANOTHER account counts at exactly the bank's amount,
    #: with no name in common.  :meth:`holds` is never asked of one.
    exact_amount_counts_elsewhere: ClassVar[bool] = True

    #: The rule limiting what the line may be matched to: a
    #: :class:`RedemptionHome`'s alone, for cash back.
    cash_back: ClassVar[None] = None

    @property
    def where(self) -> str:
        """Return where a row this home holds was found, for a sentence.

        Returns:
            ``inside Groceries``, or ``inside Groceries or Household``.
        """
        return f"inside {' or '.join(self.envelopes.values())}"

    def holds(self, row: "CandidateRow", _line: "BankLine") -> bool:
        """Return whether *row* is already in one of these envelopes.

        A purchase in one counts whatever it is called or worth, so this does
        not read the line :meth:`IncomeHome.holds` does.

        Args:
            row: A candidate for the line.

        Returns:
            Whether the row is a purchase in one of them.  No other kind of
            row is IN an envelope, so none carries an
            ``envelope_definition_id``.
        """
        return row.envelope_definition_id in self.envelopes


@dataclass(frozen=True)
class IncomeHome:
    """What recording a deposit as income would file it under.

    Attributes:
        category_id: The income category the owner's rule names for this payer,
            or ``None`` where recording it would file it under none.
    """

    category_id: "int | None"

    #: See :attr:`EnvelopeHome.glyph_where`.  A deposit has no envelope.
    glyph_where: ClassVar[str] = ""

    #: See :attr:`EnvelopeHome.where`.
    where: ClassVar[str] = "dated near it"

    #: See :attr:`EnvelopeHome.not_twice`.
    not_twice: ClassVar[str] = _DO_NOT_ADD

    #: See :attr:`EnvelopeHome.exact_amount_counts_elsewhere`.
    exact_amount_counts_elsewhere: ClassVar[bool] = True

    #: See :attr:`EnvelopeHome.cash_back`.
    cash_back: ClassVar[None] = None

    def holds(self, row: "CandidateRow", line: "BankLine") -> bool:
        """Return whether *row* could be this deposit already written down.

        **With no rule, every arriving row could be**, because nothing says
        what the deposit is.  A refund logged by hand is one of them: it is
        money arriving too.

        **With a rule, a row the owner filed under some OTHER category is
        weaker evidence, and only there does the amount have a say.**  A
        ``$0.15`` dividend is not the ``$2,473.38`` salary beside it, and asking
        would stop the rule filing any dividend near an unmatched paycheck.
        But a payer's ``$312.00`` can be the ``$300.00`` reimbursement written
        down under another category, and no one is there to notice when a rule
        files it.  So such a row counts where the deposit covers it, as it did
        before ruling#5150, which asked for more warnings and not fewer.

        Args:
            row: A candidate for *line*.
            line: The deposit.

        Returns:
            Whether the row counts.
        """
        return (
            self.category_id is None
            or row.category_id in (None, self.category_id)
            or row.cash_amount <= line.amount
        )


@dataclass(frozen=True)
class RedemptionHome:
    """The card's Cash back item, which a cash-back line is recorded under.

    One of the homes :func:`~._already_held.already_held` asks about, and the
    only one whose line may be matched to nothing outside it.

    Attributes:
        cash_back: The rule, for which rows the line may be matched to.
    """

    cash_back: "CashBackLines"

    #: See :attr:`EnvelopeHome.glyph_where`.
    glyph_where: ClassVar[str] = ""

    #: See :attr:`EnvelopeHome.where`.
    where: ClassVar[str] = "dated near it"

    #: See :attr:`EnvelopeHome.exact_amount_counts_elsewhere`.
    exact_amount_counts_elsewhere: ClassVar[bool] = True

    def holds(self, row: "CandidateRow", line: "BankLine") -> bool:
        """Return whether *row* could be this cash back already written down.

        Every arriving row could be, as for a deposit no rule answers
        (:meth:`IncomeHome.holds`): the money could be written down as a
        redemption, as income or as a refund.

        **But a side of a transfer only at exactly the line's amount** (a
        Decision on step#5198).  A payment from Checking is not the card's
        cash back: the bank names the two apart.  Until then a $400.00 payment
        no line was matched to yet held $25.00 of cash back at import, and the
        card said to delete the payment if they were the same money.  At the
        line's own amount the owner may have written the cash back down as a
        transfer, so that one is still asked about.

        Args:
            row: A candidate for *line*, on the card.
            line: The cash-back line.

        Returns:
            Whether the row counts.
        """
        return row.transfer_id is None or row.cash_amount == line.amount


@dataclass(frozen=True)
class TransferHome:
    """The transfers a TRANSFER would make one more of: those with the other account.

    step#5047, ruling#5258 and ruling#5461.  A transfer the owner planned or
    recorded between the line's account and the one they named could be
    this line at any figure: a $450.00 card payment planned, and the bank's
    $500.00 paying it.

    Attributes:
        other_account_id: The account the owner named as the other end.
        other_account_name: What it is called, for the sentences.
    """

    other_account_id: int
    other_account_name: str

    #: See :attr:`EnvelopeHome.not_twice`.
    not_twice: ClassVar[str] = "do not make a transfer of it too"

    #: See :attr:`EnvelopeHome.exact_amount_counts_elsewhere`.  Beside the
    #: transfers :meth:`holds` finds, TRANSFER asks by name alone (ruling#5461).
    exact_amount_counts_elsewhere: ClassVar[bool] = False

    #: See :attr:`EnvelopeHome.cash_back`.
    cash_back: ClassVar[None] = None

    @property
    def glyph_where(self) -> str:
        """Return what the glyph's title adds about where the rows were found.

        Returns:
            The clause, naming the other account.
        """
        return (
            f", named for this merchant or moving to or from "
            f"{self.other_account_name}"
        )

    @property
    def where(self) -> str:
        """Return where a row this home holds was found, for a sentence.

        Returns:
            ``moving to or from Everyday Card``.
        """
        return f"moving to or from {self.other_account_name}"

    def holds(self, row: "CandidateRow", _line: "BankLine") -> bool:
        """Return whether *row* is one side of a transfer with the other account.

        Planned or settled, at any figure: :func:`~._already_held.already_held` has already asked
        that it moves the line's way near its day, and the figure is what the
        question is for.

        Args:
            row: A candidate for the line, on the line's account.

        Returns:
            Whether the row is a side of a transfer whose other end is the
            account the owner named (:attr:`~._subjects.CandidateRow
            .other_account_id`).
        """
        return (
            row.transfer_id is not None
            and row.other_account_id == self.other_account_id
        )
