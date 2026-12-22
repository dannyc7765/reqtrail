select p.posting_id
from {{ ref('postings') }} as p
left join {{ ref('posting_history') }} as h on p.posting_id = h.posting_id and h.is_current
where p.is_open is not null and p.is_open <> (h.posting_id is not null)
