
  
  create view "reqtrail"."main"."stg_board_runs__dbt_tmp" as (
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
from "reqtrail"."raw"."board_snapshots"
  );
