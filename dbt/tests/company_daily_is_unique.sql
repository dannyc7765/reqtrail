select company_slug, snapshot_date
from {{ ref('company_daily') }}
group by all
having count(*) > 1
