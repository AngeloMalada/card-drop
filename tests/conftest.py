import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pricing  # noqa: E402


@pytest.fixture
def price_dir(tmp_path, monkeypatch):
    """Point pricing at an empty temp dir with no data loaded."""
    monkeypatch.setattr(pricing, "PRICE_DIR", tmp_path)
    monkeypatch.setattr(pricing, "DATA_DATE", None)
    monkeypatch.setattr(pricing, "_loaded_date", None)
    return tmp_path
