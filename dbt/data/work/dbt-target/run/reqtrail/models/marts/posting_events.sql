
    

    create  table
      "reqtrail"."main"."posting_events__dbt_tmp"
  
    
    as (
      with opened as (
    select
        posting_id, company_slug, opened_date as event_date, 'opened' as event_type,
        cast(null as varchar) as repost_kind,
        cast(null as varchar) as previous_posting_id,
        cast(null as varchar[]) as changed_fields,
        is_baseline
    from "reqtrail"."main"."int_spells"
    where spell_no = 1
),
closed as (
    select
        posting_id, company_slug, closed_date, 'closed',
        null, null, null, false
    from "reqtrail"."main"."int_spells"
    where closed_date is not null
),
reopened as (
    select
        posting_id, company_slug, opened_date, 'reposted',
        'reopened', posting_id, null, false
    from "reqtrail"."main"."int_spells"
    where spell_no > 1
),
relisted as (
    select
        r.posting_id, s.company_slug, r.opened_date, 'reposted',
        'relisted', r.previous_posting_id, null, false
    from "reqtrail"."main"."int_relisted" as r
    inner join "reqtrail"."main"."int_spells" as s on r.posting_id = s.posting_id and s.spell_no = 1
),
-- Only Ashby documents its date as "last published", so only Ashby can show this.
republished as (
    select
        posting_id, company_slug, snapshot_date, 'reposted',
        'republished', posting_id, null, false
    from "reqtrail"."main"."int_flagged_observations"
    where not starts_spell
        and starts_with(board_key, 'ashby:')
        and published_date > previous_published_date
),
versions as (
    select
        *,
        lag(spell_no) over w as p_spell_no,
        lag(title) over w as p_title,
        lag(location) over w as p_location,
        lag(department) over w as p_department,
        lag(team) over w as p_team,
        lag(employment_type) over w as p_employment_type,
        lag(workplace_type) over w as p_workplace_type
    from "reqtrail"."main"."posting_history"
    window w as (partition by posting_id order by version_no)
),
changed as (
    select
        posting_id, company_slug, valid_from, 'changed',
        null, null,
        list_filter([
            case when title is distinct from p_title then 'title' end,
            case when location is distinct from p_location then 'location' end,
            case when department is distinct from p_department then 'department' end,
            case when team is distinct from p_team then 'team' end,
            case when employment_type is distinct from p_employment_type then 'employment_type' end,
            case when workplace_type is distinct from p_workplace_type then 'workplace_type' end
        ], lambda x: x is not null),
        false
    from versions
    where p_spell_no = spell_no
),
events as (
    select * from opened
    union all select * from closed
    union all select * from reopened
    union all select * from relisted
    union all select * from republished
    union all select * from changed
)
select
    md5(concat_ws('|', posting_id, event_type, coalesce(repost_kind, ''), event_date)) as event_id,
    *
from events
    );
    
  