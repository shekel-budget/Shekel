-- Whether each typed bank day is the day it was written or another, by the row audit.
\set ON_ERROR_STOP on
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\echo == entered bank days on payment records, by whether today was filled in or a day was given: the row audit when the day was first written
with e as (select e.id, e.transaction_id, e.account_id, e.settled_on, coalesce(e.expense_transfer_id,e.income_transfer_id) xfer from budget.transaction_entries e join ref.settled_day_bases b on b.id=e.settled_day_basis_id where b.name='entered' and e.covers_settlement),
a as (select distinct on (l.row_id) l.row_id, (l.executed_at at time zone 'America/New_York')::date wrote, l.operation from system.audit_log l join e on e.id=l.row_id where l.table_name='transaction_entries' and l.new_data->>'settled_on'=e.settled_on::text order by l.row_id, l.executed_at)
select e.account_id, case when e.xfer is null then 'bill/pay' else 'transfer side' end kind, case when a.wrote is null then 'no audit' when a.wrote=e.settled_on then 'the day it was written' else 'another day' end day_is, count(*)
from e left join a on a.row_id=e.id group by 1,2,3 order by 1,2,3;
\echo == transfers by after_balance_id and scenario use
select count(*) transfers, count(after_balance_id) with_after_balance from budget.transfers;
select count(*) scenarios from budget.scenarios;
\echo == deleted rows holding movements
select count(*) from budget.transaction_entries e join budget.transactions t on t.id=e.transaction_id where t.is_deleted;
\echo == open plans past their paycheck still holding purchases / closed envelopes still under plan
select count(*) from budget.transaction_entries e where e.settled_on is not null and e.settled_on <= (select max(o.opened_on) from budget.account_openings o where o.account_id=e.account_id);
ROLLBACK;
