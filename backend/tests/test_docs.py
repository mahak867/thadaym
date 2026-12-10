"""FR-4 / FR-12: document generation, versioning, integrity content, Tamil output."""
import hashlib
import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from docx import Document

from c_fixtures import *  # noqa: F401,F403
from c_fixtures import audit_rows

DISCLAIMER = "This document is a processed extract. Original files are preserved unaltered."

TELECOM = {"operator_name": "Bharti Airtel Ltd", "operator_address": "Nodal Office, Chennai 600006",
           "numbers": "9876543210\n9123456780", "period_from": "01-03-2026", "period_to": "31-03-2026"}
BANK = {"bank_name": "Indian Bank", "bank_address": "Main Branch, Coimbatore", "accounts": "6012345678\n6098765432",
        "disputed_amount": "38,00,000", "period_from": "01-03-2026", "period_to": "31-03-2026"}
REPORT = {"summary": "Investment fraud of Rs 38,00,000 routed through mule accounts.",
          "findings": [{"indicator": "Rapid credit-then-debit", "details": "6 transfers moved within 5-20 minutes",
                        "source": "sbi_stmt.csv row 4"}],
          "recommendations": "Request CDR of the frequent contact; verify CAF address."}
EMAIL = {"to_email": "nodal@example.org", "nodal_officer_name": "Mr. Selvam", "operator_name": "Jio",
         "numbers": "9876543210", "period_from": "01-03-2026", "period_to": "31-03-2026"}


@pytest.fixture()
def tpl(dbconn):
    """name-prefix -> id of the seeded built-in templates."""
    dbconn.commit()
    rows = dbconn.execute("SELECT id, name, doc_kind, lang FROM templates WHERE created_by IS NULL").fetchall()

    def find(prefix, lang="en"):
        return next(r["id"] for r in rows if r["name"].startswith(prefix) and r["lang"] == lang)

    return find


def gen(client, headers, case, template_id, title, fields):
    return client.post(f"/api/cases/{case['id']}/documents", headers=headers,
                       json={"template_id": template_id, "title": title, "fields": fields})


def pdf_text(path) -> str:
    if shutil.which("pdftotext"):
        return subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True).stdout
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


def test_seeded_templates(dbconn):
    rows = dbconn.execute("SELECT name, doc_kind, lang FROM templates WHERE created_by IS NULL").fetchall()
    kinds = sorted((r["doc_kind"], r["lang"]) for r in rows)
    assert kinds == sorted([("LETTER", "en"), ("LETTER", "ta"), ("LETTER", "en"), ("LETTER", "ta"),
                            ("REPORT", "en"), ("REPORT", "en"), ("EMAIL", "en")])
    for r in rows:  # seed is idempotent: no duplicates
        assert sum(1 for x in rows if x["name"] == r["name"]) == 1


def test_template_fields_discovery(dbconn):
    from thadayam.docs import template_fields

    p = dbconn.execute("SELECT file_path FROM templates WHERE name LIKE 'Telecom data request%'").fetchone()["file_path"]
    f = template_fields(p)
    assert {"operator_name", "numbers", "period_from", "period_to", "crime_no", "io_name"} <= set(f)


def test_missing_fields_returns_422_list(app_client, io_h, case, tpl):
    r = gen(app_client, io_h, case, tpl("Telecom"), "Notice to Airtel", {"operator_name": "Airtel"})
    assert r.status_code == 422
    assert set(r.json()["missing_fields"]) == {"operator_address", "numbers", "period_from", "period_to"}


def test_blank_values_count_as_missing(app_client, io_h, case, tpl):
    f = dict(TELECOM, numbers="   ", operator_name="")
    r = gen(app_client, io_h, case, tpl("Telecom"), "Blank test", f)
    assert r.status_code == 422 and {"numbers", "operator_name"} <= set(r.json()["missing_fields"])


def test_missing_fields_leaves_no_output_or_row(app_client, io_h, case, tpl, dbconn):
    gen(app_client, io_h, case, tpl("Telecom"), "Nothing made", {})
    assert not (case["folder"] / "_thadayam_output").exists()
    assert audit_rows(dbconn, "DOC_GENERATE", case_id=case["id"]) == []


def test_case_station_blank_is_asked(app_client, io_h, folder, dbconn, tpl):
    from c_fixtures import new_case

    c = new_case(app_client, io_h, folder, station=None, district=None)
    r = gen(app_client, io_h, c, tpl("Telecom"), "No station", TELECOM)
    assert r.status_code == 422 and {"station", "district"} <= set(r.json()["missing_fields"])
    ok = gen(app_client, io_h, c, tpl("Telecom"), "No station", dict(TELECOM, station="Race Course", district="CBE"))
    assert ok.status_code == 201


def test_letter_has_docx_and_pdf_hashed(app_client, io_h, case, tpl):
    r = gen(app_client, io_h, case, tpl("Telecom"), "Notice to Airtel", TELECOM)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["version"] == 1 and d["doc_kind"] == "LETTER" and set(d["out_paths"]) == {"docx", "pdf"}
    for fmt, p in d["out_paths"].items():
        assert Path(p).is_file()
        assert hashlib.sha256(Path(p).read_bytes()).hexdigest() == d["sha256"][fmt]
    assert Path(d["out_paths"]["pdf"]).read_bytes()[:5] == b"%PDF-"
    out = case["folder"] / "_thadayam_output" / "Notice_to_Airtel" / "v1"
    assert out.is_dir() and Path(d["out_paths"]["docx"]).parent == out.resolve() or Path(d["out_paths"]["docx"]).parent == out
    text = pdf_text(d["out_paths"]["pdf"])
    assert case["crime_no"] in text and "Bharti Airtel Ltd" in text and "9876543210" in text and "9123456780" in text
    assert "Section 94" in text and "TAMIL NADU POLICE" in text


def test_versions_increment_and_never_overwrite(app_client, io_h, case, tpl):
    d1 = gen(app_client, io_h, case, tpl("Telecom"), "Notice to Airtel", TELECOM).json()
    snapshot = {k: Path(p).read_bytes() for k, p in d1["out_paths"].items()}
    d2 = gen(app_client, io_h, case, tpl("Telecom"), "Notice to Airtel", dict(TELECOM, period_to="15-03-2026")).json()
    d3 = gen(app_client, io_h, case, tpl("Telecom"), "Notice to Airtel", TELECOM).json()
    assert (d1["version"], d2["version"], d3["version"]) == (1, 2, 3)
    assert len({Path(d["out_paths"]["docx"]).parent for d in (d1, d2, d3)}) == 3
    for k, p in d1["out_paths"].items():
        assert Path(p).read_bytes() == snapshot[k]
    assert "15-03-2026" in pdf_text(d2["out_paths"]["pdf"])
    listing = app_client.get(f"/api/cases/{case['id']}/documents", headers=io_h).json()
    assert [d["version"] for d in listing] == [3, 2, 1]


def test_distinct_titles_have_own_version_sequences(app_client, io_h, case, tpl):
    a = gen(app_client, io_h, case, tpl("Telecom"), "Notice A", TELECOM).json()
    b = gen(app_client, io_h, case, tpl("Telecom"), "Notice B", TELECOM).json()
    assert a["version"] == 1 and b["version"] == 1


def all_builtin_payloads(tpl):
    return [(tpl("Telecom"), TELECOM), (tpl("தொலை", "ta"), TELECOM), (tpl("Bank"), BANK), (tpl("வங்கி", "ta"), BANK),
            (tpl("Case report"), REPORT), (tpl("BSA 2023 S.63"), {}), (tpl("Email draft"), EMAIL)]


def test_no_leftover_placeholders_in_any_builtin(app_client, io_h, case, tpl):
    for i, (tid, fields) in enumerate(all_builtin_payloads(tpl)):
        r = gen(app_client, io_h, case, tid, f"All {i}", fields)
        assert r.status_code == 201, (tid, r.text)
        for fmt, p in r.json()["out_paths"].items():
            if fmt == "docx":
                from thadayam.docs import docx_text

                t = docx_text(p)
            elif fmt == "pdf":
                t = pdf_text(p)
            else:
                t = Path(p).read_text(encoding="utf-8")
            for bad in ("{{", "}}", "{%", "%}", "None"):
                assert bad not in t, (tid, fmt, bad)


def test_leftover_placeholder_in_value_is_rejected_and_cleaned(dbconn, case, tpl):
    from thadayam.docs import DocError, generate

    user = dbconn.execute("SELECT * FROM users WHERE username='io.kumar'").fetchone()
    with pytest.raises(DocError):
        generate(dbconn, case["id"], tpl("Telecom"), "Leaky", dict(TELECOM, operator_name="Airtel {{ oops }}"), user)
    dbconn.rollback()
    assert not (case["folder"] / "_thadayam_output" / "Leaky" / "v1").exists()


def test_report_content(app_client, io_h, case, tpl):
    d = gen(app_client, io_h, case, tpl("Case report"), "Case Report", REPORT).json()
    assert d["doc_kind"] == "REPORT"
    from thadayam.docs import docx_text

    for text in (docx_text(d["out_paths"]["docx"]), pdf_text(d["out_paths"]["pdf"])):
        flat = " ".join(text.split())
        assert DISCLAIMER in flat
        assert case["crime_no"] in flat
        assert "Insp. R. Kumar" in flat and "io.kumar" in flat
        for ev in case["evidence"]:
            assert ev["rel_path"] in flat
        assert "Model name" in flat and "Model SHA-256" in flat
    docx = docx_text(d["out_paths"]["docx"])
    for ev in case["evidence"]:
        assert ev["sha256"] in docx
    assert d["model_sha256"] and d["model_sha256"] in docx and d["model_name"] in docx
    assert "Rapid credit-then-debit" in docx and "Investment fraud" in docx


def test_letter_and_email_have_only_case_user_timestamp(app_client, io_h, case, tpl):
    from thadayam.docs import docx_text

    letter = gen(app_client, io_h, case, tpl("Bank"), "Bank notice", BANK).json()
    t = docx_text(letter["out_paths"]["docx"])
    assert case["crime_no"] in t and "Insp. R. Kumar" in t and "io.kumar" in t
    assert DISCLAIMER not in t and "processed extract" not in t
    for ev in case["evidence"]:
        assert ev["sha256"] not in t and ev["rel_path"] not in t
    assert "Model" not in t
    email = gen(app_client, io_h, case, tpl("Email draft"), "Email to nodal", EMAIL).json()
    assert set(email["out_paths"]) == {"txt"}
    txt = Path(email["out_paths"]["txt"]).read_text(encoding="utf-8")
    assert case["crime_no"] in txt and "io.kumar" in txt and "To: nodal@example.org" in txt
    assert DISCLAIMER not in txt and ev["sha256"] not in txt
    assert email["sha256"]["txt"] == hashlib.sha256(txt.encode()).hexdigest()


def test_s63_part_a_lists_every_record_with_hash(app_client, io_h, case, tpl):
    from thadayam.docs import docx_text

    d = gen(app_client, io_h, case, tpl("BSA 2023 S.63"), "S63", {}).json()
    t = docx_text(d["out_paths"]["docx"])
    assert "SECTION 63" in t and "PART A" in t and "PART B" in t and "Expert" in t
    for ev in case["evidence"]:
        assert ev["rel_path"] in t and ev["sha256"] in t


def test_tamil_templates_render_in_docx_and_pdf(app_client, io_h, case, tpl):
    from thadayam.docs import docx_text

    d = gen(app_client, io_h, case, tpl("தொலை", "ta"), "தமிழ் அறிவிப்பு", TELECOM).json()
    t = docx_text(d["out_paths"]["docx"])
    assert "தமிழ்நாடு காவல்துறை" in t and "பிரிவு 94" in t and "Bharti Airtel Ltd" in t
    # the title is Tamil, so the output folder keeps its letters
    assert "தமிழ்_அறிவிப்பு" in d["out_paths"]["pdf"] or "தமிழ்" in d["out_paths"]["pdf"]
    ptxt = " ".join(pdf_text(d["out_paths"]["pdf"]).split())
    assert "தமிழ்நாடு" in ptxt and "பொருள்" in ptxt and "பெறுநர்" in ptxt
    fonts = subprocess.run(["pdffonts", d["out_paths"]["pdf"]], capture_output=True, text=True).stdout \
        if shutil.which("pdffonts") else ""
    if fonts:
        assert "FreeSerif" in fonts or "Tamil" in fonts or "Latha" in fonts  # a Tamil-capable font was embedded
    bank = gen(app_client, io_h, case, tpl("வங்கி", "ta"), "வங்கி கடிதம்", BANK)
    assert bank.status_code == 201
    assert "பிரிவு 106" in docx_text(bank.json()["out_paths"]["docx"])


def test_multiline_values_keep_line_breaks(app_client, io_h, case, tpl):
    from thadayam.docs import docx_text

    d = gen(app_client, io_h, case, tpl("Telecom"), "Lines", TELECOM).json()
    lines = docx_text(d["out_paths"]["docx"]).splitlines()
    assert any(l.strip() == "9876543210" or l.strip() == "9876543210\n9123456780" for l in lines) or \
        "9876543210" in "".join(lines)
    xml = zipfile.ZipFile(d["out_paths"]["docx"]).read("word/document.xml").decode()
    assert "<w:br/>" in xml


def test_values_are_xml_escaped(app_client, io_h, case, tpl):
    from thadayam.docs import docx_text

    d = gen(app_client, io_h, case, tpl("Telecom"), "Esc", dict(TELECOM, operator_name="Tata <Comm> & Co")).json()
    assert "Tata <Comm> & Co" in docx_text(d["out_paths"]["docx"])


def test_doc_generate_audit_has_hashes(app_client, io_h, case, tpl, dbconn):
    d = gen(app_client, io_h, case, tpl("Case report"), "Audit me", REPORT).json()
    rows = audit_rows(dbconn, "DOC_GENERATE", case_id=case["id"])
    assert len(rows) == 1
    det = rows[0]["detail"]
    assert det["sha256"] == d["sha256"] and det["version"] == 1 and det["title"] == "Audit me"
    assert {s["file"] for s in det["source_files"]} == {e["rel_path"] for e in case["evidence"]}
    assert rows[0]["username"] == "io.kumar"


def test_slugify_keeps_tamil_and_strips_unsafe():
    from thadayam.docs import slugify

    assert slugify("தமிழ் அறிவிப்பு") == "தமிழ்_அறிவிப்பு"
    assert slugify("../../etc/passwd") == "etc_passwd"
    assert slugify("a/b\\c:d") == "a_b_c_d"
    assert slugify("   ") == "document"


def test_title_path_traversal_stays_inside_output(app_client, io_h, case, tpl):
    d = gen(app_client, io_h, case, tpl("Email draft"), "../../escape", EMAIL).json()
    out = Path(d["out_paths"]["txt"]).resolve()
    assert (case["folder"] / "_thadayam_output").resolve() in out.parents


def test_uploaded_template_discovery_and_use(app_client, io_h, case, tmp_path):
    from docxtpl import DocxTemplate  # noqa: F401

    doc = Document()
    doc.add_paragraph("Case {{ crime_no }} dear {{ recipient }} regarding {{ topic }} {{ opt_note }}")
    p = tmp_path / "my.docx"
    doc.save(p)
    r = app_client.post("/api/templates", headers=io_h, data={"name": "Mine", "doc_kind": "LETTER", "lang": "en"},
                        files={"file": ("my.docx", p.read_bytes(),
                                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert r.status_code == 201, r.text
    t = r.json()
    assert {f["name"] for f in t["fields"]} == {"recipient", "topic", "opt_note"}
    miss = gen(app_client, io_h, case, t["id"], "Mine doc", {})
    assert set(miss.json()["missing_fields"]) == {"recipient", "topic"}  # opt_ fields are optional
    ok = gen(app_client, io_h, case, t["id"], "Mine doc", {"recipient": "Sir", "topic": "CDR"})
    assert ok.status_code == 201
    from thadayam.docs import docx_text

    txt = docx_text(ok.json()["out_paths"]["docx"])
    assert "dear Sir regarding CDR" in txt and case["crime_no"] in txt
    # even an uploaded LETTER template gets case no., user, timestamp (FR-4.3)
    assert "io.kumar" in txt


def test_uploaded_report_template_gets_integrity_block(app_client, io_h, case, tmp_path):
    doc = Document()
    doc.add_paragraph("Bare report {{ summary }}")
    p = tmp_path / "bare.docx"
    doc.save(p)
    t = app_client.post("/api/templates", headers=io_h, data={"name": "Bare", "doc_kind": "REPORT"},
                        files={"file": ("bare.docx", p.read_bytes(), "application/octet-stream")}).json()
    d = gen(app_client, io_h, case, t["id"], "Bare rep", {"summary": "s"}).json()
    from thadayam.docs import docx_text

    txt = docx_text(d["out_paths"]["docx"])
    assert DISCLAIMER in txt and case["crime_no"] in txt
    assert all(e["sha256"] in txt for e in case["evidence"]) and d["model_sha256"] in txt


def test_upload_rejects_bad_files(app_client, io_h):
    r = app_client.post("/api/templates", headers=io_h, data={"name": "x", "doc_kind": "LETTER"},
                        files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 422
    r = app_client.post("/api/templates", headers=io_h, data={"name": "x", "doc_kind": "LETTER"},
                        files={"file": ("x.docx", b"not a zip", "application/octet-stream")})
    assert r.status_code == 422
    r = app_client.post("/api/templates", headers=io_h, data={"name": "x", "doc_kind": "SECRET"},
                        files={"file": ("x.docx", b"", "application/octet-stream")})
    assert r.status_code == 422


def test_download_and_path_confinement(app_client, io_h, case, tpl, dbconn):
    d = gen(app_client, io_h, case, tpl("Telecom"), "Dl", TELECOM).json()
    r = app_client.get(f"/api/documents/{d['id']}/download?fmt=pdf", headers=io_h)
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    assert hashlib.sha256(r.content).hexdigest() == d["sha256"]["pdf"]
    assert app_client.get(f"/api/documents/{d['id']}/download?fmt=docx", headers=io_h).status_code == 200
    assert app_client.get(f"/api/documents/{d['id']}/download?fmt=txt", headers=io_h).status_code == 404
    assert app_client.get(f"/api/documents/{d['id']}/download?fmt=exe", headers=io_h).status_code == 422
    assert len(audit_rows(dbconn, "DOC_DOWNLOAD", case_id=case["id"])) == 2
    # a tampered out_paths row pointing outside the output folder is refused
    dbconn.execute("UPDATE generated_docs SET out_paths=%s::jsonb WHERE id=%s",
                   ('{"pdf": "/etc/passwd"}', d["id"]))
    dbconn.commit()
    assert app_client.get(f"/api/documents/{d['id']}/download?fmt=pdf", headers=io_h).status_code == 404
