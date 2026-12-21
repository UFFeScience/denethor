"""The Provenance Exporter over the hand-made lineage of ``support.seed``: PROV-N, PROV-JSON, PROV-XML, DOT and SVG.

In the 128 MB execution, ORTHOMCL1 goes through tree_constructor (one tree), subtree_constructor (two subtrees),
maf_database_creator (each of the two creators reads the three subtrees of both inputs) and the aggregator.
"""
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import psycopg2
import pytest
from prov.model import (ProvActivity, ProvAgent, ProvAssociation, ProvDerivation, ProvDocument, ProvEntity,
                        ProvGeneration, ProvUsage)

from denethor.exporter import graph, lineage, provdoc
from support import seed

FIXTURES = Path(__file__).parent / "fixtures"
KINDS = {"entity": ProvEntity, "agent": ProvAgent, "activity": ProvActivity, "used": ProvUsage,
         "wasGeneratedBy": ProvGeneration, "wasDerivedFrom": ProvDerivation, "wasAssociatedWith": ProvAssociation}


def _lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def _counts(document: ProvDocument) -> dict[str, int]:
    return {name: len(list(document.get_records(kind))) for name, kind in KINDS.items()}


def _derivation(load, ref, file, profile="summary", **lens):
    return provdoc.build(lineage.derivation(load(ref), file, **lens), profile, derivations=True)


def test_prov_n_of_one_input_is_the_expected_document(seeded, load):
    model = _derivation(load, seeded.complete, "ORTHOMCL1")
    assert _lines(provdoc.serialize(model, "provn")) == _lines((FIXTURES / "ORTHOMCL1.provn").read_text("utf-8"))
    assert model.statements == 31 and model.counts() == {
        "entity": 6, "agent": 1, "activity": 4, "used": 5, "wasGeneratedBy": 5, "wasDerivedFrom": 6,
        "wasAssociatedWith": 4}


def test_prov_json_and_xml_parse_back_to_the_same_document(seeded, load):
    model = _derivation(load, 1, "ORTHOMCL1")
    from_json = ProvDocument.deserialize(content=provdoc.serialize(model, "json"), format="json")
    from_xml = ProvDocument.deserialize(content=provdoc.serialize(model, "xml"), format="xml")
    assert from_json == from_xml
    assert sorted(_lines(from_json.get_provn())) == sorted(_lines(provdoc.serialize(model, "provn")))
    assert _counts(from_json) == model.counts()


def test_dot_has_one_edge_per_relation(seeded, load):
    lines = provdoc.serialize(_derivation(load, 1, "ORTHOMCL1"), "dot").strip().splitlines()
    assert lines[0] == "digraph prov {" and lines[-1] == "}"
    edges = [line for line in lines if " -> " in line]
    assert len(edges) == 5 + 5 + 6 + 4
    assert sum('label="wasDerivedFrom"' in line for line in edges) == 6
    assert sum("shape=ellipse" in line for line in lines) == 6 and sum("shape=house" in line for line in lines) == 1


def test_full_scope_has_the_rows_of_query_q5(seeded, load, repo_root):
    """The ``full`` scope of a file is the derivation path of query Q5 (database/provenance_queries/sql)."""
    model = _derivation(load, seeded.complete, "ORTHOMCL1", scope="full")
    sql = (repo_root / "database/provenance_queries/sql/Q05_derivation_path.sql").read_text("utf-8")
    sql = sql.replace("'wetag_1745267033712'", f"'{seeded.complete}'").replace("'ORTHOMCL625'", "'ORTHOMCL1'")
    connection = psycopg2.connect(seeded.dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            rows = cursor.fetchall()
    finally:
        connection.close()
    assert model.counts()["wasDerivedFrom"] == len(rows) == 9
    assert model.counts()["entity"] == 7


def test_backward_from_the_final_output_covers_both_inputs(seeded, load):
    selection = lineage.derivation(load(1), seed.FINAL, direction="backward")
    assert selection.scope == "full" and selection.notes      # the output does not belong to a single input
    counts = provdoc.build(selection, "summary").counts()
    assert counts["entity"] == len(seed.SIZES)
    assert counts["wasDerivedFrom"] == 2 + 3 + 3 + 2 + 1 + 1 + 1     # aggregator, creators, subtrees, trees
    one_level = dict(direction="backward", levels=1)
    # main scope: the subtree of the other input is consumed but belongs to another path
    assert _derivation(load, 1, "mafdb_aaaa1111.json", **one_level).counts()["entity"] == 3
    assert _derivation(load, 1, "mafdb_aaaa1111.json", scope="full", **one_level).counts()["entity"] == 4


def test_detailed_profile_has_one_activity_per_activation(seeded, load):
    document = ProvDocument.deserialize(
        content=provdoc.serialize(_derivation(load, 1, "ORTHOMCL1", profile="detailed"), "json"), format="json")
    activities = {str(record.identifier) for record in document.get_records(ProvActivity)}
    assert f"dn:tree_constructor_{seed.request_id(1, 1)[:8]}" in activities and len(activities) == 4
    entities = {str(record.identifier): record for record in document.get_records(ProvEntity)}
    assert "dn:tree_ORTHOMCL2_Inner1.nexus" in entities         # consumed by the creator, off the main path
    attributes = {str(k): v for k, v in entities["dn:ORTHOMCL1"].attributes}
    assert attributes["dn:sha256"] == seed.sha256("ORTHOMCL1") and attributes["dn:bytes"] == 1000
    agent = next(iter(document.get_records(ProvAgent)))
    assert str(agent.identifier) == "dn:aws_lambda_128" and "prov:SoftwareAgent" in str(agent.get_attribute(
        "prov:type"))


def test_activation_lens(seeded, load):
    model = provdoc.build(lineage.activation(load(1), seeded.se_ids[(1, "maf0")]), "detailed")
    document = ProvDocument.deserialize(content=provdoc.serialize(model, "json"), format="json")
    assert _counts(document) == {"entity": 4, "agent": 1, "activity": 1, "used": 3, "wasGeneratedBy": 1,
                                 "wasDerivedFrom": 3, "wasAssociatedWith": 1}
    activity = next(iter(document.get_records(ProvActivity)))
    assert activity.get_startTime() is not None and activity.get_endTime() is not None
    assert provdoc.build(lineage.activation(load(1), seeded.se_ids[(1, "agg")]), "detailed").counts()["used"] == 2


def test_execution_lens(seeded, load):
    selection = lineage.execution(load(seeded.complete))
    counts = provdoc.build(selection, "summary", derivations=False).counts()
    assert selection.lens == "execution" and counts["activity"] == 4
    assert counts["entity"] == len(seed.SIZES) and counts["wasDerivedFrom"] == 0
    with_derivations = ProvDocument.deserialize(
        content=provdoc.serialize(provdoc.build(selection, "summary", derivations=True), "json"), format="json")
    assert _counts(with_derivations)["wasDerivedFrom"] == 1 + 1 + 2 + 1 + 3 + 3 + 2
    stacked = [n for n in graph.layout(graph.build(selection, "summary")).nodes if n.stacked]
    assert {n.label[0] for n in stacked} == {"2 files", "3 files"}


def test_svg_is_well_formed(seeded, load):
    selection = lineage.derivation(load(1), "ORTHOMCL1")
    svg = graph.to_svg(graph.layout(graph.build(selection, "summary")), relations={"used", "gen"}, labels=False,
                       title=selection.title)
    root = ElementTree.fromstring(svg)
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert root.find("{http://www.w3.org/2000/svg}title").text.endswith(seed.tag(1))
    assert "wasDerivedFrom" not in svg


def test_an_execution_still_running_is_read_again(seeded, load):
    assert provdoc.build(lineage.execution(load(seeded.running)), "summary").counts()["activity"] == 1
    connection = psycopg2.connect(seeded.dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO service_execution (we_id, activity_id, provider_conf_id, request_id,
                              start_time, end_time, duration) SELECT 3, 2, 1, 'late', end_time, end_time, 800
                              FROM service_execution WHERE we_id = 3 RETURNING se_id""")
            se_id = cursor.fetchone()[0]
            cursor.execute("INSERT INTO execution_file (se_id, file_id, transfer_duration, transfer_type) "
                           "VALUES (%s, %s, 10, 'consumed')", (se_id, seeded.file_ids["tree_ORTHOMCL1.nexus"]))
        connection.commit()
    finally:
        connection.close()
    data = load(seeded.running)
    assert provdoc.build(lineage.execution(data), "summary").counts()["activity"] == 2
    assert provdoc.build(lineage.activation(data, se_id), "detailed").counts()["used"] == 1


def test_drawing_too_large_is_refused_but_the_document_is_not(seeded, load, monkeypatch):
    monkeypatch.setattr(graph, "MAX_NODES", 3)
    selection = lineage.derivation(load(1), "ORTHOMCL1")
    with pytest.raises(graph.TooLarge):
        graph.build(selection, "summary")
    assert provdoc.serialize(provdoc.build(selection, "summary"), "provn").startswith("document")


def test_unknown_references(seeded, load):
    assert load("wetag_0") is None
    assert lineage.derivation(load(1), "nothing") is None
    assert lineage.activation(load(1), 10 ** 6) is None
