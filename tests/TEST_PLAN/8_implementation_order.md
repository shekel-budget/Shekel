# Shekel Budget App -- Comprehensive Test Plan: Implementation Order

Section 8 of the test plan, whose contents, standards, coverage snapshot,
priority matrix and legend are [`tests/TEST_PLAN.md`](../TEST_PLAN.md).

## 8. Implementation Order

Tests should be written in this order to maximize coverage of high-risk areas first:

1. **P0 services** -- ~~paycheck_calculator~~ ✅, ~~recurrence engine~~ ✅, ~~balance_calculator~~
   ✅, ~~transfer_recurrence~~ ✅
2. **P0 models** -- ~~transaction/transfer effective_amount full coverage~~ ✅
3. **P1 schemas** -- ~~all Marshmallow schemas in isolation~~ ✅
4. **P1 routes** -- ~~salary~~ ✅, ~~accounts~~ ✅, ~~transfers~~ ✅, ~~savings~~ ✅ (happy + IDOR)
5. **P1 services** -- ~~pay_period_service~~ ✅, ~~savings_goal_service~~ ✅
6. **P1 integration** -- ~~end-to-end workflows~~ ✅
7. **P2 routes** -- ~~templates~~ ✅, ~~categories~~ ✅, ~~pay_periods~~ ✅, ~~settings~~ ✅, ~~grid
   gaps~~ ✅
8. **P2 services** -- ~~auth_service~~ ✅, ~~carry_forward~~ ✅, ~~credit_workflow gaps~~ ✅
9. **P2 idempotency** -- ~~double-submit tests~~ ✅
10. **P3 models + routes** -- ~~computed properties~~ ✅, ~~rate limiting~~ ✅
