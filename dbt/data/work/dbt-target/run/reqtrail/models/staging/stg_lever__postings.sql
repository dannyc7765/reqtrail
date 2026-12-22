
  
  create view "reqtrail"."main"."stg_lever__postings__dbt_tmp" as (
    with jobs as (
    select snapshot_date, source, board_token, company_slug, unnest(jobs) as job
    from "reqtrail"."raw"."board_snapshots"
    where source = 'lever' and status = 'ok'
)
select
    snapshot_date,
    company_slug,
    source || ':' || board_token as board_key,
    source || ':' || board_token || ':' || (job ->> '$.id') as posting_id,
    trim(job ->> '$.text') as title,
    nullif(trim(job ->> '$.categories.location'), '') as location,
    nullif(trim(job ->> '$.categories.department'), '') as department,
    nullif(trim(job ->> '$.categories.team'), '') as team,
    nullif(trim(job ->> '$.categories.commitment'), '') as employment_type,
    nullif(lower(job ->> '$.workplaceType'), 'unspecified') as workplace_type,
    job ->> '$.hostedUrl' as url,
    cast(make_timestamp(try_cast(job ->> '$.createdAt' as bigint) * 1000) as date) as published_date
from jobs
  );
