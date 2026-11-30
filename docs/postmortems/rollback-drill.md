# Postmortem: upper-case cities in prod Gold, and a staging deploy that couldn't import its own code

Blameless: this is about how the system let the mistake through and how we recovered, not who made it.

This covers 2 incidents from the Ticket 06 rollback drill ([#7](https://github.com/tomjwright/analytics-platform/issues/7)). Incident A was real and unplanned. Incident B was planned: a change that passes every test but is wrong.

## Summary

- **A, staging failure (28 Nov):** the merge of [#33](https://github.com/tomjwright/analytics-platform/pull/33) failed in staging after 2 min 20 s, because a new job task imported the project's own code, which Databricks didn't have installed. Prod was skipped automatically, so it was never affected. [#34](https://github.com/tomjwright/analytics-platform/pull/34) shipped the code as a wheel, and the next deploy went green 51 min after the failure.
- **B, bad data in prod (28 to 30 Nov):** [#35](https://github.com/tomjwright/analytics-platform/pull/35) upper-cased `city` in `dim_customer`. It passed all 13 CI checks and staging, was approved, and rewrote all 324 rows of `prod.gold.dim_customer`. The bad data was live for 41 h 58 min. The rollback workflow restored the table in 2 min 36 s from trigger to finish, with no UI edits, and a revert PR removed the code from `main`.

## Timeline

All times UTC.

| Time | Event |
|---|---|
| **Incident A** | |
| 28 Nov 07:05:25 | [#33](https://github.com/tomjwright/analytics-platform/pull/33) (rollback machinery) merged |
| 07:05:30 | [Deploy run 46119580093](https://github.com/tomjwright/analytics-platform/actions/runs/46119580093): staging starts |
| 07:07:50 | Staging fails: `record_gold_versions` raises `ModuleNotFoundError: No module named 'analytics_platform'`. Prod is skipped |
| 07:48:28 | [#34](https://github.com/tomjwright/analytics-platform/pull/34) (wheel packaging) merged |
| 07:51:59 | [Deploy run 46122888588](https://github.com/tomjwright/analytics-platform/actions/runs/46122888588): staging green |
| 07:56:43 | Prod green, tag `prod-2026-11-28-a5bf8c9`, the first release with `restore_gold` |
| **Incident B** | |
| 08:11:51 | [#35](https://github.com/tomjwright/analytics-platform/pull/35) (`upper(city) as city`) merged, after all 13 CI checks passed |
| 08:15:17 | [Deploy run 46124674638](https://github.com/tomjwright/analytics-platform/actions/runs/46124674638): staging green |
| 08:16:40 | Prod `customer_tracer` run `231215973485274` starts. `record_gold_versions` records `dim_customer` at version 2 |
| 08:18:43 | `dim_customer` version 3 written, with 324 upper-case rows |
| 08:18:59 | Prod green, tag `prod-2026-11-28-17929f4` |
| 30 Nov 02:14:00 | Detected and decided: [rollback run 46339588212](https://github.com/tomjwright/analytics-platform/actions/runs/46339588212) triggered with tag `prod-2026-11-28-a5bf8c9` and run `231215973485274` |
| 02:14:43 | Prod approval given, 43 s after the trigger |
| 02:16:18 | `RESTORE` committed: `dim_customer` version 4 = version 2 |
| 02:16:36 | Rollback workflow finished |
| by 02:34 | Verified in SQL: cities lower-case again, newest history entry is `RESTORE` |
| 02:50:33 | [#38](https://github.com/tomjwright/analytics-platform/pull/38) merged, reverting #35 on `main` |
| 02:53:59 | [Deploy run 46343351687](https://github.com/tomjwright/analytics-platform/actions/runs/46343351687): staging green, with lower-case cities rebuilt in staging |
| 02:58:44 | Prod green, tag `prod-2026-11-30-fc34d25`. Incident closed: 8 min 11 s from merging the revert to prod |

## Impact

- **Incident A:** none in prod, because `needs: staging` skipped the prod job. Staging's Gold was unchanged too, because dbt never ran. The cost was 51 min with no deploys possible, until the fix merged.
- **Incident B:** `prod.gold.dim_customer`, all 324 rows, was wrong for 41 h 58 min, from 08:18:43 on 28 Nov to 02:16:18 on 30 Nov. No other table changed: `ops.gold_versions` recorded 1 Gold table for the run.
  - **Who would have seen it:** a dashboard grouping by city would still have totalled correctly. A join on city to any table that uses Silver's lower-case standard would have matched 0 rows, and a filter like `city = 'sao paulo'` would have silently returned nothing.
  - **Staging:** `staging.gold.dim_customer` had the same defect. Rollback targets prod only, so staging stayed wrong until the revert's staging deploy rebuilt it.

## Root cause

**Incident A: why did the job fail in staging but pass on every laptop and in CI?**
1. `gold_versions.py` imports `analytics_platform.rollback`, and Databricks couldn't find that package.
2. A `spark_python_task` runs its file as a loose script, so nothing installs the repo as a package.
3. Locally and in CI, `uv` installs the project, so the import always worked there.
4. It was the first job file to import our own code. `bronze.py` and `customer_drops.py` only import the standard library and PySpark.
5. **System gap:** no check ran the job on Databricks before merge. The dev run that would have caught it was skipped, and PR CI only runs dbt, not the Python tasks.

**Incident B: why did a wrong transformation reach prod with every check green?**
1. `dim_customer` upper-cased `city`, but Silver standardises it to lower case.
2. Gold's tests check keys only: `unique` and `not_null` on `customer_key` and `customer_unique_id`.
3. Silver's unit tests prove Silver's casing, but nothing asserts that Gold keeps it.
4. Gold was treated as a pass-through of Silver, so its column values had no contract.
5. **System gap:** no test on Gold values, and no data-quality monitoring in prod. Detection relied on a person noticing.

**Two more gaps the drill exposed:**
- **No one could read prod to check a fix:** the bootstrap granted the prod principal access to `prod` and no humans, so verifying needed a manual read-only grant.
- **The `prod` environment has no deployment-branch rule:** anyone with write access could run `deploy.yml` from any branch and get the prod approval prompt.

## Recovery

**Incident A:** fix forward. [#34](https://github.com/tomjwright/analytics-platform/pull/34) added a `whl` artifact (`uv build --wheel`) to the bundle and `../dist/*.whl` to both jobs' `python_env`, plus `test_wheel_is_packaged`. It was proven in dev with `databricks bundle run customer_tracer -t dev` before merge.

**Incident B:** roll back the data, then revert the code.
1. Bad run and tags were found by hand: tags from `git ls-remote --tags`, the run ID by grepping the deploy log for its `gold_versions_recorded` JSON line: run `231215973485274`, bad tag `prod-2026-11-28-17929f4`, good tag `prod-2026-11-28-a5bf8c9`.
2. Rollback:
   ```bash
   gh workflow run rollback.yml -f tag=prod-2026-11-28-a5bf8c9 -f restore_run_id=231215973485274
   ```
   Approved in the `prod` environment. It redeployed the bundle from the good tag, then ran `restore_gold`, which executed `RESTORE TABLE prod.gold.dim_customer TO VERSION AS OF 2`.
3. A point-in-time restore was safe here, because no other prod run had written Gold since the bad one. Version 3 was the only write between versions 2 and 4. After later good runs, the right move would be to revert the code and rebuild from Bronze instead.
4. Verified as a read-only user:
   ```sql
   select city from prod.gold.dim_customer limit 5;   -- charqueada, sao jose dos campos, sao paulo, gravatal, sao sebastiao
   describe history prod.gold.dim_customer;           -- v4 RESTORE {"version":"2"}, by the prod principal, from job restore_gold
   ```
   `RESTORE` metrics: 1 file restored, 16,240 bytes, the same size as version 2.
5. Reverted the code on `main` ([#38](https://github.com/tomjwright/analytics-platform/pull/38), tag `prod-2026-11-30-fc34d25`), so the next merge can't redeploy `upper(city)`. Rollback only buys time; the revert is the fix.

## Actions

| Action | Catches | Owner | Ticket |
|---|---|---|---|
| Ship the project as a wheel, with a test that every Python task installs it | A | Tom | Done in [#34](https://github.com/tomjwright/analytics-platform/pull/34) |
| A value test on Gold: `city`, `state` and `zip_code_prefix` match Silver's standard form | B before merge | Tom | [#8](https://github.com/tomjwright/analytics-platform/issues/8), which rewrites `dim_customer` |
| Data-quality alerts in prod, including distribution checks on Gold columns, so detection takes 1 run, not 42 h | B after deploy | Tom | [#15](https://github.com/tomjwright/analytics-platform/issues/15) |
| `rollback.yml` checks its own result: fail unless the newest history entry is `RESTORE` and row counts match the restored version | Unverified recovery | Tom | [#15](https://github.com/tomjwright/analytics-platform/issues/15) |
| Read-only prod Gold access through an `engineers` group, granted in code. Replace the manual grant made during this drill | Verification needing a hand-made grant | Tom | [#16](https://github.com/tomjwright/analytics-platform/issues/16) |
| Allow only `main` to deploy to the `prod` environment | Unreviewed branches reaching prod | Tom | [#16](https://github.com/tomjwright/analytics-platform/issues/16) |
| Record the git SHA and `prod-*` tag in `ops.gold_versions` alongside `run_id`, so "undo release T2" is one lookup, not a search through deploy logs | Slow, manual search for the restore target | Tom | [#15](https://github.com/tomjwright/analytics-platform/issues/15) |
| Default `rollback.yml` to "latest": no tag redeploys the previous `prod-*` tag, and no run ID restores to before the latest prod run. Recovery becomes 1 click plus an approval | Typing IDs under pressure | Tom | [#15](https://github.com/tomjwright/analytics-platform/issues/15) |
| Run the bundle's Python tasks on Databricks in PR CI, not just dbt | A before merge | Tom | [#15](https://github.com/tomjwright/analytics-platform/issues/15) |
