"""Run the example workflow on an AWS EC2 instance (run this script on the instance).

The activities run in this process and write their logs to ``resources/logs/aws_ec2/``:

    python src/run_on_aws_ec2.py --dry-run
    python src/run_on_aws_ec2.py --inputs-from resources/logs/aws_lambda/run_metadata_<timestamp>.json

``--inputs-from`` repeats the input sets of a run on AWS Lambda, so both providers run the same inputs. The options
are those of :mod:`denethor.executor.run_cli` (``--help``).
"""
import sys

from denethor import constants as const
from denethor.executor.run_cli import main

if __name__ == "__main__":
    sys.exit(main(provider=const.AWS_EC2))
