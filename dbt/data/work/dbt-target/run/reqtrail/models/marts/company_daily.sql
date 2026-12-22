
    

    create  table
      "reqtrail"."main"."company_daily__dbt_tmp"
  
    
    as (
      -- One row per company per snapshot day. Counts are null on days the board was not observed.
with events as (
    select
        company_slug,
        event_date,
        count(*) filter (where event_type = 'opened' and not is_baseline) as opened,
        count(*) filter (where event_type = 'closed') as closed,
        count(distinct posting_id) filter (where event_type = 'reposted') as reposted
    from "reqtrail"."main"."posting_events"
    group by company_slug, event_date
),
open_counts as (
    select company_slug, snapshot_date, count(*) as open_postings
    from "reqtrail"."main"."int_observations"
    group by company_slug, snapshot_date
),
runs as (
    select distinct company_slug, snapshot_date from "reqtrail"."main"."stg_board_runs"
)
select
    r.company_slug,
    r.snapshot_date,
    d.day_no is not null as is_observed,
    case when d.day_no is not null then coalesce(o.open_postings, 0) end::int as open_postings,
    case when d.day_no is not null then coalesce(e.opened, 0) end::int as opened,
    case when d.day_no is not null then coalesce(e.closed, 0) end::int as closed,
    case when d.day_no is not null then coalesce(e.reposted, 0) end::int as reposted
from runs as r
left join "reqtrail"."main"."int_board_days" as d using (company_slug, snapshot_date)
left join open_counts as o using (company_slug, snapshot_date)
left join events as e on r.company_slug = e.company_slug and r.snapshot_date = e.event_date
    );
    
  