# Interview log

Answers about the whole platform, organised by the questions a data engineering interviewer asks. It is not a diary of how it was built.

**How to read the numbers**
- **Measured:** observed on Databricks, in Delta history, in SQL on the tables, in CI, or in a local Spark benchmark. See the evidence bank.
- **Projected:** arithmetic from a measured number. Say "projected" out loud in the interview.
- **Pending:** the measurement doesn't exist yet. Replace it when it does, and never quote a pending number.

**How to maintain it:** after each ticket, add the new measurements to the evidence bank, replace the `Pending` markers they settle, and rewrite any answer the new work changes. Answers should stay holistic: the decision, the alternative, the impact, scale, and what you'd do differently.

## Evidence bank

| # | Fact | Value | Source |
|---|---|---|---|
| E1 | Source data | Olist: 99,441 Customer rows, 96,096 distinct `customer_unique_id` | generator test |
| E2 | One daily Customer File Drop | 331 rows, 326 Customers, 2 bad ZIPs, 5 exact duplicates, 0 rescued values | SQL on Bronze |
| E3 | Silver on that drop | 324 Customers. Removed 7 rows (2.1%); 2 Customers (0.6%) lost entirely because their only row was malformed | SQL on Bronze and Gold |
| E4 | Gold key integrity | 324 rows, 324 distinct `customer_key`, `unique` and `not_null` tested on both keys | dbt tests |
| E5 | Idempotency | 4 job runs on the same File Drop produced 1 Bronze write (`numOutputRows=331`); Bronze 331 and Gold 324 after every run | Delta `DESCRIBE HISTORY` |
| E6 | Incremental vs full reload | 90 drops, 207,517 rows, Spark `local[2]`: full reload 5.3 to 9.5 s; one new day (5,602 rows) 1.9 s; rerun with nothing new 1.7 s, 0 rows | local benchmark |
| E7 | End-to-end job | 91 to 101 s: generate 13 to 16 s, Bronze 10 to 23 s, dbt 57 to 58 s (about 60%) | Jobs API |
| E8 | Storage density | 331 rows in 12,366 bytes of zstd Parquet, about 37 bytes per row | `DESCRIBE DETAIL` |
| E9 | CI gates | 13 checks on every PR. Mutation score 87.4% (floor 85%); 0 known vulnerabilities in 132 locked packages; a planted fake key blocked by gitleaks | CI |
| E10 | Least privilege | The staging deploy principal was denied creating a schema in `prod` and allowed in `staging` | CLI proof as the principal |
| E11 | Reproducibility | The same seed produces byte-identical File Drops (`diff -r` on two runs) | generator test |
| E12 | Credentials | 2 deploy principals, OAuth M2M secrets with 90-day expiry, prod behind 1 required reviewer | GitHub Environments |
| E13 | Cost | $0: Databricks Free Edition, serverless only, public GitHub Actions minutes | billing |
| E14 | First PR dbt build (no manifest, so a full build) | 13 dbt nodes into `staging.ci_pr_31_*`: 51 s of dbt, 62 s for the whole job | Actions job timings |
| E15 | Merge to prod tag | 12.4 min: staging 2.5 min (deploy 6 s, pipeline 94 s, manifest publish 28 s), waiting for approval 7.2 min, prod 2.7 min (deploy 8 s, pipeline 118 s, tag 3 s). 5.2 min of it is machine time, 0 UI edits | Actions job timings |
| E16 | PR cleanup | Closing the PR dropped its `ci_pr_31_*` schemas in 31 s; `staging.ci_pr_31_silver` then "does not exist" | Actions, CLI |
| E17 | Slim CI on a PR that changes no models | Staging's manifest fetched; `state:modified+` selected 0 of 13 nodes. dbt step 13 s instead of 51 s (3.9x), job 33 s instead of 62 s | Actions job timings |
| E18 | Data rollback | Bad Gold build on all 324 rows of `dim_customer` restored in 2 min 36 s from trigger to finish (43 s waiting for approval, restore committed 2 min 18 s in), 0 UI edits. Delta history: v3 bad write, v4 `RESTORE` to v2 | Actions job timings, `DESCRIBE HISTORY` |
| E19 | Detection gap | The bad build passed all 13 CI checks and staging, and was live in prod for 41 h 58 min. Nothing detected it; a person did | rollback drill postmortem |
| E20 | Staging gate | A packaging bug failed staging 2 min 20 s after merge; prod was skipped automatically, 0 prod impact. Fixed forward and green 51 min later | Actions job timings |
| E21 | SCD2 from Bronze replay | 30 daily full snapshots, 16,248 Bronze rows, became 1,326 Customer versions (92% of rows were resends, duplicates or malformed) for 1,021 Customers. 776 never moved, 194 had 2 versions, 42 had 3, 9 had 4. 3 moved back to an earlier city (A to B to A). 0 gaps, 0 overlaps, exactly 1 current row each, 1,326 distinct keys | SQL on dev Bronze, Silver and Gold; dbt tests |
| E23 | Source/pipeline boundary | The upstream is its own job with its own state (current Customers plus a last-exported watermark) in its own schema. 38 tests: a launch-day run exports 1 day, a same-day rerun exports 0, 3 skipped days are caught up by 1 run, and daily runs and 1 catch-up run write byte-identical files. Switching generators changed 5 of 327 rows on day 1, all deliberately malformed, 0 valid rows. Dev rebuilt from scratch: the launch run wrote 1 file, a same-day rerun wrote 0, Bronze kept all 327 rows (1 duplicate and 3 malformed included), and Silver and Gold hold 323 Customers with 1 version each | `tests/source_system/`, `tests/bundle/`, a file diff, SQL on dev |
| E24 | Checkpoint move | Auto Loader's checkpoint and schema location moved from the source's landing volume to a pipeline-owned `ops` volume by copying them, not rebuilding. Dev after the move: Bronze still 327 rows from 1 file, the latest load time unchanged (0 rows reloaded), and `cloud_files_state` on the new checkpoint lists the 1 loaded file. 5 tests cover the copy: copied in full, old kept as a backup, no half copy left, never overwrites live bookmarks, nothing to do in a new environment | `tests/ingestion/test_bronze.py`, SQL on dev, job run history |
| E22 | Surrogate key macro | 18 local Spark tests: null differs from `''` and from 5 common null sentinels (including `dbt_utils`' `_dbt_utils_surrogate_key_null_`), `('a\|b','c')` differs from `('a','b\|c')`, a trailing null counts, the source system changes the key | `tests/dbt/test_surrogate_key.py` |
| E25 | Blank catalogue values | Olist: 32,951 Products in 74 categories; the translation file covers 71. 611 Products (1.9%) have at least 1 blank measurement, 610 a blank category. They sold 1,604 of 112,650 items, about R$181k of R$13.6M. Quarantining blanks would have cut all of those sales off from `dim_product` | SQL on the pinned Olist files |
| E26 | Sales before their catalogue row | First dev build of the catalogue: 7 sold `product_id`s and 8 `seller_id`s not yet in `dim_product` / `dim_seller`, flagged by warn-level `relationships` tests, not failed | dbt tests on dev |
| E27 | Realistic replay | Olist covers 2016-09 to 2018-10 and 97% of its 96,096 Customers bought once. The source now moves every date 517 weeks forward (weekdays unchanged), sends yesterday on each run, and gives 30% of Orders, in purchase order, to an earlier buyer. Result: 67,988 Customers, 75.2% with 1 Order, 15.4% with 2, 4.9% with 3, 2.0% with 4, 2.5% with 5 or more (max 57). All 3 feeds agree on buyers because the repeat step has its own fixed seed | `tests/source_system/`, a script on the pinned Olist files |

Pending: slim CI time on a PR that changes one model, quarantine rate over time, the share of orders whose city at order time differs from the current city, `merge` vs `insert_overwrite` timings, partitioning vs liquid clustering pruning, the slow query before and after, PII masking proof.

## The pitch

**30 seconds:** "I built a customer analytics platform on Databricks that runs like a production system. Daily file drops of real Brazilian e-commerce data, with injected duplicates, malformed rows, schema drift and address changes, land in a Bronze Delta layer through Auto Loader. dbt cleans, deduplicates and quarantines them into Silver, and builds a Kimball star in Gold with an SCD Type 2 Customer dimension. Everything is code: a Databricks Asset Bundle defines the jobs, schemas and grants, and GitHub Actions tests every PR, deploys to staging and promotes the same commit to prod after approval. Nobody touches the Databricks UI."

**2 minutes, add:** "Three properties I designed for. First, every rerun is safe: four runs on the same file wrote Bronze exactly once. Second, nothing is silently lost: Bronze keeps every raw row, and failed rows go to quarantine with a reason and a replay path. I found that dropping bad rows cost 0.6% of Customers with no trace. Third, change is cheap and safe: 13 CI gates including mutation testing at 87.4%, per-developer and per-PR schemas, staging before prod, and a tested rollback. Incremental loading was 3 to 5 times faster than full reloads at 91 days of history, and the gap grows every day, which is what matters at terabyte scale."

## Architecture

```mermaid
flowchart LR
    G[Source system job<br/>own state + watermark<br/>daily export, 02:00 UTC] --> V[(landing volume)]
    V -.file-arrival trigger.-> J
    V -->|Auto Loader, availableNow<br/>checkpoint per table| B[(Bronze<br/>raw rows + metadata)]
    B -->|dbt incremental merge<br/>validate, dedupe| S[(Silver)]
    B -->|failed rules| Q[(Quarantine<br/>reason, payload, status)]
    Q -->|replay / release| S
    S -->|dbt| D[(Gold<br/>dims + facts + marts)]
    D --> A[Analysts, BI]
    J[customer_tracer job<br/>from Asset Bundle] -.orchestrates.-> B & S & D
    O[(ops: audit rows,<br/>dbt run results)] -.-> M[Alerts, dashboard]
```

| Layer | Holds | Load pattern | Owned by |
|---|---|---|---|
| Landing | Raw File Drops: Customers as full CSV snapshots, Orders, Order Items and Payments as incremental JSON | Append-only files | Source system, a separate job with its own state |
| Bronze | Every row as received, all strings, plus `_source_file`, `_ingested_at`, `_file_drop_date`, `_rescued_data` | Auto Loader, `availableNow`, append | PySpark job task |
| Silver | Typed, standardised, one row per natural key; `quarantine` for rows that fail rules | dbt incremental `merge`, 3-day lookback | dbt |
| Gold | Kimball star: `dim_customer` (SCD2), `dim_product`, `dim_seller`, `dim_date`, `fct_order_items`, `fct_payments`, `fct_orders`, `customer_rfm` | dbt; facts merged on grain key | dbt |
| Ops | One audit row per task run, dbt `run_results` | Append | Job tasks |

Environments are Unity Catalog catalogs `dev`, `staging` and `prod`. Developers get `dev.dbt_<user>_*` schemas, PRs get `staging.ci_pr_<n>_*`, and staging and prod use plain `bronze`, `silver`, `gold`.

## Design questions

### Why a medallion architecture?

**Answer:** "Each layer has one job, so each failure has one place to look. Bronze is the system of record: every row exactly as it arrived, with where and when it came from. That means I can rebuild Silver and Gold from Bronze at any time without asking the source to resend anything. Silver is where business rules live: types, standardisation, dedupe and quarantine. Gold is the contract with analysts: modelled, tested, stable column names."

**Impact:** "On one daily drop, Bronze kept all 331 rows, including 5 duplicates and 2 malformed rows (E2). Because Bronze kept them, I could measure what Silver removed and prove that 2 Customers went missing (E3). Without a raw layer, that loss would be invisible."

**How I'd do it differently:**
- **Fewer layers:** a small team with clean sources could go straight from raw to modelled views. That's fewer tables to maintain, but there's no replay without the source.
- **Lakeflow Declarative Pipelines:** these manage the layers, dependencies and quality expectations for you. That's a good choice for a team that wants less code. I chose a plain job plus dbt so every mechanism (checkpoints, merges, quarantine) is visible and testable.

**Follow-ups:**
- *"Isn't keeping every raw row expensive?"* "At 37 bytes a row compressed (E8), a year of 2.7 GB days is about 1 TB, which costs tens of dollars a month in object storage at list prices. A rebuild that requires the source to resend data costs far more."
- *"When would you not keep raw data?"* "When it contains data you're not allowed to retain, like card numbers. Then you mask or tokenise at ingestion and document it."

### Why dbt for Silver and Gold, rather than PySpark?

**Answer:** "I split by what each tool is best at. PySpark owns ingestion, because file discovery, streaming checkpoints and schema rescue are Spark APIs with no SQL equivalent. dbt owns transformations, for five reasons:
1. **Dependencies are declared, not coded.** `ref('stg_customer_versions')` builds the DAG, so models run in the right order and lineage comes for free.
2. **Testing is built in.** Unit tests on fixed rows prove the tricky logic, like the dedupe tie-break, and data tests (`unique`, `not_null`, `relationships`) run on every build.
3. **Environments in one place.** One `generate_schema_name` macro routes every model to `dbt_<user>_silver` in dev and `silver` in prod. In PySpark I'd thread environment names through every job.
4. **Slim CI.** `dbt build --select state:modified+ --defer` builds only the models a PR changed and their children, against prod's manifest.
5. **SQL is the shared language.** Analysts can read, review and contribute to SQL models, which widens who can safely change the logic."

**Impact:** "The whole Customer cleaning, validation and dedupe is 37 lines of SQL with 3 unit tests that run without touching real data. dbt was 57 seconds of a 91-second run (E7), and on 331 rows that's almost all fixed overhead: connection, compile, and 11 test queries. Pending: slim CI models built per PR versus the full project, and CI minutes saved."

**How I'd do it differently:**
- **All PySpark with Delta `MERGE`:** better when transformations need Python, like ML features, complex parsing or calling an API. The cost is that testing, lineage and environment routing are code you write and maintain.
- **SQLMesh instead of dbt:** virtual environments make dev and CI builds nearly free, and it understands column-level changes. dbt has the bigger ecosystem and hiring pool, which is why I picked it.
- **Lakeflow Declarative Pipelines with expectations:** quality rules are declarative and managed, but Free Edition allows one active pipeline per type, and I wanted the mechanics visible.

**Follow-ups:**
- *"Where does dbt hurt?"* "Complex procedural logic, and anything stateful across runs that isn't a merge. Jinja can become unreadable. I keep macros small and tested."
- *"How does dbt run on Databricks here?"* "As a dbt task in the job, on the serverless SQL warehouse, using the repo's `profiles.yml`. I found that the task silently ignores your profile if you also set `warehouse_id`, so the task doesn't set it."
- *"What does `--defer` do?"* "Unchanged upstream models resolve to prod's tables instead of being rebuilt, so a PR that changes one Gold model builds one model, not the whole DAG."

### How do you ingest files? Why Auto Loader?

**Answer:** "Auto Loader with `trigger(availableNow=True)`, in a job that starts when a file lands. It discovers new files, records each file it has committed in a checkpoint, and stops when there's nothing left. So it behaves like a batch job with exactly-once file tracking. Each table has its own checkpoint and schema location, in the pipeline's own `ops` volume, never in the source's landing zone, which the source team can clean up or give me read-only access to."

**Impact:** "Measured on 90 days of drops (E6): one new day loaded in 1.9 s against 5.3 to 9.5 s for a full reload, 2.9 to 5 times faster. A rerun with nothing new took 1.7 s and wrote 0 rows. Full-reload cost grows with total history, while incremental cost grows with one day, so the ratio keeps widening. Compute: a 95-second daily run instead of an always-on stream is about 900 times less compute time per day (projected: 86,400 / 95)."

**How I'd do it differently:**
- **`COPY INTO`:** also idempotent per file, and pure SQL, so it could live in dbt. It's simpler, but you get less control over schema evolution and rescue, and it doesn't scale as well to millions of files.
- **Continuous streaming** (`processingTime="1 minute"`): when consumers need minutes of freshness, not daily. It's a one-line change, but the cluster runs 24/7.
- **A fixed schedule instead of a file-arrival trigger:** simpler, but if the source is late the run loads nothing and the data waits a whole day.

**Follow-ups:**
- *"What if the checkpoint is deleted?"* "Auto Loader reloads every file and Bronze doubles. Silver's dedupe still produces correct Customers, which is why dedupe sits downstream of an append-only Bronze. Then I'd rebuild Bronze from the files."
- *"Why not infer column types?"* "A value that doesn't fit the inferred type moves to `_rescued_data`, splitting one column's data across two places. Bronze reads strings, and Silver casts with `try_cast`."
- *"How do you move a checkpoint?"* "A new checkpoint location is a new stream, so it reloads everything. I copied the folder instead: the Bronze task copies the old bookmarks into the new place before the stream starts, only if the new place doesn't exist yet, via a `.part` folder that's renamed when complete. The old folder stays as a backup until staging and prod prove the move. In dev, 0 rows were reloaded (E24). I rejected rebuilding Bronze from the landing files: it works at 1 day of data, but not at TB scale, or once the source deletes old files."
- *"How would you make a lost checkpoint harmless at scale?"* "Make Bronze tolerate a reload: merge on file path plus a row hash instead of appending, so loading a file twice adds nothing. A lost checkpoint then costs compute time, not duplicates."
- *"What if a source resends a corrected file under a new name?"* "Both load, because Auto Loader tracks paths, not content. Silver's dedupe picks the correction deterministically."

### How do you integrate with an upstream system you don't own?

**Answer:** "I treat the source as another team's system with its own database and its own export schedule, and the landing zone as the contract between us. There are 2 independent watermarks:
1. **The source's:** it records the last business day it exported. Each run exports every day after that, up to today's business date. A rerun exports nothing, and skipped days are caught up in 1 run.
2. **Mine:** Auto Loader's checkpoint records which files I've loaded.

Neither side reads the other's state. The pipeline starts on a file-arrival trigger on the landing folder, not on a timer and not on the source's job, so a late upstream delays the load instead of breaking it. Deploys ship code only; they never create source data."

**Impact:** "In the simulator, the source state is a JSON file in the source's own volume, written after every day it exports, beside the target first and then renamed, so a crash never leaves a half-written file. Each day's randomness is seeded from the date, so a day's export depends only on the previous day's state, never on how many runs produced it. 38 tests prove it: 0 files on a same-day rerun, 3 skipped days caught up by 1 run, and daily runs and 1 catch-up run writing byte-identical files (E23). An earlier version replayed the whole history on every run to rebuild the simulator's state. I rejected it because it shaped the pipeline around the simulator, which no real upstream would allow."

**How I'd do it differently:**
- **CDC from the source database** (Debezium, or a vendor connector): row-level changes instead of daily snapshots, so Silver doesn't compute the diff itself and deletes are explicit.
- **A "done" marker or an event:** the source writes `_SUCCESS` or publishes a message when an export is complete, so I never read a half-written drop. That needs the source team's agreement, which is why it's in the data contract.
- **Orchestrating both in one DAG** (Airflow, or a job-to-job dependency): fine when one team owns both. Across a team boundary it couples my pipeline to their scheduler.

**Follow-ups:**
- *"What if the source crashes after writing a file but before saving its state?"* "The next run exports that day again, to the same path and with the same bytes, because the day's export depends only on yesterday's state and the date. Auto Loader has already loaded that path, so it skips it. Nothing duplicates."
- *"Someone deletes a landing file. Does the source resend it?"* "No: its watermark has passed. Like a real upstream, a resend is a request to the source team. Bronze already holds every row, so for us it's only a problem if we lose Bronze too."
- *"Why does the trigger watch only `customers/`?"* "It's a Customers job, so another feed's files must not start it. The pipeline's checkpoints used to sit in the same volume, where every run would have started the next one; they now live in pipeline-owned storage (E24)."
- *"Your data is a public dataset from 2018. How is that realistic?"* "The source replays it 1 day per real day, with every date moved 517 weeks forward, so yesterday's Orders are dated yesterday and Mondays stay Mondays. Raw Olist also has almost no repeat buyers (97% bought once), which makes Frequency in an RFM model meaningless, so the source gives 30% of Orders to someone who has already bought, weighted towards frequent buyers. It's synthetic, and I say so. The point is that the pipeline sees the shapes production would: today's dates, repeat Customers and a long tail (E27)."
- *"How do you reset prod when the source's contract changes?"* "Not with my own login: I can't read staging or prod data, only their service principals can. A `reset_environment` job, started from a GitHub Actions button, empties the source state, landing files, bookmarks and tables as the service principal, then replays the source. It refuses to run unless you type the catalog name again, and prod waits for the same approval as a deploy. I found the gap when the re-dating in #60 needed a reset and my CLI got `USE SCHEMA` denied."
- *"How do staging and prod get data?"* "Each has its own upstream instance and state, like a UAT and a production CRM. Dev's schedule is paused, so developers run it on demand."

### Batch or incremental? How do you choose?

**Answer:** "It's per layer and per entity. Customers arrive as full daily snapshots, so Bronze appends them incrementally by file, and Silver works out what changed. Orders, Order Items and Payments arrive as incremental JSON. Silver is an incremental `merge` on the natural key with a 3-day lookback, so late rows are caught without a rebuild. A weekly full refresh in staging is compared with the incremental result, to prove that incremental is correct, not just fast."

**Impact:** Measured: incremental Bronze was 2.9 to 5 times faster at 91 files (E6). Pending: Silver `merge` time vs full rebuild, and the weekly full-refresh diff, which should be 0 rows.

**How I'd do it differently:** "Full rebuilds are the right call for small tables, under a few GB, where simplicity beats speed. Change data feed or CDC from the source, instead of snapshots, would let Silver read only the changed rows, without computing the diff itself."

**Follow-ups:**
- *"Why a 3-day lookback?"* "It's a trade-off: wider catches later data but reprocesses more. I'd set it from the measured lateness distribution, the 99.9th percentile of `_ingested_at` minus the event date."
- *"How do you prove incremental equals full?"* "Build both and run an `except all` in both directions; the result must be 0 rows."

**Products and Sellers: plain tables, on purpose.** "The catalogue is about 33,000 Products and 3,000 Sellers, and it grows slowly. So `stg_products` and `stg_sellers` rebuild from all of Bronze every run, and one `row_number()` (newest `updated_at`, then `_ingested_at`, then `_source_file`) is correct by construction: a late, older row can't win, because the newer row is always in the same partition. Incremental is a cost optimisation that you pay for in complexity: a lookback window, a late-data rule in the merge, a full refresh after any logic change, and no way to notice a row removed from Bronze. I only pay for it where data grows without limit, so Orders are incremental and the catalogue isn't."

**When I'd switch:** "When the rebuild no longer fits the schedule or starts to show on the bill, roughly hundreds of millions of rows. Then it becomes an incremental `merge` with a newer-wins `matched_condition` (`source.updated_at > target.updated_at`, with `_ingested_at` breaking ties), so a late, older row is skipped by the merge, rather than unioning Silver's current rows back into the batch."

### How do you make the pipeline idempotent?

**Answer:** "At every layer, because one weak link breaks it:
1. **File names** are deterministic, derived from the business date, so a regenerated drop has the same path.
2. **Bronze** commits each file once through the Auto Loader checkpoint.
3. **Silver** dedupes with a total order: latest `updated_at`, then latest `_ingested_at`, then greatest `_source_file`. Ties are broken the same way every run.
4. **Gold keys** are hashes of natural keys, so a rebuild gives every row the same key.
5. **Facts** merge on their grain key, so a retry updates rows instead of duplicating them."

**Impact:** "Four runs on the same file produced one Bronze write, 331 rows (E5). Bronze stayed at 331 and Gold at 324 after every run."

**How I'd do it differently:** "Write-audit-publish: build into a staging branch of the table, run checks, then publish atomically. It's stronger, because a half-finished run is never visible, but it costs an extra copy and more orchestration."

**Follow-ups:**
- *"Give me a case where it would have broken."* "I briefly named files with a wall-clock timestamp, to look like real exports. A regenerated day then had a new path, so Auto Loader would load it again and Bronze would go from 331 to 662 rows with nothing failing. A rerun test made me trace it."
- *"Why not `monotonically_increasing_id()` for keys?"* "It changes on every rebuild, so every fact pointing at a dimension would need re-pointing."

### How do you handle bad data?

**Answer:** "Nothing is silently dropped. Bronze keeps everything. Silver checks rules (required keys, parseable dates and ZIPs) and sends each failing row to a quarantine table with a reason code, the original payload and a status: `open`, `released` or `superseded`. Open rows are rechecked on every run, so a rule fix releases them automatically, and a correction in a later file supersedes them. A `replay` job parameter reprocesses a date range from Bronze. If the quarantine rate passes a threshold, the job fails before Gold is published."

**Impact:** "Measured: when Silver simply dropped bad rows, 2 of 326 Customers (0.6%) disappeared from Gold with no trace except a count difference (E3). Quarantine turns that into a visible, alertable metric. Pending: quarantine rate per run, and rows released after a rule fix."

**Orders quarantine:** "`order_quarantine` has 1 row per rule broken (`missing_order_id`, `bad_updated_at`, `bad_price`, `bad_payment_value`, `missing_order`), so each reason can be counted and alerted on separately. It's rebuilt every run, not merged, so an Item whose Order lands late leaves the quarantine on its own. Orphans are flagged but kept in Silver; rows with unparseable keys or values are dropped from Silver and listed here."

**Blank vs malformed (catalogue):** "A CSV has no null, so blank means 'the source doesn't know', and `n/a` means 'the export is broken'. I treat them differently: a blank measurement or category becomes null and the Product is kept; a non-blank value that isn't a whole number is quarantined. I first leaned the other way, 'not a valid integer, quarantine it', until I measured it: 611 real Products have blanks, and they carry 1,604 sales and R$181k (E25). The check has to run on the raw Bronze text, because after `try_cast` a blank and `n/a` are both null. Silver keeps a row exactly when the quarantine's rule is false, so every row is either kept or quarantined, never both and never neither. If a field is truly required downstream, say weight for shipping, a `not_null` test where it's used flags it without deleting the Product."

**One quarantine shape for 2 feeds:** "`catalog_quarantine` holds Products and Sellers with `entity, reason, entity_id, bad_column, bad_value`, 1 row per failed check. A column per checked field would be 11 columns, 10 of them null on every row; `bad_column` plus the raw `bad_value` keeps every row full, shows exactly what failed, and a new check doesn't change the table's shape."

**How I'd do it differently:**
- **Fail the whole file:** right for financial data, where a partial load is worse than a late one.
- **Keep bad rows in Silver with a quality flag:** simpler, but every consumer has to remember to filter them.
- **Great Expectations, or Lakeflow expectations:** managed rule libraries instead of hand-written SQL, worth it once there are hundreds of rules.

**Follow-ups:**
- *"How do you pick the threshold?"* "From the measured baseline: alert at several times the normal rate, and tune it from false alarms."
- *"How do you handle bad data that passes every rule?"* "Tests on distributions and relationships (for example, every Order has a known Customer), plus freshness and volume alerts. A drop that's 50% smaller than yesterday is a signal, even if every row is valid."

### How do you deduplicate?

**Answer:** "In two steps, because I need history, not just the latest row. First, one row per Customer per `updated_at`: `row_number() over (partition by customer_unique_id, updated_at order by _ingested_at desc, _source_file desc)`, keeping row 1 with `qualify`. Second, I drop a row whose ZIP, city and state all equal that Customer's previous version, using `lag()` and `is distinct from`, which treats two nulls as equal. Comparing with the *previous* version, not `distinct` over all versions, matters: a Customer who moves A to B and back to A has 3 versions, and `distinct` would merge the two A's and break the timeline. The latest-row model is then just row 1 by `updated_at desc, _ingested_at desc, _source_file desc` over those versions. `updated_at` alone isn't enough: when two versions share it, Spark's `row_number()` picks a winner non-deterministically, so Gold could flip between values from run to run. The ingest timestamp and file name break ties the same way every time. A dbt unit test feeds two versions with the same `updated_at` and asserts that the later load wins."

**Impact:** "5 duplicate rows in 331 collapsed to one row per Customer (E2, E4), with zero key violations. Over 30 daily snapshots, 16,248 Bronze rows became 1,326 versions: 92% of what arrives is resends, duplicates or malformed rows, and 3 Customers really did move back to an earlier city (E21)."

**How I'd do it differently:** "Dedupe at ingestion with `dropDuplicates` plus a watermark in a stream. That's cheaper downstream, but it destroys the raw record. Or dedupe on a content hash, which is good when sources resend identical rows with new timestamps."

**Orders:** "Orders, Items and Payments use the same total order, but `updated_at` comes first. A late file can carry an *older* status with a *newer* ingest time; ordering by ingest time first let a late `shipped` overwrite `delivered`. A unit test feeding exactly that case failed until `updated_at desc` led the sort. On incremental runs, the model also reads Silver's current row for each affected key, so the comparison is against what's already stored, not just today's Bronze."

**At scale:** "The window function shuffles every row by key. On billions of rows I'd only dedupe the incremental slice, then `merge`, and check the Spark UI for skew: one key with millions of versions lands on one task."

### How do you handle schema drift?

**Answer:** "In two places. Auto Loader's rescue mode keeps unexpected values in `_rescued_data` instead of failing the stream. Then a data contract per source, in YAML, classifies each change. Additive changes, like a new column, pass and are logged. Breaking changes, like a dropped or retyped column, quarantine the whole File Drop and raise an alert, because loading half-understood data is worse than loading it late."

**Impact:** "Measured: 0 rescued values on the Customer drop (E2), checked, not assumed. Pending: the drift-injection results (columns added and renamed, drops quarantined)."

**How I'd do it differently:** "Use `addNewColumns`, which evolves the table automatically: fast, but a renamed column silently becomes a new column full of nulls. Or use a schema registry with producer-side contracts, the right answer when you control the producers."

**Follow-ups:** *"Who approves a breaking change?"* "The consumer. The contract change ships as a PR, and Gold's enforced model contracts fail CI if a column the analysts rely on would change."

### How did you model Gold?

**Answer:** "A Kimball star, because analysts ask questions in business terms (orders by customer region by month), and a star answers them with simple joins. Every fact has a declared grain: `fct_order_items` is one row per order and item number, `fct_payments` one row per order and payment sequence. `fct_orders` is an accumulating snapshot, one row per order, updated as it's approved, shipped and delivered, so lead times are just column differences. Dimensions are `dim_customer` (SCD2), `dim_product` and `dim_seller` (Type 1), and a generated `dim_date`."

**The catalogue dimensions:** "`dim_product` and `dim_seller` are keyed by their natural ID, because the facts already carry `product_id` and `seller_id`, and Type 1 has no versions to tell apart. A Product that arrives after its sale needs no fact logic: the join is at query time, and a warn-level `relationships` test counts the gap (E26). English category names come from Olist's translation file, loaded as a dbt seed into its own `reference` schema, not Bronze: Bronze means 'exactly what a source sent, written by ingestion', and a seed is a lookup we chose and pinned. It covers 71 of 74 categories, so `coalesce` falls back to the Portuguese name; an inner join would have dropped every Product in an untranslated or blank category."

**Joining facts to Customers:** "Items and Payments don't carry a Customer or a purchase date, so they reach `dim_customer` through `stg_orders` on `order_id`, then take the Customer version valid on the purchase date. Facts never join each other at different grains; to compare them, I aggregate each to a shared grain first. Orphan Items whose Order hasn't arrived stay in Gold through a `left join`, with a warning, so revenue never silently loses a sale."

**Impact:** "Grain uniqueness is tested on all 3 facts, and contracts are enforced on every Gold model. 40 dbt checks pass in dev, including 8 fact unit tests for the Customer joins, the late-arrival retries and the milestones. Pending: revenue reconciled to Olist totals."

**How I'd do it differently:** "One Big Table, denormalised: faster for BI tools and simpler for casual users, but every attribute change means rewriting the wide table. Data Vault: better for many sources and full auditability, at the cost of more tables and a harder query layer."

**Follow-ups:**
- *"Why does grain matter?"* "Mixing grains double-counts. Join payments to order items and an order with 3 items and 1 payment counts that payment 3 times."
- *"Merge or append for facts?"* "Transaction facts are logically append-only, but retries and late corrections mean I merge on the grain key, so a rerun can't duplicate. For big date-partitioned facts, `insert_overwrite` by partition can be faster. Pending: the measured comparison."

### What's your SCD strategy?

**Answer:** "`dim_customer` is SCD Type 2: one row per version of a Customer's address, with `valid_from`, `valid_to` and `is_current`. I don't use a dbt snapshot. Bronze is append-only and keeps every daily file, so history is already there: Silver keeps every distinct version, and Gold derives `valid_to` as the next version's `valid_from` with `lead()`. Intervals are half-open, `[valid_from, valid_to)`, so on the day a Customer moves exactly one row matches, and facts join with `order_date >= valid_from and (order_date < valid_to or valid_to is null)`. Last year's 'orders by city' report doesn't change when a Customer moves. Product and seller attributes are Type 1, because nobody asks what a product's category was last year."

**Why not a snapshot:** "A snapshot only sees the state at each run. Two changes between runs lose the middle one, and the history table *is* the only copy, so a bad run corrupts it and Delta `RESTORE` is the only way back. Its timestamps also depend on when each environment ran, so dev and staging disagree. Replaying Bronze is a pure function: drop Gold, rebuild, and you get the same rows and the same keys in every environment. That also makes rollback simple, and per-PR CI schemas get full history without a backfill."

**Impact:** "The first version was Type 1, and it showed the cost: a move from Campinas to Salvador rewrote every historical order to Salvador. On 30 days of drops, Type 2 holds 1,326 versions for 1,021 Customers. 245 of them (24%) moved at least once, 9 had 4 versions, and a custom dbt test proves 0 gaps, 0 overlaps and exactly 1 current row each (E21)."

**How I'd do it differently:** "A dbt snapshot with `strategy: timestamp` on `updated_at`: cheap per run and fine when the source keeps no history, which is when I'd choose it. Or Type 4, a current table plus a history table, for very high-churn attributes. And I'd track versions at timestamp grain: `updated_at` is a date today, so two moves on one day keep only the later one."

**At scale:** "A full replay re-reads all of Bronze every run: here that's 16,248 rows, but at TB scale it's the whole table. I'd make it incremental over changed Customers only: find the keys in today's new Bronze rows, rebuild just their versions from Bronze, and `merge` them into the dimension. The work then tracks today's changed Customers, not the size of history, and the result stays identical to a full replay, which I'd keep as a periodic reconciliation check."

**Follow-ups:**
- *"How do you handle a late-arriving dimension change?"* "It lands in Bronze with its real `updated_at`, so the next replay slots it into the right place: `lead()` closes the previous version at that date. Other versions keep their keys, because a key is the natural key plus `valid_from`. The facts then re-read every Order of a Customer whose version arrived since their last run, so the Orders dated inside the changed interval re-point to the new key."
- *"What about an Order bought before your first file for that Customer?"* "The Customer existed; we just have no earlier history. The fact first tries the as-of join, then falls back to that Customer's earliest version. I rejected back-dating the first version to 1900, because it would claim an address history we never received."
- *"Why must `valid_from` be in the key?"* "Without it, every version of a Customer hashes to the same key, and the `unique` test fails the moment anyone moves."

### How do you handle late-arriving data?

**Answer:** "The incremental facts re-read a row for 3 separate reasons, joined by `or`:
1. **New or changed in Silver:** the row's own `_ingested_at`, or its Order's, is at or after the newest one already in Gold, minus a 3-day overlap. Checking the Order too catches a corrected purchase date: an old Item must move to the new date and Customer version, even though the Item itself never changed. The mark comes from Gold itself (`max(_ingested_at)` from `{{ this }}`), not from today, so a pipeline stopped for 10 days catches up on all 10.
2. **Still waiting for its Customer:** any fact row with a null `customer_key`, with no age limit. Once the Customer lands, the key fills in and the row leaves the list.
3. **Its Customer's history changed:** a Customer version that arrived since the mark. That covers a move effective 01-03 whose file arrives 01-10: the Orders from 01-03 already have the old key, which isn't null, so rule 2 would never touch them.

The merge only updates a row when its `row_hash`, a hash of its business columns, has changed. Re-reading is cheap: unchanged rows are matched and skipped, not rewritten."

**Impact:** "Unit tests feed each case: an Order 9 days old with a null key gets its Customer, an Order of the same age that already has a key isn't re-read, and an Order holding a superseded version moves to the late one while another Customer's Order stays put. The 3 rules are 1 shared dbt macro, so the 3 facts can't drift apart."

**How I'd do it differently:** "Kimball's inferred member: insert a placeholder Customer when an Order arrives first, then fill it in. It keeps keys non-null, but `dim_customer` would have to accept rows from the facts, and ours is rebuilt from Silver. With CDC from the source, I'd re-read only the keys the change feed reports."

**Follow-ups:**
- *"Why `coalesce(max(...), '1900-01-01')`?"* "`max()` over an empty table is null, and `>= null` is never true. Without a floor, a Gold table created empty, before any Orders arrived, would never load anything, and nothing would fail."
- *"Why 3 days?"* "It's an overlap for failed or overlapping runs, not a lateness limit. I'd agree it with the source owner and make it 1 named setting."
- *"What if the source corrects a Customer change rather than making a new one?"* "If a correction arrives with its edit time, it looks exactly like a genuine move back, so SCD2 keeps the wrong version. Telling them apart needs CDC metadata from the source, a `corrects_change_id`. Then Silver dates the correction at the change it replaces, so that version keeps its key and gets the corrected address, and the facts need no change. That's the bitemporal distinction between when something was true and when we were told. Planned in #56, in dbt rather than Lakeflow `AUTO CDC`, so all the transformations stay in one tested place."
- *"Why compare dates for `delivered_late`?"* "Olist stores the estimate at midnight. Comparing timestamps flagged every delivery on the estimated day as late; a unit test now pins 15:00 on that day as on time."
- *"Why hash diffs?"* "Write volume follows real change, not the size of the re-read window. At TB scale, that means far fewer rewritten files and a smaller time-travel history."

### How do you generate surrogate keys?

**Answer:** "A dbt macro: `sha2(to_json(array(source_system, cast(col as string), ...)), 256)`. For an SCD2 dimension the columns are the natural key plus `valid_from`. Each choice closes a failure mode I have a test for:
- **`to_json`, not a delimiter:** `concat_ws('|', ...)` makes `('a|b', 'c')` and `('a', 'b|c')` the same text. JSON quotes and escapes every value, so boundaries can't move.
- **Nulls:** `concat_ws` skips them, and `coalesce(col, '<null>')` makes a real `'<null>'` collide. `dbt_utils.generate_surrogate_key` has exactly that collision, with its own sentinel string. JSON writes a real `null`, which no string can equal.
- **Explicit casts:** `array()` coerces to a common type. With ANSI mode on, a string next to a date fails, and a date next to a timestamp becomes `2017-01-05T00:00:00`, so the same date would hash differently in two models.
- **The source system:** the same ID from two systems gets two keys.

Hashes are deterministic: the same row gets the same key in dev, staging and prod and after any rebuild, so facts never need re-pointing and environments can be compared row for row."

**Impact:** "18 local Spark tests run in about a minute without Databricks (E22). On 30 days of data: 1,326 rows and 1,326 distinct keys (E21)."

**How I'd do it differently:** "Identity columns: smaller (8 bytes instead of 64 for a SHA-256 hex string) and faster to join, but assigned at insert time, so they differ between environments and change on rebuild. At TB scale I'd keep the hash but store it as 32 bytes of binary (`unhex`) or a 64-bit `xxhash64`, which halves or shrinks the join key, and accept xxhash64's higher collision odds with the `unique` test as the backstop."

**Follow-ups:** *"What about hash collisions?"* "SHA-256 has 256 bits. At 30 billion keys, the birthday-bound probability of any collision is about 4 in 10^57 (projected: n² / 2^257). It's negligible, and a `unique` test would catch one anyway."

### How are environments separated?

**Answer:** "Three Unity Catalog catalogs (`dev`, `staging`, `prod`) in one workspace, each with its own deploy service principal that can write only to its own catalog. Inside `dev`, every developer gets `dbt_<user>_*` schemas. Inside `staging`, every PR gets `ci_pr_<n>_*` schemas, dropped when the PR closes. The same bundle YAML and the same dbt profile produce all of it from the target name."

**Impact:** "The staging principal was denied creating a schema in prod (E10), so a leaked staging secret can't touch prod data. Per-developer schemas mean two engineers' test runs can never overwrite each other's tables."

**How I'd do it differently:** "In a company I'd use a workspace per environment, or at least per prod/non-prod, for network and compute isolation. Free Edition allows one workspace, so catalogs with grants are the isolation boundary. Alternatively, Delta shallow clones of prod for dev give realistic data at near-zero storage cost."

**Follow-ups:** *"Why does the dev schema contain the username, not just `tom`?"* "Databricks' development mode refuses any prefix without the user's identity, which guarantees uniqueness. I had to work around it stripping the separator from schema names: a bundle variable restores the `_` in dev only."

### Walk me through your CI/CD.

**Answer:** "Three moments, each a GitHub Actions workflow, and nobody opens the Databricks UI.
1. **Pull request:** 13 gates. Ruff and sqlfluff, mypy, pytest with local Spark and a coverage floor, mutation testing with an 85% floor, a dependency audit, a licence check, secrets scanning, Semgrep, CodeQL, workflow linting and slim dbt CI. Slim CI authenticates as the staging service principal and downloads staging's last `manifest.json` from a Unity Catalog volume. It then runs `dbt build --select state:modified+ --defer --state`, which builds only the changed models and everything downstream of them, into `staging.ci_pr_<n>_silver` and `_gold`. Unchanged parents resolve to staging's real tables. With no manifest, it builds everything.
2. **Merge:** the staging job deploys the bundle as the staging principal, runs the whole pipeline, then runs `dbt parse` and publishes the manifest the next PR compares against. The prod job needs staging to pass, and it waits behind a protected GitHub Environment with a required reviewer. After approval it deploys and runs the same commit, then tags it `prod-<date>-<sha>`.
3. **PR closes:** a cleanup workflow lists staging's schemas, filters the exact `ci_pr_<n>_` prefix in unit-tested Python, and drops them."

**Impact:**
- **Lead time:** "Merge to prod tag took 12.4 minutes. 7.2 of those were waiting for my approval, so the pipeline itself is 5.2 minutes, with 0 UI edits (E15)."
- **CI cost:** "The first PR build had no manifest, so it built all 13 dbt nodes in 51 s (E14). The next PR changed no models: slim CI selected 0 nodes and the dbt step took 13 s, 3.9 times faster (E17). The saving grows with the project, because a full build grows with every model and slim CI grows only with the change."
- **No leaks:** "Closing a PR dropped its schemas in 31 s (E16)."
- **Safety net:** "Mutation score 87.4% (E9): when the tool deliberately broke the code, the tests caught 87.4% of the breakages. A planted fake key was blocked before merge. 0 known vulnerabilities in 132 packages."
- Pending: slim CI time on a PR that changes one model.

**Why I designed it this way:**
- **Staging as the slim-CI baseline, not prod:** "The usual pattern defers to prod. A PR runs code nobody has approved yet, so I didn't want its identity to have any read access on prod. Comparing against staging keeps the least-privilege proof (E10) true for CI too. The trade-off is that staging's data is synthetic and one merge behind prod. That's acceptable because staging runs the same pipeline on every merge."
- **The same commit in prod:** "Both jobs are in one workflow run, and checkout uses that run's `github.sha`, never `main`. If I approve tomorrow, prod still gets the commit staging tested today, even if `main` has moved on."
- **Tags:** "The newest `prod-*` tag answers 'what's live?'. `git log` between 2 tags is the change list, and rollback means redeploying the previous tag."
- **Least privilege in the pipeline itself:**
  - **Token:** workflows default to `contents: read`. Only the approved prod job gets `contents: write`, to create the tag.
  - **Forks:** fork PRs skip dbt CI, so staging secrets never reach untrusted code.
  - **Supply chain:** every action is pinned to a full commit SHA, and zizmor scans the workflows.
- **The exact prefix, in Python:** "`startswith('ci_pr_1')` also matches PRs 10 to 19 and 100 to 199. The trailing underscore and a unit test stop closing PR 1 from dropping PR 12's schemas. Shell logic like that is where cleanup jobs delete the wrong thing, so I moved it somewhere testable."

**How I'd do it differently:**
- **Defer to prod with a read-only CI principal:** CI would get realistic data and an exact prod baseline, at the cost of one prod read grant. That's the right trade where staging data isn't representative.
- **Zero-copy clones:** shallow-clone the parents into the PR schema instead of deferring. Each PR gets an isolated snapshot that can't change under it mid-run.
- **A separate tag job:** a tiny third job with `contents: write` that installs nothing. Then no third-party package ever holds the write token, not even in prod.
- **OIDC federation instead of client secrets:** no long-lived secret at all. Free Edition has no account console, so it's documented in an ADR.
- **Trunk-based development with feature flags:** suits teams that deploy many times a day better than an approval gate.

**At terabyte scale:** "Slim CI matters more as data grows, because its cost tracks the change, not the history. Three more things I'd add:
- **Bounded CI data:** a date filter in the `ci` target, so a changed fact model builds over the last 3 days, not years. At about 2.7 GB a day, that's roughly 8 GB instead of 1 TB (projected).
- **Schema-only builds:** `dbt build --empty` for wide changes. It proves every model compiles and runs against the real schemas with zero rows.
- **A TTL sweep:** for PR schemas, so 50 open PRs can't fill the warehouse."

**Follow-ups:**
- *"What does slim CI do on the very first run, with no manifest?"* "It falls back to building everything. That exposed a bootstrap gap. A fresh staging had schemas but no tables, because a deploy creates infrastructure and only a run creates data. One bootstrap run of the deployed job fixed it, and every merge has refreshed staging since."
- *"What if staging's manifest is stale?"* "It's only published after staging succeeds, so it's always the last green state. If staging fails, the next PR compares against an older manifest and selects more models than it needs to. That's slower, never wrong."
- *"What if two merges land together?"* "The deploy workflow has one concurrency group with `cancel-in-progress: false`, so deploys queue instead of overlapping or cancelling a half-finished prod run."
- *"What if a PR is closed while it has merge conflicts?"* "GitHub doesn't start `pull_request` workflows for a PR that can't merge, so its schemas would leak. The fix is a scheduled sweep that drops `ci_pr_*` schemas whose PR is closed, rather than trusting one event."

### How do you roll back?

**Answer:** "Code and data are separate operations, because they fail separately.
- **Code:** a manual workflow redeploys any `prod-<date>-<sha>` tag, behind the same approval and in the same queue as normal deploys, so a rollback can never race a deploy. It validates the tag before checking it out, so nobody can type `main` or an unreviewed branch and push it to prod.
- **Data:** before each prod dbt run, the job records every Gold table's Delta version in an `ops` table, keyed by the job's run ID. Restoring takes that run ID and runs `RESTORE TABLE ... TO VERSION AS OF` for each table. So 'undo run X' is one command, and nobody has to read Delta history under pressure.
- **Then revert:** a rollback only buys time. The bad commit is still on `main`, so the next merge would redeploy it. The revert PR is the actual fix."

**Impact:** "I rehearsed it with a change designed to get through: upper-casing every city in the Customer dimension. It passed all 13 CI checks and staging, and was live in prod for 42 hours (E19). One workflow run restored all 324 rows in 2 minutes 36 seconds, 43 seconds of which was me approving, with 0 UI edits (E18). A normal fix-forward through PR, staging and approval took 12.4 minutes (E15), so restoring was about 5 times faster to mitigate. An unplanned incident tested the other half: a packaging bug failed staging 2 minutes 20 seconds after merge, and prod was skipped automatically, so it had 0 impact (E20)."

**How I'd do it differently:**
- **Blue-green Gold schemas:** build into an inactive schema, run the checks, then swap the views consumers read. Rollback becomes an instant view swap, at the cost of double the Gold storage.
- **Write-audit-publish:** the same idea at table level. Bad data never reaches consumers at all, which beats a fast rollback.
- **Restore by timestamp, not run ID:** simpler, but "before 08:16" is ambiguous when several jobs write, and a run ID is exact.

**At terabyte scale:** "`RESTORE` is a metadata operation: it rewrites the transaction log to point at old files and copies no data, so it takes about as long on 1 TB as on 16 KB. The real limits are:
- **Retention:** `VACUUM` deletes unreferenced files after 7 days by default. That's the restore window, so it's a deliberate setting, not a default.
- **Consistency:** with dozens of Gold tables, restoring one without its facts breaks joins. Recording every table under the same run ID keeps a whole layer consistent.
- **Concurrency:** a restore must not race a running pipeline. Here both share one concurrency queue."

**Follow-ups:**
- *"What if you only noticed 3 days later, after good runs?"* "Then I wouldn't restore. Restoring to before the bad run would also throw away 3 days of good results. I'd revert just the bad commit and rebuild from Bronze, which keeps every raw row. Gold is rebuilt from Silver on each run, so the fixed code recomputes it. For incremental models, I'd run a full refresh or a replay of just the affected dates. Restore is for fast mitigation within a run or two."
- *"Why did the tests miss it?"* "They tested keys, not values: `unique` and `not_null`. Nothing said Gold must keep Silver's casing. The fix is a value contract on Gold columns, plus distribution alerts in prod, so detection takes one run, not 42 hours."
- *"Why not just roll back the code? The next run would rebuild the data."* "That would work here, because the table is a full rebuild, but it's slower: a full pipeline run, after approval. Incremental tables wouldn't heal on their own, and consumers would read bad data the whole time. Restoring first and then fixing the code separates mitigation from the fix."
- *"What can't you roll back?"* "Anything outside Delta: a file already sent to a partner, or an email already triggered. And a restore to a release from before the rollback job existed would delete the rollback job itself, so the tags you can roll back to have a floor."

### How do you secure the data?

**Answer:** "Least privilege everywhere. Deploys run as service principals, never people. Each principal can write only to its own catalog. Consumers can read Gold only. PII columns (email, phone) have Unity Catalog column masks, so anyone outside the `pii_readers` group sees a masked value. All grants are code, reviewed in PRs. Secrets live only in GitHub Environments, and the prod secrets can only be read after approval."

**Impact:** "Staging principal denied in prod (E10). Secrets expire after 90 days and rotate with zero downtime (E12). Pending: the masking proof as a non-`pii_readers` user."

**How I'd do it differently:** "Tokenise PII at ingestion, so even Bronze never holds raw values: stronger, but analysts can't join on real email. Or use attribute-based access control with tags, which scales better than per-column masks with hundreds of PII columns."

### How do you monitor it?

**Answer:** "Every task writes structured JSON logs with run ID, entity, File Drop date and row counts, plus one audit row in an `ops` table: rows read, written and quarantined, duration and status. dbt's `run_results.json` is loaded after each run. SQL alerts fire on job failure, quarantine rate, freshness (more than 26 hours without a File Drop) and failed tests, and each alert has a runbook."

**Impact:** Pending: alert count and time-to-detect in the drill.

**How I'd do it differently:** "A data observability tool (Monte Carlo, Elementary) for automatic anomaly detection on volume and distribution. It's worth it once there are hundreds of tables."

### How do you debug a slow query?

**Answer:** "Measure, then read the plan. Query profile first: which operator took the time, and how many files and bytes were read against how many were pruned. Then `EXPLAIN FORMATTED` for the physical plan: a broadcast versus a sort-merge join, missing partition filters. Then the Spark UI for skew: if the slowest task in a stage is 10 times the median, one key holds most of the rows. Then fix the cause: add a pruning predicate, cluster on the join key, broadcast the small side, or salt the skewed key."

**Impact:** Pending: the deliberately slow query's runtime before and after, and files pruned.

### How would this scale to terabytes?

**Answer:** "I'd start with sizing. Compressed Customer rows are about 37 bytes (E8), so 1 TB is roughly 25 to 30 billion rows, or about 2.7 GB a day if it builds up over a year (projected). That drives six changes:
1. **Incremental everywhere:** a full Silver rebuild shuffles 1 TB a day. Merging a 3-day lookback shuffles about 8 GB, roughly 125 times less (projected).
2. **File discovery:** directory listing slows down with millions of files. `cloudFiles.useNotifications` uses storage events instead, and `maxBytesPerTrigger` bounds each batch, so a 30-day backfill of about 80 GB runs in 8 batches of 10 GB.
3. **Layout:** liquid clustering on the merge and join keys, like `customer_unique_id`, so a `MERGE` skips files that can't match. Daily partitions only once each day is over about 1 GB, which 2.7 GB days are.
4. **Small files:** optimized writes, auto-compaction and scheduled `OPTIMIZE`.
5. **Skew:** AQE skew-join handling, and salting hot keys.
6. **Measure first:** rank models by dbt `execution_time`, and size the warehouse from evidence."

**Impact:** "The core pattern is measured: incremental beat a full reload 2.9 to 5 times at 91 files (E6), with cost that tracks one day, not history."

**Follow-ups:** *"Have you run it at that scale?"* "Not this project; it runs at about 200,000 rows on Free Edition. I measured the patterns that decide behaviour at scale and can show the arithmetic. I'd be upfront about that."

### How did you keep cost down?

**Answer:** "It costs $0 (E13). Design choices that would also matter on a paid platform: serverless, so no idle clusters; `availableNow` instead of an always-on stream, about 900 times less compute time per day (projected); incremental loads; slim CI, which builds only what changed; and small daily files to stay inside quotas."

## Behavioural questions

### "What's the hardest problem you've solved?"

**Situation:** "I needed every rerun of the pipeline to be safe. If a job fails halfway, the on-call engineer should be able to just rerun it, without knowing which step failed."

**Task:** "Prove idempotency end to end, not just in theory: rerunning any step on the same input must change nothing."

**Action:** "I traced every place where a rerun could create new state:
- **Ingestion:** Auto Loader's checkpoint guarantees each file is committed once, but only by path. I caught that my own change, timestamped file names, would give a regenerated day a new path and double Bronze. I made file names deterministic, from the business date.
- **Dedupe:** I made the ordering a total order, adding ingest time and file name after `updated_at`, because Spark breaks ties non-deterministically.
- **Gold:** keys are hashes of natural keys, so a rebuild gives every row the same key.
- **Tests at each seam:** a local Spark test runs the stream twice on a real Delta table, and dbt unit tests feed tied versions."

**Result:** "Four runs on the same file produced one Bronze write, 331 rows (E5). Gold stayed at 324 Customers with 324 unique keys. Incremental loading was 2.9 to 5 times faster than full reloads at 91 days, and it can't double-load."

*Replace or add to this as later work produces a harder story: SCD2 with late-arriving changes, or the slow-query diagnosis.*

### "Tell me about a time your tests gave you false confidence."

**Situation:** "I'd built a PR-to-production pipeline. The PR showed every check green, including slim dbt CI, and I was about to call it done."

**Task:** "Prove the dbt job had actually run against the warehouse, not just shown a green tick."

**Action:** "I opened the job's run, not just the check list. dbt had never run, for 3 separate reasons:
- **Cancelled runs:** editing the PR description fires an `edited` event, which joined the same concurrency group as the code run and cancelled it. The `edited` run skips dbt CI by design, and GitHub shows a skipped job as passing. I split the concurrency group by event type, so an edit can only cancel another edit.
- **A path bug:** the Python wrapper ran dbt from the `dbt/` directory but passed it the manifest path relative to the repo root. dbt would have looked in `dbt/state` and aborted. An automated review caught it before merge. I resolved the path to an absolute one and added a test that runs from a different directory.
- **An empty environment:** staging had been deployed but never run, so the source table didn't exist. A deploy creates infrastructure, not data. One bootstrap run of the deployed job, from the CLI, created it."

**Result:** "The next push ran dbt CI for real. It built 13 nodes in 51 s (E14). After merge, staging-to-prod ran in 5.2 minutes of machine time with 0 UI edits (E15), and the PR's schemas were dropped in 31 s (E16). The lesson I keep is that 'skipped' is not 'passed'. I check that a gate ran, not that it's green."

### "Tell me about a time a tool didn't behave as documented."

"Deploying with Databricks Asset Bundles, my dev schemas came out as `dbt_thomasjwrightmainbronze`, without the underscore, while the job name was correct. That broke the contract with dbt, which reads `dbt_thomasjwrightmain_bronze`. Rather than deploy and guess, I ran `bundle validate -o json` against throwaway copies of the config. It resolves every name without touching the workspace. Five experiments showed four rules: development mode always prefixes schemas, strips the prefix's trailing `_` for schemas but not jobs, falls back to `dev_<user>_` if the prefix is empty, and rejects any prefix without the username. One variable, `_` in dev and empty elsewhere, fixed it from identical YAML, and tests pin the naming for every target. The same week, the dbt task ignored my `profiles.yml`, because Databricks only reads it when no `warehouse_id` is set. I found that in the API reference, removed one line, and now one profile serves local, CI and the job."

### "What are you most proud of?"

"A SQL change goes from pull request to production with no UI edits. It's tested on real tables in its own schemas, staging runs the whole pipeline, I approve, and prod gets the exact commit staging tested, tagged so I always know what's live. Merge to prod tag took 12.4 minutes, 5.2 of them machine time (E15). Under it is the safety net: 13 CI gates, with mutation testing at 87.4%. Coverage only tells you a line ran; mutation testing tells you a test would notice if that line were wrong. When I first ran it, it exposed tests that executed code without checking it, and fixing them raised the score from 78.9% to 87.4%."

### "Tell me about an incident you handled."

**Situation:** "I'd just merged a rollback mechanism to production. The staging deploy failed 2 minutes 20 seconds later with `No module named 'analytics_platform'`, on a task that passed every local and CI test."

**Task:** "Keep prod safe, find why something green everywhere failed on the cluster, and fix it without bypassing the pipeline."

**Action:**
- **Containment:** "It was already done. Prod depends on staging, so it was skipped automatically, with 0 impact (E20)."
- **Diagnosis:** "The new task was the first job script to import our own package. Locally and in CI, `uv` installs the project, so the import worked. Databricks runs a job script as a loose file, with nothing installed."
- **Fix:** "I shipped the project as a wheel the bundle builds on every deploy, installed it in every Python task's environment, and added a test that fails if any task is missing it. I proved it with a real run in dev before merging."

**Result:** "Green 51 minutes after the failure, through the normal PR path. I then used the pipeline for a planned drill: a wrong-but-valid change ran in prod for 42 hours, and I restored it in 2 minutes 36 seconds (E18). The postmortem found 4 gaps: no value tests on Gold, no prod data-quality alerts, nobody able to read prod to verify a fix, and no branch rule on the prod environment. Each one now has an owner and a ticket."

### "Tell me about a mistake."

"I changed Silver to drop rows that failed validation, and the counts looked fine: 331 rows in, 324 Customers out. When I reconciled distinct Customers instead of rows, 326 went in and 324 came out. Two Customers' only rows were malformed, so they vanished from Gold entirely. Row counts hid it; key counts showed it. That's why bad rows now go to quarantine with a reason code, and why I reconcile on keys, not rows."

### "What would you do differently?"

- **Model the source as a separate system from day one:** my first generator ran inside the pipeline job and had to replay its whole history on every run. Splitting it out later meant rewriting both the generator and the job.
- **Pipeline state in pipeline-owned storage from day one:** my first checkpoints sat inside the source's landing zone, and moving a live checkpoint later needed a copy-based migration.
- **Contracts first:** I'd write the source data contracts before the first ingestion, not after, so drift handling is designed in, not retrofitted.
- **Key-level reconciliation from day one:** compare distinct keys in and out of each layer, not just rows.
- **Incremental Silver from the start:** building it full-refresh first made the slice quick, but the merge logic is the part that's hard to retrofit.
- **On a paid platform:** OIDC instead of client secrets, separate workspaces for prod, and system tables for cost and lineage.

## Questions to practise

- Walk me through the architecture. Where would it break first at 10x volume?
- Why dbt? Why not do everything in Spark? Where does dbt hurt?
- What happens if a job fails halfway and someone reruns it?
- How do you handle late-arriving data? Late-arriving dimension changes?
- How do you know Gold is correct? How do you reconcile it to the source?
- Merge vs append vs `insert_overwrite` for facts: which, and why?
- Partitioning vs liquid clustering vs Z-order?
- How do you handle a breaking schema change from a source?
- What's in your CI? Why mutation testing?
- What does slim CI compare against? Why not prod?
- How do you know prod runs exactly what staging tested?
- A required check is green but never ran. How would you notice?
- How do you roll back bad data, not just bad code?
- How do you secure PII? Who can see what?
- A query got 10 times slower overnight. What do you do?
- How much does it cost, and how would you reduce it?
- What's the hardest problem you solved? What would you do differently?
