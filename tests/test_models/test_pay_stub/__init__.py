"""
Shekel Budget App -- the transcribed pay stub's tables (plan step salary:S11-a)

The schema half of ``S11`` (ruling **R-SAL42**): ``salary.pay_stubs`` and its
three child tables, plus ``ref.withholding_kinds``.  These tests pin what the
tables make true BY STRUCTURE, so the entry door (``S11-b``) and the engine
(``S11-c``) inherit it rather than re-check it:

* the tax catalogue is exactly :class:`~app.enums.WithholdingKindEnum`;
* every CHECK refuses its out-of-domain value BY NAME, beside the control that
  an in-domain stub is stored whole and the bound of each domain is admitted
  (a CHECK that refused everything would pass every refusal case);
* every child column is required, and each child is unique per stub;
* a stub can name only its own profile's paycheck lines, by key;
* nothing is deleted: a line a stub names, a profile holding a stub and its
  owner all refuse deletion -- in either trigger order -- while a line,
  profile or owner NO stub holds still deletes;
* a stub itself is never deleted, moved to another profile or truncated, for
  any routine writer (rulings **R-SAL44** / **R-SAL46**, the trigger family),
  while its own fields and its lines stay editable, a removed line leaving its
  table;
* the four tables are audited, the model and the migration state the same
  CHECKs, autogenerate sees no drift, the migration round-trips with every
  trigger re-installed by DEFINITION, and its downgrade refuses while a stub
  exists (ruling **R-SAL47**);
* a stub line records the kind it is printed under, which may differ from its
  line's and outlives a re-kind of the line; its kind key refuses an unknown
  kind by name and is RESTRICT; and ``9b64df71cc34`` fills each existing row
  from its line and refuses its downgrade while a row differs (ruling
  **R-SAL58**, plan step ``S11-c-1``).

The figures are the developer's 2026-08-27 paycheck as reconstructed in the
S11 handoff (base ``$3,631.70``; federal / state / Social Security / Medicare
``$0.00`` / ``$84.00`` / ``$194.71`` / ``$45.53``).  They are illustrative:
this leaf stores figures and prices nothing.
"""
