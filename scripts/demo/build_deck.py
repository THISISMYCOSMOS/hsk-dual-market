#!/usr/bin/env python3
"""Build the demo-day pitch deck (.pptx draft) from slide-copy.md and the
`ppt-precision-fintech-deck` template of the design-diversity pack.

Rerun whenever docs/demo-day/deck/slide-copy.md or the figures change:

    .runtime/venv/bin/python scripts/demo/build_deck.py [--preview DIR]

What it does
- Parses every '## N. 제목 (초)' section of slide-copy.md: '**제목:**' (headline),
  '**화면 텍스트**' (on-slide bullets; '작은 글씨:' lines go to the footnote area),
  '**말할 문장**' / '**순서와 말할 문장**' (speaker notes), '**그림:**', '**근거**'.
- Opens the pack's template.pptx, keeps one archetype slide per deck slide,
  deletes the rest, reorders, and replaces text keeping each run's formatting
  (pack rule "모드 A"). New elements (ledger rows, tiles, step lists) are native
  text boxes / rectangles / hairlines in the pack's tokens. Figures are inserted
  as pictures; a missing figure gets a labelled placeholder ("그림 06 자리").
- '## 백업 N. 질문' sections become Q&A backup slides after slide 10 ('**본문:**' = main
  slide that answers first, '**답할 문장**' = notes). Slide 6 is drawn natively as three
  cards (settled / refused / refused) with real QR codes; slide 10 gets real QR codes.
- Text that would overflow is first set smaller (not below the pack's body
  minimum), then reduced to first-level bullets with the rest moved into the
  speaker notes. Everything moved is printed and appended to the notes under
  '빌드 로그'.

Needs python-pptx, Pillow and qrcode (`.runtime/venv/bin/pip install "qrcode[pil]==8.0"`).
The template lives outside the repo (design-diversity pack, MIT); pass --template if it moved.
"""
from __future__ import annotations

import argparse
import copy
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_TEMPLATE = (
    "/home/user/epoko77-ai/design-diversity/design-packs/"
    "ppt-precision-fintech-deck/template.pptx"
)
DEFAULT_COPY = os.path.join(REPO, "docs/demo-day/deck/slide-copy.md")
DEFAULT_FIGS = os.path.join(REPO, "docs/demo-day/figures")
DEFAULT_OUT = os.path.join(REPO, "docs/demo-day/deck/hsk-optimalmarket-draft.pptx")

# Slide -> figure number, used only when the '**그림:**' line has no number.
FALLBACK_FIGURES = {2: "01", 3: "02", 7: "06", 8: "05"}
BACKUP_FIGURE = "04"  # figure backup slide (last), unless the copy names another

# ---------------------------------------------------------------- pack tokens
NAVY = "0A2540"
MUTED = "5C6B7E"
SURFACE = "F6F9FC"
SURFACE_ALT = "EBF0F6"
BORDER = "E3E8EE"
ACCENT = "5A55E0"
LAVENDER = "A9A6F2"
ON_NAVY_MUTED = "9AACBF"
ON_NAVY_RULE = "27476E"

L, R = 0.75, 12.583          # content left / right edge (in)
TOP, BOT = 2.0, 6.6          # body band (in)
FOOT_BOTTOM = 7.28           # footnote band bottom
FOOT_MAX_W = 6.70            # keep clear of the layout's footer label at x=7.63
PANEL_X = 7.668              # 7:5 panel start
SLIDE_W = 13.333


def col_x(i: int) -> float:
    return L + i * 1.0011


def cols_w(n: int) -> float:
    return n * 0.821 + (n - 1) * 0.18


# Archetype per deck slide: template slide number (1-based) in template.pptx.
ARCHETYPE = {
    1: (1, "01 표지 · 네이비"),
    2: (5, "04 본문 — 그림 8열 + 해석 원장 4열 (히어로 차트 장 자리)"),
    3: (11, "04 본문 — STEP 라벨 목록 4열 + 그림 8열 (결제 흐름도 장 자리)"),
    4: (2, "04 본문 — 목차 행 (Light 40pt 번호 + 20pt 이름 + 설명)"),
    5: (4, "03 간지 — Thin 420pt 번호, 44pt 제목, 목록"),
    6: (3, "05 빈 화면 — 한눈에·큰 숫자 장을 숫자 타일 4개 + 그림으로"),
    7: (7, "02 본문 · 7:5 패널 — 좌측 원장, 우측 패널에 그림"),
    8: (12, "04 본문 — 그림 6열 + 해석 6열 (월별 막대 장 자리)"),
    9: (19, "02 본문 · 7:5 패널 — 좌측 단계 목록, 우측 패널에 요청"),
    10: (20, "01 표지 · 네이비 — 마무리"),
    "bq": (7, "02 본문 · 7:5 패널 — Q&A 백업: 왼쪽 답, 패널에 본문 위치와 근거"),
    "qa": (13, "04 본문 — Q&A 백업, 그림 전폭 (퍼널 장 자리)"),
}


# ---------------------------------------------------------------- parsing
@dataclass
class Bullet:
    text: str
    level: int
    children: list = field(default_factory=list)
    small: bool = False


@dataclass
class SlideCopy:
    num: int
    section: str
    seconds: str
    title: str = ""
    bullets: list = field(default_factory=list)   # top-level Bullet (non-small)
    small: list = field(default_factory=list)     # small-print strings
    screen_note: str = ""                         # e.g. '(숫자 타일 4개)'
    speech: list = field(default_factory=list)    # note lines
    figure_line: str = ""
    figure: str | None = None
    evidence: list = field(default_factory=list)
    backup: int = 0                               # 'N' of '## 백업 N.' (0 = main slide)
    main_ref: str = ""                            # '**본문:**' of a backup section


HEADER_RE = re.compile(r"^\*\*([^*]+?)\*\*(.*)$")
SECTION_RE = re.compile(r"^##\s+(\d+)\.\s+(.+?)\s*\((\d+)초\)\s*$")
BACKUP_RE = re.compile(r"^##\s+백업\s+(\d+)\.\s+(.+?)\s*$")


def strip_md(s: str) -> str:
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s.strip()


def parse_copy(path: str) -> list[SlideCopy]:
    lines = open(path, encoding="utf-8").read().splitlines()
    slides: list[SlideCopy] = []
    cur: SlideCopy | None = None
    block = None
    for raw in lines:
        m = SECTION_RE.match(raw)
        if m:
            cur = SlideCopy(int(m.group(1)), m.group(2).strip(), m.group(3))
            slides.append(cur)
            block = None
            continue
        m = BACKUP_RE.match(raw)
        if m:
            cur = SlideCopy(100 + int(m.group(1)), f"백업 {m.group(1)}", "0", title=m.group(2).strip(),
                            backup=int(m.group(1)))
            slides.append(cur)
            block = None
            continue
        if raw.startswith("## "):        # any other h2 ends the slide sections
            cur = None
            continue
        if cur is None:
            continue
        if raw.strip() == "---":
            continue
        h = HEADER_RE.match(raw)
        if h:
            name, rest = h.group(1).strip(), h.group(2).strip()
            key = name.rstrip(":").strip()
            if key == "제목":
                cur.title = strip_md(rest)
                block = None
            elif key.startswith("화면 텍스트"):
                block = "screen"
                cur.screen_note = rest
            elif key == "본문":
                cur.main_ref = strip_md(rest)
                block = None
            elif "말할 문장" in key or "답할 문장" in key:
                block = "speech"
                if rest:
                    cur.speech.append(strip_md(rest))
            elif key == "그림":
                block = "figure"
                cur.figure_line = strip_md(rest)
                fm = re.match(r"\s*(\d{2})\b", rest)
                cur.figure = fm.group(1) if fm else None
            elif key == "근거":
                block = "evidence"
            else:
                block = "other"
            continue
        if not raw.strip():
            continue
        if block == "screen":
            bm = re.match(r"^(\s*)-\s+(.*)$", raw)
            if not bm:
                continue
            level = len(bm.group(1).replace("\t", "  ")) // 2
            text = bm.group(2).strip()
            if level == 0 and text.startswith("작은 글씨:"):
                cur.small.append(text.split(":", 1)[1].strip())
                continue
            b = Bullet(text, level)
            if level == 0 or not cur.bullets:
                cur.bullets.append(b)
            else:
                parent = cur.bullets[-1]
                while level > parent.level + 1 and parent.children:
                    parent = parent.children[-1]
                parent.children.append(b)
        elif block == "speech":
            s = raw.strip()
            if s.startswith(">"):
                cur.speech.append(strip_md(s.lstrip("> ")))
            elif s.startswith("|"):
                cells = [c.strip() for c in s.strip("|").split("|")]
                if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                    continue
                if cells and cells[0] in ("시간", "#"):
                    continue
                cur.speech.append(" · ".join(strip_md(c) for c in cells[:-1])
                                  + " — " + strip_md(cells[-1]))
            else:
                cur.speech.append(strip_md(s))
        elif block == "figure":
            cur.figure_line += " " + strip_md(raw)
        elif block == "evidence":
            cur.evidence.append(strip_md(raw.strip()))
    for s in slides:
        if s.figure is None and not s.backup and "없음" not in s.figure_line[:4]:
            s.figure = FALLBACK_FIGURES.get(s.num)
    return slides


def parse_inline(text: str) -> list[tuple[str, bool, bool]]:
    """-> [(text, bold, code)]"""
    out = []
    pos = 0
    # hex ids (tx hashes, addresses) are set in the mono face: Pretendard's contextual
    # alternates would otherwise draw the 'x' of '0x9..' as a multiplication sign.
    for m in re.finditer(r"\*\*(.+?)\*\*|`([^`]+)`|(0x[0-9A-Fa-f]+(?:[.…]+[0-9A-Fa-f]+)?)", text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False, False))
        if m.group(1) is not None:
            out.append((m.group(1), True, False))
        else:
            out.append((m.group(2) or m.group(3), False, True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False, False))
    return [o for o in out if o[0]]


def split_label(text: str, maxlen: int = 14):
    """'라벨: 설명' -> ('라벨', '설명') when the label is short."""
    m = re.match(r"^([^:\[\]]{1,%d}):\s*(.*)$" % maxlen, text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return None, text


# ---------------------------------------------------------------- measuring
FONT_FILES = {
    "Pretendard": "Pretendard-Regular", "Pretendard Light": "Pretendard-Light",
    "Pretendard Thin": "Pretendard-Thin", "Pretendard Medium": "Pretendard-Medium",
    "Pretendard SemiBold": "Pretendard-SemiBold", "Geist Mono": "GeistMono-Regular",
    "Geist Mono Medium": "GeistMono-Medium",
}
_font_cache: dict = {}


def _find_font(face: str):
    if face in _font_cache:
        return _font_cache[face]
    font = None
    try:
        from PIL import ImageFont
        stem = FONT_FILES.get(face)
        dirs = [os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts"),
                "/usr/share/fonts", "/usr/local/share/fonts", "/Library/Fonts",
                os.path.expanduser("~/Library/Fonts"), "C:/Windows/Fonts"]
        if stem:
            for d in dirs:
                hits = glob.glob(os.path.join(d, "**", stem + ".*"), recursive=True)
                hits = [h for h in hits if h.lower().endswith((".otf", ".ttf"))]
                if hits:
                    font = ImageFont.truetype(hits[0], 100)
                    break
    except Exception:
        font = None
    _font_cache[face] = font
    return font


def text_width(text: str, face: str, size: float, spc: float = 0.0) -> float:
    """Width in inches."""
    font = _find_font(face)
    if font is not None:
        w_pt = font.getlength(text) / 100.0 * size
    else:  # heuristic fallback
        w_em = 0.0
        for ch in text:
            if "\uac00" <= ch <= "\ud7a3" or "\u3000" <= ch <= "\u9fff":
                w_em += 0.92
            elif ch == " ":
                w_em += 0.26
            elif ch.isupper() or ch.isdigit():
                w_em += 0.62
            else:
                w_em += 0.52
        w_pt = w_em * size
    return (w_pt + spc * len(text)) / 72.0


MEASURE_SLACK = 0.92  # renderers add space between Hangul and Latin/digits; stay on the safe side


def wrap_count(segments, width: float) -> int:
    """segments: [(text, face, size, spc)] for one paragraph. Word wrap (eaLnBrk=0)."""
    width = width * MEASURE_SLACK
    words = []  # [word_width, space_width_after]
    glue = False  # previous piece ended without a space -> same word across runs
    for text, face, size, spc in segments:
        for p in re.split(r"( +)", text):
            if not p:
                continue
            if p.startswith(" "):
                if words:
                    words[-1][1] += text_width(p, face, size, spc)
                glue = False
                continue
            ww = text_width(p, face, size, spc)
            if glue and words:
                words[-1][0] += ww
            else:
                words.append([ww, 0.0])
            glue = True
    lines, x = 1, 0.0
    for ww, sp in words:
        if x > 0 and x + ww > width + 1e-6:
            lines += 1
            x = 0.0
        while ww > width:            # a single word longer than the box
            lines += 1
            ww -= width
        x += ww + sp
    return lines


def para_height(segments, width: float, lnspc: float, before_pt: float = 0) -> float:
    size = max(s[2] for s in segments) if segments else 10
    n = wrap_count(segments, width)
    return n * size * 1.22 * lnspc / 72.0 + before_pt / 72.0


# ---------------------------------------------------------------- XML helpers
@dataclass
class St:
    size: float
    weight: str = "Regular"      # Regular | Light | Thin | Medium | SemiBold
    color: str = NAVY
    mono: bool = False
    spc: float | None = None     # pt

    def faces(self):
        if self.mono:
            m = " Medium" if self.weight in ("Medium", "SemiBold") else ""
            ea = "Pretendard" + ("" if self.weight == "Regular" else " " + self.weight)
            return "Geist Mono" + m, ea
        f = "Pretendard" if self.weight == "Regular" else "Pretendard " + self.weight
        return f, f

    def with_(self, **kw):
        d = dict(self.__dict__)
        d.update(kw)
        return St(**d)


def seg_for_measure(runs):
    return [(t, st.faces()[1] if not st.mono else st.faces()[0], st.size, st.spc or 0.0)
            for t, st in runs]


@dataclass
class Para:
    runs: list                    # [(text, St)]
    lnspc: float = 1.38
    before: float = 0.0           # pt
    align: str = "l"
    bullet: str | None = None
    marL: float = 0.0             # in
    indent: float = 0.0           # in


def runs_from_inline(text: str, base: St, bold_weight: str = "SemiBold", bold_color=None):
    out = []
    for t, b, c in parse_inline(text):
        st = base
        if b:
            st = st.with_(weight=bold_weight, color=bold_color or base.color)
        if c:
            st = st.with_(mono=True)
        out.append((t, st))
    return out


def build_paragraph(parent, para: Para):
    p = etree.SubElement(parent, qn("a:p"))
    pPr = etree.SubElement(p, qn("a:pPr"), algn=para.align, eaLnBrk="0", latinLnBrk="0")
    if para.marL:
        pPr.set("marL", str(int(Inches(para.marL))))
    if para.indent:
        pPr.set("indent", str(int(Inches(para.indent))))
    ln = etree.SubElement(pPr, qn("a:lnSpc"))
    etree.SubElement(ln, qn("a:spcPct"), val=str(int(para.lnspc * 100000)))
    if para.before:
        sb = etree.SubElement(pPr, qn("a:spcBef"))
        etree.SubElement(sb, qn("a:spcPts"), val=str(int(para.before * 100)))
    if para.bullet:
        etree.SubElement(pPr, qn("a:buFont"), typeface="Pretendard")
        etree.SubElement(pPr, qn("a:buChar"), char=para.bullet)
    else:
        etree.SubElement(pPr, qn("a:buNone"))
    for text, st in para.runs:
        r = etree.SubElement(p, qn("a:r"))
        rPr = etree.SubElement(r, qn("a:rPr"), lang="ko-KR", altLang="en-US",
                               sz=str(int(round(st.size * 100))), b="0", i="0")
        if st.spc is not None:
            rPr.set("spc", str(int(round(st.spc * 100))))
        fill = etree.SubElement(rPr, qn("a:solidFill"))
        etree.SubElement(fill, qn("a:srgbClr"), val=st.color)
        latin, ea = st.faces()
        etree.SubElement(rPr, qn("a:latin"), typeface=latin)
        etree.SubElement(rPr, qn("a:ea"), typeface=ea)
        etree.SubElement(rPr, qn("a:cs"), typeface=ea)
        t = etree.SubElement(r, qn("a:t"))
        t.text = text
    st0 = para.runs[0][1] if para.runs else St(10)
    etree.SubElement(p, qn("a:endParaRPr"), lang="ko-KR", sz=str(int(round(st0.size * 100))))
    return p


def add_textbox(slide, x, y, w, h, paras, anchor="t", name=None):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    txBody = tb.text_frame._txBody
    bodyPr = txBody.find(qn("a:bodyPr"))
    for k in list(bodyPr.attrib):
        del bodyPr.attrib[k]
    for ch in list(bodyPr):
        bodyPr.remove(ch)
    bodyPr.set("wrap", "square")
    for k in ("lIns", "rIns", "tIns", "bIns"):
        bodyPr.set(k, "0")
    bodyPr.set("anchor", anchor)
    etree.SubElement(bodyPr, qn("a:noAutofit"))
    for p in txBody.findall(qn("a:p")):
        txBody.remove(p)
    for para in paras:
        build_paragraph(txBody, para)
    return tb


def paras_height(paras, width):
    return sum(para_height(seg_for_measure(p.runs), width - p.marL, p.lnspc, p.before)
               for p in paras)


def add_rule(slide, x, y, w, color=BORDER, width_pt=0.75):
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y),
                                    Inches(x + w), Inches(y))
    _drop_style(ln)
    ln.line.color.rgb = RGBColor.from_string(color)
    ln.line.width = Pt(width_pt)
    return ln


def _drop_style(shape):
    """Remove the theme style reference python-pptx adds (it brings a shadow / theme line)."""
    st = shape._element.find(qn("p:style"))
    if st is not None:
        shape._element.remove(st)


def add_rect(slide, x, y, w, h, fill, name=None):
    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    _drop_style(shp)
    shp.fill.solid()
    shp.fill.fore_color.rgb = RGBColor.from_string(fill)
    shp.line.fill.background()
    shp.shadow.inherit = False
    if name:
        shp.name = name
    tf = shp.text_frame
    tf.text = ""
    return shp


def remove_shape(slide, shape):
    el = shape._element
    rids = set()
    for node in el.iter():
        for k, v in node.attrib.items():
            if k.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"):
                rids.add(v)
    el.getparent().remove(el)
    xml = etree.tostring(slide._element).decode()
    for rid in rids:
        if f'"{rid}"' not in xml:
            slide.part.drop_rel(rid)


def keep_only(slide, keep_ids):
    for shp in list(slide.shapes):
        if shp.shape_id not in keep_ids:
            remove_shape(slide, shp)


def shape_by_id(slide, sid):
    for shp in slide.shapes:
        if shp.shape_id == sid:
            return shp
    raise KeyError(sid)


def set_geom(shape, x=None, y=None, w=None, h=None):
    if x is not None:
        shape.left = Inches(x)
    if y is not None:
        shape.top = Inches(y)
    if w is not None:
        shape.width = Inches(w)
    if h is not None:
        shape.height = Inches(h)


def proto_style(shape, run_index=0):
    """(face, size_pt, spc_pt, lnspc) of a template text shape's run."""
    txBody = shape.text_frame._txBody
    p = txBody.find(qn("a:p"))
    runs = p.findall(qn("a:r"))
    rPr = runs[min(run_index, len(runs) - 1)].find(qn("a:rPr"))
    face = rPr.find(qn("a:ea")).get("typeface")
    size = int(rPr.get("sz", "1800")) / 100
    spc = int(rPr.get("spc", "0")) / 100
    lnspc = 1.0
    sp = p.find(qn("a:pPr") + "/" + qn("a:lnSpc") + "/" + qn("a:spcPct"))
    if sp is not None:
        lnspc = int(sp.get("val")) / 100000
    return face, size, spc, lnspc


def replace_text(shape, paragraphs, run_index=0, wrap=True, size=None):
    """Replace a template shape's text but keep its paragraph and run formatting.

    paragraphs: list of str (inline **bold** / `code` allowed).
    run_index: which template run supplies the formatting.
    """
    txBody = shape.text_frame._txBody
    ps = txBody.findall(qn("a:p"))
    proto_p = ps[0]
    pPr = proto_p.find(qn("a:pPr"))
    runs = proto_p.findall(qn("a:r"))
    rPr = runs[min(run_index, len(runs) - 1)].find(qn("a:rPr"))
    end = proto_p.find(qn("a:endParaRPr"))
    for p in ps:
        txBody.remove(p)
    if wrap:
        bodyPr = txBody.find(qn("a:bodyPr"))
        if bodyPr is not None and bodyPr.get("wrap") == "none":
            bodyPr.set("wrap", "square")
    for text in paragraphs:
        p = etree.SubElement(txBody, qn("a:p"))
        if pPr is not None:
            p.append(copy.deepcopy(pPr))
        for seg, bold, code in parse_inline(text) or [("", False, False)]:
            r = etree.SubElement(p, qn("a:r"))
            rp = copy.deepcopy(rPr)
            if size is not None:
                rp.set("sz", str(int(round(size * 100))))
            if bold:
                for tag in ("a:latin", "a:ea", "a:cs"):
                    e = rp.find(qn(tag))
                    if e is not None and not e.get("typeface", "").startswith("Geist"):
                        e.set("typeface", "Pretendard SemiBold")
            if code:
                e = rp.find(qn("a:latin"))
                if e is not None:
                    e.set("typeface", "Geist Mono")
            r.append(rp)
            t = etree.SubElement(r, qn("a:t"))
            t.text = seg
        if end is not None:
            e2 = copy.deepcopy(end)
            if size is not None:
                e2.set("sz", str(int(round(size * 100))))
            p.append(e2)


def measure_shape_text(shape, paragraphs, width, run_index=0, size=None):
    face, sz, spc, lnspc = proto_style(shape, run_index)
    if size is not None:
        sz = size
    return sum(para_height([(strip_md(t), face, sz, spc)], width, lnspc) for t in paragraphs)


def add_picture_or_placeholder(slide, figs_dir, num, x, y, w, h, log, label_color=MUTED,
                               ph_fill=SURFACE_ALT):
    hits = sorted(glob.glob(os.path.join(figs_dir, f"{num}-*.png")))
    if hits:
        path = hits[0]
        try:
            from PIL import Image
            iw, ih = Image.open(path).size
            ar = iw / ih
        except Exception:
            ar = 16 / 9
        # fit inside the box, keep aspect, align top-left / centre vertically
        if w / h > ar:
            pw, ph = h * ar, h
        else:
            pw, ph = w, w / ar
        px, py = x + (w - pw) / 2, y + (h - ph) / 2
        pic = slide.shapes.add_picture(path, Inches(px), Inches(py), Inches(pw), Inches(ph))
        pic.name = f"그림 {num}"
        pic._element.nvPicPr.cNvPr.set("descr", f"그림 {num} — {os.path.basename(path)}")
        return pic, os.path.basename(path)
    ph_h = min(h, w * 9 / 16)
    py = y + (h - ph_h) / 2
    rect = add_rect(slide, x, py, w, ph_h, ph_fill, name=f"그림 {num} 자리")
    tb = add_textbox(slide, x, py + ph_h / 2 - 0.3, w, 0.6, [
        Para([(f"그림 {num} 자리", St(16, "SemiBold", label_color))], lnspc=1.1, align="ctr"),
        Para([(f"docs/demo-day/figures/{num}-*.png 가 생기면 다시 빌드", St(8, "Regular", label_color, mono=True))],
             lnspc=1.3, align="ctr", before=4),
    ], name=f"그림 {num} 자리 라벨")
    log.append(f"그림 {num} 파일이 없어 자리 표시 도형을 넣었습니다.")
    return rect, None


# ---------------------------------------------------------------- notes
def build_notes(sc: SlideCopy | None, extra_log: list, figure_file=None, header=None):
    out = []
    if header:
        out += [header, ""]
    if sc is not None:
        out.append("말할 문장")
        out += sc.speech or ["(없음)"]
        if sc.figure_line:
            out += ["", "그림: " + sc.figure_line.strip()]
        if sc.evidence:
            out += ["", "근거"] + sc.evidence
    if extra_log:
        out += ["", "빌드 로그 (build_deck.py)"] + ["- " + s for s in extra_log]
    return "\n".join(out)


def set_notes(slide, text):
    tf = slide.notes_slide.notes_text_frame
    tf.text = text


# ---------------------------------------------------------------- column stacker
class Column:
    """Stack native blocks top-down inside a box; measure before placing."""

    def __init__(self, x, y, w, max_h):
        self.x, self.y0, self.w, self.max_h = x, y, w, max_h
        self.items = []  # (kind, payload, height)

    def para(self, paras, gap_after=0.0):
        h = paras_height(paras, self.w)
        self.items.append(("text", paras, h, gap_after))

    def rule(self, gap_after=0.12):
        self.items.append(("rule", None, 0.0, gap_after))

    def height(self):
        return sum(i[2] + i[3] for i in self.items)

    def fits(self):
        return self.height() <= self.max_h + 1e-6

    def place(self, slide, valign="t"):
        y = self.y0
        if valign == "m":
            y += max(0.0, (self.max_h - self.height()) / 2)
        for kind, payload, h, gap in self.items:
            if kind == "text":
                add_textbox(slide, self.x, y, self.w, h + 0.04, payload)
            else:
                add_rule(slide, self.x, y, self.w)
            y += h + gap
        return y


def bullet_paras(b: Bullet, size, label_bold=True, color=NAVY, sub_color=None, lnspc=1.38,
                 with_children=True):
    base = St(size, "Regular", color)
    label, rest = split_label(b.text)
    runs = []
    if label and label_bold:
        runs.append((label + ": ", St(size, "SemiBold", color)))
        if rest:
            runs += runs_from_inline(rest, base)
    else:
        runs += runs_from_inline(b.text, base)
    paras = [Para(runs, lnspc=lnspc)]
    if with_children:
        for c in b.children:
            paras.append(Para(runs_from_inline(c.text, St(size - 0.5, "Regular", sub_color or color)),
                              lnspc=lnspc, before=3, bullet="–", marL=0.2, indent=-0.16))
            for g in c.children:
                paras.append(Para(runs_from_inline(g.text, St(size - 1, "Regular", MUTED)),
                                  lnspc=lnspc, before=2, bullet="·", marL=0.4, indent=-0.14))
    return paras


def flatten_children_text(b: Bullet, depth=1):
    out = []
    for c in b.children:
        out.append("  " * depth + "- " + strip_md(c.text))
        out += flatten_children_text(c, depth + 1)
    return out


def fit_bullets_column(slide, bullets, x, y, w, max_h, log, sizes=(11, 10.5, 10, 9.5),
                       rules=True, place=True, valign="t"):
    """Render bullets as a hairline ledger; shrink, then drop sub-bullets to notes."""
    moved = []
    for with_children in (True, False):
        for size in sizes:
            colm = Column(x, y, w, max_h)
            for i, b in enumerate(bullets):
                if rules and i > 0:
                    colm.rule()
                colm.para(bullet_paras(b, size, with_children=with_children),
                          gap_after=0.12 if rules else 0.1)
            if colm.fits():
                if not with_children:
                    for b in bullets:
                        if b.children:
                            moved.append(strip_md(b.text))
                            moved += flatten_children_text(b)
                    log.append("화면 텍스트가 넘쳐 하위 항목을 슬라이드에서 빼고 노트로 옮겼습니다: "
                               + " / ".join(m.strip() for m in moved))
                elif size != sizes[0]:
                    log.append(f"화면 텍스트를 {sizes[0]}pt에서 {size}pt로 줄였습니다.")
                if place:
                    colm.place(slide, valign)
                return colm, size, moved
    log.append("경고: 첫 단계 항목만으로도 화면 텍스트가 넘칩니다. 확인 필요.")
    if place:
        colm.place(slide, valign)
    return colm, sizes[-1], moved


def place_footnote(slide, shape, small_lines, log, x=L, max_w=FOOT_MAX_W, run_index=1):
    """Small print -> footnote shape (formatting of the template's plain run)."""
    if not small_lines:
        remove_shape(slide, shape)
        return FOOT_BOTTOM - 0.42
    text = "  ·  ".join(small_lines) if len(small_lines) > 1 else small_lines[0]
    h = measure_shape_text(shape, [text], max_w, run_index=run_index) + 0.03
    top = FOOT_BOTTOM - max(h, 0.2)
    replace_text(shape, [text], run_index=run_index)
    set_geom(shape, x, top, max_w, max(h, 0.2))
    return top


def set_kicker(shape, sc: SlideCopy):
    replace_text(shape, [f"{sc.num:02d}  {sc.section}"], wrap=False)


def set_title(slide, shape, title, width, log, max_lines=2):
    face, size, spc, lnspc = proto_style(shape)
    n = wrap_count([(title, face, size, spc)], width)
    if n > max_lines:
        log.append(f"제목이 {n}줄로 넘칩니다(최대 {max_lines}줄): {title}")
    replace_text(shape, [title])


# ---------------------------------------------------------------- slide builders
def build_cover(slide, sc, log):
    # 2 title, 3 subtitle, 56 kicker, 57 top-right meta. The template's rising line chart and
    # quarter axis are dropped: a growth curve would claim a trend this project does not have.
    keep_only(slide, {2, 3, 56, 57})
    title = shape_by_id(slide, 2)
    face, size, spc, lnspc = proto_style(title)
    w = Emu(title.width).inches
    n = wrap_count([(sc.title, face, size, spc)], w)
    replace_text(title, [sc.title], size=size if n <= 2 else size - 8)
    if n > 2:
        log.append(f"표지 제목이 {n}줄이라 {size - 8:.0f}pt로 줄였습니다.")
    texts = [b.text for b in sc.bullets]
    kicker = shape_by_id(slide, 56)
    sub = shape_by_id(slide, 3)
    if texts:
        replace_text(kicker, [texts[0]], wrap=False)
    else:
        remove_shape(slide, kicker)
    rest = texts[1:]
    if rest:
        sw = 7.83
        h = measure_shape_text(sub, rest, sw) + 0.05
        replace_text(sub, rest)
        set_geom(sub, 0.75, 3.3, sw, max(0.7, h))
    else:
        remove_shape(slide, sub)
    meta = shape_by_id(slide, 57)
    if sc.small:
        replace_text(meta, ["  ·  ".join(sc.small)], wrap=False)
    else:
        remove_shape(slide, meta)


def build_fig_ledger(slide, sc, figs, log):
    """Slide 2: figure 8 cols left, ledger 4 cols right."""
    keep_only(slide, {2, 3, 23})
    set_kicker(shape_by_id(slide, 3), sc)
    set_title(slide, shape_by_id(slide, 2), sc.title, 8.83, log)
    foot_top = place_footnote(slide, shape_by_id(slide, 23), sc.small, log)
    bot = min(BOT, foot_top - 0.15)
    fig_w = cols_w(8)
    fig_h = min(fig_w * 9 / 16, bot - TOP)
    figfile = None
    if sc.figure:
        _, figfile = add_picture_or_placeholder(slide, figs, sc.figure, L, TOP, fig_w, fig_h, log)
    x, w = col_x(8), cols_w(4)
    colm = Column(x, TOP, w, bot - TOP)
    accent_used = False
    for i, b in enumerate(sc.bullets):
        if i:
            colm.rule()
        if b.children:
            colm.para([Para([(strip_md(b.text), St(9.5, "Medium", MUTED))], lnspc=1.3)], 0.1)
            for c in b.children:
                label, value = split_label(c.text, 20)
                if label is None:
                    colm.para([Para(runs_from_inline(c.text, St(11)), lnspc=1.38)], 0.08)
                    continue
                colm.rule(0.08)
                colm.para([Para([(label, St(9.5, "Medium", MUTED))], lnspc=1.2)], 0.0)
                vc = ACCENT if not accent_used else NAVY
                accent_used = True
                colm.para([Para([(value, St(26, "SemiBold", vc, spc=-0.7))], lnspc=1.05)], 0.1)
        else:
            colm.para([Para(runs_from_inline(b.text, St(11)), lnspc=1.4)], 0.12)
    if not colm.fits():
        log.append("오른쪽 원장이 넘칩니다. 하위 항목 숫자를 줄이거나 그림 폭을 줄여야 합니다.")
    colm.place(slide)
    return figfile


def build_steps_fig(slide, sc, figs, log):
    """Slide 3: STEP list 4 cols left, figure 8 cols right."""
    keep_only(slide, {2, 3, 42})
    set_kicker(shape_by_id(slide, 3), sc)
    set_title(slide, shape_by_id(slide, 2), sc.title, 8.83, log)
    foot_top = place_footnote(slide, shape_by_id(slide, 42), sc.small, log)
    bot = min(BOT, foot_top - 0.15)
    fig_x, fig_w = col_x(4), cols_w(8)
    figfile = None
    if sc.figure:
        _, figfile = add_picture_or_placeholder(slide, figs, sc.figure, fig_x, TOP, fig_w,
                                                min(fig_w * 9 / 16, bot - TOP), log)
    circled = "①②③④⑤⑥⑦⑧⑨⑩"
    converted = False
    for size in (11, 10.5, 10, 9.5):
        colm = Column(L, TOP, cols_w(4), bot - TOP)
        n = len(sc.bullets)
        for i, b in enumerate(sc.bullets):
            text = b.text
            label = None
            if text and text[0] in circled:
                label = f"STEP {circled.index(text[0]) + 1:02d}"
                text = text[1:].strip()
                converted = True
            if i:
                colm.rule(0.1)
            if label:
                colm.para([Para([(label, St(7.5, "Regular", ACCENT if i == n - 1 else MUTED,
                                             mono=True, spc=0.6))], lnspc=1.2)], 0.04)
            # +0.12in: LibreOffice/PowerPoint wrap mono runs earlier than the measurement
            colm.para([Para(runs_from_inline(text, St(size)), lnspc=1.38)], 0.22)
        if colm.fits():
            break
    if size != 11:
        log.append(f"단계 목록을 11pt에서 {size}pt로 줄였습니다.")
    if not colm.fits():
        log.append("경고: 단계 목록이 본문 영역을 넘칩니다.")
    if converted:
        log.append("①②③④ 번호는 팩 규칙(번호 원 배지 금지)에 따라 모노 'STEP 0N' 라벨로 바꿨습니다.")
    colm.place(slide)
    return figfile


def build_rows(slide, sc, log):
    """Slide 4: contents-row archetype; one row per bullet ('이름: 설명')."""
    num_ids, name_ids, desc_ids = [7, 32, 57, 82], [8, 33, 58, 83], [9, 34, 59, 84]
    line_ids = [6, 31, 56, 81, 106]
    rows = sc.bullets[:4]
    if len(sc.bullets) > 4:
        log.append("행이 4개를 넘어 5번째부터 노트로 옮겼습니다: "
                   + " / ".join(strip_md(b.text) for b in sc.bullets[4:]))
    n = len(rows)
    keep = {2, 3} | set(num_ids[:n] + name_ids[:n] + desc_ids[:n] + line_ids[:n + 1])
    keep_only(slide, keep)
    set_kicker(shape_by_id(slide, 3), sc)
    set_title(slide, shape_by_id(slide, 2), sc.title, 8.83, log)
    top, bottom = 2.12, 6.44
    pitch = min(1.44, (bottom - top) / max(n, 1))
    name_x, name_w = 2.75, R - 2.75
    for i, b in enumerate(rows):
        y = top + i * pitch
        label, desc = split_label(b.text, 16)
        if label is None:
            label, desc = strip_md(b.text), ""
        set_geom(shape_by_id(slide, line_ids[i]), y=y)
        num = shape_by_id(slide, num_ids[i])
        replace_text(num, [f"{i + 1:02d}"], wrap=False)
        set_geom(num, y=y + 0.14)
        nm = shape_by_id(slide, name_ids[i])
        replace_text(nm, [label])
        set_geom(nm, name_x, y + 0.2, name_w, 0.42)
        ds = shape_by_id(slide, desc_ids[i])
        dsize = 13
        h = measure_shape_text(ds, [desc], name_w, size=dsize)
        if 0.66 + h > pitch - 0.1:
            dsize = 11
            h = measure_shape_text(ds, [desc], name_w, size=dsize)
            log.append(f"{i + 1}행 설명을 11pt로 줄였습니다.")
        replace_text(ds, [desc], size=dsize)
        set_geom(ds, name_x, y + 0.66, name_w, h + 0.05)
    set_geom(shape_by_id(slide, line_ids[n]), y=top + n * pitch)
    return [strip_md(b.text) for b in sc.bullets[4:]]


def build_divider(slide, sc, total, log):
    """Slide 5: section divider. 'X: a = b · c = d' bullets become the list."""
    num_ids, text_ids = [13, 15, 17, 19, 21], [14, 16, 18, 20, 22]
    list_items, list_label, summary = [], None, []
    for b in sc.bullets:
        label, rest = split_label(b.text, 16)
        parts = [p.strip() for p in (rest if label else b.text).split(" · ")]
        if len(parts) >= 2 and all(" = " in p for p in parts):
            list_label = label
            list_items += [tuple(x.strip() for x in p.split(" = ", 1)) for p in parts]
        else:
            summary.append(b.text)
    items = list_items[:5]
    keep = set(range(2, 13)) | set(num_ids[:len(items)] + text_ids[:len(items)])
    keep_only(slide, keep)
    replace_text(shape_by_id(slide, 4), [f"{sc.num:02d}"], wrap=False)
    replace_text(shape_by_id(slide, 12), [f"{sc.num:02d} / {total:02d}  ·  {sc.section}"], wrap=False)
    title = shape_by_id(slide, 2)
    face, size, spc, lnspc = proto_style(title)
    tw = 5.83
    th = measure_shape_text(title, [sc.title], tw) + 0.1
    ty = 1.0
    replace_text(title, [sc.title])
    set_geom(title, 6.76, ty, tw, th)
    y = ty + th + 0.15
    body = shape_by_id(slide, 3)
    if summary:
        bh = measure_shape_text(body, summary, 4.83) + 0.05
        replace_text(body, summary)
        set_geom(body, 6.76, y, 5.6, bh)
        y += bh + 0.35
    else:
        remove_shape(slide, body)
        y += 0.2
    if list_label:
        add_textbox(slide, 6.76, y, 4.0, 0.22,
                    [Para([(list_label, St(8, "Regular", LAVENDER, mono=True, spc=0.8))], lnspc=1.2)],
                    name="목록 라벨")
        y += 0.34
    for i, (k, v) in enumerate(items):
        nb, tb = shape_by_id(slide, num_ids[i]), shape_by_id(slide, text_ids[i])
        replace_text(nb, [k], wrap=False)
        set_geom(nb, 6.76, y + 0.02, 0.6, 0.25)
        replace_text(tb, [v])
        set_geom(tb, 7.40, y, 5.0, 0.3)
        y += 0.42
    if len(list_items) > 5:
        log.append("목록 항목이 5개를 넘어 나머지를 노트로 옮겼습니다.")


def build_tiles_fig(slide, sc, figs, log):
    """Slide 6: four number tiles (flat surface, no border) + figure."""
    keep_only(slide, {2, 3, 44})
    set_kicker(shape_by_id(slide, 2), sc)
    title = shape_by_id(slide, 3)
    replace_text(title, [sc.title], size=28)   # same size as the 04 본문 title placeholder
    set_geom(title, L, 0.84, 8.83, 1.04)
    foot_top = place_footnote(slide, shape_by_id(slide, 44), sc.small, log, run_index=1)
    bot = min(BOT, foot_top - 0.18)
    tiles = []
    for b in sc.bullets:
        m = re.search(r"\*\*([\d,.]+)\*\*\s*([^\s:,(]*)", b.text)
        if m:
            caption = (b.text[:m.start()] + b.text[m.end():]).strip()
            caption = re.sub(r"\s+([,:])", r"\1", caption)
            caption = re.sub(r"^[,:]\s*", "", caption)
            caption = re.sub(r"\s{2,}", " ", caption).strip(" ,")
            tiles.append((m.group(1), m.group(2), caption))
        else:
            tiles.append((None, None, b.text))
    accent_i = 0
    for i, (num, unit, _) in enumerate(tiles):
        if num and re.search(r"(^|\D)" + re.escape(num) + r"\s*" + re.escape(unit or ""), sc.title):
            accent_i = i
            break
    n = len(tiles)
    gcols = 2 if n > 2 else n
    grows = (n + gcols - 1) // gcols
    area_w = cols_w(5)
    gap = 0.18
    tw = (area_w - gap * (gcols - 1)) / gcols
    th = (bot - TOP - gap * (grows - 1)) / grows
    pad = 0.2
    for i, (num, unit, cap) in enumerate(tiles):
        cx = L + (i % gcols) * (tw + gap)
        cy = TOP + (i // gcols) * (th + gap)
        add_rect(slide, cx, cy, tw, th, SURFACE, name=f"숫자 타일 {i + 1}")
        y = cy + pad
        if num:
            color = ACCENT if i == accent_i else NAVY
            runs = [(num, St(60, "Light", color, spc=-2.4))]
            if unit:
                runs.append((" " + unit, St(14, "SemiBold", color)))
            add_textbox(slide, cx + pad, y - 0.05, tw - 2 * pad, 0.95, [Para(runs, lnspc=1.0)],
                        name=f"숫자 {num}")
            y += 0.98
        for size in (10.5, 10, 9.5):
            paras = [Para(runs_from_inline(cap, St(size, "Regular", NAVY)), lnspc=1.35)]
            ch = paras_height(paras, tw - 2 * pad)
            if y + ch <= cy + th - 0.1:
                break
        else:
            log.append(f"타일 {i + 1} 설명이 타일을 넘칩니다.")
        add_textbox(slide, cx + pad, y, tw - 2 * pad, ch + 0.05, paras, name=f"타일 설명 {i + 1}")
    fx = col_x(5) + 0.1
    fw = R - fx
    fh = min(fw * 9 / 16, bot - TOP)
    figfile = None
    if sc.figure:
        _, figfile = add_picture_or_placeholder(slide, figs, sc.figure, fx, TOP, fw, bot - TOP, log)
    return figfile


def build_panel_fig(slide, sc, figs, log):
    """Slide 7: 7:5 panel — ledger left (7 cols), figure on the panel."""
    keep_only(slide, {2, 3, 16})
    set_kicker(shape_by_id(slide, 3), sc)
    set_title(slide, shape_by_id(slide, 2), sc.title, 6.83, log)
    foot_top = place_footnote(slide, shape_by_id(slide, 16), sc.small, log)
    bot = min(BOT, foot_top - 0.15)
    fit_bullets_column(slide, sc.bullets, L, TOP, cols_w(7), bot - TOP, log,
                       sizes=(12, 11.5, 11, 10.5, 10))
    figfile = None
    if sc.figure:
        pad = 0.3
        fw = SLIDE_W - PANEL_X - 2 * pad
        _, figfile = add_picture_or_placeholder(slide, figs, sc.figure, PANEL_X + pad, TOP,
                                                fw, bot - TOP, log, ph_fill=SURFACE_ALT)
    return figfile


def build_fig_text(slide, sc, figs, log):
    """Slide 8: figure 6 cols left, text 6 cols right."""
    keep_only(slide, {2, 3, 17})
    set_kicker(shape_by_id(slide, 3), sc)
    set_title(slide, shape_by_id(slide, 2), sc.title, 8.83, log)
    foot_top = place_footnote(slide, shape_by_id(slide, 17), sc.small, log)
    bot = min(BOT, foot_top - 0.15)
    fw = cols_w(6)
    figfile = None
    if sc.figure:
        _, figfile = add_picture_or_placeholder(slide, figs, sc.figure, L, TOP, fw,
                                                bot - TOP, log)
    _, _, moved = fit_bullets_column(slide, sc.bullets, col_x(6), TOP, cols_w(6), bot - TOP, log,
                                     sizes=(11, 10.5, 10, 9.5))
    return figfile, moved


def build_panel_groups(slide, sc, log):
    """Slide 9: 7:5 panel — first group left as numbered rows, second group on the panel."""
    keep_only(slide, {2, 3, 18})
    set_kicker(shape_by_id(slide, 3), sc)
    set_title(slide, shape_by_id(slide, 2), sc.title, 6.83, log)
    foot_top = place_footnote(slide, shape_by_id(slide, 18), sc.small, log)
    bot = min(BOT, foot_top - 0.15)
    groups = [b for b in sc.bullets if b.children]
    if len(groups) != 2 or len(sc.bullets) != 2:
        log.append("그룹 구조가 예상(2그룹)과 달라 왼쪽 열에 모두 넣었습니다.")
        fit_bullets_column(slide, sc.bullets, L, TOP, cols_w(7), bot - TOP, log, sizes=(14, 12, 11, 10))
        return
    left, right = groups
    lw = cols_w(7)
    for size in (16, 14, 12):
        colm = Column(L, TOP, lw, bot - TOP)
        colm.para([Para([(strip_md(left.text), St(9.5, "Medium", MUTED))], lnspc=1.2)], 0.14)
        for i, c in enumerate(left.children):
            colm.rule(0.12)
            colm.para([Para([(f"{i + 1:02d}", St(8, "Regular", MUTED, mono=True, spc=0.6))], lnspc=1.2)], 0.02)
            colm.para([Para(runs_from_inline(c.text, St(size, "Regular", NAVY)), lnspc=1.25)], 0.12)
        if colm.fits():
            break
    colm.place(slide)
    px = 7.99
    pw = SLIDE_W - px - 0.75
    for size in (18, 16, 14, 12):
        colp = Column(px, TOP, pw, bot - TOP)
        colp.para([Para([(strip_md(right.text), St(9.5, "Medium", ACCENT))], lnspc=1.2)], 0.16)
        for i, c in enumerate(right.children):
            if i:
                colp.rule(0.16)
            colp.para([Para(runs_from_inline(c.text, St(size, "SemiBold", NAVY, spc=-0.3)), lnspc=1.25)], 0.16)
        if colp.fits():
            break
    colp.place(slide)


_QR_DIR = None


def add_qr(slide, url, x, y, size, name=None):
    """Real QR code (navy modules on white, 2-module quiet zone) as a picture; descr = URL."""
    global _QR_DIR
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M
    if _QR_DIR is None:
        _QR_DIR = tempfile.mkdtemp(prefix="deck-qr-")
    q = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=12, border=2)
    q.add_data(url)
    q.make(fit=True)
    path = os.path.join(_QR_DIR, f"qr-{abs(hash(url))}.png")
    q.make_image(fill_color="#" + NAVY, back_color="white").save(path)
    pic = slide.shapes.add_picture(path, Inches(x), Inches(y), Inches(size), Inches(size))
    pic.name = name or "QR"
    pic._element.nvPicPr.cNvPr.set("descr", url)
    return pic


CARD_RE = re.compile(r"^(체결|거부)(?:\s*·\s*([A-Za-z]+))?:\s*(.*)$")


def build_killer(slide, sc, figs, log):
    """Slide 6: three native cards (settled / refused / refused) with real QR codes,
    a one-line strip of testnet numbers, and the small print. Always native: the cards stay
    editable and the QR codes sit inside the card they belong to. Figure 07 is for documents."""
    keep_only(slide, {2, 3, 44})
    set_kicker(shape_by_id(slide, 2), sc)
    title = shape_by_id(slide, 3)
    replace_text(title, [sc.title], size=28)
    set_geom(title, L, 0.84, 8.83, 1.04)
    foot_top = place_footnote(slide, shape_by_id(slide, 44), sc.small, log, run_index=1)
    cards, strip = [], None
    for b in sc.bullets:
        m = CARD_RE.match(b.text)
        if m:
            cards.append((m.group(1), m.group(2), m.group(3), b.children))
        elif b.text.startswith("띠:"):
            strip = b.text.split(":", 1)[1].strip()
        else:
            log.append("카드도 띠도 아닌 화면 텍스트가 있어 빼고 노트로 옮겼습니다: " + strip_md(b.text))
    y_strip = foot_top - 0.16
    if strip:
        parts = [p.strip() for p in strip.split(" · ")]
        paras = [Para([(" · ".join(parts), St(10.5, "Regular", MUTED))], lnspc=1.2)]
        h = paras_height(paras, R - L)
        y_strip = foot_top - 0.14 - h
        add_rule(slide, L, y_strip - 0.12, R - L)
        add_textbox(slide, L, y_strip, R - L, h + 0.04, paras, name="띠")
    if sc.figure and sc.figure != "07":
        log.append(f"그림 {sc.figure}은 6번 카드 구성에서 쓰지 않습니다.")
    n = max(len(cards), 1)
    gap, pad, qr = 0.18, 0.22, 1.4
    cw = (R - L - gap * (n - 1)) / n
    top, bot = TOP, y_strip - 0.3
    for i, (kind, event, text, children) in enumerate(cards):
        cx = L + i * (cw + gap)
        settled = kind == "체결"
        add_rect(slide, cx, top, cw, bot - top, SURFACE, name=f"카드 {i + 1}")
        if settled:
            add_rect(slide, cx, top, cw, 0.05, ACCENT, name=f"카드 {i + 1} 강조선")
        color = ACCENT if settled else NAVY
        label = "메인넷  ·  " + ("체결" if settled else "거부") + (f"  ·  {event}" if event else "")
        y = top + pad + 0.04
        add_textbox(slide, cx + pad, y, cw - 2 * pad, 0.22,
                    [Para([(label, St(8, "Regular", ACCENT if settled else MUTED, mono=True, spc=0.4))],
                          lnspc=1.1)], name=f"카드 {i + 1} 라벨")
        y += 0.36
        bm = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", text)
        big, desc = (bm.group(1), bm.group(2)) if bm else (None, text)
        if big:
            paras = [Para([(big, St(28, "SemiBold", color, spc=-0.6))], lnspc=1.0)]
            h = paras_height(paras, cw - 2 * pad)
            add_textbox(slide, cx + pad, y, cw - 2 * pad, h + 0.05, paras, name=f"카드 {i + 1} 숫자")
            y += h + 0.14
        meta = [c.text for c in children if not c.text.startswith("QR")]
        urls = [re.search(r"`([^`]+)`", c.text).group(1) for c in children if c.text.startswith("QR")]
        bottom_h = qr
        for size in (14, 13, 12, 11.5, 11):
            paras = [Para(runs_from_inline(desc, St(size, "Regular", NAVY)), lnspc=1.35)]
            h = paras_height(paras, cw - 2 * pad)
            if y + h <= bot - pad - bottom_h - 0.12:
                break
        else:
            log.append(f"카드 {i + 1} 설명이 카드를 넘칩니다.")
        add_textbox(slide, cx + pad, y, cw - 2 * pad, h + 0.05, paras, name=f"카드 {i + 1} 설명")
        qx, qy = cx + cw - pad - qr, bot - pad - qr
        if urls:
            add_qr(slide, urls[0], qx, qy, qr, name=f"QR 카드 {i + 1}")
        else:
            log.append(f"카드 {i + 1}에 QR 주소가 없습니다.")
        mw = cw - 2 * pad - (qr + 0.15 if urls else 0)
        lines = [p.strip() for m_ in meta for p in strip_md(m_).split(" · ")]
        mparas = [Para([(ln, St(9.5, "Regular", MUTED, mono=ln.startswith("tx") or ln.startswith("블록")))],
                       lnspc=1.3) for ln in lines]
        mh = paras_height(mparas, mw)
        add_textbox(slide, cx + pad, bot - pad - mh, mw, mh + 0.04, mparas, name=f"카드 {i + 1} tx")
    return None


def build_backup_text(slide, sc, by_num, log):
    """Q&A backup: question as title, answer ledger left, panel = where the deck answers first + evidence."""
    keep_only(slide, {2, 3, 16})
    replace_text(shape_by_id(slide, 3), [f"백업 {sc.backup:02d}  ·  질문"], wrap=False)
    tshape = shape_by_id(slide, 2)
    face, size, spc, _ = proto_style(tshape)
    tsize = size
    while wrap_count([(sc.title, face, tsize, spc)], 6.83) > 2 and tsize > size - 8:
        tsize -= 2
    replace_text(tshape, [sc.title], size=tsize if tsize != size else None)
    if tsize != size:
        log.append(f"질문 제목을 {size:.0f}pt에서 {tsize:.0f}pt로 줄였습니다.")
    place_footnote(slide, shape_by_id(slide, 16), [], log)
    lines = wrap_count([(sc.title, face, tsize, spc)], 6.83)
    top = TOP + (0.4 if lines > 1 else 0.0)
    fit_bullets_column(slide, sc.bullets, L, top, cols_w(7), BOT - top, log,
                       sizes=(12, 11.5, 11, 10.5, 10))
    px = PANEL_X + 0.3
    pw = SLIDE_W - px - 0.45
    ref = sc.main_ref.strip()
    main = by_num.get(int(ref)) if ref.isdigit() else None
    for esize in (10, 9.5, 9):
        colp = Column(px, TOP, pw, BOT - TOP)
        colp.para([Para([("본문에서 먼저 답한 곳", St(8, "Regular", ACCENT, mono=True, spc=0.6))], lnspc=1.2)], 0.08)
        if main:
            colp.para([Para([(f"{main.num:02d}", St(40, "Light", ACCENT, spc=-1.2))], lnspc=1.0)], 0.06)
            colp.para([Para(runs_from_inline(main.title, St(12, "SemiBold", NAVY)), lnspc=1.3)], 0.2)
        colp.rule(0.14)
        colp.para([Para([("근거", St(8, "Regular", MUTED, mono=True, spc=0.6))], lnspc=1.2)], 0.06)
        for e in sc.evidence:
            e = re.sub(r"^-\s*", "", e)
            colp.para([Para(runs_from_inline(e, St(esize, "Regular", MUTED)), lnspc=1.3)], 0.06)
        if colp.fits():
            break
    else:
        log.append("백업 패널의 근거가 넘칩니다.")
    if not main:
        log.append(f"본문 번호를 찾지 못했습니다: '{sc.main_ref}'")
    colp.place(slide)


def build_closing(slide, sc, log):
    """Slide 10: closing (navy). Team line -> subtitle, QR line -> meta + real QR codes.
    Decorative chart shapes are dropped (same reason as the cover)."""
    keep_only(slide, {2, 3, 46})
    title = shape_by_id(slide, 2)
    replace_text(title, [sc.title])
    team = [b.text for b in sc.bullets if "QR" not in b.text]
    qr = [b for b in sc.bullets if "QR" in b.text]
    sub = shape_by_id(slide, 3)
    if team:
        h = measure_shape_text(sub, team, 7.83) + 0.05
        replace_text(sub, team)
        set_geom(sub, 0.75, 3.3, 7.83, max(0.5, h))
        meta_y = 3.3 + max(0.5, h) + 0.15
    else:
        remove_shape(slide, sub)
        meta_y = 3.3
    meta = shape_by_id(slide, 46)
    if qr:
        meta_text = re.sub(r"https?://", "", strip_md(qr[0].text))
        replace_text(meta, [meta_text])
        h = measure_shape_text(meta, [meta_text], 6.24) + 0.05
        set_geom(meta, 0.75, meta_y, 6.24, h)
        _, rest = split_label(qr[0].text, 10)
        entries = re.findall(r"([^,`]+?)\s*`([^`]+)`", rest)
        size = 1.25
        x = R - len(entries) * size - (len(entries) - 1) * 0.35
        for i, (label, url) in enumerate(entries):
            qx = x + i * (size + 0.35)
            add_qr(slide, url, qx, 1.05, size, name=f"QR 마무리 {i + 1}")
            add_textbox(slide, qx - 0.15, 1.05 + size + 0.1, size + 0.3, 0.22,
                        [Para([(label.strip(" ,:"), St(9.5, "Regular", ON_NAVY_MUTED))],
                              align="ctr", lnspc=1.1)], name=f"QR 설명 {i + 1}")
    else:
        remove_shape(slide, meta)


def build_backup(slide, sc, figs, log):
    keep_only(slide, {2, 3, 29})
    num = (sc.figure if sc and sc.figure else BACKUP_FIGURE)
    kicker = f"백업 {sc.backup:02d}  ·  질문" if sc else "Q&A 백업"
    replace_text(shape_by_id(slide, 3), [kicker], wrap=False)
    replace_text(shape_by_id(slide, 2), [sc.title if sc else "크기별 경제성"])
    foot = shape_by_id(slide, 29)
    hits = sorted(glob.glob(os.path.join(figs, f"{num}-*.png")))
    name = os.path.basename(hits[0]) if hits else f"{num}-*.png"
    small = [strip_md(b.text) for b in sc.bullets] if sc and sc.bullets else []
    foot_top = place_footnote(slide, foot, small + [f"docs/demo-day/figures/{name}"], log, run_index=1)
    h = min(BOT, foot_top - 0.15) - TOP
    w = h * 16 / 9
    add_picture_or_placeholder(slide, figs, num, (SLIDE_W - w) / 2, TOP, w, h, log)
    return name


def duplicate_slide(prs, src, keep_ids):
    """New slide on the same layout carrying deep copies of src's shapes `keep_ids` (text only)."""
    dst = prs.slides.add_slide(src.slide_layout)
    for shp in list(dst.shapes):
        shp._element.getparent().remove(shp._element)
    for shp in src.shapes:
        if shp.shape_id in keep_ids:
            dst.shapes._spTree.append(copy.deepcopy(shp._element))
    return dst


# ---------------------------------------------------------------- template-wide edits
LAYOUT_FULL = {
    "GYEOL PAYMENTS  ·  Q3 2026 SHAREHOLDER UPDATE": "HSK OPTIMALMARKET  ·  DEMO DAY",
}
LAYOUT_TOKENS = [("GYEOL", "HSK"), ("PAYMENTS", "OPTIMALMARKET"), ("Q3 2026", "DEMO DAY")]


def retext_layouts(prs):
    for layout in prs.slide_layouts:
        for shp in layout.shapes:
            if not shp.has_text_frame or shp.is_placeholder:
                continue
            for p in shp.text_frame.paragraphs:
                for r in p.runs:
                    if r.text in LAYOUT_FULL:
                        r.text = LAYOUT_FULL[r.text]
                        continue
                    for a, b in LAYOUT_TOKENS:
                        if a in r.text:
                            r.text = r.text.replace(a, b)


def reorder_slides(prs, order_slides):
    sldIdLst = prs.slides._sldIdLst
    by_part = {}
    for sldId in list(sldIdLst):
        by_part[prs.part.related_part(sldId.rId)] = sldId
    keep_parts = [s.part for s in order_slides]
    for part, sldId in by_part.items():
        sldIdLst.remove(sldId)
        if part not in keep_parts:
            prs.part.drop_rel(sldId.rId)
    for part in keep_parts:
        sldIdLst.append(by_part[part])


# ---------------------------------------------------------------- main
def build(template, copy_path, figs, out):
    for path, what in ((template, "템플릿"), (copy_path, "원고")):
        if not os.path.exists(path):
            sys.exit(f"{what} 파일이 없습니다: {path}")
    slides = parse_copy(copy_path)
    mains = [s for s in slides if not s.backup]
    backups = sorted((s for s in slides if s.backup), key=lambda s: s.backup)
    if [s.num for s in mains] != list(range(1, 11)):
        print(f"경고: 슬라이드 섹션 번호가 1..10이 아닙니다: {[s.num for s in mains]}")
    by_num = {s.num: s for s in mains}
    prs = Presentation(template)
    tslides = list(prs.slides)
    text_backups = [b for b in backups if not b.figure]
    fig_backups = [b for b in backups if b.figure]
    if len(fig_backups) > 1:
        print("경고: 그림 백업은 하나만 만듭니다. 나머지: " + ", ".join(b.title for b in fig_backups[1:]))
    # copy the 7:5 panel archetype before slide 7 edits it
    dups = [duplicate_slide(prs, tslides[ARCHETYPE["bq"][0] - 1], {2, 3, 16}) for _ in text_backups]
    deck = []      # (slide obj, SlideCopy|None, key)
    for key in range(1, 11):
        deck.append((tslides[ARCHETYPE[key][0] - 1], by_num.get(key), key))
    deck += [(d, b, "bq") for d, b in zip(dups, text_backups)]
    deck.append((tslides[ARCHETYPE["qa"][0] - 1], fig_backups[0] if fig_backups else None, "qa"))
    reorder_slides(prs, [d[0] for d in deck])
    retext_layouts(prs)
    report = []
    total = 10
    for slide, sc, key in deck:
        log: list[str] = []
        figfile = None
        moved = []
        if key == 1:
            build_cover(slide, sc, log)
        elif key == 2:
            figfile = build_fig_ledger(slide, sc, figs, log)
        elif key == 3:
            figfile = build_steps_fig(slide, sc, figs, log)
        elif key == 4:
            moved = build_rows(slide, sc, log)
        elif key == 5:
            build_divider(slide, sc, total, log)
        elif key == 6:
            figfile = build_killer(slide, sc, figs, log)
        elif key == 7:
            figfile = build_panel_fig(slide, sc, figs, log)
        elif key == 8:
            figfile, moved = build_fig_text(slide, sc, figs, log)
        elif key == 9:
            build_panel_groups(slide, sc, log)
        elif key == 10:
            build_closing(slide, sc, log)
        elif key == "bq":
            build_backup_text(slide, sc, by_num, log)
        elif key == "qa":
            figfile = build_backup(slide, sc, figs, log)
        header = None
        if key in ("bq", "qa") and sc is not None:
            header = (f"백업 {sc.backup}. 질문: {sc.title}\n"
                      f"본문 {sc.main_ref}번에서 먼저 답합니다. 질문이 나올 때만 띄웁니다.")
        notes_log = list(log)
        if moved:
            notes_log.append("슬라이드에서 뺀 화면 텍스트(원문):")
            notes_log += moved
        set_notes(slide, build_notes(sc, notes_log, figfile, header))
        name = f"{key:>2}" if isinstance(key, int) else f"B{sc.backup}" if sc else "QA"
        report.append((name, ARCHETYPE[key][1], figfile, log))
    removed = [line for _, _, _, lg in report for line in lg if "슬라이드에서 빼" in line or "넘칩니다" in line]
    print(f"슬라이드 {len(deck)}장 (본문 10, 백업 {len(deck) - 10}). 넘침·뺀 문구 {len(removed)}건.")
    cp = prs.core_properties
    cp.title = "HSK OptimalMarket 데모데이 발표"
    cp.subject = "Demo day pitch deck (draft, generated by scripts/demo/build_deck.py)"
    cp.author = "HSK OptimalMarket"
    cp.last_modified_by = "build_deck.py"
    cp.comments = "Design: design-diversity ppt-precision-fintech-deck (MIT). Fonts: Pretendard, Geist Mono (OFL)."
    cp.keywords = ""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    prs.save(out)
    print(f"저장: {out}")
    for name, arch, fig, log in report:
        print(f"[{name}] {arch}" + (f"  · 그림 {fig}" if fig else ""))
        for line in log:
            print("      - " + line)


def render_preview(pptx, outdir):
    os.makedirs(outdir, exist_ok=True)
    for f in glob.glob(os.path.join(outdir, "slide-*.png")):
        os.remove(f)
    with tempfile.TemporaryDirectory() as tmp:
        profile = "file://" + os.path.join(tmp, "lo-profile")
        subprocess.run(["/usr/bin/soffice", f"-env:UserInstallation={profile}", "--headless",
                        "--convert-to", "pdf", "--outdir", tmp, pptx],
                       check=True, timeout=300, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pdf = os.path.join(tmp, os.path.splitext(os.path.basename(pptx))[0] + ".pdf")
        shutil.copy(pdf, os.path.join(outdir, "deck.pdf"))
        subprocess.run(["pdftoppm", "-png", "-r", "110", pdf, os.path.join(outdir, "slide")], check=True)
    for f in sorted(glob.glob(os.path.join(outdir, "slide-*.png"))):
        print(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--template", default=DEFAULT_TEMPLATE)
    ap.add_argument("--copy", default=DEFAULT_COPY, help="slide-copy.md")
    ap.add_argument("--figures", default=DEFAULT_FIGS)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--preview", metavar="DIR", help="also render PDF + one PNG per slide into DIR")
    a = ap.parse_args()
    build(a.template, a.copy, a.figures, a.out)
    if a.preview:
        render_preview(a.out, a.preview)


if __name__ == "__main__":
    main()
