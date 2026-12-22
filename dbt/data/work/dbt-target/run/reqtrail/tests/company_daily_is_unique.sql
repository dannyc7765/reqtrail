
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  select company_slug, snapshot_date
from "reqtrail"."main"."company_daily"
group by all
having count(*) > 1
  
  
      
    ) dbt_internal_test