"""Programmatic builders for the built-in .docx / .txt templates.

Templates use docxtpl (Jinja) placeholders. Auto-filled fields are listed in
`thadayam.docs.generator.AUTO_FIELDS`; every other placeholder is a user field and is
mandatory unless it has a default here or its name starts with `opt_`.
"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

TEMPLATE_DIR = Path(__file__).with_name("builtin_templates")

LATIN_FONT = "Times New Roman"
TAMIL_FONT = "Latha"
MONO_FONT = "Courier New"
DISCLAIMER = "This document is a processed extract. Original files are preserved unaltered."


# ----------------------------------------------------------------------------- helpers
def _set_fonts(rpr_owner, latin: str, cs: str) -> None:
    rpr = rpr_owner.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for attr, name in (("w:ascii", latin), ("w:hAnsi", latin), ("w:eastAsia", latin), ("w:cs", cs)):
        fonts.set(qn(attr), name)


def _new_doc(ta: bool = False) -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.2)
    sec.top_margin, sec.bottom_margin = Cm(1.8), Cm(2.0)
    normal = doc.styles["Normal"]
    normal.font.size = Pt(11)
    normal.font.name = LATIN_FONT
    _set_fonts(normal.element, LATIN_FONT, TAMIL_FONT)
    # complex-script size too (Tamil)
    rpr = normal.element.get_or_add_rPr()
    szcs = OxmlElement("w:szCs")
    szcs.set(qn("w:val"), "22")
    rpr.append(szcs)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15
    return doc


def _run(p, text: str, bold=False, size: float | None = None, mono=False, italic=False):
    r = p.add_run(text)
    r.bold = bold
    r.italic = italic
    if size:
        r.font.size = Pt(size)
    if mono:
        r.font.name = MONO_FONT
    _set_fonts(r._r, MONO_FONT if mono else LATIN_FONT, TAMIL_FONT)
    return r


def _para(doc_or_cell, text: str = "", bold=False, size=None, align=None, after=None, before=None,
          italic=False, mono=False, keep=False):
    p = doc_or_cell.add_paragraph()
    if text:
        _run(p, text, bold=bold, size=size, italic=italic, mono=mono)
    if align == "center":
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif align == "justify":
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    elif align == "right":
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if after is not None:
        p.paragraph_format.space_after = Pt(after)
    if before is not None:
        p.paragraph_format.space_before = Pt(before)
    if keep:
        p.paragraph_format.keep_with_next = True
    return p


def _rule(p) -> None:
    ppr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "12"), ("w:space", "1"), ("w:color", "1F3864")):
        bottom.set(qn(k), v)
    borders.append(bottom)
    ppr.append(borders)


def _letterhead(doc, ta: bool) -> None:
    if ta:
        _para(doc, "தமிழ்நாடு காவல்துறை — சைபர் குற்றப் பிரிவு", bold=True, size=15, align="center", after=0)
        _para(doc, "TAMIL NADU POLICE — CYBER CRIME WING", bold=True, size=12, align="center", after=0)
    else:
        _para(doc, "TAMIL NADU POLICE — CYBER CRIME WING", bold=True, size=15, align="center", after=0)
    p = _para(doc, "{{ station }}, {{ district }}", size=11, align="center", after=8)
    _rule(p)


def _ref_date(doc, ta: bool) -> None:
    p = _para(doc, "", after=10)
    p.paragraph_format.tab_stops.add_tab_stop(Cm(16.6), WD_TAB_ALIGNMENT.RIGHT)
    _run(p, ("பார்வை எண்: " if ta else "Ref. No.: ") + "{{ ref_no }}", bold=True)
    _run(p, "\t" + ("நாள்: " if ta else "Date: ") + "{{ date }}", bold=True)


def _footer(doc, ta: bool) -> None:
    f = doc.sections[0].footer
    p = f.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if ta:
        txt = "குற்ற எண்: {{ crime_no }} | தயாரித்தவர்: {{ generated_by }} | {{ generated_at }}"
    else:
        txt = "Crime No. {{ crime_no }} | Prepared by {{ generated_by }} | {{ generated_at }}"
    _run(p, txt, size=8.5, italic=True)


def _sig(doc, ta: bool) -> None:
    _para(doc, "தங்கள் உண்மையுள்ள," if ta else "Yours faithfully,", before=14, after=28, keep=True)
    _para(doc, "({{ io_name }})", bold=True, after=0, keep=True)
    _para(doc, "{{ io_designation }}", after=0, keep=True)
    _para(doc, "{{ station }}, {{ district }}", after=0)


def _numbered(doc, num: str, text: str, indent=0.0):
    p = _para(doc, "", align="justify", after=6)
    p.paragraph_format.left_indent = Cm(0.8 + indent)
    p.paragraph_format.first_line_indent = Cm(-0.8)
    _run(p, f"{num}\t" if num else "")
    p.paragraph_format.tab_stops.add_tab_stop(Cm(0.8 + indent))
    _run(p, text)
    return p


def _shade(cell, color: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tcpr.append(shd)


def _table(doc, widths_cm: list[float], header: list[str] | None = None):
    t = doc.add_table(rows=0, cols=len(widths_cm))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for col, w in zip(t.columns, widths_cm):
        col.width = Cm(w)
    if header:
        cells = t.add_row().cells
        for c, h, w in zip(cells, header, widths_cm):
            c.width = Cm(w)
            c.paragraphs[0].paragraph_format.space_after = Pt(2)
            _run(c.paragraphs[0], h, bold=True, size=9.5)
            _shade(c, "D9E2F3")
    return t


def _row(table, widths_cm, texts, size=9.5, mono_cols=(), bold_first=False):
    cells = table.add_row().cells
    for i, (c, txt, w) in enumerate(zip(cells, texts, widths_cm)):
        c.width = Cm(w)
        p = c.paragraphs[0]
        p.paragraph_format.space_after = Pt(2)
        if txt:
            _run(p, txt, size=7 if i in mono_cols else size, mono=i in mono_cols, bold=bold_first and i == 0)
    return cells


def _loop_rows(table, widths_cm, start_tag: str, row_texts: list[str], end_tag: str, size=9.5, mono_cols=()):
    """docxtpl row loop: a tag row, the repeated row, and a closing tag row."""
    _row(table, widths_cm, [start_tag] + [""] * (len(widths_cm) - 1))
    _row(table, widths_cm, row_texts, size=size, mono_cols=mono_cols)
    _row(table, widths_cm, [end_tag] + [""] * (len(widths_cm) - 1))


# ----------------------------------------------------------------------------- field metadata
def F(name, label, label_ta=None, default=None, kind="text", help_=None):
    """Field metadata entry stored in templates.fields."""
    d = {"name": name, "label": label, "label_ta": label_ta or label, "default": default, "type": kind}
    if help_:
        d["help"] = help_
    return d


_DESIG = F("io_designation", "Designation of signing officer", "கையொப்பமிடும் அலுவலரின் பதவி",
           default="Inspector of Police")
_DESIG_TA = F("io_designation", "Designation of signing officer", "கையொப்பமிடும் அலுவலரின் பதவி",
              default="காவல் ஆய்வாளர்")
_PERIOD = [F("period_from", "Period from (dd-mm-yyyy)", "காலம் தொடக்கம் (நாள்-மாதம்-ஆண்டு)"),
           F("period_to", "Period to (dd-mm-yyyy)", "காலம் முடிவு (நாள்-மாதம்-ஆண்டு)")]


# ----------------------------------------------------------------------------- templates
def build_telecom(path: Path, ta: bool) -> None:
    doc = _new_doc(ta)
    _letterhead(doc, ta)
    _ref_date(doc, ta)
    if ta:
        _para(doc, "பெறுநர்", bold=True, after=0)
        for t in ("நோடல் அலுவலர் அவர்கள்,", "{{ operator_name }},", "{{ operator_address }}."):
            _para(doc, t, after=0)
        _para(doc, "", after=4)
        _para(doc, "ஐயா / அம்மையீர்,", after=6)
        p = _para(doc, "", after=8, align="justify")
        _run(p, "பொருள்: ", bold=True)
        _run(p, "குற்ற எண் {{ crime_no }} — பாரதிய நாகரிக் சுரக்ஷா சன்ஹிதா, 2023, பிரிவு 94-இன் கீழ் "
                "{{ records_requested }} வழங்கக் கோருதல் — தொடர்பாக.", bold=True)
        _numbered(doc, "1.", "மேற்கண்ட பொருள் குறித்து, {{ district }} மாவட்டம், {{ station }} காவல் நிலைய "
                  "குற்ற எண் {{ crime_no }} வழக்கு விசாரணையில் உள்ளது.")
        _numbered(doc, "2.", "பாரதிய நாகரிக் சுரக்ஷா சன்ஹிதா, 2023-இன் பிரிவு 94-இல் வழங்கப்பட்டுள்ள அதிகாரத்தின்படி, "
                  "கீழ்க்காணும் கைபேசி எண்(கள்) தொடர்பான மின்னணுப் பதிவுகளை {{ period_from }} முதல் "
                  "{{ period_to }} வரையிலான காலத்திற்கு வழங்குமாறு கேட்டுக்கொள்கிறேன்:")
        p = _para(doc, "{{ numbers }}", bold=True, after=6)
        p.paragraph_format.left_indent = Cm(1.4)
        _numbered(doc, "3.", "கோரப்படும் பதிவுகள்: {{ records_requested }}.")
        _numbered(doc, "4.", "மேற்படி பதிவுகளை மின்னணு வடிவில் (CSV/XLSX), செல் ஐடி, கோபுர முகவரி, IMEI மற்றும் IMSI "
                  "விவரங்களுடன், பாரதிய சாக்ஷிய அதினியம், 2023-இன் பிரிவு 63-இன் கீழான சான்றிதழுடன் சேர்த்து, "
                  "கீழ்க்கையொப்பமிட்டவருக்கு அனுப்பிவைக்குமாறு கேட்டுக்கொள்கிறேன். கால அவகாசம்: இக்கடிதம் "
                  "கிடைத்த நாளிலிருந்து {{ reply_within }}.")
        _numbered(doc, "5.", "இக்கோரிக்கை இரகசியமானது. சம்பந்தப்பட்ட சந்தாதாரருக்கு இதனை வெளியிட வேண்டாம் என்றும் "
                  "கேட்டுக்கொள்கிறேன்.")
    else:
        _para(doc, "To,", after=0)
        for t in ("The Nodal Officer,", "{{ operator_name }},", "{{ operator_address }}."):
            _para(doc, t, after=0)
        _para(doc, "", after=4)
        _para(doc, "Sir / Madam,", after=6)
        p = _para(doc, "", after=8, align="justify")
        _run(p, "Sub: ", bold=True)
        _run(p, "Request for production of {{ records_requested }} under Section 94 of the Bharatiya Nagarik "
                "Suraksha Sanhita, 2023 — Crime No. {{ crime_no }} of {{ station }} Police Station — reg.", bold=True)
        _numbered(doc, "1.", "A case in Crime No. {{ crime_no }} of {{ station }} Police Station, {{ district }} "
                  "District, is under investigation by the undersigned.")
        _numbered(doc, "2.", "In exercise of the powers under Section 94 of the Bharatiya Nagarik Suraksha Sanhita, "
                  "2023, you are requested to produce the electronic records described below for the following "
                  "mobile number(s) for the period from {{ period_from }} to {{ period_to }}:")
        p = _para(doc, "{{ numbers }}", bold=True, after=6)
        p.paragraph_format.left_indent = Cm(1.4)
        _numbered(doc, "3.", "Records requested: {{ records_requested }}.")
        _numbered(doc, "4.", "The records may please be furnished in electronic form (CSV/XLSX), including cell ID, "
                  "tower address, IMEI and IMSI details where applicable, together with a certificate under "
                  "Section 63 of the Bharatiya Sakshya Adhiniyam, 2023, to the undersigned. Time allowed: "
                  "{{ reply_within }} from receipt of this letter.")
        _numbered(doc, "5.", "This request is confidential. Kindly do not disclose it to the subscriber(s) concerned.")
    _sig(doc, ta)
    _footer(doc, ta)
    doc.save(path)


def build_bank(path: Path, ta: bool) -> None:
    doc = _new_doc(ta)
    _letterhead(doc, ta)
    _ref_date(doc, ta)
    if ta:
        _para(doc, "பெறுநர்", bold=True, after=0)
        for t in ("நோடல் அலுவலர் / கிளை மேலாளர் அவர்கள்,", "{{ bank_name }},", "{{ bank_address }}."):
            _para(doc, t, after=0)
        _para(doc, "", after=4)
        _para(doc, "ஐயா / அம்மையீர்,", after=6)
        p = _para(doc, "", after=8, align="justify")
        _run(p, "பொருள்: ", bold=True)
        _run(p, "குற்ற எண் {{ crime_no }} — சந்தேகத்துக்குரிய வங்கிக் கணக்குகளை முடக்கம் செய்யவும், KYC "
                "விவரங்கள் மற்றும் கணக்கு அறிக்கை வழங்கவும் கோருதல் — தொடர்பாக.", bold=True)
        _numbered(doc, "1.", "{{ district }} மாவட்டம், {{ station }} காவல் நிலைய குற்ற எண் {{ crime_no }} வழக்கில், "
                  "மோசடியாகப் பெறப்பட்ட பணம் கீழ்க்காணும் கணக்குகளுக்கு / கணக்குகளிலிருந்து மாற்றப்பட்டதாகச் "
                  "சந்தேகிக்கப்படுகிறது:")
        p = _para(doc, "{{ accounts }}", bold=True, after=6)
        p.paragraph_format.left_indent = Cm(1.4)
        _numbered(doc, "2.", "பாரதிய நாகரிக் சுரக்ஷா சன்ஹிதா, 2023-இன் பிரிவு 106-இன் கீழ், மேற்படி கணக்குகளில் "
                  "ரூ. {{ disputed_amount }} அளவுக்கு (இருப்புத் தொகை அதைவிடக் குறைவாக இருப்பின் இருப்புத் தொகை "
                  "அளவுக்கு) பற்று வைப்பதைத் தடை செய்து முடக்கம் செய்யுமாறும், மேற்கொண்ட நடவடிக்கையை உடனடியாகத் "
                  "தெரிவிக்குமாறும் கேட்டுக்கொள்கிறேன்.")
        _numbered(doc, "3.", "மேலும், அதே சட்டத்தின் பிரிவு 94-இன் கீழ், பின்வரும் ஆவணங்கள் / பதிவுகளை வழங்குமாறு "
                  "கேட்டுக்கொள்கிறேன்:")
        _numbered(doc, "(அ)", "கணக்குத் தொடங்கும் படிவம் உள்ளிட்ட KYC ஆவணங்கள் (புகைப்படம், அடையாளச் சான்று, "
                  "முகவரிச் சான்று, பதிவு செய்யப்பட்ட கைபேசி எண்);", indent=0.8)
        _numbered(doc, "(ஆ)", "{{ period_from }} முதல் {{ period_to }} வரையிலான கணக்கு அறிக்கை (CSV/XLSX மற்றும் "
                  "PDF வடிவில்);", indent=0.8)
        _numbered(doc, "(இ)", "இணையவழி / கைபேசி வங்கிச் சேவை உள்நுழைவு விவரங்கள் (IP முகவரி, சாதன அடையாளம்) "
                  "மற்றும் UPI / IMPS / NEFT பரிவர்த்தனை குறிப்பு எண்கள்;", indent=0.8)
        _numbered(doc, "(ஈ)", "பாரதிய சாக்ஷிய அதினியம், 2023-இன் பிரிவு 63-இன் கீழான சான்றிதழ்.", indent=0.8)
        _numbered(doc, "4.", "கால அவகாசம்: இக்கடிதம் கிடைத்த நாளிலிருந்து {{ reply_within }}. இக்கோரிக்கை இரகசியமானது; "
                  "கணக்கு வைத்திருப்போருக்கு இதனை வெளியிட வேண்டாம் என்றும் கேட்டுக்கொள்கிறேன்.")
    else:
        _para(doc, "To,", after=0)
        for t in ("The Nodal Officer / Branch Manager,", "{{ bank_name }},", "{{ bank_address }}."):
            _para(doc, t, after=0)
        _para(doc, "", after=4)
        _para(doc, "Sir / Madam,", after=6)
        p = _para(doc, "", after=8, align="justify")
        _run(p, "Sub: ", bold=True)
        _run(p, "Request to freeze the account(s) and to furnish KYC documents and statement of account under "
                "Sections 94 and 106 of the Bharatiya Nagarik Suraksha Sanhita, 2023 — Crime No. {{ crime_no }} "
                "of {{ station }} Police Station — reg.", bold=True)
        _numbered(doc, "1.", "In Crime No. {{ crime_no }} of {{ station }} Police Station, {{ district }} District, "
                  "it is suspected that money obtained by fraud was credited to or transferred from the following "
                  "account(s) held with your bank:")
        p = _para(doc, "{{ accounts }}", bold=True, after=6)
        p.paragraph_format.left_indent = Cm(1.4)
        _numbered(doc, "2.", "Under Section 106 of the Bharatiya Nagarik Suraksha Sanhita, 2023, you are requested to "
                  "freeze / place a debit restriction on the said account(s) to the extent of Rs. "
                  "{{ disputed_amount }} (or the available balance, if lower), and to confirm the action taken "
                  "without delay.")
        _numbered(doc, "3.", "Further, under Section 94 of the same Sanhita, you are requested to produce the following:")
        _numbered(doc, "(a)", "KYC documents including the account opening form (photograph, identity proof, address "
                  "proof and registered mobile number);", indent=0.8)
        _numbered(doc, "(b)", "statement of account from {{ period_from }} to {{ period_to }}, in electronic form "
                  "(CSV/XLSX) and PDF;", indent=0.8)
        _numbered(doc, "(c)", "internet / mobile banking login details (IP address, device identifier) and UPI / "
                  "IMPS / NEFT transaction reference numbers for the period;", indent=0.8)
        _numbered(doc, "(d)", "a certificate under Section 63 of the Bharatiya Sakshya Adhiniyam, 2023.", indent=0.8)
        _numbered(doc, "4.", "Time allowed: {{ reply_within }} from receipt of this letter. This request is "
                  "confidential; kindly do not disclose it to the account holder(s).")
    _sig(doc, ta)
    _footer(doc, ta)
    doc.save(path)


def build_report(path: Path) -> None:
    doc = _new_doc()
    _para(doc, "TAMIL NADU POLICE — CYBER CRIME WING", bold=True, size=15, align="center", after=0)
    p = _para(doc, "CASE REPORT — {{ doc_title }}", bold=True, size=12, align="center", after=8)
    _rule(p)
    _para(doc, "1. Case details", bold=True, size=12, before=4, keep=True)
    w = [4.2, 12.4]
    t = _table(doc, w)
    for k, v in (("Crime No.", "{{ crime_no }}"), ("Police Station", "{{ station }}"),
                 ("District", "{{ district }}"), ("Incident date", "{{ incident_date }}"),
                 ("Investigating Officer", "{{ io_name }}"), ("Description", "{{ case_description }}")):
        _row(t, w, [k, v], bold_first=True)
    _para(doc, "2. Summary", bold=True, size=12, before=10, keep=True)
    _para(doc, "{{ summary }}", align="justify")
    _para(doc, "3. Findings", bold=True, size=12, before=8, keep=True)
    _para(doc, "The findings below are indicators for the Investigating Officer to verify. They are not "
               "conclusions of guilt.", italic=True, size=10)
    w = [1.0, 4.4, 7.4, 3.8]
    t = _table(doc, w, ["No.", "Indicator", "Details", "Source (file / row or page)"])
    _loop_rows(t, w, "{%tr for r in findings %}",
               ["{{ loop.index }}", "{{ r.indicator }}", "{{ r.details }}", "{{ r.source }}"], "{%tr endfor %}")
    _para(doc, "4. Recommended next steps", bold=True, size=12, before=10, keep=True)
    _para(doc, "{{ recommendations }}", align="justify")
    _para(doc, "5. Source files and integrity (SHA-256)", bold=True, size=12, before=8, keep=True)
    w = [3.6, 1.5, 1.6, 9.9]
    t = _table(doc, w, ["File", "Type", "Size (bytes)", "SHA-256 (raw bytes, first read)"])
    _loop_rows(t, w, "{%tr for f in files %}",
               ["{{ f.name }}", "{{ f.record_type }}", "{{ f.size }}", "{{ f.sha256 }}"], "{%tr endfor %}",
               mono_cols=(3,))
    _para(doc, "6. Generation details", bold=True, size=12, before=10, keep=True)
    w = [4.2, 12.4]
    t = _table(doc, w)
    for k, v in (("Case number", "{{ crime_no }}"), ("Generated by", "{{ generated_by }}"),
                 ("Generated at", "{{ generated_at }}"), ("Model name", "{{ model_name }}"),
                 ("Model version", "{{ model_version }}"), ("Model SHA-256", "{{ model_sha256 }}")):
        _row(t, w, [k, v], bold_first=True)
    _para(doc, DISCLAIMER, bold=True, before=12, align="center")
    doc.save(path)


def build_s63(path: Path) -> None:
    doc = _new_doc()
    _para(doc, "TAMIL NADU POLICE — CYBER CRIME WING", bold=True, size=14, align="center", after=0)
    _para(doc, "{{ station }}, {{ district }}", align="center", after=4)
    p = _para(doc, "CERTIFICATE UNDER SECTION 63(4)(c) OF THE BHARATIYA SAKSHYA ADHINIYAM, 2023", bold=True,
              size=12, align="center", after=0)
    _para(doc, "PART A (to be filled by the party / person in charge of the device)", bold=True, align="center",
          after=2)
    p = _para(doc, "DRAFT prepared by the system. The signatory must verify every entry before signing.", italic=True,
              size=9.5, align="center", after=6)
    _rule(p)
    _para(doc, "Crime No. {{ crime_no }}    |    Ref. No.: {{ ref_no }}    |    Date: {{ date }}", bold=True)
    _para(doc, "I, {{ io_name }} ({{ certifier_designation }}), do hereby solemnly affirm and sincerely state and "
               "submit as follows:", align="justify")
    _numbered(doc, "1.", "I have produced the electronic records listed below. They were taken from the following "
              "device / digital record source: {{ device_description }}.")
    _numbered(doc, "2.", "The records were received and processed in connection with Crime No. {{ crime_no }} of "
              "{{ station }} Police Station, {{ district }} District. Each record was hashed on its raw bytes at the "
              "time of first read, using the SHA-256 algorithm; the hash value of each record is stated in the table. "
              "The original files are preserved unaltered.")
    _numbered(doc, "3.", "The electronic records and their SHA-256 hash values are:")
    w = [0.9, 3.4, 1.6, 10.7]
    t = _table(doc, w, ["No.", "Electronic record (file name)", "Size (bytes)", "SHA-256"])
    _loop_rows(t, w, "{%tr for f in files %}",
               ["{{ loop.index }}", "{{ f.name }}", "{{ f.size }}", "{{ f.sha256 }}"], "{%tr endfor %}",
               mono_cols=(3,))
    _para(doc, "", after=4)
    _numbered(doc, "4.", "I state that the above is true and correct to the best of my knowledge and belief.")
    _para(doc, "Place: {{ station }}", before=10, after=0)
    _para(doc, "Date: {{ date }}", after=18)
    _para(doc, "({{ io_name }})", bold=True, align="right", after=0)
    _para(doc, "{{ certifier_designation }}", align="right", after=10)
    p = _para(doc, "PART B — to be completed and signed by an Expert. Part B is not part of this draft; the Expert must "
                   "separately examine the records and certify in the prescribed form.", italic=True, size=10,
              align="justify", before=8)
    _rule(p)
    w = [4.2, 12.4]
    t = _table(doc, w)
    for k, v in (("Case number", "{{ crime_no }}"), ("Generated by", "{{ generated_by }}"),
                 ("Generated at", "{{ generated_at }}"), ("Model name", "{{ model_name }}"),
                 ("Model version", "{{ model_version }}"), ("Model SHA-256", "{{ model_sha256 }}")):
        _row(t, w, [k, v], bold_first=True)
    _para(doc, DISCLAIMER, bold=True, before=10, align="center")
    doc.save(path)


EMAIL_TEXT = """\
To: {{ to_email }}
Subject: Request under Section 94 BNSS for {{ records_requested }} - Crime No. {{ crime_no }}

Dear {{ nodal_officer_name }},
Nodal Officer, {{ operator_name }}

A case in Crime No. {{ crime_no }} of {{ station }} Police Station, {{ district }} District, is under
investigation. Under Section 94 of the Bharatiya Nagarik Suraksha Sanhita, 2023, kindly provide
{{ records_requested }} for the following number(s) for the period {{ period_from }} to {{ period_to }}:

{{ numbers }}

Please send the records in electronic form (CSV/XLSX) with the certificate under Section 63 of the
Bharatiya Sakshya Adhiniyam, 2023. The formal letter bearing Ref. No. {{ ref_no }} is being sent separately.
Time allowed: {{ reply_within }}.

Regards,
{{ io_name }}
{{ io_designation }}, {{ station }}, {{ district }}

--
Crime No. {{ crime_no }} | Prepared by {{ generated_by }} | {{ generated_at }}
"""


def build_email(path: Path) -> None:
    path.write_text(EMAIL_TEXT, encoding="utf-8")


# ----------------------------------------------------------------------------- registry
_TELECOM_FIELDS = [
    F("operator_name", "Telecom operator", "தொலைத்தொடர்பு நிறுவனம்"),
    F("operator_address", "Operator nodal office address", "நிறுவனத்தின் நோடல் அலுவலக முகவரி"),
    F("numbers", "Mobile number(s), one per line", "கைபேசி எண்(கள்), ஒரு வரிக்கு ஒன்று", kind="multiline"),
    *_PERIOD,
    F("records_requested", "Records requested", "கோரப்படும் பதிவுகள்",
      default="Call Detail Records (CDR), IPDR and Customer Application Form (CAF)"),
    F("reply_within", "Time allowed", "கால அவகாசம்", default="7 (seven) days"),
    _DESIG,
]
_TELECOM_FIELDS_TA = [dict(f) for f in _TELECOM_FIELDS]
for _f in _TELECOM_FIELDS_TA:
    if _f["name"] == "records_requested":
        _f["default"] = "அழைப்பு விவரப் பதிவுகள் (CDR), IPDR மற்றும் சந்தாதாரர் விண்ணப்பப் படிவம் (CAF)"
    if _f["name"] == "reply_within":
        _f["default"] = "7 (ஏழு) நாட்கள்"
    if _f["name"] == "io_designation":
        _f["default"] = "காவல் ஆய்வாளர்"

_BANK_FIELDS = [
    F("bank_name", "Bank name", "வங்கியின் பெயர்"),
    F("bank_address", "Bank nodal office / branch address", "வங்கியின் நோடல் அலுவலகம் / கிளை முகவரி"),
    F("accounts", "Account number(s), one per line", "கணக்கு எண்(கள்), ஒரு வரிக்கு ஒன்று", kind="multiline"),
    F("disputed_amount", "Disputed amount (Rs.)", "சர்ச்சைக்குரிய தொகை (ரூ.)"),
    *_PERIOD,
    F("reply_within", "Time allowed", "கால அவகாசம்", default="7 (seven) days"),
    _DESIG,
]
_BANK_FIELDS_TA = [dict(f) for f in _BANK_FIELDS]
for _f in _BANK_FIELDS_TA:
    if _f["name"] == "reply_within":
        _f["default"] = "7 (ஏழு) நாட்கள்"
    if _f["name"] == "io_designation":
        _f["default"] = "காவல் ஆய்வாளர்"

BUILTINS: list[dict] = [
    {"name": "Telecom data request - BNSS S.94 (English)", "doc_kind": "LETTER", "lang": "en",
     "file": "telecom_request_en.docx", "build": lambda p: build_telecom(p, False), "fields": _TELECOM_FIELDS},
    {"name": "தொலைத்தொடர்பு தரவு கோரிக்கை - BNSS பிரிவு 94 (தமிழ்)", "doc_kind": "LETTER", "lang": "ta",
     "file": "telecom_request_ta.docx", "build": lambda p: build_telecom(p, True), "fields": _TELECOM_FIELDS_TA},
    {"name": "Bank freeze / KYC / statement request (English)", "doc_kind": "LETTER", "lang": "en",
     "file": "bank_request_en.docx", "build": lambda p: build_bank(p, False), "fields": _BANK_FIELDS},
    {"name": "வங்கிக் கணக்கு முடக்கம் / KYC / கணக்கு அறிக்கை கோரிக்கை (தமிழ்)", "doc_kind": "LETTER", "lang": "ta",
     "file": "bank_request_ta.docx", "build": lambda p: build_bank(p, True), "fields": _BANK_FIELDS_TA},
    {"name": "Case report", "doc_kind": "REPORT", "lang": "en", "file": "case_report_en.docx",
     "build": build_report,
     "fields": [F("summary", "Summary of the case", "வழக்கின் சுருக்கம்", kind="multiline"),
                F("findings", "Findings (list of {indicator, details, source})", "கண்டறிதல்கள்", kind="list"),
                F("recommendations", "Recommended next steps", "பரிந்துரைக்கப்படும் அடுத்த நடவடிக்கைகள்",
                  kind="multiline")]},
    {"name": "BSA 2023 S.63 certificate - Part A (draft)", "doc_kind": "REPORT", "lang": "en",
     "file": "s63_part_a_en.docx", "build": build_s63,
     "fields": [F("certifier_designation", "Designation of certifying person", default="Investigating Officer"),
                F("device_description", "Device / source of the electronic records",
                  default="the case folder evidence files as received by the Investigating Officer")]},
    {"name": "Email draft to nodal officer", "doc_kind": "EMAIL", "lang": "en", "file": "nodal_email_en.txt",
     "build": build_email,
     "fields": [F("to_email", "Recipient e-mail address"),
                F("nodal_officer_name", "Nodal officer name"),
                F("operator_name", "Telecom operator"),
                F("numbers", "Mobile number(s), one per line", kind="multiline"),
                *_PERIOD,
                F("records_requested", "Records requested",
                  default="Call Detail Records (CDR), IPDR and Customer Application Form (CAF)"),
                F("reply_within", "Time allowed", default="7 (seven) days"),
                _DESIG]},
]


def build_all(directory: Path | None = None) -> list[dict]:
    """Write every built-in template file (if missing) and return their registry entries with paths."""
    directory = directory or TEMPLATE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    out = []
    for b in BUILTINS:
        p = directory / b["file"]
        if not p.exists():
            b["build"](p)
        out.append({"name": b["name"], "doc_kind": b["doc_kind"], "lang": b["lang"],
                    "file_path": str(p), "fields": b["fields"]})
    return out
