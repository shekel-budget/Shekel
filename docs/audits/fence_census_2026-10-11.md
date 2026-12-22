# O7's fence census (balance:R-BAL263), its KEEP list overturned (ruling#5824)

A LIVE record, outcome O7's (a milestone in the tracker). `balance:R-BAL268` kept the fences listed
KEEP below, and ruling#5824 (2026-12-22) overturns it: no fence is kept, each stands only until the
structural fix that makes its defect unrepresentable and goes with it (CLAUDE.md rule 14).
step#5826 takes each fence still listed here to its structural fix, or shows by a trace that it is
no fence but the structure itself, and rewrites these lists to the result.

## How the census was taken

Two read-only census halves were taken on 2026-10-11 against `dev` at `1e1c7003a`: one over the
tooling and tests (checkers, hooks, CI, test-architecture and source-scanning tests, deploy and
test-infrastructure tests), one over the runtime (`app/`, the migrations, the deploy scripts and
`scripts/`), with the held branch `feat/balance-x-bi-6-4d` at `e5e46fd6e` read wherever a fence's
subject could move. Two neutral verifiers re-read each half adversarially, and one synthesis
reconciled the four, the verifiers winning where they disagreed. Ids are the census's own: `T-` for
tooling and `A-` for runtime; every `file:line` is as committed at `1e1c7003a`, and a group's count
was measured there. Of 240 fences, 83 were classed KEEP, 60 are deleted by existing open steps, 59
needed the steps the census minted, 18 re-ask a constraint PostgreSQL enforces, 10 are obsolete or
duplicate, 7 are kept by rulings and 3 are replaced rather than deleted. The census's working tables
were kept outside the repository, with that day's session records; this file is the record.

## The KEEP list R-BAL268 kept, overturned by ruling#5824 (83)

The census classed a fence KEEP when it read it as a genuine boundary rather than scaffolding around
a defect; ruling#5824 keeps none, and step#5826 sorts each again. The kinds and their counts are the
synthesis's, as the developer confirmed them; where the synthesis named no kind for a fence, the
kind is this record's reading.

### Lint, CI and hook wiring, linter configs, checker unit tests (22)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-09 | `.pylintrc:26` and the `--fail-on` lists in CI, pre-commit and the per-edit hook | loads the shekel checkers and hard-fails their messages | wiring; each message leaves with its checker |
| T-11 | `tools/pylint/tests/test_shekel_checkers/` | the checkers' own behaviour | a checker's tests leave with it |
| T-12 | `scripts/hooks/post-edit-python.sh` | E, F and the shekel messages on every edit | lint wiring |
| T-19 | `scripts/hooks/stop-check.sh`, `scripts/hooks/ENFORCE_PYLINT_FLOOR` | the 10.00 floor and cross-file duplicate code at turn end | lint wiring; the only local catch for cross-file duplicates |
| T-20 | `scripts/hooks/stop-check.sh` (informational greps) | TODO markers, new disables, `except Exception` | informational; it exits 0 |
| T-23 | `.claude/settings.json` (hooks block) | which hook runs when | wiring |
| T-24 | `.pre-commit-config.yaml` (the pylint, duplicate-code, manual-harness and checker-test ids) | the pylint floors and checker tests at commit | lint wiring |
| T-27 | `.pre-commit-config.yaml` (`pylint-quill`, `quill-tests`, `pylint-ci`, `ci-tests`) | the floor and tests of `tools/quill` and `tools/ci` | lint wiring |
| T-31 | `.github/workflows/ci.yml` (lint, six test shards, the verdict, compose `config`) | the merge gate | CI wiring |
| T-32 | `.github/workflows/ci.yml:590` (audit-trigger benchmarks) | nothing; it measures trigger overhead | not a fence |
| T-36 | `tests/test_arch/test_an_inline_style_is_refused_by_a_gate.py:96` | the inline-style lint rule going missing or silent | a test of a linter rule |
| T-50 | `tests/test_arch/test_the_shards_partition_the_suite.py:115` | a shard split that drops or doubles a test | CI infrastructure |
| T-54 | `tools/ci/ci_scope.py:151` (`EXEMPT_READERS`) | a code change classed as registry-only; it fails closed | CI economics, built to outlive the plan gate; deleted by the tracker switch (`balance:X-cx`, L8; `balance:R-BAL399`), every pull request running every grader |
| T-55 | `tools/ci/ci_verdict.py` | a green verdict over a skipped or failed grader | a correctness gate on CI itself |
| T-57 | `tools/ci/test_bottom_layer.py` | a non-stdlib or upward import in `tools/ci` (`balance:R-BAL223`) | layering of the tooling |
| T-58 | `tools/ci/test_ci_workflow.py` | CI wiring that reads a red grader as green | a test of CI's wiring |
| T-102 | `.pre-commit-config.yaml` and CI's polyglot lint (shellcheck, yamllint, biome, gitleaks, typos, rumdl and the rest) | general lint | general linters |
| T-103 | `.pylintrc` (module-line ceiling, `useless-suppression` at :59) | an oversized module, a disable that suppresses nothing | stock configuration that applies design pressure |
| T-217 | `pytest.ini` (`timeout`, the worker and grouping options) | a hung test | a resource guard |
| T-218 | `.github/dependabot.yml` | stale dependencies | supply-chain configuration |
| T-219 | `.gitleaks.toml`, `.djlintrc`, `.hadolint.yaml`, `_typos.toml`, `.rumdl.toml`, `biome.jsonc`, `.yamllint`, `.shellcheckrc` | exemptions from stock rules | general linter configuration |
| T-221 | `scripts/check_template_syntax.py` | a template that does not parse | a general linter |

### Process and approval controls (9)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-04 | `tools/pylint/shekel_checkers/disable_rationale.py:54` (W9903) | a `pylint: disable` with no written reason | a process rule; no app state stands behind it |
| T-18 | `scripts/hooks/post-edit-deps.sh` | a `pyproject.toml` or `uv.lock` edit nobody approved (it asks) | a developer-approval rule |
| T-21 | `scripts/hooks/session-start.sh` | nothing; it prints the session's context | process |
| T-22 | `scripts/hooks/guard-pr-actions.sh` | a pull request opened or merged outside the coordinator (it asks) | an advisory process control; deleted by step#1819 on the developer's word (ruling#1828, asked under `balance:R-BAL268`), each session queueing its own pull request into `dev` |
| T-56 | `tools/ci/commit_trailers.py`, `tools/ci/trailers.py` | a malformed `Ships:` trailer, a revert git would answer wrongly | git is the truth of what shipped (`balance:R-BAL170`); deleted by the tracker switch (`balance:X-cx`, L8; `balance:R-BAL389`), the done file `plan/ships/N` replacing the trailer (`balance:R-BAL359`) |
| T-97 | `tests/test_models/test_books_boundary_arms.py:387`, `:499` | a revision that rewrites frozen function bodies | an applied migration is immutable history |
| T-213 | `tests/test_models/test_posting_ref_seed_parity.py:388` | an enum member no migration seeds | migrations are frozen history; `X-dl` may retire its migration leg. The stored ledger's four enums left it at step#2915 with their `ref` tables; its other enums stay |
| T-215 | five revision tests asserting `Review:`, e.g. `tests/test_models/test_pay_entries_migration.py:616` | a destructive migration with no recorded review | a developer-approval rule |
| T-220 | `tools/quill/check.py` | a tracker card that breaks the planning rules | the planning process, `X-cx`'s home for the plan gate's owner and cap arms |

### Security boundaries (14)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-15 | `scripts/hooks/post-edit-template.sh:61` | the `safe` filter on user data | cross-site scripting; autoescape is the boundary and this is its review prompt |
| T-17 | `scripts/hooks/post-edit-template.sh:94` | an inline `style=` the content security policy drops | an external constraint no template type spans |
| T-33 | `.github/workflows/docker-publish.yml` (build, cosign signature, digest) | an unsigned or unpinned image | supply chain |
| T-46 | `tests/test_arch/test_the_login_gate_has_one_home.py:94` | a second home of the login decision (`bank_import:R-BI4`) | authentication, over a third-party name Python cannot hide |
| T-62b | `.djlint_rules.yaml` (SHK01) | an inline `style=` attribute | the content security policy |
| T-99 | `tests/test_integration/test_security_headers.py:234` | an inline `on<event>=` handler the policy blocks | the content security policy |
| T-100 | `tests/test_adversarial/test_cache_control.py:104` | a vendored file whose hash differs from `VERSIONS.txt` | supply chain |
| T-101 | `tests/test_routes/test_auth_required.py:224`, `:277` | a route served without login | authentication |
| T-200 | `tests/test_deploy/` (eight files, e.g. `test_container_hardening.py`, `test_proxy_trust_and_headers/`) | the hardened deploy posture regressing | YAML, nginx, Dockerfile and shell that no type system spans |
| T-205 | `scripts/test.sh:180-216`, `tests/test_scripts/test_test_runner/test_daemon.py:18` | a test container spawned on the production daemon | the production-safety boundary; `X-bt` makes it one producer |
| T-227 | `tests/test_scripts/test_seed_redaction.py:68` | an email address printed by `seed_user.py` | personal data in logs |
| A-57 | `app/login_gate.py:84` (`PUBLIC_ENDPOINTS`) | a route opened without being named | a fail-closed default |
| A-58 | group of 66 ownership calls, e.g. `app/utils/auth_helpers.py:85`, `app/services/transfer_service/_ownership.py:36` | another owner's row, a 404 either way | authorization; `C13-c` and `X-bc` make some cross-owner states unstorable, and the request check stays |
| A-59 | group of 10: `CSRFProtect` (`app/extensions.py`), eight `limiter.limit` sites, the last-activity stamp (`app/__init__.py:743`) | a forged post, brute force, an idle session | the request boundary |

### Import-layering rules over names Python cannot hide (4)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-08 | `tools/pylint/shekel_checkers/package_privacy.py:223` (W9910) | a private module reached across a package boundary | Python has no package privacy, and every one-home design here uses this one |
| T-41 | `tests/test_arch/test_services_no_flask.py:198` | a `flask` import under `app/services/` | a third-party import Python cannot make unwritable |
| T-47 | `tests/test_arch/test_the_migration_runner_has_one_home.py:90` | Alembic's command API used outside `app/migration_runner.py` (`balance:R-BAL114`) | a third-party API Python cannot hide |
| T-71 | `tests/test_services/test_loan_resolver.py:688`, `:1616`, `tests/test_services/test_loan_ledger.py:292` | a database session inside a pure loan producer | a purity rule; its flask half duplicates T-41 and goes at `X-dq` |

### Tests that a structure reached everywhere, or a contract across languages (8)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-35 | `tests/test_arch/test_a_control_rendered_invisible_has_a_rule_that_shows_it.py:119` | a hidden control no stylesheet or script reveals | a Jinja, CSS and JS contract no type spans |
| T-38 | `tests/test_arch/test_a_request_is_a_query_or_a_command.py:138` | a page load that is not read-only, a command at the wrong isolation (`balance:R-EN`) | it grades the mechanism in `app/db_transaction.py` |
| T-44 | `tests/test_arch/test_the_confirm_guard_binds_first.py:79` | a destructive act submitted before its confirm dialog exists | a rendered-order lock on a structural fix |
| T-64 | `tests/test_routes/test_templates/test_validation_and_form_rules.py:389` (its import half) | a render site re-inlining the shared recurrence macro | a one-spelling lock with no structural form |
| T-98 | `tests/test_routes/test_recurrence_picker/test_the_offer.py`, `TestTheScriptCanReadWhatTheServerSerialized` (its property half) | a script reading a property the server stopped sending | a Python and JS contract |
| T-204 | `tests/test_deploy/test_proxy_trust_and_headers/test_nginx_configs.py:124` and five more sites | trusted-proxy ranges disagreeing across nginx, compose and gunicorn | one network fact in three formats |
| T-222 | `tests/test_routes/test_url_id_converter.py:53` | an integer route rule that escaped the row-id converter | it grades that the converter reached every rule |
| T-223 | `tests/test_routes/test_no_baseline_policy/test_the_sweep.py:31`, `:189` | a page that fails for an owner with no baseline scenario | a state the rulings keep legal (`recurrence:R-R30`) |

### Regression locks of a removed spelling that stays writable (3)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-82 | `tests/test_routes/test_grid/test_cadence.py:385` | a hardcoded six-month span returning to the grid template | the spelling stays writable and has no defect class |
| T-84 | `tests/test_routes/test_grid/test_mobile_partials.py:824`, `:853` | the reverted panel-swap feature returning | a dead-code lock, not a defect class |
| T-89 | `tests/test_services/test_savings_dashboard_service/test_dti.py:400` (its second guard) | a bare 26-over-12 pay-count literal returning | a removed constant stays writable; the first guard is obsolete and goes at `X-dq` |

### External inputs (4)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-28 | `.github/workflows/ci.yml:338`, `docker-publish.yml:95-135`, `tax-law.yml:63` | a release with next year's tax law not yet transcribed | the IRS, SSA and North Carolina publish it; its absence is not ours to prevent |
| A-60 | group of 44 schema validators in `app/schemas/`, e.g. `validation/transfers.py:110`, `validation/salary.py:679` | bad form input | external input |
| A-61 | group of 8 refusals in `app/services/statement_import/`, e.g. `_integrity.py:68`, `_secu_csv.py:379` | a bank file that contradicts itself or another | external input |
| A-67 | group of 3: `app/__init__.py:263` (`_require_pinned_locale`), `app/__init__.py:940` (`_ALLOWED_SCHEMAS`), `app/config.py` (`_reject_sentinel`) | an unpinned locale, a stray schema, a placeholder secret | the process environment |

### Database constraints, triggers and ORM guards that are the rule, and the seam they protect (6)

| id | where | what it guards | why it stays |
|---|---|---|---|
| A-02 | `app/services/transfer_service/_validation.py:397` (`assert_restorable`, check 3) | restoring a transfer onto an archived account | a domain rule; its three shadow checks go at `X-bi-6-4d` |
| A-05 | `app/services/transfer_service/_side_days.py:131` (`pair_fallback_day`) | a transfer side with no day of its own borrows one | a derivation, not a fence; renamed from `repair_fallback` at step#1175 (`BAL-640`) |
| A-64 | group: 164 of the 171 `ck_*` constraints in `app/models`, e.g. `ck_transfers_positive_amount`, `ck_transactions_cleared_needs_settle_day` | the domain rule itself | the constraint is the rule |
| A-65 | group of 7 trigger families, e.g. `app/append_only_infrastructure.py:210` | audit, append-only, deleted rows, levels, openings, pay stubs, sightings | the trigger is the rule. The census counted 8: the eighth, a balanced journal (`app/posting_infrastructure.py:97`), went with the stored ledger's tables at step#2915 (`R-BAL384`, ruling#2911) |
| A-68 | group of 7: `app/models/mixins.py:532`, `app/models/_derived_flag.py:14` and five append-only ORM guards (e.g. `app/models/loan_anchor_event.py:197`) | a wrong type, a write to an immutable record | the ORM guard is the rule. The census counted 9: the journal's two guards (`app/models/journal_entry.py:413`, `:430`) went with the stored ledger's tables at step#2915 (`R-BAL384`, ruling#2911) |
| A-69 | `app/services/status_seam/_seam.py:327` (`apply_status_change`) | the one status writer | it is the structural target; the W9907 fence around it goes at `X-aj2` |

### Domain refusals with words, and stale-page refusals (2 groups)

| id | where | what it guards | why it stays |
|---|---|---|---|
| A-62 | group of about 120 `reject_*` and `_refuse_*` in `app/`, e.g. `app/services/entry_service/_refusals.py`, `app/services/status_seam/_refusals.py` | an act the domain forbids, refused with words | a domain refusal; `books_hold`'s two spellings inside it are a finding, not a KEEP |
| A-63 | group: 25 `version_id_col` lines in `app/models` and the stale-page responses, e.g. `app/routes/transactions/_helpers.py:419`, `app/services/transaction_service/_delete.py:290` | a write made from an out-of-date page | concurrency |

### Fail-closed deploy guards (2)

| id | where | what it guards | why it stays |
|---|---|---|---|
| A-56 | `app/audit_infrastructure.py:171` (`require_audit_triggers`) | a deploy where an audited table lacks its trigger | fail closed; it counts, and `X-ej` makes it compare the set (`BAL-635`). It counts three tables fewer since step#2915, the stored ledger's having left `AUDITED_TABLES` with them |
| A-66 | group of 9 guards, e.g. `deploy/shekel-deploy.sh:336` (`preflight_migrations`), `:556` (`refuse_to_repin`) | an unsafe deploy | fail closed |

### Test-infrastructure contracts (4)

| id | where | what it guards | why it stays |
|---|---|---|---|
| T-39 | `tests/test_arch/test_a_seeded_start_state_is_built_once.py:141` | a shared seed leaking writes between tests | a test-infrastructure contract; deleted by step#2954 on the developer's word (ruling#3870), no seed taking connections and no test database outliving its test |
| T-96 | `tests/test_integration/test_posting_ledger_loan_reconciliation.py:1957` | the parallel-run oracle reading the code it grades | oracle independence; `G1` rewrites it when the allowlist it parses goes. Deleted instead at `2d9197da3` (task#3384) with the replay it guarded, the oracle grading hand-worked figures since (ruling#3383; its test list approved by the developer 2026-11-10) |
| T-209 | `scripts/build_test_db_image.py:248` (`cache_key`), `:130`; `tests/test_scripts/test_build_test_db_image.py:102` | a stale baked test template | the key is derived and the image verified |
| T-226 | `scripts/_template_checks.py` (on the held branch `e5e46fd6e` only) | a template missing a trigger family or a count | each count is read from its producer's constant |

### Integrity hygiene reports with no invariant behind them (5)

| id | where | what it guards | why it stays |
|---|---|---|---|
| A-215 | `scripts/_integrity_orphan.py:39` (OR-01) | a definition with no rule and no rows | hygiene; an empty definition is legal |
| A-217 | `scripts/_integrity_orphan.py:73` (OR-04) | a pay period holding no rows | hygiene, and noisy: an empty period is ordinary |
| A-218 | `scripts/_integrity_orphan.py:81` (OR-05) | an active transfer definition with no rows | hygiene |
| A-221 | `scripts/_integrity_balance.py:202` (BA-05) | an anchor jump over half the balance | a heuristic |
| A-234 | `scripts/_integrity_core.py:91` (`TRANSFER_LEG_RECORDS_JOIN`) | the raw-SQL join DC-11 and BA-06 read | the sweep's own SQL; a view both sides read is the alternative |

## The fences kept by a ruling, overturned by ruling#5824 (7)

Each stood because a developer ruling put it there, and a question step put the reopening to the
developer with worked numbers (`balance:R-BAL267`). Ruling#5824 keeps none: step#5826 takes each
still standing to its structural fix with the rest. The posted-ledger family is ruled by `R-DM`,
`R-DU`, `R-DV`, `R-BAL98`, `R-BAL102` and `R-BAL122`, against rule 14's own (`R-JA`, `R-IY`).

| id | where | what it guards | ruled by | question |
|---|---|---|---|---|
| A-18 | `scripts/init_database.py:313` (`resync_all_cash_postings_after_migration`) | re-books every settled source's journal entries at each deploy | the posted-ledger family | `balance:X-ek`; answered by `R-BAL384` (ruling#2037), deleted by task#3077 |
| A-19 | `scripts/init_database.py:378` (`backfill_loan_payment_postings_after_migration`) | re-reconciles every loan's corrections at each deploy | the posted-ledger family | `balance:X-ek`; answered by `R-BAL384` (ruling#2037), deleted by task#3077 |
| A-22 | `app/services/loan_posting_service/_sync.py:300` (`_assert_checked_projection`) | the posted loan ledger equals the loan's fold, date by date | the posted-ledger family | `balance:X-ek`; answered by `R-BAL384` (ruling#2037), deleted by task#3093 |
| A-23 | `scripts/_integrity_consistency.py:232` (DC-10) | an undated movement holding a live journal leg | the posted-ledger family | `balance:X-ek`; answered by `R-BAL384` (ruling#2037), deleted by task#3077 |
| A-25 | `app/services/pay_period_gates.py:424` (`reject_moved_ledger`) | removing earlier paychecks when a booked total would move | `pay_calendar:R-PC53`, `R-PC114` | `pay_calendar:C25`; answered yes by ruling#2517, deleted by task#2775 |
| A-38 | `app/exceptions.py:129` (`ForeignAccountError`) | a balance read handed another owner's account | `R-GV` | `balance:X-el` |
| A-41 | `app/services/loan_recurrence_sync.py:580` (`sync_loan_payment_start`) | a loan rule's start date re-copied from the loan | `recurrence:R-R29` | `recurrence:R31` |

DC-09 (A-46, `scripts/_integrity_consistency.py:196`) is not kept by a ruling: `pay_calendar:C13-c`
deletes it (`pay_calendar:R-PC48`), and `pay_calendar:C26` first asks whether that migration also
keys `salary.paycheck_lines`, the table DC-09 reads, or DC-09 stays.

## The fences a planned step replaces rather than deletes

- T-40, the per-render read-pass count, by `pay_calendar:C11`'s layer predicate; deleting it instead
  takes a route-only `BalanceContext` factory.
- T-51's owner and cap arms, by `X-cx`'s `tools/quill/check.py` and the tracker Action: the rule set
  moves home.
- T-53, the shipped-against-git arm, by the ship marker `plan/ships/N` (`balance:R-BAL359`) and
  `quill sync` (`balance:R-BAL184`), a stored card state kept by a reconciler.
- T-06, W9908's list, possibly by W9910 package privacy, as `G1`'s trace decides. Deleted instead
  with W9908 at step#2915, the tables and models it guarded gone (ruling#2911).
- T-01, T-02, T-03, T-13 and T-74, static checkers, by run-time refusals (`FloatOperation`, `Money`,
  a raising `DisplayLabel.__eq__`), so their coverage becomes the code that runs.
- T-29, T-30 and T-80, three detectors, by `pay_calendar:C10`'s process-clock checker extended to
  `tests/` (`pay_calendar:C24`, `X-dx`); that checker is itself KEEP-class.
- A-21's remainder and A-22, the per-door posting field filters and the E1a assert, by `X-ai-b`'s
  commit-boundary grader and `X-d`'s per-visible-date assert; `X-ek` decides.
- T-91's second list, graded by an arm at `X-dh` rather than deleted; `X-dz` deletes it.
- T-216, the code-reviewer agent's mirror of the rules, rewritten and kept by `X-cx`'s last card and
  `X-bi-6-4d-2`; deleted by task#3652 on the developer's word (ruling#3649): the agent keeps no
  copy of the rules, and the rules only the copy held moved into `.claude/rules/`.
- A-39 and A-16's `$0.00` arm, the reconcile panel's and the loan walk's, by `X-db`'s one refusal at
  the status seam.
- T-60's two producers of whether a docker daemon is safe, by `X-bt`'s one predicate.

## The result (step#5826)

What became of each of the 90 fences the two lists above kept, each traced again in the code after
ruling#5824. One row for each fence; a group row is split where its members differ. A step named
here is where the fence ends, and whether that step has shipped is the tracker's to say.

A fence is sorted by the first of these that fits, a group member by member. A checker's own tests
take that checker's verdict, and wiring stays while anything it runs stays.

1. It is deleted already, or the second copy it watches for is deleted and the value has one
   producer: **gone**, with the commit, or the step that deletes what is left of it.
2. It refuses and checks nothing, or it is a general tool's stock rule, or it starts the app's own
   feature and checks what came out: **not a fence**.
3. It reads text this project wrote, or compares or repairs two copies: **fence**. Its step ends it
   one of three ways: the database refuses the wrong row, the value gets one producer, or no wrong
   row, answer or setting can be named and it is deleted.
4. It is a database rule. Blank each value it names: if one can be filled back from other stored
   values, and no declared key ties it to its source, **fence**; otherwise **not a fence**, since a
   database rule makes the wrong row unstorable (ruling#2081).
5. It is a refusal at run time. If the next of its kind (a route, an adapter, any writer, a bulk
   UPDATE included) could skip it and let the wrong outcome through, **too high**: its step moves
   the rule to the database, or to the one door all of them pass, and the check stays only for its
   words. Otherwise **not a fence**.

| id | verdict | its step, commit or reason |
|---|---|---|
| A-18 | gone | `3de5d9463`, with the stored ledger it re-booked |
| A-19 | gone | `3de5d9463`, with the stored ledger it re-reconciled |
| A-22 | gone | `34cc5c50e`, with the stored ledger it checked |
| A-23 | gone | `3de5d9463`, with the stored ledger it read |
| A-25 | gone | `e0be0c0f2`; no booked total is stored for a removal to move |
| T-22 | gone | `6c073b1b8`; each session queues its own pull request |
| T-39 | gone | `74472a069`; PostgreSQL refuses a connection to a seed, so no test can write to one |
| T-54 | gone | `e79ea1087`; every pull request runs every grader |
| T-56 | gone | `e79ea1087` and `f56f0e174`; the done file `plan/ships/N` replaced the trailer |
| T-96 | gone | `2d9197da3`, with the replay it guarded |
| A-02 | too high | step#4559: a writer that un-deletes a transfer and skips the check is refused by nothing |
| A-05 | not a fence | it works a day out and refuses nothing (`app/services/transfer_service/_side_days.py:207`) |
| A-56 | fence | step#1073: it holds the hand-written `AUDITED_TABLES` against the database's own tables |
| A-63, the counter | too high | step#2234: four bulk writes change a row and leave its version as it was |
| A-63, the stale-page compare | too high | step#1083: each route writes the compare by hand, and a form that sends no version passes |
| A-64, `ck_transactions_amount_ownership`, `ck_transfers_amount_ownership` | fence | step#1196: the amount's source is the pricing link the row already carries |
| A-64, `ck_transfers_adhoc_owns_amount` | fence | step#1189: the same source, on a transfer with no definition |
| A-64, `ck_transactions_template_row_needs_due_date`, `ck_transfers_template_row_needs_due_date` | fence | step#1172: they require a stored copy of the date the occurrence gives |
| A-64, `ck_transactions_settle_day_basis_pairing`, `ck_transactions_cleared_needs_settle_day`, `ck_transactions_carry_needs_settle_day` | fence | step#1177: the row's day, basis and statement link are its movement's, held twice |
| A-64, `ck_users_security_event_kind` | fence | step#2389: its list is a copy of a Python enum |
| A-64, `ck_escrow_component_versions_tombstone_zero_amount` | fence | step#2317: the $0.00 on a removal only repeats the removal's flag |
| A-64, `ck_account_types_revolving_is_plain` | fence | step#2254: it keeps in step four flags that one stored kind replaces |
| A-64, `ck_transaction_entries_side_link_is_a_record` | fence | step#2024: on a transfer's side the mark only repeats the link |
| A-64, the other 141 of today's 153 | not a fence | each states a rule of one fact, or of facts none of which the others give; `unit_has_day_of_month`, in three of them, is a copy its foreign key holds |
| A-65, the side-record band (`app/side_band_infrastructure.py`) | fence | step#2024: "settled" is held by a transfer's status, its figure and its records' days |
| A-65, append-only, deleted rows, levels, openings, pay stubs, card payments, pay entries | not a fence | each refuses, for every writer, a state no other stored value rules out |
| A-65, audit and sightings | not a fence | the one writes a record; the other deletes a bank line with its last sighting |
| A-68, the `settled_on` validator (`app/models/mixins.py:597`) | too high | step#5862: a bulk UPDATE skips it, and no other date column has one |
| A-68, the five append-only ORM guards | not a fence | the words in front of the append-only trigger, which refuses the same writes on all five tables |
| A-68, `app/models/_derived_flag.py:14` | not a fence | a query built on the flag fails to build, whoever writes it |
| A-69 | not a fence | it is the writer; the checker around it ends at step#1204, and the row's status and settle day both saying "settled" at step#1178 |
| A-38 | too high | step#1054: a balance read that keeps nothing in the read pass never asks whose account it was handed |
| A-41 | fence | step#1055: it copies a loan's first due date onto the payment's stored start, at six saves |
| A-57 | not a fence | one hook every request passes; a page nobody listed is closed (`app/login_gate.py:104`) |
| A-58, a row looked up by its id | too high | step#5894: each route calls the check by hand; the database can show a request only its owner's rows |
| A-58, a submitted link to another row | too high | step#1223, step#2390, step#2282, step#2271, step#2345, step#2386, step#1049: a key that carries the owner; step#1044 for the account a payroll line pays into |
| A-58, `require_owner` | too high | step#5895: 210 views carry it, and one without it is open to the companion |
| A-59, a wrong two-factor code's count | too high | step#5896: the two doors that take a code count it by hand |
| A-59, CSRF, the rate limits, the last-activity stamp | not a fence | every request passes the first, the default limits and the last; a stricter limit is a setting of its door, and the count that stops password guessing is inside the password check |
| A-67, `_require_pinned_locale` | fence | step#5897: it compares the running locale with the one written in four other files |
| A-67, `_ALLOWED_SCHEMAS`, `_reject_sentinel` | not a fence | the one is the list of schemas to create; the other gives the words before PostgreSQL refuses the placeholder password |
| A-60, purchase tracking on an income item (4) | too high | step#5902 |
| A-60, which repeats an item may have (4) | too high | step#5901; a due-date repeat's interval is step#4604's |
| A-60, a monthly ceiling on a due-date repeat (1) | too high | step#4604 |
| A-60, paydays moved off closed days on a short cadence (2) | too high | step#1158; the same two functions' first payday off its rhythm is a request, since the row stored is a legal rhythm |
| A-60, an account type's flags (2) | too high | step#2254 |
| A-60, a companion's new password (1) | too high | step#5904: the 12-character minimum is not in the function that stores a password |
| A-60, a loan statement dated ahead (3) | too high | step#5900 |
| A-60, a pension's dates (1) | too high | step#2285 |
| A-60, a percentage over 100% (1) | too high | step#2273 |
| A-60, an account paid by an earning (1) | too high | step#2275 |
| A-60, a goal's fields against its mode (3) | too high | step#1080 |
| A-60, the other 35 of today's 58 functions | not a fence | the database refuses the same thing (16), the form is what is wrong and not a stored row (14), the hash refuses it for every writer (4), or every reader refuses it (1, a state with no tax law, ruling#626) |
| A-61, a file read whole, in order, agreeing with itself and with what is recorded (5) | too high | step#5906 |
| A-61, whose bank account and which kind (2) | too high | step#5907 |
| A-61, a line outside its file's days (1) | too high | step#2243 |
| A-61, the other 4 of today's 12 | not a fence | three are keys the database holds; one is a limit on a file's size |
| A-62, a day later than the day it is entered (5) | too high | step#5900 |
| A-62, a scheduled item's due date moved (2) | too high | step#1172 |
| A-62, a paid day on an unpaid item (1) | too high | step#1178 |
| A-62, Paid on income, Received on an expense (1) | too high | step#1206 |
| A-62, a payment of $0.00 (2) | too high | step#1041, then step#1178 for an item that is not a transfer |
| A-62, a bill's payment record, and a figure beside purchases (3) | too high | step#2024 |
| A-62, the old card shape (2) | too high | step#1034 |
| A-62, purchase tracking on an income item (1) | too high | step#5902 |
| A-62, a plain item on a loan (1) | too high | step#5903 |
| A-62, a leftover already spent (1) | too high | step#5905 |
| A-62, a save from a stale page (2) | too high | step#1083 |
| A-62, the transfer service's checks (5) | too high | step#1774 |
| A-62, an unpaid item inside the books (4) | too high | step#5221, step#5222: no unpaid item is stored, and what stays is a question to the owner |
| A-62, books opened past a stated balance (1) | too high | step#1234 |
| A-62, a loan payment's typed start (1) | too high | step#1055 |
| A-62, an escrow change under a recorded payment (2) | too high | step#5910; dated before the loan, step#2308 |
| A-62, a pay stub's figures (1) | too high | step#5911 |
| A-62, a payday out of place (5) | too high | step#5912; inside an existing paycheck, step#1098 |
| A-62, a payday with a time on it (1) | too high | step#5862 |
| A-62, a pay rhythm two paydays share a day on (1) | too high | step#1158 |
| A-62, what a removed paycheck holds (2) | too high | step#5913 |
| A-62, a goal against its account's kind (3) | too high | step#2394, step#1080 |
| A-62, an account's kind or links changed (5) | too high | step#2394, step#2786, step#2345, step#2305, step#1049, step#5901 |
| A-62, a match with an empty side (1) | too high | step#1102 |
| A-62, a match that does not add up (5) | too high | step#5908; a card payback's figure, step#1034 |
| A-62, a payment between the owner's own accounts (2) | too high | step#5909 |
| A-62, the other 69 of today's 129 | not a fence | the database refuses the same thing, the page asks for an answer and the row would be legal without it, or the name matched and nothing is refused |
| T-04 | fence | step#5922: a disable that hides a real defect hides it just as well with a reason |
| T-09, the wiring in `.pylintrc` | wiring | it loads pylint's own `docparams` and our checkers; it stays for the model that teaches pylint what a SQLAlchemy hybrid is |
| T-09, the `--fail-on` lists | fence | step#3657: one list, copied into CI, pre-commit and a command |
| T-11, the tests of W9901, W9902, W9904, W9907, W9909, W9903 | fence | each goes with its checker: step#1052, step#1050, step#1050, step#1204, step#1060 then step#1059, step#5922; W9910's go with T-08 |
| T-11, the tests of the hybrid model | not a fence | they run pylint on code and read what it reports; the model refuses nothing |
| T-12 | wiring | it runs pylint on the edited file; its copy of the list ends at step#3657 |
| T-18 | too high | step#5920: `uv add` never passes it, and it fires after the edit is made |
| T-19 | wiring | it runs pylint's stock rules over the whole tree; the sentinel file is its switch |
| T-20 | fence | step#5922: nobody reads what it prints, and pylint's stock rules already refuse a TODO and a broad `except` |
| T-21 | not a fence | it prints the session's context and always exits 0 |
| T-23 | wiring | it stays for the session's context and the context meter, which check nothing of ours |
| T-24 | wiring | it runs stock pylint and the checkers' tests; the hook that runs W9901 alone over `tests/` ends with it, at step#1052 |
| T-27 | wiring | it runs stock pylint and the tools' own tests |
| T-31 | wiring | it runs the suite, stock linters and Docker's own parse of the compose files |
| T-32 | not a fence | it prints what the audit triggers cost and asserts nothing about it |
| T-36 | fence | step#5918: it holds our rule SHK01 in place, and djlint's own H021 now refuses the same |
| T-50, the tests that run the split | not a fence | they split a made-up suite and count what each shard got |
| T-50, the tests that read the workflow files | fence | step#5919: the verdict counts what each shard ran |
| T-55 | not a fence | every merge waits for it, and it reads how each job ended; its list of jobs is a copy of `needs`, which ends at step#5919 |
| T-57 | fence | step#5922: a third-party import there fails the job that lacks the package, so it shows red |
| T-58, the tests that run a step | not a fence | they run the build's gate and the check's hand-over and look at what each did |
| T-58, the tests that read the workflow files | fence | step#5919: the verdict reads the record each grader leaves; a stock linter's rule covers some of the rest |
| T-97 | fence | step#1073: a shipped revision imports the app's trigger builders, so what it installs grows with them |
| T-102 | not a fence | stock tools running their own rules; SHK01, the one rule of ours among them, is T-62b |
| T-103 | not a fence | pylint's own rules; the 1,000-line limit is its default, and the file no longer sets one |
| T-213 | fence | step#1072: it holds the enum, the reseed list and the migration's seed equal |
| T-215 | fence | step#5922: eleven tests of shipped revisions, which do not change; none reads the next one |
| T-217 | not a fence | settings of pytest and its plugins; the time limit stops a hung test, whoever wrote it |
| T-218 | not a fence | settings of the update bot; the version copies it moves together are held equal by tests of the deploy files, T-200's |
| T-219, `biome.jsonc`'s list of shared names | fence | step#5921: four of its names are a copy of what our own scripts define |
| T-219, the rest | not a fence | each is a setting, or lets something past a stock rule, and refuses nothing itself |
| T-220 | gone | the plan server holds these rules now; step#4282 deletes the copy left here, which only quill's old GitHub client loads |
| T-221 | not a fence | Jinja's own parser, run over every template |
| T-08 | fence | step#1217: what it keeps apart is made right for whoever calls it, and it goes last |
| T-15 | fence | step#5932: the app's templates have no `safe` filter to write |
| T-17 | fence | step#5918: djlint's own H021 refuses the same |
| T-33 | not a fence | it builds the image and signs it; the deploy's check of the signature is what refuses |
| T-35 | fence | step#5934: one general rule shows whatever a page hides, and names nothing |
| T-38, the count of the signal's listeners (`:675`) | fence | step#5933: the app's own class opens the transaction, before any listener |
| T-38, the rest | not a fence | each sends a request and asks PostgreSQL what mode it ran in |
| T-41 | fence | step#1076: a service that reads the request fails loudly wherever there is none |
| T-44 | fence | step#5935: the form that does the act is inside the question that asks |
| T-46 | fence | step#1076: a second `@login_required` refuses only what the gate already has |
| T-47 | fence | step#1073: the test database is built by the deploy's own function, so one program runs the migrations |
| T-62b | fence | step#5918: it is SHK01 itself |
| T-64, its import half | fence | step#1051: a recurring item's row carries the finished phrase and not the stored rule |
| T-71 | fence | step#1076: a query written there reads the same true rows |
| T-82 | fence | step#1076: the test after it loads the page and reads the buttons' own numbers |
| T-84 | fence | step#1076: it looks for the words of a removed feature |
| T-89 | gone | the constant is deleted and `PayCadence` is the one producer; step#1076 deletes the scan, with a test at a weekly cadence |
| T-98, its property half | fence | step#5937: the server renders the form's controls, so no script reads a fact by its name |
| T-99 | fence | step#1076: the browser refuses such a handler, so it never works for whoever writes it |
| T-100 | fence | step#5936: the fingerprint in the list is a copy of what git holds |
| T-101, the two pinned lists (`:76`, `:91`) | fence | step#1076: each is a second copy of a list in `app/login_gate.py` |
| T-101, the rest | not a fence | it asks the running app for every page, signed out |
| T-200, the 187 tests that run a script, a server or a parser of its own, and the 3 that check their set-up | not a fence | each starts the thing and looks at what it did |
| T-200, what a container of ours holds, can write and is reached by | fence | step#5942: CI starts every compose file we ship and asks the containers; step#5943 writes the hardening block once |
| T-200, the image production runs | fence | step#5223: the deploy compares what runs with what was asked for |
| T-200, the Dockerfile's base image, the state sentinel's path and the secret-key rule | fence | step#1075: each is stated once |
| T-200, the image and the Valkey settings dev and production share | fence | step#2561: one service file that both extend |
| T-200, the container's name and entrypoint, and the credential names, in two scripts | fence | step#5947: the deploy asks compose, and one file lists the names |
| T-200, the image's Python release | fence | step#4959: one place says it |
| T-200, the image's clock | fence | step#1068: no process clock is left to set |
| T-200, what the build context leaves out | fence | step#1074: a list of what goes in |
| T-200, the settings template, the sign-up default and the private files kept out of git | fence | step#5944: a script writes them outside the checkout |
| T-200, the bundled tunnel and the addresses it is trusted by | fence | step#4218: the tunnel is a service, on a socket |
| T-200, what our Nginx files do | fence | step#5945: a running Nginx is asked |
| T-200, how the image is signed, and the scan's label | fence | step#4380 and step#4366: the key is in a service the deploy checks, and a scan that finds no container says so |
| T-200, where the image is published, in the documents | fence | step#5948: the deploy script alone says it |
| T-200, the database's encrypted connections | fence | step#5950: the database refuses any other |
| T-200, the user's number, OpenSSL, uv's image, the digests and the watcher's labels | fence | step#5949: the image, docker and the watcher are asked |
| T-200, 62 tests that guard nothing | fence | step#5946: a run already answers, or no wrong result can be named |
| T-204, production's range | fence | step#3922: the app trusts Nginx's one address |
| T-204, the bundled Nginx's trusted range | fence | step#4218: it is reached on a socket, so no address is trusted |
| T-204, the bundled backend's range, written twice | fence | step#5943: one anchor holds it |
| T-205, the refusal | too high | step#1063: `tests/test_deploy/conftest.py` answers the same question its own way, and takes `CI=false` for CI |
| T-205, its tests | not a fence | they run the wrapper and look at what it did |
| T-222 | fence | step#5933: the app's URL map is made with our converter, so no route can be added before it |
| T-223 | not a fence | it asks the running app for every page, for an owner with no baseline scenario; the test beside it checks that none was left out |
| T-227, its source half | fence | step#1076: the half that runs the script reads what it printed |
| T-227, its run half | not a fence | it runs the script |
| A-66, `preflight_migrations` | not a fence | it asks early what Alembic refuses for every way in: an image that lacks the database's revision stops at its migrations, and the app starts only after they succeed |
| A-66, `repin_is_safe`, `refuse_to_repin`, `refuse_unstoppable` | not a fence | they choose the way back after a failed deploy and name it |
| A-66, `take_dump` (was `take_predeploy_dump`) | not a fence | it makes the restore point and reads back what it made |
| A-66, the cosign check | too high | step#5223: every normal command checks the signature, and a rollback takes only a version recorded as checked |
| A-66, `check_prerequisites` | gone | `667f9bc10` deleted the source-build deploy script that held it |
| A-66, the entrypoint's `SECRET_KEY` rule | fence | step#1075: the entrypoint asks `app/config.py`, where the rule is written once |
| A-66, the entrypoint's `APP_ROLE_PASSWORD` length | fence | step#1075: the script that sets the password decides its length, and the second copy goes |
| A-66, `_refuse_database_credentials` (added since the census) | not a fence | every start of the web server passes it; its list of names, written twice, is step#5947's |
| A-66, `init_database.py`'s one transaction | not a fence | it is the structure: a first boot is whole or it is nothing |
| A-66, `preflight_layout`, `image_runs_this_layout`, `refuse_layout` (added since the census) | fence | step#2719: a release's image and its host files are applied and taken back as one |
| A-215 | fence | step#5968: the database takes a definition with no schedule when its last row goes, unless a merchant's rule names it |
| A-217 | fence | step#1180 deletes it: an empty pay period is legal, so it names no wrong row |
| A-218, a definition with a schedule | fence | step#1180 deletes it: the first date can be past the last pay period, so it names no wrong row |
| A-218, a definition with no schedule | fence | step#5968, with A-215 |
| A-221 | fence | step#1180 deletes it: a large change between two stated balances is no wrong row |
| A-234 | fence | step#1180 deletes BA-06, the join's only reader |
| T-28 | not a fence | it holds the law we carry against the calendar, a fact from outside; every pull request and every release image passes it |
| T-209, the list of key inputs, its tests, and the image's stamp against the chain's head | fence | step#5969: the bake sees only the files the key hashed, so a file left out fails it |
| T-209, the rest | not a fence | it bakes or starts the image and looks at what came out |
| T-226 | fence | step#1073: the migrations are the only builder, so there is no second build to count against |
