
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  
    
    

select
    posting_id as unique_field,
    count(*) as n_records

from "reqtrail"."main"."postings"
where posting_id is not null
group by posting_id
having count(*) > 1



  
  
      
    ) dbt_internal_test