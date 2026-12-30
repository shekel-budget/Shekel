-- How many records of each shape there are: what happened, the accounts it moved through, the plans it was for and the bank lines that explain it.
\set ON_ERROR_STOP on
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\echo == taken
select now() at time zone 'America/New_York';
\echo == statuses
select id, name, is_settled from ref.statuses order by id;
\echo == what happened, by kind and by what says when
select case when e.transfer_id is not null then 'transfer' when bool_or(s.is_settled and t.closed_on is null) then 'payment' else 'purchase' end kind,
       e.occurred_on is not null day_said, count(distinct h.id) shares, count(*)
from budget.financial_events e join budget.financial_event_shares h on h.event_id=e.id
left join budget.transactions t on t.id=h.transaction_id left join ref.statuses s on s.id=t.status_id
group by e.id, e.transfer_id, e.occurred_on order by 1,2,3;
\echo == sides by end and by what says when the bank took it
select side_end, match_id is not null matched, stated_bank_day is not null stated, in_balance_id is not null ticked, after_balance_id is not null after_one, count(*)
from budget.financial_event_sides group by 1,2,3,4,5 order by 1,2,3,4,5;
\echo == shares by who says the amount
select transaction_id is null of_a_transfer, amount is null only_its_line_says, count(*), count(*) filter (where amount<0) refunds
from budget.financial_event_shares group by 1,2 order by 1,2;
\echo == how much of what happened one line explains
select n_sides, count(*) lines from (select match_id, count(*) n_sides from budget.financial_event_sides where match_id is not null group by 1) q group by 1 order by 1;
\echo == settled plans by what they hold
select s.name, t.is_deleted, t.closed_on is not null closed_on_purchases, count(*) n, count(*) filter (where h.n is null) with_nothing, count(*) filter (where h.n>1) with_several
from budget.transactions t join ref.statuses s on s.id=t.status_id and s.is_settled
left join (select transaction_id, count(*) n from budget.financial_event_shares group by 1) h on h.transaction_id=t.id
group by 1,2,3 order by 1,2,3;
\echo == unsettled plans holding purchases
select s.name, count(distinct t.id) plans, count(*) purchases from budget.transactions t join ref.statuses s on s.id=t.status_id and not s.is_settled
join budget.financial_event_shares h on h.transaction_id=t.id group by 1 order by 1;
\echo == transfers and scenarios
select count(*) transfers, count(after_balance_id) unpaid_after_a_balance from budget.transfers;
select count(*) scenarios from budget.scenarios;
ROLLBACK;
