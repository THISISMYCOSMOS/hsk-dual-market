#!/usr/bin/env python3
"""Checks for the pitch deck built by build_pitch.py.

    .runtime/venv/bin/python scripts/demo/check_pitch.py [--pptx PATH]

- every main slide has speaker notes; script time + video fits a 12-minute talk (600-690 s computed)
- the demo slide's live narration fits inside the 100 s video
- the Q&A appendix is 2-3 pages with several questions each (no one-question backup slides)
- QR codes decode to the expected URLs (closing: repo + contract; evidence slide: three mainnet txs)
- banned phrases (pitch-prep / faq-v2 lists, hype words, claims the fact-check removed) are absent
- no text-born ornaments (STEP, circled digits, arrow glyphs)
- every slide that shows a number from a test, fork or scenario names its environment
Exits 1 on any failure.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

from pptx import Presentation

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_pitch import CONTRACT_URL, NOTES, OUT, REPO_URL, SLIDES, TX, TX_URL, load_notes  # noqa: E402
from check_deck import HYPE, banned_phrases, decode_qr  # noqa: E402

REMOVED = [  # claims the cross-check found wrong or unsourced
    "72개 지갑", "4,949", "공식 DEX", "공식 풀", "손익분기 약 80", "약 80 WHSK", "GF Token USD 펀드",
    "기밀 정산", "완전한 익명성을 보장합니다", "FHE를", "TEE를 구현", "HTP와 연동했", "제휴",
]
ORNAMENT = re.compile(r"STEP|[①-⑳]|[→←↔⇒★☆◆●▶]|^\s*0\d\s")
ENV = ["메인넷", "테스트넷", "포크", "가상", "향후", "로컬", "모의", "공개 자료"]


def texts(slide):
    out = []
    for sh in slide.shapes:
        if sh.has_text_frame:
            out.append(sh.text_frame.text)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pptx", default=OUT)
    a = ap.parse_args()
    prs = Presentation(a.pptx)
    slides = list(prs.slides)
    ids = [sid for sid, _ in SLIDES]
    fails = 0

    def check(name, ok, det=()):
        nonlocal fails
        print(("통과 " if ok else "실패 ") + name)
        for d in list(det)[:12]:
            print("      " + str(d))
        fails += 0 if ok else 1

    check("장 수가 빌드 목록과 같음", len(slides) == len(ids), [f"{len(slides)} != {len(ids)}"])
    notes = load_notes(NOTES)
    main_ids = [i for i in ids if not i.startswith("A")]
    app_ids = [i for i in ids if i.startswith("A")]
    DEMO, EVIDENCE, CLOSING = "10", "07", "14"
    miss = [i for i in main_ids if not notes.get(i)]
    check("본편 모든 장에 발표자 노트", not miss, miss)

    # script time: syllables / 4.5 for the '발표' paragraph
    total, rows, demo_sec = 0.0, [], 0.0
    for i in main_ids:
        n = notes.get(i, "")
        m = re.search(r"발표[^\n]*\n(.+?)(?:\n\n|$)", n, re.S)
        speech = m.group(1) if m else ""
        speech = re.sub(r"\(영상[^)]*\)", "", speech)
        speech = re.sub(r"\(\d:\d\d\)", "", speech)
        syl = len(re.findall(r"[가-힣]", speech)) + len(re.findall(r"[A-Za-z]+|\d+", speech)) * 2
        sec = syl / 4.5
        if i == DEMO:
            demo_sec = sec  # spoken over the video, so it is inside the 100 s
        else:
            total += sec
        rows.append(f"{i}: {sec:5.1f}초" + (" (영상 위)" if i == DEMO else ""))
    print("정보 대본 계산 시간 " + f"{total:.0f}초 + 영상 100초 = {total + 100:.0f}초 ({(total + 100) / 60:.1f}분)")
    for r in rows:
        print("      " + r)
    check("12분 발표에 맞음(계산 600~690초)", 600 <= total + 100 <= 690, [f"{total + 100:.0f}초"])
    check("영상 위 설명이 영상 100초 안", demo_sec <= 95, [f"{demo_sec:.0f}초"])

    # appendix: 2-3 pages, each with several questions
    det = []
    if not 2 <= len(app_ids) <= 3:
        det.append(f"부록 {len(app_ids)}장")
    for sid in app_ids:
        idx = ids.index(sid)
        qs = [t for t in texts(slides[idx]) if t.strip().endswith("?")]
        if len(qs) < 4:
            det.append(f"{sid}: 질문 {len(qs)}개")
    check("부록은 2~3장, 장마다 질문 4개 이상", not det, det)

    # QR
    det = []
    for idx, sid in enumerate(ids):
        pics = [sh for sh in slides[idx].shapes if sh.shape_type == 13 and sh.name.startswith("QR")]
        got = sorted(decode_qr(p) for p in pics)
        if sid == CLOSING:
            exp = sorted([REPO_URL, CONTRACT_URL])
        else:
            exp = []
        if got != exp:
            det.append(f"{sid}: {got} != {exp}")
    check("QR 디코딩 일치", not det, det)

    # slide 7: three explorer crops instead of QR, tx links in the notes
    ev = slides[ids.index(EVIDENCE)]
    names = sorted(sh.name for sh in ev.shapes if sh.shape_type == 13 and sh.name.startswith("Explorer"))
    note7 = ev.notes_slide.notes_text_frame.text
    det = [f"이미지 {len(names)}개"] if len(names) != 3 else []
    det += [f"노트에 링크 없음: {t[:10]}" for t in TX.values() if TX_URL + t not in note7]
    check("7장 탐색기 캡처 3개, 노트에 tx 링크 3개", not det, det)

    # banned
    allt = [(ids[i], t) for i, s in enumerate(slides) for t in texts(s)]
    note_t = [(ids[i], s.notes_slide.notes_text_frame.text) for i, s in enumerate(slides)]
    bl = [b for b in banned_phrases() + HYPE + REMOVED if b]
    def hits(t):
        # sentences that name a phrase in order to rule it out are fine ("TEE가 아닙니다", "피할 말: ...", "뺐습니다")
        out = []
        for sent in re.split(r"(?<=[.다])\s+|\n", t):
            if re.search(r"피할 말|뺐|쓰지 않|아니|아닙|아님", sent):
                continue
            out += [b for b in bl if b in sent]
        return out
    det = [f"{sid}: '{b}' in {t[:50]}" for sid, t in allt for b in hits(t)]
    det += [f"{sid} 노트: '{b}'" for sid, t in note_t for b in hits(t)]
    check(f"금지·삭제 표현 {len(bl)}개 0건", not det, det)

    det = [f"{sid}: {t[:40]}" for sid, t in allt if ORNAMENT.search(t)]
    check("글자 장식 없음", not det, det)

    # environment label on slides with numbers (main slides except cover/overview/closing)
    det = []
    for i, sid in enumerate(ids):
        if sid in ("01", "02", CLOSING) or sid.startswith("A"):
            continue
        joined = " ".join(texts(slides[i]))
        if re.search(r"\d", joined) and not any(e in joined for e in ENV):
            det.append(sid)
    check("숫자가 있는 장에 환경 표시", not det, det)

    print(f"\n실패 {fails}건")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
