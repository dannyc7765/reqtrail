
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

with all_values as (

    select
        repost_kind as value_field,
        count(*) as n_records

    from "reqtrail"."main"."posting_events"
    group by repost_kind

)

select *
from all_values
where value_field not in (
    'reopened','relisted','republished'
)



  
  
      
    ) dbt_internal_test