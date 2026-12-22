
    

    create  table
      "reqtrail"."main"."int_observations__dbt_tmp"
  
    
    as (
      -- One row per posting per observed board day.
with postings as (
    select * from "reqtrail"."main"."stg_greenhouse__postings"
    union all
    select * from "reqtrail"."main"."stg_lever__postings"
    union all
    select * from "reqtrail"."main"."stg_ashby__postings"
)
select
    p.*,
    d.day_no,
    d.next_observed_date,
    d.board_first_date,
    md5(to_json([title, location, department, team, employment_type, workplace_type])::varchar)
        as attributes_hash
from postings as p
inner join "reqtrail"."main"."int_board_days" as d using (board_key, snapshot_date)
qualify row_number() over (partition by posting_id, snapshot_date order by attributes_hash) = 1
    );
    
  