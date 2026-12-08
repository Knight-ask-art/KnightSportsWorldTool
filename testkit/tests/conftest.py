import pytest


@pytest.fixture(autouse=True)
def isolated_testkit_home(tmp_path, monkeypatch):
    monkeypatch.setenv("JHP_TESTKIT_HOME", str(tmp_path / "testkit-home"))
