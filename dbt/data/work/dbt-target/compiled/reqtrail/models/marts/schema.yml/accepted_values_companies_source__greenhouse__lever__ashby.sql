
    
    

with all_values as (

    select
        source as value_field,
        count(*) as n_records

    from "reqtrail"."main"."companies"
    group by source

)

select *
from all_values
where value_field not in (
    'greenhouse','lever','ashby'
)


