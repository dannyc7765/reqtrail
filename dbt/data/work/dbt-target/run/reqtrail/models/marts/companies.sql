
    

    create  table
      "reqtrail"."main"."companies__dbt_tmp"
  
    
    as (
      with latest_run as (
    select * from "reqtrail"."main"."stg_board_runs"
    qualify row_number() over (
        partition by company_slug order by snapshot_date desc, fetched_at desc
    ) = 1
),
observed as (
    select
        company_slug,
        min(snapshot_date) as first_observed_date,
        max(snapshot_date) as last_observed_date,
        count(*) as observed_days
    from "reqtrail"."main"."int_board_days"
    group by company_slug
),
posting_stats as (
    select
        company_slug,
        count(*) filter (where is_open) as open_postings,
        median(days_since_published) filter (where is_open) as median_days_since_published,
        count(*) filter (where is_open and days_since_published >= 90) as open_90_days_or_more
    from "reqtrail"."main"."postings"
    group by company_slug
),
event_stats as (
    select
        company_slug,
        count(*) filter (where event_type = 'closed') as closures,
        count(*) filter (where event_type = 'reposted') as reposts
    from "reqtrail"."main"."posting_events"
    group by company_slug
)
select
    r.company_slug,
    r.company_name,
    r.sector,
    r.source,
    r.board_token,
    r.status as last_run_status,
    o.first_observed_date,
    o.last_observed_date,
    coalesce(o.observed_days, 0)::int as observed_days,
    coalesce(p.open_postings, 0)::int as open_postings,
    p.median_days_since_published::double as median_days_since_published,
    coalesce(p.open_90_days_or_more, 0)::int as open_90_days_or_more,
    coalesce(e.closures, 0)::int as closures,
    coalesce(e.reposts, 0)::int as reposts
from latest_run as r
left join observed as o using (company_slug)
left join posting_stats as p using (company_slug)
left join event_stats as e using (company_slug)
    );
    
  