-- Whether a matched movement's day and amount are the bank line's own, and what stands on a day with no match.
\set ON_ERROR_STOP on
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\echo == bank lines: is a transaction day stated, and does it differ from the posting day
with d as (select l.id, l.account_id, l.posted_on, max(s.transaction_on) t, count(distinct s.transaction_on) nt from budget.bank_statement_lines l left join budget.statement_line_sightings s on s.line_id=l.id group by 1,2,3)
select account_id, count(*) n, count(*) filter (where t is null) no_txn_day, count(*) filter (where t>posted_on) txn_after_post, count(*) filter (where t<posted_on) txn_before_post, count(*) filter (where nt>1) sightings_disagree from d group by 1 order by 1;
\echo == matched movements: is the stored bank day a copy of the line's posted day? the amount of the line's?
with line as (select m.match_id, max(l.posted_on) d, sum(l.amount) amt, count(*) n from budget.statement_match_members m join budget.bank_statement_lines l on l.id=m.bank_statement_line_id group by 1)
select b.name basis, case when e.transaction_id is null then 'transfer side' when e.covers_settlement then 'bill/pay' else 'purchase' end kind, count(*) n,
 count(*) filter (where e.settled_on=line.d) day_is_line_day, count(*) filter (where e.settled_on is null) undated
from budget.statement_match_members m join budget.transaction_entries e on e.id=m.transaction_entry_id join line on line.match_id=m.match_id left join ref.settled_day_bases b on b.id=e.settled_day_basis_id group by 1,2 order by 1,2;
\echo == observed movements with no match
select e.account_id, case when e.transaction_id is null then 'transfer side' when e.covers_settlement then 'bill/pay' else 'purchase' end kind, count(*) from budget.transaction_entries e join ref.settled_day_bases b on b.id=e.settled_day_basis_id
where b.name='observed' and not exists (select 1 from budget.statement_match_members m where m.transaction_entry_id=e.id) group by 1,2 order by 1,2;
\echo == does each match's line total equal its movements' total (size only)
with s as (select m.match_id, sum(l.amount) lines, sum(abs(coalesce(e.amount, x.settled_figure)) * case when e.id is null then 0 else 1 end) mv
 from budget.statement_match_members m left join budget.bank_statement_lines l on l.id=m.bank_statement_line_id left join budget.transaction_entries e on e.id=m.transaction_entry_id
 left join budget.transfers x on x.id=coalesce(e.expense_transfer_id,e.income_transfer_id) group by 1)
select count(*) n, count(*) filter (where abs(lines)=mv) agree from s;
\echo == statement link beside a matched day
select b.name basis, count(*) n, count(*) filter (where e.reconciled_by_id is not null) linked, count(*) filter (where exists (select 1 from budget.statement_match_members m where m.transaction_entry_id=e.id)) matched
from budget.transaction_entries e left join ref.settled_day_bases b on b.id=e.settled_day_basis_id group by 1 order by 1;
\echo == undated records whose bank line is still claimed
select count(*) from budget.transaction_entries e join budget.statement_match_members m on m.transaction_entry_id=e.id where e.settled_on is null;
\echo == matched purchase groups across different purchase days
select count(*) from (select m.match_id from budget.statement_match_members m join budget.transaction_entries e on e.id=m.transaction_entry_id where not e.covers_settlement group by 1 having count(distinct e.purchased_on)>1) q;
\echo == audit log: can a lost paid day be recovered
select count(*) from (select (old_data->>'settled_on') was, (new_data->>'settled_on') became from system.audit_log where table_name='transactions' and operation='UPDATE') q where was is not null and became is not null and was<>became;
ROLLBACK;
