-- A board that failed on a day must not produce any event on that day.
select e.*
from {{ ref('posting_events') }} as e
left join {{ ref('int_board_days') }} as d
    on starts_with(e.posting_id, d.board_key || ':') and e.event_date = d.snapshot_date
where d.snapshot_date is null
