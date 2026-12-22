
    
    

with all_values as (

    select
        event_type as value_field,
        count(*) as n_records

    from "reqtrail"."main"."posting_events"
    group by event_type

)

select *
from all_values
where value_field not in (
    'opened','changed','reposted','closed'
)


