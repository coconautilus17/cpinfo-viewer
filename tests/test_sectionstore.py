import threading
from collections import Counter
from pathlib import Path

from cpinfo_viewer import sectionstore as S


def _store(tmp_path, cache=8 << 20):
    return S.Store(tmp_path / "store", S.BlockCache(cache))


def test_put_and_read_any_range_across_blocks(tmp_path):
    st = _store(tmp_path)
    data = b"".join(b"line %07d of the text\n" % i for i in range(200_000))   # about 4.6 MB: several blocks
    h = st.put(data)
    assert h == S.digest(data) and st.size(h) == len(data)
    for a, z in ((0, 10), (S.BLOCK - 5, S.BLOCK + 5), (3 * S.BLOCK + 1, len(data)), (len(data) - 1, len(data))):
        assert st.read(h, a, z) == data[a:z]
    assert st.read(h, 5, 5) == b""


def test_same_text_is_stored_once_and_counted(tmp_path):
    st = _store(tmp_path)
    a = st.put(b"shared\n" * 1000)
    b = st.put(b"shared\n" * 1000)
    assert a == b and st.refs(a) == 2 and len(list((tmp_path / "store").rglob(a))) == 1
    st.release([a])
    assert st.refs(a) == 1 and st.path(a).exists()
    st.release([a])
    assert st.refs(a) == 0 and not st.path(a).exists()


def test_concurrent_puts_of_the_same_text_count_each_one(tmp_path):
    st = _store(tmp_path)
    data = b"x" * (3 * S.BLOCK) + b"tail\n"
    hs: list[str] = []
    ts = [threading.Thread(target=lambda: hs.append(st.put(data))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(set(hs)) == 1 and st.refs(hs[0]) == 8 and st.read(hs[0], 0, len(data)) == data
    assert not list((tmp_path / "store").rglob("*.tmp"))


def test_put_racing_a_release_to_zero_keeps_the_text(tmp_path):
    st = _store(tmp_path)
    data = b"race\n" * 5000
    h = st.put(data)
    stop = threading.Event()

    def churn():
        while not stop.is_set():
            st.release([st.put(data)])
    ts = [threading.Thread(target=churn) for _ in range(4)]
    [t.start() for t in ts]
    for _ in range(200):
        assert st.read(h, 0, len(data)) == data     # our reference keeps it readable throughout
    stop.set()
    [t.join() for t in ts]
    assert st.refs(h) == 1


def test_reconcile_rebuilds_counts_and_drops_unreferenced(tmp_path):
    st = _store(tmp_path)
    keep, gone = st.put(b"keep\n" * 10), st.put(b"gone\n" * 10)
    st.put(b"keep\n" * 10)
    (st.path(keep).parent / ".junk.tmp").write_bytes(b"half")
    missing = st.reconcile(Counter({keep: 3, "0" * 64: 1}))
    assert st.refs(keep) == 3 and st.refs(gone) == 0 and not st.path(gone).exists()
    assert missing == {"0" * 64}
    assert not list((tmp_path / "store").rglob("*.tmp"))


def test_cache_is_bounded_and_counts_hits(tmp_path):
    cache = S.BlockCache(2 * S.BLOCK)
    st = S.Store(tmp_path / "store", cache)
    h = st.put(b"y" * (4 * S.BLOCK))
    for i in range(4):
        st.read(h, i * S.BLOCK, i * S.BLOCK + 1)
    assert cache.bytes <= 2 * S.BLOCK and cache.misses == 4
    st.read(h, 3 * S.BLOCK, 3 * S.BLOCK + 1)
    assert cache.hits == 1


def test_pieced_text_reads_like_the_file(tmp_path):
    st = _store(tmp_path)
    info = tmp_path / "cpinfo.info"
    big = b"".join(b"big %06d\n" % i for i in range(20_000))     # its own piece (>= 64 KB)
    info.write_bytes(b"head\n" + b"small one\n" * 3 + big + b"small two\n" + big + b"end")
    b1 = 5 + 30                                                   # after "head" and the three small lines
    bounds = [0, 5, b1, b1 + len(big), b1 + len(big) + 10, info.stat().st_size - 3, info.stat().st_size]
    pieces = S.store_file(st, info, bounds)
    assert pieces[0][0] == 0 and pieces[-1][1] == info.stat().st_size
    assert len({h for _, _, h in pieces}) < len(pieces)                  # the two big runs share one stored piece
    t = S.PiecedText(st, info.stat().st_size, pieces)
    raw = info.read_bytes()
    for a, z in ((0, len(raw)), (3, 40), (len(raw) - 7, len(raw)), (40, 40 + len(big) + 30)):
        assert t.read(a, z) == raw[a:z]
    assert list(S.iter_lines(t, 0, len(raw)))[:2] == [b"head\n", b"small one\n"]
    assert b"".join(S.iter_lines(t, 0, len(raw))) == raw
