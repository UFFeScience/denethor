LOG_RETRIEVAL_DELAY_MS = 10 * 1000


def is_offline() -> bool:
    """True when the import must not call AWS (set by --offline or DENETHOR_OFFLINE=1)."""
    import os
    return os.getenv("DENETHOR_OFFLINE", "").lower() in ("1", "true", "yes")


AWS_LAMBDA = 'aws_lambda'
AWS_EC2 = 'aws_ec2'
LOCAL = 'local'

MEMORY_128MB = 128
MEMORY_256MB = 256
MEMORY_512MB = 512
MEMORY_1024MB = 1024
MEMORY_2048MB = 2048

FOR_EACH_INPUT = "for_each_input"
FOR_ALL_INPUTS = "for_all_inputs"

# Code that opens workflow_execution.info for an execution that failed: "FAILED: <activity>: <type>: <message>"
FAILED_EXECUTION_CODE = "FAILED"
