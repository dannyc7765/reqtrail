
    

    create  table
      "reqtrail"."main"."int_board_days__dbt_tmp"
  
    
    as (
      -- The days on which a board was really observed. Only these days can open or close postings.
-- Left out: failed fetches, and the first empty answer after a non-empty one, which is more
-- often an outage than a mass closure. A second empty answer in a row is believed.
with ok_runs as (
    select
        *,
        lag(job_count) over (partition by board_key order by snapshot_date) as previous_job_count
    from "reqtrail"."main"."stg_board_runs"
    where status = 'ok'
),
observed as (
    select * from ok_runs
    where job_count > 0 or coalesce(previous_job_count, 0) = 0
)
select
    company_slug,
    board_key,
    snapshot_date,
    row_number() over (partition by company_slug order by snapshot_date) as day_no,
    lead(snapshot_date) over (partition by company_slug order by snapshot_date) as next_observed_date,
    min(snapshot_date) over (partition by board_key) as board_first_date
from observed
    );
    
  