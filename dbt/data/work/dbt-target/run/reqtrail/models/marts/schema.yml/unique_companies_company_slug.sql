
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

select
    company_slug as unique_field,
    count(*) as n_records

from "reqtrail"."main"."companies"
where company_slug is not null
group by company_slug
having count(*) > 1



  
  
      
    ) dbt_internal_test