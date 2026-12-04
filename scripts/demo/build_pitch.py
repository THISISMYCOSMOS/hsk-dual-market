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
TX_SETTLED = "0x908cfb25"  # full hashes are in pitch-sources.md and the QR codes
TX = {
    "settled": "0x908cfb25e08486ff1a763aa0dd5f25e1007cf25834d205ef233d2dbe2f8a03f3",
    "quotechanged": "0x2d26e2572eb1d26e153aef8672ad9d76b477bcd43d07ab587cb116062bcb51e2",
    "notrade": "0x802e81ed8bd781c000f11b82d885a99b47698ac4429dcf8728e23f8b76e087d8",
}
TX_URL = "https://hsk.blockscout.com/tx/"
# runtime code hash of the mainnet contract; matchesBuild=true (reports/dual-market/mainnet-settlement-live-20261204-attempt2.json:9-12)
CODE_HASH = "0x20a7dea070f41dbc84a0c9cabb47261400c14d9625a6a4e3eeebf3aa91dc1c63"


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
    T(sl, L, 5.3, 11, 0.5, "개인과 기관의 목적에 맞는 체결 계획을 계산하고, 조건은 HashKey Chain이 검사합니다", 17, color="DCE6F0")
    T(sl, L, 6.55, 8, 0.35, "박성준, 정유진", 14, color="AFC0D2")


def s02_overview(sl, log, shot):
    title(sl, log, "하나의 플랫폼, 두 개의 실행 엔진", "개인은 거래비용을, 기관은 정보 보호와 금융 목적을 최적화합니다")
    # top: conversational AI
    box(sl, L, 1.85, CW, 0.75, fill=PANEL)
    T(sl, L, 1.85, CW, 0.75, "대화형 AI   ·   시장 조회 · 주문 의도 정리 · 계획 설명", 15, "SemiBold", INK, align="c", anchor="ctr")
    colw = (CW - 0.5) / 2
    for i, (name, eng, how, con, conb, col, tint) in enumerate([
        ("개인 Retail", "거래비용 최적화", "반대 주문을 직접 맞추고\n가격과 수수료를 계산", "개인용 컨트랙트",
         "비교 기준: 각자의 HSKSwap 견적보다 나아야 체결", RETAIL, RETAIL_T),
        ("기관 Institutional", "정보 보호 · 금융 목적 최적화", "비공개 주문을 맞추고\n실행 계획을 계산", "기관용 컨트랙트",
         "비교 기준: 기관이 서명한 한도 안이어야 체결", INST, INST_T)]):
        x = L + i * (colw + 0.5)
        arrow(sl, x + colw / 2, 2.62, x + colw / 2, 2.95, SUB)
        box(sl, x, 2.98, colw, 1.75, fill=tint)
        (person if i == 0 else building)(sl, x + 0.3, 3.2, 0.55, col)
        T(sl, x + 1.05, 3.15, colw - 1.3, 0.4, name, 13, "SemiBold", col)
        chip(sl, x + colw - 0.2, 3.17, ("메인넷 정산 1 · 거부 2" if i == 0 else "테스트넷 133 · 모의 원장"), OK if i == 0 else INST,
             fill=WHITE, align="r")
        T(sl, x + 1.05, 3.48, colw - 1.3, 0.45, eng, 20, "Bold", INK)
        T(sl, x + 1.05, 3.98, colw - 1.3, 0.7, how, 13, color=SUB)
        arrow(sl, x + colw / 2, 4.75, x + colw / 2, 5.08, col)
        key = POINT if i == 0 else col
        box(sl, x, 5.1, colw, 0.82, fill=POINT_T if i == 0 else WHITE, line=key, lw=1.5)
        T(sl, x + 0.25, 5.16, colw - 0.5, 0.35, con, 14, "Bold", key)
        T(sl, x + 0.25, 5.5, colw - 0.5, 0.35, conb, 12.5, color=SUB)
        arrow(sl, x + colw / 2, 5.94, x + colw / 2, 6.22, SUB)
    gbox(sl, L, 6.25, CW, 0.55)
    T(sl, L, 6.25, CW, 0.55, "HashKey Chain  ·  검증과 정산", 14, "SemiBold", WHITE, align="c", anchor="ctr")


def s03_problem(sl, log, shot):
    title(sl, log, "반대 주문도 각자 풀 수수료를 냅니다", "같은 시각 파는 사람과 사는 사람이 따로 HSKSwap 풀을 거치면, 둘 다 0.30%를 냅니다")
    # left: before picture
    x0, y0 = L, 2.2
    box(sl, x0, y0, 5.6, 3.8, fill=PANEL)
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
    bar_chart(sl, x1 - 0.1, y0 + 0.8, 5.95, 3.0, ["1,000 WHSK", "10,000 WHSK", "100,000 WHSK"],
              [0.64, 0.98, 4.44], RETAIL, fmt='0.00"%"', vmax=5.4)
    box(sl, L, 6.25, CW, 0.6, fill=RETAIL_T)
    T(sl, L + 0.3, 6.25, CW - 0.6, 0.6, "1,000 WHSK만 해도 사는 값과 파는 값이 0.514 USDT 벌어지고, 주문이 클수록 차이가 커집니다", 14.5, "SemiBold", NAVY, anchor="ctr")
    footer(sl, log, "HSKSwap QuoterV2 읽기 전용 견적(블록 30,942,140과 30,942,145). 차이 전체가 절감액은 아닙니다. 가스와 서비스 비용을 빼야 합니다.", None)



def s05_price(sl, log, shot):
    title(sl, log, "가운데에서 만나 둘 다 120씩 나아졌습니다", "실제 메인넷 정산 1건입니다. 0.5 WHSK, 블록 30,985,843")
    chip(sl, L, 2.0, "메인넷 실측 · μUSDT", OK)
    price_line(sl, 2.2, 3.7, 8.9, "39,480", "39,600", "39,720",
               "판매자가 HSKSwap에서 받을 값", "직접 체결가", "구매자가 HSKSwap에서 낼 값",
               color=POINT, gain_l="판매자 +120 (약 +0.30%)", gain_r="구매자 +120 (약 +0.30%)", gain_color=POINT)
    box(sl, L, 5.2, CW, 1.2, fill=PANEL)
    for i, (k, v) in enumerate([("탐색", "상대 주문과 수량 조합 (최대 7건)"), ("가격", "양쪽 순개선이 같아지게 나누는 규칙"),
                                ("수수료", "가스 추정치만큼, 서명한 상한 이하")]):
        x = L + 0.3 + i * (CW - 0.6) / 3
        T(sl, x, 5.35, 3.6, 0.35, k, 14, "Bold", RETAIL)
        T(sl, x, 5.72, 3.7, 0.5, v, 13, color=SUB)
    footer(sl, log, "tx 0x908cfb25…a03f3. 이 건의 수수료는 0이었고, 운영자 가스 약 0.025 USDT가 두 사람의 개선 합계보다 컸습니다.", None)

def s12_demo(sl, log, shot):
    title(sl, log, "대화에서 온체인 정산까지, 실제 화면입니다", "데모 영상 100초. 아래 띠는 장면마다의 실행 환경입니다")
    y = 1.85
    shots = [("docs/media/02-copilot-pool.png", "대화형 AI: 메인넷 풀 조회", "로컬 모의 엔진 · 풀만 메인넷 읽기", RETAIL, None),
             ("docs/media/01-receipt-133.png", "개인 정산 영수증", "테스트넷 133", RETAIL, (0.205, 0.02, 0.975, 0.79)),
             ("docs/media/08-institution-receipt.png", "기관 정산 영수증(이전 tx)", "테스트넷 133", INST, (0.205, 0.30, 0.975, 0.98))]
    sw = (CW - 0.5) / 3
    for i, (path, cap, env, col, crop) in enumerate(shots):
        x = L + i * (sw + 0.25)
        shot(sl, path, x, y, sw, 2.2, "", crop)
        T(sl, x, y + 2.3, sw, 0.35, cap, 14, "Bold", INK)
        chip(sl, x, y + 2.68, env, col)
    # real video timeline (reports/optimarket-demo-133/Timeline.md)
    segs = [(0, 6.7, "문제", SUB), (6.7, 27.9, "AI 조회 · 주문 초안", RETAIL), (27.9, 33.6, "소량: 견적만", DEX),
            (33.6, 63.3, "개인 정산", RETAIL), (63.3, 77.1, "기관 주문", INST), (77.1, 92.1, "기관 정산", INST),
            (92.1, 100.1, "마무리", SUB)]
    ty, tw = 5.35, CW
    for a, b, lab, col in segs:
        x = L + tw * a / 100.1
        w = tw * (b - a) / 100.1
        box(sl, x + 0.02, ty, w - 0.04, 0.42, fill=col, radius=0.04)
        if w > 0.95:
            T(sl, x, ty, w, 0.42, lab, 11.5, "SemiBold", WHITE, align="c", anchor="ctr")
        else:
            T(sl, x - 0.4, ty + 0.46, w + 0.8, 0.3, lab, 10.5, "SemiBold", col, align="c")
        if a in (0, 33.6, 63.3, 77.1):
            T(sl, x, ty - 0.3, 0.8, 0.25, f"{int(a // 60)}:{int(a % 60):02d}", 10, color=FAINT)
    env = [(0, 33.6, "로컬 모의 엔진 · 풀만 메인넷", PANEL, SUB), (33.6, 63.3, "테스트넷 133", "D5DEE8", INK),
           (63.3, 77.1, "로컬 기관 주문장", PANEL, SUB), (77.1, 100.1, "테스트넷 133", "D5DEE8", INK)]
    ey = ty + 0.85
    T(sl, L, ey - 0.02, 0.7, 0.4, "환경", 11, "Bold", SUB, anchor="ctr")
    for a, b, lab, fill, col in env:
        x = L + 0.7 + (tw - 0.7) * a / 100.1
        w = (tw - 0.7) * (b - a) / 100.1
        box(sl, x + 0.02, ey, w - 0.04, 0.36, fill=fill, radius=0.04)
        T(sl, x, ey, w, 0.36, lab, 11, "SemiBold", col, align="c", anchor="ctr")
    footer(sl, log, "영상 속 +2.4%, −2.2%는 테스트넷 풀 기준입니다. 정산 tx는 팀 테스트 키로 운영 스크립트가 보냈습니다.", None)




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
    line(sl, bx + 1.15, oy, bx + 1.15, oy + oh, INST, 1.25, dash=True)
    arrow(sl, L + ow - 0.3, oy + 3.45, bx + 1.35, oy + 3.45, INST, dash=True, label="정산할 값만", lsize=11, lw=1.5)
    T(sl, bx - 0.1, oy + 3.75, 1.15, 0.5, "연결은\n향후", 10.5, "SemiBold", INST, align="c")
    # on-chain
    cx, cw2 = bx + 1.4, R - (bx + 1.4)
    box(sl, cx, oy, cw2, oh, fill=WHITE, line=SLATE, lw=1.5)
    T(sl, cx + 0.25, oy + 0.2, cw2 - 0.5, 0.4, "온체인", 15, "Bold", SLATE)
    chip(sl, cx + cw2 - 0.2, oy + 0.22, "테스트넷 133", OK, align="r")
    box(sl, cx + 0.25, oy + 0.8, cw2 - 0.5, 1.75, fill=NAVY)
    T(sl, cx + 0.45, oy + 0.92, cw2 - 0.9, 0.4, "기관 정산 컨트랙트", 15, "Bold", WHITE)
    T(sl, cx + 0.45, oy + 1.35, cw2 - 0.9, 1.1, "위임 서명 · 단가 한도\n수량 · 허용 상대 · 만료", 13, color="DCE6F0", lnspc=1.35)
    arrow(sl, cx + cw2 / 2, oy + 2.57, cx + cw2 / 2, oy + 2.95, SLATE)
    box(sl, cx + 0.25, oy + 2.98, cw2 - 0.5, 0.75, fill=PANEL)
    T(sl, cx + 0.25, oy + 2.98, cw2 - 0.5, 0.75, "자산 교환 정산", 14, "Bold", INK, align="c", anchor="ctr")
    footer(sl, log, "암호화·권한·조합은 모의 원장에 구현·테스트. 테스트넷 133 정산은 암호화하지 않는 별도 주문장 경로입니다.", None)








# ====================================================================== 12-minute structure (old deck + plan)
def s04_match(sl, log, shot):
    title(sl, log, "반대 주문끼리 맞추고, 둘 다 나을 때만 체결합니다", "비교 기준은 각자가 HSKSwap에서 받았을 값입니다")
    cw, gap, y, h = (CW - 0.35) / 2, 0.35, 1.9, 3.55
    specs = [("Direct", "반대 주문이 수량까지 맞을 때", "두 사람이 한 tx에서 직접 교환합니다. 둘 다 풀 수수료와 가격 영향을 피합니다.", "메인넷 1건", OK),
             ("Hybrid", "반대 주문이 일부만 맞을 때", "겹치는 만큼 직접 교환하고, 남는 양만 같은 tx에서 HSKSwap으로 보냅니다.", "메인넷 포크에서만", SUB)]
    for i, (name, when, what, env, ecol) in enumerate(specs):
        x = L + i * (cw + gap)
        box(sl, x, y, cw, h, fill=WHITE, line=LINE)
        box(sl, x, y, cw, 0.06, fill=RETAIL, radius=0)
        T(sl, x + 0.3, y + 0.22, 3, 0.45, name, 22, "Bold", RETAIL)
        chip(sl, x + cw - 0.3, y + 0.3, env, ecol, align="r")
        T(sl, x + 0.3, y + 0.72, cw - 0.6, 0.35, when, 13.5, "SemiBold", INK)
        dy = y + 1.35
        ax, bx = x + 0.75, x + cw - 1.3
        person(sl, ax, dy if i == 0 else dy + 0.15, 0.55)
        T(sl, ax - 0.25, (dy if i == 0 else dy + 0.15) + 0.6, 1.05, 0.3, "A 판매", 12, "Bold", INK, align="c")
        if i == 0:
            person(sl, bx, dy, 0.55)
            T(sl, bx - 0.25, dy + 0.6, 1.05, 0.3, "B 구매", 12, "Bold", INK, align="c")
            arrow(sl, ax + 0.7, dy + 0.18, bx - 0.15, dy + 0.18, RETAIL, label="1,000 WHSK", lw=1.8)
            arrow(sl, bx - 0.15, dy + 0.43, ax + 0.7, dy + 0.43, SLATE, label="USDT", lside="below", lw=1.8)
        else:
            hx = x + cw - 2.0
            person(sl, hx, dy - 0.2, 0.5)
            T(sl, hx + 0.6, dy - 0.08, 1.2, 0.3, "B 구매", 12, "Bold", INK)
            pool(sl, hx + 0.02, dy + 0.62, 0.45)
            T(sl, hx + 0.6, dy + 0.7, 1.2, 0.3, "HSKSwap", 12, "Bold", INK)
            arrow(sl, ax + 0.7, dy + 0.3, hx - 0.12, dy + 0.05, RETAIL)
            T(sl, ax + 0.95, dy - 0.2, 1.6, 0.3, "600 WHSK", 11, "SemiBold", RETAIL)
            arrow(sl, ax + 0.7, dy + 0.55, hx - 0.12, dy + 0.85, DEX)
            T(sl, ax + 0.95, dy + 0.82, 1.6, 0.3, "남은 400", 11, "SemiBold", DEX)
        T(sl, x + 0.3, y + 2.65, cw - 0.6, 0.8, what, 13, color=SUB)
    sy = 5.7
    box(sl, L, sy, CW, 0.8, fill=POINT_T)
    pool(sl, L + 0.3, sy + 0.18, 0.42)
    T(sl, L + 0.95, sy, 2.6, 0.8, "둘 다 낫지 않으면", 15, "Bold", POINT, anchor="ctr")
    T(sl, L + 3.4, sy, CW - 3.6, 0.8, "실행하지 않습니다. HSKSwap 견적만 보여 주고, 사용자가 HSKSwap에서 직접 거래합니다.", 13.5, color=SUB, anchor="ctr")
    chip(sl, R, 6.6, "수량은 설명용 예시", SUB, align="r")
    footer(sl, log, "", None)


def s06_chain_check(sl, log, shot):
    title(sl, log, "'둘 다 낫다'는 조건을 체인이 다시 검사합니다", "직접 매칭 자체는 새롭지 않습니다. 정산 tx 안에서 HSKSwap 견적을 다시 읽어 판정하는 것이 다릅니다")
    # order path: four places
    py, ph = 1.8, 1.05
    nodes = [("사용자 서명", "EIP-712 주문: 한도, 최소 개선, 수수료 상한", RETAIL_T, RETAIL),
             ("최적화 엔진", "한 블록에 고정한 견적으로 계획, 보내기 전 eth_call", PANEL, INK),
             ("정산 컨트랙트", "견적을 다시 읽고 조건 검사", None, WHITE),
             ("HSKSwap QuoterV2", "기준 견적 (SwapRouter02는 포크에서만)", PANEL, INK)]
    gap = 0.42
    nw = (CW - gap * 3) / 4
    for i, (k, v, fill, col) in enumerate(nodes):
        x = L + i * (nw + gap)
        if fill is None:
            gbox(sl, x, py, nw, ph)
        else:
            box(sl, x, py, nw, ph, fill=fill)
        T(sl, x + 0.2, py + 0.12, nw - 0.4, 0.35, k, 14, "Bold", col)
        T(sl, x + 0.2, py + 0.47, nw - 0.4, 0.55, v, 11.5, color="DCE6F0" if fill is None else SUB, lnspc=1.2)
        if i < 3:
            arrow(sl, x + nw + 0.04, py + ph / 2, x + nw + gap - 0.04, py + ph / 2, SUB, both=(i == 2))
    lw_ = 7.75
    y = 3.15
    checks = [("견적을 다시 읽습니다", "1 μUSDT라도 계획 때와 다르면 정산 전체를 되돌림"),
              ("주문마다 개선을 봅니다", "수수료 뒤에도 서명한 한도가격과 최소 개선 이상"),
              ("모자라면 체결하지 않습니다", "토큰이 움직이지 않음")]
    box(sl, L, y, lw_, 1.55, fill=WHITE, line=LINE)
    for i, (k, desc) in enumerate(checks):
        yy = y + 0.14 + i * 0.46
        check(sl, L + 0.25, yy + 0.08, 0.24, POINT)
        T(sl, L + 0.62, yy, 3.0, 0.4, k, 14, "Bold", INK)
        T(sl, L + 3.55, yy + 0.03, lw_ - 3.75, 0.4, desc, 12.5, color=SUB)
    spec = "contracts/src/QuotedRetailSettlement.sol:25"
    _, lines = read_code(spec)
    code = "\n".join("`" + ln.strip() + "`" for ln in lines)
    cy = y + 1.7
    box(sl, L, cy, lw_, 0.72, fill=PANEL)
    T(sl, L + 0.25, cy + 0.08, lw_ - 0.5, 0.25, "QuotedRetailSettlement.sol:25", 10.5, "SemiBold", FAINT)
    log.fit(sl, L + 0.25, cy + 0.33, lw_ - 0.5, 0.35, code, (10.5, 10, 9.5), color=INK, what="6장 코드")
    hw = (lw_ - 0.25) / 2
    by = cy + 0.87
    box(sl, L, by, hw, 0.6, fill=POINT_T)
    check(sl, L + 0.2, by + 0.15, 0.3, POINT)
    T(sl, L + 0.65, by, hw - 0.8, 0.6, "모두 통과하면 양쪽에 정산", 14, "Bold", POINT, anchor="ctr")
    box(sl, L + hw + 0.25, by, hw, 0.6, fill=BAD_T)
    cross(sl, L + hw + 0.45, by + 0.15, 0.3)
    T(sl, L + hw + 0.9, by, hw - 1.0, 0.6, "하나라도 실패하면 체결 없음", 14, "Bold", BAD, anchor="ctr")
    nx = L + lw_ + 0.55
    box(sl, nx - 0.25, y, R - nx + 0.25, by + 0.6 - y, fill=PANEL)
    chip(sl, nx, y + 0.18, "테스트넷 133", INST)
    big(sl, nx, y + 0.6, 1.9, "22건", "개인 정산 성공", OK, 34)
    big(sl, nx + 1.95, y + 0.6, 1.9, "4 / 4", "위반 정산 거부", BAD, 34)
    from build_deck import text_width
    T(sl, nx, y + 1.75, 3.6, 0.3, "거부 사유", 12.5, "Bold", INK)
    xx, yy = nx, y + 2.12
    for r in ["QuoteChanged", "InvalidSignature", "InactiveOrder", "FeeLimit"]:
        wv = text_width(r, "Geist Mono", 11) + 0.3
        if xx + wv > R - 0.1:
            xx, yy = nx, yy + 0.42
        box(sl, xx, yy, wv, 0.32, fill=BAD_T, radius=0.16)
        T(sl, xx, yy, wv, 0.32, "`" + r + "`", 11, "SemiBold", BAD, align="c", anchor="ctr")
        xx += wv + 0.12
    footer(sl, log, "코드는 빌드 때 contracts/src에서 읽어 넣었습니다. 백엔드는 언제나 settleQuoted로 보냅니다(부록 1).", None)

def s12_evidence(sl, log, shot):
    title(sl, log, "같은 메인넷 컨트랙트가 한 번 체결하고, 두 번 거부했습니다", "조건은 저희가 만들었지만, 판정은 체인이 했습니다. QR로 바로 확인할 수 있습니다", accent_color=OK)
    cards = [("체결", "+120 μUSDT", "판매자와 구매자 모두 HSKSwap 견적보다 나음", "블록 30,985,843 · status 1", TX["settled"], OK, PANEL),
             ("거부", "QuoteChanged", "기준 견적을 1 μUSDT 높게 넣자 정산 전체를 되돌림", "블록 30,987,306 · status 0", TX["quotechanged"], BAD, PANEL),
             ("거부", "NoTrade", "개선 약 120 μUSDT가 서명한 최소 1 USDT에 못 미침. tx는 성공, 로그는 PlanResult(planId, 0)",
              "블록 30,987,291 · status 1 · Transfer 0건", TX["notrade"], BAD, PANEL)]
    cw2 = (CW - 0.6) / 3
    y = 1.8
    for i, (kind, val, desc, meta, tx, col, tint) in enumerate(cards):
        x = L + i * (cw2 + 0.3)
        box(sl, x, y, cw2, 4.0, fill=tint)
        T(sl, x + 0.25, y + 0.15, 1.5, 0.3, kind, 13, "Bold", col)
        chip(sl, x + cw2 - 0.25, y + 0.15, "메인넷 177", OK, fill=WHITE, align="r")
        T(sl, x + 0.25, y + 0.45, cw2 - 0.5, 0.5, val, 24, "Bold", POINT)
        log.fit(sl, x + 0.25, y + 1.0, cw2 - 0.5, 0.78, desc, (12.5, 12, 11.5), color=SUB, what="12장 설명", lnspc=1.25)
        T(sl, x + 0.25, y + 1.8, cw2 - 0.5, 0.3, meta, 12, "SemiBold", INK)
        T(sl, x + 0.25, y + 2.08, cw2 - 0.5, 0.3, f"`{tx[:10]}…{tx[-5:]}`", 11.5, color=SUB)
        box(sl, x + cw2 / 2 - 0.72, y + 2.45, 1.44, 1.44, fill=WHITE, radius=0.06)
        add_qr(sl, TX_URL + tx, x + cw2 / 2 - 0.65, y + 2.52, 1.3)
    by = 6.0
    box(sl, L, by, CW, 0.65, fill=PANEL)
    check(sl, L + 0.3, by + 0.19, 0.27, OK)
    T(sl, L + 0.75, by, 5.2, 0.65, "배포된 코드 해시 = 저장소 빌드 (matchesBuild)", 13.5, "Bold", INK, anchor="ctr")
    T(sl, L + 5.9, by, CW - 6.2, 0.65, f"`{CODE_HASH[:12]}…{CODE_HASH[-6:]}`  ·  컨트랙트 `{CONTRACT[:10]}…{CONTRACT[-4:]}`", 12, color=SUB, anchor="ctr")
    footer(sl, log, "제출 마감 뒤 팀 지갑끼리 0.5 WHSK로 보냈습니다. NoTrade 서명자는 자금 없는 새 키라 잔고가 아니라 로그가 증거입니다.", None)

def s08_inst_problem(sl, log, shot):
    title(sl, log, "기관에게는 가격만큼 정보와 조건이 중요합니다", "큰 주문은 공개 풀에서 비싸고, 드러나면 불리하며, 지켜야 할 조건이 많습니다", accent_color=INST)
    y, h = 1.9, 2.85
    cw2 = (CW - 0.6) / 3
    cards = [(pool, "공개 풀은 큰 주문에 비쌉니다", "WHSK 100,000개(약 8천 USDT)만 사고팔아도 사는 값과 파는 값의 차이가 4.44%입니다. 풀이 얇습니다", "메인넷 견적"),
             (lock, "주문이 드러나면 불리합니다", "수량, 한도가격, 보유 자산이 보이면 상대가 먼저 움직입니다", "가설"),
             (building, "지켜야 할 조건이 많습니다", "허용 상대, 단가 한도, 만기, 보유 하한, 상품별 전송·환매 제한", None)]
    for i, (icon, head, body, env) in enumerate(cards):
        x = L + i * (cw2 + 0.3)
        box(sl, x, y, cw2, h, fill=WHITE, line=LINE)
        icon(sl, x + 0.3, y + 0.3, 0.5, INST if icon is not pool else DEX)
        if env:
            chip(sl, x + cw2 - 0.25, y + 0.38, env, OK if env != "가설" else SUB, align="r")
        T(sl, x + 0.3, y + 1.0, cw2 - 0.6, 0.4, head, 16.5, "Bold", INK)
        T(sl, x + 0.3, y + 1.5, cw2 - 0.6, 1.0, body, 13.5, color=SUB, lnspc=1.3)
    by = 5.1
    box(sl, L, by, CW, 1.15, fill=INST_T)
    T(sl, L + 0.3, by + 0.2, 6, 0.35, "HashKey는 이미 기관 인프라를 운영합니다", 14, "Bold", INST)
    chip(sl, L + 5.0, by + 0.22, "공개 자료", SUB, fill=WHITE)
    T(sl, L + 0.3, by + 0.6, CW - 0.6, 0.35, "HIP 발행  ·  HTP 거래  ·  HSP 결제·정산  ·  OTC Marketplace 블록 거래", 13.5, "SemiBold", INK)
    footer(sl, log, "4.44%는 WHSK/USDT 풀의 메인넷 읽기 전용 견적입니다. HashKey 2026 중간 실적(HKEX 공시 2026-08-27), FY2025 실적(2026-03-27).", None)


def s10_inst_verify(sl, log, shot):
    title(sl, log, "승인한 범위 안에서만 체결하고, 벗어나면 거부합니다", "기준은 HSKSwap 견적이 아니라 기관이 서명한 한도입니다", accent_color=INST)
    lw_ = 6.9
    y = 1.85
    box(sl, L, y, lw_, 2.6, fill=WHITE, line=LINE)
    T(sl, L + 0.3, y + 0.16, 4.5, 0.35, "가격: 두 한도 사이 여유를 똑같이", 15, "Bold", INK)
    chip(sl, L + lw_ - 0.3, y + 0.18, "가상 주문 · 모의 원장", SUB, align="r")
    price_line(sl, L + 1.2, y + 1.45, lw_ - 2.4, "2,990", "3,000", "3,010", "A 최소", "체결 단가", "B 최대",
               color=INST, gain_l="A +10", gain_r="B +10", gain_color=SUB)
    fy = y + 2.8
    box(sl, L, fy, lw_, 1.95, fill=WHITE, line=LINE)
    T(sl, L + 0.3, fy + 0.16, 4.8, 0.35, "자금 목표: 채울 수 있는지 계산", 15, "Bold", INK)
    chip(sl, L + lw_ - 0.3, fy + 0.18, "가상 · 모의 원장", SUB, align="r")
    bx, bw, byy, bh = L + 0.3, lw_ - 0.6, fy + 0.85, 0.42
    fillw = bw * 0.68
    box(sl, bx, byy, bw, bh, fill=WHITE, line=INST, dash=True, lw=1.25, radius=0.04)
    box(sl, bx, byy, fillw, bh, fill=INST, radius=0.04)
    T(sl, bx, byy, fillw, bh, "등록한 매도 주문으로 채움", 12, "SemiBold", WHITE, align="c", anchor="ctr")
    T(sl, bx + fillw, byy, bw - fillw, bh, "부족액", 12, "Bold", BAD, align="c", anchor="ctr")
    T(sl, bx + bw - 1.6, byy - 0.33, 1.6, 0.3, "목표 금액 · 기한", 11, "SemiBold", SUB, align="r")
    T(sl, bx, byy + 0.52, bw, 0.35, "다 채우면 FEASIBLE, 모자라면 SHORTFALL과 부족액. 보유 하한은 지킵니다", 12, color=SUB)
    nx = L + lw_ + 0.55
    box(sl, nx - 0.25, y, R - nx + 0.25, fy + 1.95 - y, fill=PANEL)
    chip(sl, nx, y + 0.2, "테스트넷 133", INST)
    big(sl, nx, y + 0.65, 2.4, "12건", "기관 정산 성공", OK, 40)
    big(sl, nx + 2.5, y + 0.65, 2.3, "5 / 5", "위반 정산 거부", BAD, 40)
    T(sl, nx, y + 2.35, 4.8, 0.35, "컨트랙트가 본 것: 위임 서명, 단가 한도, 수량, 허용 상대, 만료", 12.5, "SemiBold", INK)
    from build_deck import text_width
    xx, yy = nx, y + 2.85
    for r in ["Expired", "CounterpartyNotPermitted", "LimitPriceBreached", "Unauthorized", "InvalidBatch"]:
        wv = text_width(r, "Geist Mono", 11) + 0.3
        if xx + wv > R - 0.1:
            xx, yy = nx, yy + 0.42
        box(sl, xx, yy, wv, 0.32, fill=BAD_T, radius=0.16)
        T(sl, xx, yy, wv, 0.32, "`" + r + "`", 11, "SemiBold", BAD, align="c", anchor="ctr")
        xx += wv + 0.12
    footer(sl, log, "133 기관 정산은 테스트 토큰, 먼저 들어온 호가 7.80에 체결. 한도 사이 배분은 아직 온체인 경로에 잇지 않았습니다.", None)

def s12_ai_role(sl, log, shot):
    title(sl, log, "모델에는 서명 키가 없습니다", "에이전트는 모델 하나가 아니라 역할을 나눈 시스템입니다")
    steps = [("대화", "사용자가 말로 요청", PANEL, INK),
             ("언어 모델 · 로컬", "의도 이해, 읽기 도구로 시장 조회, 계획 설명", RETAIL_T, RETAIL),
             ("최적화 엔진", "상대·수량 조합, 가격 규칙, 수수료. 보내기 전 eth_call", NAVY, WHITE),
             ("사용자 서명", "한도, 최소 개선, 수수료 상한, 만료", RETAIL_T, RETAIL),
             ("컨트랙트", "견적 재확인과 조건 검사, 정산 또는 거부", WHITE, POINT)]
    n = len(steps)
    gap = 0.32
    bw = (CW - gap * (n - 1)) / n
    y, h = 1.95, 1.75
    for i, (k, v, fill, col) in enumerate(steps):
        x = L + i * (bw + gap)
        box(sl, x, y, bw, h, fill=fill, line=POINT if fill == WHITE else None, lw=1.5)
        T(sl, x + 0.18, y + 0.18, bw - 0.36, 0.4, k, 14.5, "Bold", WHITE if fill == NAVY else col)
        T(sl, x + 0.18, y + 0.62, bw - 0.36, 1.05, v, 12.5, color="DCE6F0" if fill == NAVY else SUB, lnspc=1.3)
        if i < n - 1:
            arrow(sl, x + bw + 0.03, y + h / 2, x + bw + gap - 0.03, y + h / 2, SUB)
    by = 4.1
    lw_ = 7.3
    box(sl, L, by, lw_, 2.5, fill=PANEL)
    T(sl, L + 0.3, by + 0.2, lw_ - 0.6, 0.35, "모델이 할 수 없는 것", 15, "Bold", INK)
    for i, t in enumerate(["서명 키와 전송 도구가 없습니다",
                           "주문 초안의 숫자를 정하지 않습니다(규칙 파서가 뽑음)",
                           "계획을 멈출 수는 있어도 가격, 수량, 상대는 바꾸지 못합니다"]):
        cross(sl, L + 0.3, by + 0.75 + i * 0.52, 0.26)
        T(sl, L + 0.75, by + 0.68 + i * 0.52, lw_ - 1.0, 0.4, t, 13.5, color=INK)
    nx = L + lw_ + 0.4
    box(sl, nx, by, R - nx, 2.5, fill=WHITE, line=LINE)
    chip(sl, nx + 0.25, by + 0.2, "로컬 테스트", SUB)
    big(sl, nx + 0.25, by + 0.6, 2.4, "29 / 29", "권한 밖 요청 거부", BAD, 32, 12)
    big(sl, nx + 2.75, by + 0.6, 1.9, "10", "허용 확인", OK, 32, 12)
    T(sl, nx + 0.25, by + 1.6, R - nx - 0.5, 0.8, "모델 앞 규칙 필터가 거부(문장 18종). 도구 11개 중 질문마다 서버가 일부만 엽니다", 12, color=SUB, lnspc=1.25)
    footer(sl, log, "backend/app/agent/guardrails.py, copilot.py:14-26, backend/tests/test_copilot_guardrails.py. 테스트넷 133 정산 34건에는 모델 호출이 없었습니다.", None)


def s14_limits(sl, log, shot):
    title(sl, log, "아직 증명하지 못한 것: 수요와 소액 경제성", "분석 규칙을 먼저 커밋하고 10개월 HSKSwap 기록을 본 결과입니다")
    y = 1.9
    chip(sl, L, y, "메인넷 10개월 · 사전 등록 분석 · 봇 추정 주소 제외 표본", OK)
    cw2 = (CW - 0.9) / 4
    nums = [("666 WHSK", "5분 안에 맞출 수 있던 물량", "10개월 합계, 상한", RETAIL),
            ("0.41 USDT", "가스 뺀 절감", "10개월 합계, 상한", RETAIL),
            ("0 이하", "최근 90일 절감", "상한 기준", BAD),
            ("−0.025 USDT", "0.5 WHSK 건의 운영자 손익", "메인넷 실측, 가스 뒤", BAD)]
    for i, (v, lab, sub, col) in enumerate(nums):
        x = L + i * (cw2 + 0.3)
        box(sl, x, y + 0.45, cw2, 1.6, fill=PANEL)
        big(sl, x + 0.22, y + 0.62, cw2 - 0.3, v, lab, col, 24, 13, sub)
    box(sl, L, 4.4, CW, 0.85, fill=RETAIL_T)
    T(sl, L + 0.3, 4.4, CW - 0.6, 0.85, "운영자가 손해 보지 않으려면 한 건에 약 65 WHSK가 필요한데(포크 추정), 봇으로 보이는 주소를 빼면 10개월 동안 맞출 수 있던 물량이 모두 합쳐 666 WHSK였습니다.",
      14.5, "SemiBold", NAVY, anchor="ctr")
    T(sl, L, 5.55, CW, 0.5, "빈도는 실제 주문으로만 알 수 있습니다. 그래서 지금 필요한 것은 사전 등록 파일럿입니다.", 15, "Bold", INK)
    footer(sl, log, "스왑 50건 이상 주소를 뺀 표본(666 중 591이 한 쌍). 봇 포함 전체는 5분 창 37,150 WHSK, 순 절감 −232.9 USDT. 모두 추정 상한.", None)


def s15_advance(sl, log, shot):
    title(sl, log, "고도화 계획: 한계마다 조치 하나", "모두 향후 작업입니다. 날짜 대신 순서와 완료 기준으로 관리합니다")
    lanes = [("보안", "계획 전 풀 조작은 못 막습니다", "TWAP 괴리 한도를\n정산 조건에 넣기", RETAIL),
             ("비용", "정산 가스가 스왑의 약 5배\n(견적 네 번 계산, 633,639 gas)", "견적 계산 횟수 줄이기", RETAIL),
             ("제품", "정산 tx를 운영 스크립트가 보냅니다", "승인 뒤 워커가\n직접 정산", RETAIL),
             ("기관", "테스트 키 서명 · 모의 원장", "앱 주문과 위임서를\n서명으로 잇기", INST)]
    gap = 0.3
    bw = (CW - gap * 3) / 4
    y = 1.9
    for i, (name, limit, act, col) in enumerate(lanes):
        x = L + i * (bw + gap)
        T(sl, x, y, bw, 0.4, name, 19, "Bold", col)
        box(sl, x, y + 0.5, bw, 1.25, fill=PANEL)
        T(sl, x + 0.22, y + 0.6, bw - 0.44, 0.25, "지금의 한계", 10.5, "SemiBold", FAINT)
        T(sl, x + 0.22, y + 0.88, bw - 0.44, 0.8, limit, 12.5, color=SUB, lnspc=1.25)
        arrow(sl, x + bw / 2, y + 1.8, x + bw / 2, y + 2.2, col)
        box(sl, x, y + 2.25, bw, 1.35, fill=RETAIL_T if col == RETAIL else INST_T)
        T(sl, x + 0.22, y + 2.35, bw - 0.44, 0.25, "조치", 10.5, "SemiBold", col)
        T(sl, x + 0.22, y + 2.63, bw - 0.44, 0.9, act, 15, "Bold", INK, lnspc=1.25)
    ay = 5.75
    box(sl, L, ay, CW, 0.7, fill=WHITE, line=LINE)
    T(sl, L + 0.3, ay, 2.6, 0.7, "메인넷 파일럿 전에", 14, "Bold", INK, anchor="ctr")
    T(sl, L + 2.9, ay, CW - 3.2, 0.7, "외부 감사 · 운영 키 역할 분리 · 버전 확정", 14, "SemiBold", NAVY, anchor="ctr")
    chip(sl, R, 6.6, "향후", SUB, align="r")
    footer(sl, log, "roadmap.md. 633,639 gas는 메인넷 정산 1건 실측, 비교한 스왑은 포크의 HSKSwap 스왑 126,525 gas입니다.", None)

def s16_plan(sl, log, shot):
    title(sl, log, "구현 계획: 세 단계, 앞 단계가 끝나야 다음으로", "각 단계는 측정할 수 있는 완료 기준으로 닫습니다")
    stages = [("1", "팀 단독", "외부 의존 없이 할 수 있는 것",
               "앱에서 승인한 주문 한 쌍을 워커가 테스트넷 133에서 정산", RETAIL),
              ("2", "파일럿 준비와 파일럿", "감사와 실제 주문이 필요한 것",
               "잴 숫자와 중단 규칙을 첫 주문 전에 커밋하고, 결과를 전부 공개", RETAIL),
              ("3", "확장", "파일럿 결과를 보고 결정",
               "공식 권한을 얻은 뒤에만 기관 인프라에 연결", INST)]
    gap = 0.4
    bw = (CW - gap * 2) / 3
    y = 1.95
    for i, (n, name, cond, done, col) in enumerate(stages):
        x = L + i * (bw + gap)
        node(sl, x + 0.35, y + 0.32, 0.3, col, n)
        T(sl, x + 0.85, y + 0.12, bw - 0.9, 0.4, name, 18, "Bold", INK)
        T(sl, x, y + 0.8, bw, 0.3, cond, 12.5, "SemiBold", col)
        box(sl, x, y + 1.25, bw, 1.6, fill=PANEL)
        T(sl, x + 0.25, y + 1.38, bw - 0.5, 0.25, "완료 기준", 10.5, "SemiBold", FAINT)
        T(sl, x + 0.25, y + 1.68, bw - 0.5, 1.1, done, 15, "SemiBold", INK, lnspc=1.3)
    my = 5.2
    T(sl, L, my, 6, 0.35, "파일럿에서 잴 숫자", 15, "Bold", INK)
    chip(sl, L + 2.4, my + 0.03, "향후 · 사전 등록", SUB)
    mw = (CW - 0.6) / 4
    for i, m in enumerate(["낸 주문 대비 체결 비율", "체결마다 양쪽 개선", "QuoteChanged 비율과 가스", "80 WHSK 이상 쌍의 빈도"]):
        x = L + i * (mw + 0.2)
        box(sl, x, my + 0.5, mw, 0.7, fill=RETAIL_T)
        T(sl, x, my + 0.5, mw, 0.7, m, 13.5, "SemiBold", RETAIL, align="c", anchor="ctr")
    footer(sl, log, "", None)

def s17_revenue(sl, log, shot):
    title(sl, log, "수익 모델: 사용자가 얻은 개선분 안에서만 받습니다", "지금은 가스 추정치만큼만 받습니다. 요율은 파일럿 결과를 보고 정합니다. 매출 실적은 없습니다")
    y = 1.9
    lw_ = 7.0
    T(sl, L, y, lw_, 0.35, "크기별 개선액 나누기: 사용자 몫과 수수료", 14, "Bold", INK)
    chip(sl, L, y + 0.42, "메인넷 포크", SUB)
    stacked_bars(sl, L - 0.1, y + 0.75, lw_ + 0.1, 2.2, ["100 WHSK", "1,000 WHSK"],
                 [("사용자 개선(양쪽 합)", [34.49, 93.71]), ("서비스 수수료", [65.51, 6.29])],
                 [POINT, "AAB6C3"], fmt='0"%";;;', label_size=12.5)
    T(sl, L, y + 3.05, lw_, 0.65, "수수료는 사용자가 서명한 상한 이하이고, 수수료를 빼고도 HSKSwap보다 나아야 체결합니다. 크기가 커질수록 사용자 몫이 커집니다.",
      13, color=SUB, lnspc=1.3)
    T(sl, L, y + 3.85, lw_, 0.35, "운영자 손익(가스 뒤): 100 WHSK +0.0044 USDT, 1,000 WHSK +0.0035 USDT", 12.5, "SemiBold", INK)
    rx = L + lw_ + 0.4
    rw = R - rx
    rows = [("개인 체결 수수료", "구조 있음 · 요율 미정", "개선분 안, 서명한 상한 이하", RETAIL, False),
            ("기관 실행 인프라 이용료", "향후 검토안", "조건 검사와 계획 계산을 API로", INST, True),
            ("LP와 나누기", "HSKSwap 팀과 설계 요청", "직접 매칭으로 줄어드는 LP 수수료를 함께 설계", DEX, True)]
    yy = y
    for k, st, v, col, fut in rows:
        box(sl, rx, yy, rw, 1.45, fill=WHITE, line=col, dash=fut, lw=1.5)
        T(sl, rx + 0.25, yy + 0.15, rw - 0.5, 0.35, k, 14.5, "Bold", col)
        T(sl, rx + 0.25, yy + 0.52, rw - 0.5, 0.3, st, 11.5, "SemiBold", FAINT)
        T(sl, rx + 0.25, yy + 0.85, rw - 0.5, 0.5, v, 12.5, color=SUB)
        yy += 1.6
    footer(sl, log, "100 WHSK: 사용자 +8,259/+8,260, 수수료 31,373 μUSDT. 1,000 WHSK: 사용자 각 +237,029, 수수료 31,813 μUSDT(docs/demo-day/mainnet-settlement-rehearsal.md).", None)


def s18_proposal(sl, log, shot):
    title(sl, log, "검증할 수 있는 해법을 제안합니다", "지금 바로 상용화할 수 있는 모델은 아닙니다. 증명한 것과 남은 것을 밝히고, 세 가지를 요청합니다")
    # one line: not commercial yet, proven vs not yet
    hy = 1.8
    hw = (CW - 0.25) / 2
    box(sl, L, hy, hw, 0.62, fill=POINT_T)
    T(sl, L + 0.25, hy, hw - 0.5, 0.62, "증명: 메인넷 체결 1 · 거부 2, 테스트넷 133 거부 9", 13.5, "SemiBold", POINT, anchor="ctr")
    box(sl, L + hw + 0.25, hy, hw, 0.62, fill=PANEL)
    T(sl, L + hw + 0.5, hy, hw - 0.5, 0.62, "아직: 수요 · 소액 경제성 · 감사 · 기관 연동", 13.5, "SemiBold", SUB, anchor="ctr")
    # hub and spokes
    cy0 = 2.85
    hubx, hubw, hubh = L, 3.2, 1.85
    rows = [("HSKSwap", "QuoterV2 견적 읽기: 메인넷\nSwapRouter02 남은 양: 포크", "LP 배분 설계", RETAIL, False),
            ("HashKey Chain", "정산 컨트랙트 배포\n체결 1 · 거부 2: 메인넷", "사전 등록 파일럿", POINT, False),
            ("HTP · HSP · OTC Marketplace", "기관 정산 연결: 향후\n공식 권한, KYC, 수탁 연동 필요", "공식 연동 논의", INST, True)]
    ch, cg = 1.05, 0.25
    total = len(rows) * ch + (len(rows) - 1) * cg
    hy2 = cy0 + total / 2 - hubh / 2
    gbox(sl, hubx, hy2, hubw, hubh)
    T(sl, hubx + 0.25, hy2 + 0.25, hubw - 0.5, 0.45, "HSK OptimalMarket", 17, "Bold", WHITE)
    T(sl, hubx + 0.25, hy2 + 0.75, hubw - 0.5, 0.75, "HashKey 인프라를\n대체하지 않고 그 위에서\n실행을 최적화하는 계층", 12.5, color="DCE6F0", lnspc=1.25)
    cx = hubx + hubw + 1.5
    cw2 = R - cx
    rw = 2.7
    for i, (name, what, ask, col, fut) in enumerate(rows):
        y = cy0 + i * (ch + cg)
        line(sl, hubx + hubw, hy2 + hubh / 2, cx, y + ch / 2, col, 1.75, dash=fut)
        box(sl, cx, y, cw2, ch, fill=WHITE, line=col, dash=fut, lw=1.5)
        T(sl, cx + 0.25, y + 0.1, cw2 - rw - 0.5, 0.35, name, 14.5, "Bold", col)
        T(sl, cx + 0.25, y + 0.43, cw2 - rw - 0.5, 0.55, what, 11.5, color=SUB, lnspc=1.15)
        box(sl, cx + cw2 - rw - 0.12, y + 0.12, rw, ch - 0.24, fill=POINT_T if col == POINT else PANEL)
        T(sl, cx + cw2 - rw, y + 0.17, rw - 0.25, 0.25, "요청", 10.5, "SemiBold", col)
        T(sl, cx + cw2 - rw, y + 0.4, rw - 0.25, 0.4, ask, 15, "Bold", INK)
    footer(sl, log, "결과는 좋든 나쁘든 전부 공개합니다. 메인넷 기록 3건은 12장, 133 거부 9건은 개인 4건과 기관 5건입니다.", None)

# ====================================================================== appendix (Q&A)

def qa_page(page_title, items, source=""):
    """Appendix page: several questions per page. items = [(question, answer)], two columns, top to bottom."""
    def fn(sl, log, shot):
        title(sl, log, page_title, None, accent_color=INST)
        T(sl, R - 3, 0.24, 3, 0.25, "부록 · 예상 질문", 10.5, "SemiBold", FAINT, align="r")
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
    ("04", s04_match),
    ("05", s05_price),
    ("06", s06_chain_check),
    ("07", s12_ai_role),
    ("08", s08_inst_problem),
    ("09", s08_architecture),
    ("10", s10_inst_verify),
    ("11", s12_demo),
    ("12", s12_evidence),
    ("13", s14_limits),
    ("14", s15_advance),
    ("15", s16_plan),
    ("16", s17_revenue),
    ("17", s18_proposal),
    ("18", s17_closing),
    ("A1", qa_page("부록 1. 증거와 보장", [
        ("메인넷 1건이 무엇을 증명합니까?",
         "배포 코드 해시가 저장소 빌드와 같은 컨트랙트가 정산 순간 견적을 다시 계산해 양쪽이 나을 때만 체결했다는 것입니다. 경제성과 수요는 아닙니다(팀 지갑, 마감 뒤, 0.5 WHSK, 가스 약 0.025 USDT가 개선 합계 240 μUSDT보다 큼)."),
        ("1차 시도는 왜 실패했습니까?",
         "견적 수집 시간이 모자라 20번 모두 QUOTE_WINDOW_EXPIRED로 멈췄고 tx는 보내지 않았습니다. 2차는 허용 지연 8블록, 견적 창 8초로 바꾸고 포크에서 먼저 확인했습니다."),
        ("기준 견적을 조작하면 보장이 의미 없지 않습니까?",
         "계획 뒤에 풀이 움직이면 전부 되돌립니다. 계획 전 조작은 못 막지만 서명한 한도가격 아래로는 체결되지 않습니다. TWAP 괴리 한도가 다음 작업이고 아직 구현하지 않았습니다."),
        ("손실이 절대 없다는 뜻입니까?",
         "아닙니다. 가격 위험은 그대로입니다. 직접·혼합 정산이 HSKSwap 견적보다 나쁘게, 서명한 한도와 수수료 상한을 넘어 체결되지 않는다는 보장입니다. 되돌린 tx의 가스는 듭니다."),
        ("CoW Protocol과 무엇이 다릅니까?",
         "직접 매칭 원리는 같습니다. 정산 tx 안에서 HSKSwap 견적을 다시 읽어 양쪽 개선을 컨트랙트가 검사하는 것, 대화형 도우미와 기관 위임 정산이 한 플랫폼에 있는 것이 다릅니다. 솔버 경쟁과 배치 경매는 없습니다."),
        ("운영자가 settleQuoted 대신 settle을 부르면?",
         "부를 수 있고, 그 경로에는 QuoteChanged 고정이 없습니다. 그래도 정산 순간 견적 대비 한도와 최소 개선 검사는 남습니다. 백엔드는 언제나 settleQuoted로 보냅니다."),
        ("기준 가격으로 왜 TWAP이 아니라 QuoterV2입니까?",
         "비교할 값이 '지금 같은 크기를 HSKSwap에서 바꾸면 받는 금액'이기 때문입니다. TWAP은 평균 가격이라 크기별 가격 영향이 없습니다. TWAP 괴리 한도는 보안 조치로 따로 넣습니다."),
        ("Hybrid와 테스트 수치는?",
         "Hybrid는 메인넷 포크에서만 실행했습니다. 테스트 516개는 pytest 407, Solidity 54, Playwright 45, 포크 10입니다."),
    ], "docs/demo-day/mainnet-settlement-preregistration.md, contracts/src/Settlement.sol, docs/demo-day/test-run-20261204.md")),
    ("A2", qa_page("부록 2. AI와 기관", [
        ("AI가 하는 일이 뭡니까?",
         "언어 모델은 주문 이해, 시장 조회, 계획 설명을 합니다(로컬 모델, 도구 11개 중 서버가 고른 것만). 계산은 결정론적 엔진, 판정은 컨트랙트입니다. 테스트넷 133 정산 34건에는 모델 호출이 없었습니다."),
        ("가격은 개인과 기관이 같은 방식입니까?",
         "범위 안에서 이득을 똑같이 나누는 원리는 같습니다. 개인의 기준은 HSKSwap 견적, 기관의 기준은 서명 한도(모의 원장)입니다. 133 기관 정산은 먼저 들어온 호가 7.80 HKD에 체결됐습니다."),
        ("기관 정보는 완전히 비밀입니까?",
         "아닙니다. 전용 서비스는 AES-256-GCM으로 저장하고 자기 주문만 보게 하지만, 서버가 복호화해 계산하고(FHE·TEE 아님) 정산 값은 체인에 공개됩니다. 133 정산에 쓴 주문장 경로는 암호화하지 않습니다."),
        ("HTP나 HSP에 연결했습니까?",
         "아닙니다. 있는 것은 기관 컨트랙트와 133 정산 12건, 거부 5건이고 메인넷 배포는 없습니다. 연결에는 공식 권한, KYC·적격성, 상품별 전송·상환 조건, 수탁 연동이 필요합니다."),
        ("기관 쪽은 다음에 무엇을 합니까?",
         "앱 주문과 체인의 위임서를 서명으로 잇는 것이 먼저입니다(지금은 스크립트의 테스트 키가 서명). 그다음 위임서 취소, 컨트랙트 지갑 서명, 실제 토큰입니다. 기관 인터뷰나 의향서는 없습니다."),
    ], "backend/app/agent/orchestrator.py, backend/app/institutional/book.py, contracts/src/InstitutionalSettlement.sol, appendix/roadmap.md")),
    ("A3", qa_page("부록 3. 사업성과 계획", [
        ("사람 주문이 거의 없는데 왜 만들었습니까?",
         "맞습니다. 봇 추정 주소를 뺀 10개월 상한은 666 WHSK, 가스 뺀 절감 0.41 USDT였고(666 중 591이 한 쌍, 봇 포함 전체는 순 절감 −232.9 USDT), 최근 7일 스왑 668건 중 643건이 한 주소였습니다(사전 등록 아님). 빈도는 실제 주문으로만 알 수 있습니다."),
        ("주문이 작으면 어떻게 됩니까?",
         "가스가 개선보다 큽니다(0.5 WHSK 운영자 −0.025 USDT, 메인넷). 포크에서는 100 WHSK부터 사용자와 운영자 모두 이득이었습니다. 손익분기 추정 약 65 WHSK, 백엔드 최소 크기 80 WHSK입니다."),
        ("수익 모델이 없는 것 아닙니까?",
         "구조는 정했습니다. 개선분 안에서 서명 상한 이하로 받고, 수수료 뒤에도 HSKSwap보다 나아야 체결합니다. 요율은 미정이고 지금은 가스 추정치만큼만 받습니다. 파일럿의 개선 분포를 보고 정합니다."),
        ("다음에 무엇을 어떤 순서로 합니까?",
         "날짜 없이 순서만 정했습니다. 워커 정산 연결과 가스 추정, 그다음 버전 확정·키 분리·감사, 그다음 사전 등록 파일럿, 마지막이 요율과 LP 배분입니다."),
        ("파일럿은 어떻게 하고, 결과가 나쁘면?",
         "허용 지갑 목록과 금액 상한을 두고, 잴 숫자를 첫 주문 전에 커밋합니다. 결과는 좋든 나쁘든 전부 공개합니다. 확보한 참여자는 없고, 접는 기준도 사전 등록 문서에 함께 적겠습니다."),
    ], "docs/demo-day/matching-frequency-preregistration.md, docs/demo-day/mainnet-settlement-rehearsal.md, appendix/roadmap.md")),
]


# ====================================================================== build
NO_PAGE_NUM = {"01", "18"}  # cover and closing (dark slides) carry no page number
# accent line above each title: retail slides purple, institutional blue, shared slides purple -> blue
RETAIL_IDS = {"03", "04", "05", "06", "07"}
INST_IDS = {"08", "09", "10"}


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
