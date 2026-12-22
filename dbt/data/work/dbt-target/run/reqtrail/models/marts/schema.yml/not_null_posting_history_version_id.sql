
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select version_id
from "reqtrail"."main"."posting_history"
where version_id is null



  
  
      
    ) dbt_internal_test