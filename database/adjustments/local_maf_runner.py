"""LOCAL execution of activities 3 and 4 of the workflow, for the first n input files.

A minimal adaptation of the handlers of src/lambda to run WITHOUT AWS: it reads the subtrees already
stored in resources/data/subtree_files (read-only) and reproduces the instrumented measurement exactly:
- activity 3: maf_database_creator_core.maf_database_creator(...) -> maf_duration_ms
  (the statistic maf_db_creator_duration of the AWS executions; the writing of the JSON is not included);
- activity 4: a faithful replica of the loop of the maf_database_aggregator handler (reading of the
  partial dictionaries + merge + write) -> maf_time_ms (the statistic maf_db_aggregator_duration).
The mafdb files produced are named after the hash of their content (generate_identifier), so the
determinism with respect to AWS can be checked against the names and sizes in the database.

Usage:
    python3 database/adjustments/local_maf_runner.py --ns 2,5,10 --pass-id smoke
    python3 database/adjustments/local_maf_runner.py \
        --ns 2,5,10,15,20,25,30,35,40,45,50,60,70,80,90,100,125,150,175,201 --pass-id main

Outputs (by default in .tmp/local_runs/, ignored by git; use --out for another folder):
    act3_tasks.csv   one row per task of activity 3 (n, input, k, S, W, dur_ms, mafdb, size)
    act4_runs.csv    one row per n (dur_ms, final mafdb, size)
    mafdb_n<N>/      the files produced
    machine.txt      identification of the machine and of the environment

It is also used as a library (subtrees_of, aggregate, FULL_DATASET, SUBTREE_DIR, DATA_FORMAT) by
03_generate_file_hash_code.py, in this folder, which with --regenerate-mafdb regenerates the 240 mafdb files of
the database from the input_list of each execution and compares them with resources/data/mafdb_files. When renaming
or moving this file, update that import.
"""
import argparse
import csv
import json
import os
import platform
import re
import sys
import timeit

DENETHOR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(DENETHOR, "src"))
sys.path.insert(0, os.path.join(DENETHOR, "src", "lambda"))

import maf_database_creator_core as mdcc  # noqa: E402
from denethor.utils import file_utils as dfu  # noqa: E402

FULL_DATASET = os.path.join(DENETHOR, "resources", "data", "full_dataset")
SUBTREE_DIR = os.path.join(DENETHOR, "resources", "data", "subtree_files")
OUT_DEFAULT = os.path.join(DENETHOR, ".tmp", "local_runs")
DATA_FORMAT = "nexus"


def subtrees_of(input_name, all_subtree_files):
    pat = re.compile(rf"^tree_{re.escape(input_name)}_Inner\d+\.nexus$")
    return [f for f in all_subtree_files if pat.match(f)]


def aggregate(input_files, input_path, output_path):
    """Replica of the loop of the maf_database_aggregator handler (same semantics, including the
    degree keys as STRING and the merge in the order of the files)."""
    maf_start_time = timeit.default_timer()
    final_maf_database = {}
    final_max_maf = 0
    maf_databases = []
    subtrees = []
    for input_file_name in input_files:
        with open(os.path.join(input_path, input_file_name), "r") as f:
            file_data = json.load(f)
        subtrees.append(file_data.get("subtrees"))
        maf_databases.append(file_data.get("maf_database"))
    for n1_mafdb in maf_databases:
        for n2_grade, n2_dict in n1_mafdb.items():
            final_max_maf = max(final_max_maf, int(n2_grade))
            if n2_grade not in final_maf_database:
                final_maf_database[n2_grade] = {}
            for n3_subtree, n3_subtrees in n2_dict.items():
                if n3_subtree in final_maf_database[n2_grade]:
                    raise ValueError(f"Subtree {n3_subtree} duplicated in maf_database[{n2_grade}]")
                final_maf_database[n2_grade][n3_subtree] = n3_subtrees
    produced = mdcc.write_maf_database(subtrees, final_maf_database, final_max_maf, output_path)
    maf_time_ms = (timeit.default_timer() - maf_start_time) * 1000
    return produced, maf_time_ms


def run_ladder(ns, out_dir, pass_id):
    os.makedirs(out_dir, exist_ok=True)
    all_inputs = dfu.list_files(FULL_DATASET, None)          # natural order (as first:N lists them)
    all_subtree_files = sorted(os.listdir(SUBTREE_DIR))

    with open(os.path.join(out_dir, "machine.txt"), "a") as mf:
        model = ""
        with open("/proc/cpuinfo") as ci:
            for line in ci:
                if line.startswith("model name"):
                    model = line.split(":", 1)[1].strip()
                    break
        mf.write(f"pass={pass_id} python={platform.python_version()} cpu={model} "
                 f"kernel={platform.release()}\n")

    p3 = os.path.join(out_dir, "act3_tasks.csv")
    p4 = os.path.join(out_dir, "act4_runs.csv")
    new3, new4 = not os.path.exists(p3), not os.path.exists(p4)
    f3 = open(p3, "a", newline="")
    f4 = open(p4, "a", newline="")
    w3 = csv.writer(f3, delimiter=";")
    w4 = csv.writer(f4, delimiter=";")
    if new3:
        w3.writerow(["pass", "n", "task_idx", "input_name", "k", "S", "W",
                     "dur_ms", "mafdb_name", "mafdb_size"])
    if new4:
        w4.writerow(["pass", "n", "S", "dur_ms", "mafdb_name", "mafdb_size"])

    # discarded warm-up: pays the imports and caches of Bio.Phylo before the first measurement
    warm_rows = [subtrees_of(x, all_subtree_files) for x in all_inputs[:2]]
    warm_dir = os.path.join(out_dir, "warmup")
    os.makedirs(warm_dir, exist_ok=True)
    mdcc.maf_database_creator(warm_rows[0], warm_rows, SUBTREE_DIR, warm_dir, DATA_FORMAT)

    for n in ns:
        names = all_inputs[:n]
        rows = [subtrees_of(x, all_subtree_files) for x in names]
        S = sum(len(r) for r in rows)
        mafdb_dir = os.path.join(out_dir, f"mafdb_n{n}")
        os.makedirs(mafdb_dir, exist_ok=True)
        partials = []
        print(f"[local] n={n} S={S} act3 ({len(names)} tasks)...", file=sys.stderr, flush=True)
        for i, (x, own) in enumerate(zip(names, rows)):
            produced, dur_ms = mdcc.maf_database_creator(own, rows, SUBTREE_DIR, mafdb_dir, DATA_FORMAT)
            size = os.path.getsize(os.path.join(mafdb_dir, produced))
            k = len(own)
            w3.writerow([pass_id, n, i + 1, x, k, S, k * (S - k), dur_ms, produced, size])
            partials.append(produced)
        f3.flush()
        final, dur4_ms = aggregate(partials, mafdb_dir, mafdb_dir)
        size4 = os.path.getsize(os.path.join(mafdb_dir, final))
        w4.writerow([pass_id, n, S, dur4_ms, final, size4])
        f4.flush()
        print(f"[local] n={n} act4 {dur4_ms:.1f} ms; final {final} ({size4} B)", file=sys.stderr, flush=True)
    f3.close()
    f4.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ns", required=True, help="list of n, e.g. 2,5,10")
    ap.add_argument("--out", default=OUT_DEFAULT, help=f"output folder (default: {OUT_DEFAULT})")
    ap.add_argument("--pass-id", default="main", dest="pass_id")
    args = ap.parse_args()
    # silences the print() calls of the core (they clutter the output and cost terminal time)
    ns = [int(x) for x in args.ns.split(",")]
    devnull = open(os.devnull, "w")
    real_stdout = sys.stdout
    sys.stdout = devnull
    try:
        run_ladder(ns, args.out, args.pass_id)
    finally:
        sys.stdout = real_stdout
        devnull.close()


if __name__ == "__main__":
    main()
