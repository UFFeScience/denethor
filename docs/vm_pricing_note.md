# VM panel of the PhyloTreeMiner instances

The scheduling instances derived from the executions measured by Denethor offer five VMs with the AWS on-demand
price in the `sa-east-1` region, in dollars.
The panel is in the `vm_configurations` table of the dump (`database/backup_29-06-2025/vm_configurations.csv`).

## The panel

| VM | `vm_type` | vCPU | `cpu_slowdown` | USD/h | USD/s | `bandwidth` (Mbps) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | `t2.micro` | 1 | 1 | 0.0186 | 0.0000051667 | 1,250 |
| 2 | `t2.medium` | 2 | 0.5 | 0.0744 | 0.0000206667 | 1,250 |
| 3 | `t2.xlarge` | 4 | 0.25 | 0.2976 | 0.0000826667 | 5,000 |
| 4 | `t2.2xlarge` | 8 | 0.125 | 0.5952 | 0.0001653333 | 5,000 |
| 5 | `m6i.8xlarge` | 32 | 0.03125 | 2.4480 | 0.0006800000 | 12,500 |

All of them have `storage` of 8,192 MB. The cost per second of the instances is the price per hour divided by 3,600.
The CSV of the dump records VMs 1 to 4 with five significant digits (0.0000051670, 0.0000206670, 0.0000826720 and
0.0001653330; that of VM 3 is 16 × 0.0000051670); the relative difference from the quotient is smaller than 10⁻⁴. In
the database in the final state, the adjustment `database/adjustments/10_vm_cost_per_second.sql` records the quotient
with ten decimal places, which is the value of the instances.

The cost per unit of CPU work (cost per second × `cpu_slowdown`) grows in the ratio 1 : 2 : 4 : 4 : 4.11 from VM 1
to VM 5. The faster VMs are not proportionally cheaper, and speed and cost are competing criteria in the choice of
the VM.

The `INSERT` into `vm_configurations` in `database/maintenance/database_creation.sql` writes this panel, with the
quotient.

## The unit is the dollar

The three costs of the instances are in dollars:

1. **VM**: the on-demand price in the table above.
2. **Function**: the AWS Lambda rate, 0.0000166667 USD per GB-s plus 0.0000002 USD per invocation.
3. **Bucket**: the S3 table by volume range (`bucket_ranges`: 0.0405, 0.039 and 0.037 USD/GB).

`docs/instance_file_format.md` declares the cost in USD per second.

## The vCPU ladder

VMs 1 to 4 are the `t2` family of 1, 2, 4 and 8 vCPU; the family ends at 8 vCPU (`t2.2xlarge`). VM 5 is the
`m6i.8xlarge`, of 32 vCPU. The slowdown index of each VM is 1/vCPU.

## VM 1 is the measured machine

The CPU time of the activations on the VM (`vm_cpu_time`) comes from the instrumented statistics (`tree_duration`,
`subtree_duration`, `maf_db_creator_duration`, `maf_db_aggregator_duration`) of the EC2 executions. The database has
a single EC2 configuration:

```text
provider.csv               2;AWS EC2;aws_ec2
provider_configuration.csv 6;2;0;1;1024;8192     -> 1 vCPU, 1024 MB of memory, 8192 MB of disk
```

1 vCPU, 1 GiB of memory and 8 GiB of disk are the `t2.micro`, and the `storage` of 8,192 MB is that of the five rows
of `vm_configurations`. For this reason VM 1 has `cpu_slowdown` 1: the measured times are its own. The times of VMs 2
to 5 are that measurement multiplied by `cpu_slowdown`, which assumes perfect parallelization across the vCPUs.
