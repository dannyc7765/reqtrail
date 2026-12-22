
    

    create  table
      "reqtrail"."main"."int_relisted__dbt_tmp"
  
    
    as (
      -- Pairs a new posting ID with the closed posting it replaces. See docs/definitions.md.
with openings as (
    select
        *,
        row_number() over (
            partition by board_key, first_title_key, first_location_key, opened_date
            order by posting_id
        ) as n
    from "reqtrail"."main"."int_spells"
    where spell_no = 1 and not is_baseline
),
closures as (
    select
        *,
        row_number() over (
            partition by board_key, last_title_key, last_location_key, closed_date
            order by posting_id
        ) as n
    from "reqtrail"."main"."int_spells"
    where closed_date is not null
),
pairs as (
    select
        o.posting_id,
        o.opened_date,
        c.posting_id as previous_posting_id,
        c.spell_no as previous_spell_no,
        c.closed_date as previous_closed_date
    from openings as o
    inner join closures as c
        on o.board_key = c.board_key
        and o.first_title_key = c.last_title_key
        and o.first_location_key = c.last_location_key
        and o.n = c.n
        and o.posting_id <> c.posting_id
        and o.opened_date >= c.closed_date
        and o.opened_date - c.closed_date <= 90
        -- a closure that ended because the same ID came back is not replaced by another ID
        and (c.reopened_date is null or c.reopened_date > o.opened_date)
),
ranked as (
    select
        *,
        row_number() over (
            partition by posting_id
            order by previous_closed_date desc, previous_posting_id, previous_spell_no desc
        ) as closure_rank,
        row_number() over (
            partition by previous_posting_id, previous_spell_no
            order by opened_date, posting_id
        ) as opening_rank
    from pairs
)
select posting_id, opened_date, previous_posting_id, previous_closed_date
from ranked
where closure_rank = 1 and opening_rank = 1
    );
    
  