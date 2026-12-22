
  
  create view "reqtrail"."main"."stg_greenhouse__postings__dbt_tmp" as (
    with jobs as (
    select snapshot_date, source, board_token, company_slug, unnest(jobs) as job
    from "reqtrail"."raw"."board_snapshots"
    where source = 'greenhouse' and status = 'ok'
)
select
    snapshot_date,
    company_slug,
    source || ':' || board_token as board_key,
    source || ':' || board_token || ':' || (job ->> '$.id') as posting_id,
    trim(job ->> '$.title') as title,
    nullif(trim(job ->> '$.location.name'), '') as location,
    cast(null as varchar) as department,
    cast(null as varchar) as team,
    cast(null as varchar) as employment_type,
    cast(null as varchar) as workplace_type,
    job ->> '$.absolute_url' as url,
    cast(try_cast(job ->> '$.first_published' as timestamptz) at time zone 'UTC' as date) as published_date
from jobs
  );
