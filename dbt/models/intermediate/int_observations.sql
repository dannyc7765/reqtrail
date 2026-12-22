-- One row per posting per observed board day.
with postings as (
    select * from {{ ref('stg_greenhouse__postings') }}
    union all
    select * from {{ ref('stg_lever__postings') }}
    union all
    select * from {{ ref('stg_ashby__postings') }}
)
select
    p.* replace (b.company_slug as company_slug),
    d.day_no,
    d.next_observed_date,
    d.board_first_date,
    md5(to_json([title, location, department, team, employment_type, workplace_type])::varchar)
        as attributes_hash
from postings as p
inner join {{ ref('int_board_days') }} as d using (board_key, snapshot_date)
inner join {{ ref('int_boards') }} as b using (board_key)
qualify row_number() over (partition by posting_id, snapshot_date order by attributes_hash) = 1
