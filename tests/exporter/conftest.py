"""Fixtures of the tests of the Provenance Exporter: the hand-made database of :mod:`support.seed`."""
import pytest
from sqlalchemy import create_engine

from denethor.exporter import lineage
from support.seed import Seeded, seed_provenance


def sqlalchemy_url(dsn: str) -> str:
    """The SQLAlchemy URL of a scratch DSN (``host=<socket dir> user=... dbname=...``)."""
    parts = dict(part.split("=", 1) for part in dsn.split())
    return f"postgresql+psycopg2://{parts['user']}@/{parts['dbname']}?host={parts['host']}"


@pytest.fixture
def seeded(provdb) -> Seeded:
    """A scratch database with the three executions of :mod:`support.seed`."""
    return seed_provenance(provdb)


@pytest.fixture
def url(seeded) -> str:
    return sqlalchemy_url(seeded.dsn)


@pytest.fixture
def load(url):
    """``load(ref)``: the execution ``ref`` (we_id or tag) read by the Exporter."""
    engine = create_engine(url)

    def _load(ref):
        with engine.connect() as conn:
            return lineage.load_execution(conn, str(ref))

    yield _load
    engine.dispose()
