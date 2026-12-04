#!/usr/bin/env python3
"""Build the demo-day pitch deck (15-slide plan, white theme) as an editable .pptx.

    .runtime/venv/bin/python scripts/demo/build_pitch.py [--preview DIR]

Content follows docs/demo-day/deck/pitch-plan.md (the team's plan) after fact-checking
(docs/demo-day/deck/pitch-sources.md lists every number, its source and environment).
Speaker notes come from docs/demo-day/deck/pitch-notes.md ('## <id>' sections).
Every shape, arrow, chart and text box is native PowerPoint and can be edited.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_deck import REPO, Ctx, add_qr, add_shot, read_code, render_preview  # noqa: E402
from pitch_kit import *  # noqa: E402,F401,F403
import pitch_kit as K  # noqa: E402

OUT = os.path.join(REPO, "docs/demo-day/deck/hsk-optimalmarket-pitch.pptx")
NOTES = os.path.join(REPO, "docs/demo-day/deck/pitch-notes.md")
REPO_URL = "https://github.com/THISISMYCOSMOS/hsk-optimal-market"
CONTRACT = "0xeccf705833986F223C1F2B3a58b28205bab37C08"
CONTRACT_URL = f"https://hsk.blockscout.com/address/{CONTRACT}"
TX_SETTLED = "0x908cfb25"  # full hashes are in pitch-sources.md and the slide 7 notes
TX = {
    "settled": "0x908cfb25e08486ff1a763aa0dd5f25e1007cf25834d205ef233d2dbe2f8a03f3",
    "quotechanged": "0x2d26e2572eb1d26e153aef8672ad9d76b477bcd43d07ab587cb116062bcb51e2",
    "notrade": "0x802e81ed8bd781c000f11b82d885a99b47698ac4429dcf8728e23f8b76e087d8",
}
TX_URL = "https://hsk.blockscout.com/tx/"
# runtime code hash of the mainnet contract; matchesBuild=true (reports/dual-market/mainnet-settlement-live-20261204-attempt2.json:9-12)
CODE_HASH = "0x20a7dea070f41dbc84a0c9cabb47261400c14d9625a6a4e3eeebf3aa91dc1c63"
# demo video embedded in the demo slide (h264 1920x1080, 100.1 s, no sound); poster = frame at 0:12
VIDEO = "reports/optimarket-demo-133/OptiMarket-Demo-133.mp4"
VIDEO_POSTER = "docs/media/demo-video-poster.jpg"


class Shot:
    """Screenshot helper bound to a temp dir (reuses build_deck.add_shot)."""

    def __init__(self, log):
        self.ctx = Ctx(None, log.items)

    def __call__(self, slide, path, x, y, w, h, cap="", crop=None, align="c"):
        add_shot(slide, self.ctx, (path, cap, crop), x, y, w, h, align)


# ====================================================================== main slides
FLOW_STEPS = {"개인": ["서명", "매칭", "재확인", "정산"], "기관": ["보관", "위임", "계산", "검사"]}


def flow_crumb(sl, kind, active):
    """Top-right wayfinding: '개인 흐름  서명 · 매칭 · 재확인 · 정산' with the current step(s) in POINT."""
    from build_deck import text_width
    size, y, h = 11.5, 0.16, 0.3
    pieces = [(f"{kind} 흐름", "Bold", INK), ("   ", "Regular", FAINT)]
    for i, st in enumerate(FLOW_STEPS[kind]):
        if i:
            pieces.append((" · ", "Regular", FAINT))
        on = st in active
        pieces.append((st, "Bold" if on else "SemiBold", POINT if on else FAINT))
    ws = [text_width(t, "Pretendard " + ("SemiBold" if wgt == "Regular" else wgt), size) + 0.03 for t, wgt, _ in pieces]
    x = R - sum(ws)
    for (t, wgt, col), w in zip(pieces, ws):
        T(sl, x, y, w + 0.05, h, t, size, wgt, col, anchor="ctr")
        x += w


def step_badge(sl, cx, cy, n, fill=None, tcolor=WHITE):
    node(sl, cx, cy, 0.16, fill or SLATE, str(n), tcolor, 11.5)


def s01_cover(sl, log, shot):
    bg(sl, NAVY)
    T(sl, L, 1.0, 8, 0.4, "HashKey Chain Horizon Hackathon · Track 1 AI Agent Trading", 14, "SemiBold", "AFC0D2")
    T(sl, L, 2.25, 11, 1.1, "HSK OptimalMarket", 60, "Bold", WHITE)
    T(sl, L, 3.55, 11, 1.6, "Different Goals.\nSmarter Execution.", 36, "SemiBold", "C9C2FF", lnspc=1.15)
    T(sl, L, 5.3, 11, 0.5, "개인과 기관의 목적에 맞는 체결 계획을 계산하고, 조건은 HashKey Chain이 검사합니다", 20, "SemiBold", "DCE6F0")
    T(sl, L, 6.55, 8, 0.35, "박성준, 정유진", 14, color="AFC0D2")


def s02_overview(sl, log, shot):
    title(sl, log, "개인은 견적, 기관은 한도가 기준입니다", "같은 체인 위에서, 체결을 판정하는 기준만 다릅니다")
    # top: conversational AI (entry to both engines)
    ay, ah = 1.72, 0.58
    box(sl, L, ay, CW, ah, fill=PANEL)
    T(sl, L, ay, CW, ah, "대화형 AI   ·   시장 조회 · 주문 의도 정리 · 계획 설명", 14.5, "SemiBold", INK, align="c", anchor="ctr")
    colw = (CW - 0.5) / 2
    ly, lh = 2.62, 3.38
    lanes = [
        ("개인 Retail", "거래비용 최적화", "메인넷 체결 1 · 거부 2", OK, person, "자세히 4~7장",
         ["주문 서명: 한도 · 최소 개선", "반대 주문 매칭 · 가격 계산", "컨트랙트가 HSKSwap 견적 재확인",
          "둘 다 나으면 정산, 아니면 견적만"]),
        ("기관 Institutional", "정보 보호 · 금융 목적 최적화", "테스트넷 133 · 모의 원장", INST, building, "자세히 8장",
         ["주문 암호화 보관 (모의 원장)", "한도 위임 서명", "상대 조합 · 한도 사이 가격 (모의 원장)",
          "컨트랙트가 한도 검사 후 정산 (테스트넷 133)"])]
    for i, (name, eng, env, ecol, icon, sign, steps) in enumerate(lanes):
        x = L + i * (colw + 0.5)
        arrow(sl, x + colw / 2, ay + ah + 0.02, x + colw / 2, ly - 0.02, SUB)
        box(sl, x, ly, colw, lh, fill=PANEL)
        icon(sl, x + 0.28, ly + 0.2, 0.5, SLATE)
        T(sl, x + 0.95, ly + 0.14, colw - 1.2, 0.3, name, 12.5, "SemiBold", SLATE)
        chip(sl, x + colw - 0.2, ly + 0.16, env, ecol, fill=WHITE, align="r")
        T(sl, x + 0.95, ly + 0.42, colw - 1.2, 0.42, eng, 18, "Bold", INK)
        sy0, gap = ly + 1.2, 0.5
        nx = x + 0.48
        for j, st in enumerate(steps):
            cy = sy0 + j * gap
            core = (i == 0 and j == 2)
            if j < len(steps) - 1:
                arrow(sl, nx, cy + 0.17, nx, cy + gap - 0.17, FAINT, width=1.25)
            step_badge(sl, nx, cy, j + 1, POINT if core else SLATE)
            T(sl, x + 0.8, cy - 0.2, colw - 1.0, 0.4, st, 13.5, "Bold" if core else "SemiBold",
              POINT if core else INK, anchor="ctr")
        T(sl, x + colw - 2.2, ly + lh - 0.36, 2.0, 0.28, sign, 11, "SemiBold", FAINT, align="r", anchor="ctr")
        arrow(sl, x + colw / 2, ly + lh + 0.02, x + colw / 2, 6.2, SUB)
    gbox(sl, L, 6.22, CW, 0.55)
    T(sl, L, 6.22, CW, 0.55, "HashKey Chain  ·  검증과 정산", 14, "SemiBold", WHITE, align="c", anchor="ctr")


def s03_problem(sl, log, shot):
    title(sl, log, "반대 주문도 각자 풀을 거쳐 비용을 냅니다", "주문이 클수록 차이가 커지고, 기관에게는 노출과 조건 문제가 더해집니다")
    # left: before picture
    x0, y0 = L, 1.95
    box(sl, x0, y0, 5.6, 3.2, fill=PANEL)
    T(sl, x0 + 0.3, y0 + 0.25, 5, 0.35, "지금: 각자 풀로 갑니다", 15, "Bold", INK)
    dy = y0 + 1.4
    person(sl, x0 + 0.45, dy, 0.6, RETAIL)
    T(sl, x0 + 0.05, dy + 0.7, 1.4, 0.6, "판매자\nWHSK", 12, "SemiBold", INK, align="c")
    person(sl, x0 + 4.55, dy, 0.6, RETAIL)
    T(sl, x0 + 4.15, dy + 0.7, 1.4, 0.6, "구매자\nUSDT", 12, "SemiBold", INK, align="c")
    pool(sl, x0 + 2.45, dy - 0.05, 0.7, DEX)
    T(sl, x0 + 1.9, dy + 0.7, 1.8, 0.35, "HSKSwap 풀", 12, "SemiBold", INK, align="c")
    arrow(sl, x0 + 1.15, dy + 0.3, x0 + 2.35, dy + 0.3, RETAIL, label="수수료 0.30%", lsize=11, lw=1.6)
    arrow(sl, x0 + 4.45, dy + 0.3, x0 + 3.25, dy + 0.3, RETAIL, label="수수료 0.30%", lsize=11, lw=1.6)
    # right: real quote gap chart
    x1 = 6.75
    T(sl, x1, y0, 5.9, 0.35, "사는 값과 파는 값의 차이 (HSKSwap 견적)", 15, "Bold", INK)
    chip(sl, x1, y0 + 0.45, "메인넷 견적 · 읽기 전용", OK)
    bar_chart(sl, x1 - 0.1, y0 + 0.8, 5.95, 2.45, ["1,000 WHSK", "10,000 WHSK", "100,000 WHSK"],
              [0.64, 0.98, 4.44], RETAIL, fmt='0.00"%"', vmax=5.4)
    # bottom: who feels which problem
    by, bh = y0 + 3.45, 1.25
    hw = (CW - 0.3) / 2
    for i, (icon, head, body) in enumerate([
            (person, "개인 · 1,000 WHSK", "양쪽이 각자 풀 수수료 0.30%와 가격 영향을 냅니다"),
            (building, "기관 · 100,000 WHSK(약 8천 USDT)",
             "가격 영향 4.44%에 주문 노출(가설)과 지킬 조건(허용 상대 · 한도 · 만기)이 더해집니다")]):
        x = L + i * (hw + 0.3)
        box(sl, x, by, hw, bh, fill=WHITE, line=LINE)
        icon(sl, x + 0.3, by + 0.33, 0.55, SLATE)
        T(sl, x + 1.1, by + 0.16, hw - 1.35, 0.38, head, 14.5, "Bold", INK)
        log.fit(sl, x + 1.1, by + 0.55, hw - 1.35, 0.62, body, (13, 12.5, 12), color=SUB, what="2장 띠", lnspc=1.25)


def s05_price(sl, log, shot):
    title(sl, log, "HSKSwap만 쓸 때보다 둘 다 나았습니다", "가격선은 메인넷 1건(0.5 WHSK, 단위 μUSDT), 아래 표는 크기별(메인넷 1 · 포크 3)")
    flow_crumb(sl, "개인", {"매칭"})
    price_line(sl, 2.2, 2.62, 8.9, "39,480", "39,600", "39,720",
               "HSKSwap만 쓸 때 받는 값", "OptimalMarket 체결가", "HSKSwap만 쓸 때 내는 값",
               color=POINT, gain_l="판매자 +120 (약 +0.30%)", gain_r="구매자 +120 (약 +0.30%)", gain_color=POINT)
    # by-size comparison: improvement over trading the same order on HSKSwap alone
    ty = 3.95
    T(sl, L, ty, 6.5, 0.36, "크기별로 보면", 15, "Bold", INK)
    chip(sl, R, ty + 0.03, "같은 주문을 HSKSwap 견적으로 바꿨을 때 대비 · 양쪽 가스 제외", SUB, align="r")
    sw = (CW - 5.0) / 2
    cols = [("크기", 1.9), ("조건", 3.1), ("판매자: HSKSwap만 쓸 때 대비", sw), ("구매자: HSKSwap만 쓸 때 대비", sw)]
    hy = ty + 0.46
    x = L
    for name, w in cols:
        T(sl, x + 0.25, hy, w - 0.3, 0.3, name, 12, "SemiBold", SUB)
        x += w
    rows = [("0.5 WHSK", "메인넷 · 수수료 0 · 시연", "+120 μUSDT (0.30%)", "+120 μUSDT (0.30%)"),
            ("100 WHSK", "포크 · 수수료 낸 뒤", "+8,259 μUSDT (0.10%)", "+8,260 μUSDT (0.10%)"),
            ("1,000 WHSK", "포크 · 수수료 낸 뒤", "+0.237 USDT (0.30%)", "+0.237 USDT (0.30%)"),
            ("1,000 대 600", "포크 · 일부 매칭 · 수수료 0", "+0.155 USDT (0.19%)", "+0.155 USDT (0.32%)")]
    y, rh = hy + 0.36, 0.47
    for i, (size, env, sv, bv) in enumerate(rows):
        box(sl, L, y, CW, rh - 0.06, fill=PANEL if i % 2 == 0 else WHITE, line=None if i % 2 == 0 else LINE)
        x = L
        for j, (txt, w) in enumerate(zip([size, env, sv, bv], [c[1] for c in cols])):
            T(sl, x + 0.25, y, w - 0.3, rh - 0.06, txt, 13.5 if j != 1 else 12.5, "SemiBold" if j == 1 else "Bold",
              SUB if j == 1 else INK, anchor="ctr")
            x += w
        y += rh


def s12_demo(sl, log, shot):
    title(sl, log, "대화부터 테스트넷 정산까지, 실제 화면", "데모 영상 100초 · 화면을 누르면 재생, 아래 띠는 장면별 실행 환경입니다")
    vy, vh = 1.72, 4.08
    vw = vh * 16 / 9
    vx = L + (CW - vw) / 2
    path, poster = os.path.join(REPO, VIDEO), os.path.join(REPO, VIDEO_POSTER)
    if os.path.exists(path):
        mv = sl.shapes.add_movie(path, Inches(vx), Inches(vy), Inches(vw), Inches(vh),
                                 poster_frame_image=poster if os.path.exists(poster) else None, mime_type="video/mp4")
        mv.name = "Demo video"
    else:
        log.items.append(f"영상 파일을 찾지 못했습니다: {VIDEO}")
        box(sl, vx, vy, vw, vh, fill=NAVY)
    # scene timeline (reports/optimarket-demo-133/Timeline.md), same x and width as the video
    segs = [(0, 6.7, "문제", SUB), (6.7, 27.9, "AI 조회 · 주문 초안", RETAIL), (27.9, 33.6, "소량: 견적만", DEX),
            (33.6, 63.3, "개인 정산", RETAIL), (63.3, 77.1, "기관 주문", INST), (77.1, 92.1, "기관 정산", INST),
            (92.1, 100.1, "마무리", SUB)]
    ty, sh = vy + vh + 0.12, 0.38
    T(sl, vx - 1.0, ty, 0.9, sh, "장면", 11.5, "Bold", SUB, align="r", anchor="ctr")
    for a, b, lab, col in segs:
        x = vx + vw * a / 100.1
        w = vw * (b - a) / 100.1
        box(sl, x + 0.015, ty, w - 0.03, sh, fill=col, radius=0.04)
        if w > 0.9:
            T(sl, x, ty, w, sh, lab, 11.5, "SemiBold", WHITE, align="c", anchor="ctr")
        else:
            T(sl, x - 0.45, ty + sh + 0.01, w + 0.9, 0.26, lab, 11, "SemiBold", col, align="c")
    env = [(0, 33.6, "로컬 모의 엔진 · 풀만 메인넷", PANEL, SUB), (33.6, 63.3, "테스트넷 133", "D5DEE8", INK),
           (63.3, 77.1, "로컬 주문장", PANEL, SUB), (77.1, 100.1, "테스트넷 133", "D5DEE8", INK)]
    ey = ty + sh + 0.32
    T(sl, vx - 1.0, ey, 0.9, 0.34, "환경", 11.5, "Bold", SUB, align="r", anchor="ctr")
    for a, b, lab, fill, col in env:
        x = vx + vw * a / 100.1
        w = vw * (b - a) / 100.1
        box(sl, x + 0.015, ey, w - 0.03, 0.34, fill=fill, radius=0.04)
        log.fit(sl, x, ey, w, 0.34, lab, (11, 10.5), "SemiBold", col, align="c", anchor="ctr", what=f"환경 {lab}")
    for t in (0, 33.6, 63.3, 77.1):
        x = vx + vw * t / 100.1
        T(sl, x - 0.02 if t else vx, ey + 0.36, 0.6, 0.22, f"{int(t // 60)}:{int(t % 60):02d}", 10, color=FAINT)


def s17_closing(sl, log, shot):
    bg(sl, NAVY)
    T(sl, L, 1.3, 9, 2.0, "Intelligence Off-Chain.\nTrust On-Chain.", 46, "Bold", WHITE, lnspc=1.1)
    T(sl, L, 3.4, 7.2, 1.0, "계산은 오프체인 엔진이, 판정은 온체인 컨트랙트가 합니다.", 17, color="C9D3DE")
    T(sl, L, 5.9, 6, 0.4, "HSK OptimalMarket", 16, "Bold", WHITE)
    T(sl, L, 6.3, 6, 0.4, "박성준, 정유진", 14, color="AFC0D2")
    for i, (url, cap) in enumerate([(REPO_URL, "GitHub 저장소"), (CONTRACT_URL, "메인넷 컨트랙트")]):
        x = 8.75 + i * 2.05
        box(sl, x - 0.08, 4.45, 1.76, 1.76, fill=WHITE, radius=0.06)
        add_qr(sl, url, x, 4.53, 1.6)
        T(sl, x - 0.2, 6.3, 2.0, 0.3, cap, 12, "SemiBold", "C9D3DE", align="c")



def s08_inst(sl, log, shot):
    title(sl, log, "기관 주문은 오프체인에, 서명한 한도는 컨트랙트가 봅니다",
          "보관 · 조합 · 한도 사이 가격은 모의 원장, 한도 검사와 정산은 테스트넷 133입니다", accent_color=INST)
    flow_crumb(sl, "기관", {"보관", "위임", "계산", "검사"})
    y, h = 1.85, 4.8
    # off-chain service (mock ledger)
    ow = 6.55
    box(sl, L, y, ow, h, fill=INST_T)
    lock(sl, L + 0.25, y + 0.2, 0.36, INST)
    T(sl, L + 0.75, y + 0.2, 4.5, 0.4, "오프체인 · 기관 전용 서비스", 15, "Bold", INST)
    chip(sl, L + ow - 0.2, y + 0.22, "모의 원장", INST, fill=WHITE, align="r")
    ix, iw = L + 0.3, ow - 0.6
    hw = (iw - 0.25) / 2
    for j, (k, v) in enumerate([("암호화 보관", "AES-256-GCM, 자기 주문만"), ("한도 위임 서명", "검사는 테스트넷 133 컨트랙트")]):
        bx_ = ix + j * (hw + 0.25)
        box(sl, bx_, y + 0.75, hw, 0.9, fill=WHITE)
        T(sl, bx_ + 0.62, y + 0.83, hw - 0.8, 0.35, k, 14, "Bold", INK)
        log.fit(sl, bx_ + 0.62, y + 1.2, hw - 0.75, 0.35, v, (12.5, 12, 11.5), color=SUB, what="8장 카드")
        step_badge(sl, bx_ + 0.36, y + 1.0, j + 1)
    box(sl, ix, y + 1.82, iw, 0.85, fill=INST)
    step_badge(sl, ix + 0.35, y + 2.245, 3, WHITE, INST)
    T(sl, ix, y + 1.88, iw, 0.4, "기관 최적화 엔진", 15, "Bold", WHITE, align="c")
    T(sl, ix, y + 2.26, iw, 0.35, "상대 조합 (최대 4곳) · 한도 사이 가격", 12.5, color="DCE6F0", align="c")
    py = y + 2.85
    box(sl, ix, py, iw, 1.85, fill=WHITE)
    T(sl, ix + 0.2, py + 0.12, iw - 1.5, 0.35, "가격: 두 한도 사이 여유를 똑같이", 14, "Bold", INK)
    chip(sl, ix + iw - 0.2, py + 0.14, "가상 주문", SUB, align="r")
    price_line(sl, ix + 1.25, py + 1.15, iw - 2.5, "2,990", "3,000", "3,010", "A 최소", "체결 단가", "B 최대", color=INST)
    # boundary: only settlement values cross
    gx0, gx1 = L + ow, L + ow + 0.9
    mx_ = (gx0 + gx1) / 2
    line(sl, mx_, y, mx_, y + 1.45, INST, 1.25, dash=True)
    line(sl, mx_, y + 3.1, mx_, y + h, INST, 1.25, dash=True)
    arrow(sl, ix + iw + 0.05, y + 2.25, gx1 + 0.05, y + 2.25, INST, dash=True, lw=1.5)
    T(sl, gx0 - 0.05, y + 1.55, 1.0, 0.6, "정산할\n값만", 11.5, "SemiBold", INST, align="c")
    T(sl, gx0 - 0.05, y + 2.4, 1.0, 0.6, "연결은\n향후", 11.5, "SemiBold", INST, align="c")
    # on-chain contract (testnet 133)
    cx = gx1 + 0.05
    cw2 = R - cx
    box(sl, cx, y, cw2, h, fill=WHITE, line=SLATE, lw=1.5)
    T(sl, cx + 0.25, y + 0.2, cw2 - 1.6, 0.4, "온체인 · 기관 정산", 15, "Bold", SLATE)
    chip(sl, cx + cw2 - 0.2, y + 0.22, "테스트넷 133", OK, align="r")
    box(sl, cx + 0.25, y + 0.72, cw2 - 0.5, 1.05, fill=NAVY)
    step_badge(sl, cx + 0.55, y + 1.0, 4, WHITE, NAVY)
    T(sl, cx + 0.9, y + 0.8, cw2 - 1.2, 0.4, "컨트랙트가 검사 후 정산", 14, "Bold", WHITE)
    T(sl, cx + 0.9, y + 1.2, cw2 - 1.2, 0.45, "위임 서명 · 단가 한도 · 수량 · 허용 상대 · 만료", 12.5, color="DCE6F0", lnspc=1.2)
    big(sl, cx + 0.25, y + 2.0, 2.0, "12건", "기관 정산 성공", OK, 34)
    big(sl, cx + 2.3, y + 2.0, 1.9, "5 / 5", "위반 정산 거부", BAD, 34)
    T(sl, cx + 0.25, y + 3.12, cw2 - 0.5, 0.3, "거부 사유", 12, "Bold", INK)
    from build_deck import text_width
    xx, yy = cx + 0.25, y + 3.45
    for r in ["Expired", "CounterpartyNotPermitted", "LimitPriceBreached", "Unauthorized", "InvalidBatch"]:
        wv = text_width(r, "Geist Mono", 11) + 0.28
        if xx + wv > R - 0.2:
            xx, yy = cx + 0.25, yy + 0.42
        box(sl, xx, yy, wv, 0.33, fill=BAD_T, radius=0.165)
        T(sl, xx, yy, wv, 0.33, "`" + r + "`", 11, "SemiBold", BAD, align="c", anchor="ctr")
        xx += wv + 0.1


# ====================================================================== 12-minute structure (old deck + plan)
def s04_match(sl, log, shot):
    title(sl, log, "둘 다 나을 때만 직접 체결합니다", "각자의 HSKSwap 견적보다 낫지 않으면 실행하지 않습니다")
    flow_crumb(sl, "개인", {"매칭"})
    cw, gap, y, h = (CW - 0.35) / 2, 0.35, 1.9, 3.55
    specs = [("Direct", "반대 주문이 수량까지 맞을 때", "한 tx에서 직접 교환해 둘 다 풀 수수료와 가격 영향을 피합니다.", "메인넷 1건", OK),
             ("Hybrid", "반대 주문이 일부만 맞을 때", "겹치는 만큼 직접, 남는 양만 같은 tx에서 HSKSwap으로 보냅니다.", "메인넷 포크에서만", SUB)]
    for i, (name, when, what, env, ecol) in enumerate(specs):
        x = L + i * (cw + gap)
        box(sl, x, y, cw, h, fill=WHITE, line=LINE)
        box(sl, x, y, cw, 0.06, fill=RETAIL, radius=0)
        T(sl, x + 0.3, y + 0.22, 3, 0.45, name, 22, "Bold", RETAIL)
        chip(sl, x + cw - 0.3, y + 0.3, env, ecol, align="r")
        T(sl, x + 0.3, y + 0.72, cw - 0.6, 0.35, when, 14, "SemiBold", INK)
        dy = y + 1.45
        ax, bx = x + 0.75, x + cw - 1.35
        ic = 0.66
        person(sl, ax, dy if i == 0 else dy + 0.15, ic)
        T(sl, ax - 0.2, (dy if i == 0 else dy + 0.15) + ic + 0.05, ic + 0.4, 0.3, "A 판매", 12.5, "Bold", INK, align="c")
        if i == 0:
            person(sl, bx, dy, ic)
            T(sl, bx - 0.2, dy + ic + 0.05, ic + 0.4, 0.3, "B 구매", 12.5, "Bold", INK, align="c")
            arrow(sl, ax + 0.82, dy + 0.2, bx - 0.15, dy + 0.2, RETAIL, label="설명용 예: 1,000 WHSK", lw=1.8)
            arrow(sl, bx - 0.15, dy + 0.5, ax + 0.82, dy + 0.5, SLATE, label="USDT", lside="below", lw=1.8)
        else:
            hx = x + cw - 2.05
            person(sl, hx, dy - 0.25, 0.58)
            T(sl, hx + 0.68, dy - 0.1, 1.2, 0.3, "B 구매", 12.5, "Bold", INK)
            pool(sl, hx + 0.03, dy + 0.68, 0.52)
            T(sl, hx + 0.68, dy + 0.8, 1.2, 0.3, "HSKSwap", 12.5, "Bold", INK)
            arrow(sl, ax + 0.82, dy + 0.32, hx - 0.12, dy + 0.05, RETAIL)
            T(sl, ax + 1.0, dy - 0.22, 1.8, 0.3, "예: 600 WHSK", 11.5, "SemiBold", RETAIL)
            arrow(sl, ax + 0.82, dy + 0.6, hx - 0.12, dy + 0.94, DEX)
            T(sl, ax + 1.0, dy + 0.9, 1.6, 0.3, "남은 400", 11.5, "SemiBold", DEX)
        T(sl, x + 0.3, y + 2.75, cw - 0.6, 0.6, what, 14, color=SUB, anchor="ctr")
    sy = y + h + 0.3
    box(sl, L, sy, CW, 0.85, fill=POINT_T)
    pool(sl, L + 0.3, sy + 0.2, 0.44)
    T(sl, L + 0.95, sy, CW - 1.25, 0.85, "둘 다 낫지 않으면 체결하지 않고, 손해 대신 HSKSwap 견적을 보여 줍니다", 15, "Bold", POINT, anchor="ctr")


def s06_chain_check(sl, log, shot):
    title(sl, log, "계산은 엔진이, 판정은 컨트랙트가 합니다", "새로운 것은 직접 매칭이 아니라 정산 tx 안의 견적 재확인입니다")
    flow_crumb(sl, "개인", {"재확인"})
    # order path: four places
    py, ph = 1.85, 1.15
    nodes = [("사용자 서명", "서명 주문: 한도, 최소 개선, 수수료 상한", RETAIL_T, RETAIL),
             ("최적화 엔진", "한 블록에 고정한 견적으로 계획, 보내기 전 시험 실행", PANEL, INK),
             ("정산 컨트랙트", "견적을 다시 읽고 조건 검사", None, WHITE),
             ("HSKSwap QuoterV2", "기준 견적 (남는 양 스왑은 포크에서만)", PANEL, INK)]
    gap = 0.42
    nw = (CW - gap * 3) / 4
    for i, (k, v, fill, col) in enumerate(nodes):
        x = L + i * (nw + gap)
        if fill is None:
            gbox(sl, x, py, nw, ph)
        else:
            box(sl, x, py, nw, ph, fill=fill)
        T(sl, x + 0.2, py + 0.14, nw - 0.4, 0.35, k, 14.5, "Bold", col)
        T(sl, x + 0.2, py + 0.5, nw - 0.4, 0.6, v, 12, color="DCE6F0" if fill is None else SUB, lnspc=1.2)
        if i < 3:
            arrow(sl, x + nw + 0.04, py + ph / 2, x + nw + gap - 0.04, py + ph / 2, SUB, both=(i == 2))
    lw_ = 7.75
    y = 3.3
    checks = [("견적을 다시 읽습니다", "1 μUSDT라도 계획 때와 다르면 정산 전체를 되돌림"),
              ("주문마다 개선을 봅니다", "수수료 뒤에도 서명한 한도가격과 최소 개선 이상"),
              ("모자라면 체결하지 않습니다", "토큰이 움직이지 않음")]
    box(sl, L, y, lw_, 2.1, fill=WHITE, line=LINE)
    for i, (k, desc) in enumerate(checks):
        yy = y + 0.25 + i * 0.62
        check(sl, L + 0.25, yy + 0.07, 0.28, POINT)
        T(sl, L + 0.68, yy, 3.0, 0.42, k, 15, "Bold", INK)
        T(sl, L + 3.65, yy + 0.04, lw_ - 3.85, 0.42, desc, 13, color=SUB)
    hw = (lw_ - 0.25) / 2
    by = y + 2.3
    box(sl, L, by, hw, 0.75, fill=POINT_T)
    check(sl, L + 0.2, by + 0.22, 0.3, POINT)
    T(sl, L + 0.65, by, hw - 0.8, 0.75, "모두 통과하면 양쪽에 정산", 14.5, "Bold", POINT, anchor="ctr")
    box(sl, L + hw + 0.25, by, hw, 0.75, fill=BAD_T)
    cross(sl, L + hw + 0.45, by + 0.22, 0.3)
    T(sl, L + hw + 0.9, by, hw - 1.0, 0.75, "하나라도 실패하면 체결 없음", 14.5, "Bold", BAD, anchor="ctr")
    nx = L + lw_ + 0.55
    box(sl, nx - 0.25, y, R - nx + 0.25, by + 0.75 - y, fill=PANEL)
    chip(sl, nx, y + 0.2, "테스트넷 133", INST)
    big(sl, nx, y + 0.6, 1.9, "22건", "개인 정산 성공", OK, 36)
    big(sl, nx + 1.95, y + 0.6, 1.9, "4 / 4", "위반 정산 거부", BAD, 36)
    from build_deck import text_width
    T(sl, nx, y + 1.75, 3.6, 0.3, "거부 사유", 12.5, "Bold", INK)
    xx, yy = nx, y + 2.1
    for r in ["QuoteChanged", "InvalidSignature", "InactiveOrder", "FeeLimit"]:
        wv = text_width(r, "Geist Mono", 11) + 0.3
        if xx + wv > R - 0.1:
            xx, yy = nx, yy + 0.42
        box(sl, xx, yy, wv, 0.32, fill=BAD_T, radius=0.16)
        T(sl, xx, yy, wv, 0.32, "`" + r + "`", 11, "SemiBold", BAD, align="c", anchor="ctr")
        xx += wv + 0.12

def s12_evidence(sl, log, shot):
    title(sl, log, "메인넷에서 1번 체결하고 2번 거부했습니다", "세 tx 모두 한 컨트랙트(0xeccf…7C08)에서 나왔고, 조건은 팀이 만들었습니다", accent_color=OK)
    flow_crumb(sl, "개인", {"정산"})
    fig = "docs/demo-day/figures/explorer/explorer-"
    # each card says separately whether the tx went through (= the explorer badge) and whether anything traded
    cards = [("체결", "+120 μUSDT", "판매자와 구매자 모두 HSKSwap 견적보다 나음",
              ("tx 성공", OK), ("체결 1건", OK), "블록 30,985,843", TX["settled"], OK, fig + "settled.png"),
             ("거부", "QuoteChanged", "기준 견적을 실제 HSKSwap 견적보다 1\u00a0μUSDT 높게 넣자 정산 전체를 되돌림",
              ("tx 실패", BAD), ("체결 0건", BAD), "블록 30,987,306", TX["quotechanged"], BAD, fig + "quoteChanged.png"),
             ("거부", "NoTrade", "개선 약 120 μUSDT가 서명한 최소 1 USDT에 못 미침, 체결 0건",
              ("tx 성공", OK), ("체결 0건 · 토큰 이동 0", BAD), "블록 30,987,291", TX["notrade"], BAD, fig + "noTrade.png")]
    cw2 = (CW - 0.6) / 3
    y = 1.8
    from build_deck import text_width
    for i, (kind, val, desc, txs, trade, blk, tx, col, img) in enumerate(cards):
        x = L + i * (cw2 + 0.3)
        box(sl, x, y, cw2, 4.3, fill=PANEL)
        T(sl, x + 0.25, y + 0.15, 1.5, 0.3, kind, 13, "Bold", col)
        chip(sl, x + cw2 - 0.25, y + 0.15, "메인넷 177", OK, fill=WHITE, align="r")
        T(sl, x + 0.25, y + 0.45, cw2 - 0.5, 0.5, val, 24, "Bold", POINT)
        log.fit(sl, x + 0.25, y + 1.0, cw2 - 0.5, 0.78, desc, (12.5, 12, 11.5), color=SUB, what="7장 설명", lnspc=1.25)
        sx = x + 0.25
        for t_, c_ in (txs, ("  ·  ", FAINT), trade):
            w_ = text_width(t_, "Pretendard Bold", 13.5) + 0.03
            T(sl, sx, y + 1.78, w_ + 0.05, 0.34, t_, 13.5, "Bold", c_)
            sx += w_
        T(sl, x + 0.25, y + 2.1, cw2 - 0.5, 0.3, f"{blk}  ·  `{tx[:10]}…{tx[-5:]}`", 11.5, color=SUB)
        ih = cw2 * 840 / 1920  # explorer crop, 1920x840, full card width where the QR was
        pic = sl.shapes.add_picture(os.path.join(REPO, img), Inches(x), Inches(y + 2.5), Inches(cw2), Inches(ih))
        pic.name = "Explorer " + kind + " " + val
    by = 6.25
    box(sl, L, by, CW, 0.6, fill=PANEL)
    check(sl, L + 0.3, by + 0.17, 0.27, OK)
    T(sl, L + 0.75, by, 5.2, 0.6, "배포된 코드 해시 = 저장소 빌드", 13.5, "Bold", INK, anchor="ctr")
    T(sl, L + 5.9, by, CW - 6.2, 0.6, f"`{CODE_HASH[:12]}…{CODE_HASH[-6:]}`  ·  컨트랙트 `{CONTRACT[:10]}…{CONTRACT[-4:]}`", 12, color=SUB, anchor="ctr")

def s12_ai_role(sl, log, shot):
    title(sl, log, "모델에는 서명 키가 없습니다", "모델은 이해와 설명만 맡고, 숫자 · 서명 · 판정은 맡지 않습니다")
    steps = [("대화", "사용자가 말로 요청\n(예: 천 개 팔아 줘)", PANEL, INK),
             ("언어 모델 · 로컬", "의도 이해, 읽기 도구로 시장 조회, 계획 설명", RETAIL_T, RETAIL),
             ("최적화 엔진", "상대·수량 조합, 가격 규칙, 수수료, 보내기 전 시험 실행", NAVY, WHITE),
             ("사용자 서명", "한도, 최소 개선, 수수료 상한, 만료", RETAIL_T, RETAIL),
             ("컨트랙트", "견적 재확인과 조건 검사, 정산 또는 거부", WHITE, POINT)]
    n = len(steps)
    gap = 0.32
    bw = (CW - gap * (n - 1)) / n
    y, h = 1.95, 1.6
    for i, (k, v, fill, col) in enumerate(steps):
        x = L + i * (bw + gap)
        box(sl, x, y, bw, h, fill=fill, line=POINT if fill == WHITE else None, lw=1.5)
        T(sl, x + 0.18, y + 0.18, bw - 0.36, 0.4, k, 14.5, "Bold", WHITE if fill == NAVY else col)
        T(sl, x + 0.18, y + 0.62, bw - 0.36, 0.9, v, 13, color="DCE6F0" if fill == NAVY else SUB, lnspc=1.3)
        if i < n - 1:
            arrow(sl, x + bw + 0.03, y + h / 2, x + bw + gap - 0.03, y + h / 2, SUB)
    by = 3.9
    lw_ = 7.3
    box(sl, L, by, lw_, 2.55, fill=PANEL)
    T(sl, L + 0.3, by + 0.2, lw_ - 0.6, 0.35, "모델이 할 수 없는 것", 15, "Bold", INK)
    for i, t in enumerate(["서명 키와 전송 도구가 없습니다",
                           "주문 초안의 숫자를 정하지 않습니다(규칙 파서가 뽑음)",
                           "계획을 멈출 수는 있어도 가격, 수량, 상대는 바꾸지 못합니다"]):
        cross(sl, L + 0.3, by + 0.82 + i * 0.55, 0.27)
        T(sl, L + 0.75, by + 0.75 + i * 0.55, lw_ - 1.0, 0.42, t, 14, color=INK)
    nx = L + lw_ + 0.4
    box(sl, nx, by, R - nx, 2.55, fill=WHITE, line=LINE)
    chip(sl, nx + 0.25, by + 0.2, "로컬 테스트", SUB)
    big(sl, nx + 0.25, by + 0.6, 2.4, "29 / 29", "권한 밖 요청 거부", BAD, 32, 12)
    big(sl, nx + 2.75, by + 0.6, 1.9, "10", "허용 확인", OK, 32, 12)
    T(sl, nx + 0.25, by + 1.6, R - nx - 0.5, 0.8, "모델 앞 규칙 필터가 거부(문장 18종). 도구 11개 중 질문마다 서버가 일부만 엽니다", 12, color=SUB, lnspc=1.25)


def s17_revenue(sl, log, shot):
    title(sl, log, "수익 모델: 개선분 안에서만 받습니다", "지금은 가스 추정치만큼만 받고, 요율은 파일럿 결과를 보고 정합니다")
    y = 1.9
    lw_ = 7.0
    T(sl, L, y, lw_, 0.35, "크기별 개선액 나누기: 사용자 몫과 수수료", 14, "Bold", INK)
    chip(sl, L, y + 0.42, "메인넷 포크", SUB)
    stacked_bars(sl, L - 0.1, y + 0.75, lw_ + 0.1, 2.2, ["100 WHSK", "1,000 WHSK"],
                 [("사용자 개선 · 양쪽 합", [34.49, 93.71]), ("서비스 수수료", [65.51, 6.29])],
                 [POINT, "AAB6C3"], fmt='0"%";;;', label_size=12.5)
    box(sl, L, y + 3.15, lw_, 0.95, fill=POINT_T)
    T(sl, L + 0.3, y + 3.15, lw_ - 0.6, 0.95, "수수료는 서명한 상한 이하이고, 수수료를 빼고도 HSKSwap보다 나아야 체결합니다",
      14, "SemiBold", POINT, anchor="ctr", lnspc=1.3)
    rx = L + lw_ + 0.4
    rw = R - rx
    rows = [("개인 체결 수수료", "구조 있음 · 요율 미정", "개선분 안, 서명한 상한 이하", RETAIL, False),
            ("기관 실행 인프라 이용료", "향후 검토안", "조건 검사와 계획 계산을 API로", INST, True),
            ("LP와 나누기", "HSKSwap 팀과 설계 요청", "직접 매칭으로 줄어드는 LP 수수료를 함께 설계", DEX, True)]
    yy = y
    for k, st, v, col, fut in rows:
        box(sl, rx, yy, rw, 1.45, fill=WHITE, line=col, dash=fut, lw=1.5)
        T(sl, rx + 0.25, yy + 0.15, rw - 0.5, 0.35, k, 14.5, "Bold", col)
        T(sl, rx + 0.25, yy + 0.52, rw - 0.5, 0.3, st, 12, "SemiBold", SUB)
        T(sl, rx + 0.25, yy + 0.85, rw - 0.5, 0.5, v, 13, color=INK)
        yy += 1.6


def s13_risk(sl, log, shot):
    title(sl, log, "리스크마다 대응을 정해 두었습니다", "대응은 모두 향후 작업이고, 순서와 완료 기준은 결론 장에 있습니다")
    rows = [("체결 빈도", "실제 주문으로 잽니다", "직접 체결이 얼마나 자주 생기는지는 실제 주문에서만 알 수 있습니다",
             "사전 등록 파일럿: 잴 숫자와 중단 규칙을 먼저 공개"),
            ("소액 주문", "80 WHSK 이상만 받음", "백엔드 최소 크기입니다. 손익분기는 포크 추정 약 65 WHSK입니다",
             "정산 tx의 견적 계산 횟수를 줄여 가스와 최소 크기를 낮춤"),
            ("견적 조작", "계획 뒤 변동은 되돌림", "정산 tx 안에서 견적을 다시 읽어, 계획 뒤 변동은 컨트랙트가 되돌립니다",
             "TWAP에서 크게 벗어나면 체결하지 않는 조건으로 계획 전 조작까지"),
            ("운영", "정산 전송 주체", "지금은 운영 스크립트가 정산 tx를 보냅니다(테스트넷 133 · 메인넷)",
             "승인 뒤 워커가 직접 정산, 메인넷 파일럿 전 외부 감사 · 운영 키 분리"),
            ("기관 연결", "테스트 키 · 모의 원장", "기관 정산은 테스트넷 133에서 테스트 키 서명으로 실행했습니다",
             "앱 주문과 위임서를 서명으로 잇고, 공식 권한을 얻은 뒤 연동")]
    c1, c2 = 1.75, 6.15
    c3 = CW - c1 - c2 - 0.6
    x2, x3 = L + c1, L + c1 + c2 + 0.6
    hy = 1.72
    for x, w, t in [(L, c1, "리스크"), (x2, c2, "지금"), (x3, c3, "대응 (향후)")]:
        T(sl, x + 0.2, hy, w - 0.2, 0.3, t, 11.5, "SemiBold", FAINT)
    y, rh, gap = hy + 0.36, 0.88, 0.07
    for k, val, ev, act in rows:
        box(sl, L, y, c1 + c2, rh, fill=WHITE, line=LINE)
        T(sl, L + 0.2, y, c1 - 0.3, rh, k, 15, "Bold", INK, anchor="ctr")
        line(sl, x2, y + 0.16, x2, y + rh - 0.16, LINE, 1)
        T(sl, x2 + 0.2, y + 0.1, c2 - 0.4, 0.34, val, 15, "Bold", INK)
        log.fit(sl, x2 + 0.2, y + 0.42, c2 - 0.4, 0.44, ev, (11.5, 11, 10.5), color=SUB, what=f"리스크 {k}", lnspc=1.15)
        arrow(sl, L + c1 + c2 + 0.08, y + rh / 2, x3 - 0.08, y + rh / 2, SUB)
        box(sl, x3, y, c3, rh, fill=PANEL)
        log.fit(sl, x3 + 0.22, y, c3 - 0.4, rh, act, (13.5, 13, 12.5), "SemiBold", INK, what=f"대응 {k}", anchor="ctr", lnspc=1.2)
        y += rh + gap


def s14_conclusion(sl, log, shot):
    title(sl, log, "검증할 수 있는 해법을 제안합니다", "지금 바로 상용화할 모델이 아니라, 증명한 것 위에서 순서대로 검증하겠습니다")
    # proven: compact strip
    sy, sh = 1.78, 0.62
    box(sl, L, sy, CW, sh, fill=PANEL)
    T(sl, L + 0.25, sy, 1.4, sh, "증명한 것", 13.5, "Bold", SUB, anchor="ctr")
    items = ["메인넷 체결 1 · 거부 2", "배포 코드 = 저장소 빌드", "위반 정산 9건 거부(테스트넷 133)", "대화부터 정산까지 데모(테스트넷 133)"]
    from build_deck import text_width
    xx = L + 1.65
    span = (R - 0.2) - xx
    widths = [text_width(t, "Pretendard", 12.5) + 0.42 for t in items]
    pad = (span - sum(widths)) / (len(items) - 1)
    for t, wv in zip(items, widths):
        check(sl, xx, sy + 0.18, 0.26, OK)
        T(sl, xx + 0.34, sy, wv, sh, t, 12.5, "SemiBold", INK, anchor="ctr")
        xx += wv + pad
    # next steps: the emphasised block
    y0, h0 = sy + sh + 0.25, 3.5
    nw = 7.25
    box(sl, L, y0, nw, h0, fill=WHITE, line=POINT, lw=2)
    T(sl, L + 0.35, y0 + 0.22, 4, 0.45, "다음 단계", 19, "Bold", POINT)
    chip(sl, L + nw - 0.3, y0 + 0.28, "향후 · 단계마다 완료 기준", SUB, align="r")
    stages = [("1", "팀 단독: 워커 정산 · 가스 절감 · TWAP 조건", "앱에서 승인한 한 쌍을 워커가 테스트넷 133에서 정산"),
              ("2", "감사 뒤 사전 등록 파일럿", "잴 숫자와 중단 규칙을 첫 주문 전에 공개"),
              ("3", "확장", "공식 권한을 얻은 뒤에만 기관 인프라 연결")]
    for i, (n, name, done) in enumerate(stages):
        yy = y0 + 0.88 + i * 0.86
        node(sl, L + 0.62, yy + 0.27, 0.25, POINT, n, size=13)
        T(sl, L + 1.1, yy, nw - 1.4, 0.38, name, 16, "Bold", INK)
        T(sl, L + 1.1, yy + 0.4, nw - 1.4, 0.34, "완료 기준: " + done, 13, color=SUB)
    # asks
    ax = L + nw + 0.3
    aw = R - ax
    box(sl, ax, y0, aw, h0, fill=PANEL)
    T(sl, ax + 0.3, y0 + 0.22, aw - 0.6, 0.45, "요청 세 가지", 17, "Bold", INK)
    asks = [("HSKSwap 팀", "LP 몫 배분 함께 설계", False),
            ("HashKey Chain", "소규모 사전 등록 파일럿", False),
            ("HTP · HSP · OTC Marketplace", "공식 연동 조건 논의 (향후)", True)]
    top, bot = y0 + 0.8, y0 + h0 - 0.22
    bh_ = (bot - top - 0.15 * 2) / 3
    for i, (who, ask, fut) in enumerate(asks):
        yy = top + i * (bh_ + 0.15)
        box(sl, ax + 0.25, yy, aw - 0.5, bh_, fill=WHITE, line=LINE if fut else None, dash=fut)
        T(sl, ax + 0.45, yy + 0.08, aw - 0.9, 0.3, who, 12, "SemiBold", SUB)
        log.fit(sl, ax + 0.45, yy + 0.36, aw - 0.9, bh_ - 0.4, ask, (15, 14.5, 14), "Bold", INK, what=f"요청 {i}", lnspc=1.15)
    gy = y0 + h0 + 0.2
    gbox(sl, L, gy, CW, 0.6)
    T(sl, L, gy, CW, 0.6, "HashKey 인프라를 대체하지 않고 그 위에서 실행을 최적화하는 계층  ·  결과는 좋든 나쁘든 전부 공개합니다",
      14, "SemiBold", WHITE, align="c", anchor="ctr")


# ====================================================================== appendix (Q&A)

def qa_page(page_title, items):
    """Appendix page: several questions per page. items = [(question, answer)], two balanced columns, one font size."""
    def fn(sl, log, shot):
        title(sl, log, page_title, None, accent_color=INST)
        T(sl, R - 3, 0.24, 3, 0.25, "부록 · 예상 질문", 10.5, "SemiBold", FAINT, align="r")
        gap = 0.45
        cw = (CW - gap) / 2
        top, bottom = 1.45, 6.85

        def hts(size):
            return [need_h(q, cw, size, "Bold", lnspc=1.2) + need_h(a, cw, size - 0.5, lnspc=1.25) + 0.34 for q, a in items]

        best = None
        size = 13.5
        while size >= 10.5:
            hs = hts(size)
            # split point that balances the two columns (order kept)
            k = min(range(1, len(items)), key=lambda k: abs(sum(hs[:k]) - sum(hs[k:])))
            if max(sum(hs[:k]), sum(hs[k:])) <= bottom - top:
                best = (size, hs, k)
                break
            size -= 0.5
        if best is None:
            size, hs = 10.5, hts(10.5)
            k = (len(items) + 1) // 2
            log.items.append(f"{page_title}: 질문이 넘칩니다")
            best = (size, hs, k)
        size, hs, k = best
        for c, chunk, hh in ((0, items[:k], hs[:k]), (1, items[k:], hs[k:])):
            x = L + c * (cw + gap)
            y = top
            for j, ((q, a), h) in enumerate(zip(chunk, hh)):
                if j:
                    box(sl, x, y, cw, 0.012, fill=LINE, radius=0)
                qh = need_h(q, cw, size, "Bold", lnspc=1.2)
                T(sl, x, y + 0.12, cw, qh, q, size, "Bold", INST, lnspc=1.2)
                log.fit(sl, x, y + 0.12 + qh + 0.04, cw, h - qh - 0.2, a, (size - 0.5, size - 1, 10), color=INK,
                        what=f"Q '{q[:12]}'", lnspc=1.25)
                y += h
    return fn


SLIDES = [
    ("01", s01_cover),
    ("02", s03_problem),
    ("03", s02_overview),
    ("04", s04_match),
    ("05", s05_price),
    ("06", s06_chain_check),
    ("07", s12_evidence),
    ("08", s08_inst),
    ("09", s12_ai_role),
    ("10", s12_demo),
    ("11", s13_risk),
    ("12", s17_revenue),
    ("13", s14_conclusion),
    ("14", s17_closing),
    ("A1", qa_page("부록 1. 작동과 검증", [
        ("반대 주문은 어디서 오고, 상대가 없으면?",
         "앱 주문장에 들어온 주문끼리 맞춥니다. 상대가 없거나 둘 다 낫지 않으면 아무것도 체결하지 않고 HSKSwap 견적을 보여 줍니다. 지정가 주문은 만료까지 상대를 기다리고, 즉시 주문은 기다리지 않습니다."),
        ("왜 HSKSwap보다 싸고, 가스는 누가 냅니까?",
         "두 사람이 직접 교환하면 풀 수수료 0.30%와 가격 영향을 둘 다 피합니다. 정산 가스는 운영자가 내고 개선분 안에서 가스 추정치만큼 수수료로 받으며, 수수료를 빼고도 둘 다 HSKSwap 견적보다 나아야 체결합니다. 승인 가스와 지정가 대기는 사용자 몫입니다."),
        ("거부되면 누가 냅니까? 자주 되돌려지지 않습니까?",
         "거부 tx 가스는 운영자가 냈고 토큰은 움직이지 않았습니다. 메인넷 30분 표본에서 스왑이 있는 블록은 드물어, 계획 뒤 견적이 바뀌어 되돌려지는 경우도 드물 것으로 추정합니다."),
        ("기준 견적을 조작하면?",
         "계획 뒤에 풀이 움직이면 정산 tx 안에서 다시 읽은 견적이 달라져 전부 되돌립니다(메인넷 QuoteChanged). 계획 전 조작에는 서명한 한도가격이 바닥이 되고, TWAP 괴리 한도를 다음 작업으로 넣습니다(향후)."),
        ("운영자가 악의적이면?",
         "체결을 거절할 수는 있어도, 서명한 한도 · 최소 개선 · 수수료 상한을 넘겨 더 받아 갈 수는 없습니다. 견적 고정 없이 정산을 직접 부르는 경로에서도 정산 순간 HSKSwap 견적 대비 개선 검사는 컨트랙트에 남습니다."),
        ("직접 확인할 수 있습니까?",
         "네. 마지막 장 QR이 컨트랙트 0xeccf…7C08의 Blockscout 화면이고, 7장 세 tx가 그 거래 목록에 있습니다. 배포 코드 해시는 저장소 빌드와 같습니다(immutable 값과 메타데이터를 뺀 비교). 세 tx는 팀 지갑끼리 보낸 시연입니다."),
        ("CoW Protocol, UniswapX 같은 인텐트 방식과 무엇이 다릅니까?",
         "사용자가 조건에 서명하고 다른 쪽이 체결하는 점은 같습니다. 저희가 더하는 것은 정산 tx 안에서 HSKSwap 견적을 다시 읽어 양쪽 개선을 컨트랙트가 검사하는 것, 그리고 대화형 에이전트와 기관 위임 정산을 한 플랫폼에 둔 것입니다."),
    ])),
    ("A2", qa_page("부록 2. AI와 기관", [
        ("AI가 왜 필요하고, 무엇을 합니까?",
         "말로 한 요청을 주문서 초안으로 옮기고, 엔진이 짠 계획과 HSKSwap 대비 차이를 설명합니다. 모델은 로컬에서 돌고(Ollama · Qwen 계열), 서버가 질문마다 고른 읽기 도구만 씁니다. 숫자는 엔진, 범위는 사용자 서명, 판정은 컨트랙트가 정합니다."),
        ("모델이 잘못 이해하면?",
         "그래도 컨트랙트는 서명한 한도 안에서, 그 순간의 HSKSwap 견적보다 나쁜 가격으로 정산하지 않습니다. 서명 · 전송 같은 권한 밖 요청은 모델 앞 규칙 필터가 막습니다(로컬 테스트 29건 모두 거부, 정상 10건 통과). 수량은 사용자가 서명 전에 확인합니다."),
        ("기관은 왜 엔진이 따로 필요합니까?",
         "판정 기준이 다르기 때문입니다. 개인은 HSKSwap 견적보다 나아야 하고, 기관은 서명한 단가 한도 · 허용 상대 · 만료 안이어야 합니다. 큰 주문은 풀이 얇아(100,000 WHSK 견적 차이 4.44%, 메인넷 읽기) 주문 노출을 줄이는 것도 필요합니다(가설)."),
        ("기관 정보는 비밀입니까?",
         "전용 서비스는 AES-256-GCM으로 저장하고 기관마다 자기 주문만 보게 합니다(모의 원장). 서버가 복호화해 계산하므로 FHE · TEE는 아니고, 정산 값은 체인에 공개됩니다. 테스트넷 133 정산에 쓴 주문장 경로는 암호화하지 않습니다."),
        ("자금 목표 기능은 무엇입니까?",
         "목표 금액과 기한을 넣으면 등록한 매도 주문으로 채울 수 있는지 계산해, 채움 가능 또는 부족액을 보여 주고 보유 하한은 지킵니다(모의 원장, 가상 주문)."),
        ("HTP나 HSP와 연결했습니까?",
         "아직 연결하지 않았습니다. 기관 컨트랙트는 테스트넷 133에서 정산 12건, 위반 5건 거부까지 했습니다. 연결에는 공식 권한, KYC · 적격성, 상품별 전송 · 상환 조건, 수탁 연동이 필요합니다."),
    ])),
    ("A3", qa_page("부록 3. 비용 · 수요 · 다음 단계", [
        ("어느 크기부터 이득입니까?",
         "백엔드는 80 WHSK 이상 주문만 받습니다. 손익분기는 포크 추정 약 65 WHSK이고, 포크에서 100 WHSK는 수수료를 내고도 사용자 각 +8,259 μUSDT였습니다. 메인넷 0.5 WHSK 건은 수수료를 받지 않은 시연입니다."),
        ("실제 수요가 있습니까?",
         "실제 빈도는 실제 주문으로만 알 수 있습니다. 그래서 잴 숫자와 중단 규칙을 먼저 공개하는 사전 등록 파일럿으로 잽니다. 과거 메인넷 기록 분석도 규칙을 먼저 등록한 뒤에 했습니다."),
        ("LP 수수료를 빼앗습니까?",
         "메인넷 10개월 기록에서 5분 안에 맞출 수 있던 물량은 봇 포함 거래량의 0.91%(상한)라 지금 흐름에서는 작습니다. 커지면 그 몫의 배분을 HSKSwap 팀과 함께 설계하자고 제안합니다. 남는 물량은 같은 tx에서 HSKSwap으로 갑니다."),
        ("수익과 수수료는?",
         "개선분 안에서, 서명한 상한 이하로만 받습니다. 지금은 가스 추정치만큼이고, 요율은 파일럿의 개선 분포를 보고 정합니다. 기관 실행 인프라 이용료는 검토안입니다."),
        ("파일럿은 어떻게 하고, 결과가 나쁘면?",
         "허용 지갑 목록과 금액 상한을 두고, 잴 숫자와 중단 규칙을 첫 주문 전에 공개합니다. 결과는 좋든 나쁘든 전부 공개합니다."),
        ("어디까지가 메인넷입니까?",
         "메인넷: 개인 정산 컨트랙트, 체결 1 · 거부 2, 풀 견적 읽기. 테스트넷 133: 개인 정산 22건 · 거부 4, 기관 정산 12건 · 거부 5, 데모. 포크: 일부 매칭, 크기별 경제성. 모의 원장: 기관 암호화 · 권한 · 한도 사이 가격 · 자금 목표. 향후: TWAP 조건, 워커 정산, 기관 인프라 연동."),
    ])),
]


# ====================================================================== build
NO_PAGE_NUM = {"01", "14"}  # cover and closing (dark slides) carry no page number
# accent line above each title: retail slides purple, institutional blue, shared slides purple -> blue
RETAIL_IDS = {"04", "05", "06", "07"}
INST_IDS = {"08"}


def section_of(sid):
    if sid in NO_PAGE_NUM:
        return None
    return RETAIL if sid in RETAIL_IDS else INST if sid in INST_IDS else "both"


def load_notes(path):
    notes, cur = {}, None
    if not os.path.exists(path):
        return notes
    for line in open(path, encoding="utf-8"):
        m = re.match(r"^##\s+(\S+)", line)
        if m:
            cur = m.group(1)
            notes[cur] = []
            continue
        if cur:
            notes[cur].append(line.rstrip("\n"))
    return {k: "\n".join(v).strip() for k, v in notes.items()}


def build(out, preview=None):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(K.W), Inches(K.H)
    blank = prs.slide_layouts[6]
    notes = load_notes(NOTES)
    log = Log()
    shot = Shot(log)
    for i, (sid, fn) in enumerate(SLIDES):
        sl = prs.slides.add_slide(blank)
        bg(sl)
        K.SECTION["bar"] = section_of(sid)
        before = len(log.items)
        fn(sl, log, shot)
        if sid not in NO_PAGE_NUM and not sid.startswith("A"):
            T(sl, R - 0.6, 7.0, 0.6, 0.25, str(i + 1), 10, color=FAINT, align="r")
        sl.notes_slide.notes_text_frame.text = notes.get(sid, "")
        for msg in log.items[before:]:
            print(f"[{sid}] {msg}")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    prs.core_properties.title = "HSK OptimalMarket"
    prs.save(out)
    print(f"{len(SLIDES)}장, 넘침 {len(log.items)}건 -> {os.path.relpath(out, REPO)}")
    if preview:
        render_preview(out, preview)
    return len(log.items)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--preview", metavar="DIR")
    a = ap.parse_args()
    sys.exit(1 if build(a.out, a.preview) else 0)


if __name__ == "__main__":
    main()
