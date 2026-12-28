"""
Shekel Budget App -- Recurrence Stretch Model (budget schema)

One set of a schedule's terms: how often it repeats, which day, which paycheck pays it.
Each holds the first occurrence it governs, and governs up to the next one's
(step#5218, **ruling#5374**: earlier bills keep the terms they were planned under).

**A schedule is a line of occurrences, 1st, 2nd, 3rd...** (ruling#5682), and its
:class:`~app.models.recurrence_rule.RecurrenceRule` is that line: whose it is, and when it
ends.  A change of the day or of how often starts a stretch at the first occurrence it
reaches and leaves the ones before it alone.  Rent of $1,200.00 on the 25th from Jan 25,
its next due typed as Mar 10, is two stretches: from the 1st on the 25th, and from the 3rd
on the 10th.  So Feb 25 can be worked out with no row to say it.

**The next stretch's** :attr:`from_place` **says where one stops**, so no two can overlap.  A
place before the first stretch is one no terms name: the paychecks it belonged to were
removed.  One stretch can stop sooner, and then alone it says so (:attr:`until_place`, the
card's Decision): its later occurrences were given up, and nothing else could say it.  Rent
ended Feb 28 and started again May 25, with April's paid ahead, does not owe March.

**The terms are eight columns, and no second statement of any of them.**  ``interval_n`` /
``unit_id`` / ``placement_id`` / ``shift_id`` / ``starts_on`` / ``nominal_day`` /
``weekday_reading`` / ``max_per_month`` are what a caller AUTHORS and what every reader
takes.  They were ``budget.recurrence_rules``' own columns until this table took them, one
set a rule, each edit writing over the last.

**One column is CARRIED rather than authored, and a key holds it** (step#2302,
ruling#2748).  ``unit_has_day_of_month`` is the unit's own
``ref.recurrence_units.has_day_of_month`` on this row, because a PostgreSQL CHECK reads
only the row it checks and three of the pairings here turn on which kind of unit the terms
name: a per-month ceiling has nothing to limit on a unit measured in months, a nominal day
needs a unit with a day to clamp, and a weekday reading needs a unit with a month to read
the weekday in.  ``fk_recurrence_stretches_unit_day_of_month`` holds the copy to the unit.

**Every write goes through one door** (:mod:`app.services.recurrence`), which takes a
complete authored spec and the place it starts at, keeps every stretch before that place
and replaces the rest.
"""

from sqlalchemy.orm import Mapped

from app.extensions import db
from app.models.columns import CreatedAt


class RecurrenceStretch(db.Model):
    """The terms a schedule's occurrences are planned under, from one place on.

    Columns beside the terms:

      ``rule_id``       -- the line; the row dies with it.
      ``from_place``    -- the first occurrence it governs, at most one stretch a place.
      ``until_place``   -- the last one it kept, where its owner gave up the rest.
      ``series_number`` -- which of the definition's price series its occurrences read.
    """

    created_at: Mapped[CreatedAt]

    __tablename__ = "recurrence_stretches"
    __table_args__ = (
        db.UniqueConstraint(
            "rule_id", "from_place", name="uq_recurrence_stretches_rule_id_from_place",
        ),
        # A line is counted from its first place (ruling#5682,
        # ``recurrence.FIRST_PLACE_IN_LINE``), so no terms start below it; a start below
        # it would number occurrences no line holds and admit a count bound's
        # occurrences past its count.  ``recurrence.ResolvedRecurrence`` refuses the
        # value first; this backs a writer that never builds one.
        db.CheckConstraint(
            "from_place >= 1", name="ck_recurrence_stretches_positive_from_place",
        ),
        # A stretch names one occurrence at least: one given up whole is no stretch.
        db.CheckConstraint(
            "until_place IS NULL OR until_place >= from_place",
            name="ck_recurrence_stretches_until_place_range",
        ),
        # A definition's price series are numbered from 1
        # (``template_amount_service.FIRST_SERIES``).
        db.CheckConstraint(
            "series_number >= 1", name="ck_recurrence_stretches_positive_series_number",
        ),
        db.CheckConstraint("interval_n > 0", name="ck_recurrence_stretches_positive_interval"),
        # The per-month ceiling's floor (plan step salary:R15-a).  NULL is the
        # one spelling of "no ceiling"; a zero would be a rule that never fires
        # spelled as a cadence, the ``Once`` shape plan step R2e-3 deleted.
        # There is deliberately no upper CHECK, for the reason ``interval_n``
        # has none: a ceiling above what a month can hold is vacuous rather
        # than wrong, and the ``smallint`` type is the top.
        db.CheckConstraint(
            "max_per_month IS NULL OR max_per_month > 0",
            name="ck_recurrence_stretches_positive_max_per_month",
        ),
        # Which UNITS may carry one (step#2302): a cadence measured
        # in whole months fires at most once a month, so a ceiling beside one
        # could never bind.  It reads the carried flag rather than ``unit_id``
        # because a CHECK comparing that to a literal id would tie the table
        # to a seed.  ``recurrence._spec._require_month_ceiling_pair``
        # answers first, with the sentence a person can act on, and for weeks
        # and a card's due dates too (ruling#6631), which this flag cannot tell
        # from paychecks; this guards a writer that never sees it -- a restore,
        # a hand edit, a raw-SQL migration.
        db.CheckConstraint(
            "max_per_month IS NULL OR NOT unit_has_day_of_month",
            name="ck_recurrence_stretches_max_per_month_unit",
        ),
        # ``nominal_day`` records a day the FIRST OCCURRENCE'S MONTH clamped,
        # and nothing else (ruling R-R3).  Three conjuncts and none is implied
        # by the others: the range keeps it a real month-end day; the
        # comparison keeps it from restating a day ``starts_on`` already
        # carries -- a ``nominal_day`` of 15 beside a 15th would be the second
        # representation the D28 ruling removes; and the CLAMP EQUALITY keeps
        # it from sitting beside a date that was never clamped at all.
        #
        # **The third conjunct landed at plan step R7c-b and it retired a
        # FENCE.**  Without it ``(starts_on = 2026-04-15, nominal_day = 30)``
        # passes -- 30 is in range and exceeds 15 -- and April HAS a 30th, so
        # the rule would fire on a day the date does not name.  Only a runtime
        # guard in ``recurrence._occurrence._require_generable`` caught that,
        # and a guard whose entire reachability condition is "the schema cannot
        # say it" is what this project removes rather than tests.  Presence now
        # IMPLIES the clamp happened, so the absence has ONE meaning.
        #
        # ``EXTRACT(day FROM <date>)`` is IMMUTABLE for a ``date`` argument
        # (it lowers to ``date_part(text, date)``; the STABLE spellings are the
        # ``timestamptz`` ones), and ``date_trunc`` is cast to ``::timestamp``
        # for the same reason -- which is what lets both appear in a CHECK at
        # all.  Verified against the live server rather than assumed.
        db.CheckConstraint(
            "nominal_day IS NULL OR ("
            "nominal_day BETWEEN 29 AND 31 "
            "AND nominal_day > EXTRACT(day FROM starts_on) "
            "AND EXTRACT(day FROM starts_on) = LEAST(nominal_day, "
            "EXTRACT(day FROM (date_trunc('month', starts_on::timestamp) "
            "+ INTERVAL '1 month - 1 day'))))",
            name="ck_recurrence_stretches_nominal_day",
        ),
        # Only a unit with a day of the month has a day to clamp
        # (step#2302), which the CHECK above cannot say: it holds the clamp, and
        # a paycheck rule starting 2026-04-30 with a nominal day of 31 passes
        # it.  ``recurrence._nominal_day._require_nominal_day_pair`` answers
        # first; this guards the writer that never sees it, as the ceiling's
        # twin above does.
        db.CheckConstraint(
            "nominal_day IS NULL OR unit_has_day_of_month",
            name="ck_recurrence_stretches_nominal_day_unit",
        ),
        # ``weekday_reading`` holds one of two literals, and the position each
        # needs of ``starts_on`` (plan step recurrence:R8-c, ruling#2668
        # and ruling#2670).  The week number and the weekday come from the date,
        # so this is all a row states about them:
        #
        # * ``'from_start'`` -- the weekday counted from the month's start,
        #   "the third Tuesday".  Only the 28th or earlier: four whole weeks
        #   fit in the shortest month, so every month holds a 1st-4th of every
        #   weekday and only some hold a 5th, and there is no fifth.
        # * ``'from_end'`` -- the month's last such weekday, so the date sits
        #   within a week of its month's end.
        #
        # **Two literals rather than a ``ref`` id, because of this CHECK**: it
        # must name which value it is checking, and a CHECK comparing a ref id
        # to a literal would tie the table to a seed (the reason the
        # ``max_per_month`` paragraph above gives).  The two arms are also the
        # whole domain, so a third value fails both.  IMMUTABLE expressions
        # only, for the reason the ``nominal_day`` CHECK above gives.
        db.CheckConstraint(
            "weekday_reading IS NULL "
            "OR (weekday_reading = 'from_start' "
            "AND EXTRACT(day FROM starts_on) <= 28) "
            "OR (weekday_reading = 'from_end' "
            "AND EXTRACT(day FROM starts_on) + 7 > "
            "EXTRACT(day FROM (date_trunc('month', starts_on::timestamp) "
            "+ INTERVAL '1 month - 1 day')))",
            name="ck_recurrence_stretches_weekday_reading",
        ),
        # Only a unit with a day of the month has a month to read a weekday in
        # (ruling#2704), which the CHECK above cannot say: it holds the
        # position, and Thu 2026-01-15 fits ``'from_start'`` on a weekly rule as
        # well as on a monthly one.
        # ``recurrence._month_coordinate._require_weekday_reading_pair`` answers
        # first; this guards the writer that never sees it, as the nominal
        # day's twin above does.
        db.CheckConstraint(
            "weekday_reading IS NULL OR unit_has_day_of_month",
            name="ck_recurrence_stretches_weekday_reading_unit",
        ),
        # The EXCLUSIVE ARC ruling R-R25 put on this table: a nominal day reads
        # the first occurrence by its clamped day of the month and a weekday
        # reading by its weekday, and one date is read one way.  Stateable
        # only because both sit on this row -- the satellite table the arc
        # replaced could not have carried it, a CHECK reading one row.
        db.CheckConstraint(
            "weekday_reading IS NULL OR nominal_day IS NULL",
            name="ck_recurrence_stretches_one_month_reading",
        ),
        # How far the application's calendar reaches, mirrored on the column
        # for a writer that never sees a schema -- the same job
        # ``ck_template_amount_versions_effective_date_range`` does for the
        # other user-authored date, and the same two dates
        # (``app.utils.dates.CALENDAR_DATE_MIN`` / ``_MAX``).
        #
        # **It backs a measured 500 rather than a hypothetical one.**  Past the
        # saved horizon the pay calendar PROJECTS the covering paycheck by
        # adding ``cadence_days`` to a start; a ``starts_on`` near
        # ``date.max`` overflows that addition with an ``OverflowError`` from
        # outside the recurrence package's error hierarchy, so the recurrence
        # preview -- which reads the value from ``request.args``, where no
        # schema stands -- answered a stack trace to any signed-in user.
        # ``_resolution._require_authored_start_window`` is the door-side
        # mirror this backs.
        db.CheckConstraint(
            "starts_on BETWEEN DATE '2000-01-01' AND DATE '2100-12-31'",
            name="ck_recurrence_stretches_starts_on_range",
        ),
        # The carried flag IS its unit's (step#2302), onto
        # ``uq_recurrence_units_id_has_day_of_month``.  ``ON DELETE RESTRICT``
        # matches ``fk_recurrence_stretches_unit_id``, which stays beside it as
        # ``fk_transactions_owner_account``'s single-column twin does: that key
        # is about the unit's EXISTENCE and this one about AGREEMENT.  It also
        # holds the unit's side: a span changed so the generated flag flips is
        # refused while any rule names the unit.
        db.ForeignKeyConstraint(
            ["unit_id", "unit_has_day_of_month"],
            ["ref.recurrence_units.id", "ref.recurrence_units.has_day_of_month"],
            name="fk_recurrence_stretches_unit_day_of_month",
            ondelete="RESTRICT",
        ),
        {"schema": "budget"},
    )

    id = db.Column(db.Integer, primary_key=True)
    rule_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "budget.recurrence_rules.id", ondelete="CASCADE",
            name="fk_recurrence_stretches_rule_id",
        ),
        nullable=False,
    )
    # The place ``starts_on``'s occurrence holds.  An occurrence is known by its place
    # rather than its date, so what the owner did to one (paid it, deleted it, gave it its
    # own price) stays with it when its date changes, and the walk numbers its occurrences
    # from here (``recurrence._occurrence._numbered``): a count bound stops at a place
    # rather than at the Nth date these terms name.
    from_place = db.Column(db.Integer, nullable=False)
    # NULL is every stretch that runs up to the next one, and the newest, which the line's
    # end alone stops.  Stated only where a save gives occurrences up part of the way: a bill
    # already ended and started again from a later one, and a change of how often that takes
    # out one paid ahead (``recurrence.RecurrenceSpec.kept_through``).  So it never says what
    # the next stretch's ``from_place`` does.
    until_place = db.Column(db.Integer, nullable=True)
    # A price belongs to one way of repeating: $1,200.00 a month is not $1,200.00 a
    # paycheck (``template_amount_service.open_next_series``).  A bill planned under these
    # terms reads this series, and with no saved row nothing else could say which.
    #
    # Two stretches side by side with one series and one way of repeating are one repeat
    # whose dates moved (``recurrence.where_its_repeat_began``).
    series_number = db.Column(db.Integer, nullable=False)
    # ---- The terms ---------------------------------------------------------
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.recurrence_units.id", ondelete="RESTRICT",
            name="fk_recurrence_stretches_unit_id",
        ),
        nullable=False,
    )
    # The unit's ``has_day_of_month``, carried so this row's CHECKs can read it
    # (see the module docstring).  NOT NULL because the composite key is
    # ``MATCH SIMPLE``: a NULL member is not checked at all, so a nullable copy
    # would hold nothing.  Written beside ``unit_id`` by the one writer,
    # ``recurrence._authoring._author``.
    unit_has_day_of_month = db.Column(db.Boolean, nullable=False)
    placement_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.period_placements.id", ondelete="RESTRICT",
            name="fk_recurrence_stretches_placement_id",
        ),
        nullable=False,
    )
    shift_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ref.business_day_shifts.id", ondelete="RESTRICT",
            name="fk_recurrence_stretches_shift_id",
        ),
        nullable=False,
    )
    # These terms' FIRST OCCURRENCE, and since the developer ruling of
    # 2026-08-14 (plan ledger row D28) that is its ONE meaning for every unit:
    # for a calendar cadence the first date the cadence fires on, for a
    # pay-period cadence the payday of the first paycheck it bills in, or the
    # later day of that paycheck its owner typed as the day the first is due
    # (ruling#6630).  Nothing is generated before it, and its position in the cycle IS the rule's
    # phase -- which is why ``day_of_month`` and ``month_of_year`` have nothing
    # left to say once R7c-b's readers move here.
    #
    # The ruling REPLACED this arc's earlier specification, which made the
    # column the opening validity BOUND.  A bound is not in the cycle's residue
    # class, so it cannot carry the phase: measured on a 2026-08-14 production
    # clone, 18 of the 24 live multi-month rules would have fired in the wrong
    # months forever under that reading.
    #
    # Produced by ``recurrence._resolution.resolve``, which normalises a
    # pay-period cadence's authored date onto the payday hosting it, where it is
    # not said to be the very day (``recurrence.DueOn``), and returns
    # every other unit's verbatim -- and that answer is also what the R7c-a
    # migration's SQL backfill is proven against.  ``NOT NULL`` from R7c-b,
    # which is the leaf that made every reader take it.
    starts_on = db.Column(db.Date, nullable=False)
    # The day the rule MEANS when ``starts_on``'s own month was too short to
    # hold it -- April has no 31st, so a day-31 rule first occurring there
    # carries ``starts_on = 2026-04-30`` and ``nominal_day = 31``.  NULL when
    # the date holds the day itself, which is every rule whose day is 1-28,
    # every rule that does not fire on a day of the month at all, and all 46
    # live rules as of 2026-08-14.  Presence is the discriminator (ruling
    # R-R3), and it is what stops a month-end rule decaying to the 30th
    # forever.
    #
    # **The domain is 29-31, not 1-31**, and the difference is the ruling: a
    # value at or below ``starts_on``'s own day would be a SECOND statement of
    # a day the date already holds, which is the two-representations defect
    # this step removes.  The CHECK says both halves -- the range, and that it
    # exceeds the day the date carries -- so the only rows it admits are the
    # ones where the date genuinely lost the intent.
    nominal_day = db.Column(db.SmallInteger, nullable=True)
    # How ``starts_on`` is read when it is read by its WEEKDAY:
    # ``'from_start'`` ("the third Tuesday") or ``'from_end'`` ("the last
    # Friday"), the values of ``recurrence.WeekdayReading``.  NULL reads it by
    # its day of the month, which is every rule stored before plan step
    # recurrence:R8-c and every rule whose unit has no month coordinate:
    # absence is the discriminator and ``ck_recurrence_stretches_weekday_reading``
    # and ``ck_recurrence_stretches_weekday_reading_unit`` constrain presence, the
    # discipline ``nominal_day`` keeps one column up.
    # A string because the CHECK above names the values; the write door
    # stores the member's value and the read door reads the member back.
    weekday_reading = db.Column(db.String(10), nullable=True)
    # How many ``unit_id``\\ s pass between occurrences.
    #
    # **It says what the cadence says from plan step R7c-c, and it did not
    # before.**  ``encode_cadence`` wrote ``1`` for every pattern whose interval
    # was baked into its NAME, so a Quarterly rule stored
    # ``(interval_n = 1, unit_id = month)`` -- MONTHLY at face value, 12
    # occurrences a year where 4 were owed -- and every reader had to recover
    # the ``3`` through ``pattern_id``.  That step's migration re-points the
    # four live rules the encoding touched (2 quarterly to 3, 2 semi-annual to
    # 6) and drops the pattern the value had to be read through.
    #
    # ``CHECK (interval_n > 0)`` is the BOTTOM of the domain, and the ``integer``
    # type is the top.  There is no upper CHECK because there is nothing for one
    # to say that the type does not: an interval whose stride carries the second
    # occurrence past the calendar this application reaches is honest -- such a
    # rule fires once, and ``_months.walk_months`` stops there rather than
    # walking off the end of ``date``.
    #
    # **The top half is stated at the SUBMISSION and it was not, until plan step
    # R7c-c** (``app.utils.digit_strings.MAX_INTEGER_COLUMN``, stated there
    # since balance:X-dj).  A value above ``int4`` reaches the flush as an
    # unhandled ``NumericValueOutOfRange`` -- a 500 on a
    # door a crafted POST reaches -- and until that step the accident of the
    # closed pattern set covered three of the four units, because
    # ``is_authorable`` refused any MONTH or YEAR interval above 6.
    interval_n = db.Column(
        db.Integer, nullable=False, default=1, server_default=db.text("1"),
    )
    # The most occurrences any one calendar month admits (plan step
    # salary:R15-a, ruling R-SAL29, amended 2026-09-13): ``2`` on an
    # every-paycheck rule is a month's first two paychecks ON THE OWNER'S
    # CALENDAR whatever paycheck the rule started on -- the cadence eleven of
    # the developer's twelve payroll deductions carry and his Health
    # Insurance Allowance is paid on.  Applied by the paycheck walk
    # (``recurrence._occurrence._period_walk``)
    # and read by every count of "how often" (``recurrence.Cadence``), so a
    # ceilinged rule prices at 24 a year and not 26 everywhere it is asked.
    #
    # NULLABLE because ``NULL`` IS the ordinary rule: no ceiling, which is
    # every rule authored before this step and every cadence but a paycheck's
    # (ruling#6631), on which a value here is refused at construction, and on a
    # monthly or yearly one by
    # ``ck_recurrence_stretches_max_per_month_unit``.  Presence means the ceiling
    # can bind, so the absence has one meaning -- the same discipline
    # ``nominal_day`` keeps one column up.
    max_per_month = db.Column(db.SmallInteger, nullable=True)
    rule = db.relationship("RecurrenceRule", back_populates="stretches")

    def __repr__(self):
        return (
            f"<RecurrenceStretch id={self.id} rule={self.rule_id} "
            f"from place {self.from_place}: every {self.interval_n} unit={self.unit_id} "
            f"from {self.starts_on}>"
        )
