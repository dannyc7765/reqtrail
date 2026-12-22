
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    



select company_slug
from "reqtrail"."main"."company_daily"
where company_slug is null



  
  
      
    ) dbt_internal_test