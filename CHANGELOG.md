# Changelog

## V1.1 (2026-12-21)

Denethor runs scientific workflows on AWS Lambda, Amazon EC2 or the local machine, captures their provenance in a
relational database, exports it as W3C PROV and generates scheduling instances from the recorded executions.
V1.1 makes the published evaluation reproducible from the repository alone, without an AWS account, and
reorganizes the code, the database files and the documentation around that.

### Added

- **Provenance Exporter** (`src/denethor/exporter/`, `src/export_provenance.py`): the derivation path of a file,
  one activation or a whole workflow execution as a W3C PROV document, in PROV-N, PROV-JSON, PROV-XML, DOT or SVG.
- **Reproduction without AWS** (`scripts/reproduce.sh`, `docs/reproducing.md`): one command restores the published
  database, runs the 15 evaluation queries, exports a derivation path and generates a scheduling instance, and
  compares each result with the saved one.
- **The published database in its final state** (`database/final_state/`), with the adjustment scripts that lead
  to it from the dump of 2025-06-29 (`database/adjustments/`: what each one changes, why, the expected result and
  how to undo it), its schema (`database/schema.sql`, with a diagram in `docs/schema/`) and the evaluation queries
  with their outputs (`database/provenance_queries/`, `database/article_queries/`).
- **SHA-256 of every file.** Each `FILE_TRANSFER` log record carries `FileHash`; the importer stores it in
  `file.file_hash_code` (`NOT NULL`) and refuses a file already recorded with another hash.
  `database/file_hashes.csv` is the manifest of the 1,437 files of the published executions.
- **Import from the archived logs** (`src/import_provenance.py --offline`): the importer reads the logs saved under
  `resources/logs/`, in both layouts of the archive, without calling AWS. `scripts/verify_import_from_logs.sh`
  compares the result with the dump of 2025-06-29.
- **Import of failed executions**, recorded with their error.
- **A test suite that runs without AWS** (`python -m pytest`), with a scratch PostgreSQL server for the tests that
  need a database.
- **Data of the published executions:** the trees, subtrees and MAF databases (`resources/data/`) and the 38
  scheduling instances with their manifest (`resources/data/instance_files/phylotreeminer/`).
- `CITATION.cff`.

### Changed

- **Run scripts, one per provider,** with the same options (`--memory`, `--inputs`, `--inputs-from`, `--seed`,
  `--activities`, `--import`, `--dry-run`). The names are in the table below.
- **One workflow specification,** `conf/workflow_spec.json`, replaces the five JSON files of `conf/`.
- **Instance generator** rewritten as `src/denethor/instance_generator/`, with `src/generate_instances.py` as the
  script that generates and validates instances.
- **Importer.** Importing a run again writes nothing, because each row is looked up by its natural key; each
  activation is written in one transaction; and a log record that reaches CloudWatch in two copies is imported
  once (the source of the 642,400 duplicated rows of `execution_file` in the dump of 2025-06-29).
- **Database files** gathered under `database/`; they were in `scripts/sql/db_maintenance/`.
- **Lambda client of the run scripts:** it waits up to 960 s for each activation and sends each request once, so
  that no activation is invoked twice.
- **License:** GNU General Public License, version 3 or (at your option) any later version. V1.0 stated version 3.
  The ClustalW binaries keep their own license (`resources/libs/README.md`).
- **README** rewritten in full.

### Removed

- The synthetic instances, their generator and its document (`resources/data/instance_files/synthetic/`,
  `src/instance_modeling/synthetic/`, `docs/synthetic_instances.md`): Denethor generates instances from
  measured executions only.
- The earlier instance sets of `resources/data/instance_files/`.
- Nine documents of `docs/`: `denethor.md`, `repository_domains.md`, `2_aws_bucket.md`, `4_aws_ec2.md` and
  `5_aws_rds.md`, which the README now covers; `1_aws_setup.md`, replaced by a link to the AWS installation guide
  in the README; `local_setup.md` and `aws_commands.md`, which were outdated; and `process_lambda_zip.md`, a copy
  of a third-party article.
- The loose SQL files of `scripts/sql/`, the working notes at the root of the repository and in `scripts/aws/`,
  and the old test scripts.

### Names that changed since V1.0

| V1.0 | V1.1 |
| --- | --- |
| `src/run_workflow_on_aws_lambda.py` | `src/run_on_aws_lambda.py` |
| `src/run_workflow_on_aws_ec2_or_local.py` | `src/run_on_aws_ec2.py`, `src/run_locally.py` |
| `src/import_provenace_using_metadata_file.py` | `src/import_provenance.py` |
| `conf/provider.json`, `statistics.json`, `workflow.json`, `workflow_steps.json`, `workflow_steps_ec2.json` | `conf/workflow_spec.json` |
| `src/instance_modeling/` | `src/denethor/instance_generator/`, `src/generate_instances.py` |
| `scripts/sql/db_maintenance/` | `database/maintenance/`, `database/backup_29-06-2025/`, `database/migration_2025-06-30/` |
| `src/download_all_s3_files.py` | `scripts/aws/download_all_s3_files.py` |
| `docs/3_aws_lambda.md` | `docs/aws_lambda.md` |

### Notes on the published data

- The instances `I060` to `I100` replace those of V1.0, which were generated from the database with the
  duplicated rows of `execution_file` and were inconsistent
  (`resources/data/instance_files/phylotreeminer/README.md`).
- Part of the durations in the published database are estimates, not measurements. The README section
  "Reproducing the published results" says which ones; the measured values are kept in the dump of 2025-06-29.

### Getting started

- To reproduce the published results in about one minute, without an AWS account: `scripts/reproduce.sh`
  (README, "Reproducing the published results").
- The repository holds 3.5 GB of execution logs. The README section "Installation" shows how to clone without
  them.
- The known limitations of this release are listed in the README, and `CITATION.cff` says how to cite it.

## V1.0

The previous release.
