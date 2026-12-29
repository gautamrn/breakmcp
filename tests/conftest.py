import pytest


@pytest.fixture(autouse=True)
def no_saved_keys(tmp_path_factory, monkeypatch):
    """Keep tests away from the keys saved on this computer."""
    folder = tmp_path_factory.mktemp("keys")
    monkeypatch.setattr("breakmcp.keys.SAVED_KEYS", folder / "keys.env")
    monkeypatch.setattr("breakmcp.keys._can_ask", lambda: False)
