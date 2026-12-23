-- What says when money moved on accounts no bank file was imported for, and how the two sides of a transfer are dated.
\set ON_ERROR_STOP on
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\echo == accounts: type, imports, first and last covered day, opening
select a.id, at.name type, a.is_active, count(i.id) imports, min(i.declared_start) first_day, max(i.declared_end) last_day,
  (select min(created_at at time zone 'America/New_York')::date from budget.statement_imports x where x.account_id=a.id) first_import_made,
  (select min(posted_on) from budget.bank_statement_lines l where l.account_id=a.id) first_line
from budget.accounts a join ref.account_types at on at.id=a.account_type_id left join budget.statement_imports i on i.account_id=a.id group by a.id, at.name order by a.id;
\echo == dated payment records by account, kind, basis
select e.account_id, case when e.transaction_id is not null then 'row' when e.expense_transfer_id is not null then 'from' else 'to' end parent, b.name basis, count(*), min(e.settled_on), max(e.settled_on)
from budget.transaction_entries e left join ref.settled_day_bases b on b.id=e.settled_day_basis_id where e.covers_settlement and e.settled_on is not null group by 1,2,3 order by 1,2,3;
\echo == purchases by account and basis
select e.account_id, b.name basis, count(*) from budget.transaction_entries e left join ref.settled_day_bases b on b.id=e.settled_day_basis_id where not e.covers_settlement group by 1,2 order by 1,2;
\echo == each settled transfer: from side day/basis, to side day/basis
select f.account_id fa, o.account_id ta, fb.name fbasis, ob.name tbasis, count(*) n, count(*) filter (where f.settled_on=o.settled_on) same_day,
  count(*) filter (where o.settled_on>f.settled_on) to_later, count(*) filter (where o.settled_on<f.settled_on) to_earlier, max(o.settled_on-f.settled_on) max_later, min(o.settled_on-f.settled_on) max_earlier
from budget.transaction_entries f join budget.transaction_entries o on o.income_transfer_id=f.expense_transfer_id
left join ref.settled_day_bases fb on fb.id=f.settled_day_basis_id left join ref.settled_day_bases ob on ob.id=o.settled_day_basis_id
where f.settled_on is not null group by 1,2,3,4 order by 1,2,3,4;
\echo == rows paid from an account with no import: day given against day the record was written
select e.account_id, b.name basis, e.settled_on, (e.created_at at time zone 'America/New_York')::date written, e.settled_on-(e.created_at at time zone 'America/New_York')::date diff
from budget.transaction_entries e left join ref.settled_day_bases b on b.id=e.settled_day_basis_id
where e.covers_settlement and e.settled_on is not null and e.transaction_id is not null and not exists (select 1 from budget.statement_imports i where i.account_id=e.account_id) order by 3;
\echo == entered days: given against written, all accounts
select e.account_id, case when e.settled_on=(e.created_at at time zone 'America/New_York')::date then 'same' when e.settled_on<(e.created_at at time zone 'America/New_York')::date then 'day before press' else 'after press' end rel, count(*)
from budget.transaction_entries e join ref.settled_day_bases b on b.id=e.settled_day_basis_id where b.name='entered' and e.covers_settlement group by 1,2 order by 1,2;
\echo == payment records entered or asserted, by account: how many, and how many dated inside a span an import covers
select e.account_id, count(*) n, count(*) filter (where exists (select 1 from budget.statement_imports i where i.account_id=e.account_id and e.settled_on between i.declared_start and i.declared_end)) inside_span
from budget.transaction_entries e join ref.settled_day_bases b on b.id=e.settled_day_basis_id where b.name in ('entered','asserted') and e.covers_settlement group by 1 order by 1;
\echo == groups: movements per match
select n_entries, n_lines, count(*) from (select match_id, count(transaction_entry_id) n_entries, count(bank_statement_line_id) n_lines from budget.statement_match_members group by 1) q group by 1,2 order by 1,2;
\echo == multi-movement matches: what they hold
select string_agg(distinct case when e.expense_transfer_id is not null or e.income_transfer_id is not null then 'transfer side' when not e.covers_settlement then 'purchase' when t.transaction_type_id=(select id from ref.transaction_types where name='Income') then 'income' else 'bill' end, '+') kinds, count(distinct m.match_id)
from budget.statement_match_members m join budget.transaction_entries e on e.id=m.transaction_entry_id left join budget.transactions t on t.id=e.transaction_id
where m.match_id in (select match_id from budget.statement_match_members where transaction_entry_id is not null group by 1 having count(*)>1) group by m.match_id;
\echo == purchase clears later than made
select count(*) dated, count(*) filter (where settled_on>purchased_on) later, max(settled_on-purchased_on) from budget.transaction_entries where not covers_settlement and settled_on is not null;
ROLLBACK;
