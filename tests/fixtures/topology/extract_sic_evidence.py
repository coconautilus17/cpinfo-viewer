"""Cut the SIC evidence fixtures from a lab management's full files (no running viewer needed):

    python tests/fixtures/topology/extract_sic_evidence.py <objects_5_0.C> <install_policy.elg> <cpm.elg> <out dir> <stem>

Objects are trimmed like extract.py does; the logs keep only their dated lines that start a block, the policy install
result lines and the gateway replies (the lines the topology map reads as SIC evidence)."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from extract import trim_objects  # noqa: E402

DATED = re.compile(r"^\d\d/\d\d/\d\d \d\d:\d\d:\d\d")
CPM = re.compile(r"XML reply: <transaction>|connectionState was changed to")


def trim_log(text: str, keep_dated: re.Pattern, keep_body: re.Pattern | None) -> str:
    out, block = [], False
    for line in text.splitlines():
        if DATED.match(line):
            block = bool(keep_dated.search(line))
            if block:
                out.append(line)
        elif block and keep_body is not None and keep_body.search(line):
            out.append(line)
    return "\n".join(out) + "\n"


def main(objects, install, cpm, out_dir, stem):
    out = Path(out_dir)
    (out / f"{stem}__objects.txt").write_text("# from /opt/CPsuite-R82/fw1/conf/objects_5_0.C\n" + trim_objects(Path(objects).read_text(errors="replace")))
    (out / f"{stem}__installpolicy.txt").write_text(trim_log(
        Path(install).read_text(errors="replace"), re.compile(r"Command's full output"),
        re.compile(r"policy installed successfully on|&2&Installation failed")))
    (out / f"{stem}__cpm.txt").write_text(trim_log(
        Path(cpm).read_text(errors="replace"), CPM, re.compile(r"^<sender>")))


if __name__ == "__main__":
    main(*sys.argv[1:])
