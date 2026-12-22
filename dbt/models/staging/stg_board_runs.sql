select
    snapshot_date,
    fetched_at,
    source,
    board_token,
    source || ':' || board_token as board_key,
    company_slug,
    company_name,
    sector,
    status,
    http_status,
    error,
    job_count
from {{ source('raw', 'board_snapshots') }}
