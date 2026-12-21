"""The kind vocabulary (:mod:`app.services.paycheck_line_kinds`) covers every kind.

Plan step **salary:S11-e** (**ruling#2639**) split the pre-tax kind in
two, and step#2638 (**ruling#5261**, **ruling#5264**) added "Taxed, not paid
to you".  Each kind needs a label and a group heading, or a page that words
it raises ``KeyError``.  The S11-e kind is a DEDUCTION, so it may fund an
account and the contribution feed reads it; the step#2638 kind is an
earning that is never paid, so it funds nothing.
"""

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.services import paycheck_line_kinds


class TestEveryKindIsWorded:
    """Labels, group headings and the select's offer set, kind by kind."""

    def test_every_kind_has_a_label_and_a_group_heading(self):
        """Both maps are keyed by exactly the enum's members."""
        assert set(paycheck_line_kinds.LABELS) == set(PaycheckLineKindEnum)
        assert set(paycheck_line_kinds.GROUP_LABELS) == set(PaycheckLineKindEnum)

    def test_the_two_pre_tax_kinds_carry_the_rulings_words(self):
        """ruling#2639's labels, word for word, as both label and heading."""
        for member, words in (
            (PaycheckLineKindEnum.PRE_FICA_DEDUCTION, "Pre-tax, all payroll taxes"),
            (PaycheckLineKindEnum.PRE_TAX_DEDUCTION, "Pre-tax, income tax only"),
        ):
            assert paycheck_line_kinds.LABELS[member] == words
            assert paycheck_line_kinds.GROUP_LABELS[member] == words

    def test_the_select_offers_the_six_kinds_in_waterfall_order(self):
        """The select lists the kinds in waterfall order.

        The taxed-not-paid kind sits after the taxable earnings it joins in
        the taxed gross, and the all-payroll-taxes kind between it and the
        other pre-tax kind.
        """
        assert [label for _id, label in paycheck_line_kinds.kind_options()] == [
            "Taxable earning", "Taxed, not paid to you", "Pre-tax, all payroll taxes",
            "Pre-tax, income tax only", "Post-tax deduction", "After-tax earning",
        ]

    def test_the_taxed_not_paid_kind_carries_the_rulings_words(self):
        """ruling#5264's label, word for word, as both label and heading."""
        member = PaycheckLineKindEnum.IMPUTED_INCOME
        assert paycheck_line_kinds.LABELS[member] == "Taxed, not paid to you"
        assert paycheck_line_kinds.GROUP_LABELS[member] == "Taxed, not paid to you"


class TestTheSideOfEachKind:
    """Which kinds are deductions, read by id."""

    @pytest.mark.parametrize("member, deduction", [
        (PaycheckLineKindEnum.TAXABLE_EARNING, False),
        (PaycheckLineKindEnum.IMPUTED_INCOME, False),
        (PaycheckLineKindEnum.PRE_FICA_DEDUCTION, True),
        (PaycheckLineKindEnum.PRE_TAX_DEDUCTION, True),
        (PaycheckLineKindEnum.POST_TAX_DEDUCTION, True),
        (PaycheckLineKindEnum.AFTER_TAX_EARNING, False),
    ])
    def test_the_three_deduction_kinds_are_deductions(self, member, deduction):
        """Both pre-tax kinds and the post-tax kind leave the paycheck; earnings do not."""
        kind_id = ref_cache.paycheck_line_kind_id(member)
        assert paycheck_line_kinds.is_deduction(kind_id) is deduction


class TestTheTwoPreTaxKinds:
    """The one statement of which kinds are pre-tax, and its order (task#2715)."""

    def test_the_all_payroll_taxes_kind_comes_first(self):
        """The engine prices a paycheck's pre-tax lines in this order, so it is pinned.

        Waterfall order: the all-payroll-taxes kind leaves the Social
        Security and Medicare wages before the income-tax-only kind leaves
        the taxable wage.
        """
        assert paycheck_line_kinds.PRE_TAX_KINDS == (
            PaycheckLineKindEnum.PRE_FICA_DEDUCTION, PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
        )

    def test_the_ids_are_the_two_kinds_ids(self):
        """What the salary page's chip compares a stored id against."""
        assert paycheck_line_kinds.pre_tax_kind_ids() == frozenset({
            ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.PRE_FICA_DEDUCTION),
            ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.PRE_TAX_DEDUCTION),
        })


class TestWhatEachKindDoes:
    """The one table of what a kind does, and the sets read off it (ruling#5263, step#2638)."""

    def test_the_table_states_each_kind_by_hand(self):
        """Each kind's effect on the payroll taxes' wages, the income-tax wage and the deposit.

        Written out here from the waterfall, not read back from the module: a
        taxable earning joins all three; an amount taxed and not paid joins
        both wages and never the deposit (ruling#5261); the all-payroll-taxes
        kind leaves all three; the income-tax-only kind leaves the income-tax
        wage and the deposit; a post-tax deduction leaves the deposit alone;
        an after-tax earning joins the deposit alone.
        """
        effect = paycheck_line_kinds.KindEffect
        assert paycheck_line_kinds.EFFECTS == {
            PaycheckLineKindEnum.TAXABLE_EARNING: effect(1, 1, 1),
            PaycheckLineKindEnum.IMPUTED_INCOME: effect(1, 1, 0),
            PaycheckLineKindEnum.PRE_FICA_DEDUCTION: effect(-1, -1, -1),
            PaycheckLineKindEnum.PRE_TAX_DEDUCTION: effect(0, -1, -1),
            PaycheckLineKindEnum.POST_TAX_DEDUCTION: effect(0, 0, -1),
            PaycheckLineKindEnum.AFTER_TAX_EARNING: effect(0, 0, 1),
        }

    def test_the_sets_are_the_kinds_the_table_gives_them(self):
        """Every named set, each in waterfall order, as the six kinds make them.

        The gross is the money paid, so the taxed-not-paid kind is in the
        taxed gross and not the gross (ruling#5262); it moves both taxed
        wages, so it is in the Social Security and Medicare kinds and the
        taxed kinds the stub picker compares; it is no deduction.
        """
        kinds = PaycheckLineKindEnum
        assert paycheck_line_kinds.GROSS_KINDS == (kinds.TAXABLE_EARNING,)
        assert paycheck_line_kinds.TAXED_GROSS_KINDS == (
            kinds.TAXABLE_EARNING, kinds.IMPUTED_INCOME,
        )
        assert paycheck_line_kinds.PRE_FICA_KINDS == (kinds.PRE_FICA_DEDUCTION,)
        assert paycheck_line_kinds.POST_TAX_KINDS == (kinds.POST_TAX_DEDUCTION,)
        assert paycheck_line_kinds.AFTER_TAX_KINDS == (kinds.AFTER_TAX_EARNING,)
        assert paycheck_line_kinds.FICA_KINDS == (
            kinds.TAXABLE_EARNING, kinds.IMPUTED_INCOME, kinds.PRE_FICA_DEDUCTION,
        )
        assert paycheck_line_kinds.TAXED_KINDS == (
            kinds.TAXABLE_EARNING, kinds.IMPUTED_INCOME, kinds.PRE_FICA_DEDUCTION,
            kinds.PRE_TAX_DEDUCTION,
        )
        assert paycheck_line_kinds.DEDUCTION_KINDS == frozenset({
            kinds.PRE_FICA_DEDUCTION, kinds.PRE_TAX_DEDUCTION, kinds.POST_TAX_DEDUCTION,
        })

    def test_a_kind_the_table_leaves_out_is_refused(self, monkeypatch):
        """A member with no entry raises when a set is read off the table, as it would at load."""
        monkeypatch.delitem(paycheck_line_kinds.EFFECTS, PaycheckLineKindEnum.AFTER_TAX_EARNING)
        with pytest.raises(KeyError):
            # Pylint: ``protected-access`` -- the module's own reader of the
            # table, called as its load calls it.
            paycheck_line_kinds._kinds(  # pylint: disable=protected-access
                lambda does: does.deposit > 0,
            )
