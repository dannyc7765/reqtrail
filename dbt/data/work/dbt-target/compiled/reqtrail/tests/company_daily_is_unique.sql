select company_slug, snapshot_date
from "reqtrail"."main"."company_daily"
group by all
having count(*) > 1