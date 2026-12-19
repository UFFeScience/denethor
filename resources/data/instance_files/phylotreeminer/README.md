# PhyloTreeMiner instances

The 38 scheduling instances built from the executions of the PhyloTreeMiner workflow recorded in the provenance
database. They are the measured instances used to evaluate the FLEXE+ scheduling heuristic. The file format is
described in [docs/instance_file_format.md](../../../../docs/instance_file_format.md).

The thesis uses 42 instances: these 38 and four larger ones (`I125_T376`, `I150_T451`, `I175_T526` and `I201_T604`),
which are not in this repository. The four were not executed: they were extrapolated from these executions, which
measured the download and upload times of every input file of the dataset and the execution times of
`tree_constructor` and `subtree_constructor`. In them, each transfer takes the time measured for the same file or,
without it, the mean of the files of similar size, and the execution times of the activations follow the trend of
the executions with n ≤ 100.

`I{n}` in the file name is the number of input files of the workflow. Each instance comes from six workflow
executions: five on AWS Lambda, one per memory configuration (128 to 2048 MB), and one on the AWS EC2 reference VM.
The maximum running time and the maximum financial cost in the header (T_M and C_M of the scheduling model) are
intermediate values, with a margin of 25% over the limits estimated for the instance, so that no feasible schedule is
excluded. They also normalize the two terms of the objective function of the scheduler, and values far above the
measured times and costs would distort that normalization. They come from the `rational` rule of the instance
generator, described in [docs/instance_file_format.md](../../../../docs/instance_file_format.md).

## Measured and estimated times

The instances take the transfer times and the time and cost matrix from the five AWS Lambda executions only; from the
AWS EC2 execution they take only the computation time of each task (`vm_cpu_time`, from the computation-time
statistic that each activity records, such as `tree_duration`). The EC2 transfers estimated by adjustment 06 and the makespans recalculated by adjustment 05 do not enter
them. One estimate does: the input transfer of `maf_database_creator` on AWS Lambda, recorded as zero because the
subtrees were packaged with the function, is the mean download time of the size range of each file in `file_metrics`
(applied before the dump in execution groups 1 to 3, and by adjustment 02 in group 4). It gives the read time of the
subtree files in the data section and is part of the duration, the read time and the cost of the
`maf_database_creator` tasks in the matrix, and so of the limits of the header; their computation time
(`task_time_cpu`, the duration without the transfers) does not include it. The rules are described in
[database/adjustments/README.md](../../../../database/adjustments/README.md), sections "The subtree cache in
`maf_database_creator`" and "The transfer in EC2 executions".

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
| `last digit` | 2 | Some mean read times differ in the last digit (relative difference below 10⁻¹⁴), in 39 and 154 lines. Floating-point sums can change in the last digits with the order of the operations, the database and its version; a difference of this size has no practical effect on the times and costs of the instance. |
| `renumbered` | 5 | `I060` to `I100` number tasks and data sequentially and give the cost with all its digits; the generator writes the identifiers of the database and the cost with 14 decimal places. The DAG is the same; times agree to a relative difference of 10⁻¹⁴ and costs to 4 × 10⁻⁹. These are not the files of release V1.0 (section "Release V1.0"). |

## Release V1.0

The files `I060` to `I100` are not the ones of release V1.0. Those were written by the earlier instance generator, in
the root of `resources/data/instance_files/`, from the database with the duplicated rows of `execution_file` that
adjustment 01 removes ([database/README.md](../../../../database/README.md)). Four of them, the ones whose Lambda
executions have those rows (`we_id` 280 to 297), were inconsistent: in `I070`, `I080`, `I090` and `I100` the header
announced 281, 241, 271 and 301 tasks, and the file had 211, 161, 181 and 201 task lines. Their time and cost limits
followed another rule (in `I100`, 6,015.10 s and USD 0.0136, against 131.25 s and USD 0.2496 in the file of this
folder).

The earlier instance sets of the repository (257 files), removed from this release, remain in tag V1.0, under
`resources/data/instance_files/`.
