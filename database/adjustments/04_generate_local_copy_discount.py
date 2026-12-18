#!/usr/bin/env python3
"""Generates 04_discount_creator_local_copy.sql from the CloudWatch logs of runs 1-4.

Context: in the execution groups of 2025-04 the maf_database_creator handler embedded in the zip copied each
subtree from the function package to /tmp with os.system("cp ...") (one process per file) before computing.
This loop is inside `duration` (31.3 s of 58.5 s at 128 MB and 1.6 s of 3.4 s at 2048 MB, means per
activation at n = 100). An execution without cache would not have it: the download reconstructed by
script 02 (and by update_ef_transfer_duration.sql in runs 1-3) replaces it.
This script measures the loop per activation in the logs and generates the SQL that discounts it from
duration/billed_duration.

Measure: local_copy_ms = timestamp(CONSUMED_FILES_INFO) - timestamp(START), in ms, from the `timestamp` field
of the CloudWatch events (the same clock as REPORT). It includes the creation of the directories and the
cp + getsize + logger.info loop per file; it excludes the comparison (MAF_DATABASE_CREATOR) and the upload.
The log carries each message in two formats; the first event (lowest timestamp) of each type per
request_id is used.
Check: the `Duration` of the REPORT in the log must be equal to original_values->>'duration' in the database.

Usage (from the root of denethor):
    python3 database/adjustments/04_generate_local_copy_discount.py
Outputs: database/adjustments/04_discount_creator_local_copy.sql and 04_local_copy_duration.csv (audit).
The SQL is written ENTIRELY COMMENTED OUT (GUARD header + "-- " prefix on every line), because adjustment 04
is not part of the final state of the database and must not run by accident; the header says how to unlock it.
"""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOGS = ROOT / "resources" / "logs" / "aws_lambda"
RUN_DIRS = sorted(p for p in LOGS.iterdir() if p.is_dir() and re.match(r"run_[1-4]_", p.name))
OUT_SQL = Path(__file__).with_name("04_discount_creator_local_copy.sql")
OUT_CSV = Path(__file__).with_name("04_local_copy_duration.csv")

RE_TS = re.compile(r'^\s*"timestamp":\s*(\d+)')
RE_MSG = re.compile(r'^\s*"message":\s*"(.*)"\s*,?\s*$')
RE_START = re.compile(r"^START RequestId: ([0-9a-f-]{36})")
RE_CONSUMED = re.compile(r"CONSUMED_FILES_INFO RequestId: ([0-9a-f-]{36})")
RE_MAF = re.compile(r"MAF_DATABASE_CREATOR RequestId: ([0-9a-f-]{36})")
RE_REPORT = re.compile(r"^REPORT RequestId: ([0-9a-f-]{36})\\tDuration: ([0-9.]+) ms")

GUARD = """-- =====================================================================================================
-- WARNING: SCRIPT ENTIRELY COMMENTED OUT (prefix "-- " on every line) TO AVOID ACCIDENTAL EXECUTION.
-- Adjustment 04 is not part of the final state of the database: the scheduling instances derived from
-- these data are in the regime of 02 (original + download), on which 05 (makespan) is computed;
-- the discount would make them inconsistent with the database. See README.md of this folder.
-- To apply:  tail -n +10 04_discount_creator_local_copy.sql | sed 's/^-- //' > /tmp/04.sql
-- and run /tmp/04.sql; then RERUN 05_makespan_reconstruction.sql, which recalculates the makespan from
-- the original. Generator 04_generate_local_copy_discount.py already writes this format (guarded()).
-- =====================================================================================================
"""


def guarded(sql: str) -> str:
    """Returns the SQL with the warning header and every line commented out with the prefix "-- "."""
    return GUARD + "\n".join("-- " + line for line in sql.splitlines()) + "\n"


def parse_log(path):
    """Returns {request_id: dict(start, consumed, maf, report_ms)} with the first timestamp of each milestone."""
    rows = {}
    ts = None
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = RE_TS.match(line)
            if m:
                ts = int(m.group(1))
                continue
            m = RE_MSG.match(line)
            if not m or ts is None:
                continue
            msg = m.group(1)
            if msg.startswith("START RequestId: "):
                rid = RE_START.match(msg).group(1)
                rows.setdefault(rid, {}).setdefault("start", ts)
            elif "CONSUMED_FILES_INFO RequestId: " in msg:
                rid = RE_CONSUMED.search(msg).group(1)
                r = rows.setdefault(rid, {})
                r["consumed"] = min(r.get("consumed", ts), ts)
            elif "MAF_DATABASE_CREATOR RequestId: " in msg:
                rid = RE_MAF.search(msg).group(1)
                r = rows.setdefault(rid, {})
                r["maf"] = min(r.get("maf", ts), ts)
            elif msg.startswith("REPORT RequestId: "):
                mm = RE_REPORT.match(msg)
                if mm:
                    rows.setdefault(mm.group(1), {})["report_ms"] = float(mm.group(2))
    return rows


def main():
    files = [p for d in RUN_DIRS for p in sorted(d.glob("log_wetag_*_maf_database_creator_*.log"))]
    if not files:
        sys.exit(f"no maf_database_creator log in {LOGS}")
    all_rows = {}
    for p in files:
        for rid, r in parse_log(p).items():
            r["log"] = f"{p.parent.name}/{p.name}"
            if rid in all_rows:
                sys.exit(f"request_id repeated across logs: {rid} in {all_rows[rid]['log']} and {r['log']}")
            all_rows[rid] = r
    complete = {rid: r for rid, r in all_rows.items() if {"start", "consumed", "report_ms"} <= r.keys()}
    incomplete = len(all_rows) - len(complete)
    print(f"logs: {len(files)}; activations with START: {sum('start' in r for r in all_rows.values())}; "
          f"complete (START+CONSUMED_FILES_INFO+REPORT): {len(complete)}; incomplete: {incomplete}")

    with OUT_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["request_id", "local_copy_ms", "compute_gap_ms", "report_duration_ms", "log"])
        for rid, r in sorted(complete.items(), key=lambda kv: kv[1]["start"]):
            gap = r["maf"] - r["consumed"] if "maf" in r else ""
            w.writerow([rid, r["consumed"] - r["start"], gap, r["report_ms"], r["log"]])

    values = ",\n".join(
        f"    ('{rid}', {r['consumed'] - r['start']}, {r['report_ms']})"
        for rid, r in sorted(complete.items(), key=lambda kv: kv[1]["start"]))
    sql = f"""-- =====================================================================================================
-- 04) DISCOUNT OF THE LOCAL COPY LOOP OF THE SUBTREES IN maf_database_creator (runs 1-4, AWS Lambda)
--     Generated by 04_generate_local_copy_discount.py from the logs in
--     resources/logs/aws_lambda/run_1..run_4.
--     Run after 02, from the version without the "-- " prefix (the versioned file is entirely
--     commented out; see the warning at the top of it), and rerun 05 afterwards:
--         psql -d denethor -v ON_ERROR_STOP=1 -f /tmp/04.sql
--     Context: README.md of this folder.
--
-- What it does: in the {len(complete)} Lambda activations of maf_database_creator of runs 1-4 (the same 6,155
-- with updated_consumed_duration from 02), it stores in service_execution.local_copy_duration the time
-- of the loop that copied the subtrees from the function package to /tmp (os.system("cp") per file;
-- measured in the log as timestamp(CONSUMED_FILES_INFO) - timestamp(START)) and discounts it from
-- duration and billed_duration (billed = CEIL(duration)). An execution without cache would not have
-- this loop: the reconstructed download replaces it.
-- Resulting regime: duration = original - local copy + reconstructed download.
-- original_values does not change (it already stores the original measurement); flag
-- updated_local_copy_duration marks the rows.
-- Idempotent (only touches rows with the flag FALSE); reversible with the rollback block commented
-- out at the end.
-- =====================================================================================================

BEGIN;

ALTER TABLE service_execution ADD COLUMN IF NOT EXISTS local_copy_duration double precision;
ALTER TABLE service_execution ADD COLUMN IF NOT EXISTS updated_local_copy_duration boolean DEFAULT FALSE;
UPDATE service_execution SET updated_local_copy_duration = FALSE WHERE updated_local_copy_duration IS NULL;

CREATE TEMP TABLE tmp_local_copy (request_id varchar PRIMARY KEY, local_copy_ms double precision, report_duration_ms double precision)
ON COMMIT DROP;
INSERT INTO tmp_local_copy (request_id, local_copy_ms, report_duration_ms) VALUES
{values};

-- ---------- 4.0) preliminary check (must return {len(complete)} / {len(complete)} / 0 / 0) ----------
-- alvo = creator activations with reconstructed download; casadas = alvo with a row in the log;
-- report_ne_original = REPORT of the log different from the original duration in the database;
-- copia_ge_dur = loop >= original duration
SELECT COUNT(*) AS alvo,
       COUNT(t.request_id) AS casadas,
       SUM(CASE WHEN ABS(t.report_duration_ms - (se.original_values::jsonb->>'duration')::numeric) > 0.01 THEN 1 ELSE 0 END) AS report_ne_original,
       SUM(CASE WHEN t.local_copy_ms >= (se.original_values::jsonb->>'duration')::numeric OR t.local_copy_ms <= 0 THEN 1 ELSE 0 END) AS copia_ge_dur
FROM service_execution se
LEFT JOIN tmp_local_copy t ON t.request_id = se.request_id
WHERE se.activity_id = 3 AND se.updated_consumed_duration
  AND se.provider_conf_id IN (SELECT conf_id FROM provider_configuration WHERE provider_id = 1);

-- ---------- 4.1) discount ----------
UPDATE service_execution se
SET local_copy_duration = t.local_copy_ms,
    duration = se.duration - t.local_copy_ms,
    billed_duration = CEIL(se.duration - t.local_copy_ms),
    updated_local_copy_duration = TRUE
FROM tmp_local_copy t
WHERE t.request_id = se.request_id
  AND se.activity_id = 3
  AND se.updated_consumed_duration
  AND se.updated_local_copy_duration IS FALSE
  AND se.provider_conf_id IN (SELECT conf_id FROM provider_configuration WHERE provider_id = 1);
-- expected on the first run: UPDATE {len(complete)}; on the following ones: UPDATE 0

-- ---------- 4.2) check (must return {len(complete)} / 0 / 0 / 0) ----------
SELECT COUNT(*) AS descontadas,
       SUM(CASE WHEN ABS(se.duration - ((se.original_values::jsonb->>'duration')::numeric - se.local_copy_duration + se.consumed_files_transfer_duration)) > 0.001 THEN 1 ELSE 0 END) AS duration_incoerente,
       SUM(CASE WHEN se.billed_duration <> CEIL(se.duration) THEN 1 ELSE 0 END) AS billed_incoerente,
       SUM(CASE WHEN se.duration <= 0 OR se.local_copy_duration <= 0 THEN 1 ELSE 0 END) AS nao_positivo
FROM service_execution se
WHERE se.updated_local_copy_duration;

-- summary by n x memory (mean per activation, ms)
SELECT we.input_count AS n, pc.memory_mb, COUNT(*) AS ativacoes,
       ROUND(AVG((se.original_values::jsonb->>'duration')::numeric), 0) AS dur_original,
       ROUND(AVG(se.local_copy_duration)::numeric, 0) AS copia_local,
       ROUND(AVG(se.consumed_files_transfer_duration)::numeric, 0) AS download_rec,
       ROUND(AVG(se.duration)::numeric, 0) AS dur_final
FROM service_execution se
JOIN workflow_execution we ON we.we_id = se.we_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
WHERE se.updated_local_copy_duration AND we.input_count IN (2, 10, 50, 100)
GROUP BY 1, 2 ORDER BY 1, 2;

COMMIT;

-- ---------- ROLLBACK (not part of the adjustment; run only if it must be undone) ----------
/*
BEGIN;
UPDATE service_execution
SET duration = duration + local_copy_duration,
    billed_duration = CEIL(duration + local_copy_duration),
    local_copy_duration = NULL,
    updated_local_copy_duration = FALSE
WHERE updated_local_copy_duration;
COMMIT;
*/
"""
    OUT_SQL.write_text(guarded(sql), encoding="utf-8")
    print(f"written {OUT_SQL.name} ({len(complete)} rows, entirely commented out) and {OUT_CSV.name}")


if __name__ == "__main__":
    main()
