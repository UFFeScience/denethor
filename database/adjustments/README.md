# Adjustments of the Provenance Database after restoring the dump

Scripts that take the database restored from `backup_29-06-2025/pg_dump_29_06_2025.backup` to the final state, the
one of the thesis queries. Each script runs in one transaction, preserves what it changes (quarantine table,
original-values table or `original_values`) and ends with a check; the "How to undo" column of the table below
summarizes the reversal. Adjustments 01, 02, 03, 05, 06, 07, 08, 09, 10, 11 and 12 make up the final state; 04 is
not part of it. Adjustment 11 removes the working tables and columns that the previous ones create and three
convenience views; adjustment 12, the last one, translates into English the text values that the previous ones
wrote in Portuguese.

## Order of execution

First, restore the dump into an empty database (PostgreSQL 16 or newer) and update the planner statistics; without
`ANALYZE`, adjustments 02 and 06 are much slower:

```bash
createdb denethor
pg_restore --no-owner --no-privileges -d denethor ../backup_29-06-2025/pg_dump_29_06_2025.backup
psql -d denethor -c "ANALYZE"
```

Then, from this folder:

```bash
psql -d denethor -v ON_ERROR_STOP=1 -f 01_post_restore_adjustments.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 02_transfer_reconstruction_run4.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 03_fill_file_hash_code.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 06_transfer_reconstruction_ec2.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 05_makespan_reconstruction.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 07_vcpu_proportional_to_memory.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 08_mark_incomplete_executions.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 09_normalize_old_format_statistics.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 10_vm_cost_per_second.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 11_drop_working_tables_columns_and_views.sql
psql -d denethor -v ON_ERROR_STOP=1 -f 12_translate_text_values.sql
psql -d denethor -v ON_ERROR_STOP=1 -f ../maintenance/database_procs.sql
```

The last command is not an adjustment: it creates the procedure `delete_execution_data`, which the final-state dump
has and the dump of 2025-06-29 does not, and changes no row. With it, the schema of the database is that of
[`../schema.sql`](../schema.sql).

- 05 comes after 06 because it recalculates the makespan from the activations that 02 and 06 adjust.
- 01 runs only on the freshly restored dump, before 07: it creates `vw_function_catalog` with the column `cpu`,
  which 07 renames to `vcpu`. Run after 07, it fails, and the whole transaction is undone.
- The others are written so that a new run, in the same order, changes nothing: each `UPDATE` only touches rows
  still in the original state, and 05 always recalculates from the measured value.
- 07 requires an exclusive lock on `provider_configuration`: if another session keeps a transaction open on the
  table, the script gives up after 15 s (`lock_timeout`) and nothing is changed.
- After 11, the undo of 01, 02, 05, 06, 07, 09 and 10 stops with an error in that database, because it reads the
  tables and columns that 11 removes: to check or undo an adjustment, stop before 11. Running these scripts again
  after 11 does not take the database back either. 01, 02, 05 and 06 stop with an error, because a column they read
  no longer exists, and the whole transaction is undone. 07, 09 and 10 end with code 0 and change no row of the 14
  tables, but they recreate their working tables (`provider_configuration_original_values`,
  `execution_statistics_original_values`, `execution_statistics_partial_removed` and
  `vm_configurations_original_values`, in which 10 records the costs already adjusted as the original ones), and 07
  recreates `vw_function_catalog` with the Portuguese text that 12 translated. After such a run, running 11 and then
  12 again brings back the schema of `../schema.sql` and the same content; for anything else, restore the dump.
- 12 is the last one and only rewrites text. After it, a new run of 08 aborts without changing anything (the 15
  executions already have another text in `info`), and a new run of 03 changes nothing.
- 04 is entirely commented out and is not part of the sequence (section "Adjustment 04").

## The scripts

> The table is in numeric order; apply the scripts in the order of the block above. Run before 06, 05 ends without
> error but prints 190 reconstructed executions instead of 228 and leaves `workflow_execution.duration` of the 38 EC2
> executions at the measured value; running 05 again after 06 corrects it.

| Script | What it does | Expected result | How to undo |
| :--- | :--- | :--- | :--- |
| `01_post_restore_adjustments.sql` | (1) Timeout of the Lambda configurations = 900 s: the dump has the nominal values of the former `conf/provider.json` (30, 45 and 300 s), and what was deployed was the AWS maximum (there are activations of `maf_database_creator` at 128 MB with 91.7 s without error). (2) Removes the 642,400 duplicated rows of `execution_file` (pairs identical in `se_id`, `file_id` and `transfer_type`, all of `maf_database_creator` on Lambda, `consumed`, `we` 280–297), keeping the one with the larger `ef_id` of each pair in `execution_file_duplicates_removed`. (3) Creates the views `vw_file`, `vw_execution_file_detail` and `vw_function_catalog` (definitions also in `../maintenance/database_views.sql`). | 5 configurations adjusted; 642,400 duplicates kept and removed; `execution_file` with 1,833,234 rows, no duplicated group and no activation with `consumed_files_count` different from its `consumed` rows. | `INSERT INTO execution_file SELECT * FROM execution_file_duplicates_removed`; timeout back to 30, 45, 300, 300 and 300 s; `DROP VIEW` of the three views. |
| `02_transfer_reconstruction_run4.sql` | Restores the input transfer of `maf_database_creator` in the Lambda executions of group 4 (`we` 269–275 and 280–297, n = 60 to 100; 2,000 activations, 780,000 rows of `execution_file`) with the rule that the dump already has applied to groups 1 to 3 (section "The subtree cache"). Has a simulation block with `SELECT` only. | `UPDATE 780000 / 0 / 2000 / 2000`; check `2000 / 0 / 0 / 0 / 0`; totals `6155 / 0`. Per `se_id`, the result coincides with the reconstruction of group 4 in the published scheduling instances (maximum difference of 1.5e-11 ms). | Undo 05 first (its block), then the commented block at the end of the script (uses `original_values`), then rerun 05. Undone the other way round, 05 stops at its check, because the 25 executions of group 4 keep the reconstructed makespan without an adjusted activation; undo 05 and rerun it. |
| `03_fill_file_hash_code.sql` (generated by `03_generate_file_hash_code.py`) | (1) `file.file_hash_code` = SHA-256 of the bytes of each of the 1,437 files, read from `resources/data` (LF line ending): the inputs, trees and subtrees, and the 240 `mafdb` of `resources/data/mafdb_files/`. These were regenerated locally with the code of activities 3 and 4 (`local_maf_runner.py`, in this folder) for each set of inputs of `workflow_execution.input_list`, with the same name and size as in the database; `--regenerate-mafdb` repeats the regeneration (about 30 minutes) and stops if a file differs from the one in the repository. (2) `file.file_size` of the 201 inputs becomes the size of the LF version (S3 had the CRLF copy, 9,187 bytes more in total); the previous value is kept in `file_original_values`. (3) After the check, in the same transaction, it stops if a file is left without a hash and makes `file_hash_code` `NOT NULL`. The SQL is regenerated with the `.py`, from the root of the repository; the `.py` also writes `../file_hashes.csv`, the manifest with the same 1,437 hashes (`file_name;file_path;sha256`), which the provenance import reads for the logs without `FileHash`. | `INSERT 0 201 / UPDATE 1437`; check `1437 / 0 / 0 / 201 / 201 / 1231`; `DO / ALTER TABLE`. In a new run, `INSERT 0 0 / UPDATE 0`, the same check and `DO / ALTER TABLE`. | Commented block at the end of the script: it starts with `DROP NOT NULL` and uses `file_original_values`. |
| `04_discount_creator_local_copy.sql` (generated by `04_generate_local_copy_discount.py`) | Not applied (section "Adjustment 04"). | — | — |
| `05_makespan_reconstruction.sql` | In the 228 executions of groups 1 to 4 (190 Lambda and 38 EC2), keeps the measured wall-clock time in `workflow_execution.original_values` and recalculates `duration` = measured + Σ(`duration` − original `duration`) of the activations adjusted by 02 and 06. The activations are invoked in series, so what enters the activation enters the wall-clock time. Flag `updated_duration`; `end_time` does not change. | `UPDATE 0 / 228 / 228`; check `228 / 0 / 0 / 0`; `DO`. In a new run, `UPDATE 0 / 0 / 228`, the same check and `DO`. If one of the last three numbers of the check is not 0, the script stops with an error and changes nothing. | Commented block at the end of the script (uses `original_values`). |
| `06_transfer_reconstruction_ec2.sql` | In the 38 EC2 executions (3,731 activations, four activities), restores in `execution_file.transfer_duration` (`consumed` and `produced`, 297,009 rows) the mean of the same file and type in the Lambda activations of `we` 68–302, adds download and upload to `duration` (`billed_duration` = `CEIL`), keeps the originals in `original_values` and marks `updated_consumed_duration`, `updated_produced_duration` (new column), `updated_duration` and `updated_billed_duration` (section "The transfer in EC2 executions"). | Check `297009 / 297009 / 0`; `UPDATE 3731 / 297009 / 3731 / 3731`; check `3731 / 0 / 0 / 0 / 0`. | Undo 05 first (its block), then the commented block at the end of the script, then rerun 05. Undone the other way round, 05 stops at its check, because the 38 EC2 executions keep the reconstructed makespan without an adjusted activation; undo 05 and rerun it. |
| `07_vcpu_proportional_to_memory.sql` | `provider_configuration.cpu` (integer, 1 in the six configurations) becomes `vcpu numeric(5,3)`. On AWS Lambda the CPU is allocated in proportion to memory, with 1 vCPU at 1,769 MB; the script writes vCPU = memory/1,769 in the Lambda configurations (0.072, 0.145, 0.289, 0.579 and 1.158) and keeps 1 on EC2 (`t2.micro`). Keeps the originals in `provider_configuration_original_values` and recreates `vw_function_catalog`, which depends on the column. `../maintenance/database_creation.sql`, `../schema.sql` and the SQLAlchemy model use `vcpu`. | `INSERT 0 6 / UPDATE 5`; the check lists the six configurations with the values above and the original 1. | `UPDATE provider_configuration pc SET vcpu = o.vcpu FROM provider_configuration_original_values o WHERE o.conf_id = pc.conf_id` (and, if needed, the old type and name of the column). |
| `08_mark_incomplete_executions.sql` | Writes in `workflow_execution.info` a code with the number of recorded activations, in the 15 test executions (2025-03 and 2025-04, outside the groups) in which the workflow was not imported in full: `SEM_INVOCACAO` (47); `NAO_IMPORTADA` (1, 2, 3 and 5: only `tree_constructor` invoked; 17, 20 and 59: the four activities); `IMPORTACAO_INCOMPLETA` (18: 15 of 16 activations, the aggregator invoked without a log); `ETAPAS_PARCIAIS` (4, 6 and 7: only `tree_constructor`; 65 and 66: `tree_constructor` and `subtree_constructor`, 66 with the 201 inputs, which produced the 795 subtrees); `ESTATISTICAS_NAO_IMPORTADAS` (57: 7 activations without any statistic). The diagnosis comes from `runtime_data`, which keeps the `request_id` of each invoked activity; `service_execution` only has the activation whose log was imported. The script counts the activations on the spot and aborts if anything diverges from what is expected. The times missing in executions 18 and 57 are not estimated. Adjustment 12 turns these codes into English. | `UPDATE 15`; check `15 / 8 / 7 / 259`. The counts of the database do not change (259 executions with activations, 23,672 activations). | `UPDATE workflow_execution SET info = NULL` in the 15 executions (commented block at the end of the script). |
| `09_normalize_old_format_statistics.sql` | In the test executions from 2025-03-06 to 2025-04-04 (`we` 8–45; 20 of them with activations), brings the custom statistics to the current format (the `statistics` of each activity in `conf/workflow_spec.json`): (1) the 109 `tree_duration` recorded by `subtree_constructor` become `subtree_duration` (it is the same timer: in the executions of group 1 with the same input and the same memory, `subtree_duration` is close, for example 14.0 and 14.1 ms); the previous `statistics_id` is kept in `execution_statistics_original_values`; (2) the 218 `max_maf_partial` and `maf_database_partial` of `maf_database_creator`, statistics that the current format does not have and that are all without a value, go to the quarantine `execution_statistics_partial_removed`. Rows 4 and 5 of the `statistics` catalog stay. With this, the whole database has the same seven (activity, statistic) pairs as the current format. No thesis query reads these executions. | `INSERT 0 109 / UPDATE 109 / INSERT 0 218 / DELETE 218`; check `0 / 0 / 109 / 218 / 7`. | Commented block at the end of the script. |
| `10_vm_cost_per_second.sql` | `vm_configurations.cost` (AWS on-demand price in `sa-east-1`, in dollars per second) becomes the quotient of the price per hour by 3,600, with ten decimal places. The dump has VMs 1 to 4 with five significant digits (0.0000051670, 0.0000206670, 0.0000826720 and 0.0001653330; that of VM 3 is 16 × that of VM 1), and the scheduling instances in use have the quotient (0.0000051667, 0.0000206667, 0.0000826667 and 0.0001653333). With the adjustment, the instance generator (`src/denethor/instance_generator/`) writes the same VM block as these instances. Keeps the costs of the dump in `vm_configurations_original_values`. `cpu_slowdown`, `storage` and `bandwidth` do not change, and no query of `../provenance_queries/` reads the table. | `INSERT 0 5 / UPDATE 4`; the check lists the five VMs with the new cost, that of the dump and the price per hour (0.0186, 0.0744, 0.2976, 0.5952 and 2.4480). In a new run, `INSERT 0 0 / UPDATE 0`. | `UPDATE vm_configurations v SET cost = o.cost FROM vm_configurations_original_values o WHERE o.vm_id = v.vm_id`. |
| `11_drop_working_tables_columns_and_views.sql` | Removes what the adjustments created for checking and reversal and that is not provenance of the executions: the tables `execution_file_duplicates_removed` (01), `execution_statistics_partial_removed` and `execution_statistics_original_values` (09), `provider_configuration_original_values` (07) and `vm_configurations_original_values` (10), and the columns `original_values`, `updated_duration`, `updated_billed_duration`, `updated_consumed_duration` and `updated_produced_duration` of `service_execution` and `original_values` and `updated_duration` of `workflow_execution` (02, 05 and 06). No view, query, export or instance generation reads them. It also removes three convenience views of the development period, in the same situation: `vw_service_execution_detail`, `vw_file_metrics_transfer_duration` (read by 02) and `vw_file_metrics_transfer_rate`; the last two remain defined in `src/file_metrics/database/views.sql`. What stays are `file_original_values` (03), which the instance generator reads, `file_metrics` and seven views. | 14 tables and 7 views in the `public` schema; the check returns no rows. In a new run, nothing changes (`IF EXISTS`). | There is none in that database: restore the dump of 2025-06-29 and apply adjustments 01 to 10. |
| `12_translate_text_values.sql` | Translates into English the three text values that the previous adjustments wrote in Portuguese; no query, export or code reads them, so no result changes. (1) The codes of `workflow_execution.info` (08; 15 executions): `SEM_INVOCACAO` → `NOT_INVOKED`, `NAO_IMPORTADA` → `NOT_IMPORTED`, `IMPORTACAO_INCOMPLETA` → `INCOMPLETE_IMPORT`, `ETAPAS_PARCIAIS` → `PARTIAL_ACTIVITIES` and `ESTATISTICAS_NAO_IMPORTADAS` → `STATISTICS_NOT_IMPORTED`, with the detail after the colon; the number in parentheses stays. (2) `file_original_values.reason` (03; 201 rows, one value). (3) The text of the column `invocation` of `vw_function_catalog` for the executions on EC2 (01 and 07), which becomes `local executor on the instance (invoker_local)`; the view keeps the same columns. Scripts 01, 03, 07 and 08 keep their Portuguese text: they are the record of what was applied. | `UPDATE 15 / UPDATE 201 / CREATE VIEW`; the check returns no rows. In a new run, `UPDATE 0 / UPDATE 0 / CREATE VIEW`. | Commented block at the end of the script (the inverse mapping). |

## The subtree cache in `maf_database_creator` (02 and 05)

In execution groups 1 to 4 (directories `run_1…` to `run_4…` of `resources/logs/`), the 795 subtrees were embedded in
the deployment package of the function `maf_database_creator` (copy of the package in
`src/lambda/local_cache_code_backup/`, folder `subtree_files/`). The deployed handler had its own copy of
`handle_consumed_files` with the branch "already exists in local path", which copies the file from the package to
`/tmp` and records `TransferDuration: 0`. Consequences in the database:

- All the Lambda activations of `maf_database_creator` of groups 1 to 4 were recorded with
  `consumed_files_transfer_duration = 0` and `execution_file.transfer_duration = 0` in the `consumed` rows. In the
  test executions (`we` 8–64, until 2025-04-16) the function still downloaded the subtrees, and the measured
  download is in the database.
- In groups 1 to 3 (4,155 activations), `../maintenance/update_ef_transfer_duration.sql` restored the transfer
  before the dump: for each consumed file, the mean of the size range in `file_metrics` (download measured by a
  Lambda function of 128 MB, `src/file_metrics/lambda/`, view `vw_file_metrics_transfer_duration`), added to
  `consumed_files_transfer_duration`, `duration` and `billed_duration` (`CEIL`); the measured values are kept in
  `service_execution.original_values`, and the `updated_*` flags mark the rows (until adjustment 11, which removes
  these columns).
- 02 applies the same rule to group 4. With it, the 6,155 Lambda activations of `maf_database_creator` of groups 1
  to 4 are in the same regime: measured duration plus estimated download.

Effect of 02 (means per activation of `maf_database_creator`, in ms; Δ GB-s per execution):

| n | 128 MB: measured → adjusted | 2048 MB: measured → adjusted | estimated download | Δ GB-s (128 / 2048 MB) |
| ---: | :--- | :--- | ---: | :--- |
| 60 | 44,103 → 80,948 | 3,325 → 40,171 | 36,845 | 276 / 4,421 |
| 100 | 58,467 → 114,868 | 3,394 → 59,795 | 56,401 | 705 / 11,280 |

05 carries the adjustment of the activations to the wall-clock time of the execution (`workflow_execution.duration`).
At n = 100:

| Environment | Measured makespan (s) | Adjusted makespan (s) |
| :--- | ---: | ---: |
| Lambda 128 MB | 6,079 | 11,719 |
| Lambda 2048 MB | 467 | 6,108 |
| EC2 | 151 | 5,853 |

The estimate uses the same time per file in all memories, 123 ms per subtree on average. The download measured by
the function itself in the test executions (`we` 12–64) was, on average, 117, 68, 41, 40 and 40 ms per file at 128,
256, 512, 1024 and 2048 MB: the estimate overestimates the download by 1.8× (256 MB) to 3.1× (2048 MB) in the
memories above 128 MB. It is the same rule as in the scheduling instances derived from these data.

## The transfer in EC2 executions (06)

The 38 EC2 executions (`provider_conf_id = 6`: `we` 124–134, 190–200, 257–267 and 298–302, one for each value of
*n* of groups 1 to 4) were recorded with `transfer_duration = 0` in all rows of `execution_file`, `consumed` and
`produced`, in the four activities. It is not the cache: in `src/denethor/utils/aws_utils.py` the download and the
upload on S3 only happen when the provider is AWS Lambda; on the VM the files are read from and written to the disk
of the instance (`path.input_files=resources/data/full_dataset` in the `[aws_ec2]` block of `conf/env.properties`),
and the log records `TransferDuration: 0`. These executions measure the CPU time of the VM (`vm_cpu_time`,
instrumented statistic), which is what the instances use from them.

The scheduling model of the instances assumes that the VM reads from and writes to the bucket with the same time per
file as the function: each file has a single read time and a single write time, the mean of the Lambda activations.
06 puts the EC2 activations of the database in that regime, and 05 carries the result to the makespan.

## Adjustment 04

04 would discount from `duration` and `billed_duration` of the 6,155 Lambda activations of `maf_database_creator` of
groups 1 to 4 the time of the loop that copied the subtrees from the function package to `/tmp` (one `os.system("cp")`
per file), recorded in `service_execution.local_copy_duration`. The loop is measured in the CloudWatch logs as
`timestamp(CONSUMED_FILES_INFO) − timestamp(START)`: at n = 100, 31.3 s of 58.5 s at 128 MB and 1.6 s of 3.4 s at
2048 MB (means per activation). An execution without the cache would not have this loop, and the download estimated
by 02 would take its place; with the discount, `duration` would become the measured one minus the local copy plus
the estimated download.

04 is not part of the final state: the scheduling instances derived from these data are in the regime of 02
(measured duration plus estimated download), and the discount, of about half of the measured duration at n = 100,
would leave the database inconsistent with them. The SQL file is written entirely commented out, so that it is not
run by mistake; the header says how to obtain the executable version. If it is applied, 05 must be rerun afterwards.
`04_generate_local_copy_discount.py` generates the SQL and the per-activation audit (`04_local_copy_duration.csv`)
from the 190 logs of `maf_database_creator` in `resources/logs/aws_lambda/run_1…` to `run_4…`, and checks the
`Duration` of the `REPORT` against the original duration kept in the database.
