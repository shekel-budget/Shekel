# The fence census (balance:R-BAL263), and what became of each fence it kept (step#5826)

A record, goal 7's (Fences made unnecessary). The census of 2026-10-11 sorted 240 fences and kept 90
of them for good: 83 as "genuine boundaries" (`balance:R-BAL268`) and 7 by older rulings.
ruling#5824 (2026-12-22) overturns that: no fence is kept, each stands only until the structural fix
that makes its defect unrepresentable, and goes with it (CLAUDE.md rule 14). step#5826 traced each
of the 90 again, and the table below says what each one is: a fence and the step that ends it, gone
and the commit that deleted it, or no fence and why.

## How the census was taken

Two read-only census halves were taken on 2026-10-11 against `dev` at `1e1c7003a`: one over the
tooling and tests (checkers, hooks, CI, test-architecture and source-scanning tests, deploy and
test-infrastructure tests), one over the runtime (`app/`, the migrations, the deploy scripts and
`scripts/`), with the held branch `feat/balance-x-bi-6-4d` at `e5e46fd6e` read wherever a fence's
subject could move. Two neutral verifiers re-read each half adversarially, and one synthesis
reconciled the four, the verifiers winning where they disagreed. Ids are the census's own: `T-`
for tooling and `A-` for runtime. Of 240 fences, 83 were classed KEEP, 60 are deleted by existing
open steps, 59 needed the steps the census minted, 18 re-ask a constraint PostgreSQL enforces, 10
are obsolete or duplicate, 7 are kept by rulings and 3 are replaced rather than deleted. The
census's working tables were kept outside the repository, with that day's session records. Its two
kept lists, with the reason it gave for each, are in this file as it stood at `92739f907`.

## How the 90 were sorted again

A fence is sorted by the first of these that fits, a group member by member. A checker's own tests
take that checker's verdict. **Wiring** starts other checks and is none itself: it stays while
anything it runs stays.

1. It is deleted already, or the second copy it watches for is deleted and the value has one
   producer: **gone**, with the commit, or the step that deletes what is left of it.
2. It refuses and checks nothing, or it is a general tool's stock rule, or it starts the app's own
   feature and checks what came out: **not a fence**.
3. It reads text this project wrote, or compares or repairs two copies: **fence**. Its step ends
   it one of three ways: the database refuses the wrong row, the value gets one producer, or no
   wrong row, answer or setting can be named and it is deleted.
4. It is a database rule. Blank each value it names: if one can be filled back from other stored
   values, and no declared key ties it to its source, **fence**; otherwise **not a fence**, since
   a database rule makes the wrong row unstorable (ruling#2081).
5. It is a refusal at run time. If the next of its kind (a route, an adapter, any writer, a bulk
   UPDATE included) could skip it and let the wrong outcome through, **too high**: its step moves
   the rule to the database, or, where no database rule could hold it, to the one door all of them
   pass, and the check stays only for its words. Otherwise **not a fence**.

## The result

One row for each of the 90, its id alone in the first column. Where a fence's members differ, its
row says "by part" and a row for each part follows. A `file:line` in the second column is as
committed at `1e1c7003a`, the census's tree; one in the last column, and a count dated 2026-12-22,
is `dev`'s on that day (`ea2394808` to `6cdea74a7`).

Every step named here was open on 2026-12-22 and says in its own text which fence it ends. Some had
to be widened to end their row, and their text says by what. Whether a step has shipped since is the
tracker's to say (`quill show step#N`), not this table's.

| id | what it is, and what it guards | verdict | its step, commit or reason |
|---|---|---|---|
| A-02 | `app/services/transfer_service/_validation.py:397` (`assert_restorable`, check 3): restoring a transfer onto an archived account | too high | step#4559: a writer that un-deletes a transfer and skips the check is refused by nothing |
| A-05 | `app/services/transfer_service/_side_days.py:131` (`pair_fallback_day`): a transfer side with no day of its own borrows one | not a fence | it works a day out and refuses nothing (`app/services/transfer_service/_side_days.py:207`) |
| A-18 | `scripts/init_database.py:313` (`resync_all_cash_postings_after_migration`): re-books every settled source's journal entries at each deploy | gone | `3de5d9463`, with the stored ledger it re-booked |
| A-19 | `scripts/init_database.py:378` (`backfill_loan_payment_postings_after_migration`): re-reconciles every loan's corrections at each deploy | gone | `3de5d9463`, with the stored ledger it re-reconciled |
| A-22 | `app/services/loan_posting_service/_sync.py:300` (`_assert_checked_projection`): the posted loan ledger equals the loan's fold, date by date | gone | `34cc5c50e`, with the stored ledger it checked |
| A-23 | `scripts/_integrity_consistency.py:232` (DC-10): an undated movement holding a live journal leg | gone | `3de5d9463`, with the stored ledger it read |
| A-25 | `app/services/pay_period_gates.py:424` (`reject_moved_ledger`): removing earlier paychecks when a booked total would move | gone | `e0be0c0f2`; no booked total is stored for a removal to move |
| A-38 | `app/exceptions.py:129` (`ForeignAccountError`): a balance read handed another owner's account | too high | step#1054: a balance read that keeps nothing in the read pass never asks whose account it was handed |
| A-41 | `app/services/loan_recurrence_sync.py:580` (`sync_loan_payment_start`): a loan rule's start date re-copied from the loan | fence | step#1055: it copies a loan's first due date onto the payment's stored start, at six saves |
| A-56 | `app/audit_infrastructure.py:171` (`require_audit_triggers`): a deploy where an audited table lacks its trigger | fence | step#1073: it holds the hand-written `AUDITED_TABLES` against the database's own tables |
| A-57 | `app/login_gate.py:84` (`PUBLIC_ENDPOINTS`): a route opened without being named | not a fence | one hook every request passes; a page nobody listed is closed (`app/login_gate.py:104`) |
| A-58 | the ownership calls (66 at the census), e.g. `app/utils/auth_helpers.py:85`, `app/services/transfer_service/_ownership.py:36`: another owner's row, a 404 either way | by part | the 3 rows below |
| part of A-58 | a row looked up by its id | too high | step#5894: each route calls the check by hand; the database can show a request only its owner's rows |
| part of A-58 | a submitted link to another row | too high | step#1223, step#2390, step#2282, step#2271, step#2345, step#2386, step#1049: a key that carries the owner; the account a payroll line pays into is step#1223's too |
| part of A-58 | `require_owner` | too high | step#5895: 210 views carry it, and one without it is open to the companion |
| A-59 | `CSRFProtect` (`app/extensions.py`), the `limiter.limit` sites and the last-activity stamp (`app/__init__.py:743`), 10 in all: a forged post, brute force, an idle session | by part | the 2 rows below |
| part of A-59 | a wrong two-factor code's count | too high | step#5896: the two doors that take a code count it by hand |
| part of A-59 | CSRF, the rate limits, the last-activity stamp | not a fence | every request passes the first, the default limits and the last; a stricter limit is a setting of its door, and the count that stops password guessing is inside the password check |
| A-60 | the schema validators in `app/schemas/` (44 at the census, 58 functions on 2026-12-22), e.g. `validation/transfers.py:110`, `validation/salary.py:679`: bad form input | by part | the 13 rows below |
| part of A-60 | purchase tracking on an income item (4) | too high | step#5902 |
| part of A-60 | which repeats an item may have (4) | too high | step#5901; a due-date repeat's interval is step#4604's |
| part of A-60 | a monthly ceiling on a due-date repeat (1) | too high | step#4604 |
| part of A-60 | paydays moved off closed days on a short cadence (2) | too high | step#1158; the same two functions' first payday off its rhythm is a request, since the row stored is a legal rhythm |
| part of A-60 | an account type's flags (2) | too high | step#2254 |
| part of A-60 | a companion's new password (1) | too high | step#5904: the 12-character minimum is not in the function that stores a password |
| part of A-60 | a loan statement dated ahead (3) | too high | step#5900 |
| part of A-60 | a pension's dates (1) | too high | step#2285 |
| part of A-60 | a percentage over 100% (1) | too high | step#2273 |
| part of A-60 | an account paid by an earning (1) | too high | step#2275 |
| part of A-60 | a goal's fields against its mode (3) | too high | step#1080 |
| part of A-60 | a repeating item saved with no repeat (2) | too high | step#5968: with no line either, the item defines nothing and no page lists it |
| part of A-60 | the other 33 of today's 58 functions | not a fence | the database refuses the same thing (16), the form is what is wrong and not a stored row (12), the hash refuses it for every writer (4), or every reader refuses it (1, a state with no tax law: the law is in the code, ruling#626, so no database rule could hold it) |
| A-61 | the refusals in `app/services/statement_import/` (8 at the census, 12 functions on 2026-12-22), e.g. `_integrity.py:68`, `_secu_csv.py:379`: a bank file that contradicts itself or another | by part | the 4 rows below |
| part of A-61 | a file read whole, in order, agreeing with itself and with what is recorded (5) | too high | step#5906 |
| part of A-61 | whose bank account and which kind (2) | too high | step#5907 |
| part of A-61 | a line outside its file's days (1) | too high | step#2243 |
| part of A-61 | the other 4 of today's 12 | not a fence | three are keys the database holds; one is a limit on a file's size |
| A-62 | the `reject_*` and `_refuse_*` functions in `app/` (about 120 at the census, 129 on 2026-12-22), e.g. `app/services/entry_service/_refusals.py`, `app/services/status_seam/_refusals.py`: an act the domain forbids, refused with words | by part | the 28 rows below |
| part of A-62 | a day later than the day it is entered (5) | too high | step#5900 |
| part of A-62 | a scheduled item's due date moved (2) | too high | step#1172 |
| part of A-62 | a paid day on an unpaid item (1) | too high | step#1178 |
| part of A-62 | Paid on income, Received on an expense (1) | too high | step#1206 |
| part of A-62 | a payment of $0.00 (2) | too high | step#1041, then step#1178 for an item that is not a transfer |
| part of A-62 | a deleted item marked paid (2) | too high | step#1178, and step#1041 for a transfer: the database refuses the payment and not the status, and un-archiving never brings such an item back |
| part of A-62 | a bill's payment record (1) | too high | none: it works, so it stands (ruling#6809). Both functions that change a purchase ask it, and no page lists a bill's payment among purchases, so a made-up id alone reaches it (step#6240, 2027-01-01) |
| part of A-62 | a figure beside purchases (2) | gone | step#6239: a payment and purchases on one plan are different money, and both count |
| part of A-62 | the old card shape (2) | too high | step#1034 |
| part of A-62 | purchase tracking on an income item (1) | too high | step#5902 |
| part of A-62 | a plain item on a loan (1) | too high | step#5903 |
| part of A-62 | a leftover already spent (1) | too high | step#5905 |
| part of A-62 | a save from a stale page (2) | too high | step#1083 |
| part of A-62 | the transfer service's checks (5) | too high | step#1774 |
| part of A-62 | an unpaid item inside the books (4) | too high | step#5221, step#5222: no unpaid item is stored, and what stays is a question to the owner |
| part of A-62 | books opened past a stated balance (1) | too high | step#1234 |
| part of A-62 | a loan payment's typed start (1) | too high | step#1055 |
| part of A-62 | an escrow change under a recorded payment (2) | too high | step#5910; dated before the loan, step#2308 |
| part of A-62 | a pay stub's figures (1) | too high | step#5911 |
| part of A-62 | a payday out of place (5) | too high | step#5912; inside an existing paycheck, step#1098 |
| part of A-62 | a payday with a time on it (1) | too high | step#5862 |
| part of A-62 | a pay rhythm two paydays share a day on (1) | too high | step#1158 |
| part of A-62 | what a removed paycheck holds (2) | too high | step#5913 |
| part of A-62 | a goal against its account's kind (3) | too high | step#2394, step#1080 |
| part of A-62 | an account's kind or links changed (5) | too high | step#2394, step#2786, step#2345, step#2305, step#1049, step#5901 |
| part of A-62 | a match with an empty side (1) | too high | step#1102 |
| part of A-62 | a match that does not add up (5) | too high | step#5908; a card payback's figure, step#1034 |
| part of A-62 | a payment between the owner's own accounts (2) | too high | step#5909 |
| part of A-62 | the other 67 of today's 129 | not a fence | the database refuses the same thing, the page asks for an answer and the row would be legal without it, or the name matched and nothing is refused |
| A-63 | the `version_id_col` lines in `app/models` (25 at the census) and the stale-page responses, e.g. `app/routes/transactions/_helpers.py:419`, `app/services/transaction_service/_delete.py:290`: a write made from an out-of-date page | by part | the 2 rows below |
| part of A-63 | the counter | too high | step#2234, by its trigger on the twelve tables that carry one: four bulk writes change a row and leave its version as it was |
| part of A-63 | the stale-page compare | too high | step#1083: each route writes the compare by hand, and a form that sends no version passes |
| A-64 | the `ck_*` constraints in `app/models` (164 of 171 at the census, 153 on 2026-12-22), e.g. `ck_transfers_positive_amount`: the domain rule itself | by part | the 9 rows below |
| part of A-64 | `ck_transactions_amount_ownership`, `ck_transfers_amount_ownership` | fence | step#1196: the amount's source is the pricing link the row already carries |
| part of A-64 | `ck_transfers_adhoc_owns_amount` | fence | step#1189: the same source, on a transfer with no definition |
| part of A-64 | `ck_transactions_template_row_needs_due_date`, `ck_transfers_template_row_needs_due_date` | gone | the first at step#1034; the second at `10f9b0c1c`, since an item's due date may be empty |
| part of A-64 | `ck_transactions_settle_day_basis_pairing`, `ck_transactions_cleared_needs_settle_day`, `ck_transactions_carry_needs_settle_day` | fence | step#1177: the row's day, basis and statement link are its movement's, held twice |
| part of A-64 | `ck_users_security_event_kind` | fence | step#2389: its list is a copy of a Python enum |
| part of A-64 | `ck_escrow_component_versions_tombstone_zero_amount` | fence | step#2317: the $0.00 on a removal only repeats the removal's flag |
| part of A-64 | `ck_account_types_revolving_is_plain` | fence | step#2254: it keeps in step four flags that one stored kind replaces |
| part of A-64 | `ck_transaction_entries_side_link_is_a_record` | gone | `887a81a7d` (step#7254), with the mark that only repeated a transfer's link and the table that held both |
| part of A-64 | the other 141 of today's 153 | not a fence | each states a rule of one fact, or of facts none of which the others give; `unit_has_day_of_month`, in three of them, is a copy its foreign key holds; `ck_recurrence_rules_weekday_reading` names an enum's two values to say which dates each allows, where a bare list of them would be a copy |
| A-65 | the trigger families (8 at the census, 10 on 2026-12-22), e.g. `app/append_only_infrastructure.py:210`: a write the rule forbids, and what the audit log records | by part | the 3 rows below |
| part of A-65 | the side-record band (`app/side_band_infrastructure.py`) | gone | `887a81a7d` (step#7254): a transfer keeps no figure, and what moved is said by its event alone |
| part of A-65 | append-only, deleted rows, levels, openings, pay stubs, card payments, pay entries | not a fence | each refuses, for every writer, a state no other stored value rules out |
| part of A-65 | audit and sightings | not a fence | the one writes a record; the other deletes a bank line with its last sighting |
| A-66 | the deploy's guards (9 at the census), e.g. `deploy/shekel-deploy.sh:336` (`preflight_migrations`), `:556` (`refuse_to_repin`): an unsafe deploy | by part | the 10 rows below |
| part of A-66 | `preflight_migrations` | not a fence | it asks early what Alembic refuses for every way in: an image that lacks the database's revision stops at its migrations, and the app starts only after they succeed |
| part of A-66 | `repin_is_safe`, `refuse_to_repin`, `refuse_unstoppable` | not a fence | they choose the way back after a failed deploy and name it |
| part of A-66 | `take_dump` (was `take_predeploy_dump`) | not a fence | it makes the restore point and reads back what it made |
| part of A-66 | the cosign check | too high | step#5223: every normal command checks the signature, and a rollback takes only a version recorded as checked |
| part of A-66 | `check_prerequisites` | gone | `667f9bc10` deleted the source-build deploy script that held it |
| part of A-66 | the entrypoint's `SECRET_KEY` rule | fence | step#1075: the entrypoint asks `app/config.py`, where the rule is written once |
| part of A-66 | the entrypoint's `APP_ROLE_PASSWORD` length | fence | step#1075: the script that sets the password decides its length, and the second copy goes |
| part of A-66 | `_refuse_database_credentials` (added since the census) | not a fence | every start of the web server passes it; its list of names, written twice, is step#5947's |
| part of A-66 | `init_database.py`'s one transaction | not a fence | it is the structure: a first boot is whole or it is nothing |
| part of A-66 | `preflight_layout`, `image_runs_this_layout`, `refuse_layout` (added since the census) | fence | step#2719: a release's image and its host files are applied and taken back as one |
| A-67 | `app/__init__.py:263` (`_require_pinned_locale`), `app/__init__.py:940` (`_ALLOWED_SCHEMAS`), `app/config.py` (`_reject_sentinel`): an unpinned locale, a stray schema, a placeholder secret | by part | the 2 rows below |
| part of A-67 | `_require_pinned_locale` | fence | step#5897: it compares the running locale with the one written in four other files |
| part of A-67 | `_ALLOWED_SCHEMAS`, `_reject_sentinel` | not a fence | the one is the list of schemas to create; the other gives the words before PostgreSQL refuses the placeholder password |
| A-68 | `app/models/mixins.py:532`, `app/models/_derived_flag.py:14` and five append-only ORM guards, e.g. `app/models/loan_anchor_event.py:197`: a wrong type, a write to an immutable record | by part | the 3 rows below |
| part of A-68 | the `settled_on` validator (`app/models/mixins.py:597`) | too high | step#5862: a bulk UPDATE skips it, and no other date column has one |
| part of A-68 | the five append-only ORM guards | not a fence | the words in front of the append-only trigger, which refuses the same writes on all five tables |
| part of A-68 | `app/models/_derived_flag.py:14` | not a fence | a query built on the flag fails to build, whoever writes it |
| A-69 | `app/services/status_seam/_seam.py:327` (`apply_status_change`): the one status writer | not a fence | it is the writer; the checker around it ends at step#1204, and the row's status and settle day both saying "settled" at step#1178 |
| A-215 | `scripts/_integrity_orphan.py:39` (OR-01): a definition with no rule and no rows | fence | step#5968: the database takes a definition with no schedule when its last row goes, unless a merchant's rule names it |
| A-217 | `scripts/_integrity_orphan.py:73` (OR-04): a pay period holding no rows | fence | step#1180 deletes it: an empty pay period is legal, so it names no wrong row |
| A-218 | `scripts/_integrity_orphan.py:81` (OR-05): an active transfer definition with no rows | by part | the 2 rows below |
| part of A-218 | a definition with a schedule | fence | step#1180 deletes it: the first date can be past the last pay period, so it names no wrong row |
| part of A-218 | a definition with no schedule | fence | step#5968, with A-215 |
| A-221 | `scripts/_integrity_balance.py:202` (BA-05): an anchor jump over half the balance | fence | step#1180 deletes it: a large change between two stated balances is no wrong row |
| A-234 | `scripts/_integrity_core.py:91` (`TRANSFER_LEG_RECORDS_JOIN`): the raw-SQL join BA-06 reads | fence | step#1180 deletes BA-06, the join's only reader |
| T-04 | `tools/pylint/shekel_checkers/disable_rationale.py:54` (W9903): a `pylint: disable` with no written reason | fence | step#5922: a disable that hides a real defect hides it just as well with a reason |
| T-08 | `tools/pylint/shekel_checkers/package_privacy.py:223` (W9910): a private module reached across a package boundary | fence | step#1217: what it keeps apart is made right for whoever calls it, and it goes last |
| T-09 | `.pylintrc:26` and the `--fail-on` lists in CI, pre-commit and the per-edit hook: loads the shekel checkers and hard-fails their messages | by part | the 2 rows below |
| part of T-09 | the wiring in `.pylintrc` | wiring | it loads pylint's own `docparams` and our checkers; it stays for the model that teaches pylint what a SQLAlchemy hybrid is |
| part of T-09 | the `--fail-on` lists | fence | step#3657: one list, copied into CI, pre-commit and a command |
| T-11 | `tools/pylint/tests/test_shekel_checkers/`: the checkers' own behaviour | by part | the 2 rows below |
| part of T-11 | the tests of W9901, W9902, W9904, W9907, W9909, W9903 | fence | each goes with its checker: step#1052, step#1050, step#1050, step#1204, step#1060 then step#1059, step#5922; W9910's go with T-08. The design of step#1052 and step#1050 is settled first (ruling#2081) |
| part of T-11 | the tests of the hybrid model | not a fence | they run pylint on code and read what it reports; the model refuses nothing |
| T-12 | `scripts/hooks/post-edit-python.sh`: E, F and the shekel messages on every edit | wiring | it runs pylint on the edited file; its copy of the list ends at step#3657 |
| T-15 | `scripts/hooks/post-edit-template.sh:61`: the `safe` filter on user data | fence | step#5932: the app's templates have no `safe` filter to write |
| T-17 | `scripts/hooks/post-edit-template.sh:94`: an inline `style=` the content security policy drops | fence | step#5918: djlint's own H021 refuses the same |
| T-18 | `scripts/hooks/post-edit-deps.sh`: a package added outside Josh's policy, or with no record of why (ruling#5823) | too high | step#5920: `uv add` never passes it, and it fires after the edit is made; the landing check asks for the record |
| T-19 | `scripts/hooks/stop-check.sh`, `scripts/hooks/ENFORCE_PYLINT_FLOOR`: the 10.00 floor and cross-file duplicate code at turn end | wiring | it runs pylint's stock rules over the whole tree; the sentinel file is its switch |
| T-20 | `scripts/hooks/stop-check.sh` (informational greps): TODO markers, new disables, `except Exception` | fence | step#5922: nobody reads what it prints, and pylint's stock rules already refuse a TODO and a broad `except` |
| T-21 | `scripts/hooks/session-start.sh`: nothing; it prints the session's context | not a fence | it prints the session's context and always exits 0 |
| T-22 | `scripts/hooks/guard-pr-actions.sh`: a pull request opened or merged outside the coordinator (it asks) | gone | `6c073b1b8`; each session queues its own pull request |
| T-23 | `.claude/settings.json` (hooks block): which hook runs when | wiring | it stays for the session's context and the words around a compaction, which check nothing of ours |
| T-24 | `.pre-commit-config.yaml` (the pylint, duplicate-code, manual-harness and checker-test ids): the pylint floors and checker tests at commit | wiring | it runs stock pylint and the checkers' tests; the hook that runs W9901 alone over `tests/` ends with it, at step#1052, whose design is settled first (ruling#2081) |
| T-27 | `.pre-commit-config.yaml` (`pylint-quill`, `quill-tests`, `pylint-ci`, `ci-tests`): the floor and tests of `tools/quill` and `tools/ci` | wiring | it runs stock pylint and the tools' own tests |
| T-28 | `.github/workflows/ci.yml:338`, `docker-publish.yml:95-135`, `tax-law.yml:63`: a release with next year's tax law not yet transcribed | not a fence | it holds the law we carry against the calendar, a fact from outside; every pull request and every release image passes it |
| T-31 | `.github/workflows/ci.yml` (lint, six test shards, the verdict, compose `config`): the merge gate | wiring | it runs the suite, stock linters and Docker's own parse of the compose files |
| T-32 | `.github/workflows/ci.yml:590` (audit-trigger benchmarks): nothing; it measures trigger overhead | not a fence | it prints what the audit triggers cost and asserts nothing about it |
| T-33 | `.github/workflows/docker-publish.yml` (build, cosign signature, digest): an unsigned or unpinned image | not a fence | it builds the image and signs it; the deploy's check of the signature is what refuses |
| T-35 | `tests/test_arch/test_a_control_rendered_invisible_has_a_rule_that_shows_it.py:119`: a hidden control no stylesheet or script reveals | fence | step#5934: one general rule shows whatever a page hides, and names nothing |
| T-36 | `tests/test_arch/test_an_inline_style_is_refused_by_a_gate.py:96`: the inline-style lint rule going missing or silent | fence | step#5918: it holds our rule SHK01 in place, and djlint's own H021 now refuses the same |
| T-38 | `tests/test_arch/test_a_request_is_a_query_or_a_command.py:138`: a page load that is not read-only, a command at the wrong isolation (`balance:R-EN`) | by part | the 2 rows below |
| part of T-38 | the count of the signal's listeners (`:675`) | fence | step#5933: the app's own class opens the transaction, before any listener |
| part of T-38 | the rest | not a fence | each sends a request and asks PostgreSQL what mode it ran in |
| T-39 | `tests/test_arch/test_a_seeded_start_state_is_built_once.py:141`: a shared seed leaking writes between tests | gone | `74472a069`; PostgreSQL refuses a connection to a seed, so no test can write to one |
| T-41 | `tests/test_arch/test_services_no_flask.py:198`: a `flask` import under `app/services/` | fence | step#1076: a service that reads the request fails loudly wherever there is none |
| T-44 | `tests/test_arch/test_the_confirm_guard_binds_first.py:79`: a destructive act submitted before its confirm dialog exists | fence | step#5935: the form that does the act is inside the question that asks |
| T-46 | `tests/test_arch/test_the_login_gate_has_one_home.py:94`: a second home of the login decision (`bank_import:R-BI4`) | fence | step#1076: a second `@login_required` refuses only what the gate already has |
| T-47 | `tests/test_arch/test_the_migration_runner_has_one_home.py:90`: Alembic's command API used outside `app/migration_runner.py` (`balance:R-BAL114`) | fence | step#1073: the test database is built by the deploy's own function, so one program runs the migrations |
| T-50 | `tests/test_arch/test_the_shards_partition_the_suite.py:115`: a shard split that drops or doubles a test | by part | the 2 rows below |
| part of T-50 | the tests that run the split | not a fence | they split a made-up suite and count what each shard got |
| part of T-50 | the tests that read the workflow files | fence | step#5919: the verdict counts what each shard ran |
| T-54 | `tools/ci/ci_scope.py:151` (`EXEMPT_READERS`): a code change classed as registry-only; it fails closed | gone | `e79ea1087`; every pull request runs every grader |
| T-55 | `tools/ci/ci_verdict.py`: a green verdict over a skipped or failed grader | not a fence | every merge waits for it, and it reads how each job ended; its list of jobs is a copy of `needs`, which ends at step#5919 |
| T-56 | `tools/ci/commit_trailers.py`, `tools/ci/trailers.py`: a malformed `Ships:` trailer, a revert git would answer wrongly | gone | `e79ea1087` and `f56f0e174`; the done file `plan/ships/N` replaced the trailer |
| T-57 | `tools/ci/test_bottom_layer.py`: a non-stdlib or upward import in `tools/ci` (`balance:R-BAL223`) | fence | step#5922: a third-party import there fails the job that lacks the package, so it shows red |
| T-58 | `tools/ci/test_ci_workflow.py`: CI wiring that reads a red grader as green | by part | the 2 rows below |
| part of T-58 | the tests that run a step | not a fence | they run the build's gate and the check's hand-over and look at what each did |
| part of T-58 | the tests that read the workflow files | fence | step#5919: the verdict reads the record each grader leaves; a stock linter's rule covers some of the rest |
| T-62b | `.djlint_rules.yaml` (SHK01): an inline `style=` attribute | fence | step#5918: it is SHK01 itself |
| T-64 | `tests/test_routes/test_templates/test_validation_and_form_rules.py:389` (its import half): a render site re-inlining the shared recurrence macro | fence | step#1051: a recurring item's row carries the finished phrase and not the stored rule |
| T-71 | `tests/test_services/test_loan_resolver.py:688`, `:1616`, `tests/test_services/test_loan_ledger.py:292`: a database session inside a pure loan producer | fence | step#1076: a query written there reads the same true rows |
| T-82 | `tests/test_routes/test_grid/test_cadence.py:385`: a hardcoded six-month span returning to the grid template | fence | step#1076: the test after it loads the page and reads the buttons' own numbers |
| T-84 | `tests/test_routes/test_grid/test_mobile_partials.py:824`, `:853`: the reverted panel-swap feature returning | fence | step#1076: it looks for the words of a removed feature |
| T-89 | `tests/test_services/test_savings_dashboard_service/test_dti.py:400` (its second guard): a bare 26-over-12 pay-count literal returning | gone | the constant is deleted and `PayCadence` is the one producer; step#1076 deletes the scan, with a test at a weekly cadence |
| T-96 | `tests/test_integration/test_posting_ledger_loan_reconciliation.py:1957`: the parallel-run oracle reading the code it grades | gone | `2d9197da3`, with the replay it guarded |
| T-97 | `tests/test_models/test_books_boundary_arms.py:387`, `:499`: a revision that rewrites frozen function bodies | fence | step#1073: a shipped revision imports the app's trigger builders, so what it installs grows with them |
| T-98 | `tests/test_routes/test_recurrence_picker/test_the_offer.py`, `TestTheScriptCanReadWhatTheServerSerialized` (its property half): a script reading a property the server stopped sending | fence | step#5937: the server renders the form's controls, so no script reads a fact by its name |
| T-99 | `tests/test_integration/test_security_headers.py:234`: an inline `on<event>=` handler the policy blocks | fence | step#1076: the browser refuses such a handler, so it never works for whoever writes it |
| T-100 | `tests/test_adversarial/test_cache_control.py:104`: a vendored file whose hash differs from `VERSIONS.txt` | fence | step#5936: the fingerprint in the list is a copy of what git holds |
| T-101 | `tests/test_routes/test_auth_required.py:224`, `:277`: a route served without login | by part | the 2 rows below |
| part of T-101 | the two pinned lists (`:76`, `:91`) | fence | step#1076: each is a second copy of a list in `app/login_gate.py` |
| part of T-101 | the rest | not a fence | it asks the running app for every page, signed out |
| T-102 | `.pre-commit-config.yaml` and CI's polyglot lint (shellcheck, yamllint, biome, gitleaks, typos, rumdl and the rest): general lint | not a fence | stock tools running their own rules; SHK01, the one rule of ours among them, is T-62b |
| T-103 | `.pylintrc` (module-line ceiling, `useless-suppression` at :59): an oversized module, a disable that suppresses nothing | not a fence | pylint's own rules; the 1,000-line limit is its default, and the file no longer sets one |
| T-200 | `tests/test_deploy/` (eight files, e.g. `test_container_hardening.py`, `test_proxy_trust_and_headers/`): the hardened deploy posture regressing | by part | the 17 rows below |
| part of T-200 | the 187 tests that run a script, a server or a parser of its own, and the 3 that check their set-up | not a fence | each starts the thing and looks at what it did |
| part of T-200 | what a container of ours holds, can write and is reached by | fence | step#5942: CI starts every compose file we ship and asks the containers; step#5943 writes the hardening block once |
| part of T-200 | the image production runs | fence | step#5223: the deploy compares what runs with what was asked for |
| part of T-200 | the Dockerfile's base image, the state sentinel's path and the secret-key rule | fence | step#1075: each is stated once |
| part of T-200 | the image and the Valkey settings dev and production share | fence | step#2561: one service file that both extend |
| part of T-200 | the container's name and entrypoint, and the credential names, in two scripts | fence | step#5947: the deploy asks compose, and one file lists the names |
| part of T-200 | the image's Python release | fence | step#4959: one place says it |
| part of T-200 | the image's clock | fence | step#1068: no process clock is left to set |
| part of T-200 | what the build context leaves out | fence | step#1074: a list of what goes in |
| part of T-200 | the settings template, the sign-up default and the private files kept out of git | fence | step#5944: a script writes them outside the checkout |
| part of T-200 | the bundled tunnel and the addresses it is trusted by | fence | step#4218: the tunnel is a service, on a socket |
| part of T-200 | what our Nginx files do | fence | step#5945: a running Nginx is asked |
| part of T-200 | how the image is signed, and the scan's label | fence | step#4380 and step#4366: the key is in a service the deploy checks, and a scan that finds no container says so |
| part of T-200 | where the image is published, in the documents | fence | step#5948: the deploy script alone says it |
| part of T-200 | the database's encrypted connections | fence | step#5950: the database refuses any other |
| part of T-200 | the user's number, OpenSSL, uv's image, the digests and the watcher's labels | fence | step#5949: the image, docker and the watcher are asked |
| part of T-200 | 62 tests that guard nothing | fence | step#5946: a run already answers, or no wrong result can be named |
| T-204 | `tests/test_deploy/test_proxy_trust_and_headers/test_nginx_configs.py:124` and five more sites: trusted-proxy ranges disagreeing across nginx, compose and gunicorn | by part | the 3 rows below |
| part of T-204 | production's range | fence | step#3922: the app trusts Nginx's one address |
| part of T-204 | the bundled Nginx's trusted range | fence | step#4218: it is reached on a socket, so no address is trusted |
| part of T-204 | the bundled backend's range, written twice | fence | step#5943: one anchor holds it |
| T-205 | `scripts/test.sh:180-216`, `tests/test_scripts/test_test_runner/test_daemon.py:18`: a test container spawned on the production daemon | by part | the 2 rows below |
| part of T-205 | the refusal | too high | step#1063: `tests/test_deploy/conftest.py` answers the same question its own way, and takes `CI=false` for CI |
| part of T-205 | its tests | not a fence | they run the wrapper and look at what it did |
| T-209 | `scripts/build_test_db_image.py:248` (`cache_key`), `:130`; `tests/test_scripts/test_build_test_db_image.py:102`: a stale baked test template | by part | the 2 rows below |
| part of T-209 | the list of key inputs, its tests, and the image's stamp against the chain's head | fence | step#5969: the bake sees only the files the key hashed, so a file left out fails it |
| part of T-209 | the rest | not a fence | it bakes or starts the image and looks at what came out |
| T-213 | `tests/test_models/test_posting_ref_seed_parity.py:388`: an enum member no migration seeds | fence | step#1072: it holds the enum, the reseed list and the migration's seed equal |
| T-215 | five revision tests asserting `Review:`, e.g. `tests/test_models/test_pay_entries_migration.py:616`: a destructive migration with no recorded review | fence | step#5922: eleven tests of shipped revisions, which do not change; none reads the next one |
| T-217 | `pytest.ini` (`timeout`, the worker and grouping options): a hung test | not a fence | settings of pytest and its plugins; the time limit stops a hung test, whoever wrote it |
| T-218 | `.github/dependabot.yml`: stale dependencies | not a fence | settings of the update bot; the version copies it moves together are held equal by tests of the deploy files, T-200's |
| T-219 | `.gitleaks.toml`, `.djlintrc`, `.hadolint.yaml`, `_typos.toml`, `.rumdl.toml`, `biome.jsonc`, `.yamllint`, `.shellcheckrc`: exemptions from stock rules | by part | the 2 rows below |
| part of T-219 | `biome.jsonc`'s list of shared names | fence | step#5921: four of its names are a copy of what our own scripts define |
| part of T-219 | the rest | not a fence | each is a setting, or lets something past a stock rule, and refuses nothing itself |
| T-220 | `tools/quill/check.py`: a tracker card that breaks the planning rules | gone | `8fe920ad4`, with quill's old GitHub client, which alone loaded it; the plan server holds these rules |
| T-221 | `scripts/check_template_syntax.py`: a template that does not parse | not a fence | Jinja's own parser, run over every template |
| T-222 | `tests/test_routes/test_url_id_converter.py:53`: an integer route rule that escaped the row-id converter | fence | step#5933: the app's URL map is made with our converter, so no route can be added before it |
| T-223 | `tests/test_routes/test_no_baseline_policy/test_the_sweep.py:31`, `:189`: a page that fails for an owner with no baseline scenario | not a fence | it asks the running app for every page, for an owner with no baseline scenario; the test beside it checks that none was left out |
| T-226 | `scripts/_template_checks.py` (on the held branch `e5e46fd6e` only): a template missing a trigger family or a count | fence | step#1073: the migrations are the only builder, so there is no second build to count against |
| T-227 | `tests/test_scripts/test_seed_redaction.py:68`: an email address printed by `seed_user.py` | by part | the 2 rows below |
| part of T-227 | its source half | fence | step#1076: the half that runs the script reads what it printed |
| part of T-227 | its run half | not a fence | it runs the script |

## Fences outside the 90 that another check was to replace

The census planned to replace these rather than delete them. What is still true of that on
2026-12-22; the rest of the list has shipped, the last of T-51 and T-53 on 2026-12-28, when
`8fe920ad4` deleted quill's old GitHub client. A check that takes a fence's place and reads our own text is a
fence too, so ruling#5824 ends it as well.

- T-40, the count of read passes per render: step#1125 puts a rule over the service modules in its
  place, and that rule stands only until a pass can be built nowhere but where a request begins.
- T-01, T-02, T-03, T-13 and T-74, checkers and scans for money built from a float, money rounded
  by hand and a status compared by its name: step#1052 and step#1050, planned as values that
  refuse at run time. ruling#2081 does not count that as a structural fix, so each step settles its
  design first.
- T-29, T-30 and T-80, three detectors of a read of the server's clock: step#1068, and step#1181
  for the last. The checker step#1048 grows for them stands only until step#1068 settles what ends
  it.
- T-91's second list, the form fields that are not a row's id: step#1069 grades it and step#1070
  deletes it.
- A-39, the reconcile panel's own refusal of $0.00, and the part of A-16 that reads a $0.00 close in
  the loan walk: step#1041, by the one refusal at the status seam.
- T-60, two answers to whether a docker daemon is safe to start a container on: step#1063, by one.
