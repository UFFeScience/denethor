-- =====================================================================================================
-- 10) COST PER SECOND OF THE VMS = PRICE PER HOUR / 3600, WITH TEN DECIMAL PLACES
--     Independent of the other adjustments. Run from this folder:
--         psql -d denethor -v ON_ERROR_STOP=1 -f 10_vm_cost_per_second.sql
--     Dry run: sed 's/^COMMIT;/ROLLBACK;/' 10_vm_cost_per_second.sql | \
--              psql -d denethor -v ON_ERROR_STOP=1
--
-- Why: vm_configurations.cost stores the AWS on-demand price (sa-east-1, dollar) per second. The dump
-- has VMs 1 to 4 with five significant digits (0.0000051670, 0.0000206670, 0.0000826720 and
-- 0.0001653330; that of VM 3 is 16 x that of VM 1). The scheduling instances in use carry the
-- quotient of the price per hour by 3600 with ten decimal places (0.0000051667, 0.0000206667,
-- 0.0000826667 and 0.0001653333). The relative difference is smaller than 1e-4, but it changes the VM
-- block of the instance file and, when the VM enters the cost limit, the header. With this adjustment
-- the instance generator (src/denethor/instance_generator) writes the same block as those instances.
--
-- What it does:
--   a) stores the costs of the dump in vm_configurations_original_values (vm_id, cost);
--   b) UPDATE cost = round(price per hour / 3600, 10) in the VMs whose cost differs. Prices per hour:
--      t2.micro 0.0186; t2.medium 0.0744; t2.xlarge 0.2976; t2.2xlarge 0.5952; m6i.8xlarge 2.4480.
-- cpu_slowdown, storage and bandwidth do not change. No query in provenance_queries/ reads
-- vm_configurations.
-- Idempotent: (a) only inserts what has not been stored yet; (b) only touches rows whose cost differs
-- from the target.
-- Expected result: INSERT 0 5 / UPDATE 4; the check lists the five VMs with the new cost and that of
-- the dump.
-- Rollback: UPDATE vm_configurations v SET cost = o.cost FROM vm_configurations_original_values o
--           WHERE o.vm_id = v.vm_id;
-- =====================================================================================================
BEGIN;
SET LOCAL lock_timeout = '15s';

CREATE TABLE IF NOT EXISTS vm_configurations_original_values (
    vm_id    integer PRIMARY KEY REFERENCES vm_configurations(vm_id),
    cost     numeric(18,10) NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO vm_configurations_original_values (vm_id, cost)
SELECT vm_id, cost
FROM   vm_configurations
ON CONFLICT (vm_id) DO NOTHING;

WITH price (vm_type, usd_per_hour) AS (VALUES
    ('t2.micro',    0.0186),
    ('t2.medium',   0.0744),
    ('t2.xlarge',   0.2976),
    ('t2.2xlarge',  0.5952),
    ('m6i.8xlarge', 2.4480)
)
UPDATE vm_configurations v
SET    cost = round(p.usd_per_hour / 3600, 10)
FROM   price p
WHERE  p.vm_type = v.vm_type
  AND  v.cost <> round(p.usd_per_hour / 3600, 10);

-- Check
SELECT v.vm_id, v.vm_type, v.cpu_slowdown, v.cost, o.cost AS cost_dump, round(v.cost * 3600, 4) AS usd_per_hour
FROM   vm_configurations v
JOIN   vm_configurations_original_values o ON o.vm_id = v.vm_id
ORDER  BY v.vm_id;

COMMIT;
