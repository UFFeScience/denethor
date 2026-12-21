# Database of the measured executions

The PostgreSQL dump of **2025-06-29** is the primary source of all the workflow executions measured by Denethor
(AWS Lambda and AWS EC2). The database in its final state is that dump restored plus adjustments 01, 02, 03, 05, 06,
07, 08, 09, 10, 11 and 12 of `adjustments/` and the procedure of `maintenance/database_procs.sql`; `final_state/`
holds the dump of the database in that state, and `provenance_queries/`, the queries made on it. The CSV files of
`backup_29-06-2025/` are the export of the tables of the dump; the published scheduling instances were first
generated from them.

## Files

In this folder:

| File | Content |
| :--- | :--- |
| `backup_29-06-2025/` | The binary dump and the export of the tables as CSV (table below). |
| `adjustments/` | The scripts that take the restored database to the final state, with their own `README.md`: what each one does, why it exists, the expected result and how to undo it. |
| `final_state/` | `pg_dump_final_state.backup`: binary dump (`pg_restore`) of the database in the final state, produced with `pg_dump` 16 and `PGTZ=UTC`: `pg_dump` writes the `timestamp with time zone` columns (`start_time` and `end_time` of `workflow_execution` and `service_execution`) in the time zone of its session, so a dump made in another time zone has the same content in other bytes. `maintenance/dump_final_state.sh` produces it again in this way, after SQL that changes the final state. It has the 14 tables, the 7 views, the 11 sequences and the procedure `delete_execution_data` of `schema.sql`; every file has its SHA-256, and `file.file_hash_code` is `NOT NULL` (adjustment 03). Restoring the dump of 2025-06-29, applying the adjustments and loading `maintenance/database_procs.sql` leads to the same content, up to floating-point rounding (relative difference below 10⁻¹³), the application time recorded in `file_original_values` and the last values of three sequences (`execution_file_ef_id_seq`, `execution_statistics_es_id_seq` and `service_execution_se_id_seq`), which differ. |
| `provenance_queries/` | Queries Q1 to Q12, Q10a and the count of the custom statistics: SQL, outputs, query timings and a script that checks them, with their own `README.md`. |
| `maintenance/` | Creation DDL (`database_creation.sql`), views (`database_views.sql`), procedures (`database_procs.sql`), table copy (`database_backup.sql`), the restoration of the transfer of `maf_database_creator` in execution groups 1 to 3 (`update_ef_transfer_duration.sql`, with the rollback), which the dump already contains, and the script that produces the dump of `final_state/` again (`dump_final_state.sh`). |
| `migration_2025-06-30/` | Queries and outputs of the validation of the migration of the database from RDS to the current PostgreSQL, with their own `README.md`. |
| `file_hashes.csv` | The manifest of the SHA-256 of the 1,437 files of the database (`file_name;file_path;sha256`, in the order of the rows of adjustment 03, which is that of `file_id` except for four files): the values of adjustment 03, written with it by `adjustments/03_generate_file_hash_code.py`. The provenance import reads it for the logs written before release 1.1, whose transfer records have no `FileHash`. |
| `schema.sql` | The schema of the database in the final state, produced with `pg_dump --schema-only`: 14 tables, 7 views, 11 sequences and the procedure `delete_execution_data`, with a header that explains the views. |

In `backup_29-06-2025/`:

| File | Rows | Content |
| :--- | ---: | :--- |
| `pg_dump_29_06_2025.backup` | — | Full binary dump (`pg_restore`) |
| `workflow_execution.csv` | 267 | One row per workflow execution (`we_id`), with tag, dates and input list |
| `service_execution.csv` | 23,672 | One row per activation (`se_id`): duration, billed duration, initialization, memory, counts and durations of consumed and produced transfers |
| `execution_file.csv` | 1,833,234 | One row per (activation, file, transfer type), without the duplicated rows (section below) |
| `execution_file_duplicated_rows.csv` | 642,400 | The duplicated rows removed from the file above |
| `execution_statistics.csv` | 32,054 | Custom statistics per activation (for example, `tree_duration`) |
| `file.csv` / `file_metrics.csv` | 1,437 / 11,970 | Catalog of the files and transfer measurements by size |
| `provider.csv` / `provider_configuration.csv` | 3 / 6 | Providers and configurations (conf 1 to 5 = Lambda from 128 to 2048 MB; conf 6 = EC2) |
| `vm_configurations.csv` | 5 | VM panel of the instances (`t2.micro` to `m6i.8xlarge`, AWS price in `sa-east-1`; see `docs/vm_pricing_note.md`) |
| `workflow.csv` / `workflow_activity.csv` / `statistics.csv` / `bucket_ranges.csv` | 1 / 4 / 9 / 3 | Support tables |

## Execution groups (ranges of `we_id`)

| Group | `we_id` | Content | Dates |
| :--- | :--- | :--- | :--- |
| tests | 1–65 | Exploratory executions, outside the groups (38 executions, 30 of them with activations) | 2025-03-05 to 2025-04-16 |
| — | 66 | n = 201, only `tree_constructor` and `subtree_constructor`, Lambda of 512 MB: produced the 795 subtrees of the dataset | 2025-04-17 |
| 1 | 68–134 | The first n files, n from 2 to 50; Lambda (conf 1 to 5) and EC2 (conf 6) | 2025-04-17 and 2025-04-18 |
| 2 | 135–200 | n randomly drawn files, n from 2 to 50; same | 2025-04-21 and 2025-04-22 |
| 3 | 201–267 | n randomly drawn files, n from 2 to 50; same | 2025-04-22 to 2025-04-24 |
| 4 | 269–302 | The first n files, n from 60 to 100: Lambda (2025-04-25 and 2025-04-26) and EC2 (2025-06-09) | 2025-04 to 2025-06 |

The directories of `resources/logs/` call the groups `run_1…` to `run_4…`. The scheduling instances with n from 2 to
50 come from groups 1 to 3; those with n from 60 to 100, from group 4.

## The duplicated rows of `execution_file`

The `execution_file` table of the dump has **642,400 duplicated rows** (25.95% of the 2,475,634):

| | |
| :--- | :--- |
| Multiplicity | always exactly **2×** (no group with 3 or more) |
| `transfer_duration` of the copies | **identical in 642,400/642,400**: the removal is lossless |
| Scope | only **`we` 280–297**, only **`activity_id = 3`**, only **`transfer_type = 'consumed'`** |
| Affected activations | 1,560 |
| Grouping key | `(se_id, file_id, transfer_type)` |

In `execution_file.csv`, the surplus row of each pair (the one with the larger `ef_id`) is in
`execution_file_duplicated_rows.csv`, with the same header; the file has no repetition of the key. The union of the
two files reconstitutes the table of the dump, with the 2,475,634 `ef_id`. The SHA-256 of the `execution_file.csv`
exported from the dump, before the separation, is `eeecfecc2a3a1101ed7512fe3772d6e332ed106504935ae218e73858d6a0deae`.
In the database, adjustment 01 makes the same separation (table `execution_file_duplicates_removed`, which
adjustment 11 removes from the final state).

Since the copies have the same duration, whoever deduplicates by `(se_id, file_id, transfer_type)` gets the same
result with the file without duplicates. A mean of `transfer_duration` without deduplication gave double weight to
the affected activations.

## The tables of the final state

| Tables | Role |
| :--- | :--- |
| `provider`, `provider_configuration`, `workflow`, `workflow_activity`, `workflow_execution`, `service_execution`, `file`, `execution_file`, `statistics`, `execution_statistics` | The provenance model: what was executed, where, with which configuration, which files each activation read and wrote and the recorded statistics. |
| `vm_configurations`, `bucket_ranges` | Parameters of the instance generator: the panel of five VMs (slowdown factor, cost per second, storage, bandwidth) and the storage price ranges. |
| `file_original_values` | The size of the 201 input files as the functions read them (adjustment 03); `file.file_size` has the size of the repository copy, the same one as the hash. The instance generator uses the first. |
| `file_metrics` | The download and upload measurements of the `src/file_metrics` utility. The two views that summarize them by file size range (`vw_file_metrics_transfer_duration` and `vw_file_metrics_transfer_rate`) are defined in `src/file_metrics/database/views.sql` and are not part of the final state. |

The quarantine tables, the original-values tables and the control columns that the adjustments create
(`original_values`, `updated_*`) exist while the adjustments are applied and are removed by adjustment 11. The
measured values remain in the dump of 2025-06-29. Adjustment 12 translates into English the text values that the
previous adjustments wrote in Portuguese: the codes of `workflow_execution.info` in 15 test executions,
`file_original_values.reason` and one text of `vw_function_catalog`.

## The views of the final state

| Views | Role |
| :--- | :--- |
| `vw_task`, `vw_service_execution_task` | The task: an activity applied to a set of input files that produces a set of output files. Every activation with the same activity, the same input list and the same output list is an execution of the same task. The instance generator reads both. |
| `vw_service_execution_files_agg` | For each activation and transfer type, the count and the ordered list of the files. The two task views are built on it. |
| `vw_file_type` | Dynamic files (produced by some activation) and static files (only consumed). |
| `vw_function_catalog` | The function catalog: each activity with each provider configuration in which it was executed, the function name, the handler, the log group and the number of activations. |
| `vw_file`, `vw_execution_file_detail` | The `file` table with a display name (in the `mafdb_<sha256>.json` dictionaries, the first eight hexadecimal digits of the hash) and one row per activation, file and transfer type with the activity, the execution and the provider resolved. Query Q5 reads the second. |

Adjustment 11 removes three convenience views of the development period, which no query, export or instance generation
reads: `vw_service_execution_detail`, `vw_file_metrics_transfer_duration` and `vw_file_metrics_transfer_rate`.

## The CSV files and the dump

The 13 tables of the dump have the same number of rows in the CSV files (in `execution_file`, adding the two files).
As for the content, the CSV export corrupted every column that contains double quotes, replacing `"` with `'"`:

| Table | Column | Affected rows |
| :--- | :--- | ---: |
| `service_execution` | `original_values` | 6,155 (none of the non-empty ones is valid JSON) |
| `workflow_execution` | `input_list`, `runtime_data` | 267 (all) |
| `statistics` | `statistics_description` | 2 |

In the dump these columns are intact; whoever needs them should read them from the dump.

The CSV files portray the dump, not the database in the final state: they do not have the adjustments of
`adjustments/`. For example, in the adjusted database the EC2 activations have a non-zero transfer (adjustment 06)
and `workflow_execution.duration` is the reconstructed makespan (adjustment 05); in the CSV files, they do not.
The published scheduling instances were first generated from these CSV files, with the transfer times reconstructed
at generation time; for this reason the folder does not move and the CSV files are not re-exported from the
adjusted database.

## Caveats

- In group 4, the EC2 executions took place six weeks after the Lambda executions (2025-06-09 and
  2025-04-25 to 2025-04-26).
- The test executions (`we` 1–65) do not enter the scheduling instances.
