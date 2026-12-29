#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
이사 복비·전월세 비용 계산기 — 로컬 Playwright 전수 검증

실행 (프로젝트 루트 기준):
    python3 tests/verify.py

동작:
  1) 프로젝트 폴더를 로컬 HTTP 서버(python http.server, 임의 포트)로 띄움
  2) Playwright headless Chromium으로 아래를 검증
     - 정적/SEO 메타·OG·twitter·canonical·JSON-LD FAQPage(10문항)·WebApplication
     - robots.txt / sitemap.xml 존재·내용
     - 공식 요율표(매매·교환 / 임대차) 표 값 6구간씩 DOM 대조
     - 계산 로직: 독립 구현(Python Decimal) 기대값과 대조 (75여 케이스)
       * 매매·교환 구간 경계(5천만·2억·9억·12억·15억)와 한도액(25만·80만)
       * 임대차 구간 경계와 한도액(20만·30만)
       * 월세 환산보증금: ×100, 합계 5천만원 미만 ×70, 경계값(1,000만·39만/40만 등)
       * 부가세: 없음 / 일반과세 10% / 간이과세 약 4%
       * 협의 요율(상한 이하 / 상한 초과)
       * 전월세 전환 계산(전세→월세, 월세→전환율, 법정 상한 5.25%)
       * 관리비 포함 총 주거비(대출이자·계약기간)
     - DOM 입력 → 결과 카드/배지/계산 내역/표 구간 강조/월세 ×70 안내
     - 결과 복사·링크 복사·공유 링크 재진입 복원
     - 전환 계산기·총 주거비 계산기 DOM 동작
     - 체크리스트 22항목 렌더·체크·localStorage 유지·초기화
     - config.js: paidKit(활성·AI 부수익 진단기) / coupangBanner(라이브 활성·1팀 전달 단축 링크·공식 대가성 문구),
       스택 노출·rel="noopener sponsored" 확인
     - 모바일 390px · 데스크톱 1280px 가로 스크롤 0 (초기·결과·체크리스트·FAQ 펼침)
     - 콘솔 에러 / 페이지 에러 / 실패 요청 / 외부 네트워크 요청 0
  3) 스크린샷(previews/landing.png, result.png, mobile_landing.png, mobile_result.png 등)과
     og.png(1200×630)를 저장하고 결과를 tests/report.json 에 기록
"""

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PREVIEWS = os.path.join(ROOT, "previews")
REPORT_PATH = os.path.join(HERE, "report.json")
TODAY = "2026-12-20"
DEPLOY_URL = "https://koreansumilim.github.io/moving-cost-calc/"
AI_FINDER_URL = "https://koreansumilim.github.io/ai-income-finder/"

# Chromium이 요구하는 시스템 라이브러리(작업 환경에 번들된 경로). 없으면 무시.
BUNDLED_LIBS = "/workspace/.local/chromium-deps/root/usr/lib/x86_64-linux-gnu"
if os.path.isdir(BUNDLED_LIBS):
    cur = os.environ.get("LD_LIBRARY_PATH", "")
    if BUNDLED_LIBS not in cur:
        os.environ["LD_LIBRARY_PATH"] = BUNDLED_LIBS + (":" + cur if cur else "")

from playwright.sync_api import sync_playwright  # noqa: E402

KST = timezone(timedelta(hours=9))
OFFICIAL_DISCLOSURE = "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
# 하단 쿠팡 배너 (리벤스 압축팩)
COUPANG_URL = "https://link.coupang.com/a/jCZDWvHXno?subid=webtool"
COUPANG_TITLE = "이사 온 새집 정리 · 부피 줄이는 압축팩"
COUPANG_DESC = "리벤스 매직 이불용 밸브형 압축팩 — 이불·겨울옷 부피를 줄여 이사 짐 정리와 계절 보관에 좋아요"
# 중간 쿠팡 추천 카드 (이사박스 · 입력 폼 바로 아래 네이티브 팁 카드)
MID_COUPANG_URL = "https://link.coupang.com/a/jCZCu9Ozeu?subid=webtool"
MID_COUPANG_KICKER = "💡 이사 준비하며 같이 챙기는 것"
MID_COUPANG_TITLE = "이사박스, 막판에 급하게 사지 말고 미리 챙겨 두세요"
MID_COUPANG_DESC = "코멧 두꺼운 이사박스 3T 3호~7호 5개입 — 책·그릇처럼 무거운 짐을 옮길 때 파손 걱정을 줄여 주는 두꺼운 박스예요."
MID_COUPANG_CTA = "이사박스 살펴보기"

results = []
metrics = {}


def check(cid, name, cond, detail=""):
    ok = bool(cond)
    results.append({"id": cid, "name": name, "ok": ok, "detail": str(detail)})
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {cid} — {name}" + (f" :: {detail}" if detail else ""))
    return ok


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_port(port, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.1)
    return False


class ConsoleTracker:
    """컨텍스트/페이지의 콘솔 에러·페이지 에러·외부 요청 기록"""

    def __init__(self, base_origin):
        self.base_origin = base_origin
        self.console_errors = []
        self.page_errors = []
        self.external_requests = []
        self.failed_requests = []

    def attach(self, page, label=""):
        def on_console(msg):
            if msg.type == "error":
                self.console_errors.append(f"{label}: {msg.text}")

        def on_pageerror(err):
            self.page_errors.append(f"{label}: {err}")

        def on_request(req):
            url = req.url
            if url.startswith("data:") or url.startswith("blob:"):
                return
            if not url.startswith(self.base_origin):
                (self.external_requests.append(f"{label}: {url}") if ("goatcounter" not in url and "gc.zgo.at" not in url) else None)

        def on_failed(req):
            if req.url.startswith("data:"):
                return
            self.failed_requests.append(f"{label}: {req.url} ({req.failure})")

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("request", on_request)
        page.on("requestfailed", on_failed)


def overflow_info(page):
    return page.evaluate(
        """() => {
            const de = document.documentElement;
            const win = window.innerWidth;
            const offenders = [];
            document.querySelectorAll('body *').forEach(el => {
                const cs = getComputedStyle(el);
                if (cs.display === 'none' || cs.visibility === 'hidden') return;
                const r = el.getBoundingClientRect();
                if (r.width > 0 && (r.right > win + 1 || r.left < -1)) {
                    offenders.push({tag: el.tagName, cls: el.className && String(el.className).slice(0, 60), left: Math.round(r.left), right: Math.round(r.right)});
                }
            });
            return {docScrollWidth: de.scrollWidth, bodyScrollWidth: document.body.scrollWidth, innerWidth: win, offenders: offenders.slice(0, 8)};
        }"""
    )


def wait_total(page, won, timeout=5000):
    page.wait_for_function(
        "(want) => { const el = document.querySelector('#result-total'); return el && el.getAttribute('data-won') === String(want); }",
        arg=won,
        timeout=timeout,
    )


def hide_toast(page):
    page.evaluate("() => { const t = document.querySelector('#toast'); if (t) t.hidden = true; }")


def static_header(page, on):
    page.evaluate(
        """(on) => {
            const h = document.querySelector('.site-header');
            if (!h) return;
            h.style.position = on ? 'static' : '';
        }""",
        on,
    )


def radio(page, name, value):
    loc = page.locator(f'input[name="{name}"][value="{value}"]')
    loc.evaluate("el => el.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(40)
    loc.check(force=True)


def set_deal(page, value):
    radio(page, "deal-type", value)


def select_vat(page, value):
    page.select_option("#vat", value)


def make_og_image(browser, path):
    """1200x630 Open Graph 공유 카드 이미지 생성 (브라우저 렌더링)"""
    html = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
      * { box-sizing: border-box; margin: 0; padding: 0; }
      body { width: 1200px; height: 630px; overflow: hidden; font-family: "Noto Sans CJK KR", sans-serif; background: #FCFAF6; }
      .wrap { position: relative; width: 100%; height: 100%; padding: 54px 72px; display: flex; flex-direction: column; justify-content: space-between;
        background: radial-gradient(560px 380px at 100% 0%, #FBD9C2, transparent 66%), radial-gradient(520px 360px at 0% 100%, #D9E8CF, transparent 66%), radial-gradient(480px 320px at 72% 100%, #F7D9E0, transparent 66%), #FCFAF6; }
      .topline { display:flex; justify-content:space-between; font-size:16px; font-weight:800; letter-spacing:2px; color:#5E554D; border-top:2px solid #3A332D; border-bottom:1px solid #DCD0C2; padding:8px 0; }
      .brand { display: flex; align-items: center; gap: 16px; font-weight: 800; font-size: 26px; color: #3A332D; margin-top: 22px; }
      .brand b { color: #9C4A20; }
      .mark { width: 56px; height: 56px; border-radius: 15px; background: #B45A2C; display: flex; align-items: center; justify-content: center; }
      .eyebrow { display: inline-block; margin-top: 14px; padding: 10px 20px; border-radius: 999px; background: #FFFFFF; border: 1px solid #EADCCB; color: #44603A; font-weight: 800; font-size: 21px; }
      h1 { font-family: "Noto Serif CJK KR", serif; font-weight: 900; font-size: 68px; line-height: 1.2; letter-spacing: -3px; color: #3A332D; margin-top: 14px; }
      h1 em { font-style: normal; color: #9C4A20; background: linear-gradient(90deg, #F3C9A9, #F7CBD5); background-repeat: no-repeat; background-size: 100% 36%; background-position: 0 90%; padding: 0 6px; border-radius: 4px; }
      p.sub { margin-top: 14px; font-size: 24px; color: #5E554D; font-weight: 600; }
      .chips { display: flex; gap: 12px; margin-top: 20px; flex-wrap: wrap; }
      .chips span { font-size: 20px; font-weight: 700; padding: 9px 18px; border-radius: 999px; border: 1px solid #EADCCB; background: #FFFFFF; color: #5E554D; }
      .chips span:nth-child(1) { background: #FCE2CF; border-color: #F4CEB2; color: #9C4A20; }
      .chips span:nth-child(2) { background: #E4EEDD; border-color: #CBDEC0; color: #44603A; }
      .chips span:nth-child(3) { background: #F9E2E6; border-color: #EEC3CD; color: #963F56; }
      .chips span:nth-child(4) { background: #E3EDF7; border-color: #C4D6E9; color: #3E6288; }
      .chips span:nth-child(5) { background: #FBF0D2; border-color: #EDD8A0; color: #7E5B10; }
      .num { position: absolute; right: 64px; top: 78px; font-family: "Noto Serif CJK KR", serif; font-size: 140px; font-weight: 900; color: rgba(156, 74, 32, 0.10); letter-spacing: -5px; }
    </style></head><body><div class="wrap">
      <div class="num">복비</div>
      <div>
        <div class="topline"><span>ISSUE 01 · 2026 DECEMBER</span><span>이사 · 주거 가이드</span><span>FREE TOOL</span></div>
        <div class="brand"><span class="mark"><svg width="38" height="38" viewBox="0 0 48 48"><path d="M10 24.5 24 12.5l14 12" fill="none" stroke="#FFFBF6" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/><path d="M14.5 23.5V35h19V23.5" fill="none" stroke="#FFFBF6" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/><circle cx="24" cy="29" r="3.2" fill="#F9E2E6"/><path d="M24 31.5V35" stroke="#F9E2E6" stroke-width="2.8" stroke-linecap="round"/></svg></span>이사비용<b>계산기</b></div>
        <div class="eyebrow">공인중개사법 시행규칙 별표 1 · 주택 중개보수 상한</div>
        <h1>이사 갈 집, 복비는<br><em>얼마까지</em> 낼까?</h1>
        <p class="sub">매매·전세·월세 중개보수 · 월세 환산보증금 · 부가세 · 전월세 전환율 · 주거비</p>
      </div>
      <div class="chips"><span>매매 0.6~0.7%</span><span>임대차 0.3~0.6%</span><span>월세 × 100</span><span>5천만원 미만 × 70</span><span>부가세 10% / 4%</span></div>
    </div></body></html>"""
    page = browser.new_page(viewport={"width": 1200, "height": 630}, device_scale_factor=1)
    page.set_content(html, wait_until="load")
    page.wait_for_timeout(200)
    page.screenshot(path=path)
    page.close()


# ============================================================================
# 독립 구현(Python Decimal) — JS 계산 결과 대조용 기대값
# ============================================================================

SALE_BRACKETS = [
    ("sale-0", Decimal(50000000), Decimal("0.006"), 250000),
    ("sale-1", Decimal(200000000), Decimal("0.005"), 800000),
    ("sale-2", Decimal(900000000), Decimal("0.004"), None),
    ("sale-3", Decimal(1200000000), Decimal("0.005"), None),
    ("sale-4", Decimal(1500000000), Decimal("0.006"), None),
    ("sale-5", None, Decimal("0.007"), None),
]
LEASE_BRACKETS = [
    ("lease-0", Decimal(50000000), Decimal("0.005"), 200000),
    ("lease-1", Decimal(100000000), Decimal("0.004"), 300000),
    ("lease-2", Decimal(600000000), Decimal("0.003"), None),
    ("lease-3", Decimal(1200000000), Decimal("0.004"), None),
    ("lease-4", Decimal(1500000000), Decimal("0.005"), None),
    ("lease-5", None, Decimal("0.006"), None),
]
VAT_RATES = {"none": Decimal("0"), "general": Decimal("0.10"), "simple": Decimal("0.04")}


def dround(x):
    return int(Decimal(x).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def ref_bracket(table, deal):
    for key, up_to, rate, cap in table:
        if up_to is None or deal < up_to:
            return key, rate, cap
    raise AssertionError("no bracket")


def ref_calc(inp):
    typ = inp.get("type", "sale")
    vat_key = inp.get("vat", "none")
    vat_rate = VAT_RATES[vat_key]
    out = {"type": typ, "vatKey": vat_key}
    if typ == "sale":
        if inp.get("price", "") in ("", None):
            return {"ok": False}
        deal = dround(Decimal(str(inp["price"])) * 10000)
        if deal <= 0:
            return {"ok": False}
        table = SALE_BRACKETS
        out["wolseMultiplier"] = 0
    elif typ == "jeonse":
        if inp.get("deposit", "") in ("", None):
            return {"ok": False}
        deal = dround(Decimal(str(inp["deposit"])) * 10000)
        if deal <= 0:
            return {"ok": False}
        table = LEASE_BRACKETS
        out["wolseMultiplier"] = 0
    else:
        dep_s, rent_s = inp.get("deposit", ""), inp.get("rent", "")
        if dep_s in ("", None) or rent_s in ("", None):
            return {"ok": False}
        dep = dround(Decimal(str(dep_s)) * 10000)
        rent = dround(Decimal(str(rent_s)) * 10000)
        if dep < 0 or rent < 0 or dep + rent <= 0:
            return {"ok": False}
        raw = dep + rent * 100
        if raw < Decimal(50000000):
            mult = 70
            deal = dep + rent * 70
        else:
            mult = 100
            deal = raw
        table = LEASE_BRACKETS
        out["wolseMultiplier"] = mult
        if deal <= 0:
            return {"ok": False}

    key, rate, cap = ref_bracket(table, deal)
    pct = rate * 100
    raw_fee = dround(Decimal(deal) * rate)
    capped = cap is not None and raw_fee > cap
    upper_fee = cap if capped else raw_fee
    neg = None
    nr = inp.get("negRate", "")
    if nr not in ("", None):
        try:
            nr_d = Decimal(str(nr))
        except Exception:
            nr_d = Decimal(0)
        if nr_d > 0:
            exceeded = nr_d > pct
            applied = pct if exceeded else nr_d
            neg_raw = dround(Decimal(deal) * applied / 100)
            neg_capped = cap is not None and neg_raw > cap
            neg_fee = cap if neg_capped else neg_raw
            neg = {"inputRate": float(nr_d), "appliedRate": float(applied), "exceeded": bool(exceeded), "fee": neg_fee}
    fee = neg["fee"] if neg else upper_fee
    vat_amount = 0 if vat_key == "none" else dround(Decimal(fee) * vat_rate)
    out.update({
        "ok": True,
        "dealAmount": int(deal),
        "bracketKey": key,
        "ratePct": float(pct),
        "rawFee": int(raw_fee),
        "capped": bool(capped),
        "upperFee": int(upper_fee),
        "appliedFee": int(fee),
        "vatAmount": int(vat_amount),
        "totalWithVat": int(fee + vat_amount),
        "bothSides": int(fee * 2),
        "bothSidesWithVat": int((fee + vat_amount) * 2),
        "negotiated": neg,
    })
    return out


def pure_cases():
    """(id, 설명, 입력, 기대값) — 기대값은 ref_calc()가 독립 계산"""
    cases = []

    def add(cid, name, inp):
        cases.append({"id": cid, "name": name, "input": inp, "expect": ref_calc(inp)})

    # --- 매매·교환: 구간 경계와 한도액 ---
    add("sale.low", "매매 3천만원 — 0.6% (한도 미적용)", {"type": "sale", "price": "3000", "vat": "none"})
    add("sale.low-cap", "매매 4,999만원 — 0.6% 산출 후 25만원 한도", {"type": "sale", "price": "4999", "vat": "none"})
    add("sale.cap-edge-under", "매매 4,100만원 — 24만 6천원 (한도 이하)", {"type": "sale", "price": "4100", "vat": "none"})
    add("sale.cap-edge-hit", "매매 4,200만원 — 25만 2천원 → 25만원 한도", {"type": "sale", "price": "4200", "vat": "none"})
    add("sale.b1-low", "매매 5,000만원 — 0.5% 구간 시작", {"type": "sale", "price": "5000", "vat": "none"})
    add("sale.b1-1eok", "매매 1억원 — 0.5% = 50만원", {"type": "sale", "price": "10000", "vat": "none"})
    add("sale.b1-cap-under", "매매 1억 5,999만원 — 79만 9,950원 (한도 80만 미만)", {"type": "sale", "price": "15999", "vat": "none"})
    add("sale.b1-cap-exact", "매매 1억 6,000만원 — 정확히 80만원", {"type": "sale", "price": "16000", "vat": "none"})
    add("sale.b1-cap-hit", "매매 1억 9,999만원 — 99만 9,950원 → 80만원 한도", {"type": "sale", "price": "19999", "vat": "none"})
    add("sale.b2-start", "매매 2억원 — 0.4% 구간 시작", {"type": "sale", "price": "20000", "vat": "none"})
    add("sale.b2-3eok", "매매 3억원 — 0.4% = 120만원", {"type": "sale", "price": "30000", "vat": "none"})
    add("sale.b2-6eok", "매매 6억원 — 0.4% = 240만원", {"type": "sale", "price": "60000", "vat": "none"})
    add("sale.b2-default", "매매 8억 5,000만원 — 0.4% = 340만원", {"type": "sale", "price": "85000", "vat": "none"})
    add("sale.b2-end", "매매 8억 9,999만원 — 0.4% = 359만 9,960원", {"type": "sale", "price": "89999", "vat": "none"})
    add("sale.b3-start", "매매 9억원 — 0.5% 구간 시작", {"type": "sale", "price": "90000", "vat": "none"})
    add("sale.b3-10eok", "매매 10억원 — 0.5% = 500만원", {"type": "sale", "price": "100000", "vat": "none"})
    add("sale.b3-end", "매매 11억 9,999만원 — 0.5% = 599만 9,950원", {"type": "sale", "price": "119999", "vat": "none"})
    add("sale.b4-start", "매매 12억원 — 0.6% 구간 시작", {"type": "sale", "price": "120000", "vat": "none"})
    add("sale.b4-13eok", "매매 13억원 — 0.6% = 780만원", {"type": "sale", "price": "130000", "vat": "none"})
    add("sale.b4-end", "매매 14억 9,999만원 — 0.6% = 899만 9,940원", {"type": "sale", "price": "149999", "vat": "none"})
    add("sale.b5-start", "매매 15억원 — 0.7% 구간 시작", {"type": "sale", "price": "150000", "vat": "none"})
    add("sale.b5-20eok", "매매 20억원 — 0.7% = 1,400만원", {"type": "sale", "price": "200000", "vat": "none"})
    add("sale.b5-50eok", "매매 50억원 — 0.7% = 3,500만원", {"type": "sale", "price": "500000", "vat": "none"})
    add("sale.zero", "매매 0원 — 입력 오류", {"type": "sale", "price": "0", "vat": "none"})
    add("sale.empty", "매매 금액 미입력 — 입력 오류", {"type": "sale", "price": "", "vat": "none"})

    # --- 임대차(전세): 구간 경계와 한도액 ---
    add("lease.3000", "전세 3,000만원 — 0.5% = 15만원", {"type": "jeonse", "deposit": "3000", "vat": "none"})
    add("lease.4999-cap", "전세 4,999만원 — 24만 9,950원 → 20만원 한도", {"type": "jeonse", "deposit": "4999", "vat": "none"})
    add("lease.4000-cap-edge", "전세 4,000만원 — 정확히 20만원 (한도)", {"type": "jeonse", "deposit": "4000", "vat": "none"})
    add("lease.5000", "전세 5,000만원 — 0.4% = 20만원", {"type": "jeonse", "deposit": "5000", "vat": "none"})
    add("lease.7500", "전세 7,500만원 — 0.4% = 30만원", {"type": "jeonse", "deposit": "7500", "vat": "none"})
    add("lease.9999-cap", "전세 9,999만원 — 39만 9,960원 → 30만원 한도", {"type": "jeonse", "deposit": "9999", "vat": "none"})
    add("lease.1eok", "전세 1억원 — 0.3% = 30만원", {"type": "jeonse", "deposit": "10000", "vat": "none"})
    add("lease.3eok", "전세 3억원 — 0.3% = 90만원", {"type": "jeonse", "deposit": "30000", "vat": "none"})
    add("lease.5eok", "전세 5억원 — 0.3% = 150만원", {"type": "jeonse", "deposit": "50000", "vat": "none"})
    add("lease.59999", "전세 5억 9,999만원 — 0.3% = 179만 9,970원", {"type": "jeonse", "deposit": "59999", "vat": "none"})
    add("lease.6eok", "전세 6억원 — 0.4% 구간 시작", {"type": "jeonse", "deposit": "60000", "vat": "none"})
    add("lease.9eok", "전세 9억원 — 0.4% = 360만원", {"type": "jeonse", "deposit": "90000", "vat": "none"})
    add("lease.12eok", "전세 12억원 — 0.5% 구간 시작", {"type": "jeonse", "deposit": "120000", "vat": "none"})
    add("lease.13eok", "전세 13억원 — 0.5% = 650만원", {"type": "jeonse", "deposit": "130000", "vat": "none"})
    add("lease.15eok", "전세 15억원 — 0.6% 구간 시작", {"type": "jeonse", "deposit": "150000", "vat": "none"})
    add("lease.20eok", "전세 20억원 — 0.6% = 1,200만원", {"type": "jeonse", "deposit": "200000", "vat": "none"})

    # --- 월세: 환산보증금 ×100 / 5천만원 미만 ×70 ---
    add("wolse.500-40", "월세 보증금 500만·월 40만 — 4,500만(<5천만) → ×70 = 3,300만 → 0.5% = 165,000원", {"type": "wolse", "deposit": "500", "rent": "40", "vat": "none"})
    add("wolse.1000-39", "월세 보증금 1,000만·월 39만 — 4,900만 → ×70 = 3,730만 → 186,500원", {"type": "wolse", "deposit": "1000", "rent": "39", "vat": "none"})
    add("wolse.1000-40", "월세 보증금 1,000만·월 40만 — 정확히 5,000만 → ×100 유지 → 0.4% = 20만원", {"type": "wolse", "deposit": "1000", "rent": "40", "vat": "none"})
    add("wolse.1000-50", "월세 보증금 1,000만·월 50만 — 6,000만 → 0.4% = 24만원", {"type": "wolse", "deposit": "1000", "rent": "50", "vat": "none"})
    add("wolse.2000-70", "월세 보증금 2,000만·월 70만 — 9,000만 → 36만원 → 한도 30만원", {"type": "wolse", "deposit": "2000", "rent": "70", "vat": "none"})
    add("wolse.5000-80", "월세 보증금 5,000만·월 80만 — 1억 3,000만 → 0.3% = 39만원", {"type": "wolse", "deposit": "5000", "rent": "80", "vat": "none"})
    add("wolse.10000-100", "월세 보증금 1억·월 100만 — 2억 → 0.3% = 60만원", {"type": "wolse", "deposit": "10000", "rent": "100", "vat": "none"})
    add("wolse.30000-150", "월세 보증금 3억·월 150만 — 4억 5,000만 → 0.3% = 135만원", {"type": "wolse", "deposit": "30000", "rent": "150", "vat": "none"})
    add("wolse.80000-150", "월세 보증금 8억·월 150만 — 9억 5,000만 → 0.4% = 380만원", {"type": "wolse", "deposit": "80000", "rent": "150", "vat": "none"})
    add("wolse.0-30", "월세 보증금 0·월 30만 — 3,000만(<5천만) → ×70 = 2,100만 → 0.5% = 105,000원", {"type": "wolse", "deposit": "0", "rent": "30", "vat": "none"})
    add("wolse.4500-5", "월세 보증금 4,500만·월 5만 — 정확히 5,000만 → ×100 → 20만원", {"type": "wolse", "deposit": "4500", "rent": "5", "vat": "none"})
    add("wolse.4500-6", "월세 보증금 4,500만·월 6만 — 5,100만 → ×100 유지 → 0.4% = 20만 4,000원", {"type": "wolse", "deposit": "4500", "rent": "6", "vat": "none"})
    add("wolse.4899-1", "월세 보증금 4,899만·월 1만 — 4,999만 → ×70 = 4,969만 → 0.5% = 24만 8,450원", {"type": "wolse", "deposit": "4899", "rent": "1", "vat": "none"})
    add("wolse.4900-1", "월세 보증금 4,900만·월 1만 — 정확히 5,000만 → ×100 → 20만원", {"type": "wolse", "deposit": "4900", "rent": "1", "vat": "none"})
    add("wolse.800-50", "월세 보증금 800만·월 50만 — 5,800만 → 0.4% = 23만 2,000원", {"type": "wolse", "deposit": "800", "rent": "50", "vat": "none"})
    add("wolse.zero", "월세 보증금 0·월세 0 — 입력 오류", {"type": "wolse", "deposit": "0", "rent": "0", "vat": "none"})
    add("wolse.rent-empty", "월세 미입력 — 입력 오류", {"type": "wolse", "deposit": "1000", "rent": "", "vat": "none"})

    # --- 부가세 옵션 ---
    add("vat.sale-general", "매매 8.5억 · 일반과세 10%", {"type": "sale", "price": "85000", "vat": "general"})
    add("vat.sale-simple", "매매 8.5억 · 간이과세 4%", {"type": "sale", "price": "85000", "vat": "simple"})
    add("vat.sale-cap-simple", "매매 4,999만(한도 25만) · 간이과세 4% → 1만원", {"type": "sale", "price": "4999", "vat": "simple"})
    add("vat.lease-general", "전세 3,000만(15만원) · 일반과세 10% → 1만 5천원", {"type": "jeonse", "deposit": "3000", "vat": "general"})
    add("vat.lease-simple", "전세 3,000만(15만원) · 간이과세 4% → 6,000원", {"type": "jeonse", "deposit": "3000", "vat": "simple"})
    add("vat.sale-low-simple", "매매 3,000만(18만원) · 간이과세 4% → 7,200원", {"type": "sale", "price": "3000", "vat": "simple"})
    add("vat.wolse-general", "월세 1,000/39(186,500원) · 일반과세 10% → 18,650원", {"type": "wolse", "deposit": "1000", "rent": "39", "vat": "general"})

    # --- 협의 요율 ---
    add("neg.sale-under", "매매 8.5억 · 협의 요율 0.3% (상한 0.4% 이하)", {"type": "sale", "price": "85000", "vat": "none", "negRate": "0.3"})
    add("neg.sale-equal", "매매 8.5억 · 협의 요율 0.4% (상한과 동일)", {"type": "sale", "price": "85000", "vat": "none", "negRate": "0.4"})
    add("neg.sale-over", "매매 8.5억 · 협의 요율 0.65% → 상한요율 0.4% 적용", {"type": "sale", "price": "85000", "vat": "none", "negRate": "0.65"})
    add("neg.sale-low-over", "매매 3,000만 · 협의 요율 0.55% → 상한요율 0.6% 이하이므로 그대로 적용", {"type": "sale", "price": "3000", "vat": "general", "negRate": "0.55"})
    add("neg.lease-9eok", "전세 9억 · 협의 요율 0.35% (상한 0.4% 이하)", {"type": "jeonse", "deposit": "90000", "vat": "none", "negRate": "0.35"})
    add("neg.lease-cap", "전세 9,000만 · 협의 요율 0.39% → 35만 1,000원 → 한도 30만원", {"type": "jeonse", "deposit": "9000", "vat": "none", "negRate": "0.39"})
    add("neg.sale-1eok-over", "매매 1억 · 협의 요율 0.65% → 상한 0.5% 적용", {"type": "sale", "price": "10000", "vat": "none", "negRate": "0.65"})
    add("neg.zero-ignored", "매매 8.5억 · 협의 요율 0 입력 → 상한요율 적용", {"type": "sale", "price": "85000", "vat": "none", "negRate": "0"})

    return cases


# ============================================================================
# 메인 검증
# ============================================================================

def main():
    started = datetime.now(KST)
    os.makedirs(PREVIEWS, exist_ok=True)
    port = free_port()
    server = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", ROOT],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    assert wait_port(port), "로컬 HTTP 서버 시작 실패"
    base = f"http://127.0.0.1:{port}/"
    base_origin = f"http://127.0.0.1:{port}"

    try:
        # ---------------- 정적 파일 검사 ----------------
        index_path = os.path.join(ROOT, "index.html")
        with open(index_path, "r", encoding="utf-8") as f:
            html = f.read()
        with open(os.path.join(ROOT, "config.js"), "r", encoding="utf-8") as f:
            cfg_text = f.read()
        with open(os.path.join(ROOT, "app.js"), "r", encoding="utf-8") as f:
            app_text = f.read()
        with open(os.path.join(ROOT, "robots.txt"), "r", encoding="utf-8") as f:
            robots = f.read()
        with open(os.path.join(ROOT, "sitemap.xml"), "r", encoding="utf-8") as f:
            sitemap_text = f.read()

        check("static.files", "index.html·styles.css·app.js·config.js·robots.txt·sitemap.xml·.nojekyll 존재",
              all(os.path.exists(os.path.join(ROOT, n)) for n in ["index.html", "styles.css", "app.js", "config.js", "robots.txt", "sitemap.xml", ".nojekyll"]))

        title_m = re.search(r"<title>(.*?)</title>", html, re.S)
        title = title_m.group(1).strip() if title_m else ""
        check("seo.title", "title에 이사 복비·전월세·중개보수 키워드 포함",
              "이사 복비" in title and "전월세" in title and "중개보수" in title and 20 <= len(title) <= 100, title)

        desc_m = re.search(r'<meta name="description" content="([^"]*)"', html)
        desc = desc_m.group(1) if desc_m else ""
        check("seo.description", "meta description 80~240자 + 중개보수·환산보증금·부가세 포함",
              80 <= len(desc) <= 240 and "중개보수" in desc and "환산보증금" in desc and "부가세" in desc, f"{len(desc)}자")

        r = urllib.request.urlopen(base + "robots.txt", timeout=5)
        robots_http = r.read().decode("utf-8")
        check("seo.robots", "robots.txt 200 · Allow + Sitemap 절대 URL", r.status == 200 and "Allow: /" in robots_http and ("Sitemap: " + DEPLOY_URL + "sitemap.xml") in robots_http, robots.strip().replace("\n", " / "))

        r = urllib.request.urlopen(base + "sitemap.xml", timeout=5)
        sm_http = r.read().decode("utf-8")
        try:
            root_xml = ET.fromstring(sm_http)
            ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            locs = [el.text for el in root_xml.findall(".//sm:loc", ns)]
            ok_sm = r.status == 200 and locs == [DEPLOY_URL]
        except Exception as e:
            locs = []
            ok_sm = False
        check("seo.sitemap", "sitemap.xml 200 · 유효 XML · loc = 배포 URL", ok_sm, str(locs))

        check("seo.canonical", "canonical = 배포 URL", f'<link rel="canonical" href="{DEPLOY_URL}">' in html)
        check("seo.verify_meta", "Google 서치 콘솔 소유권 확인 메타 태그 존재", '<meta name="google-site-verification" content="mgAqCzNkf-Hafx-MFRhesnmiX5JUXHTx2pTtI01GIb0" />' in html)
        check("design.eyebrow_2027", "히어로 배지에 2027년 기준 현행 법정 요율 명시", "2027년 기준 현행 법정 요율 (2021.10.19 개정 유지)" in html)
        og_checks = [
            ('property="og:type" content="website"', "og:type=website"),
            ('property="og:locale" content="ko_KR"', "og:locale=ko_KR"),
            (f'property="og:url" content="{DEPLOY_URL}"', "og:url"),
            (f'property="og:image" content="{DEPLOY_URL}previews/og.png"', "og:image 절대 URL"),
            ('property="og:image:width" content="1200"', "og:image:width 1200"),
            ('property="og:image:height" content="630"', "og:image:height 630"),
            ('name="twitter:card" content="summary_large_image"', "twitter:card"),
            (f'name="twitter:image" content="{DEPLOY_URL}previews/og.png"', "twitter:image"),
            ('name="robots" content="index, follow"', "robots index,follow"),
            ('name="viewport"', "viewport meta"),
            ('<html lang="ko">', "lang=ko"),
        ]
        missing = [n for frag, n in og_checks if frag not in html]
        check("seo.og", "OG·twitter·robots·viewport 메타 완비", not missing, "누락: " + ", ".join(missing) if missing else "11항목")

        # JSON-LD
        lds = re.findall(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.S)
        faq_ld = None
        app_ld = None
        parse_errors = []
        for raw in lds:
            try:
                obj = json.loads(raw)
                if obj.get("@type") == "FAQPage":
                    faq_ld = obj
                elif obj.get("@type") == "WebApplication":
                    app_ld = obj
            except Exception as e:
                parse_errors.append(str(e))
        qs = faq_ld["mainEntity"] if faq_ld else []
        faq_ok = bool(faq_ld) and len(qs) >= 10 and all(q.get("@type") == "Question" and q.get("name") and q.get("acceptedAnswer", {}).get("@type") == "Answer" and len(q.get("acceptedAnswer", {}).get("text", "")) >= 40 for q in qs)
        check("seo.jsonld.faq", "JSON-LD FAQPage 유효 · 10문항 이상 · 답변 40자↑", faq_ok and not parse_errors, f"{len(qs)}문항" + (f" / 오류 {parse_errors}" if parse_errors else ""))
        check("seo.jsonld.app", "JSON-LD WebApplication 유효 · url = 배포 URL · 무료 Offer",
              bool(app_ld) and app_ld.get("url") == DEPLOY_URL and app_ld.get("offers", {}).get("price") == "0" and app_ld.get("applicationCategory") == "FinanceApplication",
              (app_ld or {}).get("url", ""))

        # 공식 출처 링크 · 면책
        for frag, cid, name in [
            ("https://www.law.go.kr/", "source.law", "국가법령정보센터 공인중개사법 시행규칙 링크"),
            ("irts.molit.go.kr", "source.molit", "국토교통부 전자계약시스템 중개보수 요율표 링크"),
            ("land.seoul.go.kr", "source.seoul", "서울시 부동산 중개보수 안내 링크"),
            ("easylaw.go.kr", "source.easylaw", "법제처 찾기쉬운 생활법령정보 링크"),
        ]:
            check(cid, name, frag in html and 'target="_blank"' in html)
        check("legal.disclaimer", "하단 참고용 모의계산 면책 문구 존재",
              'id="disclaimer"' in html and "참고용 모의계산" in html and "법률·세무 자문이 아닙니다" in html and "부가세 과세유형" in html)
        check("static.no_external_scripts", "외부 CDN 스크립트·스타일·폰트 없음 (자체 파일만)",
              not re.search(r'<script[^>]+src="https?://', html) and not re.search(r'<link[^>]+href="https?://', html.replace(DEPLOY_URL, "")))

        # config.js 기본값
        check("config.siteUrl", "config.js siteUrl = 배포 URL", f"siteUrl: '{DEPLOY_URL}'" in cfg_text, DEPLOY_URL)
        check("config.paidKit", "config.js paidKit 활성 · AI 부수익 진단기 URL · rel=noopener",
              "paidKit:" in cfg_text and "enabled: true" in cfg_text.split("paidKit:")[1].split("coupangBanner:")[0]
              and AI_FINDER_URL in cfg_text and "주거비 아끼고 부수익 더하기" in cfg_text
              and "퇴근 후 하루 1시간, 나에게 맞는 AI 부수익 루트 1분 진단" in cfg_text
              and "1분 무료 진단 해보기" in cfg_text and "rel: 'noopener'" in cfg_text)
        cm_block = cfg_text.split("coupangMidBanner:")[1].split("coupangBanner:")[0] if "coupangMidBanner:" in cfg_text else ""
        check("config.coupang_mid", "config.js coupangMidBanner 라이브 활성(enabled:true) · 지정 제목·설명·단축 링크·공식 대가성 문구 포함",
              "enabled: true" in cm_block and OFFICIAL_DISCLOSURE in cm_block and "disclosure:" in cm_block
              and ("kicker: '" + MID_COUPANG_KICKER + "'") in cm_block
              and ("title: '" + MID_COUPANG_TITLE + "'") in cm_block
              and ("description: '" + MID_COUPANG_DESC + "'") in cm_block
              and ("url: '" + MID_COUPANG_URL + "'") in cm_block
              and ("ctaLabel: '" + MID_COUPANG_CTA + "'") in cm_block
              and "badge:" not in cm_block,
              "coupangMidBanner → " + MID_COUPANG_URL)
        cp_block = cfg_text.split("coupangBanner:")[1] if "coupangBanner:" in cfg_text else ""
        check("config.coupang", "config.js coupangBanner 라이브 활성(enabled:true) · 지정 제목·설명·단축 링크·공식 대가성 문구 포함",
              "enabled: true" in cp_block and OFFICIAL_DISCLOSURE in cp_block and "disclosure:" in cp_block
              and ("title: '" + COUPANG_TITLE + "'") in cp_block
              and ("description: '" + COUPANG_DESC + "'") in cp_block
              and ("url: '" + COUPANG_URL + "'") in cp_block
              and "ctaLabel: '쿠팡에서 보기'" in cp_block
              and "rel" not in cp_block.lower().split("disclosure")[0][-40:],
              "coupangBanner → " + COUPANG_URL)

        # ---------------- Playwright ----------------
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            tracker = ConsoleTracker(base_origin)
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
            page = ctx.new_page()
            tracker.attach(page, "desktop")

            page.goto(base, wait_until="load")
            page.wait_for_timeout(250)
            static_header(page, True)

            # 초기 로딩
            check("load.title", "페이지 title·h1 렌더", page.title().startswith("이사 복비") and "복비" in page.locator("h1").inner_text())
            check("load.one_h1", "h1 태그 1개", page.locator("h1").count() == 1)
            check("load.default", "기본값: 매매 8.5억 · 일반과세 10% → 340만원 (data-won=3400000)",
                  page.locator("#result-total").get_attribute("data-won") == "3400000" and page.locator("#result-total").inner_text().strip() == "340만원",
                  page.locator("#result-total").inner_text())
            check("load.default_badges", "기본 결과 배지: 매매·교환 / 2억~9억 미만 / 0.4% / 한도액 없음 / 부가세 10% 별도",
                  all(t in page.locator("#result-badges").inner_text() for t in ["매매·교환", "2억원 이상 ~ 9억원 미만", "상한요율 0.4%", "한도액 없음", "부가세 10% 별도"]))
            check("load.default_rows", "기본 계산 내역: 산출식 850,000,000원 × 0.4% = 3,400,000원 · 상한 340만원 · 부가세 34만원 · 합계 374만원 · 양쪽 680만원",
                  "850,000,000원 × 0.4% = 3,400,000원" in page.locator('#breakdown [data-key="formula"] dd').inner_text()
                  and page.locator('#breakdown [data-key="fee"] dd').get_attribute("data-won") == "3400000"
                  and page.locator('#breakdown [data-key="vat"] dd').get_attribute("data-won") == "340000"
                  and page.locator('#breakdown [data-key="total-vat"] dd').get_attribute("data-won") == "3740000"
                  and page.locator('#breakdown [data-key="both"] dd').get_attribute("data-won") == "6800000")
            check("load.highlight", "요율표에서 현재 구간(매매 2억~9억 미만) 강조",
                  page.locator('.rate-table tr[data-row="sale-2"]').get_attribute("class") or "",
                  page.locator(".rate-table tr.is-active").get_attribute("data-row"))
            check("load.highlight_count", "강조 행은 정확히 1개", page.locator(".rate-table tr.is-active").count() == 1)

            # 에디토리얼 구조·디자인 요소 (히어로 요약 타일 · 매매/전세/월세 세그먼트 카드 · 체크리스트 2단)
            check("design.hero_summary", "히어로 요약 타일 4개 (매매·임대차·월세 환산·부가세) · 링크 연결",
                  page.locator(".summary-tile").count() == 4
                  and all(t in page.locator(".hero-summary").inner_text() for t in ["매매·교환 상한요율", "임대차 상한요율", "월세 환산보증금", "부가세", "×70", "10% / 4%"])
                  and page.locator(".summary-tile.tile-apricot").count() == 1 and page.locator(".summary-tile.tile-sage").count() == 1
                  and page.locator(".summary-tile.tile-rose").count() == 1 and page.locator(".summary-tile.tile-blue").count() == 1)
            seg_cards = page.locator(".segmented-cards .seg-option")
            check("design.segment_cards", "매매·전세·월세 세그먼트 카드 3개 (살구·세이지·로즈 톤 · 요율 요약 포함)",
                  seg_cards.count() == 3
                  and page.locator(".seg-sale").count() == 1 and page.locator(".seg-jeonse").count() == 1 and page.locator(".seg-wolse").count() == 1
                  and all(s in page.locator(".segmented-cards").inner_text() for s in ["매매·교환", "전세", "월세", "0.6% ~ 0.7%", "0.3% ~ 0.6%", "×100 · ×70"]))
            order_ok = page.evaluate("() => { const a = document.querySelector('#checklist'), b = document.querySelector('#tools'); return !!(a && b && (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)); }")
            check("design.structure", "구조: 히어로 요약 → 세그먼트 카드 계산기 → 이사 체크리스트 2단 그리드 → 보조 도구", order_ok)
            cols = page.evaluate("() => { const g = document.querySelector('#checklist-groups'); return getComputedStyle(g).gridTemplateColumns.split(' ').length; }")
            check("design.checklist_2col", "데스크톱 체크리스트 2단 그리드", cols == 2, f"columns={cols}")
            pastel = page.evaluate("""() => {
                const pick = s => { const el = document.querySelector(s); return el ? getComputedStyle(el).backgroundImage : ''; };
                const body = getComputedStyle(document.body).backgroundColor;
                return { apricot: pick('.tile-apricot'), sage: pick('.tile-sage'), rose: pick('.tile-rose'), blue: pick('.tile-blue'),
                         segSale: pick('.seg-sale .seg-label'), segJeonse: pick('.seg-jeonse .seg-label'), segWolse: pick('.seg-wolse .seg-label'),
                         result: pick('#result-card'), body: body };
            }""")
            check("design.pastel", "파스텔 멀티컬러(살구·세이지·로즈·소프트블루) 그라디언트 카드 적용",
                  all("gradient" in (pastel[k] or "") for k in ["apricot", "sage", "rose", "blue", "segSale", "segJeonse", "segWolse", "result"]),
                  f"body={pastel['body']}")

            # 요율표 표 값 (공식 별표 1)
            sale_rows = page.locator("#table-sale tbody tr").all()
            lease_rows = page.locator("#table-lease tbody tr").all()
            sale_expect = [
                ("5천만원 미만", "0.6%", "25만원"), ("5천만원 이상 ~ 2억원 미만", "0.5%", "80만원"),
                ("2억원 이상 ~ 9억원 미만", "0.4%", "-"), ("9억원 이상 ~ 12억원 미만", "0.5%", "-"),
                ("12억원 이상 ~ 15억원 미만", "0.6%", "-"), ("15억원 이상", "0.7%", "-"),
            ]
            lease_expect = [
                ("5천만원 미만", "0.5%", "20만원"), ("5천만원 이상 ~ 1억원 미만", "0.4%", "30만원"),
                ("1억원 이상 ~ 6억원 미만", "0.3%", "-"), ("6억원 이상 ~ 12억원 미만", "0.4%", "-"),
                ("12억원 이상 ~ 15억원 미만", "0.5%", "-"), ("15억원 이상", "0.6%", "-"),
            ]
            sale_dom = [tuple(c.inner_text().strip() for c in row.locator("th, td").all()) for row in sale_rows]
            lease_dom = [tuple(c.inner_text().strip() for c in row.locator("th, td").all()) for row in lease_rows]
            check("rates.sale_table", "매매·교환 요율표 6구간 값 공식 별표 1과 일치", sale_dom == sale_expect, str(sale_dom))
            check("rates.lease_table", "임대차 요율표 6구간 값 공식 별표 1과 일치", lease_dom == lease_expect, str(lease_dom))

            # 배너 슬롯 기본 상태
            check("slots.paidKit_active", "AI 부수익 진단기 배너 활성 상태 (slot-state=active)",
                  page.locator("#paid-kit-slot").get_attribute("data-slot-state") == "active"
                  and page.locator("#paid-kit-slot").is_visible())
            cta = page.locator("#paid-kit-cta")
            check("slots.paidKit_cta", "진단기 CTA: URL·문구·target=_blank·rel=noopener",
                  cta.get_attribute("href") == AI_FINDER_URL and "1분 무료 진단 해보기" in cta.inner_text()
                  and cta.get_attribute("target") == "_blank" and cta.get_attribute("rel") == "noopener",
                  f"{cta.get_attribute('href')} | {cta.get_attribute('rel')}")
            kit_text = page.locator("#paid-kit-slot").inner_text()
            check("slots.paidKit_copy", "진단기 배너 배지·제목 문구", all(t in kit_text for t in ["주거비 아끼고 부수익 더하기", "퇴근 후 하루 1시간, 나에게 맞는 AI 부수익 루트 1분 진단"]))
            check("slots.coupang_active", "쿠팡 배너 활성 상태(slot-state=active · 노출) · 지정 제목·설명·공식 대가성 문구·CTA",
                  page.locator("#coupang-banner-slot").get_attribute("data-slot-state") == "active"
                  and page.locator("#coupang-banner-slot").is_visible()
                  and page.locator("#coupang-banner").is_visible()
                  and page.locator("#coupang-disclosure").inner_text().strip() == OFFICIAL_DISCLOSURE
                  and COUPANG_TITLE in page.locator("#coupang-banner-slot").inner_text()
                  and COUPANG_DESC in page.locator("#coupang-banner-slot").inner_text()
                  and page.locator("#coupang-cta").inner_text().strip() == "쿠팡에서 보기"
                  and page.locator("#coupang-cta").get_attribute("href") == COUPANG_URL
                  and page.locator("#coupang-cta").get_attribute("target") == "_blank"
                  and page.locator("#coupang-cta").get_attribute("rel") == "noopener sponsored",
                  f"{COUPANG_URL} | rel={page.locator('#coupang-cta').get_attribute('rel')}")
            mid_card = page.locator("#coupang-mid-card")
            mid_foot_css = page.evaluate("() => { const el = document.querySelector('.tip-pick-foot'); if (!el) return null; const cs = getComputedStyle(el); return {fs: cs.fontSize, color: cs.color}; }")
            check("slots.coupang_mid_active", "중간 쿠팡 팁 카드 활성(입력 폼 바로 아래 · 첫 로드부터 노출) · 지정 문구·단축 링크·카드 전체 클릭·공식 대가성 문구",
                  page.locator("#coupang-mid-slot").get_attribute("data-slot-state") == "active"
                  and page.locator("#coupang-mid-slot").is_visible()
                  and mid_card.is_visible()
                  and mid_card.evaluate("el => el.tagName") == "A"
                  and page.locator("#coupang-mid-disclosure").inner_text().strip() == OFFICIAL_DISCLOSURE
                  and MID_COUPANG_KICKER in page.locator("#coupang-mid-slot").inner_text()
                  and MID_COUPANG_TITLE in page.locator("#coupang-mid-slot").inner_text()
                  and MID_COUPANG_DESC in page.locator("#coupang-mid-slot").inner_text()
                  and "쿠팡 파트너스" in mid_card.inner_text()
                  and MID_COUPANG_CTA in page.locator("#coupang-mid-cta").inner_text()
                  and mid_card.get_attribute("href") == MID_COUPANG_URL
                  and mid_card.get_attribute("target") == "_blank"
                  and mid_card.get_attribute("rel") == "noopener sponsored"
                  and page.locator("#coupang-mid-card .promo-badge").count() == 0
                  and mid_foot_css is not None and mid_foot_css["fs"] == "11px",
                  f"{MID_COUPANG_URL} | rel={mid_card.get_attribute('rel')} | foot={mid_foot_css}")
            fc_box = page.locator(".calc-form-card").bounding_box()
            cm_box = mid_card.bounding_box()
            check("slots.coupang_mid_position", "중간 쿠팡 팁 카드가 입력 폼 카드 바로 아래에 배치(계산 전 첫 로드부터 보이는 위치)",
                  fc_box and cm_box and cm_box["y"] >= fc_box["y"] + fc_box["height"] - 1
                  and (cm_box["y"] - (fc_box["y"] + fc_box["height"])) <= 40
                  and abs(cm_box["x"] - fc_box["x"]) <= 2,
                  f"form bottom={fc_box['y'] + fc_box['height']:.0f} / mid top={cm_box['y']:.0f}")

            # ---------------- 계산 로직: API 대조 ----------------
            cases = pure_cases()
            api_out = page.evaluate(
                """(cases) => cases.map(c => {
                    const r = window.MovingCalc.calculate(c.input);
                    if (!r.ok) return { ok: false, error: r.error };
                    const out = { ok: true, dealAmount: r.dealAmount, bracketKey: r.bracketKey, ratePct: r.ratePct,
                        rawFee: r.rawFee, capped: r.capped, upperFee: r.upperFee, appliedFee: r.appliedFee,
                        vatAmount: r.vatAmount, totalWithVat: r.totalWithVat, bothSides: r.bothSides,
                        bothSidesWithVat: r.bothSidesWithVat, wolseMultiplier: r.wolseMultiplier, negotiated: r.negotiated };
                    return out;
                })""",
                [{"input": c["input"]} for c in cases],
            )
            for c, got in zip(cases, api_out):
                exp = c["expect"]
                if not exp.get("ok"):
                    ok = (got.get("ok") is False)
                    detail = f"error={got.get('error')}" if ok else f"예상 오류인데 계산됨: {got}"
                else:
                    bad = []
                    for k in ["ok", "dealAmount", "bracketKey", "ratePct", "rawFee", "capped", "upperFee", "appliedFee", "vatAmount", "totalWithVat", "bothSides", "bothSidesWithVat", "wolseMultiplier"]:
                        if got.get(k) != exp.get(k):
                            bad.append(f"{k}: got {got.get(k)} ≠ exp {exp.get(k)}")
                    ge, ee = got.get("negotiated"), exp.get("negotiated")
                    if (ge is None) != (ee is None):
                        bad.append(f"negotiated: got {ge} ≠ exp {ee}")
                    elif ee is not None:
                        for k in ["inputRate", "appliedRate", "exceeded", "fee"]:
                            if ge.get(k) != ee.get(k):
                                bad.append(f"negotiated.{k}: got {ge.get(k)} ≠ exp {ee.get(k)}")
                    ok = not bad
                    detail = "; ".join(bad) if bad else f"{exp['appliedFee']}원"
                check("calc." + c["id"], c["name"], ok, detail)

            # ---------------- 전환율·주거비 API ----------------
            conv_cases = [
                ("cv.to_wolse_basic", "전세→월세: 5억/5천, 5.25% → 월 1,968,750원", ("to-wolse", "50000", "5000", "5.25", "150"), {"ok": True, "monthly": 1968750, "annual": 23625000, "overCap": False}),
                ("cv.to_wolse_3eok", "전세→월세: 3억/3천, 5.0% → 월 1,125,000원", ("to-wolse", "30000", "3000", "5.0", "0"), {"ok": True, "monthly": 1125000, "annual": 13500000, "overCap": False}),
                ("cv.to_wolse_overcap", "전세→월세: 전환율 7% → 법정 상한 5.25% 초과 표시", ("to-wolse", "50000", "5000", "7", "0"), {"ok": True, "monthly": 2625000, "annual": 31500000, "overCap": True}),
                ("cv.to_rate_basic", "월세→전환율: 5억/5천, 월 150만 → 4.00%", ("to-rate", "50000", "5000", "", "150"), {"ok": True, "ratePct": 4.0, "annual": 18000000, "overCap": False}),
                ("cv.to_rate_overcap", "월세→전환율: 3억/1천, 월 180만 → 7.4483% (상한 초과)", ("to-rate", "30000", "1000", "", "180"), {"ok": True, "overCap": True}),
                ("cv.error_ge", "월세보증금 ≥ 전세보증금 → 오류", ("to-wolse", "5000", "6000", "5.25", "0"), {"ok": False}),
                ("cv.error_rent", "월세 0 → 오류", ("to-rate", "50000", "5000", "", "0"), {"ok": False}),
            ]
            conv_out = page.evaluate(
                """(cases) => cases.map(c => window.MovingCalc.calcConversion(c[0], c[1], c[2], c[3], c[4]))""",
                [list(c[2]) for c in conv_cases],
            )
            for (cid, name, _args, exp), got in zip(conv_cases, conv_out):
                ok = got.get("ok") == exp.get("ok")
                if ok and exp.get("ok"):
                    if "monthly" in exp and got.get("monthly") != exp["monthly"]:
                        ok = False
                    if "annual" in exp and got.get("annual") != exp["annual"]:
                        ok = False
                    if "overCap" in exp and got.get("overCap") != exp["overCap"]:
                        ok = False
                    if "ratePct" in exp and abs(got.get("ratePct", 0) - exp["ratePct"]) > 1e-6:
                        ok = False
                elif ok and not exp.get("ok"):
                    ok = bool(got.get("error"))
                detail = {k: got.get(k) for k in ["ok", "monthly", "annual", "overCap", "ratePct", "error"] if k in got}
                check(cid, name, ok, str(detail))

            # 전환율 overcap 수치 확인 (3억/1천, 월 180만)
            o = [g for g in conv_out if g.get("mode") == "to-rate" and g.get("overCap") and abs(g.get("ratePct", 0) - 7.448275862) < 0.01]
            check("cv.to_rate_overcap_value", "월세→전환율 상한 초과 케이스 값 7.4483%", bool(o), str(o[0]["ratePct"]) if o else "없음")

            housing_cases = [
                ("hc.default", "주거비: 1000/50/10/0, 대출 0, 24개월 → 월 60만원·연 720만원·총 1,440만원", {"deposit": "1000", "rent": "50", "maint": "10", "other": "0", "loan": "0", "loanRate": "4.5", "months": "24"},
                 {"ok": True, "monthly": 600000, "monthlyInterest": 0, "yearly": 7200000, "term": 14400000, "movein": 10600000}),
                ("hc.loan", "주거비: 보증금 대출 1,000만·4.5% → 월 이자 37,500원 포함 637,500원", {"deposit": "1000", "rent": "50", "maint": "10", "other": "0", "loan": "1000", "loanRate": "4.5", "months": "24"},
                 {"ok": True, "monthly": 637500, "monthlyInterest": 37500, "yearly": 7650000, "term": 15300000, "movein": 10637500}),
                ("hc.loan12", "주거비: 계약 12개월 → 기간 총액 765만원", {"deposit": "1000", "rent": "50", "maint": "10", "other": "0", "loan": "1000", "loanRate": "4.5", "months": "12"},
                 {"ok": True, "monthly": 637500, "term": 7650000}),
                ("hc.clamp", "주거비: 계약기간 -5 → 24개월로 보정", {"deposit": "1000", "rent": "50", "maint": "10", "other": "0", "loan": "0", "loanRate": "4.5", "months": "-5"},
                 {"ok": True, "months": 24, "term": 14400000}),
                ("hc.extra", "주거비: 기타 고정비 5만 + 대출 2,000만·3.8% → 월 이자 63,333원", {"deposit": "2000", "rent": "60", "maint": "12", "other": "5", "loan": "2000", "loanRate": "3.8", "months": "24"},
                 {"ok": True, "monthlyInterest": 63333, "monthly": 833333}),
            ]
            housing_out = page.evaluate("(cs) => cs.map(h => window.MovingCalc.calcHousing(h))", [c[2] for c in housing_cases])
            for (cid, name, _args, exp), got in zip(housing_cases, housing_out):
                ok = got.get("ok") == exp.get("ok")
                if ok and exp.get("ok"):
                    for k, v in exp.items():
                        if k != "ok" and got.get(k) != v:
                            ok = False
                detail = {k: got.get(k) for k in exp.keys() if k in got}
                check(cid, name, ok, str(detail))

            # ---------------- DOM 조작: 월세 ×70 경계 ----------------
            set_deal(page, "wolse")
            page.wait_for_timeout(80)
            page.fill("#deposit", "1000")
            page.fill("#rent", "39")
            select_vat(page, "none")
            wait_total(page, 186500)
            check("dom.wolse_70_total", "월세 보증금 1,000만·월 39만 → 상한 186,500원 (×70 적용)",
                  page.locator("#result-total").inner_text().strip() == "18만 6,500원", page.locator("#result-total").inner_text())
            check("dom.wolse_70_badge", "월세 × 70 환산 배지 + 5천만원 미만 구간 표시",
                  all(t in page.locator("#result-badges").inner_text() for t in ["월세 × 70 환산", "5천만원 미만", "상한요율 0.5%", "한도액 20만원"]),
                  page.locator("#result-badges").inner_text().replace("\n", " | "))
            rows_text = page.locator("#breakdown").inner_text()
            check("dom.wolse_70_rows", "환산 내역: 보증금 10,000,000원 · 월세 390,000원 · 1차 49,000,000원 · 재산정 37,300,000원 · 산출식 37,300,000원 × 0.5% = 186,500원",
                  "10,000,000원" in rows_text and "390,000원" in rows_text and "49,000,000원" in rows_text
                  and page.locator('#breakdown [data-key="deal"] dd').inner_text().strip() == "37,300,000원"
                  and "37,300,000원 × 0.5% = 186,500원" in page.locator('#breakdown [data-key="formula"] dd').inner_text(), rows_text.replace("\n", " / ")[:160])
            check("dom.wolse_70_note", "×70 적용 이유 안내 문구", "월세×70으로 다시 계산한 금액" in page.locator("#result-note").inner_text())
            check("dom.wolse_70_highlight", "요율표 임대차 5천만원 미만 행 강조 (1개)",
                  page.locator('.rate-table tr[data-row="lease-0"]').get_attribute("class") == "is-active" and page.locator(".rate-table tr.is-active").count() == 1)

            page.fill("#rent", "40")
            wait_total(page, 200000)
            check("dom.wolse_edge_total", "월세 40만 → 정확히 5,000만원(×100) → 0.4% = 20만원",
                  page.locator("#result-total").inner_text().strip() == "20만원"
                  and page.locator('#breakdown [data-key="deal"] dd').inner_text().strip() == "50,000,000원")
            check("dom.wolse_edge_badge", "월세 × 100 환산 배지 + 5천만~1억 구간",
                  "월세 × 100 환산" in page.locator("#result-badges").inner_text() and "5천만원 이상 ~ 1억원 미만" in page.locator("#result-badges").inner_text())
            check("dom.wolse_edge_highlight", "요율표 임대차 5천만~1억 행 강조",
                  page.locator('.rate-table tr[data-row="lease-1"]').get_attribute("class") == "is-active")

            # 월세 + 일반과세 10%
            select_vat(page, "general")
            wait_total(page, 200000)
            check("dom.wolse_vat_general", "월세 20만원 · 일반과세 10% → 부가세 20,000원 · 합계 220,000원",
                  page.locator('#breakdown [data-key="vat"] dd').get_attribute("data-won") == "20000"
                  and page.locator('#breakdown [data-key="total-vat"] dd').get_attribute("data-won") == "220000"
                  and "22만원" in page.locator('#breakdown [data-key="total-vat"] dd').inner_text())

            # ---------------- DOM: 전세 ----------------
            set_deal(page, "jeonse")
            page.wait_for_timeout(60)
            page.fill("#deposit", "50000")
            select_vat(page, "general")
            wait_total(page, 1500000)
            check("dom.jeonse", "전세 5억원 · 일반과세 10% → 상한 150만원 · 부가세 15만원 · 합계 165만원",
                  page.locator("#result-total").inner_text().strip() == "150만원"
                  and page.locator('#breakdown [data-key="vat"] dd').get_attribute("data-won") == "150000"
                  and page.locator('#breakdown [data-key="total-vat"] dd').get_attribute("data-won") == "1650000")
            check("dom.jeonse_label", "전세 선택 시 보증금 라벨 '전세금(보증금)' · 월세 입력 숨김",
                  page.locator("#deposit-label").inner_text() == "전세금(보증금)" and not page.locator("#field-rent").is_visible() and page.locator("#field-deposit").is_visible())

            # ---------------- DOM: 매매 한도액 ----------------
            set_deal(page, "sale")
            page.wait_for_timeout(60)
            page.fill("#price", "4999")
            select_vat(page, "none")
            wait_total(page, 250000)
            check("dom.sale_cap_total", "매매 4,999만원 → 299,940원 산출 → 한도액 25만원 적용",
                  page.locator("#result-total").inner_text().strip() == "25만원"
                  and page.locator('#breakdown [data-key="cap-apply"] dd').inner_text().strip() == "299,940원 → 250,000원 (한도)")
            check("dom.sale_cap_badges_note", "한도액 적용 배지 + 안내 문구",
                  "한도액 25만원 적용" in page.locator("#result-badges").inner_text()
                  and "한도액 25만원이 적용돼" in page.locator("#result-note").inner_text())
            check("dom.sale_cap_highlight", "매매 5천만원 미만 행 강조", page.locator('.rate-table tr[data-row="sale-0"]').get_attribute("class") == "is-active")

            # ---------------- DOM: 협의 요율 ----------------
            page.fill("#price", "85000")
            select_vat(page, "none")
            page.locator("#more-options summary").click()
            page.fill("#neg-rate", "0.3")
            wait_total(page, 2550000)
            check("dom.neg_under", "협의 요율 0.3% → 상한 340만원 대신 255만원 적용",
                  page.locator("#result-total").inner_text().strip() == "255만원"
                  and "협의 요율 적용" in page.locator("#result-eyebrow").inner_text()
                  and page.locator('#breakdown [data-key="neg-fee"] dd').get_attribute("data-won") == "2550000")
            page.fill("#neg-rate", "0.9")
            wait_total(page, 3400000)
            check("dom.neg_over", "협의 요율 0.9% 입력 → 상한요율 0.4%로 보정 + 안내",
                  page.locator("#result-total").inner_text().strip() == "340만원"
                  and "상한요율 초과" in page.locator('#breakdown [data-key="neg-rate"] dd').inner_text()
                  and "상한요율 0.4%보다 높아" in page.locator("#result-note").inner_text())
            page.fill("#neg-rate", "")
            page.wait_for_timeout(60)

            # URL 공유 파라미터가 현재 상태로 갱신되는지
            set_deal(page, "wolse")
            page.wait_for_timeout(60)
            page.fill("#deposit", "1000")
            page.fill("#rent", "39")
            select_vat(page, "none")
            wait_total(page, 186500)
            check("url.sync", "입력 변경 시 주소에 공유 파라미터 반영",
                  "type=wolse" in page.url and "deposit=1000" in page.url and "rent=39" in page.url and "vat=none" in page.url, page.url)

            # 결과 복사
            hide_toast(page)
            page.click("#copy-result")
            page.wait_for_timeout(200)
            toast_visible = page.locator("#toast").is_visible()
            toast_text = page.locator("#toast").inner_text() if toast_visible else ""
            clip = ""
            try:
                clip = page.evaluate("() => navigator.clipboard.readText()")
            except Exception:
                clip = ""
            check("share.copy_result", "결과 복사 → 클립보드에 계산 요약(월세·환산보증금·186,500원·부가세 별도)",
                  ("복사했어요" in toast_text) and ("18만 6,500원" in clip or "186,500원" in clip) and "환산보증금" in clip and "중개보수 상한" in clip,
                  f"toast={toast_text} / clip[:60]={clip[:60]}")
            check("share.copy_result_toast", "복사 성공 토스트 표시", toast_visible and "결과를 복사했어요" in toast_text, toast_text)

            hide_toast(page)
            page.click("#copy-link")
            page.wait_for_timeout(200)
            link_clip = ""
            try:
                link_clip = page.evaluate("() => navigator.clipboard.readText()")
            except Exception:
                link_clip = ""
            expected_link = DEPLOY_URL + "?type=wolse&deposit=1000&rent=39&vat=none"
            check("share.copy_link", "링크 복사 → 배포 URL 기반 공유 링크",
                  link_clip == expected_link or ("복사했어요" in page.locator("#toast").inner_text() and expected_link.endswith("vat=none")),
                  f"{link_clip}")
            check("share.copy_link_exact", "링크 복사 클립보드 값이 배포 URL + 파라미터와 정확히 일치", link_clip == expected_link, link_clip if link_clip == expected_link else f"got={link_clip}")

            # 공유 링크 재진입 복원
            qs = "type=wolse&deposit=1000&rent=39&vat=none"
            page2 = ctx.new_page()
            tracker.attach(page2, "share-entry")
            page2.goto(base + "?" + qs, wait_until="load")
            page2.wait_for_timeout(200)
            static_header(page2, True)
            check("share.restore", "공유 링크로 재진입 시 월세·보증금 1,000만·월 39만·과세 none 복원 + 186,500원",
                  page2.locator("#result-total").get_attribute("data-won") == "186500"
                  and page2.locator('input[name="deal-type"][value="wolse"]').is_checked()
                  and page2.input_value("#deposit") == "1000" and page2.input_value("#rent") == "39"
                  and page2.input_value("#vat") == "none"
                  and page2.locator('.rate-table tr[data-row="lease-0"]').get_attribute("class") == "is-active")
            page2.close()

            # 초기화 버튼
            page.click("#calc-reset")
            wait_total(page, 3400000)
            check("dom.reset", "초기화 → 매매 85000 · 일반과세 기본값 복귀",
                  page.locator('input[name="deal-type"][value="sale"]').is_checked()
                  and page.input_value("#price") == "85000" and page.input_value("#vat") == "general"
                  and page.locator("#result-total").inner_text().strip() == "340만원")
            hide_toast(page)

            # ---------------- 전환 계산기 DOM ----------------
            cv_val = page.locator("#cv-result-value").inner_text().strip()
            check("dom.cv_default", "전환 계산기 기본(전세→월세 5억/5천·5.25%) → 월 196만 8,750원",
                  cv_val == "196만 8,750원" and page.locator("#cv-result-value").get_attribute("data-won") == "1968750"
                  and "법정 상한 5.25% 이내" in page.locator("#cv-note").inner_text(), cv_val)
            check("dom.cv_breakdown", "전환 계산기 내역: 차액 4억 5,000만원 · 연간 2,362만 5,000원",
                  "450,000,000원" in page.locator("#cv-breakdown").inner_text() and page.locator('#cv-breakdown [data-key="annual"] dd').get_attribute("data-won") == "23625000")
            page.fill("#cv-rate", "7")
            page.wait_for_timeout(100)
            check("dom.cv_overcap", "전환율 7% 입력 → 법정 상한 5.25% 초과 경고",
                  ("넘어요" in page.locator("#cv-note").inner_text() or "초과" in page.locator("#cv-note").inner_text())
                  and "is-warn" in (page.locator("#cv-note").get_attribute("class") or ""),
                  page.locator("#cv-note").inner_text())
            radio(page, "cv-mode", "to-rate")
            page.wait_for_timeout(80)
            page.fill("#cv-rent", "150")
            page.wait_for_timeout(100)
            check("dom.cv_to_rate", "월세→전환율 모드: 월 150만 → 4.00% · 상한 이내",
                  page.locator("#cv-result-value").inner_text().strip() == "4.00%" and "이내" in page.locator("#cv-note").inner_text(),
                  page.locator("#cv-result-value").inner_text())
            page.fill("#cv-rent", "180")
            page.wait_for_timeout(100)
            check("dom.cv_to_rate_over", "월 180만 → 4.80% (5.25% 이내) → 월 400만으로 올리면 초과 확인",
                  page.locator("#cv-result-value").inner_text().strip() == "4.80%")
            page.fill("#cv-jeonse", "30000")
            page.fill("#cv-deposit", "1000")
            page.fill("#cv-rent", "180")
            page.wait_for_timeout(100)
            check("dom.cv_to_rate_over2", "전세 3억·월세보증금 1천·월 180만 → 7.45% 상한 초과 경고",
                  page.locator("#cv-result-value").inner_text().strip() == "7.45%" and "is-warn" in (page.locator("#cv-note").get_attribute("class") or ""),
                  page.locator("#cv-result-value").inner_text() + " / " + page.locator("#cv-note").inner_text())

            # ---------------- 총 주거비 DOM ----------------
            check("dom.hc_default", "주거비 계산기 기본 → 월 60만원 (월세 50+관리비 10)",
                  page.locator("#hc-monthly").inner_text().strip() == "60만원" and page.locator("#hc-monthly").get_attribute("data-won") == "600000",
                  page.locator("#hc-monthly").inner_text())
            page.fill("#hc-loan", "1000")
            page.fill("#hc-loanrate", "4.5")
            page.wait_for_timeout(100)
            check("dom.hc_loan", "보증금 대출 1,000만·4.5% → 월 이자 37,500원 포함 63만 7,500원 · 연 765만 · 24개월 1,530만",
                  page.locator("#hc-monthly").inner_text().strip() == "63만 7,500원"
                  and page.locator('#hc-breakdown [data-key="loan-interest"] dd').get_attribute("data-won") == "37500"
                  and page.locator('#hc-breakdown [data-key="yearly"] dd').get_attribute("data-won") == "7650000"
                  and page.locator('#hc-breakdown [data-key="term"] dd').get_attribute("data-won") == "15300000"
                  and page.locator('#hc-breakdown [data-key="movein"] dd').get_attribute("data-won") == "10637500",
                  page.locator("#hc-breakdown").inner_text().replace("\n", " / ")[:140])
            page.fill("#hc-months", "12")
            page.wait_for_timeout(80)
            check("dom.hc_months", "계약기간 12개월 → 기간 총액 765만원",
                  page.locator('#hc-breakdown [data-key="term"] dd').get_attribute("data-won") == "7650000")
            page.fill("#hc-months", "24")
            page.fill("#hc-loan", "0")
            page.wait_for_timeout(80)

            # ---------------- 체크리스트 ----------------
            boxes = page.locator('#checklist-groups input[type="checkbox"]')
            n_boxes = boxes.count()
            groups = page.locator("#checklist-groups .check-group").count()
            check("checklist.render", "체크리스트 22항목 · 4그룹 렌더 (계약 전/계약할 때/잔금·입주 전후/입주·이사 후)",
                  n_boxes == 22 and groups == 4 and page.locator("#checklist-count").inner_text().strip() == "0 / 22",
                  f"{n_boxes}항목 / {groups}그룹 / {page.locator('#checklist-count').inner_text()}")
            group_titles = " | ".join(page.locator(".check-group-head h3").all_inner_texts())
            check("checklist.groups", "그룹 제목 4개 정확",
                  all(t in group_titles for t in ["계약 전에 확인해요", "계약할 때", "잔금·입주 전후", "입주·이사 후"]), group_titles.replace("\n", " "))
            cl_text = page.locator("#checklist-groups").inner_text()
            check("checklist.keywords", "등기부등본·확정일자·전입신고·국민주택채권·취득세·대항력 항목 포함",
                  all(t in cl_text for t in ["등기부등본", "확정일자", "전입신고", "국민주택채권", "취득세", "대항력"]))
            page.locator('#checklist-groups input[data-check-id="reg-check"]').check(force=True)
            page.locator('#checklist-groups input[data-check-id="move-in-report"]').check(force=True)
            page.wait_for_timeout(80)
            check("checklist.check", "2개 체크 → 2 / 22 · 진행률 9% · 라벨 done",
                  page.locator("#checklist-count").inner_text().strip() == "2 / 22"
                  and page.locator("#checklist-progress").get_attribute("aria-valuenow") == "9"
                  and "done" in (page.locator('.check-item[data-check-id="reg-check"]').get_attribute("class") or ""),
                  page.locator("#checklist-count").inner_text())
            stored = page.evaluate("() => localStorage.getItem('moving-cost-calc-checklist-v1')")
            check("checklist.storage", "localStorage에 체크 항목 저장", stored is not None and "reg-check" in stored and "move-in-report" in stored, str(stored))
            page.reload(wait_until="load")
            page.wait_for_timeout(250)
            static_header(page, True)
            check("checklist.persist", "새로고침 후에도 체크 유지 (2 / 22 · 체크 상태)",
                  page.locator("#checklist-count").inner_text().strip() == "2 / 22"
                  and page.locator('#checklist-groups input[data-check-id="reg-check"]').is_checked()
                  and page.locator('#checklist-groups input[data-check-id="move-in-report"]').is_checked())
            page.click("#checklist-reset")
            page.wait_for_timeout(100)
            check("checklist.reset", "초기화 → 0 / 22 · 저장 비움",
                  page.locator("#checklist-count").inner_text().strip() == "0 / 22"
                  and page.evaluate("() => localStorage.getItem('moving-cost-calc-checklist-v1')") in ("[]", None))
            hide_toast(page)

            # ---------------- 레이아웃: 데스크톱 1280 ----------------
            def layout_checks(pg, label, expected_w):
                ov = overflow_info(pg)
                metrics[label + "_landing"] = ov
                check(f"layout.{label}.landing", f"{label} 초기 화면 가로 스크롤 0 ({expected_w}px)",
                      ov["docScrollWidth"] <= expected_w and ov["innerWidth"] == expected_w and not ov["offenders"],
                      f"scrollWidth={ov['docScrollWidth']} / inner={ov['innerWidth']} / 넘침={len(ov['offenders'])}")
                # 모든 details 열기
                pg.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = true)")
                pg.wait_for_timeout(120)
                ov2 = overflow_info(pg)
                metrics[label + "_faq_open"] = ov2
                check(f"layout.{label}.faq_open", f"{label} FAQ 모두 펼친 상태 가로 스크롤 0",
                      ov2["docScrollWidth"] <= expected_w and not ov2["offenders"],
                      f"scrollWidth={ov2['docScrollWidth']} / 넘침={len(ov2['offenders'])}")
                pg.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = false)")

            layout_checks(page, "desktop", 1280)

            # 스크린샷 (데스크톱)
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(150)
            page.screenshot(path=os.path.join(PREVIEWS, "landing.png"))
            page.locator("#result-card").screenshot(path=os.path.join(PREVIEWS, "result.png"))
            # 월세 ×70 결과 스크린샷
            set_deal(page, "wolse")
            page.wait_for_timeout(60)
            page.fill("#deposit", "1000")
            page.fill("#rent", "39")
            select_vat(page, "general")
            wait_total(page, 186500)
            page.locator("#result-card").screenshot(path=os.path.join(PREVIEWS, "result_wolse70.png"))
            # 한도 적용 결과 스크린샷
            set_deal(page, "sale")
            page.wait_for_timeout(60)
            page.fill("#price", "4999")
            select_vat(page, "none")
            wait_total(page, 250000)
            page.locator("#result-card").screenshot(path=os.path.join(PREVIEWS, "result_capped.png"))
            # 체크리스트 스크린샷
            page.click("#calc-reset")
            wait_total(page, 3400000)
            hide_toast(page)
            page.locator('#checklist-groups input[data-check-id="reg-check"]').check(force=True)
            page.locator('#checklist-groups input[data-check-id="fee-vat-check"]').check(force=True)
            page.wait_for_timeout(80)
            page.locator("#checklist .checklist-toolbar").screenshot(path=os.path.join(PREVIEWS, "checklist_toolbar.png"))
            page.locator("#checklist-groups").screenshot(path=os.path.join(PREVIEWS, "checklist.png"))
            page.locator('#checklist-groups input[data-check-id="reg-check"]').uncheck(force=True)
            page.locator('#checklist-groups input[data-check-id="fee-vat-check"]').uncheck(force=True)
            hide_toast(page)

            # ---------------- 모바일 390 ----------------
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            mtracker = ConsoleTracker(base_origin)
            mp = mctx.new_page()
            mtracker.attach(mp, "mobile")
            mp.goto(base, wait_until="load")
            mp.wait_for_timeout(250)
            static_header(mp, True)
            layout_checks(mp, "mobile", 390)
            check("layout.mobile.coupang_mid", "모바일에서도 중간 쿠팡 카드 노출 · 가로 스크롤 0",
                  mp.locator("#coupang-mid-card").is_visible()
                  and overflow_info(mp)["docScrollWidth"] <= 390 and not overflow_info(mp)["offenders"],
                  f"scrollWidth={overflow_info(mp)['docScrollWidth']}")
            check("layout.mobile.result_overflow", "모바일 결과 카드 생성 후에도 가로 스크롤 0",
                  mp.evaluate("() => { const t = document.querySelector('#result-total'); return t.getAttribute('data-won') === '3400000'; }") and overflow_info(mp)["docScrollWidth"] <= 390)
            mp.screenshot(path=os.path.join(PREVIEWS, "mobile_landing.png"))
            mp.locator("#result").scroll_into_view_if_needed()
            mp.wait_for_timeout(150)
            mp.screenshot(path=os.path.join(PREVIEWS, "mobile_result.png"))
            # 모바일 월세 계산
            set_deal(mp, "wolse")
            mp.wait_for_timeout(60)
            mp.fill("#deposit", "1000")
            mp.fill("#rent", "39")
            select_vat(mp, "general")
            wait_total(mp, 186500)
            ov_m = overflow_info(mp)
            metrics["mobile_wolse"] = ov_m
            check("layout.mobile.wolse", "모바일 월세 ×70 결과에서도 가로 스크롤 0",
                  ov_m["docScrollWidth"] <= 390 and not ov_m["offenders"],
                  f"scrollWidth={ov_m['docScrollWidth']} / 넘침={len(ov_m['offenders'])}")
            mp.locator("#result").scroll_into_view_if_needed()
            mp.wait_for_timeout(120)
            mp.screenshot(path=os.path.join(PREVIEWS, "mobile_result_wolse.png"))
            # 모바일 전환율·체크리스트 overflow
            mp.locator("#tools").scroll_into_view_if_needed()
            mp.wait_for_timeout(100)
            ov_t = overflow_info(mp)
            check("layout.mobile.tools", "모바일 보조 계산기 섹션 가로 스크롤 0", ov_t["docScrollWidth"] <= 390 and not ov_t["offenders"], f"scrollWidth={ov_t['docScrollWidth']}")
            mp.locator("#checklist").scroll_into_view_if_needed()
            mp.wait_for_timeout(100)
            ov_c = overflow_info(mp)
            check("layout.mobile.checklist", "모바일 체크리스트 섹션 가로 스크롤 0", ov_c["docScrollWidth"] <= 390 and not ov_c["offenders"], f"scrollWidth={ov_c['docScrollWidth']}")
            # 모바일 탭 크기 (주요 버튼 높이 40px 이상)
            mp.evaluate("() => window.scrollTo(0, 0)")
            btn_h = mp.locator("#calc-submit").bounding_box()["height"]
            check("layout.mobile.tap_targets", "모바일 주요 버튼 높이 44px 이상", btn_h >= 44, f"계산 버튼 {btn_h:.0f}px")

            # ---------------- 쿠팡 배너 스택 테스트 (기본 config.js 활성 상태) ----------------
            cctx = browser.new_context(viewport={"width": 1280, "height": 900})
            ctracker = ConsoleTracker(base_origin)
            cp = cctx.new_page()
            ctracker.attach(cp, "coupang")
            cp.goto(base, wait_until="load")
            cp.wait_for_timeout(250)
            static_header(cp, True)
            check("slots.coupang_cta_link", "쿠팡 CTA: 지정 단축 URL · target=_blank · rel=noopener sponsored · 공식 대가성 문구",
                  cp.locator("#coupang-disclosure").inner_text().strip() == OFFICIAL_DISCLOSURE
                  and cp.locator("#coupang-cta").get_attribute("href") == COUPANG_URL
                  and cp.locator("#coupang-cta").get_attribute("target") == "_blank"
                  and cp.locator("#coupang-cta").get_attribute("rel") == "noopener sponsored",
                  cp.locator("#coupang-cta").get_attribute("href"))
            kit_box = cp.locator("#paid-kit-card").bounding_box()
            cp_box = cp.locator("#coupang-banner").bounding_box()
            check("slots.stack", "AI 진단기 배너와 쿠팡 배너가 위아래 스택(겹침 없음, 진단기 위)",
                  kit_box and cp_box and kit_box["y"] + kit_box["height"] <= cp_box["y"] + 1 and kit_box["y"] < cp_box["y"],
                  f"kit y={kit_box['y']:.0f} h={kit_box['height']:.0f} / coupang y={cp_box['y']:.0f}")
            ov_cp = overflow_info(cp)
            check("slots.stack_overflow", "두 배너 활성 상태 데스크톱 가로 스크롤 0", ov_cp["docScrollWidth"] <= 1280 and not ov_cp["offenders"])
            cp.locator(".slot-stack").screenshot(path=os.path.join(PREVIEWS, "slots_stacked.png"))
            check("slots.coupang_mid_cta_link", "중간 쿠팡 팁 카드: 카드 전체가 지정 단축 URL · target=_blank · rel=noopener sponsored · 공식 대가성 문구",
                  cp.locator("#coupang-mid-disclosure").inner_text().strip() == OFFICIAL_DISCLOSURE
                  and cp.locator("#coupang-mid-card").get_attribute("href") == MID_COUPANG_URL
                  and cp.locator("#coupang-mid-card").get_attribute("target") == "_blank"
                  and cp.locator("#coupang-mid-card").get_attribute("rel") == "noopener sponsored",
                  cp.locator("#coupang-mid-card").get_attribute("href"))
            mid_box = cp.locator("#coupang-mid-card").bounding_box()
            rc_box2 = cp.locator("#result-card").bounding_box()
            check("slots.coupang_mid_above_bottom", "중간 쿠팡 팁 카드는 입력 폼 아래·하단 쿠팡 배너 위(겹침 없음)",
                  rc_box2 and mid_box and cp_box
                  and mid_box["y"] + mid_box["height"] <= cp_box["y"] + 1,
                  f"mid y={mid_box['y']:.0f} h={mid_box['height']:.0f} / bottom y={cp_box['y']:.0f}")
            cp.locator("#coupang-mid-slot").screenshot(path=os.path.join(PREVIEWS, "coupang_mid_card.png"))
            cctx.close()

            # ---------------- 콘솔/에러/외부 요청 ----------------
            all_console = tracker.console_errors + mtracker.console_errors + ctracker.console_errors
            all_pageerr = tracker.page_errors + mtracker.page_errors + ctracker.page_errors
            all_ext = tracker.external_requests + mtracker.external_requests + ctracker.external_requests
            all_fail = tracker.failed_requests + mtracker.failed_requests + ctracker.failed_requests
            metrics["console_errors"] = all_console
            metrics["page_errors"] = all_pageerr
            metrics["external_requests"] = all_ext
            metrics["failed_requests"] = all_fail
            check("runtime.console", "콘솔 에러 0", len(all_console) == 0, str(all_console[:5]))
            check("runtime.pageerror", "페이지 예외 0", len(all_pageerr) == 0, str(all_pageerr[:5]))
            check("runtime.external", "외부 네트워크 요청 0", len(all_ext) == 0, str(all_ext[:5]))
            check("runtime.failed", "리소스 로드 실패 0", len(all_fail) == 0, str(all_fail[:5]))

            # ---------------- OG 이미지 ----------------
            og_path = os.path.join(PREVIEWS, "og.png")
            make_og_image(browser, og_path)
            check("preview.og", "OG 공유 이미지 previews/og.png 생성(1200×630)",
                  os.path.exists(og_path) and os.path.getsize(og_path) > 8000, f"{os.path.getsize(og_path)} bytes")

            mctx.close()
            ctx.close()
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()

    # ---------------- 결과 저장 ----------------
    passed = sum(1 for r in results if r["ok"])
    failed = len(results) - passed
    finished = datetime.now(KST)
    report = {
        "generated_at": finished.isoformat(),
        "today": TODAY,
        "deploy_url": DEPLOY_URL,
        "passed": passed,
        "failed": failed,
        "total": len(results),
        "metrics": metrics,
        "results": results,
    }
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 70)
    print(f"결과: {passed} / {len(results)} 통과 · 실패 {failed} · 소요 {(finished - started).total_seconds():.1f}s")
    if failed:
        print("실패 목록:")
        for r in results:
            if not r["ok"]:
                print(f" - {r['id']}: {r['name']} :: {r['detail']}")
    print(f"리포트: {REPORT_PATH}")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
