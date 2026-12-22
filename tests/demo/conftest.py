import datetime as dt

import pytest

from ap.demo import build_world, describe_world

TODAY = dt.date(2026, 3, 16)


@pytest.fixture(scope="session")
def world_home(tmp_path_factory):
    """The 1391 Accounts Payable folder of a freshly built world."""
    return build_world(tmp_path_factory.mktemp("world"), TODAY)


@pytest.fixture(scope="session")
def world():
    """The same world as data, with the tracker rows numbered."""
    w = describe_world(TODAY)
    w.rows.sort(key=lambda r: (r.received, r.vendor, str(r.number)))
    for i, row in enumerate(w.rows, 3):
        row.row = i
    return w
