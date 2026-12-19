"""A small, hand-made Provenance Database for the tests of the Provenance Exporter.

Three executions of the four activities of the reference workflow over two input files:

* ``wetag_1000000000001`` (we_id 1): AWS Lambda 128 MB, complete, 7 activations (3n + 1);
* ``wetag_1000000000002`` (we_id 2): AWS Lambda 256 MB, the same inputs and outputs, every duration halved;
* ``wetag_1000000000003`` (we_id 3): still running (``info = 'EM_EXECUCAO'``), one activation imported so far.

Every number is in :data:`ACTIVATIONS`, so the expected results can be worked out by hand.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import psycopg2

TZ = timezone(timedelta(hours=-3))
INPUTS = ("ORTHOMCL1", "ORTHOMCL2")
TREES = {"ORTHOMCL1": "tree_ORTHOMCL1.nexus", "ORTHOMCL2": "tree_ORTHOMCL2.nexus"}
SUBTREES = {"ORTHOMCL1": ("tree_ORTHOMCL1_Inner1.nexus", "tree_ORTHOMCL1_Inner2.nexus"),
            "ORTHOMCL2": ("tree_ORTHOMCL2_Inner1.nexus",)}
MAFDB = {"ORTHOMCL1": "mafdb_aaaa1111" + "0" * 56 + ".json", "ORTHOMCL2": "mafdb_bbbb2222" + "0" * 56 + ".json"}
FINAL = "mafdb_cccc3333" + "0" * 56 + ".json"
SIZES = {"ORTHOMCL1": 1000, "ORTHOMCL2": 2000, "tree_ORTHOMCL1.nexus": 500, "tree_ORTHOMCL2.nexus": 600,
         "tree_ORTHOMCL1_Inner1.nexus": 100, "tree_ORTHOMCL1_Inner2.nexus": 110, "tree_ORTHOMCL2_Inner1.nexus": 120,
         MAFDB["ORTHOMCL1"]: 300, MAFDB["ORTHOMCL2"]: 310, FINAL: 400}

ACTIVITIES = ("tree_constructor", "subtree_constructor", "maf_database_creator", "maf_database_aggregator")
STATISTICS = ("tree_duration", "subtree_duration", "maf_db_creator_duration", "maf_db_aggregator_duration",
              "input_subtrees")
# key, activity, input index (None: every input), duration, init, consumed transfer, produced transfer, max memory,
# computation (the *_duration statistic). Values of the 128 MB execution; the 256 MB one has every time halved.
ACTIVATIONS = (
    ("tree0", 1, 0, 1000, 300, 100, 50, 100, 600),
    ("tree1", 1, 1, 1200, None, 120, 60, 102, 800),
    ("sub0", 2, 0, 800, 250, 40, 80, 90, 500),
    ("sub1", 2, 1, 600, None, 30, 70, 91, 300),
    ("maf0", 3, 0, 6000, 400, 2000, 100, 110, 3500),
    ("maf1", 3, 1, 4000, None, 1500, 100, 108, 2000),
    ("agg", 4, None, 500, 200, 100, 50, 95, 200),
)
GAP_MS = 100
RUNNING_TREE_MS = 900


def tag(we_id: int) -> str:
    return f"wetag_{1000000000000 + we_id}"


def request_id(we_id: int, index: int) -> str:
    return f"{we_id:02d}{index:06d}-0000-4000-8000-{we_id:012d}"


def sha256(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _path(name: str) -> str:
    if name.startswith("ORTHOMCL"):
        return f"data/full_dataset/{name}"
    if "_Inner" in name:
        return f"subtree/{name}"
    return f"tree/{name}" if name.startswith("tree_") else f"mafdb/{name}"


def _uses(key: str) -> tuple[list[str], list[str]]:
    """(consumed, produced) file names of an activation."""
    if key.startswith("tree"):
        source = INPUTS[int(key[-1])]
        return [source], [TREES[source]]
    if key.startswith("sub"):
        source = INPUTS[int(key[-1])]
        return [TREES[source]], list(SUBTREES[source])
    if key.startswith("maf"):
        return [name for names in SUBTREES.values() for name in names], [MAFDB[INPUTS[int(key[-1])]]]
    return [MAFDB[i] for i in INPUTS], [FINAL]


@dataclass
class Seeded:
    dsn: str
    tags: dict[int, str]
    se_ids: dict[tuple[int, str], int]            # (we_id, activation key) -> se_id
    file_ids: dict[str, int]
    starts: dict[int, datetime] = field(default_factory=dict)

    @property
    def complete(self) -> str:
        return self.tags[1]

    @property
    def running(self) -> str:
        return self.tags[3]


def seed_provenance(dsn: str) -> Seeded:
    connection = psycopg2.connect(dsn)
    try:
        with connection.cursor() as cur:
            seeded = _seed(cur, dsn)
        connection.commit()
        return seeded
    finally:
        connection.close()


def _seed(cur, dsn: str) -> Seeded:
    cur.execute("INSERT INTO provider (provider_id, provider_name, provider_tag) VALUES "
                "(1, 'AWS Lambda', 'aws_lambda'), (2, 'AWS EC2', 'aws_ec2')")
    cur.execute("INSERT INTO provider_configuration (conf_id, provider_id, timeout, vcpu, memory_mb, storage_mb) "
                "VALUES (1, 1, 900, 0.072, 128, 512), (2, 1, 900, 0.145, 256, 512), (3, 2, 0, 1.000, 1024, 8192)")
    cur.execute("INSERT INTO workflow (workflow_id, workflow_name, workflow_description) "
                "VALUES (1, 'PhyloTreeMiner', 'Frequent subtree mining')")
    for activity_id, name in enumerate(ACTIVITIES, start=1):
        cur.execute("INSERT INTO workflow_activity (activity_id, workflow_id, activity_name, activity_description) "
                    "VALUES (%s, 1, %s, %s)", (activity_id, name, f"Activity {name}"))
    for statistics_id, name in enumerate(STATISTICS, start=1):
        cur.execute("INSERT INTO statistics (statistics_id, statistics_name, statistics_description) "
                    "VALUES (%s, %s, %s)", (statistics_id, name, f"Statistic {name}"))
    file_ids = {}
    for name, size in SIZES.items():
        cur.execute("INSERT INTO file (file_name, file_bucket, file_path, file_size, file_hash_code) "
                    "VALUES (%s, 'denethor', %s, %s, %s) RETURNING file_id", (name, _path(name), size, sha256(name)))
        file_ids[name] = cur.fetchone()[0]

    seeded = Seeded(dsn, {we: tag(we) for we in (1, 2, 3)}, {}, file_ids)
    plans = {1: (1, datetime(2025, 4, 20, 10, 0, tzinfo=TZ), 1.0, list(ACTIVATIONS)),
             2: (2, datetime(2025, 4, 21, 10, 0, tzinfo=TZ), 0.5, list(ACTIVATIONS)),
             3: (1, datetime(2025, 4, 22, 10, 0, tzinfo=TZ), 1.0, [ACTIVATIONS[0]])}
    for we_id, (conf_id, start, factor, activations) in plans.items():
        seeded.starts[we_id] = start
        running = we_id == 3
        stages: dict[str, list] = {"input_files": [{"data": name} for name in INPUTS], "tree_files": [],
                                   "subtree_files": [], "intermediate_mafdb_files": [], "final_mafdb_file": []}
        stage_of = {1: "tree_files", 2: "subtree_files", 3: "intermediate_mafdb_files", 4: "final_mafdb_file"}
        rows = []
        clock = start
        for index, (key, activity_id, _, duration, init, consumed_ms, produced_ms, memory, compute) in \
                enumerate(activations, start=1):
            duration = RUNNING_TREE_MS if running else duration * factor
            scale = (lambda v: None if v is None else v * factor)
            consumed, produced = _uses(key)
            begin = clock + timedelta(milliseconds=GAP_MS)
            end = begin + timedelta(milliseconds=duration)
            clock = end
            rid = request_id(we_id, index)
            produced_data = produced[0] if activity_id >= 3 else produced
            stages[stage_of[activity_id]].append({"request_id": rid, "data": produced_data})
            rows.append((key, activity_id, rid, begin, end, duration, scale(init), scale(consumed_ms),
                         scale(produced_ms), memory, scale(compute), consumed, produced))
        makespan = 0.0 if running else (clock - start).total_seconds() * 1000
        cur.execute("""INSERT INTO workflow_execution (we_id, workflow_id, execution_tag, start_time, end_time,
                       duration, input_count, input_list, runtime_data, info)
                       VALUES (%s, 1, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (we_id, tag(we_id), start, start if running else clock, makespan, len(INPUTS),
                     json.dumps(list(INPUTS)), json.dumps(stages), "EM_EXECUCAO" if running else None))
        for (key, activity_id, rid, begin, end, duration, init, consumed_ms, produced_ms, memory, compute,
             consumed, produced) in rows:
            cur.execute("""INSERT INTO service_execution (we_id, activity_id, provider_conf_id, request_id,
                           log_stream_name, start_time, end_time, duration, billed_duration, init_duration,
                           memory_size, max_memory_used, consumed_files_count, consumed_files_size,
                           consumed_files_transfer_duration, produced_files_count, produced_files_size,
                           produced_files_transfer_duration)
                           VALUES (%s, %s, %s, %s, 'stream', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                           RETURNING se_id""",
                        (we_id, activity_id, conf_id, rid, begin, end, duration, duration, init,
                         128 * conf_id, memory, len(consumed), sum(SIZES[n] for n in consumed), consumed_ms,
                         len(produced), sum(SIZES[n] for n in produced), produced_ms))
            se_id = cur.fetchone()[0]
            seeded.se_ids[(we_id, key)] = se_id
            for name in consumed:
                cur.execute("INSERT INTO execution_file (se_id, file_id, transfer_duration, transfer_type) "
                            "VALUES (%s, %s, %s, 'consumed')", (se_id, file_ids[name], consumed_ms / len(consumed)))
            for name in produced:
                cur.execute("INSERT INTO execution_file (se_id, file_id, transfer_duration, transfer_type) "
                            "VALUES (%s, %s, %s, 'produced')", (se_id, file_ids[name], produced_ms / len(produced)))
            if running:
                compute = 500.0
            cur.execute("INSERT INTO execution_statistics (se_id, statistics_id, value_float) VALUES (%s, %s, %s)",
                        (se_id, activity_id, compute))
            if activity_id == 3:
                cur.execute("INSERT INTO execution_statistics (se_id, statistics_id, value_string) "
                            "VALUES (%s, 5, %s)", (se_id, str(consumed)))
    for table, column in (("provider", "provider_id"), ("provider_configuration", "conf_id"),
                          ("workflow", "workflow_id"), ("workflow_activity", "activity_id"),
                          ("workflow_execution", "we_id"), ("statistics", "statistics_id")):
        cur.execute(f"SELECT setval(pg_get_serial_sequence('{table}', '{column}'), (SELECT MAX({column}) FROM {table}))")
    return seeded
