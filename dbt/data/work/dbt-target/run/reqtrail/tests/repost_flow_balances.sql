
    
    select
      count(*) as failures,
      count(*) != 0 as should_warn,
      count(*) != 0 as should_error
    from (
      
    
  -- Every "reopened" repost needs an earlier closure of the same posting, and vice versa while closed.
select posting_id
from "reqtrail"."main"."posting_events"
group by posting_id
having count(*) filter (where event_type = 'opened') <> 1
    or count(*) filter (where event_type = 'closed')
        - count(*) filter (where repost_kind = 'reopened') not in (0, 1)
  
  
      
    ) dbt_internal_test