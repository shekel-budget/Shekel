"""The completeness gate: every field the schema package declares is classified, every one that
names a row is strict about the id it carries, and no registry holds a stale or false entry.
"""

import ast
from datetime import date
from decimal import Decimal

import pytest
from marshmallow import ValidationError, fields

from app.enums import BusinessDayShiftEnum
from app.schemas.validation import _helpers, _leftover, _recurrence
from app.schemas.validation._helpers import RowId
from app.schemas.validation.merchant_rules import SubmittedAnswer
from app.schemas.validation.transfers import BalanceAnswerField
from app.services.statement_match import (
    ReviewedDifference,
    ReviewedLine,
    ReviewedRow,
    RowKind,
    RuleAnswer,
)
from app.services.transfer_service import BalanceAnswer
from tests._empty import EMPTY_DICT
from tests._repo_root import REPO_ROOT

from ._helpers import (
    _field_callee,
    _LAX_INTEGER_SPELLINGS,
    _LAX_INTEGER_FACTORIES,
    _STRICT_ROW_ID_FACTORIES,
    _LAX_DECLARATIONS,
    _NON_INTEGER_FIELD_FACTORIES,
    _NON_INTEGER_FIELD_SPELLINGS,
    _STRICT_ROW_ID_SPELLINGS,
    _NON_ROW_ID_INTEGERS,
)


class TestNoIdFieldWasMissed:
    """The completeness gate -- what stops the 74th lax declaration.

    A sweep is only as good as the thing that notices the next one, and this
    arc's own history is four ``isdigit()`` sites accumulating with nothing
    watching.  This reads the schema package's source and fails on any
    ``fields.Integer`` that is not in :data:`_NON_ROW_ID_INTEGERS`.
    """

    @staticmethod
    def _id_fields_by_class():
        """Return ``{declaration line: field class name}`` for every ``*_id``.

        Parsed from the AST rather than by ``grep`` so a declaration split
        across lines, or one carrying a comment, is read the same as a
        one-liner.

        Returns:
            list of ``(file, lineno, attribute, field class)`` tuples.
        """
        package = REPO_ROOT / "app" / "schemas"
        found = []
        for path in sorted(package.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                # BOTH assignment forms.  ``ast.Assign`` is what the package
                # uses today; ``ast.AnnAssign`` (``account_id: int = ...``) is
                # a legal spelling a gate written for tomorrow must not be
                # blind to -- an adversarial review's finding.
                if isinstance(node, ast.Assign):
                    target = node.targets[0]
                elif isinstance(node, ast.AnnAssign):
                    target = node.target
                else:
                    continue
                if not isinstance(target, ast.Name):
                    continue
                call = node.value
                if not isinstance(call, ast.Call):
                    continue
                found.append(
                    (path.name, node.lineno, target.id, _field_callee(call)),
                )
        return found

    def test_the_alias_really_is_the_same_lax_field(self):
        """The premise for grading ``Int`` as well as ``Integer``.

        ``fields.Int`` is not a narrower field that happens to be lax -- it
        IS ``fields.Integer``, so a declaration written with the alias has
        exactly the defect this sweep removed while reading differently in
        source.  A gate over an AST sees the token, not the class.
        """
        assert fields.Int is fields.Integer
        assert {"Integer", "Int"} == _LAX_INTEGER_SPELLINGS

    def test_every_lax_factory_really_returns_a_lax_field(self):
        """The premise for grading a shared builder as a lax declaration.

        :data:`_LAX_INTEGER_FACTORIES` widens what the scan calls "declared
        lax", and a widened allowlist is the cheapest way past a gate -- the
        same hole ``test_every_strict_spelling_really_derives_from_row_id``
        closes on the strict side.  So each registered name is resolved and
        the field it builds is asserted to be the lax ``Integer`` and NOT a
        ``RowId``: a factory that started returning ``RowId`` would belong on
        the strict side, and one that returned something else entirely would
        mean the scan is grading a token that names nothing.
        """
        # Pylint: ``import-outside-toplevel`` -- resolved here so the
        # registry in ``_helpers.py`` stays a plain frozenset of names.  The rhythm's
        # factories moved to ``_pay_rhythm`` at plan step pay_calendar:C17-d-3.
        # pylint: disable=import-outside-toplevel
        from app.schemas.validation import _pay_rhythm, pay_periods

        modules = {
            "cadence_days_field": _pay_rhythm,
            "day_of_month_field": _pay_rhythm,
            "num_periods_field": pay_periods,
        }
        for factory_name in _LAX_INTEGER_FACTORIES:
            module = modules.get(factory_name)
            assert module is not None, (
                f"{factory_name} is registered as a lax field factory but this "
                "test does not know which module to resolve it from"
            )
            factory = getattr(module, factory_name, None)
            assert factory is not None, (
                f"{factory_name} is registered as a lax field factory but does "
                f"not exist in {module.__name__}"
            )
            built = factory(required=True)
            assert isinstance(built, fields.Integer), (
                f"{factory_name} is graded as a lax Integer declaration but "
                f"builds a {type(built).__name__}"
            )
            assert not isinstance(built, RowId), (
                f"{factory_name} builds a RowId, so it is STRICT and belongs "
                "in _STRICT_ROW_ID_SPELLINGS rather than here"
            )

    @staticmethod
    def _class_body_field_calls():
        """Return every ``attr = <call>(...)`` written in a CLASS body.

        A narrower reader than :meth:`_id_fields_by_class`, which walks whole
        modules and so also collects local variables inside functions
        (``row_id = parse_row_id(value)``).  Those are harmless to the arms
        that filter by callee name and fatal to an arm that asks "is every
        callee here one I recognise", so the completeness question gets a
        scan scoped to what a schema field actually IS: an attribute of a
        class.

        Returns:
            list of ``(file, attribute, callee token)`` tuples.
        """
        package = REPO_ROOT / "app" / "schemas"
        found = []
        for path in sorted(package.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                for stmt in node.body:
                    if isinstance(stmt, ast.Assign):
                        target = stmt.targets[0]
                    elif isinstance(stmt, ast.AnnAssign):
                        target = stmt.target
                    else:
                        continue
                    if not isinstance(target, ast.Name):
                        continue
                    if not isinstance(stmt.value, ast.Call):
                        continue
                    found.append((
                        path.name, target.id, _field_callee(stmt.value),
                    ))
        return found

    def test_the_class_body_scan_is_not_vacuous(self):
        """Premise: the narrower reader above is finding real declarations."""
        assert len(self._class_body_field_calls()) > 200

    def test_no_schema_field_is_built_by_an_unclassified_call(self):
        """Every field a schema declares is built by a callee this gate knows.

        The scan reads the callee TOKEN, so a field whose right-hand side is a
        call to something that is neither a marshmallow field class nor a
        registered builder is a field this gate cannot classify -- and an
        unclassifiable field is one the row-id sweep silently stops covering.
        That is not hypothetical: plan step X-ad-a added two shared builders
        to ``pay_periods.py`` and three real declarations left the sweep
        without anything failing.  Only the stale-allowlist arm noticed, and
        only because those three names happened to be allowlisted already --
        a new field would have vanished in silence.

        Failing here forces the next helper to declare which side it is on.
        """
        known = (
            _LAX_DECLARATIONS
            | _STRICT_ROW_ID_SPELLINGS
            | _STRICT_ROW_ID_FACTORIES
            | _NON_INTEGER_FIELD_SPELLINGS
            | _NON_INTEGER_FIELD_FACTORIES
        )
        unknown = sorted({
            (file, attr, cls)
            for file, attr, cls in self._class_body_field_calls()
            if cls not in known
        })
        assert not unknown, (
            "these schema attributes are built by a call this gate cannot "
            "classify, so they are outside the row-id sweep.  Register the "
            "callee: _LAX_INTEGER_FACTORIES if it builds a lax Integer, "
            "_STRICT_ROW_ID_SPELLINGS if it IS a RowId subclass a schema "
            "declares directly, _STRICT_ROW_ID_FACTORIES if it is a builder "
            "that returns one, "
            f"_NON_INTEGER_FIELD_FACTORIES if it builds neither: {unknown}"
        )

    def test_the_destination_field_is_strict_about_the_id_it_carries(self):
        """``PurchaseDestination`` names a ROW and is graded like one.

        It is listed as a non-integer spelling because it returns one of two
        things -- an envelope's id, or the string naming the "a new envelope"
        arm -- so it cannot derive from :class:`RowId` without lying about its
        own return type.  That listing would otherwise be the standing
        permission :data:`_NON_INTEGER_FIELD_SPELLINGS`' own docstring refuses,
        so the guarantee is asserted here directly: every spelling
        ``fields.Integer`` accepts and ``RowId`` refuses is refused by this
        field too.

        It matters because the id it carries is where a bank line's money goes.
        A laxer reading would let ``'007'`` name envelope 7 -- a real budget
        line, in a real pay period, that the owner never picked.
        """
        from app.schemas.validation.statements import (  # pylint: disable=import-outside-toplevel
            NEW_ENVELOPE,
            PurchaseDestination,
        )

        field = PurchaseDestination()
        for lax in ("\u0661\u0662", " 12 ", "+12", "1_0", "007", "-5", "0"):
            with pytest.raises(ValidationError):
                field.deserialize(lax)
        # ...and the two things it DOES accept.
        assert field.deserialize("12") == 12
        assert field.deserialize(NEW_ENVELOPE) == NEW_ENVELOPE

    def test_the_balance_answer_field_is_strict_about_the_id_it_carries(self):
        """``BalanceAnswerField`` names a typed BALANCE and is graded like every row id.

        :meth:`test_the_destination_field_is_strict_about_the_id_it_carries`'s terms
        (**ruling#5127**): listed as a non-integer spelling because it returns the
        balance and the answer together.  A laxer reading would let ``'out-007'`` say a
        payment is not in balance 7, which decides whether the card still owes it.
        """
        field = BalanceAnswerField()
        for lax in ("\u0661\u0662", " 12 ", "+12", "1_0", "007", "-5", "0", ""):
            for said in ("in", "out"):
                with pytest.raises(ValidationError):
                    field.deserialize(f"{said}-{lax}")
        for no_answer in ("12", "-12", "yes-12", "IN-12", "in", "in12"):
            with pytest.raises(ValidationError):
                field.deserialize(no_answer)
        # ...and the two things it DOES accept, spelled as the page posts them.
        for already_in in (True, False):
            answer = BalanceAnswer(12, already_in)
            assert field.deserialize(answer.posted) == answer

    def test_the_shown_lines_field_is_strict_about_the_ids_it_carries(self):
        """``ShownIds`` names BANK LINES and is graded like every row id.

        :meth:`test_the_destination_field_is_strict_about_the_id_it_carries`'s
        terms (plan step ``credit_card:CC-5-4a-5``): listed as a non-integer
        spelling because it returns a set of ids, so the guarantee is asserted
        here -- each comma-separated part is read exactly as ``RowId`` reads
        one, in any position.

        It matters because the ids are what the removal act compares a press
        against (ruling **R-CC127**): a laxer reading would let ``'007'`` name
        line 7, so a crafted press could claim to have shown a line its page
        never named.
        """
        field = _helpers.ShownIds()
        for lax in (
            "\u0661\u0662", " 12 ", " 12", "12 ", "+12", "1_0", "007", "-5",
            "0", "",
        ):
            with pytest.raises(ValidationError):
                field.deserialize(lax)
            with pytest.raises(ValidationError):
                field.deserialize(f"12,{lax}")
        # An empty PART is no id either, wherever the stray comma sits.
        for gap in ("12,,7", ",12", "12,", ","):
            with pytest.raises(ValidationError):
                field.deserialize(gap)
        # ...and what it DOES accept: one id, several, repeats folded.
        assert field.deserialize("12") == frozenset({12})
        assert field.deserialize("12,7,12") == frozenset({7, 12})

    def test_an_empty_shown_lines_loads_as_present(self):
        """``""`` is a page that named nothing -- PRESENT, as ``None`` -- and absence stays
        absence.

        The difference :class:`~app.schemas.validation._helpers.ShownIds`'
        ``allow_none`` exists for (review finding H1's schema cases): a full
        popover posts the field empty, the grid's one-click posts none, and
        ``routes._shown_lines.read_posted`` reads the two differently.
        """
        schema = _helpers.ShownLinesSchema()
        assert schema.load({"shown_lines": ""}) == {"shown_lines": None}
        assert schema.load({}) == EMPTY_DICT

    def test_the_reviewed_row_field_is_strict_about_the_ids_it_carries(self):
        """``ReviewedRowField`` names a ROW and a REVISION, both graded.

        :meth:`test_the_destination_field_is_strict_about_the_id_it_carries`'s
        twin on the tick beside it (plan step ``bank_import:X-f6d-3``).  It is
        listed as a non-integer spelling because one token carries four fields
        and it returns a value object, so it cannot derive from :class:`RowId`
        without lying about its return type -- and that listing would be the
        standing permission :data:`_NON_INTEGER_FIELD_SPELLINGS`' own docstring
        refuses, so the guarantee is asserted here.

        **BOTH counters, because the id moved INSIDE a token and could have got
        laxer on the way.**  The row id is where a bank line's money is
        written; the version is what makes the staleness refusal fire at all,
        and a lax reading of it (``'007'`` for 7) would let a crafted body
        match a revision the screen never showed.

        The FIGURE is graded here too, and ``NaN`` is the one that matters: the
        staleness test compares with ``!=``, which is TRUE against ``NaN`` for
        every row -- so a token carrying one would refuse everything, and a
        first draft reading it with a bare ``Decimal()`` would have accepted it.
        """
        from app.schemas.validation.statements import (  # pylint: disable=import-outside-toplevel
            ReviewedRowField,
        )

        field = ReviewedRowField()
        for lax in ("\u0661\u0662", " 12 ", "+12", "1_0", "007", "-5", "0"):
            with pytest.raises(ValidationError):
                field.deserialize(f"transaction:{lax}:-180.00:1")
            with pytest.raises(ValidationError):
                field.deserialize(f"transaction:12:-180.00:{lax}")
        for figure in ("NaN", "Infinity", "-Infinity", "1E+5", "1_0", "",
                       "0x10", " -180.00", "-180.00 ", "--1"):
            with pytest.raises(ValidationError):
                field.deserialize(f"transaction:12:{figure}:1")
        for shape in ("transaction:12:-180.00", "transaction:12:-180.00:1:9",
                      "ledger:12:-180.00:1", "", "::::"):
            with pytest.raises(ValidationError):
                field.deserialize(shape)
        # ...and what it DOES accept, both kinds and both signs.
        assert field.deserialize("transaction:12:-180.00:3") == ReviewedRow(
            kind=RowKind.TRANSACTION, row_id=12,
            cash_amount=Decimal("-180.00"), version_id=3,
        )
        assert field.deserialize("purchase:7:2473.38:1") == ReviewedRow(
            kind=RowKind.PURCHASE, row_id=7,
            cash_amount=Decimal("2473.38"), version_id=1,
        )

    def test_the_reviewed_line_field_is_strict_about_the_id_it_carries(self):
        """``ReviewedLineField`` names a LINE and a DAY, both graded.

        :meth:`test_the_reviewed_row_field_is_strict_about_the_ids_it_carries`'s
        twin for the line side of a match (plan step ``bank_import:X-f6b-2``,
        ruling **bank_import:R-BI14**), listed as a non-integer spelling for
        the same reason and graded here for the same reason.  The id is where
        a match is written; the day is what the staleness refusal compares,
        and a lax reading of it -- ``date.fromisoformat`` alone reads
        ``20260610`` and a datetime -- would accept a body no page rendered.
        """
        from app.schemas.validation.statements import (  # pylint: disable=import-outside-toplevel
            ReviewedLineField,
        )

        field = ReviewedLineField()
        for lax in ("\u0661\u0662", " 12 ", "+12", "1_0", "007", "-5", "0"):
            with pytest.raises(ValidationError):
                field.deserialize(f"{lax}:2026-06-10")
        for day in ("20260610", "2026-6-10", "2026-06-10T00:00:00",
                    "2026-W23-3", "2026-02-30", "2026-13-01", "",
                    " 2026-06-10", "2026-06-10 "):
            with pytest.raises(ValidationError):
                field.deserialize(f"12:{day}")
        for shape in ("12", "12:2026-06-10:1", "", "::"):
            with pytest.raises(ValidationError):
                field.deserialize(shape)
        # ...and what it DOES accept.
        assert field.deserialize("12:2026-06-10") == ReviewedLine(
            line_id=12, happened_on=date(2026, 6, 10),
        )

    def test_the_reviewed_difference_field_is_strict_about_the_ids_it_carries(
        self,
    ):
        """``ReviewedDifferenceField`` carries a member's ROW and REVISION too.

        :meth:`test_the_reviewed_row_field_is_strict_about_the_ids_it_carries`
        one field over (plan step ``bank_import:X-gp``).  The consent value
        names the member the difference lands on as that member's whole row
        token, so the two counters that field grades are inside this one as
        well -- and a laxer reading here would let a body land a re-price on
        ``'007'`` where its own ``rows`` entry says ``7``, which the door then
        compares as whole values and cannot see agree.

        The FIGURE half is graded here too, for the same ``NaN`` reason: the
        consent gate compares with ``!=``.
        """
        from app.schemas.validation.statements import (  # pylint: disable=import-outside-toplevel
            ReviewedDifferenceField,
        )

        field = ReviewedDifferenceField()
        for lax in ("\u0661\u0662", " 12 ", "+12", "1_0", "007", "-5", "0"):
            with pytest.raises(ValidationError):
                field.deserialize(f"0.05@transaction:{lax}:-180.00:1")
            with pytest.raises(ValidationError):
                field.deserialize(f"0.05@transaction:12:-180.00:{lax}")
        for figure in ("NaN", "Infinity", "-Infinity", "1E+5", "1_0", "",
                       "0x10", " -0.05", "-0.05 ", "--1", "-0.05\n"):
            with pytest.raises(ValidationError):
                field.deserialize(figure)
            with pytest.raises(ValidationError):
                field.deserialize(f"{figure}@transaction:12:-180.00:1")
            with pytest.raises(ValidationError):
                field.deserialize(f"0.05@transaction:12:{figure}:1")
        for shape in ("0.05@transaction:12:-180.00", "0.05@ledger:12:-180.00:1",
                      "0.05@transaction:12:-180.00:1@purchase:7:2.00:1",
                      "0.05@", "@", "@transaction:12:-180.00:1", "::::"):
            with pytest.raises(ValidationError):
                field.deserialize(shape)
        with pytest.raises(ValidationError):
            field.deserialize(None)
        # ...and what it DOES accept: a figure alone, and a figure at a member
        # of either kind.
        assert field.deserialize("-0.05") == ReviewedDifference(
            figure=Decimal("-0.05"),
        )
        assert field.deserialize("0.05@transaction:12:-180.00:3") == (
            ReviewedDifference(
                figure=Decimal("0.05"),
                on_row=ReviewedRow(
                    kind=RowKind.TRANSACTION, row_id=12,
                    cash_amount=Decimal("-180.00"), version_id=3,
                ),
            )
        )
        assert field.deserialize("-9.99@purchase:7:2473.38:1") == (
            ReviewedDifference(
                figure=Decimal("-9.99"),
                on_row=ReviewedRow(
                    kind=RowKind.PURCHASE, row_id=7,
                    cash_amount=Decimal("2473.38"), version_id=1,
                ),
            )
        )

    def test_the_rule_answer_field_is_strict_about_the_id_it_carries(self):
        """``RuleAnswerField`` names a TEMPLATE and is graded like a row id.

        :meth:`test_the_destination_field_is_strict_about_the_id_it_carries`'s
        twin, on the control one card up the same screen.  It is listed as a
        non-integer spelling because it returns one of FIVE things, so it
        cannot derive from :class:`RowId` without lying about its return type;
        that listing is the standing permission
        :data:`_NON_INTEGER_FIELD_SPELLINGS`' docstring refuses, so the
        guarantee is asserted here instead.

        It matters because the id it carries decides where a merchant's
        spending is SUGGESTED to go on every later statement, and a laxer
        reading would let ``'007'`` name template 7 -- a real recurring
        envelope the owner never picked, whose rows are then offered for every
        line that merchant ever posts.
        """
        from app.schemas.validation.merchant_rules import (  # pylint: disable=import-outside-toplevel
            ALWAYS_ASK,
            NEVER,
            NOT_SAID,
            RuleAnswerField,
        )
        from app.schemas.validation.statements import (  # pylint: disable=import-outside-toplevel
            NEW_ENVELOPE,
        )

        field = RuleAnswerField()
        for lax in ("\u0661\u0662", " 12 ", "+12", "1_0", "007", "-5", "0"):
            with pytest.raises(ValidationError):
                field.deserialize(f"t:{lax}")
        # A bare id with no arm prefix names nothing either: the prefix is what
        # says WHICH answer this is, and reading a bare number as
        # a template would make the arm inferable from a shape rather than
        # stated -- the defect that made the existing-envelope arm unreachable
        # from a browser one leaf earlier.
        with pytest.raises(ValidationError):
            field.deserialize("12")
        # ...and the SIX things it DOES accept.  ``ALWAYS_ASK`` joined them at
        # plan step ``bank_import:X-gd-2`` and the INCOME answer at
        # ``bank_import:X-gj-2a``; this list is one of the two places a member
        # missing from the grader is caught.
        #
        # **Everything but "I have not said" comes back DISCRIMINATED**, which
        # is the change that made a second id-bearing answer safe: the field
        # returned a bare int for a template and a bare string for the rest, so
        # the route read *anything that is not a sentinel* as a template id.
        assert field.deserialize("t:12") == SubmittedAnswer(
            kind=RuleAnswer.TEMPLATE, row_id=12,
        )
        assert field.deserialize("i:12") == SubmittedAnswer(
            kind=RuleAnswer.INCOME_CATEGORY, row_id=12,
        )
        assert field.deserialize(NOT_SAID) == NOT_SAID
        assert field.deserialize(NEVER) == SubmittedAnswer(
            kind=RuleAnswer.NEVER,
        )
        assert field.deserialize(NEW_ENVELOPE) == SubmittedAnswer(
            kind=RuleAnswer.NEW_ENVELOPE,
        )
        assert field.deserialize(ALWAYS_ASK) == SubmittedAnswer(
            kind=RuleAnswer.ALWAYS_ASK,
        )
        # **The two id-bearing answers are not each other**, which the bare-int
        # return could not express and is the whole reason this value exists.
        assert field.deserialize("i:12") != field.deserialize("t:12")

    def test_the_non_integer_spellings_are_all_declared(self):
        """No field type is waved through that the package does not declare.

        The stale-entry arm :data:`_NON_ROW_ID_INTEGERS` gets, applied to the
        other registry.  A listed-but-unused type is a standing permission for
        a FUTURE field to be declared with it, unreviewed -- and at least one
        such type (``fields.Raw``) is laxer than the ``fields.Integer`` this
        gate exists to remove, so the permission is not harmless.
        """
        declared = {cls for _, _, cls in self._class_body_field_calls()}
        stale = sorted(_NON_INTEGER_FIELD_SPELLINGS - declared)
        assert not stale, (
            "these field types are listed as declared non-integer spellings "
            "but nothing in the package declares one, so each is a standing "
            "permission for an unreviewed future field (fields.Raw, for one, "
            f"reads '007', -5 and 0 as ids).  Remove them: {stale}"
        )

    def test_a_lax_non_integer_field_type_would_be_caught(self):
        """The negative control for the arm above, on the type that motivated it.

        ``fields.Raw`` is the concrete escape the review demonstrated: laxer
        than ``Integer``, and invisible to a sweep that only looks for integer
        spellings.  Asserting it is NOT pre-authorised is what makes
        ``account_id = fields.Raw()`` fail the completeness arm rather than
        sail through it.
        """
        assert "Raw" not in _NON_INTEGER_FIELD_SPELLINGS
        assert "Raw" not in _LAX_DECLARATIONS
        assert "Raw" not in _STRICT_ROW_ID_SPELLINGS
        # And it really is lax -- the premise, not an assumption about it.
        assert fields.Raw().deserialize("007") == "007"

    def test_every_non_integer_factory_really_builds_a_non_integer(self):
        """The premise for waving a builder through as "not an integer".

        :data:`_NON_INTEGER_FIELD_FACTORIES` is the escape hatch of the arm
        above, so it needs the same treatment the other two registries get:
        each name is resolved and the field it builds is asserted NOT to be an
        integer.  Otherwise the cheapest way past the sweep would be to
        register a lax integer builder as "not an integer".
        """
        # Pylint: ``import-outside-toplevel`` -- resolved here so the
        # registry in ``_helpers.py`` stays a plain frozenset of names.
        # pylint: disable=import-outside-toplevel
        from app.schemas.validation import _pay_rhythm, accounts, auth, pay_periods

        modules = {
            "_auth_email_field": auth,
            "_cash_back_field": accounts,
            "cadence_kind_field": _pay_rhythm,
            "history_opens_on_field": pay_periods,
            "payday_field": pay_periods,
        }
        for factory_name in _NON_INTEGER_FIELD_FACTORIES:
            module = modules.get(factory_name)
            assert module is not None, (
                f"{factory_name} is registered as a non-integer field factory "
                "but this test does not know which module to resolve it from"
            )
            factory = getattr(module, factory_name, None)
            assert factory is not None, (
                f"{factory_name} is registered as a non-integer field factory "
                f"but does not exist in {module.__name__}"
            )
            built = factory()
            assert not isinstance(built, fields.Integer), (
                f"{factory_name} builds a {type(built).__name__}, which IS an "
                "integer field -- it belongs in _LAX_INTEGER_FACTORIES or "
                "_STRICT_ROW_ID_SPELLINGS, not here"
            )

    def test_every_strict_factory_really_builds_a_row_id(self):
        """The strict FACTORY registry cannot be padded either.

        :data:`_STRICT_ROW_ID_FACTORIES` widens what the scan accepts exactly
        as its three siblings do, so it gets the same treatment: each name is
        resolved and the field it builds is asserted to be a real
        :class:`RowId` -- strict by inheritance rather than by listing.  A
        builder that started returning a plain ``Integer`` would belong on the
        lax side, and registering it here would otherwise be the cheapest way
        past the sweep.

        It is built with the two declarations its four doors actually use --
        required, and defaulted -- because a factory could in principle branch
        on its keywords and return a lax field for one of them.
        """
        # ``shift_field`` moved with the rest of the rhythm's form to
        # ``_pay_rhythm`` at plan step pay_calendar:C17-d-3.
        from app.schemas.validation import (  # pylint: disable=import-outside-toplevel
            _pay_rhythm,
        )

        for factory_name in _STRICT_ROW_ID_FACTORIES:
            factory = getattr(_pay_rhythm, factory_name, None)
            assert factory is not None, (
                f"{factory_name} is registered as a strict row-id factory but "
                "does not exist in app.schemas.validation._pay_rhythm"
            )
            for built in (
                factory(required=True),
                factory(load_default=BusinessDayShiftEnum.NONE),
            ):
                assert isinstance(built, RowId), (
                    f"{factory_name} is registered as a strict row-id factory "
                    f"but built {type(built).__name__}, which is not a RowId"
                )

    def test_every_strict_spelling_really_derives_from_row_id(self):
        """The strict allowlist cannot be padded with a lax field class.

        :data:`_STRICT_ROW_ID_SPELLINGS` is what the scan accepts INSTEAD of
        ``RowId``, so without this arm the cheapest way past the gate below
        would be to add a name to that set -- a hole in exactly the shape the
        gate exists to close.  Each name is resolved against the schema
        helper modules and must be a real ``RowId`` subclass, so a strict
        spelling is strict by inheritance rather than by assertion.

        **Resolved against EVERY module that holds one since plan step R7c-b**, which
        moved the recurrence form's two axis fields to ``_recurrence`` when
        ``_helpers`` met the 1,000-line cap.  Searching one module made the
        gate report a MISSING class for a field that had merely moved -- which
        is the right failure (a strict spelling that resolves to nothing is
        exactly what this arm refuses), and the fix is to name where the
        spellings actually live rather than to shorten the list.
        ``_leftover`` holds one since step#6530.
        """
        helper_modules = (_helpers, _leftover, _recurrence)
        for spelling in _STRICT_ROW_ID_SPELLINGS:
            field_cls = next(
                (
                    found for found in (
                        getattr(module, spelling, None)
                        for module in helper_modules
                    ) if found is not None
                ),
                None,
            )
            assert field_cls is not None, (
                f"{spelling} is allowlisted as a strict row-id field class but "
                "exists in none of "
                + ", ".join(module.__name__ for module in helper_modules)
            )
            assert issubclass(field_cls, RowId), (
                f"{spelling} is allowlisted as strict but does not derive from "
                "RowId, so it does not inherit RowId's parsing rules"
            )

    def test_the_scan_finds_the_declarations_it_grades(self):
        """Premise: the AST walk is reading real declarations.

        Without this the assertions below pass against a parser that
        silently found nothing -- the vacuity mode this project's other
        completeness gates each close explicitly.  Both populations are
        floored, because the gate needs BOTH arms to be non-empty: one that
        it finds ``RowId`` fields at all, and one that it finds plain
        ``Integer`` fields it is choosing to allow.
        """
        found = self._id_fields_by_class()
        row_ids = [f for f in found if f[3] in _STRICT_ROW_ID_SPELLINGS]
        integers = [f for f in found if f[3] in _LAX_DECLARATIONS]
        # 74 since plan step R7b-3, down from 77 and for a reason the floor
        # has to record rather than absorb: the three recurrence declarations
        # both template schemas carried VERBATIM -- ``recurrence_unit``,
        # ``recurrence_placement``, ``start_period_id`` -- moved onto
        # ``RecurrenceFormFieldsMixin`` and are declared once.  Three fewer
        # DECLARATIONS, the same fields, and none relaxed: the mixin's are
        # still the strict spellings, which is what the arms below check.
        assert len(row_ids) >= 74, (
            f"the scan found only {len(row_ids)} strict row-id declarations; "
            "it is not reading the schema package"
        )
        assert len(integers) > 40, (
            f"the scan found only {len(integers)} plain Integer declarations; "
            "the allowlist arm would be vacuous"
        )

    def test_every_row_id_field_uses_the_row_id_type(self):
        """No row id is still declared as a plain ``fields.Integer``.

        Asked as an ALLOWLIST rather than a name pattern: anything declared
        as a plain ``Integer`` must be named in
        :data:`_NON_ROW_ID_INTEGERS` as a deliberate non-id, so a row id
        called something other than ``*_id`` cannot slip past -- which is
        exactly how ``recurrence_pattern`` did.
        """
        lax = [
            (file, lineno, attr)
            for file, lineno, attr, cls in self._id_fields_by_class()
            if cls in _LAX_DECLARATIONS
            and attr not in _NON_ROW_ID_INTEGERS
        ]
        assert not lax, (
            "these fields are declared as the lax fields.Integer, which reads "
            "'١٢', ' 12 ', '+12', '1_0', '007', '-5' and '0' as ids. If the "
            "field names a ROW, declare it as RowId; if it is genuinely a "
            f"count/year/index, add it to _NON_ROW_ID_INTEGERS: {lax}"
        )

    def test_the_allowlist_has_no_stale_entries(self):
        """Every allowlisted name is still a declared plain ``Integer``.

        Without this the allowlist only ever grows: a name left behind after
        its field was deleted or converted would silently pre-authorise a
        FUTURE field of the same name to be lax.
        """
        declared = {
            attr for _, _, attr, cls in self._id_fields_by_class()
            if cls in _LAX_DECLARATIONS
        }
        stale = sorted(_NON_ROW_ID_INTEGERS - declared)
        assert not stale, (
            "these names are allowlisted as non-id integers but no longer "
            f"name a plain Integer field; remove them: {stale}"
        )
