select p.posting_id
from "reqtrail"."main"."postings" as p
left join "reqtrail"."main"."posting_history" as h on p.posting_id = h.posting_id and h.is_current
where p.is_open <> (h.posting_id is not null)