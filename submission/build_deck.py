#!/usr/bin/env python3
"""Regenerate the Thadayam deck, abstract and previews.

Run:  /home/user/thadayam/.venv/bin/python build_deck.py
Outputs (next to this script): Thadayam_deck.pptx/.pdf, Thadayam_abstract.docx/.pdf,
assets/*.png (cropped screenshots), preview/slide-NN.png
Wording comes from the final deck_outline.md / abstract.md, laid out here verbatim.
"""
import re
import subprocess
import shutil
import glob
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn
from lxml import etree
from docx import Document
from docx.shared import Pt as DPt, Cm, RGBColor as DRGB
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn as dqn

HERE = Path(__file__).resolve().parent
SHOTS = HERE.parent / "frontend" / "screenshots"
ASSETS = HERE / "assets"
PREVIEW = HERE / "preview"

# ---------------------------------------------------------------------------
# SCORES: update these numbers (text) when the evaluation finishes, then rerun.
# Anything still in [square brackets] is rendered highlighted in saffron.
# ---------------------------------------------------------------------------
SCORES = {
    "gen_questions": "383",
    "gen_accuracy": "100%",
    "gen_refusals": "100%",
    "gen_fabrication": "0%",
    "held_questions": "152",
    "held_accuracy": "76%",
    "held_refusals": "86%",
    "held_fabrication": "2.6%",
}
TEAM = {
    "team": "[Team name]",
    "members": "[members]",
    "college": "[college]",
}

NAVY = RGBColor(0x0F, 0x1F, 0x3A)
SAFFRON = RGBColor(0xD9, 0x77, 0x06)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
INK = RGBColor(0x1B, 0x25, 0x38)
MUTED = RGBColor(0x5A, 0x66, 0x7A)
CARD = RGBColor(0xEE, 0xF2, 0xF8)
PALE_SAFFRON = RGBColor(0xFD, 0xEB, 0xCF)

TAMIL_FONT = "Noto Sans Tamil"
_fc = subprocess.run(["fc-list", "Inter", "family"], capture_output=True, text=True).stdout
LATIN_FONT = "Inter" if "Inter" in _fc else "Calibri"

TAMIL_RE = re.compile(r"([஀-௿][஀-௿\s\.,?]*[஀-௿?]|[஀-௿])")
PH_RE = re.compile(r"(\[[^\]]*\])")

SW, SH = 13.333, 7.5


# ---------------------------------------------------------------------------
# text helpers
# ---------------------------------------------------------------------------
def split_runs(text):
    """Split text into (segment, kind) with kind in plain/tamil/ph."""
    out = []
    for part in PH_RE.split(text):
        if not part:
            continue
        if PH_RE.fullmatch(part):
            out.append((part, "ph"))
            continue
        for seg in TAMIL_RE.split(part):
            if not seg:
                continue
            out.append((seg, "tamil" if TAMIL_RE.fullmatch(seg) else "plain"))
    return out


def _highlight(rPr, hex_):
    for h in rPr.findall(qn("a:highlight")):
        rPr.remove(h)
    hl = etree.SubElement(rPr, qn("a:highlight"))
    c = etree.SubElement(hl, qn("a:srgbClr"))
    c.set("val", hex_)
    # schema order: highlight must come after fill/ln, before latin/ea/cs
    for tag in ("a:latin", "a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is not None:
            rPr.remove(el)
            rPr.append(el)


def add_runs(p, text, size, color=INK, bold=False, italic=False):
    # allow **bold** markup
    chunks = re.split(r"(\*\*[^*]+\*\*)", text)
    for ch in chunks:
        if not ch:
            continue
        b = bold
        if ch.startswith("**") and ch.endswith("**"):
            ch, b = ch[2:-2], True
        for seg, kind in split_runs(ch):
            r = p.add_run()
            r.text = seg
            f = r.font
            f.size = Pt(size)
            f.bold = b
            f.italic = italic
            if kind == "tamil":
                f.name = TAMIL_FONT
                f.color.rgb = color
                rPr = r._r.get_or_add_rPr()
                cs = rPr.find(qn("a:cs"))
                if cs is None:
                    cs = etree.SubElement(rPr, qn("a:cs"))
                cs.set("typeface", TAMIL_FONT)
                rPr.set("lang", "ta-IN")
            else:
                f.name = LATIN_FONT
                if kind == "ph":
                    f.color.rgb = NAVY
                    f.bold = True
                    _highlight(r._r.get_or_add_rPr(), "F59E0B")
                else:
                    f.color.rgb = color


def textbox(slide, x, y, w, h, paras, size=20, color=INK, bold=False, align=PP_ALIGN.LEFT,
            anchor=MSO_ANCHOR.TOP, bullet=False, space_after=8, margin=0.05, italic=False):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(margin)
    tf.margin_top = tf.margin_bottom = Inches(0.03)
    if isinstance(paras, str):
        paras = [paras]
    for i, t in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        if bullet:
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", str(int(Inches(0.3))))
            pPr.set("indent", str(-int(Inches(0.3))))
            bc = etree.SubElement(pPr, qn("a:buClr"))
            s = etree.SubElement(bc, qn("a:srgbClr"))
            s.set("val", "D97706")
            bf = etree.SubElement(pPr, qn("a:buFont"))
            bf.set("typeface", "Arial")
            bu = etree.SubElement(pPr, qn("a:buChar"))
            bu.set("char", "■")
        add_runs(p, t, size, color, bold, italic)
    return tb


def rect(slide, x, y, w, h, fill=CARD, line=None, shape=MSO_SHAPE.RECTANGLE, radius=None):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(1.25)
    s.shadow.inherit = False
    if radius is not None and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    return s


def shape_text(s, text, size=20, color=WHITE, bold=True, align=PP_ALIGN.CENTER):
    tf = s.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0.08)
    tf.margin_top = tf.margin_bottom = Inches(0.04)
    lines = text.split("\n")
    for i, t in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        add_runs(p, t, size, color, bold)


def title_bar(slide, title, num):
    rect(slide, 0, 0, SW, 1.0, NAVY)
    textbox(slide, 0.5, 0.0, SW - 1.8, 1.0, title, size=34, color=WHITE, bold=True,
            anchor=MSO_ANCHOR.MIDDLE)
    c = rect(slide, SW - 1.25, 0.2, 0.65, 0.65, SAFFRON, shape=MSO_SHAPE.OVAL)
    shape_text(c, str(num), size=18, color=WHITE)
    c.text_frame.word_wrap = False
    c.text_frame.margin_left = c.text_frame.margin_right = 0


def picture(slide, path, x, y, w, h, border=True):
    """Fit image inside box (x,y,w,h), centred, keeping aspect."""
    im = Image.open(path)
    ar = im.width / im.height
    if w / h > ar:
        ph, pw = h, h * ar
    else:
        pw, ph = w, w / ar
    px, py = x + (w - pw) / 2, y + (h - ph) / 2
    pic = slide.shapes.add_picture(str(path), Inches(px), Inches(py), Inches(pw), Inches(ph))
    if border:
        pic.line.color.rgb = RGBColor(0xB8, 0xC2, 0xD3)
        pic.line.width = Pt(1)
    return px, py, pw, ph


def caption(slide, x, y, w, text):
    textbox(slide, x, y, w, 0.35, text, size=14, color=MUTED, italic=True)


def chip(slide, x, y, w, text, fill=NAVY, color=WHITE, size=18, h=0.5):
    s = rect(slide, x, y, w, h, fill, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.3)
    shape_text(s, text, size=size, color=color)
    return s


def stat_card(slide, x, y, w, h, big, small):
    rect(slide, x, y, w, h, CARD, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.08)
    textbox(slide, x + 0.2, y + 0.12, w - 0.4, h * 0.55, big, size=34, color=SAFFRON, bold=True,
            anchor=MSO_ANCHOR.MIDDLE)
    textbox(slide, x + 0.2, y + h * 0.58, w - 0.4, h * 0.38, small, size=18, color=INK)


def new_slide(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def notes(slide, text):
    if text:
        slide.notes_slide.notes_text_frame.text = text


# ---------------------------------------------------------------------------
# screenshots
# ---------------------------------------------------------------------------
def prep_assets():
    ASSETS.mkdir(exist_ok=True)
    CROP_TOP = 290  # nav bar + case header + tab strip (2880x1800 source)

    def crop(src, dst, top=CROP_TOP, box=None):
        im = Image.open(SHOTS / src).convert("RGB")
        if box:
            im = im.crop(box)
        else:
            im = im.crop((0, top, im.width, im.height))
        im.save(ASSETS / dst, optimize=True)

    crop("real-16-chat-ta.png", "chat-ta.png", top=0)
    crop("real-04-chat-1.png", "chat-en.png", top=0)
    crop("real-04-chat-4.png", "chat-calls.png", box=(0, 0, 1258, 645))
    crop("real-05-chat-source.png", "chat-source.png", top=0)  # drawer sits over the header
    crop("real-06-money.png", "money.png")
    crop("real-07a-links.png", "links.png")
    crop("real-08-next.png", "next.png")
    crop("real-13-docs.png", "docs.png", top=0)
    crop("real-14-room.png", "room.png")
    crop("real-09-admin-audit.png", "audit.png", top=0)
    # Title background: room, dimmed with navy
    room = Image.open(SHOTS / "real-14-room.png").convert("RGB")
    navy = Image.new("RGB", room.size, (0x0F, 0x1F, 0x3A))
    Image.blend(room, navy, 0.72).save(ASSETS / "title_bg.png", optimize=True)


# ---------------------------------------------------------------------------
# slides
# ---------------------------------------------------------------------------
def build_deck():
    prs = Presentation()
    prs.slide_width = Inches(SW)
    prs.slide_height = Inches(SH)
    A = lambda n: ASSETS / n

    # 1 Title ---------------------------------------------------------------
    s = new_slide(prs)
    s.shapes.add_picture(str(A("title_bg.png")), 0, 0, prs.slide_width, prs.slide_height)
    textbox(s, 0.8, 1.5, 11.7, 1.4, "தடயம் Thadayam", size=66, color=WHITE, bold=True)
    textbox(s, 0.8, 3.0, 11.7, 1.2,
            "An offline Tamil–English case copilot for cybercrime investigation",
            size=32, color=WHITE)
    rect(s, 0.85, 4.35, 1.2, 0.08, SAFFRON)
    textbox(s, 0.8, 4.65, 11.7, 0.6,
            "PS1: Agentic AI for Cybercrime Investigation · TN Police Hackathon 2026",
            size=22, color=RGBColor(0xFD, 0xD9, 0x9B))
    textbox(s, 0.8, 5.5, 11.7, 0.6,
            f"{TEAM['team']} · {TEAM['members']} · {TEAM['college']}", size=22, color=WHITE)
    notes(s, "Thadayam means trace or clue: the thing an investigator follows.")

    # 2 Problem -------------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "The problem officers face", 2)
    textbox(s, 0.5, 1.35, 7.4, 5.6, [
        "One complaint produces CDRs, IPDRs, CAFs and bank statements, each in a different layout",
        "Read by hand in spreadsheets: who called whom, where the money went, is this number in another case?",
        "₹314 crore frozen, about ₹62 crore refunded. One network can sit behind hundreds of complaints (Op. Thirai Neekku: 212 offenders, 654 complaints)",
        "Links between cases are lost in manual cross-referencing",
    ], size=22, bullet=True, space_after=16)
    stat_card(s, 8.4, 1.4, 4.4, 1.65, "₹314 crore", "frozen")
    stat_card(s, 8.4, 3.3, 4.4, 1.65, "≈ ₹62 crore", "refunded")
    stat_card(s, 8.4, 5.2, 4.4, 1.65, "212 · 654", "offenders · complaints (Op. Thirai Neekku)")
    notes(s, "The time sink is not analysis but cross-referencing across files and cases.")

    # 3 What it does --------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "What Thadayam does", 3)
    steps = [
        "Hash and parse the case folder",
        "Ask in Tamil, English or Tanglish",
        "Every fact cited to file and row",
        "Fact checker blocks unsupported numbers",
        "Indicators and next steps",
        "Notices, certificates and an audit trail",
    ]
    bw, bh, gx, gy = 3.85, 2.2, 0.35, 0.35
    x0, y0 = 0.5, 1.3
    for i, t in enumerate(steps):
        x = x0 + (i % 3) * (bw + gx)
        y = y0 + (i // 3) * (bh + gy)
        rect(s, x, y, bw, bh, CARD, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.07)
        c = rect(s, x + 0.25, y + 0.25, 0.75, 0.75, SAFFRON, shape=MSO_SHAPE.OVAL)
        shape_text(c, str(i + 1), size=26, color=WHITE)
        textbox(s, x + 0.25, y + 1.05, bw - 0.4, 1.1, t, size=20, color=NAVY, bold=True)
    f = rect(s, 0.5, 6.4, SW - 1.0, 0.75, NAVY, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.2)
    shape_text(f, "Runs fully offline on one laptop: no internet, no data leaves the machine",
               size=22, color=WHITE)

    # 4 Languages -----------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "Ask in your own language", 4)
    picture(s, A("chat-ta.png"), 0.5, 1.25, 7.7, 4.1)
    picture(s, A("chat-en.png"), 8.5, 1.25, 4.3, 2.4)
    caption(s, 8.5, 3.65, 4.3, "English")
    caption(s, 0.5, 5.3, 7.7, "Tamil answer")
    chip(s, 0.5, 5.75, 2.3, "Verified 74/74", fill=RGBColor(0x15, 0x80, 0x3D))
    chip(s, 2.95, 5.75, 2.3, "Citations [1][2]", fill=NAVY)
    chip(s, 5.4, 5.75, 2.8, "Indicator — verify", fill=SAFFRON)
    textbox(s, 8.5, 4.05, 4.4, 3.2, [
        "இரவு 1 மணி முதல் 4 மணி வரை யாரை அழைத்தது?",
        "Where did the victim's money go?",
        "call forwarding irukka?",
    ], size=18, bullet=True, space_after=8)

    # 5 Verification --------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "Every answer is checked against the records", 5)
    labels = ["Question", "Router", "25 database tools\n(all counting in SQL)", "Answer",
              "Fact checker", "Officer"]
    n = len(labels)
    bw, gap = 1.5, 0.3
    x = 0.5
    y, bh = 1.3, 1.25
    for i, lab in enumerate(labels):
        if lab == "Fact checker":
            fill, col = SAFFRON, WHITE
        elif i in (0, 5):
            fill, col = RGBColor(0x2F, 0x44, 0x6B), WHITE
        else:
            fill, col = NAVY, WHITE
        w = 2.7 if i == 2 else bw
        b = rect(s, x, y, w, bh, fill, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.12)
        shape_text(b, lab, size=18, color=col)
        if i < n - 1:
            ar = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x + w + 0.05), Inches(y + bh / 2 - 0.15),
                                    Inches(gap - 0.1), Inches(0.3))
            ar.fill.solid()
            ar.fill.fore_color.rgb = SAFFRON
            ar.line.fill.background()
        x += w + gap
    textbox(s, 0.5, 2.9, 6.5, 4.2, [
        "The fact checker extracts every number, phone, account, date and amount from the answer. Any value not in the tool results is blocked",
        "If it's not in the case, Thadayam says so, and doesn't guess",
        "Click any citation → the original row, with the file's SHA-256 hash",
    ], size=20, bullet=True, space_after=12)
    picture(s, A("chat-source.png"), 7.2, 2.85, 5.65, 4.25)
    notes(s, "The model never does arithmetic. This is how the design meets FR-7 and FR-15.")

    # 6 Money ---------------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "Follow the money", 6)
    picture(s, A("money.png"), 0.5, 1.25, 8.2, 5.9)
    textbox(s, 9.0, 1.4, 3.9, 5.6, [
        "Victim → layer-1 mule → layer-2 mules → cash-out: **₹38,00,000** traced across 3 layers",
        "Hops of 5–20 minutes between credit and onward debit: a rapid pass-through indicator",
        "Click an arrow → the bank row it came from",
    ], size=20, bullet=True, space_after=14)

    # 7 Calls before transfer ----------------------------------------------
    s = new_slide(prs)
    title_bar(s, "The call before every transfer", 7)
    textbox(s, 0.5, 1.2, 12.3, 0.6, "The money trail and the call records, joined", size=24,
            color=NAVY, bold=True)
    picture(s, A("chat-calls.png"), 0.5, 1.9, 8.2, 5.25)
    stat_card(s, 9.0, 1.9, 3.85, 1.6, "5 calls", "suspect → mule holder")
    stat_card(s, 9.0, 3.65, 3.85, 1.6, "2–4 min", "before each transfer")
    stat_card(s, 9.0, 5.4, 3.85, 1.6, "₹5.5–6.8 lakh", "per transfer")
    notes(s, "This is the moment in the demo. No officer finds this by scrolling two spreadsheets.")

    # 8 Links ---------------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "Links across cases", 8)
    picture(s, A("links.png"), 0.5, 1.25, 7.6, 5.9)
    textbox(s, 8.4, 1.4, 4.5, 5.7, [
        "The same handset (IMEI), two mule accounts and a public IP appear in a Tiruppur case",
        "Only identifiers that point at a person count: SMS sender IDs and shared server IPs (Google, Telegram) are excluded",
        "A name-only match is flagged \"verify\"",
        "One handset with 23 SIM cards: a SIM-box indicator",
    ], size=18, bullet=True, space_after=12)

    # 9 Next steps / docs ---------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "Next steps and paperwork", 9)
    picture(s, A("next.png"), 0.5, 1.2, 6.1, 3.2)
    picture(s, A("docs.png"), 6.75, 1.2, 6.1, 3.2)
    textbox(s, 0.5, 4.55, 6.1, 2.7, [
        "Ranked suggestions, each with its reason and source: request IMEI-wise CDR · coordinate with the Tiruppur case · trace the cash-out account · request the CDR of a frequent contact",
    ], size=18, bullet=True)
    textbox(s, 6.75, 4.55, 6.1, 2.7, [
        "Drafts in Tamil or English, as PDF and DOCX: BNSS S.94 notice to operator · bank freeze/KYC request · case report · BSA 2023 S.63 certificate",
        "Missing fields are asked for, never left blank. Nothing is sent automatically.",
    ], size=18, bullet=True)

    # 10 Room ---------------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "The agents, made visible", 10)
    picture(s, A("room.png"), 0.5, 1.25, 8.2, 5.9)
    textbox(s, 9.0, 1.4, 3.9, 5.7, [
        "Ten agents in a Cyber Crime Wing office: intake clerk, records parser, call analyst, money-trail analyst, link analyst, fact checker, legal advisor, document clerk, auditor, case lead",
        "The room replays the tools that actually ran for each answer: nothing on screen is staged",
        "Lets a supervisor see how an answer was reached",
    ], size=18, bullet=True, space_after=12)

    # 11 Court --------------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "Built to stand in court", 11)
    textbox(s, 0.5, 1.35, 5.3, 5.8, [
        "SHA-256 of every original file at intake. Originals are read-only",
        "Append-only audit log, hash-chained and protected by database rules. \"Verify chain\" detects any tampering",
        "Officer and admin roles enforced in the backend. Auto-lock after inactivity. Server bound to the local machine only",
        "Aadhaar numbers masked (Aadhaar Act s.29). Legal provisions are advisory, for Legal Cell verification",
    ], size=18, bullet=True, space_after=12)
    picture(s, A("audit.png"), 6.0, 1.25, 6.85, 5.9)

    # 12 Score sheet --------------------------------------------------------
    s = new_slide(prs)
    title_bar(s, "Measured, not claimed", 12)
    rows = [
        ["", "Questions", "Accuracy", "Correct refusals", "Fabrication"],
        ["Generated from case facts", SCORES["gen_questions"], SCORES["gen_accuracy"],
         SCORES["gen_refusals"], SCORES["gen_fabrication"]],
        ["Held-out, written independently", SCORES["held_questions"], SCORES["held_accuracy"],
         SCORES["held_refusals"], SCORES["held_fabrication"]],
    ]
    colw = [4.8, 1.6, 1.7, 2.4, 1.8]
    gt = s.shapes.add_table(3, 5, Inches(0.5), Inches(1.2), Inches(sum(colw)), Inches(1.65))
    tbl = gt.table
    # drop the default style banding look: we colour cells ourselves
    for ci, w in enumerate(colw):
        tbl.columns[ci].width = Inches(w)
    for ri, row in enumerate(rows):
        tbl.rows[ri].height = Inches(0.55)
        for ci, val in enumerate(row):
            cell = tbl.cell(ri, ci)
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if ri == 0 else (CARD if ri == 1 else WHITE)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if ci == 0 else PP_ALIGN.CENTER
            add_runs(p, val, 20, WHITE if ri == 0 else INK, bold=(ri == 0 or ci == 0))
    textbox(s, 0.5, 3.3, 12.3, 3.0, [
        "Tamil / English / Tanglish broken out",
        "Median answer about 12 ms on a laptop CPU · a 100,000-row CDR parses in about 7 s · 570+ automated tests",
        "Stack: Python, FastAPI, PostgreSQL 16, React, with an optional local open model (Ollama/llama.cpp). Works with no model at all",
        "Minimum hardware: 4-core CPU, 8 GB RAM (16 GB with local model), 10 GB disk",
    ], size=20, bullet=True, space_after=9)
    cl = rect(s, 0.5, 6.35, SW - 1.0, 0.85, SAFFRON, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.2)
    shape_text(cl, "Every answer traceable to a row. Every row traceable to a hash.", size=24, color=WHITE)

    out = HERE / "Thadayam_deck.pptx"
    prs.save(out)
    return out


# ---------------------------------------------------------------------------
# abstract (docx)
# ---------------------------------------------------------------------------
def _d_font(run, size, bold=False, italic=False, color=None):
    run.font.size = DPt(size)
    run.bold = bold
    run.italic = italic
    if color:
        run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    rf = rPr.find(dqn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.insert(0, rf)
    rf.set(dqn("w:ascii"), LATIN_FONT_DOC)
    rf.set(dqn("w:hAnsi"), LATIN_FONT_DOC)
    rf.set(dqn("w:cs"), TAMIL_FONT)


LATIN_FONT_DOC = "Calibri"


def d_runs(par, text, size=10.5, bold=False, color=None):
    for ch in re.split(r"(\*\*[^*]+\*\*)", text):
        if not ch:
            continue
        b = bold
        if ch.startswith("**") and ch.endswith("**"):
            ch, b = ch[2:-2], True
        for seg, kind in split_runs(ch):
            r = par.add_run(seg)
            _d_font(r, size, b, color=color)
            if kind == "tamil":
                rPr = r._r.get_or_add_rPr()
                rf = rPr.find(dqn("w:rFonts"))
                rf.set(dqn("w:ascii"), TAMIL_FONT)
                rf.set(dqn("w:hAnsi"), TAMIL_FONT)
                lang = OxmlElement("w:lang")
                lang.set(dqn("w:bidi"), "ta-IN")
                lang.set(dqn("w:val"), "ta-IN")
                rPr.append(lang)
            elif kind == "ph":
                r.bold = True
                shd = OxmlElement("w:shd")
                shd.set(dqn("w:val"), "clear")
                shd.set(dqn("w:color"), "auto")
                shd.set(dqn("w:fill"), "F59E0B")
                r._r.get_or_add_rPr().append(shd)


def build_abstract():
    src = (HERE / "abstract.md").read_text(encoding="utf-8").splitlines()
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.9)
    sec.top_margin = sec.bottom_margin = Cm(1.6)
    st = doc.styles["Normal"]
    st.font.name = LATIN_FONT_DOC
    st.font.size = DPt(10.5)

    def fmt(par, before=0, after=3, line=1.05):
        pf = par.paragraph_format
        pf.space_before, pf.space_after, pf.line_spacing = DPt(before), DPt(after), line

    for line in src:
        line = line.rstrip()
        if not line.strip():
            continue
        if line.startswith("# "):
            p = doc.add_paragraph()
            d_runs(p, line[2:], size=16, bold=True, color=DRGB(0x0F, 0x1F, 0x3A))
            fmt(p, 0, 6, 1.0)
            # saffron bottom rule
            pPr = p._p.get_or_add_pPr()
            bd = OxmlElement("w:pBdr")
            b = OxmlElement("w:bottom")
            for k, v in (("val", "single"), ("sz", "12"), ("space", "4"), ("color", "D97706")):
                b.set(dqn("w:" + k), v)
            bd.append(b)
            pPr.append(bd)
        elif line.startswith("## "):
            p = doc.add_paragraph()
            d_runs(p, line[3:], size=12.5, bold=True, color=DRGB(0xD9, 0x77, 0x06))
            fmt(p, 7, 2)
            p.paragraph_format.keep_with_next = True
        elif re.match(r"^\d+\. ", line):
            p = doc.add_paragraph(style="List Number")
            d_runs(p, re.sub(r"^\d+\. ", "", line), size=11)
            fmt(p, 0, 2.5, 1.03)
        elif line.startswith("- "):
            p = doc.add_paragraph(style="List Bullet")
            d_runs(p, line[2:], size=11)
            fmt(p, 0, 2.5, 1.03)
        else:
            p = doc.add_paragraph()
            d_runs(p, line, size=11)
            fmt(p, 0, 3, 1.03)
    out = HERE / "Thadayam_abstract.docx"
    doc.save(out)
    return out


# ---------------------------------------------------------------------------
# conversion / previews
# ---------------------------------------------------------------------------
def to_pdf(path):
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(HERE), str(path)],
                   check=True, capture_output=True)
    return path.with_suffix(".pdf")


def previews(pdf):
    PREVIEW.mkdir(exist_ok=True)
    for f in PREVIEW.glob("slide-*.png"):
        f.unlink()
    subprocess.run(["pdftoppm", "-r", "60", "-png", str(pdf), str(PREVIEW / "slide")], check=True)
    for f in sorted(PREVIEW.glob("slide-*.png")):  # normalise to slide-NN.png
        m = re.match(r"slide-(\d+)\.png", f.name)
        new = PREVIEW / f"slide-{int(m.group(1)):02d}.png"
        if new != f:
            f.rename(new)


if __name__ == "__main__":
    prep_assets()
    pptx_path = build_deck()
    previews(to_pdf(pptx_path))
    docx_path = build_abstract()
    to_pdf(docx_path)
    print("done; Latin font:", LATIN_FONT)
