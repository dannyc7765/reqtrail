
  
  create view "reqtrail"."main"."stg_ashby__postings__dbt_tmp" as (
    with jobs as (
    select snapshot_date, source, board_token, company_slug, unnest(jobs) as job
    from "reqtrail"."raw"."board_snapshots"
    where source = 'ashby' and status = 'ok'
)
select
    snapshot_date,
    company_slug,
    source || ':' || board_token as board_key,
    source || ':' || board_token || ':' || (job ->> '$.id') as posting_id,
    trim(job ->> '$.title') as title,
    nullif(trim(job ->> '$.location'), '') as location,
    nullif(trim(job ->> '$.department'), '') as department,
    nullif(trim(job ->> '$.team'), '') as team,
    job ->> '$.employmentType' as employment_type,
    lower(job ->> '$.workplaceType') as workplace_type,
    job ->> '$.jobUrl' as url,
    cast(try_cast(job ->> '$.publishedAt' as timestamptz) at time zone 'UTC' as date) as published_date
from jobs
-- Ashby: isListed = false means "only available via direct link", so it is not on the board.
where coalesce(job ->> '$.isListed', 'true') <> 'false'
  );
