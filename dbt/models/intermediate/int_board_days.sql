-- The days on which a board was really observed. Only these days can open or close postings.
-- Left out: failed fetches, and an empty answer unless the successful answer before it was
-- empty too. A single empty answer is more often an outage than a mass closure.
with ok_runs as (
    select
        *,
        lag(job_count) over (partition by board_key order by snapshot_date) as previous_job_count
    from {{ ref('stg_board_runs') }}
    where status = 'ok'
)
select
    board_key,
    snapshot_date,
    row_number() over w as day_no,
    lead(snapshot_date) over w as next_observed_date,
    min(snapshot_date) over (partition by board_key) as board_first_date
from ok_runs
where job_count > 0 or previous_job_count = 0
window w as (partition by board_key order by snapshot_date)
