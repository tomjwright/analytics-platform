# analytics-platform

A customer analytics platform: daily source files land in a volume, Auto Loader ingests them to Bronze, and dbt builds Silver and Gold. Databricks Asset Bundles deploy it, and GitHub Actions test and promote it from staging to prod.

## Repository layout

```text
src/
  analytics_platform/     the pipeline
    ingestion/            Bronze: Auto Loader from the landing volume
    operations/           Gold version records and rollback
    delivery/             helpers the CI/CD workflows call
  source_system/          a simulated upstream system; the pipeline only reads the files it writes
dbt/                      Silver and Gold models, tests and macros
resources/
  pipeline/               the pipeline's jobs (*_job.yml) and storage (storage.yml)
  source_system/          the simulated upstream's own job and storage
databricks.yml            the bundle: targets dev, staging and prod
tests/                    mirrors src/, plus dbt/ (macros) and bundle/ (YAML and workflow contracts)
docs/                     ADRs, the interview log and postmortems
```
