-- Dates and event counts cover every board the company has used.
with observed as (
    select
        b.company_slug,
        min(d.snapshot_date) as first_observed_date,
        max(d.snapshot_date) as last_observed_date,
        count(distinct d.snapshot_date) as observed_days
    from {{ ref('int_board_days') }} as d
    inner join {{ ref('int_boards') }} as b using (board_key)
    group by b.company_slug
),
posting_stats as (
    select
        company_slug,
        count(*) filter (where is_open) as open_postings,
        median(days_since_published) filter (where is_open) as median_days_since_published,
        count(*) filter (where is_open and days_since_published >= 90) as open_90_days_or_more
    from {{ ref('postings') }}
    group by company_slug
),
event_stats as (
    select
        company_slug,
        count(*) filter (where event_type = 'closed') as closures,
        count(*) filter (where event_type = 'reposted') as reposts
    from {{ ref('posting_events') }}
    group by company_slug
)
select
    b.company_slug,
    b.company_name,
    b.sector,
    b.source,
    b.board_token,
    b.is_tracked,
    b.last_run_status,
    o.first_observed_date,
    o.last_observed_date,
    coalesce(o.observed_days, 0)::int as observed_days,
    case when b.is_fresh then coalesce(p.open_postings, 0) end::int as open_postings,
    p.median_days_since_published::double as median_days_since_published,
    case when b.is_fresh then coalesce(p.open_90_days_or_more, 0) end::int as open_90_days_or_more,
    coalesce(e.closures, 0)::int as closures,
    coalesce(e.reposts, 0)::int as reposts
from {{ ref('int_boards') }} as b
left join observed as o using (company_slug)
left join posting_stats as p using (company_slug)
left join event_stats as e using (company_slug)
where b.is_company_board
