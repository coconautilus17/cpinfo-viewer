import pytest

from cpinfo_viewer.config import Settings
from cpinfo_viewer.shares import ShareStore


@pytest.fixture
def store(tmp_path):
    return ShareStore(Settings(data_dir=tmp_path / "d"))


def test_share_roundtrip(store):
    state = {"entry": "a" * 32, "tabs": [{"section": 3, "viewer": "Text Viewer"}], "active": 0, "line": 120,
             "search": {"q": "cpm", "mode": "word", "scope": "ticked"}, "ticked": ["Memory"], "profile": "alice",
             "highlight": [120, 124]}
    code = store.create("a" * 32, state)
    assert len(code) == 8 and code.isalnum()
    got = store.get(code)
    assert got["entry"] == "a" * 32 and got["state"] == state


def test_share_unknown_404(store):
    with pytest.raises(KeyError):
        store.get("nope1234")


def test_codes_are_unique(store):
    codes = {store.create("b" * 32, {}) for _ in range(200)}
    assert len(codes) == 200


def test_state_must_be_object_and_small(store):
    with pytest.raises(ValueError):
        store.create("a" * 32, ["not", "a", "dict"])
    with pytest.raises(ValueError):
        store.create("a" * 32, {"x": "y" * 70_000})
