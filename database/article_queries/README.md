# Queries of the article

The query and the provenance document that the article shows and that are not among the queries of
[`../provenance_queries/`](../provenance_queries/).

| File | Content |
| :--- | :--- |
| `sql/tree_constructor_duration_and_cost.sql` | Query Q4 extended with a cost column: mean duration of the `tree_constructor` activations in each execution environment and, on AWS Lambda, the cost of one million executions. |
| `outputs/tree_constructor_duration_and_cost.txt` | The result of the query, as printed by `psql` in the aligned format. |
| `outputs/derivation_path_ORTHOMCL625.provn` | The PROV-N document that the Provenance Exporter writes for the derivation path of the input file `ORTHOMCL625` in the execution `wetag_1745267033712`, with the default scope (`--scope main`, the activations that handle the same input as the file): 12 `wasDerivedFrom` statements. Query Q5 returns the 36 pairs of the full path, which is what `--scope full` exports. |

Both read the provenance database in its final state, restored as described in
[`../provenance_queries/README.md`](../provenance_queries/README.md). To check them, from the root of the repository:

```bash
python3 database/provenance_queries/validate.py database/article_queries
python src/export_provenance.py --file ORTHOMCL625 --execution wetag_1745267033712 --dsn postgresql:///denethor \
    | diff - database/article_queries/outputs/derivation_path_ORTHOMCL625.provn
```

`scripts/reproduce.sh` runs both checks, after restoring the database.
