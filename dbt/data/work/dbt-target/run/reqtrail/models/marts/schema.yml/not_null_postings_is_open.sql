
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select is_open
from "reqtrail"."main"."postings"
where is_open is null



  
  
      
    ) dbt_internal_test