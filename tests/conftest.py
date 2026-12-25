import pytest

import main


@pytest.fixture(autouse=True)
def separate_results(tmp_path, monkeypatch):
    """Tests must never write to the user's real results."""
    monkeypatch.setattr(main, "DATABASE", tmp_path / "data" / "trafficlens.db")
    monkeypatch.setattr(main, "BACKUPS", tmp_path / "backups")
