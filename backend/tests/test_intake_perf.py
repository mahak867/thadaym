"""Performance: a 100,000-row CDR must parse in under 120 seconds (FR-16)."""
import time

import pytest

from a_fixtures import USER, a_conn, a_synth, load_generator, new_case  # noqa: F401
from thadayam import intake


@pytest.mark.slow
def test_parse_100k_row_cdr(a_conn, tmp_path, capsys):
    gen = load_generator()
    gen.generate(tmp_path, seed=7, big=True)
    cid = new_case(a_conn, "TEST/PERF/1", tmp_path / "case_A")
    files = intake.scan(a_conn, cid, USER)
    big = next(f for f in files if f["rel_path"].endswith("airtel_cdr_bulk_100k.csv"))
    t0 = time.perf_counter()
    s = intake.parse(a_conn, cid, [big["id"]], USER)[0]
    elapsed = time.perf_counter() - t0
    with capsys.disabled():
        print(f"\n[perf] parsed {s['rows_ok']} CDR rows (incl. identifier rebuild) in {elapsed:.1f}s")
    assert (s["rows_read"], s["rows_ok"], s["rows_rejected"]) == (100000, 100000, 0)
    assert elapsed < 120
    n = a_conn.execute("SELECT count(*) n FROM cdr WHERE file_id=%s", (big["id"],)).fetchone()["n"]
    assert n == 100000
