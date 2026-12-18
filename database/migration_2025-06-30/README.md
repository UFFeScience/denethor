# Validation of the database migration (2025-06-30)

Record of the migration of the Provenance Database from Amazon RDS (`sa-east-1`) to the current PostgreSQL, made on
2025-06-30, one day after the dump of `backup_29-06-2025/`. The files are the record of the validation, not
operational scripts.

| File | Content |
| :--- | :--- |
| `migration_validation_queries.sql` | Count per table, MD5 checksum per table, referential integrity, aggregate statistics and sequences. Runs on both databases, to compare the outputs. |
| `postgres_old.txt` / `postgres_new.txt` | Output of these queries on RDS and on the current PostgreSQL. They differ in 4 lines, means and duration totals that diverge from the 13th significant digit (floating-point rounding): the migration was lossless. |
| `advanced_migration_validation.sql` | Extra checks (duplicates, consistency of computed fields). |
| `troubleshooting_queries.sql` | Investigation guide for diverging checksums. |

The counts of `postgres_new.txt` are the snapshot of the database before the adjustments: `execution_file` with
2,475,634 rows (the 642,400 duplicates came from RDS; see `../README.md`) and `file` with 1,437 records. To check
the database restored from the dump, use the checks of the scripts in `../adjustments/`.
