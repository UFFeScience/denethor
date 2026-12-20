"""Run the example workflow locally, with no cloud provider.

The activities run in this process; the logs go to ``resources/logs/local/`` and the console:

    python src/run_locally.py --dry-run
    python src/run_locally.py --inputs ORTHOMCL1,ORTHOMCL256

The options are those of :mod:`denethor.executor.run_cli` (``--help``). Local executions are not imported in this
release.
"""
import sys

from denethor import constants as const
from denethor.executor.run_cli import main

if __name__ == "__main__":
    sys.exit(main(provider=const.LOCAL))
