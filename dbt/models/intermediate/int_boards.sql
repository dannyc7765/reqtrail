-- One row per board, with the company it belongs to now. Every tracked board leaves a snapshot
-- each day, even a failed one, so a board without a snapshot on the latest day was dropped.
with latest_run as (
    select * from {{ ref('stg_board_runs') }}
    qualify row_number() over (partition by board_key order by snapshot_date desc) = 1
),
observed as (
    select
        board_key,
        max(snapshot_date) as last_observed_date
    from {{ ref('int_board_days') }}
    group by board_key
),
latest as (
    select max(snapshot_date) as latest_date from {{ ref('stg_board_runs') }}
),
boards as (
    select
        r.board_key,
        r.company_slug,
        r.company_name,
        r.sector,
        r.source,
        r.board_token,
        r.status as last_run_status,
        r.snapshot_date = l.latest_date as has_latest_run,
        coalesce(o.last_observed_date >= l.latest_date - {{ var('stale_after_days') }}, false)
            as has_recent_observation,
        -- a company that moved to another job board keeps only the newest one
        row_number() over (
            partition by r.company_slug order by r.snapshot_date desc, r.fetched_at desc, r.board_key
        ) = 1 as is_company_board
    from latest_run as r
    cross join latest as l
    left join observed as o using (board_key)
)
select
    *,
    is_company_board and has_latest_run as is_tracked,
    is_company_board and has_latest_run and has_recent_observation as is_fresh
from boards
