
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  select *
from (
    select
        *,
        lead(valid_from) over (partition by posting_id order by version_no) as next_from
    from "reqtrail"."main"."posting_history"
)
where (valid_to is null and next_from is not null) or next_from < valid_to or valid_to <= valid_from
  
  
      
    ) dbt_internal_test