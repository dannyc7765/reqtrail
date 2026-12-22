-- One row per company per snapshot day. Counts are null on days the board was not observed.
with events as (
    select
        split_part(posting_id, ':', 1) || ':' || split_part(posting_id, ':', 2) as board_key,
        event_date as snapshot_date,
        count(*) filter (where event_type = 'opened' and not is_baseline) as opened,
        count(*) filter (where event_type = 'closed') as closed,
        count(distinct posting_id) filter (where event_type = 'reposted') as reposted
    from {{ ref('posting_events') }}
    group by all
),
open_counts as (
    select board_key, snapshot_date, count(*) as open_postings
    from {{ ref('int_observations') }}
    group by all
),
-- a company that changed boards during a day has two runs; the later one counts
runs as (
    select b.company_slug, r.snapshot_date, r.board_key
    from {{ ref('stg_board_runs') }} as r
    inner join {{ ref('int_boards') }} as b using (board_key)
    qualify row_number() over (
        partition by b.company_slug, r.snapshot_date order by r.fetched_at desc, r.board_key
    ) = 1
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
left join {{ ref('int_board_days') }} as d using (board_key, snapshot_date)
left join open_counts as o using (board_key, snapshot_date)
left join events as e using (board_key, snapshot_date)
