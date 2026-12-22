-- A board that failed on a day must not produce any event on that day.
select e.*
from "reqtrail"."main"."posting_events" as e
left join "reqtrail"."main"."int_board_days" as d
    on e.company_slug = d.company_slug and e.event_date = d.snapshot_date
where d.snapshot_date is null