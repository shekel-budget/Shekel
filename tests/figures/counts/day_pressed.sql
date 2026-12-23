-- Whether each typed bank day is the day the row was first marked paid, by the row audit.
\set ON_ERROR_STOP on
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\echo == audit reaches back to
select min(executed_at at time zone 'America/New_York')::date from system.audit_log;
\echo == entered payment records: day held against the day the ROW (or transfer) was first settled in the audit
with st as (select id from ref.statuses where is_settled),
e as (select e.id, e.account_id, e.settled_on, e.transaction_id tid, coalesce(e.expense_transfer_id,e.income_transfer_id) xid from budget.transaction_entries e join ref.settled_day_bases b on b.id=e.settled_day_basis_id where b.name='entered' and e.covers_settlement),
p as (select e.id, min((l.executed_at at time zone 'America/New_York')::date) pressed from e join system.audit_log l on (l.table_name='transactions' and l.row_id=e.tid or l.table_name='transfers' and l.row_id=e.xid)
  where (l.new_data->>'status_id')::int in (select id from st) and (l.old_data is null or (l.old_data->>'status_id')::int not in (select id from st)) group by 1)
select e.account_id, case when e.tid is null then 'transfer side' else 'bill/pay' end kind, case when p.pressed is null then 'press not in audit' when p.pressed=e.settled_on then 'same as press day' when e.settled_on<p.pressed then 'earlier than press' else 'later than press' end rel, count(*), min(e.settled_on), max(e.settled_on), min(p.pressed), max(p.pressed)
from e left join p on p.id=e.id group by 1,2,3 order by 1,2,3;
ROLLBACK;
