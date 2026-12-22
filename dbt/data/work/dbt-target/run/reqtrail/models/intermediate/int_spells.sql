
    

    create  table
      "reqtrail"."main"."int_spells__dbt_tmp"
  
    
    as (
      -- One row per uninterrupted open period of a posting.
with spells as (
    select
        posting_id,
        company_slug,
        spell_no,
        min(valid_from) as opened_date,
        max(last_seen_date) as last_seen_date,
        case when bool_or(is_current) then null else max(valid_to) end as closed_date,
        trim(regexp_replace(lower(coalesce(arg_min(title, version_no), '')), '[^\pL\pN+#]+', ' ', 'g')) as first_title_key,
        trim(regexp_replace(lower(coalesce(arg_min(coalesce(location, ''), version_no), '')), '[^\pL\pN+#]+', ' ', 'g')) as first_location_key,
        trim(regexp_replace(lower(coalesce(arg_max(title, version_no), '')), '[^\pL\pN+#]+', ' ', 'g')) as last_title_key,
        trim(regexp_replace(lower(coalesce(arg_max(coalesce(location, ''), version_no), '')), '[^\pL\pN+#]+', ' ', 'g')) as last_location_key
    from "reqtrail"."main"."posting_history"
    group by posting_id, company_slug, spell_no
),
boards as (
    select distinct posting_id, board_key, board_first_date from "reqtrail"."main"."int_observations"
)
select
    s.*,
    b.board_key,
    s.spell_no = 1 and s.opened_date = b.board_first_date as is_baseline,
    lead(s.opened_date) over (partition by s.posting_id order by s.spell_no) as reopened_date
from spells as s
inner join boards as b using (posting_id)
    );
    
  