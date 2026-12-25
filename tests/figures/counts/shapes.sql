-- How many records of each shape there are: movements, paid rows, and figures kept by plans set back to unpaid.
\set ON_ERROR_STOP on
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\echo == taken
select now() at time zone 'America/New_York';
\echo == statuses
select id, name, is_settled from ref.statuses order by id;
\echo == movements by parent kind, record flag, dated, basis
select case when e.transaction_id is not null then 'row' when e.expense_transfer_id is not null then 'from side' else 'to side' end parent,
       e.covers_settlement rec, e.settled_on is not null dated, b.name basis, count(*)
from budget.transaction_entries e left join ref.settled_day_bases b on b.id=e.settled_day_basis_id
group by 1,2,3,4 order by 1,2,3,4;
\echo == row records: purchased_on = settled_on? row day = record day? basis and statement link equal?
select count(*) n, count(*) filter (where e.purchased_on=e.settled_on) same_day_pair, count(*) filter (where t.settled_on=e.settled_on) row_day_same,
       count(*) filter (where t.settled_day_basis_id=e.settled_day_basis_id) basis_same,
       count(*) filter (where t.reconciled_by_id is not distinct from e.reconciled_by_id) link_same
from budget.transaction_entries e join budget.transactions t on t.id=e.transaction_id where e.covers_settlement and e.settled_on is not null;
\echo == settled rows by what they hold
select s.name, t.is_deleted, la.is_pooled takes_purchases, count(*) n,
  count(*) filter (where exists (select 1 from budget.transaction_entries e where e.transaction_id=t.id and e.covers_settlement)) with_record,
  count(*) filter (where exists (select 1 from budget.transaction_entries e where e.transaction_id=t.id and not e.covers_settlement)) with_purchases,
  count(*) filter (where not exists (select 1 from budget.transaction_entries e where e.transaction_id=t.id)) with_nothing
from budget.transactions t join ref.statuses s on s.id=t.status_id left join budget.transaction_templates tt on tt.id=t.template_id
  left join ref.leftover_answers la on la.id=tt.leftover_answer_id
group by 1,2,3 order by 1,2,3;
\echo == kept figures: unsettled rows holding a payment record
select s.name, t.is_deleted, f.name figure_source, count(*), count(*) filter (where e.amount is distinct from t.estimated_amount) figure_not_stored_plan, count(*) filter (where t.estimated_amount is null) plan_priced_elsewhere
from budget.transaction_entries e join budget.transactions t on t.id=e.transaction_id join ref.statuses s on s.id=t.status_id
left join ref.movement_figure_sources f on f.id=e.figure_source_id
where e.covers_settlement and not s.is_settled group by 1,2,3 order by 1,2,3;
\echo == kept figures: unsettled transfers holding one
select s.name, t.is_deleted, f.name, count(*) from budget.transfers t join ref.statuses s on s.id=t.status_id
left join ref.movement_figure_sources f on f.id=t.settled_figure_source_id
where not s.is_settled and t.settled_figure is not null group by 1,2,3;
\echo == cancelled rows holding purchases
select count(*) from budget.transactions t join ref.statuses s on s.id=t.status_id join budget.transaction_entries e on e.transaction_id=t.id where s.name='Cancelled' and not e.covers_settlement;
ROLLBACK;
