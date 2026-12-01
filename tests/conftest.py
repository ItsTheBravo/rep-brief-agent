import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import pytest

# This clean copy has no real extract (data/brief.json), tenant config, logos or archived app files. Tests that need them,
# or that were written against real store and chain names, are listed in needs_private_inputs.txt and skipped.
_NEEDS_PRIVATE = {
    line.strip()
    for line in Path(__file__).with_name("needs_private_inputs.txt").read_text(encoding="utf-8").splitlines()
    if line.strip()
}


def pytest_collection_modifyitems(config, items):
    skip = pytest.mark.skip(reason="needs private data/config or real names (not in this copy)")
    for item in items:
        if item.nodeid in _NEEDS_PRIVATE:
            item.add_marker(skip)

collect_ignore = ['test_report_definition.py']

