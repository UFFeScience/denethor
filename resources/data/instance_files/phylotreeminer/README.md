# PhyloTreeMiner instances

The 38 scheduling instances built from the executions of the PhyloTreeMiner workflow recorded in the provenance
database. They are the measured instances used to evaluate the FLEXE+ scheduling heuristic. The file format is
described in [docs/instance_file_format.md](../../../../docs/instance_file_format.md).

`I{n}` in the file name is the number of input files of the workflow. Each instance comes from six workflow
executions: five on AWS Lambda, one per memory configuration (128 to 2048 MB), and one on the AWS EC2 reference VM.
The maximum running time and the maximum financial cost in the header come from the `rational` rule of the
instance generator, with its default margin of 25%.

`instances.csv` (`;` as field separator) lists the instances:

| Column | Content |
| --- | --- |
| `instance` | File name |
| `input_files` | Number of input files (n) |
| `execution_group` | Group of executions, 1 to 4, as described in [database/README.md](../../../../database/README.md) |
| `input_selection` | `first`: the first n input files in natural order; `random`: a random sample of n input files |
| `function_executions` | `we_id` of the five AWS Lambda executions |
| `vm_execution` | `we_id` of the AWS EC2 execution |
| `generator` | How the file compares with the one the instance generator writes from the database in its final state (below) |
| `sha256` | SHA-256 of the file |

## Generating an instance again

With the provenance database in its final state, the instance generator takes the `we_id` of the executions:

```bash
python src/generate_instances.py 68-72 124 --output-dir <folder>
```

The command above writes `I002_T7_C5_D18_VM5__fx68-72__vm124.txt`, equal byte for byte to `I002_T7_C5_D18_VM5.txt`.
The `generator` column says what to expect for each instance:

| Value | Instances | Meaning |
| --- | ---: | --- |
| `identical` | 31 | The generated file is equal byte for byte. |
| `last digit` | 2 | Some mean read times differ in the last digit (relative difference below 10⁻¹⁴), in 39 and 154 lines. The mean depends on the order in which the database adds the values. |
| `renumbered` | 5 | `I060` to `I100` number tasks and data sequentially and give the cost with all its digits; the generator writes the identifiers of the database and the cost with 14 decimal places. The DAG is the same; times agree to a relative difference of 10⁻¹⁴ and costs to 4 × 10⁻⁹. |
