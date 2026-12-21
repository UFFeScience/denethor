# Provenance queries: SQL, outputs and timings

Queries Q1 to Q12 on the Provenance Database, the support query Q10a and the count of the custom statistics, with
the output of each one and the measured query timings.

| Folder or file | Content |
| :--- | :--- |
| `sql/` | The 14 SQL commands. Each file starts with a comment header with the purpose, the description and the scope of the query; the command comes after the line `-- ==== SQL ====`. |
| `outputs/` | The output of each query, with the same name as the SQL file. |
| `timings/` | The query timings, in milliseconds. |
| `validate.py` | Reruns the 14 commands and compares each result with the saved output. |

The SQL code is the one published in the thesis, with the comments translated; that is why two names of common
table expressions are in Portuguese: `geracao_arquivo` ("file generation") in Q6 and `cpu_por_funcao_memoria`
("CPU by function and memory") in Q10.

## The database

The queries read the database in the final state: the dump of 2025-06-29 with the adjustments of `../adjustments/`
applied. That state is in `../final_state/pg_dump_final_state.backup`; to restore it into an empty database
(PostgreSQL 16 or newer):

```bash
createdb denethor
pg_restore --no-owner -d denethor ../final_state/pg_dump_final_state.backup
psql -d denethor -c "ANALYZE"
```

Control counts: 267 workflow executions (259 with activations), 23,672 activations, 1,833,234 rows in
`execution_file` and 1,437 files, all with SHA-256.

Part of the durations in this state are estimated, not measured: the input transfer of `maf_database_creator` on
AWS Lambda (the mean download time of the size range of each file in `file_metrics`; before the dump in groups 1 to
3, adjustment 02 in group 4), the transfers of the 38 executions on AWS EC2 (the mean of the same file in the Lambda
executions, adjustment 06) and, with them, `workflow_execution.duration` (adjustment 05). For example, Q7 gives
5,852.6 s for the EC2 execution with n = 100 (`we_id` 302), whose measured wall-clock time was 151.5 s. The measured
values are kept in the dump of 2025-06-29; the rules are in [../adjustments/README.md](../adjustments/README.md),
sections "The subtree cache in `maf_database_creator`" and "The transfer in EC2 executions".

## Queries and scopes

| Query | File in `sql/` and in `outputs/` | What it returns | Scope | Rows |
| :--- | :--- | :--- | :--- | ---: |
| Q1 | `Q01_files_produced_by_subtree_constructor` | files produced by `subtree_constructor` for the input `ORTHOMCL625` | reference execution | 5 |
| Q2 | `Q02_tree_constructor_duration` | duration of each activation of `tree_constructor` | reference execution | 5 |
| Q3 | `Q03_parameters_of_latest_executions` | function parameters by activity and configuration, with the most recent execution | 228 executions | 24 |
| Q4 | `Q04_tree_constructor_mean_duration_3_months` | mean duration of `tree_constructor` in the three months before the last activation, by configuration and in total | 228 executions | 7 |
| Q5 | `Q05_derivation_path` | data derivation path of `ORTHOMCL625` | reference execution | 36 |
| Q6 | `Q06_output_reuse` | outputs with the same content across executions | 228 executions; the reference range is the 30 with n from 60 to 100 | 4 |
| Q7 | `Q07_n_vs_workflow_time` | workflow makespan by number of input files (n) | 228 executions | 228 |
| Q8 | `Q08_activity_time_by_environment` | mean activation duration of each activity by environment | n = 100 (6 executions) | 24 |
| Q9 | `Q09_computation_vs_transfer` | computation and transfer by activity | n = 100 on AWS Lambda (5 executions) | 20 |
| Q10 | `Q10_cpu_speedup_by_function` | speedup of the activation execution time with the function memory | 190 executions on AWS Lambda | 20 |
| Q10a | `Q10a_cpu_by_function_and_n` | activation execution time by activity, n and memory | 190 executions on AWS Lambda | 320 |
| Q11 | `Q11_memory_used` | memory used by activity and configuration | 190 executions on AWS Lambda | 20 |
| Q12 | `Q12_cold_start` | cold starts by activity, configuration and n | 190 executions on AWS Lambda | 320 |
| custom statistics | `custom_statistics` | statistics that each activity records and the type of the values | whole database | 7 |

The scopes:

- **Reference execution**: `wetag_1745267033712` (`we_id` 140), of 2025-04-21, with five randomly drawn input files,
  on AWS Lambda with 128 MB.
- **228 executions**: `we_id` from 68 to 302, the four execution groups described in `../README.md`; 190 on AWS
  Lambda and 38 on AWS EC2.
- **n = 100**: `we_id` 293 to 297 (AWS Lambda, from 128 to 2048 MB) and 302 (AWS EC2).
- **Whole database**: the 259 executions with activations.

## Outputs

- Q1 to Q5: `.txt` files, the table printed by `psql` in the aligned format.
- Other queries: `.csv` files, with `;` as the field separator and a period as the decimal separator.

The timestamps are in the `America/Sao_Paulo` time zone.

## Timings

Measured on a local PostgreSQL 16 server with the complete database, with `LC_ALL=C psql -X` and `\timing`, one
connection per execution. After a warm-up round, which is discarded, each query is run five times; the query timing
is the mean of the five.

| File in `timings/` | Content |
| :--- | :--- |
| `query_timings_2026-09-23.csv` | The measurement: the five executions of each query (`t1` to `t5`), the mean and the median |
| `query_timings_2026-09-23_warmup.csv` | The warm-up round, discarded (on the first run, with a cold cache, Q5 took 619 ms) |
| `query_timings_2026-09-23_confirmation.csv` | A third round, for checking |
| `query_timings_2026-11-01.csv` | Q3, Q4 and Q6, measured again after the three started to filter `we_id` from 68 to 302 |

Mean time of each query, in milliseconds. Those of Q3, Q4 and Q6 come from `query_timings_2026-11-01.csv`; the
others, from `query_timings_2026-09-23.csv`.

| Q1 | Q2 | Q3 | Q4 | Q5 | Q6 | Q7 | Q8 | Q9 | Q10 | Q10a | Q11 | Q12 | custom statistics |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2.8 | 4.3 | 33.7 | 7.6 | 159.9 | 87.6 | 16.0 | 5.1 | 7.6 | 12.2 | 14.1 | 10.9 | 13.0 | 18.3 |

## How to check

With the database restored and `psql` installed:

```bash
python3 validate.py
```

The script uses the database `denethor`; another connection goes through the libpq variables (`PGHOST`, `PGPORT`,
`PGUSER`, `PGDATABASE`). It only reads the database. For each query, it compares the column names, the number of
rows and each value with the saved output. Two numbers match when `abs(x - y) <= 1e-9 * max(1, abs(x), abs(y))`:
the tolerance is absolute (10⁻⁹) for values below 1 and relative above; other values must be equal as text (`t` and
`f` match `True` and `False`). A result with the same rows in another order is reported as `ok*` and counts as a
match (exit code 0). Only the queries in `sql/` are run: an output without its SQL file is not checked. On the
database restored from `../final_state/`, the 14 queries match.
