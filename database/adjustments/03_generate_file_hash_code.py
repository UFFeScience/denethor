"""Generates 03_fill_file_hash_code.sql: sha256 of each file in the `file` table and the LF size of the input files.

Sources (none depends on the database):
  - database/backup_29-06-2025/file.csv and workflow_execution.csv (the dump);
  - resources/data/full_dataset (201 input files), tree_files (201), subtree_files (795) -- LF line endings;
  - the 240 mafdb do not exist in the repo: they are regenerated here by running activities 3 and 4 locally
    (same code as src/lambda, via src/instance_modeling/local_maf_runner.py) for each distinct set of
    input files in workflow_execution.input_list, plus the single-file sets (this covers the orphan mafdb,
    file_id 1447, the aggregation of ORTHOMCL1 alone). The name of the mafdb is the sha256 of the canonical
    content, so name + size equal to those in the database guarantee that the regenerated file is the
    same; the order of the partials in the aggregation does not change the bytes.

Rules:
  - file_hash_code = hexadecimal sha256 of the bytes of the file, in all groups.
  - Input files: the database has the size of the CRLF copy sent to S3 (1 byte more per line); the
    original version is the LF one in the repo. The SQL updates file_size to the size on disk and keeps
    the previous one in file_original_values.
  - Other groups: the local size must be equal to the one in the database (the script aborts if not).

Usage (from the root of denethor):
    python3 database/adjustments/03_generate_file_hash_code.py [--workdir DIR] [--out database/adjustments/03_fill_file_hash_code.sql]
"""
import argparse
import contextlib
import csv
import hashlib
import io
import os
import re
import sys
import tempfile

DENETHOR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(DENETHOR, "src", "instance_modeling"))
import local_maf_runner as R  # noqa: E402
import maf_database_creator_core as mdcc  # noqa: E402

DUMP = os.path.join(DENETHOR, "database", "backup_29-06-2025")
LOCAL_DIR = {
    "data/full_dataset": R.FULL_DATASET,
    "tree": os.path.join(DENETHOR, "resources", "data", "tree_files"),
    "subtree": R.SUBTREE_DIR,
}


def read_csv(name):
    with open(os.path.join(DUMP, name), newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def regenerate_mafdb(wanted, workdir):
    """Runs act3 + act4 for each distinct set of input files and returns {name: path} of the wanted mafdb."""
    all_inputs = R.dfu.list_files(R.FULL_DATASET, None)
    all_sub = sorted(os.listdir(R.SUBTREE_DIR))
    sets = {}
    for we in read_csv("workflow_execution.csv"):
        names = re.findall(r"ORTHOMCL[0-9_]+", we["input_list"] or "")
        if not names:
            continue
        assert len(names) == int(we["input_count"]), (we["we_id"], len(names), we["input_count"])
        sets.setdefault(tuple(names), []).append(we["we_id"])
    for x in all_inputs:
        sets.setdefault((x,), [])
    found = {}
    for i, names in enumerate(sorted(sets, key=lambda s: (len(s), s))):
        out = os.path.join(workdir, f"set{i:03d}_n{len(names)}")
        os.makedirs(out, exist_ok=True)
        rows = [R.subtrees_of(x, all_sub) for x in names]
        with contextlib.redirect_stdout(io.StringIO()):
            partials = [mdcc.maf_database_creator(own, rows, R.SUBTREE_DIR, out, R.DATA_FORMAT)[0] for own in rows]
            final, _ = R.aggregate(partials, out, out)
        for name in partials + [final]:
            if name in wanted and name not in found:
                found[name] = os.path.join(out, name)
        print(f"[mafdb] set {i + 1}/{len(sets)} n={len(names)} we={sets[names] or '-'}: "
              f"{len(found)}/{len(wanted)} found", file=sys.stderr)
        if len(found) == len(wanted):
            break
    return found


def build_rows(workdir):
    files = read_csv("file.csv")
    mafdb_names = {r["file_name"] for r in files if r["file_path"].startswith("mafdb/")}
    mafdb_paths = regenerate_mafdb(mafdb_names, workdir)
    missing = sorted(mafdb_names - set(mafdb_paths))
    if missing:
        sys.exit(f"mafdb not reproduced: {missing}")
    rows = []
    for r in files:
        group = os.path.dirname(r["file_path"])
        db_size = int(float(r["file_size"]))
        if group == "mafdb":
            path = mafdb_paths[r["file_name"]]
        else:
            path = os.path.join(LOCAL_DIR[group], r["file_name"])
        if not os.path.isfile(path):
            sys.exit(f"local file missing: {path}")
        local_size = os.path.getsize(path)
        if group == "data/full_dataset":
            with open(path, "rb") as f:
                data = f.read()
            assert b"\r" not in data, path
            crlf_size = len(data.replace(b"\n", b"\r\n"))
            if crlf_size != db_size:
                sys.exit(f"{r['file_name']}: LF->CRLF gives {crlf_size} bytes, database has {db_size}")
        elif local_size != db_size:
            sys.exit(f"{r['file_name']}: local {local_size} bytes, database {db_size}")
        rows.append((int(r["file_id"]), r["file_name"], group, db_size, local_size, sha256(path)))
    return rows


HEADER = """-- =====================================================================================================
-- 03) FILLING file.file_hash_code AND CORRECTING THE SIZE OF THE INPUT FILES
--     Run after 02_transfer_reconstruction_run4.sql:
--         psql -d denethor -v ON_ERROR_STOP=1 -f 03_fill_file_hash_code.sql
--     GENERATED by 03_generate_file_hash_code.py (do not edit by hand; regenerate with the script).
--     Context: README.md of this folder.
--
-- What it does:
--   a) file_hash_code = hexadecimal sha256 of the bytes of the file, for the {total} files of the dump:
--      {n_input} input files (data/full_dataset), {n_tree} trees (tree), {n_subtree} subtrees (subtree) and {n_mafdb} mafdb.
--      Input files, trees and subtrees come from resources/data (LF line endings); the mafdb were
--      regenerated locally with the same code as activities 3 and 4 (name = sha256 of the canonical
--      content, and name and size equal to those in the database in {n_mafdb}/{n_mafdb}).
--   b) file_size of the {n_input} input files = size of the LF version in the repo (the copy sent to S3 had
--      CRLF, 1 byte more per line; {delta_total} bytes in total). The previous value stays in
--      file_original_values.
--      Evidence: in tree_constructor, consumed_files_size matches the CRLF sum in the Lambda
--      activations (conf 1-5) and the LF sum in the EC2 activations (conf 6), which reads the input
--      files from the repo. After the adjustment, the sum of file.file_size matches in the 1,231 EC2
--      activations and differs by 20 to 76 bytes per input file in the 6,647 Lambda activations
--      (service_execution is not changed: it is what was measured).
--   c) file_hash_code becomes NOT NULL, after checking that no file is left without a hash.
-- Idempotent: it only touches rows with file_hash_code IS NULL and file_size still equal to the dump.
-- Reversible: rollback block commented out at the end (it uses file_original_values).
-- =====================================================================================================
\\set ON_ERROR_STOP on
BEGIN;

CREATE TABLE IF NOT EXISTS file_original_values (
    file_id     integer PRIMARY KEY REFERENCES file (file_id),
    file_size   double precision NOT NULL,
    reason      text NOT NULL,
    adjusted_at timestamp NOT NULL DEFAULT now()
);

CREATE TEMP TABLE file_hash_values (file_id, file_name, file_group, size_dump, size_local, sha256) AS VALUES
"""

BODY = """;

-- ---------- 3.1) preserve the previous size of the input files (only where still at the dump value) --
INSERT INTO file_original_values (file_id, file_size, reason)
SELECT f.file_id, f.file_size, 'file_size da copia CRLF no S3; corrigido para a versao LF do repo (script 03)'
FROM file f JOIN file_hash_values v ON v.file_id = f.file_id
WHERE v.size_dump <> v.size_local AND f.file_size = v.size_dump
  AND NOT EXISTS (SELECT 1 FROM file_original_values o WHERE o.file_id = f.file_id);
-- expected on the first run: INSERT 0 {n_input}; on the following ones: INSERT 0 0

-- ---------- 3.2) hash + size ----------
UPDATE file f
SET file_hash_code = v.sha256,
    file_size      = v.size_local
FROM file_hash_values v
WHERE v.file_id = f.file_id AND v.file_name = f.file_name
  AND f.file_hash_code IS NULL AND f.file_size = v.size_dump;
-- expected on the first run: UPDATE {total}; on the following ones: UPDATE 0

-- ---------- 3.3) check (must return {total} / 0 / 0 / {n_input} / {n_input} / 1231) ----------
SELECT (SELECT COUNT(*) FROM file WHERE file_hash_code IS NOT NULL)                                   AS com_hash,
       (SELECT COUNT(*) FROM file WHERE file_hash_code IS NULL)                                       AS sem_hash,
       (SELECT COUNT(*) FROM file f JOIN file_hash_values v ON v.file_id = f.file_id
         WHERE f.file_hash_code <> v.sha256 OR f.file_size <> v.size_local)                            AS divergentes,
       (SELECT COUNT(*) FROM file_original_values)                                                    AS originais_guardados,
       (SELECT COUNT(*) FROM file f JOIN file_original_values o ON o.file_id = f.file_id
         WHERE o.file_size > f.file_size AND f.file_path LIKE 'data/full_dataset/%')                  AS inputs_reduzidos,
       (SELECT COUNT(*) FROM service_execution se
         WHERE se.activity_id = 1 AND se.consumed_files_size = (
               SELECT SUM(f.file_size) FROM execution_file ef JOIN file f ON f.file_id = ef.file_id
               WHERE ef.se_id = se.se_id AND ef.transfer_type = 'consumed'))                           AS act1_soma_bate;

-- ---------- 3.4) no file without a hash: the column becomes NOT NULL ----------
DO $$
DECLARE missing bigint;
BEGIN
    SELECT COUNT(*) INTO missing FROM file WHERE file_hash_code IS NULL;
    IF missing > 0 THEN
        RAISE EXCEPTION '% files without file_hash_code: the column cannot become NOT NULL', missing;
    END IF;
END $$;
ALTER TABLE file ALTER COLUMN file_hash_code SET NOT NULL;
-- expected: DO / ALTER TABLE, also on the following runs

COMMIT;

-- ---------- ROLLBACK (not part of the adjustment; run only if it must be undone) ----------
-- BEGIN;
-- ALTER TABLE file ALTER COLUMN file_hash_code DROP NOT NULL;
-- UPDATE file f SET file_size = o.file_size FROM file_original_values o WHERE o.file_id = f.file_id;
-- UPDATE file SET file_hash_code = NULL;
-- DELETE FROM file_original_values;
-- COMMIT;
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", default=None, help="folder for the regenerated mafdb (default: temporary)")
    ap.add_argument("--out", default=os.path.join(DENETHOR, "database", "adjustments", "03_fill_file_hash_code.sql"))
    args = ap.parse_args()
    workdir = args.workdir or tempfile.mkdtemp(prefix="denethor_mafdb_")
    rows = build_rows(workdir)
    groups = {g: sum(1 for r in rows if r[2] == g) for g in ("data/full_dataset", "tree", "subtree", "mafdb")}
    delta = sum(r[3] - r[4] for r in rows)
    values = ",\n".join(f"    ({fid}, '{name}', '{group}', {sd}, {sl}, '{h}')" for fid, name, group, sd, sl, h in rows)
    fmt = dict(total=len(rows), n_input=groups["data/full_dataset"],
               n_tree=groups["tree"], n_subtree=groups["subtree"], n_mafdb=groups["mafdb"], delta_total=delta)
    with open(args.out, "w") as f:
        f.write(HEADER.format(**fmt) + values + BODY.format(**fmt))
    print(f"{args.out}: {len(rows)} files ({groups}), {delta} bytes less in the input files; mafdb in {workdir}")


if __name__ == "__main__":
    main()
