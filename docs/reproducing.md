# Reproducing the published results

This page shows how to check the published results against the data in this repository. No AWS account is
needed: everything runs on the provenance database that the repository distributes.

## What is reproduced

| Step | Component | What is compared |
| :--- | :--- | :--- |
| 1 | Provenance database | The dump of the database in its final state (`database/final_state/`) is restored into a new database. |
| 2 | Queries | The 15 queries of `database/thesis_queries/` and `database/article_queries/` run again, and each result is compared with the saved output: column names, number of rows and every value (numbers to within 10⁻⁹, as described in [database/thesis_queries/README.md](../database/thesis_queries/README.md); the same rows in another order count as a match, marked `ok*`). |
| 3 | Provenance Exporter | The derivation path of the input file `ORTHOMCL625` in the execution `wetag_1745267033712` is exported as PROV-N and compared, byte by byte, with `database/article_queries/outputs/derivation_path_ORTHOMCL625.provn`. |
| 4 | Instance generator | The scheduling instance of the two-file input set (Lambda executions 68 to 72 and EC2 execution 124) is generated and compared, byte by byte, with `resources/data/instance_files/phylotreeminer/I002_T7_C5_D18_VM5.txt`. |

## Requirements

- PostgreSQL 16 or newer: a running server and the client tools `createdb`, `pg_restore` and `psql`. Your
  user must be allowed to create a database.
- Python 3.10 with the packages of `requirements.txt` ([installation](../README.md#installation)).

The connection follows the libpq variables (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`). With a local server and
your own user, none of them needs to be set.

## Running

From the root of the repository:

```bash
scripts/reproduce.sh
```

The script creates the database `denethor_reproduction`, runs the four steps and stops at the first one that
fails. It takes about one minute. The output ends like this:

```text
== 1. Provenance database: denethor_reproduction
restored from database/final_state/pg_dump_final_state.backup
workflow executions: 267
task executions: 23672
files: 1437
== 2. Queries
...
the 15 queries match the saved outputs
== 3. Provenance Exporter: derivation path of ORTHOMCL625 in wetag_1745267033712
the document matches the saved one
== 4. Instance generator: I002_T7_C5_D18_VM5
the instance matches the published one
== All four steps reproduced
```

| Option | Meaning |
| :--- | :--- |
| `--database NAME` | Name of the database to create (default: `denethor_reproduction`). |
| `--reuse` | Use the database if it already exists. Without it, the script stops when the database exists, so that it never writes over one. |
| `--output DIR` | Where the exported document and the generated instance are written (default: `.tmp/reproduction`). |

Set `PYTHON` to use another interpreter, for example `PYTHON=.venv/bin/python scripts/reproduce.sh`. The database
stays in place at the end, so that you can query it; remove it with `dropdb denethor_reproduction`.

## The same steps by hand

```bash
# 1. Restore the database in its final state
createdb denethor_reproduction
pg_restore --no-owner --no-privileges -d denethor_reproduction database/final_state/pg_dump_final_state.backup
psql -d denethor_reproduction -c "ANALYZE"

# 2. Run the queries and compare each result with the saved output
PGDATABASE=denethor_reproduction python3 database/thesis_queries/validate.py \
    database/thesis_queries database/article_queries

# 3. Export the derivation path of ORTHOMCL625 and compare it with the saved document
PYTHONPATH=src python src/export_provenance.py --file ORTHOMCL625 --execution wetag_1745267033712 \
    --dsn postgresql:///denethor_reproduction --output ORTHOMCL625.provn
cmp ORTHOMCL625.provn database/article_queries/outputs/derivation_path_ORTHOMCL625.provn

# 4. Generate the instance of the two-file input set and compare it with the published one
PYTHONPATH=src python src/generate_instances.py 68-72 124 \
    --dsn postgresql:///denethor_reproduction --output-dir out
cmp out/I002_T7_C5_D18_VM5__fx68-72__vm124.txt \
    resources/data/instance_files/phylotreeminer/I002_T7_C5_D18_VM5.txt
```

## Where the database comes from

The database in its final state is the dump of the database as recorded (`database/backup_29-06-2025/`) with the
adjustment scripts of `database/adjustments/` applied in order and the procedure of
`database/maintenance/database_procs.sql` loaded after them. Each script states what it changes, why, the result
it must print and how to undo it ([database/adjustments/README.md](../database/adjustments/README.md)).
Restoring the first dump, applying the scripts and loading the procedure leads to the content of the final-state
dump, up to floating-point rounding (relative difference below 1e-13), the application time recorded in
`file_original_values` and the last values of three sequences (`execution_file_ef_id_seq`,
`execution_statistics_es_id_seq` and `service_execution_se_id_seq`), which differ.

The schema of the final state is in [database/schema.sql](../database/schema.sql): the ten tables of the
provenance model, two tables with the parameters of the instance generator (`vm_configurations` and
`bucket_ranges`), `file_original_values` and `file_metrics`, seven views and the procedure `delete_execution_data`.
An empty database with the same tables, views and procedure, except `file_metrics`, is created by
`database/maintenance/database_creation.sql`, `database_views.sql` and `database_procs.sql`.

## If a step fails

- **Step 1 stops with "already exists".** A database with that name is on the server. Choose another name with
  `--database`, or pass `--reuse` to use it as it is.
- **`pg_restore` reports `transaction_timeout`.** The client tools are newer than the server. The message is
  harmless and the script goes on; any other restore error stops it and is printed.
- **Step 2 reports `DIFFERS`.** The line names the query and the first difference. A query marked `ok*` returned
  the same rows as the saved output in another order, and counts as a match.
- **Steps 3 and 4 cannot import a module.** The packages of `requirements.txt` are missing from the interpreter
  in use; set `PYTHON` to the one of your virtual environment.
