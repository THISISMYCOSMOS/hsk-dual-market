#!/usr/bin/env python3
"""Build the demo-day pitch deck (.pptx) from docs/demo-day/deck/slide-copy.md.

    .runtime/venv/bin/python scripts/demo/build_deck.py [--preview DIR]

Design rules (docs/demo-day/deck/done-criteria.md, section F):
- One idea per slide. Content that does not fit goes to a new slide, not a smaller font.
- No ornaments made of text: no kicker labels, no 'STEP 01', no '라벨:' prefixes on screen,
  no chains of ' · ', no circled digits or arrow glyphs. Numbers only for real sequences.
- Colour carries meaning: one accent for the title keyword, green for a settled trade,
  amber for a refusal. Background is a quiet navy gradient.
- Real material only: app screenshots (docs/media), explorer captures of the mainnet txs
  (docs/demo-day/deck/shots), contract lines read from contracts/src at build time, real QR codes.

slide-copy.md fields per '## N. 섹션 (초)' / '## 백업 N. 질문':
  **제목:** headline   **강조:** substring(s) of the headline in the accent colour (' / ' separated)
  **부제:** one line under the headline   **순서:** 있음 (numbered steps)
  **배치:** cover | split | stats | cards | evidence | detail | flow | timeline | closing | qa | figure
  **구분:** 핵심 | 선택 (선택 slides can be cut for time)
  **캡처:** path | caption | crop=x0,y0,x1,y1 (fractions; repeatable)
  **코드:** path:line[-line] | path:line ... (lines are read from the file)
  **부호:** a code word shown large on detail slides (e.g. QuoteChanged())
  **화면 텍스트** bullets ('작은 글씨:' lines go to the footnote), **말할 문장** / **답할 문장**
  (speaker notes), **그림:**, **근거** (notes).
Text that does not fit is reported as '넘칩니다' in the notes and the build log (check C28).
Needs python-pptx, Pillow, qrcode.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_COPY = os.path.join(REPO, "docs/demo-day/deck/slide-copy.md")
DEFAULT_FIGS = os.path.join(REPO, "docs/demo-day/figures")
DEFAULT_OUT = os.path.join(REPO, "docs/demo-day/deck/hsk-optimalmarket-draft.pptx")

# ---------------------------------------------------------------- tokens
BG_TOP = "0E1D3B"
BG_BOT = "070E1E"
CARD = "13223F"
LINE = "263B60"
TEXT = "F2F5FA"
MUTED = "A3B1C6"
FAINT = "74859F"
ACCENT = "A9A6F2"
OK = "5CCB97"
REFUSE = "F0B44C"

W, H = 13.333, 7.5
L, R = 0.75, 12.583
CW = R - L


# ---------------------------------------------------------------- parsing
@dataclass
class Bullet:
    text: str
    level: int
    children: list = field(default_factory=list)


@dataclass
class SlideCopy:
    num: int
    section: str
    seconds: str
    title: str = ""
    bullets: list = field(default_factory=list)
    small: list = field(default_factory=list)
    screen_note: str = ""
    speech: list = field(default_factory=list)
    figure_line: str = ""
    figure: str | None = None
    evidence: list = field(default_factory=list)
    backup: int = 0
    main_ref: str = ""
    accent: list = field(default_factory=list)
    subtitle: str = ""
    layout: str = ""
    tier: str = ""
    ordered: bool = False
    shots: list = field(default_factory=list)      # [(path, caption, crop)]
    code: list = field(default_factory=list)       # ['path:a-b', ...]
    codeword: str = ""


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
        if raw.startswith("## "):
            cur = None
            continue
        if cur is None or raw.strip() == "---":
            continue
        h = HEADER_RE.match(raw)
        if h:
            key = h.group(1).strip().rstrip(":").strip()
            rest = h.group(2).strip()
            block = None
            if key == "제목":
                cur.title = strip_md(rest)
            elif key.startswith("화면 텍스트"):
                block = "screen"
                cur.screen_note = rest
            elif key == "본문":
                cur.main_ref = strip_md(rest)
            elif key == "강조":
                cur.accent = [a.strip() for a in strip_md(rest).split(" / ") if a.strip()]
            elif key == "부제":
                cur.subtitle = strip_md(rest)
            elif key == "배치":
                cur.layout = strip_md(rest)
            elif key == "구분":
                cur.tier = strip_md(rest)
            elif key == "순서":
                cur.ordered = "있음" in rest
            elif key == "부호":
                cur.codeword = strip_md(rest)
            elif key == "캡처":
                parts = [p.strip() for p in strip_md(rest).split(" | ")]
                crop, cap = None, ""
                for p in parts[1:]:
                    if p.startswith("crop="):
                        crop = tuple(float(v) for v in p[5:].split(","))
                    else:
                        cap = p
                cur.shots.append((parts[0], cap, crop))
            elif key == "코드":
                cur.code = [p.strip() for p in strip_md(rest).split(" | ")]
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
    return slides


def split_label(text: str, maxlen: int = 18):
    """'제목: 설명' -> ('제목', '설명') when the first part is short. On screen the two parts are
    drawn as a heading and a line under it; the colon itself is never printed."""
    m = re.match(r"^([^:\[\]]{1,%d}):\s*(.*)$" % maxlen, text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return None, text


def split_big(text: str):
    """'**값** 나머지' -> ('값', '나머지')."""
    m = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return None, text


# ---------------------------------------------------------------- measuring
FONT_FILES = {
    "Pretendard": "Pretendard-Regular", "Pretendard Medium": "Pretendard-Medium",
    "Pretendard SemiBold": "Pretendard-SemiBold", "Pretendard Bold": "Pretendard-Bold",
    "Geist Mono": "GeistMono-Regular", "Geist Mono Medium": "GeistMono-Medium",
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
                hits = [h for h in glob.glob(os.path.join(d, "**", stem + ".*"), recursive=True)
                        if h.lower().endswith((".otf", ".ttf"))]
                if hits:
                    font = ImageFont.truetype(hits[0], 100)
                    break
    except Exception:
        font = None
    _font_cache[face] = font
    return font


def text_width(text: str, face: str, size: float) -> float:
    font = _find_font(face)
    if font is not None:
        return font.getlength(text) / 100.0 * size / 72.0
    em = sum(0.92 if "\uac00" <= c <= "\ud7a3" else 0.26 if c == " " else 0.58 for c in text)
    return em * size / 72.0


SLACK = 0.92


def wrap_count(segments, width: float) -> int:
    width *= SLACK
    words = []
    glue = False
    for text, face, size in segments:
        for p in re.split(r"( +)", text):
            if not p:
                continue
            if p.startswith(" "):
                if words:
                    words[-1][1] += text_width(p, face, size)
                glue = False
                continue
            ww = text_width(p, face, size)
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
        while ww > width:
            lines += 1
            ww -= width
        x += ww + sp
    return lines


@dataclass
class St:
    size: float
    weight: str = "Regular"     # Regular | Medium | SemiBold | Bold
    color: str = TEXT
    mono: bool = False

    def face(self):
        if self.mono:
            return "Geist Mono" + (" Medium" if self.weight != "Regular" else "")
        return "Pretendard" + ("" if self.weight == "Regular" else " " + self.weight)

    def ea(self):
        return self.face()

    def family(self):
        """Typeface name written to the file. Pretendard Bold is the Bold member of the
        'Pretendard' family (no 'Pretendard Bold' family exists), so it is written as
        'Pretendard' with b=1; otherwise LibreOffice and PowerPoint substitute another font."""
        return "Pretendard" if (self.weight == "Bold" and not self.mono) else self.face()

    def bold(self):
        return "1" if (self.weight == "Bold" and not self.mono) else "0"

    def w(self, **kw):
        d = dict(self.__dict__)
        d.update(kw)
        return St(**d)


@dataclass
class Para:
    runs: list
    lnspc: float = 1.3
    before: float = 0.0
    align: str = "l"


def para_height(p: Para, width: float) -> float:
    segs = [(t, st.face(), st.size) for t, st in p.runs]
    size = max((st.size for _, st in p.runs), default=10)
    return wrap_count(segs, width) * size * 1.2 * p.lnspc / 72.0 + p.before / 72.0


def paras_height(paras, width):
    return sum(para_height(p, width) for p in paras)


HEX_RE = re.compile(r"0x[0-9A-Fa-f]+(?:[.…]+[0-9A-Fa-f]+)?")


def runs(text: str, base: St, bold=None, accents=(), accent_color=ACCENT):
    """Inline markdown -> runs. **x** = SemiBold, `x` and hex ids = mono (Pretendard draws the
    'x' of '0x..' as a multiplication sign), accent substrings get the accent colour."""
    out = []
    pos = 0
    for m in re.finditer(r"\*\*(.+?)\*\*|`([^`]+)`|(" + HEX_RE.pattern + ")", text):
        if m.start() > pos:
            out.append((text[pos:m.start()], base))
        if m.group(1) is not None:
            out.append((m.group(1), bold or base.w(weight="SemiBold")))
        else:
            out.append((m.group(2) or m.group(3), base.w(mono=True, size=round(base.size * 0.92, 1))))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], base))
    for a in accents:
        nxt = []
        for t, st in out:
            if st.color == accent_color or a not in t:
                nxt.append((t, st))
                continue
            i = t.index(a)
            nxt += [(t[:i], st), (a, st.w(color=accent_color)), (t[i + len(a):], st)]
        out = nxt
    return [(t, s) for t, s in out if t]


def P(text, st, accents=(), align="l", lnspc=1.3, before=0.0):
    return Para(runs(text, st, accents=accents), lnspc=lnspc, before=before, align=align)


# ---------------------------------------------------------------- drawing
def _drop_style(shape):
    st = shape._element.find(qn("p:style"))
    if st is not None:
        shape._element.remove(st)


def build_paragraph(parent, para: Para):
    p = etree.SubElement(parent, qn("a:p"))
    pPr = etree.SubElement(p, qn("a:pPr"), algn=para.align, eaLnBrk="0", latinLnBrk="0")
    ln = etree.SubElement(pPr, qn("a:lnSpc"))
    etree.SubElement(ln, qn("a:spcPct"), val=str(int(para.lnspc * 100000)))
    if para.before:
        sb = etree.SubElement(pPr, qn("a:spcBef"))
        etree.SubElement(sb, qn("a:spcPts"), val=str(int(para.before * 100)))
    etree.SubElement(pPr, qn("a:buNone"))
    for text, st in para.runs:
        r = etree.SubElement(p, qn("a:r"))
        rPr = etree.SubElement(r, qn("a:rPr"), lang="ko-KR", altLang="en-US",
                               sz=str(int(round(st.size * 100))), b=st.bold(), i="0")
        fill = etree.SubElement(rPr, qn("a:solidFill"))
        etree.SubElement(fill, qn("a:srgbClr"), val=st.color)
        etree.SubElement(rPr, qn("a:latin"), typeface=st.family())
        etree.SubElement(rPr, qn("a:ea"), typeface=st.family())
        etree.SubElement(rPr, qn("a:cs"), typeface=st.family())
        etree.SubElement(r, qn("a:t")).text = text
    size = para.runs[0][1].size if para.runs else 10
    etree.SubElement(p, qn("a:endParaRPr"), lang="ko-KR", sz=str(int(round(size * 100))))


def add_text(slide, x, y, w, h, paras, anchor="t", name=None):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(max(h, 0.05)))
    if name:
        tb.name = name
    body = tb.text_frame._txBody
    bodyPr = body.find(qn("a:bodyPr"))
    for k in list(bodyPr.attrib):
        del bodyPr.attrib[k]
    for ch in list(bodyPr):
        bodyPr.remove(ch)
    bodyPr.set("wrap", "square")
    for k in ("lIns", "rIns", "tIns", "bIns"):
        bodyPr.set(k, "0")
    bodyPr.set("anchor", anchor)
    etree.SubElement(bodyPr, qn("a:noAutofit"))
    for p in body.findall(qn("a:p")):
        body.remove(p)
    for para in paras:
        build_paragraph(body, para)
    return tb


def add_box(slide, x, y, w, h, fill=CARD, line=None, radius=0.08, oval=False):
    kind = MSO_SHAPE.OVAL if oval else (MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE)
    shp = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    _drop_style(shp)
    if radius and not oval:
        shp.adjustments[0] = min(0.5, radius / min(w, h))
    if fill:
        shp.fill.solid()
        shp.fill.fore_color.rgb = RGBColor.from_string(fill)
    else:
        shp.fill.background()
    if line:
        shp.line.color.rgb = RGBColor.from_string(line)
        shp.line.width = Pt(0.75)
    else:
        shp.line.fill.background()
    shp.shadow.inherit = False
    return shp


def add_rule(slide, x, y, w, color=LINE, vertical=False, width_pt=0.75):
    x2, y2 = (x, y + w) if vertical else (x + w, y)
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y), Inches(x2), Inches(y2))
    _drop_style(ln)
    ln.line.color.rgb = RGBColor.from_string(color)
    ln.line.width = Pt(width_pt)
    return ln


def set_bg(slide):
    cSld = slide._element.find(qn("p:cSld"))
    old = cSld.find(qn("p:bg"))
    if old is not None:
        cSld.remove(old)
    bg = etree.Element(qn("p:bg"))
    bgPr = etree.SubElement(bg, qn("p:bgPr"))
    grad = etree.SubElement(bgPr, qn("a:gradFill"), rotWithShape="1")
    lst = etree.SubElement(grad, qn("a:gsLst"))
    for pos, col in ((0, BG_TOP), (100000, BG_BOT)):
        gs = etree.SubElement(lst, qn("a:gs"), pos=str(pos))
        etree.SubElement(gs, qn("a:srgbClr"), val=col)
    etree.SubElement(grad, qn("a:lin"), ang=str(60 * 60000), scaled="0")
    etree.SubElement(bgPr, qn("a:effectLst"))
    cSld.insert(0, bg)


class Ctx:
    def __init__(self, sc: SlideCopy, log: list):
        self.sc, self.log = sc, log
        self.tmp = tempfile.mkdtemp(prefix="deck-")

    def fit(self, slide, x, y, w, h, make, sizes, what, anchor="t", name=None):
        """make(size) -> [Para]; picks the largest size that fits, logs overflow."""
        paras, need = None, 0.0
        for s in sizes:
            paras = make(s)
            need = paras_height(paras, w)
            if need <= h + 1e-6:
                return add_text(slide, x, y, w, h, paras, anchor, name), need
        self.log.append(f"{what}: 상자보다 깁니다(넘칩니다) {need:.2f}in > {h:.2f}in")
        return add_text(slide, x, y, w, max(h, need), paras, anchor, name), need


def head(slide, ctx, x, y, w, align="l", size=32, max_h=1.3):
    """Title (accent words) and subtitle. Returns y after the block."""
    sc = ctx.sc
    _, need = ctx.fit(slide, x, y, w, max_h,
                      lambda s: [P(sc.title, St(s, "Bold"), sc.accent, align, lnspc=1.12)],
                      (size, size - 2, size - 4), "제목", name="Title")
    y += min(need, max_h) + 0.22
    if sc.subtitle:
        _, need = ctx.fit(slide, x, y, w, 0.75,
                          lambda s: [P(sc.subtitle, St(s, color=MUTED), align=align)],
                          (17, 16, 15), "부제")
        y += min(need, 0.75) + 0.1
    return y


def footnote(slide, ctx, align="l", y=6.62, x=L, w=CW):
    if not ctx.sc.small:
        return
    text = " ".join(ctx.sc.small)
    ctx.fit(slide, x, y, w, 0.55, lambda s: [P(text, St(s, color=FAINT), align=align, lnspc=1.25)],
            (11, 10.5, 10), "작은 글씨")


def page_no(slide, n):
    add_text(slide, R - 1.0, 7.0, 1.0, 0.25, [Para([(str(n), St(10, color=FAINT))], align="r")])


# ---------------------------------------------------------------- pictures
def prep_image(ctx, path, crop, box_w, box_h):
    """Crop (fractions) then fit inside the box keeping aspect; returns (file, w, h)."""
    im = Image.open(os.path.join(REPO, path)).convert("RGB")
    if crop:
        x0, y0, x1, y1 = crop
        im = im.crop((int(x0 * im.width), int(y0 * im.height), int(x1 * im.width), int(y1 * im.height)))
    ar = im.height / im.width
    w, h = box_w, box_w * ar
    if h > box_h:
        h, w = box_h, box_h / ar
    out = os.path.join(ctx.tmp, f"img-{abs(hash((path, crop)))}.png")
    im.save(out)
    return out, w, h


def add_shot(slide, ctx, shot, x, y, box_w, box_h, align="c"):
    """Screenshot with a hairline border and its source caption under it."""
    path, cap, crop = shot
    if not os.path.exists(os.path.join(REPO, path)):
        ctx.log.append(f"캡처 파일을 찾지 못했습니다: {path}")
        return
    cap_h = 0.34 if cap else 0.0
    f, w, h = prep_image(ctx, path, crop, box_w, box_h - cap_h)
    px = x + (box_w - w) / 2 if align == "c" else (x + box_w - w if align == "r" else x)
    py = y + (box_h - cap_h - h) / 2
    pic = slide.shapes.add_picture(f, Inches(px), Inches(py), Inches(w), Inches(h))
    pic.name = "Shot"
    pic.line.color.rgb = RGBColor.from_string(LINE)
    pic.line.width = Pt(0.75)
    if cap:
        add_text(slide, px, py + h + 0.1, w, 0.25, [Para(runs(cap, St(10.5, color=FAINT)))])


_QR_DIR = None


def add_qr(slide, url, x, y, size, name=None):
    """Real QR code as a picture; descr = URL."""
    global _QR_DIR
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M
    if _QR_DIR is None:
        _QR_DIR = tempfile.mkdtemp(prefix="deck-qr-")
    q = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=12, border=2)
    q.add_data(url)
    q.make(fit=True)
    path = os.path.join(_QR_DIR, f"qr-{abs(hash(url))}.png")
    q.make_image(fill_color="#" + BG_BOT, back_color="white").save(path)
    pic = slide.shapes.add_picture(path, Inches(x), Inches(y), Inches(size), Inches(size))
    pic.name = name or "QR"
    pic._element.nvPicPr.cNvPr.set("descr", url)
    return pic


def read_code(spec):
    """'contracts/src/X.sol:24-26' -> (label, [lines])."""
    path, _, rng = spec.rpartition(":")
    a, _, b = rng.partition("-")
    a, b = int(a), int(b or a)
    lines = open(os.path.join(REPO, path), encoding="utf-8").read().splitlines()[a - 1:b]
    ind = min((len(ln) - len(ln.lstrip()) for ln in lines if ln.strip()), default=0)
    return f"{os.path.basename(path)} {rng}행", [ln[ind:] for ln in lines]


def wrap_code(line, width_chars):
    out = []
    while len(line) > width_chars:
        cut = line.rfind(" ", 0, width_chars)
        if cut < 8:
            cut = width_chars
        out.append(line[:cut])
        line = "    " + line[cut:].lstrip()
    out.append(line)
    return out


def code_panel(slide, ctx, x, y, w, max_h):
    size = 11
    inner = w - 0.5
    cpl = int(inner * 72 / (size * 0.6))
    paras = []
    for i, spec in enumerate(ctx.sc.code):
        label, lines = read_code(spec)
        paras.append(Para([(label, St(size, color=FAINT))], lnspc=1.25, before=12 if i else 0))
        for ln in lines:
            for piece in wrap_code(ln, cpl):
                paras.append(Para([(piece, St(size, color=TEXT, mono=True))], lnspc=1.22))
    need = paras_height(paras, inner)
    h = min(max_h, need + 0.5)
    yy = y + (max_h - h) / 2
    add_box(slide, x, yy, w, h, fill=CARD, line=LINE)
    add_text(slide, x + 0.25, yy + 0.25, inner, h - 0.5, paras)
    if need > max_h - 0.5:
        ctx.log.append("코드 상자: 넘칩니다")


# ---------------------------------------------------------------- items
def item_list(slide, ctx, x, y, w, max_h, items, ordered):
    """Heading + line under it for each item. A number only when the order is real."""
    num_w = 0.55 if ordered else 0.0
    tw = w - num_w
    gap = 0.34
    for size in (19, 18, 17, 16):
        blocks = []
        for lab, desc in items:
            t = [P(lab, St(size, "SemiBold"))] if lab else []
            d = [P(desc, St(size - 3, color=MUTED), lnspc=1.32)] if desc else []
            blocks.append((t, d, paras_height(t, tw), paras_height(d, tw)))
        need = sum(th + dh + 0.07 for _, _, th, dh in blocks) + gap * (len(items) - 1)
        if need <= max_h:
            break
    if need > max_h:
        ctx.log.append(f"목록: 넘칩니다 {need:.2f}in > {max_h:.2f}in")
    yy = y
    for i, (t, d, th, dh) in enumerate(blocks):
        if ordered:
            add_text(slide, x, yy, num_w, th, [Para([(str(i + 1), St(size, "SemiBold", ACCENT))])])
        if t:
            add_text(slide, x + num_w, yy, tw, th, t)
        if d:
            add_text(slide, x + num_w, yy + th + 0.07, tw, dh, d)
        yy += th + dh + 0.07 + gap


def items_of(sc, maxlen=18):
    out = []
    for b in sc.bullets:
        lab, desc = split_label(strip_md(b.text), maxlen)
        if lab is None:
            lab, desc = strip_md(b.text), ""
        kids = [strip_md(c.text) for c in b.children]
        if kids:
            desc = " ".join([desc] + kids).strip() if desc else " ".join(kids)
        out.append((lab, desc))
    return out


# ---------------------------------------------------------------- layouts
def lay_cover(slide, ctx, closing=False):
    sc = ctx.sc
    tw = 6.1 if sc.shots else CW
    add_text(slide, L, 0.95, tw, 0.4, [Para([("HSK OptimalMarket", St(18, "SemiBold"))])])
    acc = sc.accent[0] if sc.accent else ""
    if acc and acc in sc.title:
        line1, line2 = sc.title.split(acc)[0].strip(), acc
    else:
        line1, line2 = sc.title, ""
    paras = [Para([(line1, St(46, "Bold"))], lnspc=1.08)]
    if line2:
        paras.append(Para([(line2, St(46, "Bold", ACCENT))], lnspc=1.08))
    y = 2.3 if not closing else 1.8
    need = paras_height(paras, tw)
    add_text(slide, L, y, tw, need, paras, name="Title")
    y += need + 0.4
    if closing:
        add_text(slide, L, 5.6, 6, 0.4, [P(strip_md(sc.bullets[0].text), St(19, "SemiBold"))])
        qrs = re.findall(r"`(https?://[^`]+)`", " ".join(b.text for b in sc.bullets))
        labels = ["저장소", "메인넷 컨트랙트"]
        size = 1.2
        for i, url in enumerate(qrs):
            qx = R - (len(qrs) - i) * (size + 0.55) + 0.55
            add_qr(slide, url, qx, 4.85, size, name="QR")
            add_text(slide, qx, 4.85 + size + 0.12, size + 0.5, 0.3,
                     [Para([(labels[i] if i < len(labels) else "", St(12, "Medium", MUTED))])])
    else:
        paras = [P(strip_md(b.text), St(18, color=MUTED), lnspc=1.4, before=2) for b in sc.bullets]
        ctx.fit(slide, L, y, tw, 1.8, lambda s: paras, (18,), "부제")
    if sc.shots:
        add_shot(slide, ctx, sc.shots[0], 7.2, 1.2, R - 7.2, 5.0)
    footnote(slide, ctx, y=6.75, w=tw if not closing else 6)


def lay_split(slide, ctx):
    sc = ctx.sc
    tw = 6.0
    y = head(slide, ctx, L, 1.0, tw)
    items = items_of(sc)
    if items:
        item_list(slide, ctx, L, y + 0.3, tw, 6.4 - (y + 0.3), items, sc.ordered)
    rx, rw = 7.3, R - 7.3
    if sc.code:
        code_panel(slide, ctx, rx, 0.9, rw, 5.6)
    elif len(sc.shots) >= 2:
        add_shot(slide, ctx, sc.shots[0], rx, 0.6, rw, 3.05)
        add_shot(slide, ctx, sc.shots[1], rx, 3.8, rw, 3.05)
    elif sc.shots:
        add_shot(slide, ctx, sc.shots[0], rx, 0.85, rw, 5.75)
    footnote(slide, ctx, w=tw)


def centered_head(slide, ctx):
    return head(slide, ctx, L + 0.4, 0.8, CW - 0.8, align="c", max_h=1.25)


def lay_stats(slide, ctx):
    sc = ctx.sc
    y = centered_head(slide, ctx) + 0.35
    cards = [split_big(b.text) for b in sc.bullets]
    n = len(cards)
    gap = 0.28
    cw = (CW - gap * (n - 1)) / n
    ch = 2.65
    big = 50 if n <= 3 else 40
    for i, (val, rest) in enumerate(cards):
        x = L + i * (cw + gap)
        add_box(slide, x, y, cw, ch)
        lab, desc = split_label(rest, 40)
        if lab is None:
            lab, desc = rest, ""
        ctx.fit(slide, x + 0.32, y + 0.28, cw - 0.64, 0.9,
                lambda s: [Para([(val or "", St(s, "Bold"))], lnspc=1.0)], (big, big - 6, big - 12, big - 18),
                f"카드 {i + 1} 숫자")
        ctx.fit(slide, x + 0.32, y + 1.25, cw - 0.64, 0.62,
                lambda s: [P(lab, St(s, "SemiBold"), lnspc=1.2)], (16, 15, 14), f"카드 {i + 1} 이름")
        if desc:
            ctx.fit(slide, x + 0.32, y + 1.88, cw - 0.64, 0.6,
                    lambda s: [P(desc, St(s, color=MUTED), lnspc=1.25)], (13.5, 13, 12.5), f"카드 {i + 1} 설명")
    footnote(slide, ctx, align="c", y=y + ch + 0.4, x=L + 0.4, w=CW - 0.8)


def lay_cards(slide, ctx):
    sc = ctx.sc
    y = centered_head(slide, ctx) + 0.35
    n = len(sc.bullets)
    gap = 0.28
    cw = (CW - gap * (n - 1)) / n
    ch = 2.7
    for i, b in enumerate(sc.bullets):
        x = L + i * (cw + gap)
        add_box(slide, x, y, cw, ch)
        lab, desc = split_label(strip_md(b.text), 24)
        if lab is None:
            lab, desc = strip_md(b.text), ""
        ctx.fit(slide, x + 0.32, y + 0.3, cw - 0.64, 0.95,
                lambda s: [P(lab, St(s, "SemiBold"), lnspc=1.2)], (19, 18, 17), f"카드 {i + 1} 제목")
        txt = " ".join([desc] + [strip_md(c.text) for c in b.children]).strip()
        if txt:
            ctx.fit(slide, x + 0.32, y + 1.3, cw - 0.64, ch - 1.5,
                    lambda s: [P(txt, St(s, color=MUTED), lnspc=1.32)], (14, 13.5, 13), f"카드 {i + 1} 설명")
    footnote(slide, ctx, align="c", y=y + ch + 0.4, x=L + 0.4, w=CW - 0.8)


CARD_RE = re.compile(r"^(체결|거부):\s*(.*)$")


def lay_evidence(slide, ctx):
    """Three cards (settled / refused / refused) with QR codes, one strip line, the small print."""
    sc = ctx.sc
    y = centered_head(slide, ctx) + 0.3
    cards = [b for b in sc.bullets if CARD_RE.match(b.text)]
    strip = [b for b in sc.bullets if not CARD_RE.match(b.text)]
    gap = 0.28
    cw = (CW - gap * 2) / 3
    ch = 3.25
    for i, b in enumerate(cards):
        kind, rest = CARD_RE.match(b.text).groups()
        big, desc = split_big(rest)
        x = L + i * (cw + gap)
        add_box(slide, x, y, cw, ch)
        add_text(slide, x + 0.3, y + 0.26, cw - 0.6, 0.3,
                 [Para([(kind, St(14, "SemiBold", OK if kind == "체결" else REFUSE))])])
        ctx.fit(slide, x + 0.3, y + 0.62, cw - 0.6, 0.6,
                lambda s: [Para([(big or "", St(s, "Bold"))], lnspc=1.0)], (28, 25, 22), f"카드 {i + 1} 값")
        ctx.fit(slide, x + 0.3, y + 1.3, cw - 0.6, 0.9,
                lambda s: [P(desc, St(s, color=MUTED), lnspc=1.3)], (14, 13.5, 13), f"카드 {i + 1} 설명")
        meta = [strip_md(c.text) for c in b.children if not strip_md(c.text).startswith("QR")]
        urls = [re.search(r"https?://\S+", strip_md(c.text)).group(0) for c in b.children
                if strip_md(c.text).startswith("QR")]
        qs = 0.8
        ctx.fit(slide, x + 0.3, y + ch - 0.25 - qs, cw - 0.75 - qs, qs,
                lambda s: [P(m, St(s, color=FAINT), lnspc=1.3) for m in meta], (11, 10.5, 10),
                f"카드 {i + 1} tx", anchor="b")
        for u in urls:
            add_qr(slide, u, x + cw - 0.3 - qs, y + ch - 0.25 - qs, qs, name="QR")
    yy = y + ch + 0.3
    for b in strip:
        add_text(slide, L, yy, CW, 0.32, [P(strip_md(b.text), St(14, "Medium", MUTED), align="c")])
        yy += 0.45
    footnote(slide, ctx, align="c", y=yy + 0.02, x=L + 0.3, w=CW - 0.6)


def lay_detail(slide, ctx):
    """One tx: capture on the left, rows and the code word on the right."""
    sc = ctx.sc
    lw = 6.2
    if sc.shots:
        add_shot(slide, ctx, sc.shots[0], L, 0.85, lw, 5.8, align="l")
    x = L + lw + 0.5
    w = R - x
    y = head(slide, ctx, x, 1.0, w, size=28, max_h=1.2)
    if sc.codeword:
        add_text(slide, x, y + 0.05, w, 0.5,
                 [Para([(sc.codeword, St(22, "Medium", REFUSE if sc.tier and "거부" in sc.section else OK,
                                          mono=True))])])
        y += 0.7
    rows = []
    for b in sc.bullets:
        lab, val = split_label(strip_md(b.text), 14)
        rows.append((lab or "", val))
    pad, lab_w = 0.24, 1.45
    vw = w - 2 * pad - lab_w
    meas = [max(paras_height([P(v, St(14))], vw), 0.3) for _, v in rows]
    rh = sum(meas) + 0.2 * (len(rows) - 1) + 2 * pad
    add_box(slide, x, y + 0.1, w, rh)
    yy = y + 0.1 + pad
    for (lab, val), mh in zip(rows, meas):
        add_text(slide, x + pad, yy + 0.02, lab_w, mh, [Para([(lab, St(12.5, color=MUTED))])])
        add_text(slide, x + pad + lab_w, yy, vw, mh, [P(val, St(14))])
        yy += mh + 0.2
    if y + 0.1 + rh > 6.5:
        ctx.log.append("표: 넘칩니다")
    footnote(slide, ctx, x=x, w=w, y=max(y + rh + 0.4, 6.0))


def lay_flow(slide, ctx):
    """Boxes left to right joined by lines; bullets '이름: 하는 일'."""
    sc = ctx.sc
    y = centered_head(slide, ctx) + 0.5
    n = len(sc.bullets)
    gap = 0.45
    bw = (CW - gap * (n - 1)) / n
    bh = 2.7
    for i, b in enumerate(sc.bullets):
        x = L + i * (bw + gap)
        add_box(slide, x, y, bw, bh)
        lab, desc = split_label(strip_md(b.text), 20)
        add_text(slide, x + 0.24, y + 0.24, bw - 0.48, 0.35, [Para([(str(i + 1), St(14, "SemiBold", ACCENT))])])
        add_text(slide, x + 0.24, y + 0.58, bw - 0.48, 0.4, [P(lab or "", St(17, "SemiBold"))])
        ctx.fit(slide, x + 0.24, y + 1.05, bw - 0.48, bh - 1.2,
                lambda s: [P(desc, St(s, color=MUTED), lnspc=1.3)], (13.5, 13, 12.5), f"상자 {i + 1}")
        if i < n - 1:
            add_rule(slide, x + bw + 0.06, y + bh / 2, gap - 0.12, color=FAINT, width_pt=1.0)
    footnote(slide, ctx, align="c", y=y + bh + 0.45, x=L + 0.4, w=CW - 0.8)


def lay_timeline(slide, ctx):
    sc = ctx.sc
    y = centered_head(slide, ctx) + 0.45
    x0 = L + 1.0
    lab_w = 2.1
    tx = x0 + lab_w + 0.65
    tw = R - tx - 0.5
    items = []
    for b in sc.bullets:
        lab, title = split_label(strip_md(b.text), 16)
        items.append((lab or "", title, [strip_md(c.text) for c in b.children]))
    gap = 0.42
    hs = []
    for _, title, kids in items:
        h = paras_height([P(title, St(19, "SemiBold"))], tw)
        if kids:
            h += 0.08 + paras_height([P(" ".join(kids), St(14.5, color=MUTED))], tw)
        hs.append(h)
    total = sum(hs) + gap * (len(items) - 1)
    add_rule(slide, x0 + lab_w + 0.3, y + 0.15, max(total - 0.35, 0.1), color=LINE, vertical=True)
    yy = y
    for i, ((lab, title, kids), h) in enumerate(zip(items, hs)):
        col = ACCENT if i == len(items) - 1 else MUTED
        add_text(slide, x0, yy + 0.04, lab_w, 0.32, [Para([(lab, St(14, "Medium", col))], align="r")])
        add_box(slide, x0 + lab_w + 0.23, yy + 0.1, 0.14, 0.14, fill=col, oval=True)
        th = paras_height([P(title, St(19, "SemiBold"))], tw)
        add_text(slide, tx, yy, tw, th, [P(title, St(19, "SemiBold"))])
        if kids:
            add_text(slide, tx, yy + th + 0.08, tw, h - th, [P(" ".join(kids), St(14.5, color=MUTED))])
        yy += h + gap
    if yy > 6.7:
        ctx.log.append("시간선: 넘칩니다")
    footnote(slide, ctx, align="c", x=L + 0.4, w=CW - 0.8)


def lay_qa(slide, ctx):
    sc = ctx.sc
    tw = 6.2 if sc.shots else CW - 1.2
    y = head(slide, ctx, L, 0.85, tw, size=28, max_h=1.2) + 0.25
    rows = []
    for b in sc.bullets:
        lab, desc = split_label(strip_md(b.text), 12)
        rows.append((lab or "", desc))
    lab_w = 1.85
    avail = 6.5 - y
    for size in (16, 15, 14.5, 14):
        hs = [paras_height([P(d, St(size))], tw - lab_w) for _, d in rows]
        total = sum(hs) + 0.4 * len(rows)
        if total <= avail:
            break
    if total > avail:
        ctx.log.append(f"답 목록: 넘칩니다 {total:.2f}in > {avail:.2f}in")
    yy = y
    for (lab, d), h in zip(rows, hs):
        add_rule(slide, L, yy, tw)
        yy += 0.19
        add_text(slide, L, yy, lab_w - 0.2, 0.32, [Para([(lab, St(size - 1, "SemiBold", ACCENT))])])
        add_text(slide, L + lab_w, yy, tw - lab_w, h, [P(d, St(size))])
        yy += h + 0.21
    if sc.shots:
        rx, rw = 7.45, R - 7.45
        if len(sc.shots) >= 2:
            add_shot(slide, ctx, sc.shots[0], rx, 0.6, rw, 3.05)
            add_shot(slide, ctx, sc.shots[1], rx, 3.8, rw, 3.05)
        else:
            add_shot(slide, ctx, sc.shots[0], rx, 0.85, rw, 5.75)
    footnote(slide, ctx, w=tw)


def lay_figure(slide, ctx, figs):
    sc = ctx.sc
    y = head(slide, ctx, L, 0.85, CW, size=28, max_h=1.0)
    num = sc.figure
    hits = sorted(glob.glob(os.path.join(figs, f"{num}-*.png"))) if num else []
    if not hits:
        ctx.log.append(f"그림 {num} 파일을 찾지 못했습니다")
        return
    rel = os.path.relpath(hits[0], REPO)
    bw, bh = CW, 6.85 - y
    f, w, h = prep_image(ctx, rel, None, bw - 0.5, bh - 0.5)
    add_box(slide, L + (bw - w) / 2 - 0.25, y, w + 0.5, h + 0.5, fill="FFFFFF")
    slide.shapes.add_picture(f, Inches(L + (bw - w) / 2), Inches(y + 0.25), Inches(w), Inches(h)).name = f"그림 {num}"


LAYOUTS = {"split": lay_split, "stats": lay_stats, "cards": lay_cards, "evidence": lay_evidence,
           "detail": lay_detail, "flow": lay_flow, "timeline": lay_timeline, "qa": lay_qa}


# ---------------------------------------------------------------- notes / build
def build_notes(sc: SlideCopy, log: list):
    out = []
    if sc.backup:
        out += [f"백업 {sc.backup}. 본문 {sc.main_ref}번에서 먼저 답하고, 더 물으면 띄웁니다.", ""]
    out.append("답할 문장" if sc.backup else "말할 문장")
    out += sc.speech or ["(없음)"]
    if sc.tier:
        out += ["", f"구분: {sc.tier}"]
    if sc.figure_line:
        out += ["", "그림: " + sc.figure_line.strip()]
    if sc.evidence:
        out += ["", "근거"] + sc.evidence
    if log:
        out += ["", "빌드 로그 (build_deck.py)"] + ["- " + s for s in log]
    return "\n".join(out)


def build(copy_path, figs, out):
    if not os.path.exists(copy_path):
        raise SystemExit(f"파일이 없습니다: {copy_path}")
    slides = parse_copy(copy_path)
    mains = [s for s in slides if not s.backup]
    backups = sorted((s for s in slides if s.backup), key=lambda s: s.backup)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    blank = prs.slide_layouts[6]
    report = []
    for i, sc in enumerate(mains + backups):
        slide = prs.slides.add_slide(blank)
        set_bg(slide)
        log: list = []
        ctx = Ctx(sc, log)
        lay = sc.layout or ("qa" if sc.backup else "split")
        if lay == "cover":
            lay_cover(slide, ctx)
        elif lay == "closing":
            lay_cover(slide, ctx, closing=True)
        elif lay == "figure":
            lay_figure(slide, ctx, figs)
        elif lay in LAYOUTS:
            LAYOUTS[lay](slide, ctx)
        else:
            log.append(f"배치 '{lay}'를 찾지 못했습니다")
        if lay not in ("cover", "closing"):
            page_no(slide, i + 1)
        slide.notes_slide.notes_text_frame.text = build_notes(sc, log)
        report.append((sc, lay, log))
    cp = prs.core_properties
    cp.title = "HSK OptimalMarket 데모데이 발표"
    cp.subject = "Demo day pitch deck (generated by scripts/demo/build_deck.py)"
    cp.author = "HSK OptimalMarket"
    cp.last_modified_by = "build_deck.py"
    cp.comments = "Fonts: Pretendard, Geist Mono (OFL)."
    os.makedirs(os.path.dirname(out), exist_ok=True)
    prs.save(out)
    core = sum(1 for s in mains if s.tier == "핵심")
    over = sum(1 for _, _, lg in report for ln in lg if "넘칩니다" in ln or "찾지 못했습니다" in ln)
    print(f"슬라이드 {len(report)}장 (본문 {len(mains)}: 핵심 {core}, 선택 {len(mains) - core}; "
          f"백업 {len(backups)}). 넘침·누락 {over}건.")
    print(f"저장: {out}")
    for sc, lay, log in report:
        name = f"백업 {sc.backup}" if sc.backup else f"{sc.num}. {sc.section}"
        print(f"[{name}] {lay}" + (f" · {sc.tier}" if sc.tier else ""))
        for line in log:
            print("      - " + line)


def render_preview(pptx, outdir):
    os.makedirs(outdir, exist_ok=True)
    for f in glob.glob(os.path.join(outdir, "slide-*.png")):
        os.remove(f)
    with tempfile.TemporaryDirectory() as tmp:
        pdf = os.path.join(tmp, "deck.pdf")
        # lo_pdf.py turns off LibreOffice's Asian/Latin auto spacing, which PowerPoint does not do
        subprocess.run(["/usr/bin/python3", os.path.join(os.path.dirname(os.path.abspath(__file__)), "lo_pdf.py"),
                        pptx, pdf], check=True, timeout=300)
        shutil.copy(pdf, os.path.join(outdir, "deck.pdf"))
        subprocess.run(["pdftoppm", "-png", "-r", "110", pdf, os.path.join(outdir, "slide")], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--copy", default=DEFAULT_COPY, help="slide-copy.md")
    ap.add_argument("--figures", default=DEFAULT_FIGS)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--preview", metavar="DIR", help="also render PDF + one PNG per slide into DIR")
    a = ap.parse_args()
    build(a.copy, a.figures, a.out)
    if a.preview:
        render_preview(a.out, a.preview)


if __name__ == "__main__":
    main()
