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
from build_deck import REPO, Ctx, add_qr, add_shot, render_preview  # noqa: E402
from pitch_kit import *  # noqa: E402,F401,F403
import pitch_kit as K  # noqa: E402

OUT = os.path.join(REPO, "docs/demo-day/deck/hsk-optimalmarket-pitch.pptx")
NOTES = os.path.join(REPO, "docs/demo-day/deck/pitch-notes.md")
REPO_URL = "https://github.com/THISISMYCOSMOS/hsk-optimal-market"
CONTRACT = "0xeccf705833986F223C1F2B3a58b28205bab37C08"
CONTRACT_URL = f"https://hsk.blockscout.com/address/{CONTRACT}"
TX_SETTLED = "0x908cfb25"  # full hashes are in pitch-sources.md and the QR codes
TX = {
    "settled": "0x908cfb25e08486ff1a763aa0dd5f25e1007cf25834d205ef233d2dbe2f8a03f3",
    "quotechanged": "0x2d26e2572eb1d26e153aef8672ad9d76b477bcd43d07ab587cb116062bcb51e2",
    "notrade": "0x802e81ed8bd781c000f11b82d885a99b47698ac4429dcf8728e23f8b76e087d8",
}
TX_URL = "https://hsk.blockscout.com/tx/"


class Shot:
    """Screenshot helper bound to a temp dir (reuses build_deck.add_shot)."""

    def __init__(self, log):
        self.ctx = Ctx(None, log.items)

    def __call__(self, slide, path, x, y, w, h, cap="", crop=None, align="c"):
        add_shot(slide, self.ctx, (path, cap, crop), x, y, w, h, align)


# ====================================================================== main slides
def s01_cover(sl, log, shot):
    bg(sl, NAVY)
    T(sl, L, 1.0, 8, 0.4, "HashKey Chain Horizon Hackathon · Track 1 AI Agent Trading", 14, "SemiBold", "AFC0D2")
    T(sl, L, 2.25, 11, 1.1, "HSK OptimalMarket", 60, "Bold", WHITE)
    T(sl, L, 3.55, 11, 1.6, "Different Goals.\nSmarter Execution.", 36, "SemiBold", "C9C2FF", lnspc=1.15)
    T(sl, L, 6.55, 8, 0.35, "박성준, 정유진", 14, color="AFC0D2")


def s02_overview(sl, log, shot):
    title(sl, log, "하나의 플랫폼, 두 개의 실행 엔진", "개인은 거래비용을, 기관은 정보 보호와 금융 목적을 최적화합니다")
    # top: conversational AI
    box(sl, L, 1.85, CW, 0.75, fill=PANEL)
    T(sl, L, 1.85, CW, 0.75, "대화형 AI   ·   시장 조회 · 주문 의도 정리 · 계획 설명", 15, "SemiBold", INK, align="c", anchor="ctr")
    colw = (CW - 0.5) / 2
    for i, (name, eng, how, con, conb, col, tint) in enumerate([
        ("개인 Retail", "거래비용 최적화", "DEX · Direct · Hybrid 중 고르고\n가격과 수수료를 계산", "개인용 컨트랙트",
         "HSKSwap 견적 대비 개선 · 서명 조건 검사", RETAIL, RETAIL_T),
        ("기관 Institutional", "정보 보호 · 금융 목적 최적화", "비공개 주문을 맞추고\n실행 계획을 계산", "기관용 컨트랙트",
         "위임 서명 · 한도 · 상대방 · 만료 검사", INST, INST_T)]):
        x = L + i * (colw + 0.5)
        arrow(sl, x + colw / 2, 2.62, x + colw / 2, 2.95, SUB)
        box(sl, x, 2.98, colw, 1.75, fill=tint)
        (person if i == 0 else building)(sl, x + 0.3, 3.2, 0.55, col)
        T(sl, x + 1.05, 3.15, colw - 1.3, 0.4, name, 13, "SemiBold", col)
        T(sl, x + 1.05, 3.48, colw - 1.3, 0.45, eng, 20, "Bold", INK)
        T(sl, x + 1.05, 3.98, colw - 1.3, 0.7, how, 13, color=SUB)
        arrow(sl, x + colw / 2, 4.75, x + colw / 2, 5.08, col)
        box(sl, x, 5.1, colw, 0.82, fill=WHITE, line=col, lw=1.5)
        T(sl, x + 0.25, 5.16, colw - 0.5, 0.35, con, 14, "Bold", col)
        T(sl, x + 0.25, 5.5, colw - 0.5, 0.35, conb, 12.5, color=SUB)
        arrow(sl, x + colw / 2, 5.94, x + colw / 2, 6.22, SUB)
    box(sl, L, 6.25, CW, 0.55, fill=NAVY)
    T(sl, L, 6.25, CW, 0.55, "HashKey Chain  ·  검증과 정산", 14, "SemiBold", WHITE, align="c", anchor="ctr")


def s03_problem(sl, log, shot):
    title(sl, log, "반대 주문도 각자 풀 수수료를 냅니다", "같은 시각 파는 사람과 사는 사람이 따로 HSKSwap 풀을 거치면, 둘 다 0.30%를 냅니다")
    # left: before picture
    x0, y0 = L, 2.2
    box(sl, x0, y0, 5.6, 3.9, fill=PANEL)
    T(sl, x0 + 0.3, y0 + 0.25, 5, 0.35, "지금: 각자 풀로 갑니다", 15, "Bold", INK)
    person(sl, x0 + 0.45, y0 + 1.25, 0.6, RETAIL)
    T(sl, x0 + 0.05, y0 + 1.95, 1.4, 0.6, "판매자\n1,000 WHSK", 12, "SemiBold", INK, align="c")
    person(sl, x0 + 4.55, y0 + 1.25, 0.6, RETAIL)
    T(sl, x0 + 4.15, y0 + 1.95, 1.4, 0.6, "구매자\nUSDT", 12, "SemiBold", INK, align="c")
    pool(sl, x0 + 2.45, y0 + 1.2, 0.7, DEX)
    T(sl, x0 + 1.9, y0 + 1.95, 1.8, 0.35, "HSKSwap 풀", 12, "SemiBold", INK, align="c")
    arrow(sl, x0 + 1.15, y0 + 1.55, x0 + 2.35, y0 + 1.55, RETAIL, label="수수료 0.30%", lsize=11, lw=1.6)
    arrow(sl, x0 + 4.45, y0 + 1.55, x0 + 3.25, y0 + 1.55, RETAIL, label="수수료 0.30%", lsize=11, lw=1.6)
    T(sl, x0 + 0.3, y0 + 2.85, 5.0, 0.9, "두 주문은 서로의 상대방이 될 수 있지만,\n지금은 둘 다 풀에 수수료와 가격 영향을 냅니다.", 13, color=SUB)
    # right: real quote gap chart
    x1 = 6.75
    T(sl, x1, y0, 5.9, 0.35, "사는 값과 파는 값의 차이 (HSKSwap 견적)", 15, "Bold", INK)
    chip(sl, x1, y0 + 0.45, "메인넷 견적 · 읽기 전용", OK)
    bar_chart(sl, x1 - 0.1, y0 + 0.85, 5.95, 3.05, ["1,000 WHSK", "10,000 WHSK", "100,000 WHSK"],
              [0.64, 0.98, 4.44], RETAIL, fmt='0.00"%"', vmax=5.4)
    footer(sl, log, "HSKSwap QuoterV2 읽기 전용 견적, 체인 177. 매도 견적 블록 30,942,140, 매수 견적 블록 30,942,145(5블록 차). "
           "차이 전체가 절감액은 아닙니다. 가스와 서비스 비용을 빼야 합니다.", None)


def s04_modes(sl, log, shot):
    title(sl, log, "거래소가 아니라 체결 방식을 고릅니다", "주문이 들어온 순간의 반대 주문과 HSKSwap 견적을 비교해 셋 중 하나를 고릅니다")
    cw, gap, y = (CW - 0.6) / 3, 0.3, 1.95
    specs = [
        ("DEX", "직접 거래가 더 낫지 않을 때", "실행하지 않고 HSKSwap 견적만 보여 줍니다. 사용자가 HSKSwap에서 직접 거래합니다"),
        ("Direct", "반대 주문이 수량까지 맞을 때", "판매자와 구매자가 한 tx에서 직접 교환합니다. 메인넷에서 1건 정산했습니다"),
        ("Hybrid", "반대 주문이 일부만 맞을 때", "겹치는 만큼 직접, 남는 양은 같은 tx에서 HSKSwap으로. 메인넷 포크에서만 실행했습니다"),
    ]
    for i, (name, when, what) in enumerate(specs):
        x = L + i * (cw + gap)
        box(sl, x, y, cw, 4.55, fill=WHITE, line=LINE)
        box(sl, x, y, cw, 0.06, fill=RETAIL, radius=0)
        T(sl, x + 0.25, y + 0.22, cw - 0.5, 0.45, name, 22, "Bold", RETAIL)
        T(sl, x + 0.25, y + 0.72, cw - 0.5, 0.35, when, 13, "SemiBold", INK)
        dy = y + 1.35
        if name == "DEX":
            person(sl, x + 0.35, dy + 0.35, 0.55)
            T(sl, x + 0.1, dy + 0.95, 1.05, 0.3, "A", 12, "Bold", INK, align="c")
            pool(sl, x + cw - 1.0, dy + 0.35, 0.6)
            T(sl, x + cw - 1.3, dy + 0.95, 1.2, 0.3, "HSKSwap", 12, "Bold", INK, align="c")
            arrow(sl, x + 1.05, dy + 0.55, x + cw - 1.1, dy + 0.55, DEX, dash=True, label="사용자가 직접", lw=1.8)
            arrow(sl, x + cw - 1.1, dy + 0.8, x + 1.05, dy + 0.8, DEX, dash=True, label="견적만 안내", lside="below", lw=1.8)
        elif name == "Direct":
            person(sl, x + 0.35, dy + 0.35, 0.55)
            T(sl, x + 0.1, dy + 0.95, 1.05, 0.3, "A 판매", 12, "Bold", INK, align="c")
            person(sl, x + cw - 0.9, dy + 0.35, 0.55)
            T(sl, x + cw - 1.15, dy + 0.95, 1.05, 0.3, "B 구매", 12, "Bold", INK, align="c")
            arrow(sl, x + 1.05, dy + 0.55, x + cw - 1.05, dy + 0.55, RETAIL, label="1,000 WHSK", lw=1.8)
            arrow(sl, x + cw - 1.05, dy + 0.8, x + 1.05, dy + 0.8, OK, label="USDT", lside="below", lw=1.8)
        else:
            person(sl, x + 0.35, dy + 0.35, 0.55)
            T(sl, x + 0.1, dy + 0.95, 1.05, 0.3, "A 판매", 12, "Bold", INK, align="c")
            person(sl, x + cw - 0.9, dy - 0.05, 0.55)
            T(sl, x + cw - 1.15, dy + 0.52, 1.05, 0.3, "B 구매", 12, "Bold", INK, align="c")
            pool(sl, x + cw - 0.88, dy + 0.95, 0.5)
            T(sl, x + cw - 1.2, dy + 1.47, 1.15, 0.3, "HSKSwap", 12, "Bold", INK, align="c")
            arrow(sl, x + 1.05, dy + 0.5, x + cw - 1.05, dy + 0.2, RETAIL, label=None)
            T(sl, x + 1.2, dy - 0.05, 1.6, 0.3, "600 WHSK", 11, "SemiBold", RETAIL)
            arrow(sl, x + 1.05, dy + 0.75, x + cw - 1.0, dy + 1.2, DEX, label=None)
            T(sl, x + 1.2, dy + 1.05, 1.6, 0.3, "남은 400", 11, "SemiBold", DEX)
        T(sl, x + 0.25, y + 3.55, cw - 0.5, 0.8, what, 13, color=SUB)
    chip(sl, L, 6.6, "수량은 설명용 예시", SUB)
    footer(sl, log, "", None)


def s05_ai(sl, log, shot):
    title(sl, log, "체결 방식, 가격, 수수료를 함께 계산합니다", "실제 메인넷 정산 1건의 숫자입니다. 0.5 WHSK, 블록 30,985,843")
    # three zones row
    zw = (CW - 0.6) / 3
    for i, (k, v) in enumerate([("체결 방식", "상대 주문과 수량 조합을 탐색 (최대 7건)"),
                                ("가격", "양쪽 순개선이 같아지도록 나누는 규칙"),
                                ("수수료", "운영 가스만 회수, 서명한 상한 이하")]):
        x = L + i * (zw + 0.3)
        box(sl, x, 1.85, zw, 0.85, fill=RETAIL_T)
        T(sl, x + 0.25, 1.92, zw - 0.5, 0.35, k, 15, "Bold", RETAIL)
        T(sl, x + 0.25, 2.27, zw - 0.5, 0.35, v, 12.5, color=SUB)
    chip(sl, L, 3.05, "메인넷 실측 · μUSDT", OK)
    price_line(sl, 2.2, 4.35, 8.9, "39,480", "39,600", "39,720",
               "판매자가 HSKSwap에서 받을 값", "직접 체결가", "구매자가 HSKSwap에서 낼 값",
               gain_l="판매자 +120 (약 +0.30%)", gain_r="구매자 +120 (약 +0.30%)")
    T(sl, L, 5.75, CW, 0.7, "가운데에서 만나 두 사람이 똑같이 120씩 나아졌습니다. 이 건의 서비스 수수료는 0이었습니다.", 14, "SemiBold", INK, align="c")
    footer(sl, log, "tx 0x908cfb25…a03f3. 운영자 가스 0.3178 HSK(약 0.025 USDT)가 두 사람의 개선 합계보다 컸습니다. 제출 마감 뒤 팀 지갑끼리 한 거래입니다.", None)


def s06_retail_verify(sl, log, shot):
    title(sl, log, "AI가 계산하고, 체인이 다시 검사합니다", "정산 tx 안에서 컨트랙트가 HSKSwap 견적을 다시 읽고 조건을 확인합니다")
    y = 2.0
    steps = [("서명한 주문", "한도가격 · 최소 개선\n수수료 상한 · 만료"), ("엔진의 계획", "짝 · 수량 · 가격"),
             ("정산 컨트랙트", "HSKSwap 견적 재조회\n조건 검사")]
    bw = 2.05
    for i, (a, b) in enumerate(steps):
        x = L + i * (bw + 0.45)
        box(sl, x, y, bw, 1.35, fill=RETAIL_T if i < 2 else WHITE, line=None if i < 2 else RETAIL, lw=1.5)
        T(sl, x + 0.18, y + 0.15, bw - 0.36, 0.35, a, 14, "Bold", INK)
        T(sl, x + 0.18, y + 0.55, bw - 0.36, 0.7, b, 12, color=SUB)
        if i < 2:
            arrow(sl, x + bw + 0.04, y + 0.67, x + bw + 0.41, y + 0.67, SUB)
    # branch
    bx = L + 2 * (bw + 0.45) + bw / 2
    line(sl, bx, y + 1.37, bx, y + 1.75, SUB, 1.75)
    line(sl, L + 1.0, y + 1.75, L + 6.6, y + 1.75, SUB, 1.75)
    arrow(sl, L + 1.0, y + 1.75, L + 1.0, y + 2.1, OK)
    arrow(sl, L + 6.6, y + 1.75, L + 6.6, y + 2.1, BAD)
    box(sl, L, y + 2.12, 3.2, 1.25, fill=OK_T)
    check(sl, L + 0.2, y + 2.3, 0.34)
    T(sl, L + 0.65, y + 2.28, 2.4, 0.35, "모두 통과", 15, "Bold", OK)
    T(sl, L + 0.65, y + 2.65, 2.45, 0.65, "양쪽에 정산", 12.5, color=SUB)
    box(sl, L + 3.45, y + 2.12, 4.35, 1.25, fill=BAD_T)
    cross(sl, L + 3.65, y + 2.3, 0.34)
    T(sl, L + 4.1, y + 2.28, 3.6, 0.35, "하나라도 실패", 15, "Bold", BAD)
    T(sl, L + 4.1, y + 2.65, 3.6, 0.65, "견적이 바뀌면 전체 되돌림(QuoteChanged)\n개선이 모자라면 체결 없음(NoTrade)", 12, color=SUB)
    # numbers
    nx = 8.95
    box(sl, nx - 0.3, 1.85, R - nx + 0.3, 4.75, fill=PANEL)
    chip(sl, nx, 2.05, "테스트넷 133", INST)
    big(sl, nx, 2.45, 3.4, "22건", "개인 정산 성공", OK, 34)
    big(sl, nx + 1.85, 2.45, 1.8, "4 / 4", "위반 거부", BAD, 34)
    chip(sl, nx, 4.0, "메인넷 177", OK)
    big(sl, nx, 4.4, 1.8, "1건", "정산 성공", OK, 34)
    big(sl, nx + 1.85, 4.4, 1.8, "2건", "일부러 깬 조건 거부", BAD, 34)
    footer(sl, log, "이 보장은 직접·혼합 정산 경로의 것입니다. 일반 HSKSwap 경로에는 적용되지 않습니다. 되돌린 tx도 가스는 냅니다.", None)


def s12_demo(sl, log, shot):
    title(sl, log, "대화에서 온체인 정산까지, 실제 화면입니다", "데모 영상 100초. 화면마다 어느 환경인지 표시합니다")
    y = 1.85
    shots = [("docs/media/02-copilot-pool.png", "대화형 AI: 메인넷 풀 조회", "로컬 앱 · 메인넷 읽기", RETAIL, None),
             ("docs/media/01-receipt-133.png", "개인 정산 영수증", "테스트넷 133", RETAIL, (0.205, 0.02, 0.975, 0.79)),
             ("docs/media/08-institution-receipt.png", "기관 정산 영수증", "테스트넷 133", INST, (0.205, 0.30, 0.975, 0.98))]
    sw = (CW - 0.5) / 3
    for i, (path, cap, env, col, crop) in enumerate(shots):
        x = L + i * (sw + 0.25)
        shot(sl, path, x, y, sw, 2.6, "", crop)
        T(sl, x, y + 2.7, sw, 0.35, cap, 14, "Bold", INK)
        chip(sl, x, y + 3.08, env, col)
    # real video timeline (reports/optimarket-demo-133/Timeline.md)
    segs = [(0, 6.7, "문제", SUB), (6.7, 27.9, "AI 조회 · 주문 초안", RETAIL), (27.9, 33.6, "소량: DEX만", DEX),
            (33.6, 63.3, "개인 정산", RETAIL), (63.3, 77.1, "기관 주문", INST), (77.1, 92.1, "기관 정산", INST),
            (92.1, 100.1, "마무리", SUB)]
    ty, tw = 5.65, CW
    for a, b, lab, col in segs:
        x = L + tw * a / 100.1
        w = tw * (b - a) / 100.1
        box(sl, x + 0.02, ty, w - 0.04, 0.42, fill=col, radius=0.04)
        if w > 0.95:
            T(sl, x, ty, w, 0.42, lab, 11.5, "SemiBold", WHITE, align="c", anchor="ctr")
        else:
            T(sl, x - 0.4, ty + 0.46, w + 0.8, 0.3, lab, 10.5, "SemiBold", col, align="c")
        T(sl, x, ty - 0.3, 0.8, 0.25, f"{int(a // 60)}:{int(a % 60):02d}", 10, color=FAINT)
    footer(sl, log, "로컬 앱은 메인넷 HSKSwap을 읽기만 합니다. 정산은 테스트넷 133에서 팀 테스트 키로 운영 스크립트가 보냈습니다. "
           "영상 뒤 메인넷 정산 tx를 Blockscout에서 엽니다.", None)


def s15_ecosystem(sl, log, shot):
    title(sl, log, "HashKey 생태계 위의 거래 실행 계층", "기존 거래소와 기관 플랫폼을 대체하지 않고, 그 위에서 실행을 최적화합니다")
    cx = W / 2
    box(sl, cx - 3.2, 1.95, 6.4, 1.0, fill=NAVY)
    T(sl, cx - 3.2, 1.98, 6.4, 0.5, "HSK OptimalMarket", 20, "Bold", WHITE, align="c")
    T(sl, cx - 3.2, 2.45, 6.4, 0.4, "AI 실행 최적화 계층", 13, color="C9D3DE", align="c")
    # left: HSKSwap now (solid)
    lx, rx, yy, bw, bh = L + 0.3, R - 0.3 - 4.6, 3.75, 4.6, 1.6
    box(sl, lx, yy, bw, bh, fill=WHITE, line=RETAIL, lw=1.75)
    T(sl, lx + 0.25, yy + 0.18, bw - 0.5, 0.4, "HSKSwap", 18, "Bold", RETAIL)
    chip(sl, lx + bw - 0.25, yy + 0.2, "지금 사용", RETAIL, align="r")
    T(sl, lx + 0.25, yy + 0.65, bw - 0.5, 0.85, "풀 견적(QuoterV2)과 라우터를 그대로 씀\n기준 견적이자 남는 물량의 유동성", 13, color=SUB)
    box(sl, rx, yy, bw, bh, fill=WHITE, line=INST, lw=1.75, dash=True)
    T(sl, rx + 0.25, yy + 0.18, bw - 0.5, 0.4, "기관 금융 인프라", 18, "Bold", INST)
    chip(sl, rx + bw - 0.25, yy + 0.2, "향후 · 연동 안 됨", INST, align="r")
    T(sl, rx + 0.25, yy + 0.65, bw - 0.5, 0.85, "HIP · HTP · HSP, OTC, 토큰화 상품\n공식 권한을 얻은 뒤에만 연결", 13, color=SUB)
    line(sl, cx - 1.5, 2.97, lx + bw / 2, yy - 0.02, RETAIL, 2.0, tail="triangle")
    line(sl, cx + 1.5, 2.97, rx + bw / 2, yy - 0.02, INST, 2.0, dash=True, tail="triangle")
    box(sl, L, 5.95, CW, 0.6, fill=PANEL)
    T(sl, L, 5.95, CW, 0.6, "HashKey Chain  ·  정산과 기록", 14, "SemiBold", NAVY, align="c", anchor="ctr")
    line(sl, lx + bw / 2, yy + bh + 0.02, lx + bw / 2, 5.93, RETAIL, 1.5, tail="triangle")
    line(sl, rx + bw / 2, yy + bh + 0.02, rx + bw / 2, 5.93, INST, 1.5, dash=True, tail="triangle")
    footer(sl, log, "실선은 지금 쓰는 연결, 점선은 아직 없는 연결입니다. 직접 매칭은 LP 수수료를 줄일 수 있어, 새 주문 유입과 LP 배분을 함께 검증해야 합니다.", None)


def s16_roadmap(sl, log, shot):
    title(sl, log, "다음 단계: 실제 주문 흐름으로 검증합니다", "요청: HashKey 팀과 소규모 파일럿, 그리고 공식 기관 인프라 연동 논의")
    steps = [("1", "Technical Validation", "기술 검증", "개인 메인넷 소액 정산\n기관 테스트넷 위임 정산", "완료", OK),
             ("2", "Production Readiness", "운영 준비", "승인 뒤 워커 자동 제출\n운영 키 분리 · 가스 · 보안 검증", "다음", RETAIL),
             ("3", "Real Order Flow", "실제 주문", "소규모 파일럿\n매칭 빈도 · 경제성 · LP 배분", "요청", RETAIL),
             ("4", "Institutional Integration", "기관 연동", "HTP · HSP · 수탁 공식 권한\n적격성 · RWA 목적 최적화", "향후", INST)]
    bw, gap, y = (CW - 0.9) / 4, 0.3, 2.1
    line(sl, L + 0.3, y + 0.32, R - 0.3, y + 0.32, LINE, 2.0)
    for i, (n, en, ko, body, st, col) in enumerate(steps):
        x = L + i * (bw + gap)
        node(sl, x + 0.32, y + 0.32, 0.3, col, n)
        chip(sl, x + 0.8, y + 0.17, st, col)
        T(sl, x, y + 0.9, bw, 0.4, en, 17, "Bold", INK)
        T(sl, x, y + 1.3, bw, 0.35, ko, 13, "SemiBold", col)
        T(sl, x, y + 1.75, bw, 1.2, body, 13, color=SUB, lnspc=1.35)
    box(sl, L, 5.3, CW, 1.15, fill=RETAIL_T)
    T(sl, L + 0.35, 5.3, CW - 0.7, 1.15, "파일럿에서 잴 숫자와 기준은 첫 주문 전에 공개하고, 결과는 그대로 공개합니다.", 17, "Bold", NAVY, anchor="ctr")
    footer(sl, log, "", None)


def s17_closing(sl, log, shot):
    bg(sl, NAVY)
    T(sl, L, 1.3, 9, 2.0, "Intelligence Off-Chain.\nTrust On-Chain.", 46, "Bold", WHITE, lnspc=1.1)
    T(sl, L, 3.4, 7.2, 1.0, "계산은 오프체인 엔진이, 조건 검사는 온체인 컨트랙트가 합니다.", 17, color="C9D3DE")
    T(sl, L, 5.9, 6, 0.4, "HSK OptimalMarket", 16, "Bold", WHITE)
    T(sl, L, 6.3, 6, 0.4, "박성준, 정유진", 14, color="AFC0D2")
    for i, (url, cap) in enumerate([(REPO_URL, "GitHub 저장소"), (CONTRACT_URL, "메인넷 컨트랙트")]):
        x = 8.75 + i * 2.05
        box(sl, x - 0.08, 4.45, 1.76, 1.76, fill=WHITE, radius=0.06)
        add_qr(sl, url, x, 4.53, 1.6)
        T(sl, x - 0.2, 6.3, 2.0, 0.3, cap, 12, "SemiBold", "C9D3DE", align="c")


def s07_inst_market(sl, log, shot):
    title(sl, log, "기관은 가격만큼 정보와 조건이 중요합니다", "HashKey는 이미 기관용 발행·거래·정산 인프라를 운영합니다", accent_color=INST)
    # HashKey stack (no arrows: sources disagree on order)
    y = 1.9
    T(sl, L, y, 6, 0.35, "HashKey 기관 인프라", 14, "Bold", INST)
    chip(sl, L + 2.35, y + 0.02, "공개 자료", SUB)
    bw = (CW - 0.6) / 4
    for i, (k, v) in enumerate([("HIP", "발행"), ("HTP", "거래"), ("HSP", "결제 · 정산"), ("OTC Marketplace", "블록 거래 · 견적")]):
        x = L + i * (bw + 0.2)
        box(sl, x, y + 0.45, bw, 0.95, fill=INST_T)
        T(sl, x, y + 0.53, bw, 0.4, k, 17, "Bold", INST, align="c")
        T(sl, x, y + 0.93, bw, 0.35, v, 12.5, color=SUB, align="c")
    T(sl, L, y + 1.55, CW, 0.35, "토큰화 상품 예: GF Token(토큰화 증권, 전문투자자) · CPIC Estable MMF(토큰화 MMF, 전문투자자)", 12, color=SUB)
    # two problems
    py = 4.0
    pw = (CW - 0.4) / 2
    box(sl, L, py, pw, 2.45, fill=WHITE, line=LINE)
    lock(sl, L + 0.3, py + 0.3, 0.5, INST)
    T(sl, L + 1.0, py + 0.3, pw - 1.2, 0.4, "정보 노출", 19, "Bold", INK)
    T(sl, L + 1.0, py + 0.8, pw - 1.2, 1.5, "대량 주문, 한도가격, 보유 자산이 드러나면\n상대가 먼저 움직입니다", 14, color=SUB, lnspc=1.35)
    x2 = L + pw + 0.4
    box(sl, x2, py, pw, 2.45, fill=WHITE, line=LINE)
    building(sl, x2 + 0.3, py + 0.3, 0.5, INST)
    T(sl, x2 + 1.0, py + 0.3, pw - 1.2, 0.4, "실행 조건", 19, "Bold", INK)
    T(sl, x2 + 1.0, py + 0.8, pw - 1.2, 1.5, "허용 상대, 한도, 만기, 보유 하한, 상품별 전송·환매 제한을\n모두 지켜야 합니다", 14, color=SUB, lnspc=1.35)
    footer(sl, log, "HashKey 2026 중간 실적(HKEX 공시 2026-08-27), FY2025 실적(2026-03-27), PR Newswire(2025-03-23, 2025-06-27). "
           "개인 거래와 달리 기준은 HSKSwap 견적이 아니라 기관이 승인한 조건입니다.", None)


def s08_architecture(sl, log, shot):
    title(sl, log, "원본 주문은 오프체인에, 승인된 정산만 온체인에", "민감한 정보는 암호화해 보관하고, 체인에는 정산에 필요한 값만 올립니다", accent_color=INST)
    oy, oh = 1.8, 4.75
    ow = 7.3
    box(sl, L, oy, ow, oh, fill=INST_T)
    lock(sl, L + 0.25, oy + 0.2, 0.36, INST)
    T(sl, L + 0.75, oy + 0.2, 5, 0.4, "오프체인 · 기관 전용 서비스", 15, "Bold", INST)
    chip(sl, L + ow - 0.2, oy + 0.22, "구현 · 모의 원장", INST, fill=WHITE, align="r")
    ix, iw = L + 0.3, ow - 0.6
    box(sl, ix, oy + 0.8, iw, 0.62, fill=WHITE)
    T(sl, ix, oy + 0.8, iw, 0.62, "기관의 원본 주문 · 보유 자산 · 자금 목표", 14, "SemiBold", INK, align="c", anchor="ctr")
    arrow(sl, ix + iw / 2, oy + 1.44, ix + iw / 2, oy + 1.72, INST)
    hw = (iw - 0.25) / 2
    box(sl, ix, oy + 1.75, hw, 0.95, fill=WHITE)
    T(sl, ix + 0.2, oy + 1.82, hw - 0.4, 0.35, "암호화 저장", 14, "Bold", INK)
    T(sl, ix + 0.2, oy + 2.18, hw - 0.4, 0.4, "AES-256-GCM, 변조 감지", 12, color=SUB)
    box(sl, ix + hw + 0.25, oy + 1.75, hw, 0.95, fill=WHITE)
    T(sl, ix + hw + 0.45, oy + 1.82, hw - 0.4, 0.35, "접근 권한", 14, "Bold", INK)
    T(sl, ix + hw + 0.45, oy + 2.18, hw - 0.4, 0.4, "trader · viewer, 자기 주문만 조회", 12, color=SUB)
    arrow(sl, ix + iw / 2, oy + 2.72, ix + iw / 2, oy + 3.0, INST)
    box(sl, ix, oy + 3.03, iw, 0.85, fill=INST)
    T(sl, ix, oy + 3.08, iw, 0.4, "기관 최적화 엔진", 15, "Bold", WHITE, align="c")
    T(sl, ix, oy + 3.45, iw, 0.35, "상대 조합 (최대 4곳) · 한도 사이 가격 배분 · 자금 계획", 12, color="DCE6F0", align="c")
    T(sl, ix, oy + 4.0, iw, 0.6, "서버가 복호화해 계산합니다. FHE · TEE가 아니며, 완전한 익명성을 보장하지 않습니다.", 11.5, color=SUB, align="c")
    # boundary
    bx = L + ow + 0.15
    line(sl, bx + 0.6, oy, bx + 0.6, oy + oh, INST, 1.25, dash=True)
    arrow(sl, L + ow - 0.3, oy + 3.45, bx + 1.35, oy + 3.45, INST, dash=True, label="정산할 값만", lsize=11, lw=1.5)
    T(sl, bx + 0.25, oy + 3.75, 1.2, 0.5, "연결은\n향후", 10.5, "SemiBold", INST, align="c")
    # on-chain
    cx, cw2 = bx + 1.4, R - (bx + 1.4)
    box(sl, cx, oy, cw2, oh, fill=WHITE, line=OK, lw=1.5)
    T(sl, cx + 0.25, oy + 0.2, cw2 - 0.5, 0.4, "온체인", 15, "Bold", OK)
    chip(sl, cx + cw2 - 0.2, oy + 0.22, "테스트넷 133", OK, align="r")
    box(sl, cx + 0.25, oy + 0.8, cw2 - 0.5, 1.75, fill=NAVY)
    T(sl, cx + 0.45, oy + 0.92, cw2 - 0.9, 0.4, "기관 정산 컨트랙트", 15, "Bold", WHITE)
    T(sl, cx + 0.45, oy + 1.35, cw2 - 0.9, 1.1, "위임 서명 · 단가 한도\n수량 · 허용 상대 · 만료", 13, color="DCE6F0", lnspc=1.35)
    arrow(sl, cx + cw2 / 2, oy + 2.57, cx + cw2 / 2, oy + 2.95, OK)
    box(sl, cx + 0.25, oy + 2.98, cw2 - 0.5, 0.75, fill=OK_T)
    T(sl, cx + 0.25, oy + 2.98, cw2 - 0.5, 0.75, "자산 교환 정산", 14, "Bold", OK, align="c", anchor="ctr")
    footer(sl, log, "암호화·권한·조합은 기관 전용 서비스(모의 원장)에 구현·테스트되어 있습니다. 테스트넷 133 정산은 별도의 앱 주문장 경로이고, "
           "그 주문장은 암호화하지 않습니다. KYC·적격성·수탁 확인은 공식 연동 때 필요합니다.", None)


def s09_block(sl, log, shot):
    title(sl, log, "두 기관의 한도 사이에서 체결가를 찾습니다", "가상 주문 100 WETH. 개인과 같은 '양쪽 똑같이' 원리지만 기준은 HSKSwap이 아니라 각자의 한도입니다", accent_color=INST)
    y = 1.95
    cw2 = 3.4
    for i, (who, side, lim) in enumerate([("기관 A", "100 WETH 매도", "최소 2,990 USDT"), ("기관 B", "100 WETH 매수", "최대 3,010 USDT")]):
        x = L if i == 0 else R - cw2
        box(sl, x, y, cw2, 1.45, fill=INST_T)
        building(sl, x + 0.25, y + 0.25, 0.45, INST)
        T(sl, x + 0.9, y + 0.2, cw2 - 1.0, 0.35, who, 14, "Bold", INST)
        T(sl, x + 0.9, y + 0.55, cw2 - 1.0, 0.4, side, 17, "Bold", INK)
        T(sl, x + 0.9, y + 0.97, cw2 - 1.0, 0.35, "비공개 한도 " + lim, 12.5, color=SUB)
    cx = W / 2
    box(sl, cx - 1.6, y + 0.3, 3.2, 0.85, fill=INST)
    lock(sl, cx - 1.4, y + 0.48, 0.42, WHITE)
    T(sl, cx - 0.85, y + 0.3, 2.35, 0.85, "보호된 오프체인 엔진", 13.5, "Bold", WHITE, anchor="ctr")
    arrow(sl, L + cw2 + 0.05, y + 0.72, cx - 1.65, y + 0.72, INST)
    arrow(sl, R - cw2 - 0.05, y + 0.72, cx + 1.65, y + 0.72, INST)
    chip(sl, L, 3.85, "가상 시나리오", SUB)
    price_line(sl, 2.3, 4.95, 8.7, "2,990", "3,000 USDT", "3,010", "A의 최소 단가", "체결 단가", "B의 최대 단가",
               color=INST, gain_l="A: 한도보다 +1,000 USDT", gain_r="B: 한도보다 −1,000 USDT", gain_color=OK)
    footer(sl, log, "한도 대비 차이이지 시장 대비 절감이 아닙니다. 가격 규칙은 엔진(모의 원장)에서 1 WETH로 실행해 3,000.000000 USDT를 확인했습니다. "
           "테스트넷 133 실제 정산은 USD/HKD 테스트 토큰이었고, 먼저 들어온 호가 가격 7.80에 체결됐습니다.", None)


def s10_treasury(sl, log, shot):
    title(sl, log, "금융 목적을 실행 계획으로 바꿉니다", "예: 기한 안에 100,000 USDT를 지급해야 하는 기관", accent_color=INST)
    y = 1.9
    T(sl, L, y, 5.5, 0.35, "보유 자산 평가액", 14, "Bold", INK)
    chip(sl, L + 2.0, y + 0.02, "가상", SUB)
    bar_chart(sl, L - 0.1, y + 0.4, 5.6, 2.2, ["USDT", "WETH", "GF Token"], [40000, 60000, 100000], INST,
              fmt='#,##0', colors=[OK, INST, RETAIL], vmax=165000)
    # analysis steps
    sx = 6.3
    T(sl, sx, y, 6.3, 0.35, "엔진이 보는 조건", 14, "Bold", INK)
    for i, (k, v) in enumerate([("기한", "지급일까지 끝낼 수 있는가"), ("보유 하한", "남겨야 할 수량"), ("권한 · 환매", "팔거나 상환할 수 있는가"),
                                ("비용", "거래·전환 비용 후 순액")]):
        yy = y + 0.45 + i * 0.58
        box(sl, sx, yy, 6.3, 0.5, fill=PANEL)
        T(sl, sx + 0.2, yy, 1.6, 0.5, k, 13, "Bold", INST, anchor="ctr")
        T(sl, sx + 1.85, yy, 4.3, 0.5, v, 12.5, color=SUB, anchor="ctr")
    # composition bar (shapes so the future part can be dashed)
    by = 5.2
    T(sl, L, by - 0.42, 8, 0.35, "후보 계획: 100,000 USDT 만들기", 14, "Bold", INK)
    parts = [(40000, "기존 USDT 40,000", OK, False), (20000, "WETH 매도 20,000", INST, False),
             (40000, "GF Token 상환 40,000", RETAIL, True)]
    x = L
    for v, lab, col, fut in parts:
        w = CW * v / 100000
        if fut:
            box(sl, x + 0.02, by, w - 0.04, 0.7, fill=RETAIL_T, line=col, dash=True, radius=0.04, lw=1.5)
            T(sl, x, by, w, 0.7, lab + " · 향후", 13, "Bold", col, align="c", anchor="ctr")
        else:
            box(sl, x + 0.02, by, w - 0.04, 0.7, fill=col, radius=0.04)
            T(sl, x, by, w, 0.7, lab, 13, "Bold", WHITE, align="c", anchor="ctr")
        x += w
    T(sl, L, by + 0.82, CW, 0.5, "지금 구현: 목표 금액과 기한을 넣으면, 등록한 매도 주문으로 채울 수 있는지와 부족액을 모의 계산합니다.", 12.5, color=SUB)
    footer(sl, log, "보유액과 계획은 가상입니다. GF Token 상환, RWA 연동, 실제 지급은 구현하지 않았습니다(향후). "
           "GF Token은 GF Securities(HK)의 토큰화 증권으로 전문투자자 대상입니다.", None)


def s11_inst_verify(sl, log, shot):
    title(sl, log, "승인한 범위를 벗어난 기관 정산은 거부됩니다", "기관 컨트랙트는 기관이 서명한 위임서의 조건만 검사합니다. HSKSwap과 비교하지 않습니다", accent_color=INST)
    y = 1.95
    checks = [("위임 서명", "기관 키의 EIP-712 서명"), ("단가 한도", "체결마다 한도가격 이내"), ("수량", "합계가 서명 수량과 같음"),
              ("허용 상대", "목록에 있는 상대만"), ("만료", "기한이 지나면 거부")]
    for i, (k, v) in enumerate(checks):
        yy = y + i * 0.78
        box(sl, L, yy, 6.4, 0.66, fill=INST_T)
        T(sl, L + 0.25, yy, 1.7, 0.66, k, 14, "Bold", INST, anchor="ctr")
        T(sl, L + 2.0, yy, 4.2, 0.66, v, 13, color=SUB, anchor="ctr")
    nx = 7.6
    box(sl, nx - 0.3, 1.85, R - nx + 0.3, 4.75, fill=PANEL)
    chip(sl, nx, 2.05, "테스트넷 133", INST)
    big(sl, nx, 2.5, 2.4, "12건", "기관 정산 성공", OK, 40)
    big(sl, nx + 2.45, 2.5, 2.4, "5 / 5", "위반 정산 거부", BAD, 40)
    T(sl, nx, 4.2, 4.8, 0.35, "거부 사유", 12.5, "Bold", INK)
    reasons = ["Expired", "CounterpartyNotPermitted", "LimitPriceBreached", "Unauthorized", "InvalidBatch"]
    xx, yy = nx, 4.6
    for r in reasons:
        from build_deck import text_width
        wv = text_width(r, "Geist Mono", 11) + 0.3
        if xx + wv > R:
            xx, yy = nx, yy + 0.42
        box(sl, xx, yy, wv, 0.32, fill=BAD_T, radius=0.16)
        T(sl, xx, yy, wv, 0.32, "`" + r + "`", 11, "SemiBold", BAD, align="c", anchor="ctr")
        xx += wv + 0.12
    footer(sl, log, "기관 컨트랙트는 테스트넷 133에만 배포했습니다. 시험에서는 스크립트 하나가 운영자·기관·상대 키를 모두 썼고, 실제 기관 고객·HTP·RWA 거래는 없습니다.", None)


def s13_economics(sl, log, shot):
    title(sl, log, "수수료는 개선분 안에서만 받습니다", "지금 수수료는 운영 가스만 회수합니다. 요율은 정하지 않았습니다")
    y = 1.85
    cw2 = (CW - 0.4) / 2
    box(sl, L, y, cw2, 1.05, fill=WHITE, line=LINE)
    box(sl, L, y, cw2, 0.06, fill=RETAIL, radius=0)
    T(sl, L + 0.25, y + 0.15, cw2 - 0.5, 0.35, "개인: 개선분 기반 수수료", 14.5, "Bold", RETAIL)
    T(sl, L + 0.25, y + 0.52, cw2 - 0.5, 0.45, "서명한 상한 이하, 수수료 뒤에도 HSKSwap보다 나아야 체결", 12.5, color=SUB)
    box(sl, L + cw2 + 0.4, y, cw2, 1.05, fill=WHITE, line=INST, dash=True)
    T(sl, L + cw2 + 0.65, y + 0.15, cw2 - 0.5, 0.35, "기관: 실행 인프라 · API 이용료", 14.5, "Bold", INST)
    T(sl, L + cw2 + 0.65, y + 0.52, cw2 - 0.5, 0.45, "향후 검토안입니다. 매출 실적은 없습니다", 12.5, color=SUB)
    T(sl, L, 3.15, 8, 0.35, "크기별 개선액 나누기: 사용자 몫과 수수료", 14, "Bold", INK)
    chip(sl, L + 5.5, 3.17, "메인넷 실측 0.5 · 포크 100/1,000", OK)
    stacked_bars(sl, L - 0.1, 3.6, 8.6, 2.95, ["0.5 WHSK", "100 WHSK", "1,000 WHSK"],
                 [("사용자 개선, 양쪽 합", [100, 34.49, 93.71]), ("서비스 수수료", [0, 65.51, 6.29])],
                 [OK, RETAIL], fmt='0"%";;;', label_size=12.5)
    px = 9.15
    box(sl, px - 0.15, 3.15, R - px + 0.15, 3.4, fill=PANEL)
    T(sl, px + 0.1, 3.3, 3.3, 0.35, "운영자 손익 (가스 뒤)", 13, "Bold", INK)
    for i, (k, v, c) in enumerate([("0.5 WHSK", "−0.025 USDT", BAD), ("100 WHSK", "+0.0044 USDT", OK), ("1,000 WHSK", "+0.0035 USDT", OK)]):
        yy = 3.8 + i * 0.62
        T(sl, px + 0.1, yy, 1.4, 0.4, k, 12.5, "SemiBold", SUB, anchor="ctr")
        T(sl, px + 1.5, yy, 1.9, 0.4, v, 15, "Bold", c, anchor="ctr")
    T(sl, px + 0.1, 5.7, 3.3, 0.8, "손익분기 추정 약 65 WHSK(포크)", 12, "SemiBold", INK)
    footer(sl, log, "100 WHSK: 사용자 +8,259/+8,260, 수수료 31,373 μUSDT. 1,000 WHSK: 사용자 각 +237,029, 수수료 31,813 μUSDT. "
           "백엔드가 지금 받아 주는 최소 크기는 80 WHSK입니다(첫 가스 추정 때문).", None)


def s14_demand(sl, log, shot):
    title(sl, log, "실제 수요는 아직 증명하지 못했습니다", "분석 규칙을 먼저 커밋하고 10개월 HSKSwap 기록을 봤습니다. 그래서 파일럿을 요청합니다")
    y = 1.95
    chip(sl, L, y, "메인넷 10개월 · 사전 등록 분석", OK)
    cw2 = (CW - 0.9) / 4
    nums = [("386건", "봇 추정 주소를 뺀 스왑", "주소당 50건 미만 기준"), ("666 WHSK", "5분 안에 맞출 수 있던 물량", "10개월 합계, 상한"),
            ("0.41 USDT", "가스 뺀 절감", "10개월 합계, 상한"), ("0 이하", "최근 90일 절감", "상한 기준")]
    for i, (v, lab, sub) in enumerate(nums):
        x = L + i * (cw2 + 0.3)
        box(sl, x, y + 0.45, cw2, 1.85, fill=PANEL)
        big(sl, x + 0.22, y + 0.6, cw2 - 0.4, v, lab, RETAIL if i < 2 else BAD, 30, 13, sub)
    # 7-day concentration bar
    by = 4.75
    T(sl, L, by, 8, 0.35, "최근 7일 HSKSwap 스왑 668건 중 한 주소", 14, "Bold", INK)
    chip(sl, L + 4.35, by + 0.02, "사전 등록 아님", SUB)
    box(sl, L, by + 0.5, CW, 0.5, fill=PANEL, radius=0.05)
    box(sl, L, by + 0.5, CW * 0.963, 0.5, fill=DEX, radius=0.05)
    T(sl, L + 0.2, by + 0.5, 6, 0.5, "643건 (96.3%) · WHSK 거래량의 99.6%", 13, "Bold", WHITE, anchor="ctr")
    box(sl, L, 5.95, CW, 0.7, fill=RETAIL_T)
    T(sl, L + 0.3, 5.95, CW - 0.6, 0.7, "운영자가 손해 보지 않으려면 한 건에 약 65 WHSK가 필요한데, 10개월 동안 맞출 수 있던 물량이 모두 합쳐 666 WHSK였습니다.",
      14, "SemiBold", NAVY, anchor="ctr")
    footer(sl, log, "모두 스왑 기록에서 낸 추정 상한이지 실제 주문 매칭 실적이 아닙니다. 666 WHSK 중 591이 한 쌍의 주소에서 나왔습니다. 65 WHSK는 포크 측정에서 낸 추정입니다.", None)


def b_evidence(sl, log, shot):
    title(sl, log, "메인넷 기록 3건: 체결 1, 거부 2", "같은 메인넷 컨트랙트입니다. QR로 Blockscout에서 바로 확인할 수 있습니다", accent_color=OK)
    T(sl, L, 0.2, 3, 0.25, "Q&A 백업", 10.5, "SemiBold", FAINT)
    cards = [("체결", "+120 μUSDT", "판매자와 구매자 모두 HSKSwap 견적보다 나음", "블록 30,985,843 · status 1", TX["settled"], OK, OK_T),
             ("거부", "QuoteChanged", "기준 견적을 1 μUSDT 높게 넣자 정산 전체를 되돌림", "블록 30,987,306 · status 0", TX["quotechanged"], BAD, BAD_T),
             ("거부", "NoTrade", "개선 약 120 μUSDT가 서명한 최소 1 USDT에 못 미쳐 토큰 이동 없음", "블록 30,987,291 · Transfer 0건", TX["notrade"], BAD, BAD_T)]
    cw2 = (CW - 0.6) / 3
    for i, (kind, val, desc, meta, tx, col, tint) in enumerate(cards):
        x = L + i * (cw2 + 0.3)
        box(sl, x, 1.85, cw2, 4.65, fill=tint)
        T(sl, x + 0.25, 2.0, cw2 - 0.5, 0.3, kind, 13, "Bold", col)
        T(sl, x + 0.25, 2.3, cw2 - 0.5, 0.5, val, 24, "Bold", INK)
        T(sl, x + 0.25, 2.95, cw2 - 0.5, 0.9, desc, 13, color=SUB, lnspc=1.3)
        T(sl, x + 0.25, 3.85, cw2 - 0.5, 0.3, meta, 12, "SemiBold", INK)
        T(sl, x + 0.25, 4.15, cw2 - 0.5, 0.3, f"`{tx[:10]}…{tx[-5:]}`", 11.5, color=SUB)
        box(sl, x + cw2 / 2 - 0.85, 4.55, 1.7, 1.7, fill=WHITE, radius=0.06)
        add_qr(sl, TX_URL + tx, x + cw2 / 2 - 0.78, 4.62, 1.56)
    footer(sl, log, f"컨트랙트 `{CONTRACT[:10]}…{CONTRACT[-4:]}`. 세 tx 모두 팀이 만든 조건이고, 제출 마감 뒤 0.5 WHSK로 보냈습니다. 체결 건은 운영자 가스가 개선 합계보다 컸습니다.", None)


# ====================================================================== backup (Q&A)
def qa(question, rows, source="", shots=()):
    """Backup slide: question as title, label | answer rows, optional screenshots on the right."""
    def fn(sl, log, shot):
        title(sl, log, question, None, accent_color=INST)
        T(sl, L, 0.2, 3, 0.25, "Q&A 백업", 10.5, "SemiBold", FAINT)
        tw = 7.3 if shots else CW
        y = 1.45
        avail = 6.75 - y
        lab_w = 1.9
        size = 15.5
        while size > 12:
            hs = [max(need_h(a, tw - lab_w - 0.2, size, lnspc=1.3), 0.36) + 0.34 for _, a in rows]
            if sum(hs) <= avail:
                break
            size -= 1
        for (lab, ans), hh in zip(rows, hs):
            line(sl, L, y, L + tw, y, LINE, 0.75)
            T(sl, L, y + 0.16, lab_w - 0.1, 0.5, lab, 13.5, "Bold", INST)
            log.fit(sl, L + lab_w, y + 0.16, tw - lab_w, hh - 0.2, ans, (size, size - 1, 11.5), what=f"Q '{lab}'", lnspc=1.3)
            y += hh
        if shots:
            sy = 1.45
            sh = (6.6 - sy) / len(shots)
            for path, cap, crop in shots:
                shot(sl, path, 8.3, sy, R - 8.3, sh - 0.1, cap, crop)
                sy += sh
        footer(sl, log, source, None)
    return fn


def qa_page(page_title, items, source=""):
    """Appendix page: several questions per page. items = [(question, answer)], two columns, top to bottom."""
    def fn(sl, log, shot):
        title(sl, log, page_title, None, accent_color=INST)
        T(sl, L, 0.2, 3, 0.25, "부록 · 예상 질문", 10.5, "SemiBold", FAINT)
        cols = 2
        gap = 0.45
        cw = (CW - gap) / cols
        per = (len(items) + 1) // 2
        top, bottom = 1.45, 6.8
        for c in range(cols):
            chunk = items[c * per:(c + 1) * per]
            if not chunk:
                continue
            x = L + c * (cw + gap)
            size = 13
            while size > 10.5:
                hs = [need_h(q, cw, size, "Bold", lnspc=1.2) + need_h(a, cw, size - 0.5, lnspc=1.25) + 0.32 for q, a in chunk]
                if sum(hs) <= bottom - top:
                    break
                size -= 0.5
            y = top
            for (q, a), hh in zip(chunk, hs):
                line(sl, x, y, x + cw, y, LINE, 0.75)
                qh = need_h(q, cw, size, "Bold", lnspc=1.2)
                T(sl, x, y + 0.1, cw, qh, q, size, "Bold", INST, lnspc=1.2)
                log.fit(sl, x, y + 0.1 + qh + 0.04, cw, hh - qh - 0.2, a, (size - 0.5, size - 1, 10), color=INK,
                        what=f"Q '{q[:12]}'", lnspc=1.25)
                y += hh
        footer(sl, log, source, None)
    return fn


SLIDES = [
    ("01", s01_cover),
    ("02", s02_overview),
    ("03", s03_problem),
    ("04", s04_modes),
    ("05", s05_ai),
    ("06", s06_retail_verify),
    ("07", s07_inst_market),
    ("08", s08_architecture),
    ("09", s09_block),
    ("10", s10_treasury),
    ("11", s11_inst_verify),
    ("12", s12_demo),
    ("13", s13_economics),
    ("14", s14_demand),
    ("15", s15_ecosystem),
    ("16", s16_roadmap),
    ("17", s17_closing),
    ("Q1", b_evidence),
    ("Q2", qa("메인넷 1건이 무엇을 증명합니까?", [
        ("증명하는 것", "소스가 검증된 메인넷 컨트랙트가 정산 블록에서 HSKSwap 견적을 다시 계산했고, 양쪽 모두 나을 때만 체결했습니다."),
        ("증명하지 않는 것", "경제성과 수요입니다. 팀 지갑끼리, 제출 마감 뒤, 0.5 WHSK였고 운영자 가스 약 0.025 USDT가 개선 합계 240 μUSDT보다 컸습니다."),
        ("1차 실패", "준비 단계에서 견적 수집 시간이 모자라 20번 모두 QUOTE_WINDOW_EXPIRED로 멈췄고 tx는 보내지 않았습니다."),
        ("2차 성공", "규칙을 먼저 커밋하고 허용 지연 8블록, 견적 창 8초로 바꿔 보냈습니다. 같은 설정을 포크에서 먼저 확인했습니다."),
        ("거부 2건", "같은 컨트랙트에서 견적을 1 μUSDT 바꾸면 QuoteChanged로 전부 되돌리고, 최소 개선에 못 미치면 NoTrade로 토큰이 움직이지 않았습니다."),
    ], "docs/demo-day/mainnet-settlement-preregistration.md, reports/dual-market/mainnet-refusal-records-live-20261204.json")),
    ("Q3", qa("기준 견적을 조작하면 보장이 의미 없지 않습니까?", [
        ("막는 것", "계획 뒤에 풀이 움직이면 정산 tx 안에서 다시 읽은 견적이 달라져 정산 전체가 되돌려집니다(QuoteChanged)."),
        ("못 막는 것", "계획 전에 누가 풀을 움직이면 기준 견적도 함께 움직입니다."),
        ("남는 보장", "그래도 서명한 한도가격과 최소 개선 아래로는 체결되지 않습니다. 운영자는 서명 범위 밖으로 자금을 옮길 수 없습니다."),
        ("다음 개선", "시간가중평균가(TWAP)와의 차이 한도를 정산 조건에 넣는 것입니다."),
    ], "contracts/src/QuotedRetailSettlement.sol:25, contracts/src/Settlement.sol:135, 176-177")),
    ("Q4", qa("CoW Protocol과 무엇이 다릅니까?", [
        ("같은 점", "반대 주문을 직접 맞추고 남는 양을 DEX로 보내는 원리는 이미 있습니다."),
        ("다른 점", "HashKey Chain의 HSKSwap 견적을 정산 tx 안에서 다시 읽어 양쪽 개선을 컨트랙트가 검사합니다. 자연어 주문 도우미와 기관 위임 정산을 같은 플랫폼에 둡니다."),
        ("솔직한 한계", "솔버 경쟁이나 배치 경매는 없습니다. 주문이 적은 체인에서 작은 규모로 시작합니다."),
    ])),
    ("Q5", qa("AI 트랙인데 AI가 하는 일이 뭡니까?", [
        ("언어 모델", "자연어 주문을 이해하고, 시장을 조회하고, 계획을 설명합니다. 로컬 모델이고 서명 키와 전송 도구가 없습니다."),
        ("최적화 엔진", "상대 주문과 수량 조합 탐색, 가격 배분, 수수료 계산은 결정론적 코드가 합니다."),
        ("컨트랙트", "서명한 조건과 HSKSwap 견적 대비 개선을 체인이 검사합니다."),
        ("확인", "서명·전송 요청 29건(문장 18종) 모두 거부, 허용 확인 10건. 도구는 11개이고 질문마다 서버가 일부만 엽니다."),
    ], "backend/app/agent/orchestrator.py, backend/app/economics/bounds.py, backend/tests")),
    ("Q6", qa("가격은 개인과 기관이 같은 방식으로 정합니까?", [
        ("공통 원리", "두 사람이 받아들일 수 있는 범위 안에서 이득을 똑같이 나눕니다."),
        ("개인", "기준은 각자의 HSKSwap 견적입니다. 수수료 뒤 순개선이 같아지게 나눕니다. 메인넷 건은 39,480과 39,720의 가운데 39,600이었습니다."),
        ("기관", "기준은 각자의 서명 한도입니다. 전용 서비스(모의 원장)에서 한도 사이 잉여를 똑같이 나눕니다."),
        ("133 기관 정산", "앱 주문장 경로라 먼저 들어온 호가 가격(7.80 HKD)에 체결됐습니다. 한도 사이 배분은 아직 온체인 경로에 연결하지 않았습니다."),
    ], "backend/app/economics/bounds.py, backend/app/institutional/book.py, backend/app/institutional/shared_book.py")),
    ("Q7", qa("기관 정보는 완전히 비밀입니까?", [
        ("되는 것", "기관 전용 서비스는 주문·잔액·체결을 AES-256-GCM으로 암호화해 저장하고, 토큰별 역할로 자기 주문만 보게 합니다."),
        ("안 되는 것", "서버는 복호화해 평문으로 계산합니다. FHE·TEE가 아닙니다. 체인에 올린 정산 값은 공개됩니다."),
        ("주의", "테스트넷 133 정산에 쓴 앱 주문장 경로는 암호화하지 않습니다. 두 경로를 잇는 일은 향후 작업입니다."),
    ], "backend/app/institutional/book.py:61-115, service.py:120-180, backend/tests/test_institution_service.py")),
    ("Q8", qa("HTP나 HSP에 이미 연결했습니까?", [
        ("아니요", "HashKey 기관 인프라(HIP·HTP·HSP·OTC) 연동은 없습니다. HashKey Exchange 공개 시세만 읽습니다."),
        ("지금 있는 것", "기관 정산 컨트랙트와 테스트넷 133 정산 12건, 위반 거부 5건입니다. 메인넷 배포는 없습니다."),
        ("필요한 것", "공식 권한, KYC·적격성 확인, 상품별 전송·상환 조건, 수탁 연동입니다."),
    ], "backend/app/institutional/demo.py:1, routing.py:84, config 기관 메인넷 비활성")),
    ("Q9", qa("거래량이 적은데 경제성이 있습니까?", [
        ("확인한 것", "포크에서 100 WHSK와 1,000 WHSK는 사용자 양쪽이 나아지고 운영자도 가스를 회수했습니다."),
        ("확인 못 한 것", "반복되는 실제 수요입니다. 10개월 기록에서 5분 안에 맞출 수 있던 물량은 합계 666 WHSK(상한)였습니다."),
        ("그래서", "파일럿에서 실제 주문을 모아 매칭 빈도를 잽니다. 잴 숫자와 기준은 첫 주문 전에 공개합니다."),
    ], "docs/demo-day/mainnet-settlement-rehearsal.md, docs/demo-day/matching-frequency-preregistration.md")),
    ("Q10", qa("손실이 절대 없다는 뜻입니까?", [
        ("아니요", "투자 손실을 막는 시스템이 아닙니다. 가격이 오르내리는 위험은 그대로입니다."),
        ("보장하는 것", "직접·혼합 정산에서 HSKSwap 견적보다 나쁘게 체결되지 않고, 서명한 한도·수수료 상한을 넘지 않는 것입니다."),
        ("남는 비용", "되돌려진 tx의 가스와 운영자 손실은 생길 수 있습니다. 일반 HSKSwap 경로에는 이 보장이 없습니다."),
    ])),
    ("Q11", qa("Hybrid와 테스트 수치는 어디서 확인했습니까?", [
        ("Hybrid", "메인넷 포크에서만 실행했습니다. 테스트넷 133에서는 엔진이 비경제적이라고 거절했고, 메인넷에서는 실행하지 않았습니다."),
        ("테스트 516개", "pytest 407, Solidity 54, Playwright 45, 메인넷 포크 10. 실패 0은 테스트 실행 기록 문서 기준입니다."),
        ("133 정산", "개인 22건(모두 직접 체결), 기관 12건. 위반 거부 9건: 개인 4(QuoteChanged, InvalidSignature, InactiveOrder, FeeLimit), 기관 5."),
    ], "reports/dual-market/retail-authorized-fork.json, docs/demo-day/test-run-20261204.md, README.md:27-31")),
]


# ====================================================================== build
NO_PAGE_NUM = {"01", "END"}  # cover and closing (dark slides) carry no page number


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
        before = len(log.items)
        fn(sl, log, shot)
        if sid not in NO_PAGE_NUM:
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
