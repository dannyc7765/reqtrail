-- One row per posting: its latest version and how long it has been open.
with latest_observation as (
    select posting_id, company_slug, board_key, url, published_date
    from {{ ref('int_observations') }}
    qualify row_number() over (partition by posting_id order by snapshot_date desc) = 1
),
latest_version as (
    select * from {{ ref('posting_history') }}
    qualify row_number() over (partition by posting_id order by version_no desc) = 1
),
latest_spell as (
    select * from {{ ref('int_spells') }}
    qualify row_number() over (partition by posting_id order by spell_no desc) = 1
),
first_spell as (
    select posting_id, opened_date as first_seen_date, is_baseline
    from {{ ref('int_spells') }}
    where spell_no = 1
),
reposts as (
    select posting_id, count(*) as repost_count
    from {{ ref('posting_events') }}
    where event_type = 'reposted'
    group by posting_id
)
select
    o.posting_id,
    o.company_slug,
    split_part(o.board_key, ':', 1) as source,
    v.title,
    v.location,
    v.department,
    v.team,
    v.employment_type,
    v.workplace_type,
    o.url,
    case when s.closed_date is not null then false when b.is_fresh then true end as is_open,
    o.published_date as board_published_date,
    f.first_seen_date,
    f.is_baseline as open_before_tracking,
    s.opened_date as current_opened_date,
    s.last_seen_date,
    s.closed_date,
    (coalesce(s.closed_date, s.last_seen_date) - s.opened_date)::int as days_open_observed,
    case when s.closed_date is null and b.is_fresh and o.published_date is not null
        then greatest(s.last_seen_date - o.published_date, 0)::int
    end as days_since_published,
    coalesce(r.repost_count, 0)::int as repost_count
from latest_observation as o
inner join latest_version as v using (posting_id)
inner join latest_spell as s using (posting_id)
inner join first_spell as f using (posting_id)
inner join {{ ref('int_boards') }} as b on o.board_key = b.board_key
left join reposts as r using (posting_id)
