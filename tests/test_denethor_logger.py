"""The Denethor loggers write the time of each line in UTC (the "Z" of the format), whatever the time zone of the
machine: on a VM or locally, the times of the activations are then comparable with those of the workflow
execution, which are in UTC."""
import logging
import os
import re
import time
from datetime import datetime, timezone

import pytest

from denethor.core import denethor_logger as dlh

LINE = re.compile(r"^\[INFO\] (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3})Z hello$")


@pytest.fixture
def three_hours_behind_utc():
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "BRT3"  # UTC-3, without the tz database
    time.tzset()
    assert time.localtime().tm_hour != time.gmtime().tm_hour
    yield
    if previous is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = previous
    time.tzset()


def _logged_time(logger, path):
    logger.info("hello")
    for handler in list(logger.handlers):
        handler.flush()
        handler.close()
        logger.removeHandler(handler)
    (line,) = path.read_text("utf-8").splitlines()
    match = LINE.match(line)
    assert match, line
    return datetime.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=timezone.utc)


def test_the_activity_logger_writes_utc(three_hours_behind_utc, tmp_path):
    env = {"aws_ec2": {"log.output_type": "file"},
           "denethor": {"log.path": str(tmp_path), "log.file": "log_[execution_tag]_[activity_name].log"}}
    logger = dlh.get_logger("wetag_1", "aws_ec2", "utc_test_activity", env)
    logged = _logged_time(logger, tmp_path / "log_wetag_1_utc_test_activity.log")
    assert abs((datetime.now(timezone.utc) - logged).total_seconds()) < 5


def test_the_simple_logger_writes_utc(three_hours_behind_utc, tmp_path):
    logger, path = dlh.get_simple_logger("utc_test_simple.log", str(tmp_path))
    logged = _logged_time(logger, tmp_path / "utc_test_simple.log")
    assert abs((datetime.now(timezone.utc) - logged).total_seconds()) < 5
