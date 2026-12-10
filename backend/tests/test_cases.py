"""FR-2: cases linked to one existing, IO-chosen folder."""
from pathlib import Path

from c_fixtures import *  # noqa: F401,F403
from c_fixtures import audit_rows, new_case


def _body(folder, **o):
    b = {"crime_no": "CCW/CBE/2026/" + str(abs(hash(str(folder) + str(o))))[:8], "incident_date": "2026-03-14",
         "station": "Race Course", "district": "Coimbatore", "description": "d", "folder_path": str(folder)}
    b.update(o)
    return b


def test_folder_must_exist_and_is_never_created(app_client, io_h, tmp_path):
    missing = tmp_path / "does" / "not" / "exist"
    r = app_client.post("/api/cases", json=_body(missing), headers=io_h)
    assert r.status_code == 422 and "does not exist" in r.json()["detail"]
    assert not missing.exists() and not (tmp_path / "does").exists()


def test_folder_must_be_directory(app_client, io_h, tmp_path):
    f = tmp_path / "file.txt"
    f.write_text("x")
    assert app_client.post("/api/cases", json=_body(f), headers=io_h).status_code == 422


def test_folder_must_be_absolute_and_present(app_client, io_h):
    assert app_client.post("/api/cases", json=_body("relative/dir"), headers=io_h).status_code == 422
    assert app_client.post("/api/cases", json=_body(""), headers=io_h).status_code == 422


def test_crime_no_required_and_unique(app_client, io_h, folder):
    assert app_client.post("/api/cases", json=_body(folder, crime_no="  "), headers=io_h).status_code == 422
    c = new_case(app_client, io_h, folder)
    r = app_client.post("/api/cases", json=_body(folder, crime_no=c["crime_no"]), headers=io_h)
    assert r.status_code == 409


def test_bad_incident_date(app_client, io_h, folder):
    assert app_client.post("/api/cases", json=_body(folder, incident_date="14/03/2026"), headers=io_h).status_code == 422


def test_create_fields_and_audit(app_client, io_h, folder, dbconn):
    c = new_case(app_client, io_h, folder)
    assert c["status"] == "OPEN" and c["station"] == "Race Course" and c["incident_date"] == "2026-03-14"
    assert Path(c["folder_path"]) == folder.resolve()
    assert len(audit_rows(dbconn, "CASE_CREATE", case_id=c["id"])) == 1
    fa = audit_rows(dbconn, "FOLDER_ASSIGN", case_id=c["id"])
    assert len(fa) == 1 and fa[0]["detail"]["folder_path"] == str(folder.resolve())


def test_get_case_with_files_audits_open(app_client, io_h, case, dbconn):
    r = app_client.get(f"/api/cases/{case['id']}", headers=io_h)
    assert r.status_code == 200
    d = r.json()
    assert [f["rel_path"] for f in d["files"]] == ["airtel_cdr.csv", "sbi_stmt.csv"]
    assert d["files"][0]["sha256"] == case["evidence"][0]["sha256"]
    assert len(audit_rows(dbconn, "CASE_OPEN", case_id=case["id"])) == 1


def test_get_missing_case_404(app_client, io_h):
    assert app_client.get("/api/cases/987654", headers=io_h).status_code == 404


def test_list_has_file_count_and_last_activity(app_client, io_h, case):
    app_client.get(f"/api/cases/{case['id']}", headers=io_h)
    rows = app_client.get("/api/cases", headers=io_h).json()
    mine = next(r for r in rows if r["id"] == case["id"])
    assert set(mine) >= {"id", "crime_no", "station", "district", "status", "updated_at", "file_count",
                         "last_activity"}
    assert mine["file_count"] == 2 and mine["last_activity"]
    # most recently active case first
    assert rows[0]["id"] == case["id"]


def test_last_activity_tracks_latest_audit_entry(app_client, io_h, case, dbconn):
    first = next(r for r in app_client.get("/api/cases", headers=io_h).json() if r["id"] == case["id"])
    app_client.get(f"/api/cases/{case['id']}", headers=io_h)
    second = next(r for r in app_client.get("/api/cases", headers=io_h).json() if r["id"] == case["id"])
    assert second["last_activity"] > first["last_activity"]
