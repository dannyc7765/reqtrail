# Reqtrail

**Job boards show what is open today. Reqtrail keeps the history: how long postings stay open, which ones are reposted, and when they close.**

[![CI](https://github.com/dannyc7765/reqtrail/actions/workflows/ci.yml/badge.svg)](https://github.com/dannyc7765/reqtrail/actions/workflows/ci.yml)

![The company list, with open postings and median days since published](docs/screenshot.png)

Reqtrail snapshots the public job boards of 200 US tech, finance and health companies once a day. It publishes the history as a website, an API and Parquet files.

**Live at https://dwkweogb3sy3v.cloudfront.net** ([API docs](https://dwkweogb3sy3v.cloudfront.net/api/docs))

**Collection started on 2026-12-22** with one snapshot: 200 of 200 boards answered, with 20,846 postings (12,803 from Greenhouse, 4,762 from Ashby, 3,281 from Lever). A snapshot is scheduled every day at 10:00 UTC. No trend is published until 30 days of snapshots exist.

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and nothing else. No AWS account.

```sh
git clone https://github.com/dannyc7765/reqtrail && cd reqtrail
uv run reqtrail up
```

This takes today's snapshot, builds everything and serves the site and API at http://127.0.0.1:8000. The first snapshot took 55 seconds. Run it again on another day to add to the history in `data/`.

| Command | What it does |
|---|---|
| `uv run reqtrail ingest` | Snapshot every board. A second run on the same day only retries failures. |
| `uv run reqtrail transform` | Rebuild the marts and the site from all snapshots. |
| `uv run reqtrail serve` | Serve the site and API. |
| `uv run pytest -n auto` | Run the tests, including three synthetic days end to end. |

## How it works

```mermaid
flowchart LR
  boards["Greenhouse, Lever, Ashby<br>public job board APIs"] --> ingest["Ingest Lambda<br>async Python"]
  schedule["EventBridge<br>daily"] --> ingest
  ingest --> raw[("S3 raw<br>gzipped JSON by date and source")]
  ingest -- on success --> transform["Transform Lambda<br>dbt and DuckDB"]
  raw --> transform
  transform --> public[("S3 public<br>Parquet and static site")]
  public --> cdn["CloudFront"]
  public --> api["API Lambda<br>FastAPI"]
  api --> cdn
  ingest -. failure .-> alarm["Email alarm"]
  transform -. failure .-> alarm
```

- A board that fails is recorded as failed. It never counts as closures.
- Nothing is published unless every dbt test passes.
- "Reposted" has an exact meaning. See [docs/definitions.md](docs/definitions.md).
- Design choices are in [DECISIONS.md](DECISIONS.md).

## API

| Endpoint | Returns |
|---|---|
| `GET /companies` | Companies. Filter with `q`, `sector`, `source`; page with `limit`, `offset`. |
| `GET /companies/{slug}` | One company, its open postings and its latest 100 events. |
| `GET /postings/{id}/history` | Every version and event of one posting. IDs look like `greenhouse:stripe:8332467`. |

`GET /companies` lists tracked companies. Interactive docs are at `/api/docs`. Responses are cached for up to an hour. The limit is 60 requests a minute per address.

## Data dictionary

Files are at `/data/<name>.parquet`. `/data/manifest.json` has the build time, row counts, checksums and a versioned path for each file. The versioned files never change, so use them if you verify checksums. Dates are UTC.

### companies

| Column | Meaning |
|---|---|
| `company_slug`, `company_name`, `sector` | The company. `sector` is tech, finance or health. |
| `source`, `board_token` | The job board and the company's name on it. |
| `is_tracked` | False once a company is no longer in the list. The site and `GET /companies` leave it out. |
| `last_run_status` | `ok` or `failed` for the latest snapshot. |
| `first_observed_date`, `last_observed_date`, `observed_days` | When the board was read successfully. |
| `open_postings` | Open on the last observed day. Null after 7 days without a successful read. |
| `median_days_since_published` | Median over open postings, from the board's own dates. |
| `open_90_days_or_more` | Open postings published at least 90 days ago. |
| `closures`, `reposts` | Events seen since tracking began. |

### postings

One row per posting ID, with its latest values.

| Column | Meaning |
|---|---|
| `posting_id` | `source:board_token:id`, using the board's own ID. |
| `company_slug`, `source` | The company and job board. |
| `title`, `location`, `department`, `team`, `employment_type`, `workplace_type` | As the board shows them. Greenhouse gives only title and location. |
| `url` | Link to the posting. |
| `is_open` | Present on the last observed day. Null when nobody knows: the board has not been read for 7 days, the company left it, or the company is no longer tracked. |
| `board_published_date` | The date the board reports. [It means something different on each board.](docs/definitions.md#days-open) |
| `first_seen_date` | First day in a snapshot. |
| `open_before_tracking` | Already open on the board's first observed day. |
| `current_opened_date` | Start of the current or last open period. |
| `last_seen_date`, `closed_date` | Last day present, and first observed day absent. |
| `days_open_observed` | Length of the current or last open period, as seen by Reqtrail. |
| `days_since_published` | For open postings, days since `board_published_date`. |
| `repost_count` | Number of `reposted` events. |

### posting_history

Type-2 history: one row per version, valid on `valid_from <= day < valid_to`.

| Column | Meaning |
|---|---|
| `version_id`, `posting_id`, `company_slug` | Keys. |
| `version_no`, `spell_no` | Version number, and number of the open period it belongs to. |
| `title`, `location`, `department`, `team`, `employment_type`, `workplace_type` | Values in this version. |
| `valid_from`, `valid_to` | `valid_to` is null while the version is current. |
| `last_seen_date` | Last day this version was seen. |
| `is_current` | The posting had this version on the last observed day. |

### posting_events

| Column | Meaning |
|---|---|
| `event_id`, `posting_id`, `company_slug` | Keys. |
| `event_date`, `event_type` | `opened`, `changed`, `reposted` or `closed`. |
| `repost_kind` | `reopened`, `relisted` or `republished`. |
| `previous_posting_id` | For reposts, the posting that was reposted. |
| `changed_fields` | For changes, the fields that changed. |
| `is_baseline` | The posting was already open when tracking began. Leave these out when you count new postings. |

### company_daily

Published once 30 days of snapshots exist. One row per company per day.

| Column | Meaning |
|---|---|
| `company_slug`, `snapshot_date` | Keys. |
| `is_observed` | False when the board could not be read. The counts are then null. |
| `open_postings`, `opened`, `closed`, `reposted` | Counts for the day. `opened` leaves out the baseline. |

## Limits

- The past before 2026-12-22 is unknown. A posting that was reposted earlier looks like any other.
- One snapshot a day. A posting that opens and closes between two snapshots is never seen.
- A posting that leaves the board is "closed". Reqtrail cannot know whether someone was hired.
- A repost with a reworded title or another location is counted as a new posting.
- If a company moves to another job board, its old postings become "unknown" and the new board starts with its own baseline. Reposts are not matched across boards.
- Three job boards, 200 companies, chosen by hand. This is not a sample of the US job market.
- The daily rebuild reads every snapshot. On a desktop PC, 30 simulated days took 30 seconds with the Lambda's memory and thread settings. The Lambda limit is 15 minutes, so loading will have to become incremental as history grows. The failure alarm will say so.
- The per-address rate limit is kept in each Lambda instance's memory, so it is approximate. API Gateway caps the total at 10 requests a second.

**Personal data.** Reqtrail stores no names or contact details of people. Descriptions, custom fields and application questions are dropped before anything is saved.

**Sources.** The [Greenhouse](https://docs.greenhouse.io/job-board.html), [Lever](https://github.com/lever/postings-api) and [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) public job board APIs, one request per board per day. Reqtrail is not affiliated with them or with any listed company.

## Deploy

1. The Region is us-east-2; pass `-var region=...` to use another. With admin rights in your AWS account: `terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply`. In a fork, first set `github_subject_prefix`. If the account already has a GitHub OIDC provider, import it.
2. Set the three printed values as GitHub Actions repository variables, and your address as the secret `ALERT_EMAIL`. Set the variable `CONTACT_URL` to a page that explains the bot.
3. Run the CI workflow on `main`. It deploys after all checks pass and prints the site's URL.
4. Confirm the alert subscription in the email from AWS.
5. To keep local snapshots: `aws s3 sync data/raw s3://reqtrail-raw-<account-id>/raw`.

GitHub gets short-lived credentials through OIDC. No AWS keys are stored.

### Monthly cost

About **$3.47 in the first month and $4.27 in month 12**, on the high side. The estimate bills both daily functions as if they ran to their 15-minute limit and ignores the free tier. It assumes 100,000 API requests and 10 GB of traffic a month. A budget alert is set at $5, counted before any AWS credits.

| Item | USD per month |
|---|---|
| Lambda: ingest, transform, API | 0.23 + 1.33 + 0.35 |
| CloudFront | 0.95 |
| CloudWatch alarms | 0.30 |
| API Gateway | 0.10 |
| ECR | 0.08 |
| S3 writes | 0.06 |
| S3 reads and storage | 0.07 in month 1, 0.87 in month 12 |

Prices are from the AWS price list on 2026-12-22, for us-east-2. Recalculate with `uv run python scripts/estimate_cost.py --image-bytes 388018124`; the image size is printed by CI.

## License

[MIT](LICENSE) for the code. The dataset is free to use; job titles and company names belong to their owners.

Built with [Claude Code](https://claude.com/claude-code).
