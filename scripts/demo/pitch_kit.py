"""Drawing kit for the demo-day pitch deck (white theme, editable shapes and native charts).

Used by scripts/demo/build_pitch.py. Text measuring, paragraph building, screenshots and QR
codes come from build_deck.py; this module adds the light palette, arrows, zones, chips,
price lines, icons and charts.
"""
from __future__ import annotations

import os

from lxml import etree
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from build_deck import Para, St, add_text, paras_height, runs, _drop_style  # noqa: F401

# palette (plan: common #0D253C, retail #7565DF, institutional #315E89, verified #168579)
NAVY = "0D253C"
INK = "16283A"        # body text
SUB = "55677A"        # secondary text
FAINT = "8796A6"      # captions, sources
LINE = "D5DDE6"
PANEL = "EEF2F7"        # neutral panel (with a 1px PANEL_LINE border so it survives a projector)
PANEL_LINE = "DCE3EC"
PLUM = "2C2A6E"         # gradient end for dark surfaces (navy -> plum)
WHITE = "FFFFFF"
# One point colour. Purple marks only the core claim: the contract re-reads the HSKSwap quote
# inside the settlement tx and settles only when both sides are better. Everything else is
# navy/slate/grey; green and red stay small (check and cross marks, refusal reasons).
POINT, POINT_T = "5A55E0", "EEEDFC"  # same indigo as docs/demo-day/figures (5d50b37)
SLATE = "34506E"
RETAIL, RETAIL_T = SLATE, "EEF2F7"   # retail and institutional sections share the neutral slate
INST, INST_T = SLATE, "EEF2F7"
OK, OK_T = "168579", "E2F3EF"
BAD, BAD_T = "C2453D", "FBEAE8"
DEX = "8796A6"        # HSKSwap / existing route, neutral grey

W, H = 13.333, 7.5
L, R = 0.7, 12.633
CW = R - L


def S(size, weight="Regular", color=INK, mono=False):
    return St(size, weight, color, mono)


def T(slide, x, y, w, h, text, size=14, weight="Regular", color=INK, align="l", anchor="t",
      lnspc=1.2, accents=(), accent_color=None, name=None):
    """One or more paragraphs ('\n' splits). Inline **bold** and `mono` work."""
    align = {"c": "ctr", "center": "ctr"}.get(align, align)
    paras = []
    for line in str(text).split("\n"):
        st = S(size, weight, color)
        rr = runs(line, st, bold=st.w(weight="Bold"), accents=accents,
                  accent_color=accent_color or RETAIL)
        paras.append(Para(rr or [(" ", st)], lnspc=lnspc, align=align))
    return add_text(slide, x, y, w, h, paras, anchor=anchor, name=name)


def need_h(text, w, size, weight="Regular", lnspc=1.2):
    paras = [Para(runs(t, S(size, weight)) or [(" ", S(size))], lnspc=lnspc) for t in str(text).split("\n")]
    return paras_height(paras, w)


class Log:
    def __init__(self):
        self.items = []

    def fit(self, slide, x, y, w, h, text, sizes, weight="Regular", color=INK, align="l",
            anchor="t", lnspc=1.2, what="text", accents=(), accent_color=None):
        for s in sizes:
            if need_h(text, w, s, weight, lnspc) <= h + 1e-6:
                return T(slide, x, y, w, h, text, s, weight, color, align, anchor, lnspc, accents, accent_color)
        self.items.append(f"{what}: 넘칩니다 ({need_h(text, w, sizes[-1], weight, lnspc):.2f}in > {h:.2f}in)")
        return T(slide, x, y, w, h, text, sizes[-1], weight, color, align, anchor, lnspc, accents, accent_color)


# ------------------------------------------------------------------ shapes
def box(slide, x, y, w, h, fill=PANEL, line=None, radius=0.08, dash=False, lw=1.0, shape=None):
    kind = shape or (MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE)
    shp = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    _drop_style(shp)
    if radius and kind == MSO_SHAPE.ROUNDED_RECTANGLE:
        shp.adjustments[0] = min(0.5, radius / min(w, h))
    if fill:
        shp.fill.solid()
        shp.fill.fore_color.rgb = RGBColor.from_string(fill)
    else:
        shp.fill.background()
    if line is None and fill == PANEL:
        line, lw = PANEL_LINE, 0.75
    if line:
        shp.line.color.rgb = RGBColor.from_string(line)
        shp.line.width = Pt(lw)
        if dash:
            ln = shp.line._get_or_add_ln()
            etree.SubElement(ln, qn("a:prstDash"), val="dash")
    else:
        shp.line.fill.background()
    shp.shadow.inherit = False
    return shp


def card(slide, x, y, w, h, title, body="", color=INK, fill=WHITE, line=LINE, top=None,
         tsize=16, bsize=12.5, dash=False, log=None, align="l"):
    """Box with a bold title and an optional body line. `top` draws a 4pt colour bar."""
    box(slide, x, y, w, h, fill=fill, line=line, dash=dash)
    if top:
        box(slide, x, y, w, 0.06, fill=top, radius=0)
    pad = 0.2
    th = need_h(title, w - 2 * pad, tsize, "Bold")
    T(slide, x + pad, y + 0.2, w - 2 * pad, th, title, tsize, "Bold", color, align=align)
    if body:
        if log:
            log.fit(slide, x + pad, y + 0.28 + th, w - 2 * pad, h - th - 0.4, body, (bsize, bsize - 1, bsize - 2),
                    color=SUB, align=align, what=f"카드 '{title}'")
        else:
            T(slide, x + pad, y + 0.28 + th, w - 2 * pad, h - th - 0.4, body, bsize, color=SUB, align=align)


def line(slide, x1, y1, x2, y2, color=SUB, width=1.5, dash=False, head=None, tail=None):
    """Straight connector. head/tail = 'triangle' | 'oval' | None (tail is the end point)."""
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    _drop_style(c)
    c.line.color.rgb = RGBColor.from_string(color)
    c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()
    if dash:
        etree.SubElement(ln, qn("a:prstDash"), val="dash")
    if head:
        etree.SubElement(ln, qn("a:headEnd"), type=head, w="med", len="med")
    if tail:
        etree.SubElement(ln, qn("a:tailEnd"), type=tail, w="med", len="med")
    return c


def arrow(slide, x1, y1, x2, y2, color=SUB, width=1.75, dash=False, both=False, label=None,
          lsize=11, lcolor=None, lside="above", lw=2.2):
    line(slide, x1, y1, x2, y2, color, width, dash, head="triangle" if both else None, tail="triangle")
    if label:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        h = need_h(label, lw, lsize, "SemiBold")
        if abs(y2 - y1) < 0.01:      # horizontal
            ly = my - h - 0.06 if lside == "above" else my + 0.06
            T(slide, mx - lw / 2, ly, lw, h, label, lsize, "SemiBold", lcolor or color, align="c")
        else:                          # vertical / diagonal: label to the right
            lx = mx + 0.12 if lside != "left" else mx - lw - 0.12
            T(slide, lx, my - h / 2, lw, h, label, lsize, "SemiBold", lcolor or color,
              align="l" if lside != "left" else "r")


def chip(slide, x, y, text, color=SUB, fill=WHITE, size=10.5, h=0.3, align="l"):
    """Small outlined label naming the environment of a number (메인넷, 포크, 테스트넷 133, 가상...)."""
    from build_deck import text_width
    w = text_width(text, "Pretendard SemiBold", size) + 0.28
    if align == "r":
        x -= w
    elif align == "c":
        x -= w / 2
    color = color if color == POINT else SUB   # environment chips are metadata: always quiet
    box(slide, x, y, w, h, fill=fill, line=color, radius=h / 2, lw=0.9)
    T(slide, x, y, w, h, text, size, "SemiBold", color, align="c", anchor="ctr")
    return w


def big(slide, x, y, w, value, label, color=OK, vsize=40, lsize=13, sub=None):
    vh = vsize * 1.25 / 72
    color = color if color == POINT else INK      # big numbers are ink unless they carry the core claim
    T(slide, x, y, w, vh, value, vsize, "Bold", color)
    T(slide, x, y + vh + 0.02, w, 0.5, label, lsize, "SemiBold", INK)
    if sub:
        T(slide, x, y + vh + 0.34, w, 0.5, sub, lsize - 1.5, color=SUB)


def node(slide, cx, cy, r, fill, text="", tcolor=WHITE, size=13):
    box(slide, cx - r, cy - r, 2 * r, 2 * r, fill=fill, shape=MSO_SHAPE.OVAL, radius=0)
    if text:
        T(slide, cx - r, cy - r, 2 * r, 2 * r, text, size, "Bold", tcolor, align="c", anchor="ctr")


def lock(slide, x, y, s=0.42, color=INST):
    """Padlock built from two shapes (editable)."""
    arc = slide.shapes.add_shape(MSO_SHAPE.BLOCK_ARC, Inches(x + s * 0.2), Inches(y), Inches(s * 0.6), Inches(s * 0.62))
    _drop_style(arc)
    arc.adjustments[0] = 180.0
    arc.adjustments[1] = 0.0
    arc.adjustments[2] = 0.18
    arc.fill.solid()
    arc.fill.fore_color.rgb = RGBColor.from_string(color)
    arc.line.fill.background()
    box(slide, x, y + s * 0.36, s, s * 0.64, fill=color, radius=s * 0.1)
    box(slide, x + s * 0.44, y + s * 0.55, s * 0.12, s * 0.22, fill=WHITE, radius=0)


def person(slide, x, y, s=0.5, color=RETAIL):
    """Head + shoulders."""
    box(slide, x + s * 0.3, y, s * 0.4, s * 0.4, fill=color, shape=MSO_SHAPE.OVAL, radius=0)
    sh = slide.shapes.add_shape(MSO_SHAPE.ROUND_2_SAME_RECTANGLE, Inches(x + s * 0.1), Inches(y + s * 0.46),
                                Inches(s * 0.8), Inches(s * 0.5))
    _drop_style(sh)
    sh.adjustments[0] = 0.5
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(color)
    sh.line.fill.background()


def building(slide, x, y, s=0.5, color=INST):
    """Institution: roof + body + columns."""
    tri = slide.shapes.add_shape(MSO_SHAPE.ISOSCELES_TRIANGLE, Inches(x), Inches(y), Inches(s), Inches(s * 0.3))
    _drop_style(tri)
    tri.fill.solid()
    tri.fill.fore_color.rgb = RGBColor.from_string(color)
    tri.line.fill.background()
    for i in range(3):
        box(slide, x + s * (0.12 + i * 0.29), y + s * 0.34, s * 0.18, s * 0.46, fill=color, radius=0)
    box(slide, x, y + s * 0.84, s, s * 0.12, fill=color, radius=0)


def pool(slide, x, y, s=0.5, color=DEX):
    """HSKSwap pool: a droplet-like circle with a wave line."""
    box(slide, x, y, s, s, fill=None, line=color, shape=MSO_SHAPE.OVAL, radius=0, lw=2)
    w = slide.shapes.add_shape(MSO_SHAPE.WAVE, Inches(x + s * 0.2), Inches(y + s * 0.4), Inches(s * 0.6), Inches(s * 0.2))
    _drop_style(w)
    w.fill.solid()
    w.fill.fore_color.rgb = RGBColor.from_string(color)
    w.line.fill.background()


def check(slide, x, y, s=0.3, color=OK):
    """Check mark in a circle, as two connectors."""
    box(slide, x, y, s, s, fill=color, shape=MSO_SHAPE.OVAL, radius=0)
    line(slide, x + s * 0.27, y + s * 0.52, x + s * 0.44, y + s * 0.68, WHITE, 2.0)
    line(slide, x + s * 0.44, y + s * 0.68, x + s * 0.74, y + s * 0.34, WHITE, 2.0)


def cross(slide, x, y, s=0.3, color=BAD):
    box(slide, x, y, s, s, fill=color, shape=MSO_SHAPE.OVAL, radius=0)
    line(slide, x + s * 0.32, y + s * 0.32, x + s * 0.68, y + s * 0.68, WHITE, 2.0)
    line(slide, x + s * 0.68, y + s * 0.32, x + s * 0.32, y + s * 0.68, WHITE, 2.0)


# ------------------------------------------------------------------ price line
def price_line(slide, x, y, w, left, mid, right, lcap, mcap, rcap, color=RETAIL, gain_l=None, gain_r=None,
               gain_color=OK, mid_pos=0.5):
    """Horizontal price axis: left bound, chosen price, right bound; optional gain brackets."""
    box(slide, x, y - 0.05, w, 0.1, fill="DCE6EE", radius=0.05)
    mx = x + w * mid_pos
    box(slide, x, y - 0.05, mx - x, 0.1, fill=gain_color if gain_l else "DCE6EE", radius=0.05)
    box(slide, mx, y - 0.05, x + w - mx, 0.1, fill=gain_color if gain_r else "DCE6EE", radius=0.05)
    for px, c in ((x, SUB), (x + w, SUB)):
        box(slide, px - 0.09, y - 0.09, 0.18, 0.18, fill=WHITE, line=c, shape=MSO_SHAPE.OVAL, radius=0, lw=2)
    box(slide, mx - 0.15, y - 0.15, 0.3, 0.3, fill=color, shape=MSO_SHAPE.OVAL, radius=0)
    T(slide, x - 1.5, y - 0.72, 3.0, 0.3, lcap, 12, "SemiBold", SUB, align="c")
    T(slide, x + w - 1.5, y - 0.72, 3.0, 0.3, rcap, 12, "SemiBold", SUB, align="c")
    T(slide, mx - 1.2, y - 0.72, 2.4, 0.3, mcap, 12, "Bold", color, align="c")
    T(slide, x - 1.0, y + 0.22, 2.0, 0.4, left, 17, "Bold", INK, align="c")
    T(slide, x + w - 1.0, y + 0.22, 2.0, 0.4, right, 17, "Bold", INK, align="c")
    T(slide, mx - 1.4, y + 0.22, 2.8, 0.45, mid, 22, "Bold", color, align="c")
    if gain_l:
        T(slide, x + 0.2, y + 0.72, mx - x - 0.4, 0.5, gain_l, 13, "SemiBold", gain_color, align="c")
    if gain_r:
        T(slide, mx + 0.2, y + 0.72, x + w - mx - 0.4, 0.5, gain_r, 13, "SemiBold", gain_color, align="c")


# ------------------------------------------------------------------ charts
def _font(tf_parent, size, color=SUB, bold=False):
    f = tf_parent.font
    f.size = Pt(size)
    f.color.rgb = RGBColor.from_string(color)
    f.bold = bold
    f.name = "Pretendard"


def bar_chart(slide, x, y, w, h, cats, vals, color=RETAIL, fmt='0.00"%"', horizontal=True, gap=60,
              label_size=14, cat_size=13, colors=None, vmax=None):
    data = CategoryChartData()
    data.categories = cats
    data.add_series("값", vals)
    kind = XL_CHART_TYPE.BAR_CLUSTERED if horizontal else XL_CHART_TYPE.COLUMN_CLUSTERED
    gf = slide.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), data)
    ch = gf.chart
    ch.has_legend = False
    ch.has_title = False
    ch.font.name = "Pretendard"
    plot = ch.plots[0]
    plot.gap_width = gap
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format = fmt
    dl.number_format_is_linked = False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    _font(dl, label_size, INK, True)
    bp = dl._element.find(qn("c:txPr")).find(qn("a:bodyPr"))
    bp.set("wrap", "none")
    ser = plot.series[0]
    ser.format.fill.solid()
    ser.format.fill.fore_color.rgb = RGBColor.from_string(color)
    if colors:
        for i, c in enumerate(colors):
            pt = ser.points[i]
            pt.format.fill.solid()
            pt.format.fill.fore_color.rgb = RGBColor.from_string(c)
    va = ch.value_axis
    va.visible = False
    va.has_major_gridlines = False
    if vmax:
        va.maximum_scale = vmax
    va.minimum_scale = 0
    ca = ch.category_axis
    ca.format.line.color.rgb = RGBColor.from_string(LINE)
    ca.has_major_gridlines = False
    _font(ca.tick_labels, cat_size, INK, True)
    if horizontal:
        ca.reverse_order = True
    return gf


def stacked_bar(slide, x, y, w, h, cat, parts, colors, fmt="#,##0", label_size=13, legend=False):
    """One horizontal 100%-width stacked bar: parts = [(name, value)]."""
    data = CategoryChartData()
    data.categories = [cat]
    for name, v in parts:
        data.add_series(name, [v])
    gf = slide.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED, Inches(x), Inches(y), Inches(w), Inches(h), data)
    ch = gf.chart
    ch.has_title = False
    ch.font.name = "Pretendard"
    ch.has_legend = legend
    if legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        _font(ch.legend, 12, SUB)
    plot = ch.plots[0]
    plot.gap_width = 20
    plot.overlap = 100
    for ser, c in zip(plot.series, colors):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = RGBColor.from_string(c)
        ser.format.line.color.rgb = RGBColor.from_string(WHITE)
        ser.format.line.width = Pt(1.5)
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format = fmt
    dl.number_format_is_linked = False
    dl.position = XL_LABEL_POSITION.CENTER
    _font(dl, label_size, WHITE, True)
    ch.value_axis.visible = False
    ch.value_axis.has_major_gridlines = False
    ch.value_axis.minimum_scale = 0
    ch.value_axis.maximum_scale = sum(v for _, v in parts)
    ch.category_axis.visible = False
    return gf


# ------------------------------------------------------------------ page furniture
# Background. Body slides are solid white; dark slides (cover, closing) and dark bands use one
# navy -> plum gradient so the point colours recur. PITCH_BG="lavender"/"cool" rebuilds the
# rejected options kept in docs/demo-day/deck/bg-options/.
BG_THEMES = {
    "final": {"body": [(0, WHITE)], "dark": [(0, NAVY), (35000, NAVY), (100000, PLUM)]},
    "white": {"body": [(0, WHITE)], "dark": [(0, NAVY)]},
    "lavender": {"body": [(0, "FFFFFF"), (100000, "EFEDFB")], "dark": [(0, NAVY), (100000, PLUM)]},
    "cool": {"body": [(0, "FFFFFF"), (100000, "E9EFF6")], "dark": [(0, NAVY), (100000, "1F3A5C")]},
}
BG_THEME = os.environ.get("PITCH_BG", "final")
SECTION = {"bar": None}   # set per slide by build_pitch: RETAIL, INST or "both" (accent line above the title)


def _fill_xml(parent, stops, angle):
    """solidFill for one stop, else a linear gradFill (DrawingML angle: 0 = left->right, 45 = top-left->bottom-right)."""
    if len(stops) == 1:
        f = etree.SubElement(parent, qn("a:solidFill"))
        etree.SubElement(f, qn("a:srgbClr"), val=stops[0][1])
        return
    g = etree.SubElement(parent, qn("a:gradFill"), rotWithShape="1")
    lst = etree.SubElement(g, qn("a:gsLst"))
    for pos, c in stops:
        gs = etree.SubElement(lst, qn("a:gs"), pos=str(pos))
        etree.SubElement(gs, qn("a:srgbClr"), val=c)
    etree.SubElement(g, qn("a:lin"), ang=str(int(angle * 60000)), scaled="0")


def bg(slide, color=WHITE, angle=45):
    """Slide background. WHITE/NAVY map to the active theme's body/dark stops."""
    theme = BG_THEMES[BG_THEME]
    stops = theme["body"] if color == WHITE else theme["dark"] if color == NAVY else [(0, color)]
    cSld = slide._element.find(qn("p:cSld"))
    old = cSld.find(qn("p:bg"))
    if old is not None:
        cSld.remove(old)
    b = etree.Element(qn("p:bg"))
    pr = etree.SubElement(b, qn("p:bgPr"))
    _fill_xml(pr, stops, angle)
    etree.SubElement(pr, qn("a:effectLst"))
    cSld.insert(0, b)


def gbox(slide, x, y, w, h, stops=((0, NAVY), (100000, PLUM)), angle=0, radius=0.08):
    """Box with a linear gradient fill (default: the dark-surface navy -> plum, left to right)."""
    shp = box(slide, x, y, w, h, fill=NAVY, radius=radius)
    spPr = shp._element.spPr
    old = spPr.find(qn("a:solidFill"))
    idx = list(spPr).index(old)
    spPr.remove(old)
    tmp = etree.Element("tmp")
    _fill_xml(tmp, list(stops), angle)
    spPr.insert(idx, tmp[0])
    return shp


def section_bar(slide, y):
    if not SECTION["bar"]:
        return
    box(slide, L, y, 0.9, 0.055, fill=POINT, radius=0)


def title(slide, log, text, sub=None, accent=(), accent_color=RETAIL, y=0.5, w=CW, dark=False):
    if not dark:
        section_bar(slide, y - 0.2)
    log.fit(slide, L, y, w, 0.62, text, (30, 28, 26), "Bold", WHITE if dark else NAVY, what="제목",
            accents=accent, accent_color=accent_color, lnspc=1.1)
    if sub:
        log.fit(slide, L, y + 0.68, w, 0.4, sub, (16, 15), color="C9D3DE" if dark else SUB, what="부제")


def footer(slide, log, source, n, dark=False):
    # No grey source line on screen: sources and caveats live in the speaker notes and pitch-sources.md.
    if n is not None:
        T(slide, R - 0.6, 7.0, 0.6, 0.25, str(n), 10, color=FAINT, align="r")


def stacked_bars(slide, x, y, w, h, cats, series, colors, fmt='0"%"', label_size=13, cat_size=13,
                 label_colors=None):
    """Horizontal stacked bars, one per category. series = [(name, [values per category])]."""
    data = CategoryChartData()
    data.categories = cats
    for name, vals in series:
        data.add_series(name, vals)
    gf = slide.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED, Inches(x), Inches(y), Inches(w), Inches(h), data)
    ch = gf.chart
    ch.has_title = False
    ch.font.name = "Pretendard"
    ch.has_legend = True
    ch.legend.position = XL_LEGEND_POSITION.TOP
    ch.legend.include_in_layout = False
    _font(ch.legend, 12, SUB)
    plot = ch.plots[0]
    plot.gap_width = 45
    plot.overlap = 100
    for i, (ser, c) in enumerate(zip(plot.series, colors)):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = RGBColor.from_string(c)
        ser.format.line.color.rgb = RGBColor.from_string(WHITE)
        ser.format.line.width = Pt(1.5)
        ser.data_labels.show_value = True
        ser.data_labels.number_format = fmt
        ser.data_labels.number_format_is_linked = False
        ser.data_labels.position = XL_LABEL_POSITION.CENTER
        _font(ser.data_labels, label_size, (label_colors or [WHITE] * 9)[i], True)
    va = ch.value_axis
    va.visible = False
    va.has_major_gridlines = False
    va.minimum_scale = 0
    va.maximum_scale = 100
    ca = ch.category_axis
    ca.reverse_order = True
    ca.format.line.color.rgb = RGBColor.from_string(LINE)
    _font(ca.tick_labels, cat_size, INK, True)
    return gf
