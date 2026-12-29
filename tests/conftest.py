import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
from make_synthetic import make_gz, make_synthetic, make_tar_gz  # noqa: E402


@pytest.fixture(scope="session")
def out(tmp_path_factory) -> Path:
    """Where this run writes its made-up cpinfos: its own folder, so test runs beside each other never share one."""
    return tmp_path_factory.mktemp("synthetic")


@pytest.fixture(autouse=True)
def _isolated_global_profile(tmp_path_factory, monkeypatch):
    """Tests must never write the shipped global profile in the repo: point it at an empty temp folder."""
    import cpinfo_viewer.config as config
    monkeypatch.setattr(config, "GLOBAL_DIR", tmp_path_factory.mktemp("global_profile"))


@pytest.fixture(scope="session")
def modern_info(out) -> Path:
    return make_synthetic(out)


@pytest.fixture(scope="session")
def modern_gz(modern_info) -> Path:
    return make_gz(modern_info)


@pytest.fixture(scope="session")
def modern_tar_gz(modern_info) -> Path:
    return make_tar_gz(modern_info)


@pytest.fixture(scope="session")
def big_info(out) -> Path:
    return make_synthetic(out / "big", big_lines=300_000, name="big.info")


def samples_dir() -> Path | None:
    d = os.environ.get("CPINFO_SAMPLES_DIR")
    return Path(d).expanduser() if d else None
