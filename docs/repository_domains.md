# Repository Domains

This repository intentionally keeps related parts in a single codebase.

## 1) Denethor core
- Purpose: execute the workflow, capture its provenance, export the provenance as W3C PROV and generate
  scheduling instances from the recorded executions.
- Main paths:
- `src/denethor/`
- `src/run_on_aws_lambda.py`
- `src/run_on_aws_ec2.py`
- `src/run_locally.py`
- `src/import_provenance.py`
- `src/export_provenance.py`
- `src/generate_instances.py`

## 2) Provenance database
- Purpose: the schema, the maintenance and adjustment scripts, the published database and the evaluation queries.
- Main path:
- `database/`

## 3) Example workflow (Lambda/Local/VM)
- Purpose: executable scientific workflow used as workload and metric source.
- Main paths:
- `src/lambda/`
- `conf/workflow_spec.json`

## 4) file_metrics utility
- Purpose: small utility for file transfer time measurements (upload/download).
- Main path:
- `src/file_metrics/`

## 5) Instance validation
- Purpose: validate the consistency of instance files.
- Main paths:
- `src/denethor/instance_generator/validation.py`
- `src/generate_instances.py --validate` (command line)

## Why all in one repository?
Operationally, these parts depend on each other in the same execution and data lifecycle:
workflow execution -> metrics/provenance capture -> provenance database -> instance generation -> validation.
