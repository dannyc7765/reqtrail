-- One row per uninterrupted open period of a posting.
with spells as (
    select
        posting_id,
        company_slug,
        spell_no,
        min(valid_from) as opened_date,
        max(last_seen_date) as last_seen_date,
        case when bool_or(is_current) then null else max(valid_to) end as closed_date,
        {{ normalize('arg_min(title, version_no)') }} as first_title_key,
        {{ normalize("arg_min(coalesce(location, ''), version_no)") }} as first_location_key,
        {{ normalize('arg_max(title, version_no)') }} as last_title_key,
        {{ normalize("arg_max(coalesce(location, ''), version_no)") }} as last_location_key
    from {{ ref('posting_history') }}
    group by posting_id, company_slug, spell_no
),
boards as (
    select distinct posting_id, board_key, board_first_date from {{ ref('int_observations') }}
)
select
    s.*,
    b.board_key,
    s.spell_no = 1 and s.opened_date = b.board_first_date as is_baseline,
    lead(s.opened_date) over (partition by s.posting_id order by s.spell_no) as reopened_date
from spells as s
inner join boards as b using (posting_id)
