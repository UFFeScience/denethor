r"""Run the example workflow on AWS Lambda.

    python src/run_on_aws_lambda.py --dry-run          # print the plan of the default run and stop
    python src/run_on_aws_lambda.py                    # the default run: one execution, first:2, 128 MB
    python src/run_on_aws_lambda.py --memory 128 256 512 1024 2048 \
        --inputs first:2 --inputs first:5 --inputs first:10
    python src/run_on_aws_lambda.py --inputs random:5 --seed 42 --import

The options are those of :mod:`denethor.executor.run_cli` (``--help``). The run metadata file is written to
``resources/logs/aws_lambda/``; ``src/import_provenance.py`` imports it (or ``--import``, after each execution).
"""
import sys

from denethor import constants as const
from denethor.executor.run_cli import main

if __name__ == "__main__":
    sys.exit(main(provider=const.AWS_LAMBDA))
