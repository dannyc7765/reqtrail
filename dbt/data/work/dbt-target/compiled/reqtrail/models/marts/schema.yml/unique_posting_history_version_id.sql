
    
    

select
    version_id as unique_field,
    count(*) as n_records

from "reqtrail"."main"."posting_history"
where version_id is not null
group by version_id
having count(*) > 1


