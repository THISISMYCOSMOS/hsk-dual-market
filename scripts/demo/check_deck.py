#!/usr/bin/env python3
"""Check slide-copy.md and the built deck against docs/demo-day/deck/done-criteria.md.

    .runtime/venv/bin/python scripts/demo/check_deck.py [--copy ...] [--pptx ...]

Covers A1, A3-A10, A12-A13, B14-B16, B18, B21, C25-C28, D29-D31 (plus D32, D33, E37).
Prints one line per check, details for failures, and exits 1 if any check fails.
QR decoding needs opencv (`.runtime/venv/bin/pip install opencv-python-headless==4.10.0.84`).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_deck import DEFAULT_COPY, DEFAULT_OUT, REPO, parse_copy, strip_md  # noqa: E402

RR = os.path.join(REPO, "reports/dual-market/mainnet-refusal-records-live-20261204.json")
MP = os.path.join(REPO, "docs/demo-day/mainnet-settlement-preregistration.md")
MF = os.path.join(REPO, "docs/demo-day/matching-frequency-preregistration.md")
PP = os.path.join(REPO, "docs/demo-day/pitch-prep.md")
FAQ = os.path.join(REPO, "docs/demo-day/faq-v2.md")
SETTLED_TX = "0x908cfb25e08486ff1a763aa0dd5f25e1007cf25834d205ef233d2dbe2f8a03f3"
SETTLED_BLOCK = 30985843
TITLES = ["표지", "누가 왜 손해 보나", "한눈에 보기", "약속을 검사로", "모델에는 키가 없다",
          "주문 하나가 지나가는 길", "데모", "증거", "체결 기록", "거부 기록 QuoteChanged",
          "거부 기록 NoTrade", "테스트넷과 테스트", "HSKSwap과의 관계", "수익 구조", "수요",
          "다음 단계와 요청", "팀과 마무리"]
CORE = {"표지", "누가 왜 손해 보나", "약속을 검사로", "모델에는 키가 없다", "데모", "증거",
        "HSKSwap과의 관계", "수익 구조", "수요", "다음 단계와 요청", "팀과 마무리"}
HYPE = ["혁신적", "획기적", "완벽", "최초", "압도적", "게임 체인저", "차세대", "원활", "강력한"]
SYLL_PER_SEC = 4.5

results: list[tuple[str, bool, list[str]]] = []


def check(cid, ok, details=()):
    results.append((cid, bool(ok), list(details)))


# ---------------------------------------------------------------- text helpers
def flat_bullets(bullets):
    for b in bullets:
        yield b.text
        yield from flat_bullets(b.children)


def screen_lines(sc, small=True):
    out = [strip_md(t) for t in flat_bullets(sc.bullets)]
    if small:
        out += [strip_md(t) for t in sc.small]
    return out


def speech_lines(sc):
    return [strip_md(s) for s in sc.speech]


def sentences(text):
    return [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s]


def clean_for_numbers(text):
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"0x[0-9A-Fa-f]+(?:[.…]+[0-9A-Fa-f]+)?", " ", text)
    text = re.sub(r"\b\d+:\d+(?:[–-]\d+:\d+)?", " ", text)          # video times
    text = re.sub(r"\b[A-Z]{2,4}:\d+(?:-\d+)?", " ", text)               # PP:114-style citations
    text = re.sub(r"그림 \d{2}", " ", text)                                # figure numbers
    return text


NUM_RE = re.compile(r"(?<![A-Za-z0-9.])[+−-]?(\d[\d,]*(?:\.\d+)?)(?![A-Za-z0-9])")


def numbers(text):
    return [m.group(1).replace(",", "") for m in NUM_RE.finditer(clean_for_numbers(text))]


def hexes(text):
    return [h.lower()[:6] for h in re.findall(r"0x[0-9A-Fa-f]{4,}", re.sub(r"https?://\S+", " ", text))]


_KOR_DIGITS = 1


def kor_number_syllables(tok: str) -> int:
    """Syllables when a Korean speaker reads the number (천/만/억 units, 점 for decimals)."""
    tok = tok.replace(",", "")
    whole, _, frac = tok.partition(".")
    n = 0
    digits = whole.lstrip("0") or "0"
    if digits == "0":
        n += 1
    else:
        groups = []
        while digits:
            groups.insert(0, digits[-4:])
            digits = digits[:-4]
        for gi, g in enumerate(groups):
            g = g.zfill(4)
            gn = 0
            for pos, d in enumerate(g):          # 천 백 십 일
                if d == "0":
                    continue
                place = 3 - pos
                gn += (0 if d == "1" and place > 0 else 1) + (1 if place > 0 else 0)
            if gn and len(groups) - gi - 1 > 0:
                gn += 1                           # 만 / 억
            n += gn
    if frac:
        n += 1 + len(frac)                        # 점 + digits
    return n


def syllables(text: str) -> float:
    text = re.sub(r"https?://\S+", "", text)
    n = 0.0
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?|[A-Za-z]+|[가-힣]|μ|%", text):
        t = m.group(0)
        if t[0].isdigit():
            n += kor_number_syllables(t)
        elif t == "μ":
            n += 4                                # 마이크로
        elif t == "%":
            n += 3                                # 퍼센트
        elif re.fullmatch(r"[가-힣]", t):
            n += 1
        else:
            caps = sum(1 for c in t if c.isupper())
            lows = len(t) - caps
            n += caps * 1.6 + lows / 2.2
    return n


# ---------------------------------------------------------------- loading
def load_pptx(path):
    from pptx import Presentation
    prs = Presentation(path)
    out = []
    for s in prs.slides:
        texts, pics = [], []
        for sh in s.shapes:
            if sh.has_text_frame:
                texts.append(sh.text_frame.text)
            if sh.shape_type == 13:  # picture
                pics.append(sh)
        notes = s.notes_slide.notes_text_frame.text if s.has_notes_slide else ""
        out.append(dict(texts=texts, pics=pics, notes=notes))
    return out


def decode_qr(pic):
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(pic.image.blob, np.uint8), cv2.IMREAD_COLOR)
    img = cv2.copyMakeBorder(img, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    val, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
    return val


def banned_phrases():
    out = []
    for path, start_pat, stop_pat in ((PP, r"^### 쓰면 안 되는 표현", r"^## "),
                                      (FAQ, r"^## 이 문서에서 더한 쓰면 안 되는 표현", r"^## ")):
        on = False
        for line in open(path, encoding="utf-8"):
            if re.match(start_pat, line):
                on = True
                continue
            if on and re.match(stop_pat, line):
                break
            if on and line.startswith("|") and not line.startswith("| ---") and not line.startswith("| 쓰지"):
                first = line.strip("|").split("|")[0]
                out += [q.strip() for q in re.findall(r"\"([^\"]+)\"", first)]
    return [b for b in out if len(b) >= 2]


# ---------------------------------------------------------------- checks
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--copy", default=DEFAULT_COPY)
    ap.add_argument("--pptx", default=DEFAULT_OUT)
    a = ap.parse_args()
    raw = open(a.copy, encoding="utf-8").read()
    slides = parse_copy(a.copy)
    mains = [s for s in slides if not s.backup]
    backups = sorted((s for s in slides if s.backup), key=lambda s: s.backup)
    by = {s.num: s for s in mains}
    byname = {s.section: s for s in mains}
    allsc = mains + backups
    deck = load_pptx(a.pptx)

    # A1 numbers traceable to the slide's own evidence; evidence files exist
    bad, missing = [], []
    for sc in allsc:
        ev = " ".join(sc.evidence)
        ev_n = ev.replace(",", "")
        for line in screen_lines(sc) + speech_lines(sc):
            for num in numbers(line):
                if not re.search(r"(?<![\d.])" + re.escape(num) + r"(?![\d])", ev_n):
                    bad.append(f"{sc.section}: '{num}' ← {line[:60]}")
            for hx in hexes(line):
                if hx not in ev.lower():
                    bad.append(f"{sc.section}: '{hx}' ← {line[:60]}")
        for path in re.findall(r"`([^`]+)`", ev):
            pth = path.split(":")[0]
            if "/" in pth and re.search(r"\.\w+$", pth) and not os.path.exists(os.path.join(REPO, pth)):
                missing.append(f"{sc.section}: {pth}")
    check("A1 숫자·tx가 같은 장 근거에 있음", not bad, bad)
    check("A1 근거 파일이 저장소에 있음", not missing, missing)

    # A3 fork / testnet tags on the same line
    bad = []
    fork_pat = re.compile(r"80 WHSK|0\.506|0\.237|0\.155|100 WHSK")
    t133_pat = re.compile(r"(?<!\d)34건|(?<!\d)9건|0\.012")
    for sc in allsc:
        for line in screen_lines(sc) + speech_lines(sc):
            for sent in [line]:
                if fork_pat.search(sent) and "포크" not in sent:
                    bad.append(f"{sc.section} (포크 꼬리표 없음): {sent[:70]}")
                if t133_pat.search(sent) and "133" not in sent:
                    bad.append(f"{sc.section} (133 꼬리표 없음): {sent[:70]}")
    check("A3 포크·133 값에 꼬리표", not bad, bad)

    # A4 three mainnet txs
    s6 = byname["증거"]
    s6_text = "\n".join(screen_lines(s6))
    rr = json.load(open(RR))
    want = {SETTLED_TX: (SETTLED_BLOCK, 1)}
    for case in rr["cases"].values():
        want[case["tx"].lower()] = (case["block"], case["status"])
    urls = re.findall(r"https://hsk\.blockscout\.com/tx/(0x[0-9a-f]{64})", s6_text)
    det = []
    if set(urls) != set(want):
        det.append(f"6번 QR 주소의 해시가 기대와 다름: {urls}")
    for tx, (blk, st) in want.items():
        if f"{blk:,}" not in s6_text:
            det.append(f"블록 {blk:,} 없음")
    mp = open(MP, encoding="utf-8").read()
    if "거부 기록 2건: 실행 결과" not in mp:
        det.append("사전 등록 문서에 거부 기록 실행 결과 절 없음")
    for tx in want:
        if tx not in mp.lower():
            det.append(f"사전 등록 문서에 {tx[:10]} 없음")
    if "status 0" not in s6_text:
        det.append("QuoteChanged status 0 표기 없음")
    if rr["contract"].lower() != "0xeccf705833986f223c1f2b3a58b28205bab37c08":
        det.append("거부 기록 컨트랙트 주소가 다름")
    check("A4 6번 메인넷 tx 세 건", not det, det)

    # A5 no 133 refusal tx in the cards
    cards = [strip_md(t) for b in s6.bullets if re.match(r"^(체결|거부):", b.text) for t in flat_bullets([b])]
    check("A5 6번 카드에 133 거부 tx 없음", not any("7c4b" in c.lower() for c in cards))

    # A6 disclaimers on slide 6, no '자연 발생'
    need = ["팀이 만든 조건", "제출 마감 뒤", "0.5 WHSK", "가스"]
    det = [f"6번에 '{n}' 없음" for n in need if n not in s6_text]
    for sc in allsc:
        for line in screen_lines(sc) + speech_lines(sc):
            if "자연 발생" in line or "자연스럽게 발생" in line:
                det.append(f"{sc.section}: {line[:60]}")
    check("A6 6번 단서, 자연 발생 표현 없음", not det, det)

    # A7 demand numbers: preregistered values only, each sentence says 상한
    mf = open(MF, encoding="utf-8").read()
    det = [v for v in ("666", "0.41", "386") if v not in mf]
    for sc in allsc:
        for line in screen_lines(sc) + speech_lines(sc):
            for sent in sentences(line):
                if re.search(r"666|0\.41", sent) and "상한" not in sent and "상한" not in line.split(":")[0]:
                    det.append(f"{sc.section}: {sent[:70]}")
    check("A7 수요 숫자에 '상한'", not det, det)

    # A8 dropped numbers
    pat = re.compile(r"50 USDT|월 약|\b668\b|38 WHSK|최근 7일")
    det = [f"원고 {i + 1}행: {l[:60]}" for i, l in enumerate(raw.splitlines()) if pat.search(l)]
    for i, d in enumerate(deck):
        for t in d["texts"] + [d["notes"]]:
            if pat.search(t):
                det.append(f"pptx {i + 1}장: {t[:60]}")
    check("A8 '월 약 50 USDT'·7일 숫자 없음", not det, det)

    # A9 team line
    s10 = byname["팀과 마무리"]
    team = strip_md(s10.bullets[0].text) if s10.bullets else ""
    det = [] if team == "박성준, 정유진" else [f"팀 줄: '{team}'"]
    if any("역할" in l for l in screen_lines(s10) + speech_lines(s10)):
        det.append("마무리 장에 '역할'")
    check("A9 팀 줄은 두 이름뿐", not det, det)

    # A10 top-5 mapping table
    m = re.search(r"^## 가장 아플 5문항 대응\n(.*?)(?=^## )", raw, re.S | re.M)
    rows = []
    if m:
        for line in m.group(1).splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5 and cells[0].isdigit():
                rows.append(cells)
    det = []
    bnums = {b.backup for b in backups}
    for c in rows:
        if not c[2].isdigit() or int(c[2]) not in by:
            det.append(f"{c[0]}번 본문 번호 '{c[2]}'")
        bm = re.match(r"백업 (\d+)", c[4])
        if not bm or int(bm.group(1)) not in bnums:
            det.append(f"{c[0]}번 백업 '{c[4]}'")
        else:
            # quoted sentences must be in that main slide's speech or screen
            body = " ".join(screen_lines(by[int(c[2])]) + speech_lines(by[int(c[2])]))
            for q in re.findall(r"\"([^\"]+)\"", c[3]):
                if q not in body:
                    det.append(f"{c[0]}번 인용 문장이 {c[2]}번에 없음: {q[:40]}")
    if len(rows) != 5:
        det.append(f"대응표 행 {len(rows)}개")
    check("A10 5문항 대응표", not det, det)

    # A12 rate undecided on slide 8
    s8 = " ".join(screen_lines(byname["수익 구조"]))
    check("A12 수익 구조 장 요율 미정", "요율" in s8 and "미정" in s8)

    # A13 partnership / audit / AWS claims
    pat = re.compile(r"제휴|협의 중|파트너|감사 완료|AWS")
    det = [f"{sc.section}: {l[:60]}" for sc in allsc for l in screen_lines(sc) + speech_lines(sc) if pat.search(l)]
    check("A13 제휴·감사 완료·AWS 표현 없음", not det, det)

    # B14 order
    det = []
    if [s.num for s in mains] != list(range(1, len(TITLES) + 1)):
        det.append(f"번호 {[s.num for s in mains]}")
    if [s.section for s in mains] != TITLES:
        det.append(f"섹션 제목 {[s.section for s in mains]}")
    tiers = {s.section: s.tier for s in mains}
    det += [f"{k} 구분 '{v}'" for k, v in tiers.items() if v != ("핵심" if k in CORE else "선택")]
    check(f"B14 본문 {len(TITLES)}장 순서, 핵심 {len(CORE)}장", not det, det)

    # B15 / B16 timing
    det, total, full, rows_t = [], 0.0, 0.0, []
    for sc in mains:
        allot = int(sc.seconds)
        if sc.section == "데모":
            ends = re.findall(r"–(\d+):(\d+)", " ".join(sc.speech))
            secs = max(int(mn) * 60 + int(sx) for mn, sx in ends) if ends else 0
        else:
            secs = sum(syllables(l) for l in speech_lines(sc)) / SYLL_PER_SEC
        full += secs
        if sc.tier == "핵심":
            total += secs
        rows_t.append(f"{sc.num:>2} {sc.section} [{sc.tier}]: {secs:5.1f}초 / 배정 {allot}초")
        if secs > allot + 0.05:
            det.append(f"{sc.num}번 {secs:.1f}초 > 배정 {allot}초")
        if not speech_lines(sc):
            det.append(f"{sc.num}번 대본 없음")
    check(f"B15 핵심 대본 합계 {total:.1f}초 ≤ 300초 (전체 {full:.1f}초)", total <= 300, [])
    check("B16 슬라이드별 배정 시간 이내", not det, det + rows_t)

    # B18 slide 9 opens with the pilot
    first = sentences(" ".join(speech_lines(byname["다음 단계와 요청"])))[:1]
    check("B18 다음 단계 장 첫 문장이 파일럿 요청", bool(first) and "파일럿" in first[0], first)

    # B21 backups in the deck
    det = []
    if len(deck) < len(mains) + len(backups):
        det.append(f"pptx {len(deck)}장")
    for b in backups:
        if not any(b.title in " ".join(d["texts"]) for d in deck[len(mains):]):
            det.append(f"백업 {b.backup} 제목이 pptx에 없음")
        if not b.title.endswith("?"):
            det.append(f"백업 {b.backup} 제목이 질문이 아님")
        if not b.evidence:
            det.append(f"백업 {b.backup} 근거 없음")
    if len(backups) < 6:
        det.append(f"백업 {len(backups)}장")
    check("B21 백업 6장 이상, 제목이 질문", not det, det)

    # C25 placeholders
    # `[i]` is an array index in the code panel, not a placeholder
    pat = re.compile(r"\[(?![a-z]\])[^\]]*\]|○○|자리|TODO|TBD|(?<!주문 )초안(?![·과])")  # '주문 초안' is the feature
    det = [f"{sc.section}: {l[:60]}" for sc in allsc for l in screen_lines(sc) + speech_lines(sc) if pat.search(l)]
    for i, d in enumerate(deck):
        for t in d["texts"]:
            if pat.search(t):
                det.append(f"pptx {i + 1}장: {t[:60]}")
    check("C25 자리 표시 없음", not det, det)

    # C26 real QR codes that decode to the right URLs
    det = []
    try:
        i6, i10 = mains.index(s6), mains.index(s10)
        got6 = sorted(decode_qr(p) for p in deck[i6]["pics"] if p.name.startswith("QR"))
        exp6 = sorted(f"https://hsk.blockscout.com/tx/{tx}" for tx in want)
        if got6 != exp6:
            det.append(f"증거 장 QR 디코딩 {got6}")
        got10 = sorted(decode_qr(p) for p in deck[i10]["pics"] if p.name.startswith("QR"))
        exp10 = sorted(re.findall(r"`(https?://[^`]+)`", " ".join(t for t in flat_bullets(s10.bullets))))
        if got10 != exp10 or len(exp10) != 2:
            det.append(f"마무리 장 QR 디코딩 {got10} (기대 {exp10})")
    except ImportError as e:
        det.append(f"QR 디코더 없음: {e}")
    check("C26 QR 디코딩 일치", not det, det)

    # C27 / C28 build log: no placeholders for figures, nothing dropped or overflowing
    det = []
    for i, d in enumerate(deck):
        if any("그림" in t and "자리" in t for t in d["texts"]):
            det.append(f"pptx {i + 1}장 그림 자리 표시")
    check("C27 그림 자리 표시 없음", not det, det)
    det = []
    for i, d in enumerate(deck):
        for key in ("슬라이드에서 뺀", "넘칩니다", "경고", "찾지 못했습니다"):
            if key in d["notes"]:
                det.append(f"pptx {i + 1}장 노트: {key}")
    check("C28 넘침·뺀 문구 0건", not det, det)

    # D29 banned phrases + hype
    bl = banned_phrases() + HYPE
    det = []
    for sc in allsc:
        for l in screen_lines(sc) + speech_lines(sc) + [sc.title]:
            for b in bl:
                if b in l:
                    det.append(f"{sc.section}: '{b}' ← {l[:50]}")
    check(f"D29 금지 표현 {len(bl)}개 0건", not det, det)

    # D30 dashes, emoji, '!', rhetorical questions, contrast construction
    det, contrast = [], 0
    for sc in allsc:
        for l in screen_lines(sc) + speech_lines(sc):
            if sc.section == "데모":
                l = l.split(" — ")[-1]          # parser joins table cells with ' — '
            if "—" in l or "!" in l or re.search(r"[\U0001F300-\U0001FAFF☀-➿]", l):
                det.append(f"{sc.section}: {l[:60]}")
            if "?" in l and sc.section != "데모":
                det.append(f"{sc.section} 물음표: {l[:60]}")
            contrast += len(re.findall(r"아니라", l))
    if contrast > 2:
        det.append(f"'~가 아니라' {contrast}회")
    check("D30 줄표·이모지·느낌표·수사 의문문 없음, 대비 구문 ≤ 2", not det, det)

    # D31 spoken sentence length and numbers per sentence
    det = []
    for sc in allsc:
        for l in speech_lines(sc):
            if sc.section == "데모":
                l = l.split(" — ")[-1]
            for sent in sentences(l):
                sy = syllables(sent)
                nn = len(numbers(sent))
                if sy > 60 or nn > 3:
                    det.append(f"{sc.section}: {sy:.0f}음절, 숫자 {nn}개 ← {sent[:50]}")
    check("D31 대본 한 문장 ≤ 60음절, 숫자 ≤ 3개", not det, det)

    # D32 lines on screen
    det = []
    for sc in allsc:
        n = sum(1 for t in flat_bullets(sc.bullets) if not re.match(r"^(QR|tx )", strip_md(t)))
        n -= sum(1 for b in sc.bullets if b.children and len(strip_md(b.text)) <= 12 and "." not in b.text)
        if sc.layout == "evidence":
            n = len(sc.bullets)
        if n > 6:
            det.append(f"{sc.section}: {n}줄")
    check("D32 화면 본문 6줄 이하", not det, det)

    # F40 no ornaments made of text on screen (kicker labels, step tags, glyphs)
    pat = re.compile(r"STEP|[①-⑳]|[→⇒▶►※★☆✓✔]|^\s*\d{2}\s")
    det = []
    for i, d in enumerate(deck):
        for t in d["texts"]:
            if pat.search(t):
                det.append(f"pptx {i + 1}장: {t[:50]}")
    check("F40 글자 장식 없음(STEP, 원 숫자, 화살표 기호)", not det, det)

    # D33 repeated facts in the script
    spoken = " ".join(l for sc in mains if sc.tier == "핵심" for l in speech_lines(sc))
    det = [f"'{k}' {spoken.count(k)}회" for k in ("516", "QuoterV2·SwapRouter02") if spoken.count(k) > 1]
    if spoken.count("환경은 셋") > 1:
        det.append("환경 셋 설명 반복")
    check("D33 대본에서 같은 사실 반복 없음", not det, det)

    # E37 notes carry the script
    det = []
    order = mains + backups
    for i, sc in enumerate(order):
        if i >= len(deck):
            break
        sp = speech_lines(sc)
        if sp and sp[0][:20] not in deck[i]["notes"]:
            det.append(f"{i + 1}장 노트에 대본 없음")
    check("E37 발표자 노트에 대본", not det, det)

    failed = 0
    for cid, ok, details in results:
        print(("통과 " if ok else "실패 ") + cid)
        if not ok or cid.startswith("B16"):
            for d in details:
                print("      " + d)
        failed += not ok
    print(f"\n{len(results) - failed}/{len(results)} 통과")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
