"""Loan recurrence sync tests: the derived stop's shapes, which days each admits, and that each is
an immutable value.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import date

import pytest

from app.services.recurrence import EMPTY, INDEFINITE, ClosesOn, DerivedStop, Empty, Indefinite

from ._helpers import _WINDOW_SAMPLES


class TestTheDerivedStopShapes:
    """The three shapes, as pure values -- no loan, no database, no clock.

    :meth:`~app.services.recurrence.DerivedStop.admits` is the
    ONE question every shape answers, so every shape is asked it here and the
    boundary is asked on both sides.  A shape whose ``admits`` were left
    unwritten cannot be constructed at all (``@abstractmethod``), which is the
    half of the contract :class:`TestTheDerivedStopIsTotal` pins.
    """

    def test_a_closing_date_admits_its_own_day(self):
        """The payoff installment is OWED, so the bound is inclusive.

        The balance reaches zero AT that installment -- it is the payment that
        clears the loan, not the first one past it -- so an exclusive bound
        would drop the final payment from every projection.
        """
        assert ClosesOn(on=date(2029, 2, 22)).admits(date(2029, 2, 22)) is True

    def test_a_closing_date_refuses_the_day_after(self):
        """One day past the payoff is the first occurrence a walk must stop on."""
        assert ClosesOn(on=date(2029, 2, 22)).admits(date(2029, 2, 23)) is False

    def test_a_closing_date_admits_everything_before_it(self):
        """Every occurrence inside the loan's life stands."""
        assert ClosesOn(on=date(2029, 2, 22)).admits(date(2026, 4, 22)) is True

    def test_indefinite_admits_a_date_far_past_any_contract(self):
        """A loan that never pays off never stops its payments.

        Asked with a date past any term this application can express, because
        "unbounded" that has a hidden bound is the failure this shape exists to
        make unconstructible.
        """
        assert INDEFINITE.admits(date(2099, 12, 31)) is True

    def test_empty_refuses_the_first_occurrence_it_was_measured_against(self):
        """An empty window covers no date, including the one it opens on.

        Plan ledger row **D35**'s measurement: originate 2026-08-01 with a
        ``payment_day`` of 1 (first installment 2026-09-01) and true the balance
        to zero on 2026-08-15.  Nought occurrences is the CORRECT answer.
        """
        assert EMPTY.admits(date(2026, 9, 1)) is False

    def test_empty_refuses_a_date_before_the_window_too(self):
        """Not "everything after X" -- nothing at all, in both directions."""
        assert EMPTY.admits(date(2020, 1, 1)) is False

    def test_the_singletons_equal_a_freshly_built_shape(self):
        """A caller may compare against the module constant OR construct one.

        Frozen dataclasses compare by value, so the two spellings are one
        value; a reader holding ``INDEFINITE`` and a reader building
        ``Indefinite()`` cannot come to disagree.
        """
        assert INDEFINITE == Indefinite()
        assert EMPTY == Empty()
        assert INDEFINITE != EMPTY

    def test_an_empty_window_is_not_a_closing_date_that_admits_nothing(self):
        """The distinction the ``date``-or-``None`` shape could not carry.

        Both admit nothing, and that identity is deliberate -- generation emits
        nothing either way.  What a reader must be able to say about them
        differs: "until Aug 15, 2026" is false about a definition that fires
        from September, where "this loan is finished" is true.  If these ever
        compare equal, that distinction has been lost and every DISPLAY reader
        plan step R7d-d moves over inherits the wrong sentence.
        """
        closes_before_it_starts = ClosesOn(on=date(2026, 8, 15))
        assert closes_before_it_starts.admits(date(2026, 9, 1)) is False
        assert EMPTY.admits(date(2026, 9, 1)) is False
        assert closes_before_it_starts != EMPTY


class TestTheDerivedStopIsTotal:
    """A shape that does not answer ``admits`` cannot exist.

    The ``@abstractmethod`` is not decoration: the default it refuses -- "a
    shape that does not recognise the question keeps firing" -- is a
    commitment to go on charging a debt the owner has cleared.  Pinned by
    CONSTRUCTION rather than by reading the source, so a later step that adds a
    fourth shape and forgets the method fails here rather than in production.
    """

    def test_the_base_type_itself_cannot_be_instantiated(self):
        """``DerivedStop()`` is not a stop; it is the question."""
        pytest.raises(TypeError, DerivedStop).match("abstract class DerivedStop")

    def test_a_shape_omitting_admits_cannot_be_instantiated(self):
        """The fourth-shape trap, sprung deliberately.

        This is what a half-written plan step R8 shape would look like; it must
        be a ``TypeError`` at construction and never a window that silently
        admits everything.  It answers the other question, so ``admits`` is all
        the refusal can be about.
        """
        half_written = type(
            "HalfWritten", (DerivedStop,), {"has_closed": ClosesOn.has_closed},
        )
        pytest.raises(TypeError, half_written).match("abstract method 'admits'$")

    def test_every_concrete_shape_answers_admits(self):
        """Each shape returns a real bool, never ``None`` or a truthy stand-in.

        ``is True`` / ``is False`` rather than truthiness: a shape returning
        ``None`` would read as "does not admit" at every call site and pass a
        truthiness assertion while meaning nothing.
        """
        answers = [
            ClosesOn(on=date(2030, 1, 1)).admits(date(2029, 1, 1)),
            INDEFINITE.admits(date(2029, 1, 1)),
            EMPTY.admits(date(2029, 1, 1)),
        ]
        assert answers == [True, True, False]
        assert all(isinstance(answer, bool) for answer in answers)


class TestTheWindowShapesAreValues:
    """Frozen records -- a DERIVED window is not mutable state."""

    def test_every_concrete_shape_is_sampled(self):
        """A shape left out of the table narrows the sweep below in silence.

        The contract ``END_BOUND_KINDS`` gets in ``test_recurrence_bounds``:
        the property is asserted over the CLOSED SET, so a fourth shape a
        later step adds fails here rather than quietly sitting outside it.

        **Scoped to shapes declared in ``app/``, and this file is why.**
        ``TestTheDerivedStopIsTotal`` above makes a ``HalfWritten`` shape
        inside a test body, ``__subclasses__()`` is a live interpreter-wide
        registry, and a class object survives until the cyclic collector takes
        it.  Unscoped, this gate fails whenever that test has already run --
        a failure unrelated to the code, which is broken rather than flaky.
        """
        declared_in_app = {
            kind for kind in DerivedStop.__subclasses__()
            if kind.__module__.startswith("app.")
        }

        assert declared_in_app == set(_WINDOW_SAMPLES)

    @pytest.mark.parametrize("kind", list(_WINDOW_SAMPLES))
    def test_no_shape_can_be_mutated_after_construction(self, kind):
        """Two of the three carry no field, and both are SHARED singletons.

        :data:`INDEFINITE` and :data:`EMPTY` hold no value, so the module
        builds ONE of each and hands the same object to every caller -- the
        comment beside them gives frozen-ness as the reason that is safe.
        Nothing asserted it until this test.

        Probed through ``admits``, the one name every shape declares: the base
        makes it ``@abstractmethod``, so a shape without one cannot be built
        at all (``TestTheDerivedStopIsTotal`` holds that), which makes it
        each shape's OWN name rather than an arbitrary one.  **One name is the
        whole claim** -- frozen is a property of the CLASS and is
        all-or-nothing, so a shape that refuses one name refuses every name,
        and walking ``dataclasses.fields`` instead would ask ZERO times for
        the two shapes that carry none.

        ``admits`` is also the name with the money on it.  An instance
        attribute shadowing the method answers for every holder of the
        singleton at once, and that is the difference between a loan that goes
        on charging a debt the owner has cleared and one that stops paying a
        debt they still owe.
        """
        with pytest.raises(FrozenInstanceError):
            setattr(_WINDOW_SAMPLES[kind], "admits", None)
