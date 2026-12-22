
    

    create  table
      "reqtrail"."main"."posting_history__dbt_tmp"
  
    
    as (
      -- Type-2 history. A version is valid on valid_from <= day < valid_to.
select
    md5(posting_id || '|' || version_no) as version_id,
    posting_id,
    any_value(company_slug) as company_slug,
    version_no::int as version_no,
    any_value(spell_no)::int as spell_no,
    any_value(title) as title,
    any_value(location) as location,
    any_value(department) as department,
    any_value(team) as team,
    any_value(employment_type) as employment_type,
    any_value(workplace_type) as workplace_type,
    min(snapshot_date) as valid_from,
    -- the next observed board day after the last sighting; null while still open
    case when bool_or(next_observed_date is null) then null else max(next_observed_date) end as valid_to,
    max(snapshot_date) as last_seen_date,
    bool_or(next_observed_date is null) as is_current
from "reqtrail"."main"."int_flagged_observations"
group by posting_id, version_no
    );
    
  