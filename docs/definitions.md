# Definitions

## Observed day

A company is *observed* on a day when its board answered with a valid job list. Two cases do not count:

- The request failed, or the answer was not a valid job list.
- The board answered with zero jobs, and its previous successful answer was not empty too. A single empty answer is more often an outage than a mass closure. The second one in a row counts, and the postings close.

Days are followed per board. If a company moves to another board, its old postings are neither closed nor open: `is_open` is null. The same happens when a company is no longer tracked, and after 7 days without an observed day.

Only observed days can open, change, repost or close a posting. If a board fails on Tuesday, nothing happens to its postings on Tuesday, and Wednesday is compared with Monday.

## Events

| Event | Exact rule | Date |
|---|---|---|
| `opened` | A posting ID is seen for the first time. `is_baseline` is true when that is the first observed day of the board, because the posting may have been open long before. | First day seen |
| `changed` | The title, location, department, team, employment type or workplace type differs from the previous observed day. `changed_fields` lists which. | First day with the new values |
| `closed` | A posting that was present on the previous observed day is absent. | First observed day without it |
| `reposted` | One of the three cases below. | See below |

## Reposted

A `reposted` event is written in exactly these cases. `repost_kind` says which.

1. **`reopened`**: a posting ID that was closed is present again. Date: the day it came back.
2. **`relisted`**: a new posting ID opens on the same board and replaces a closed one. All of these must hold:
   - The opening is not on the board's first observed day.
   - The normalized title and normalized location are equal. Normalized means lower case, with every run of characters other than letters, digits, `+` and `#` turned into one space. The new posting's first version is compared with the closed posting's last version.
   - The closed posting closed on the same day or up to 90 days before the new one opened.
   - The closed posting had not come back under its own ID by then.
   - Each closure is used once. Same-day closures, and same-day openings, with the same title and location are numbered in ID order and only equal numbers are paired. An opening then takes the most recent closure left to it, and a closure goes to the earliest opening. Both must choose each other.

   The new ID also gets an `opened` event. `previous_posting_id` names the posting it replaced.
3. **`republished`**: an Ashby posting stays open, but its "last published" date moves to a later day. Greenhouse and Lever do not document a date with that meaning, so they never produce this kind.

A new posting that appears while an identical one is still open is not a repost. It may be a second vacancy.

The pairing rule prefers to miss a repost over inventing one.

## Days open

- `days_open_observed` counts from the day Reqtrail first saw the current open period to its closure, or to the last observed day. It never uses dates from the board.
- `days_since_published` counts from the date the board reports to the last observed day. The boards mean different things by that date:
  - Greenhouse `first_published`: when the posting was first published. The field is in the responses, but the list endpoint's documentation does not describe it.
  - Lever `createdAt`: when the posting was created. The field is in the responses but not in the documentation.
  - Ashby `publishedAt`: when the posting was *last* published. The real age can be higher.
