
    

    create  table
      "reqtrail"."main"."int_flagged_observations__dbt_tmp"
  
    
    as (
      -- Marks where a new open spell starts (the posting was absent on the previous observed day)
-- and where a new version starts (a new spell, or a tracked attribute changed).
with previous as (
    select
        *,
        lag(day_no) over w as previous_day_no,
        lag(attributes_hash) over w as previous_hash,
        lag(published_date) over w as previous_published_date
    from "reqtrail"."main"."int_observations"
    window w as (partition by posting_id order by snapshot_date)
),
flagged as (
    select
        *,
        previous_day_no is null or day_no <> previous_day_no + 1 as starts_spell
    from previous
)
select
    *,
    starts_spell or attributes_hash <> previous_hash as starts_version,
    sum(starts_spell::int) over w as spell_no,
    sum((starts_spell or attributes_hash <> previous_hash)::int) over w as version_no
from flagged
window w as (partition by posting_id order by snapshot_date rows unbounded preceding)
    );
    
  