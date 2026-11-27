from dataclasses import asdict
from pathlib import Path

import pytest

import reference_parser
from conftest import samples_dir
from cpinfo_viewer.parser import parse


def _same(path: Path):
    a, b = parse(path), reference_parser.parse(path)
    assert a.cpinfo_version == b.cpinfo_version
    assert len(a.sections) == len(b.sections)
    for x, y in zip(a.sections, b.sections):
        assert asdict(x) == asdict(y), (x, y)


def test_equivalent_on_synthetic(modern_info, big_info):
    _same(modern_info)
    _same(big_info)


def test_equivalent_on_edge_cases(tmp_path):
    eq, d24, d66 = "=" * 46, "-" * 24, "-" * 66
    cases = {
        "crlf.info": f"{eq}\r\nA\r\n{eq}\r\nx\r\n{d24}\r\nsub\r\n{d24}\r\ny\r\n",
        "noeol.info": f"{eq}\nA\n{eq}\nlast line without newline",
        "adjacent.info": f"{eq}\nA\n{eq}\n{eq}\nB\n{eq}\n{eq}\n{eq}\nC\n",
        "empty_name.info": f"{eq}\n\n{eq}\nbody\n",
        "start_marker.info": f"{eq}\nFirst\n{eq}\n{d66}\nnot/a/path\n{d66}\n{d66}\n/real/file\n{d66}\nbegin 0666 x\n",
        "dashes_in_file.info": f"{d66}\n/a/b\n{d66}\n{d24}\nnot a sub\n{d24}\n{eq}\nB\n{eq}\n",
        "long_dashes.info": f"{eq}\nA\n{eq}\n{'-' * 25}\nnot a marker\n{'-' * 25}\n",
    }
    for name, text in cases.items():
        p = tmp_path / name
        p.write_bytes(text.encode())
        _same(p)


@pytest.mark.skipif(not samples_dir(), reason="no CPINFO_SAMPLES_DIR")
def test_equivalent_on_real_samples():
    d = samples_dir()
    for p in [d / "small.cpinfo", *d.glob("r82-*/**/*.info")]:
        if p.exists():
            _same(p)
