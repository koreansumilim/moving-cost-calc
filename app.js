/* ==========================================================================
   이사 복비·전월세 비용 계산기 — 앱 로직 (외부 라이브러리 없음)
   --------------------------------------------------------------------------
   · 주택 중개보수 상한: 공인중개사법 시행규칙 제20조 · 별표 1
     (2021-10-19 개정 / 2026-08-28 시행본 동일)
   · 월세 환산보증금: 보증금 + 월세×100, 합계 5천만원 미만이면 보증금 + 월세×70
   · 부가세: 일반과세자 10%, 간이과세자 약 4%(부가가치율 40%×10%)
   · 전월세 전환율 상한: 한국은행 기준금리 + 2.0%p (주택임대차보호법 시행령)
   ========================================================================== */

(function () {
  'use strict';

  var CONFIG = window.MOVING_CALC_CONFIG || {};

  var POLICY = {
    verifiedDate: '2026-12-20',
    regulation: '공인중개사법 시행규칙 제20조 · 별표 1',
    effectiveDate: '2021-10-19',
    lastAmended: '2026-08-28',
    wolse: { multiplier: 100, smallMultiplier: 70, threshold: 50000000 },
    vat: {
      none: { rate: 0, label: '부가세 없음' },
      general: { rate: 0.10, label: '일반과세자 부가세 10%' },
      simple: { rate: 0.04, label: '간이과세자 부가세 약 4%' }
    },
    sale: [
      { key: 'sale-0', label: '5천만원 미만', upTo: 50000000, rate: 0.006, cap: 250000 },
      { key: 'sale-1', label: '5천만원 이상 ~ 2억원 미만', upTo: 200000000, rate: 0.005, cap: 800000 },
      { key: 'sale-2', label: '2억원 이상 ~ 9억원 미만', upTo: 900000000, rate: 0.004, cap: null },
      { key: 'sale-3', label: '9억원 이상 ~ 12억원 미만', upTo: 1200000000, rate: 0.005, cap: null },
      { key: 'sale-4', label: '12억원 이상 ~ 15억원 미만', upTo: 1500000000, rate: 0.006, cap: null },
      { key: 'sale-5', label: '15억원 이상', upTo: Infinity, rate: 0.007, cap: null }
    ],
    lease: [
      { key: 'lease-0', label: '5천만원 미만', upTo: 50000000, rate: 0.005, cap: 200000 },
      { key: 'lease-1', label: '5천만원 이상 ~ 1억원 미만', upTo: 100000000, rate: 0.004, cap: 300000 },
      { key: 'lease-2', label: '1억원 이상 ~ 6억원 미만', upTo: 600000000, rate: 0.003, cap: null },
      { key: 'lease-3', label: '6억원 이상 ~ 12억원 미만', upTo: 1200000000, rate: 0.004, cap: null },
      { key: 'lease-4', label: '12억원 이상 ~ 15억원 미만', upTo: 1500000000, rate: 0.005, cap: null },
      { key: 'lease-5', label: '15억원 이상', upTo: Infinity, rate: 0.006, cap: null }
    ],
    conversion: {
      baseRate: 3.25,
      baseRateAsOf: '2026-11-26',
      baseRateChecked: '2026-12-18',
      spread: 2.0,
      legalCap: 5.25
    }
  };

  var DEAL_LABELS = { sale: '매매·교환', jeonse: '전세', wolse: '월세' };
  var VAT_LABELS = { none: '부가세 미포함', general: '부가세 10% 별도', simple: '간이과세 약 4% 별도' };

  var DEFAULTS = {
    type: 'sale',
    price: '85000',
    deposit: '1000',
    rent: '50',
    vat: 'general',
    negRate: ''
  };

  var STORAGE_KEY = 'moving-cost-calc-checklist-v1';
  var lastResult = null;

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  /* ------------------------------------------------------------------ *
   *  숫자 · 금액 포맷
   * ------------------------------------------------------------------ */
  function comma(n) {
    var neg = n < 0;
    var s = String(Math.round(Math.abs(n)));
    s = s.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (neg ? '-' : '') + s;
  }

  function fmtExact(won) {
    return comma(Math.round(won)) + '원';
  }

  function fmtKorean(won) {
    won = Math.round(won);
    if (!isFinite(won)) return '-';
    if (won === 0) return '0원';
    var neg = won < 0;
    won = Math.abs(won);
    var eok = Math.floor(won / 100000000);
    var man = Math.floor((won % 100000000) / 10000);
    var rest = won % 10000;
    var parts = [];
    if (eok) parts.push(comma(eok) + '억');
    if (man) parts.push(comma(man) + '만');
    var out;
    if (rest) {
      parts.push(comma(rest) + '원');
      out = parts.join(' ');
    } else {
      out = parts.join(' ') + '원';
    }
    return (neg ? '-' : '') + out;
  }

  function ratePctOf(bracket) {
    return Math.round(bracket.rate * 10000) / 100;
  }

  function fmtPct(p) {
    var rounded = Math.round(p * 1000) / 1000;
    return String(rounded);
  }

  function parseManToWon(v) {
    if (v === null || v === undefined || v === '') return NaN;
    var n = Number(v);
    if (!isFinite(n)) return NaN;
    return Math.round(n * 10000);
  }

  function escapeHtml(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  /* ------------------------------------------------------------------ *
   *  1) 중개보수 계산
   * ------------------------------------------------------------------ */
  function bracketFor(type, dealAmount) {
    var table = type === 'sale' ? POLICY.sale : POLICY.lease;
    var idx = 0;
    while (idx < table.length - 1 && dealAmount >= table[idx].upTo) idx++;
    return { bracket: table[idx], index: idx, table: table };
  }

  function calculate(input) {
    input = input || {};
    var type = input.type === 'jeonse' || input.type === 'wolse' ? input.type : 'sale';
    var vatKey = POLICY.vat[input.vat] ? input.vat : 'none';
    var vatInfo = POLICY.vat[vatKey];

    var res = {
      ok: false,
      error: null,
      type: type,
      typeLabel: DEAL_LABELS[type],
      vatKey: vatKey,
      vatLabel: vatInfo.label,
      vatRate: vatInfo.rate,
      vatAmount: 0,
      totalWithVat: 0,
      bothSides: 0,
      bothSidesWithVat: 0
    };

    var dealAmount = 0;
    var depositWon = 0, rentWon = 0, rawWolse = 0, wolseMultiplier = 0;

    if (type === 'sale') {
      var priceWon = parseManToWon(input.price);
      if (isNaN(priceWon) || priceWon <= 0) {
        res.error = '매매가(거래금액)를 입력해 주세요.';
        return res;
      }
      dealAmount = priceWon;
    } else if (type === 'jeonse') {
      depositWon = parseManToWon(input.deposit);
      if (isNaN(depositWon) || depositWon <= 0) {
        res.error = '전세금(보증금)을 입력해 주세요.';
        return res;
      }
      dealAmount = depositWon;
    } else {
      depositWon = parseManToWon(input.deposit);
      rentWon = parseManToWon(input.rent);
      if (isNaN(depositWon) || depositWon < 0 || isNaN(rentWon) || rentWon < 0 || (depositWon + rentWon) <= 0) {
        res.error = '보증금과 월세를 입력해 주세요.';
        return res;
      }
      rawWolse = depositWon + rentWon * POLICY.wolse.multiplier;
      if (rawWolse < POLICY.wolse.threshold) {
        wolseMultiplier = POLICY.wolse.smallMultiplier;
        dealAmount = depositWon + rentWon * POLICY.wolse.smallMultiplier;
      } else {
        wolseMultiplier = POLICY.wolse.multiplier;
        dealAmount = rawWolse;
      }
      if (dealAmount <= 0) {
        res.error = '보증금과 월세를 입력해 주세요.';
        return res;
      }
    }

    var found = bracketFor(type, dealAmount);
    var b = found.bracket;
    var pct = ratePctOf(b);
    var rawFee = Math.round(dealAmount * b.rate);
    var capped = b.cap !== null && rawFee > b.cap;
    var upperFee = capped ? b.cap : rawFee;

    /* 협의 요율 (선택) */
    var neg = null;
    var rawNeg = input.negRate;
    if (rawNeg !== null && rawNeg !== undefined && String(rawNeg).trim() !== '') {
      var negRate = Number(rawNeg);
      if (isFinite(negRate) && negRate > 0) {
        var exceeded = negRate > pct + 1e-9;
        var appliedRate = exceeded ? pct : negRate;
        var negRaw = Math.round(dealAmount * appliedRate / 100);
        var negCapped = b.cap !== null && negRaw > b.cap;
        var negFee = negCapped ? b.cap : negRaw;
        neg = {
          inputRate: negRate,
          appliedRate: appliedRate,
          exceeded: exceeded,
          rawFee: negRaw,
          capped: negCapped,
          fee: negFee
        };
      }
    }

    var appliedFee = neg ? neg.fee : upperFee;
    var vatAmount = vatKey === 'none' ? 0 : Math.round(appliedFee * vatInfo.rate);
    var totalWithVat = appliedFee + vatAmount;

    res.ok = true;
    res.dealAmount = dealAmount;
    res.depositWon = depositWon;
    res.rentWon = rentWon;
    res.rawWolse = rawWolse;
    res.wolseMultiplier = wolseMultiplier;
    res.bracketKey = b.key;
    res.bracketIndex = found.index;
    res.bracketLabel = b.label;
    res.ratePct = pct;
    res.cap = b.cap;
    res.rawFee = rawFee;
    res.capped = capped;
    res.upperFee = upperFee;
    res.negotiated = neg;
    res.appliedFee = appliedFee;
    res.vatAmount = vatAmount;
    res.totalWithVat = totalWithVat;
    res.bothSides = appliedFee * 2;
    res.bothSidesWithVat = totalWithVat * 2;
    return res;
  }

  /* ------------------------------------------------------------------ *
   *  2) 전월세 전환 계산
   * ------------------------------------------------------------------ */
  function calcConversion(mode, jeonseMan, depositMan, ratePct, rentMan) {
    var jeonse = parseManToWon(jeonseMan);
    var dep = parseManToWon(depositMan);
    if (isNaN(jeonse) || jeonse <= 0) return { ok: false, error: '전세보증금을 입력해 주세요.' };
    if (isNaN(dep) || dep < 0) return { ok: false, error: '월세보증금을 입력해 주세요.' };
    var diff = jeonse - dep;
    if (diff <= 0) return { ok: false, error: '월세보증금은 전세보증금보다 작아야 해요.' };
    var legalCap = POLICY.conversion.legalCap;

    if (mode === 'to-wolse') {
      var r = Number(ratePct);
      if (!isFinite(r) || r < 0 || String(ratePct).trim() === '') {
        return { ok: false, error: '전환율을 입력해 주세요.' };
      }
      var monthly = Math.round(diff * (r / 100) / 12);
      return {
        ok: true,
        mode: mode,
        diff: diff,
        ratePct: r,
        monthly: monthly,
        annual: monthly * 12,
        legalCap: legalCap,
        overCap: r > legalCap + 1e-9
      };
    }

    var rent = parseManToWon(rentMan);
    if (isNaN(rent) || rent <= 0) return { ok: false, error: '월세를 입력해 주세요.' };
    var annual = rent * 12;
    var rate = annual / diff * 100;
    return {
      ok: true,
      mode: 'to-rate',
      diff: diff,
      annual: annual,
      rent: rent,
      ratePct: rate,
      legalCap: legalCap,
      overCap: rate > legalCap + 1e-9
    };
  }

  /* ------------------------------------------------------------------ *
   *  3) 관리비 포함 총 주거비
   * ------------------------------------------------------------------ */
  function calcHousing(h) {
    h = h || {};
    var deposit = parseManToWon(h.deposit);
    var rent = parseManToWon(h.rent);
    var maint = parseManToWon(h.maint);
    var other = parseManToWon(h.other);
    var loan = parseManToWon(h.loan);
    var loanRate = Number(h.loanRate);
    var months = Number(h.months);

    if (isNaN(deposit) || deposit < 0 || isNaN(rent) || rent < 0 || isNaN(maint) || maint < 0 || isNaN(other) || other < 0 || isNaN(loan) || loan < 0) {
      return { ok: false, error: '금액은 0 이상의 숫자로 입력해 주세요.' };
    }
    if (!isFinite(loanRate) || loanRate < 0) loanRate = 0;
    if (!isFinite(months) || months < 1) months = 24;
    if (months > 120) months = 120;
    months = Math.round(months);

    var monthlyInterest = Math.round(loan * (loanRate / 100) / 12);
    var monthly = rent + maint + other + monthlyInterest;
    return {
      ok: true,
      deposit: deposit,
      rent: rent,
      maint: maint,
      other: other,
      loan: loan,
      loanRate: loanRate,
      months: months,
      monthlyInterest: monthlyInterest,
      monthly: monthly,
      yearly: monthly * 12,
      term: monthly * months,
      movein: deposit + monthly
    };
  }

  /* ------------------------------------------------------------------ *
   *  4) 체크리스트 데이터
   * ------------------------------------------------------------------ */
  var CHECKLIST = [
    {
      group: '계약 전에 확인해요',
      items: [
        { id: 'reg-check', text: '등기부등본으로 소유자·근저당·가압류 확인', tags: ['all'], tip: '계약 직전에도 다시 떼어 변동이 없는지 확인하세요. 근저당이 많으면 보증금이 위험할 수 있어요.' },
        { id: 'building-check', text: '건축물대장으로 용도·위반건축물 확인', tags: ['all'], tip: '근린생활시설을 주거용으로 쓰는 등 용도가 다르면 전입신고가 막힐 수 있어요.' },
        { id: 'agency-check', text: '중개사무소 정식 등록 여부 확인', tags: ['all'], tip: '국토교통부 「부동산 중개업 정보」에서 사무소명·등록번호를 조회할 수 있어요.' },
        { id: 'fee-vat-check', text: '중개보수 요율표 게시·부가세 과세유형 확인', tags: ['all'], tip: '홈택스 사업자등록상태조회에서 일반/간이과세를 확인하세요. 간이과세자에게 10% 부가세를 요구하면 초과일 수 있어요.' },
        { id: 'lease-guarantee', text: '전세보증금 반환보증 가입 가능 여부 확인', tags: ['lease'], tip: 'HUG·HF·SGI 보증보험 가입 조건(주택가격 대비 보증금 비율 등)을 계약 전에 확인하세요.' },
        { id: 'sale-tax-check', text: '취득세·법무사 비용·대출 한도 미리 계산', tags: ['sale'], tip: '취득세는 잔금일부터 60일 이내 납부해요. 취득가액과 주택 수에 따라 세율이 달라져요.' }
      ]
    },
    {
      group: '계약할 때',
      items: [
        { id: 'contract-deposit', text: '계약금은 5~10%로 잡고 반환 조건 확인', tags: ['all'], tip: '잔금·중도금 일정과 계약금 반환 조건을 계약서에 분명히 적으세요.' },
        { id: 'reg-again', text: '계약 당일 등기부등본 다시 확인', tags: ['all'], tip: '신규 근저당·가압류·소유자 변경이 없는지 계약 직전에 다시 떼어 보세요.' },
        { id: 'special-lease', text: '특약: 선순위 근저당 말소·전입신고 협조 명시', tags: ['lease'], tip: '예: “잔금일까지 근저당 말소”, “임차인의 전입신고·확정일자에 협조”' },
        { id: 'special-sale', text: '특약: 잔금일·인도일·시설물 상태·위반건축물 책임', tags: ['sale'], tip: '수리·시설물 하자, 관리비 정산, 인도일을 분명히 정해 두면 분쟁이 줄어요.' },
        { id: 'write-fee', text: '중개보수·실비·부가세 포함/별도 계약서에 기재', tags: ['all'], tip: '중개보수는 상한 이내 협의 금액이에요. 부가세를 별도로 받는지도 적어 두세요.' },
        { id: 'jeonse-right', text: '전세권 설정 등기 여부 결정', tags: ['lease'], tip: '전세권 설정등기를 하면 확정일자 없이도 후순위보다 우선 변제받을 수 있지만 비용이 들어요.' }
      ]
    },
    {
      group: '잔금·입주 전후',
      items: [
        { id: 'reg-final', text: '잔금 전 등기부등본 최종 확인 (매매는 소유권이전등기 접수)', tags: ['all'], tip: '매매는 잔금과 동시에 소유권이전등기를 접수하고, 근저당 말소를 확인한 뒤 잔금을 치르세요.' },
        { id: 'bond', text: '국민주택채권 매입 (매매·근저당 설정 시)', tags: ['sale'], tip: '시가 1억원 이상 부동산 매매·근저당 설정 시 의무예요. 즉시 매도하면 할인 비용만 들어요.' },
        { id: 'acquisition-tax', text: '취득세 신고·납부 (잔금일부터 60일 이내)', tags: ['sale'], tip: '기한을 넘기면 가산세가 붙어요. 위택스 또는 관할 지자체에서 확인하세요.' },
        { id: 'move-in-report', text: '전입신고 (이사한 날부터 14일 이내)', tags: ['all'], tip: '주민센터 또는 정부24에서 신고해요. 14일을 넘기면 과태료가 붙을 수 있어요.' },
        { id: 'confirm-date', text: '확정일자 받기 (전세·월세)', tags: ['lease'], tip: '주민센터 방문 또는 대법원 인터넷등기소에서 받을 수 있어요. 전입신고와 함께 하면 편해요.' },
        { id: 'opposability', text: '대항력은 전입신고 + 실제 입주 다음 날 0시부터', tags: ['lease'], tip: '그 전에 집주인이 바뀌면 새 소유자에게 대항하지 못할 수 있어요.' }
      ]
    },
    {
      group: '입주·이사 후',
      items: [
        { id: 'utilities', text: '전기·가스·수도·인터넷 이전 및 계량기 지침 사진', tags: ['all'], tip: '이사 당일 계량기 지침을 사진으로 남기면 정산 분쟁이 줄어요.' },
        { id: 'admin-office', text: '관리비 정산·관리사무소 입주 신청·주차 등록', tags: ['all'], tip: '이전 집 관리비 정산 영수증과 새 집 관리사무소 입주 신청을 챙기세요.' },
        { id: 'address-change', text: '우편물 전송·주소 변경 (은행·카드·건강보험·자동차)', tags: ['all'], tip: '정부24 주소 변경과 우편물 전송신청을 함께 이용하면 편해요.' },
        { id: 'doorlock', text: '도어락 비밀번호 변경·하자 사진 기록', tags: ['all'], tip: '입주 직후 집 상태를 사진·영상으로 남겨 두면 퇴거 시 보증금 정산에 도움이 돼요.' }
      ]
    }
  ];

  /* ------------------------------------------------------------------ *
   *  DOM: 메인 계산기
   * ------------------------------------------------------------------ */
  function val(sel) {
    var el = $(sel);
    return el ? String(el.value === null || el.value === undefined ? '' : el.value).trim() : '';
  }

  function getDealType() {
    var el = document.querySelector('input[name="deal-type"]:checked');
    return el ? el.value : 'sale';
  }

  function readFormInput() {
    return {
      type: getDealType(),
      price: val('#price'),
      deposit: val('#deposit'),
      rent: val('#rent'),
      vat: val('#vat') || 'none',
      negRate: val('#neg-rate')
    };
  }

  function writeFormInput(inp) {
    var type = inp.type === 'jeonse' || inp.type === 'wolse' ? inp.type : 'sale';
    $all('input[name="deal-type"]').forEach(function (r) { r.checked = (r.value === type); });
    var price = $('#price'); if (price) price.value = inp.price === undefined ? '' : inp.price;
    var dep = $('#deposit'); if (dep) dep.value = inp.deposit === undefined ? '' : inp.deposit;
    var rent = $('#rent'); if (rent) rent.value = inp.rent === undefined ? '' : inp.rent;
    var vat = $('#vat'); if (vat) vat.value = POLICY.vat[inp.vat] ? inp.vat : 'general';
    var neg = $('#neg-rate'); if (neg) neg.value = inp.negRate === undefined ? '' : inp.negRate;
    syncTypeFields();
  }

  function syncTypeFields() {
    var type = getDealType();
    var fPrice = $('#field-price');
    var fDeposit = $('#field-deposit');
    var fRent = $('#field-rent');
    if (fPrice) fPrice.hidden = (type !== 'sale');
    if (fDeposit) fDeposit.hidden = (type === 'sale');
    if (fRent) fRent.hidden = (type !== 'wolse');
    var depLabel = $('#deposit-label');
    var depHint = $('#deposit-hint');
    if (depLabel) depLabel.textContent = type === 'jeonse' ? '전세금(보증금)' : '보증금';
    if (depHint) depHint.textContent = type === 'jeonse'
      ? '전세는 전세금 전액을 입력하세요. (예: 5억 → 50000)'
      : '보증금 + (월세 × 100), 합계 5천만원 미만이면 × 70으로 환산해요.';
  }

  function paramsFromInput(inp) {
    inp = inp || readFormInput();
    var sp = new URLSearchParams();
    sp.set('type', inp.type);
    if (inp.type === 'sale') {
      if (inp.price !== '') sp.set('price', inp.price);
    } else {
      if (inp.deposit !== '') sp.set('deposit', inp.deposit);
      if (inp.type === 'wolse' && inp.rent !== '') sp.set('rent', inp.rent);
    }
    if (inp.vat) sp.set('vat', inp.vat);
    if (inp.negRate !== '' && inp.negRate !== undefined && inp.negRate !== null) sp.set('negrate', inp.negRate);
    return sp;
  }

  function inputFromParams(search) {
    var sp;
    try { sp = new URLSearchParams(search || ''); } catch (e) { return null; }
    var type = sp.get('type');
    if (!type || !DEAL_LABELS[type]) return null;
    var out = { type: type };
    var keys = ['price', 'deposit', 'rent', 'vat'];
    keys.forEach(function (k) {
      var v = sp.get(k);
      if (v !== null && v !== '') out[k] = v;
    });
    var nr = sp.get('negrate');
    if (nr !== null && nr !== '') out.negRate = nr;
    return out;
  }

  function siteBase() {
    var url = (CONFIG.siteUrl || '').trim();
    if (url) return url.replace(/\/?$/, '/');
    return location.origin + location.pathname;
  }

  function buildShareUrl() {
    return siteBase() + '?' + paramsFromInput().toString();
  }

  function buildShareText(r, url) {
    if (!r || !r.ok) return '';
    var lines = [];
    lines.push('[이사 복비 계산 결과]');
    lines.push('· 거래 유형: ' + r.typeLabel);
    if (r.type === 'wolse') {
      lines.push('· 환산보증금: ' + fmtKorean(r.dealAmount) + ' (보증금 ' + fmtKorean(r.depositWon) + ' + 월세 ' + fmtKorean(r.rentWon) + ' × ' + r.wolseMultiplier + ')');
    } else {
      lines.push('· 거래금액: ' + fmtKorean(r.dealAmount));
    }
    lines.push('· 적용 구간: ' + r.bracketLabel + ' · 상한요율 ' + r.ratePct + '%' + (r.cap !== null ? ' · 한도액 ' + fmtKorean(r.cap) : ''));
    lines.push('· ' + (r.negotiated ? '적용 중개보수(협의 요율 ' + fmtPct(r.negotiated.appliedRate) + '%)' : '중개보수 상한') + '(한쪽 기준, 부가세 별도): ' + fmtKorean(r.appliedFee));
    if (r.negotiated && r.negotiated.fee !== r.upperFee) lines.push('· 상한 금액(참고): ' + fmtKorean(r.upperFee));
    if (r.vatKey !== 'none') lines.push('· ' + r.vatLabel + ' 포함: ' + fmtKorean(r.totalWithVat));
    lines.push('· 양쪽 합계 최대(참고): ' + fmtKorean(r.bothSides) + (r.vatKey !== 'none' ? ' (부가세 포함 ' + fmtKorean(r.bothSidesWithVat) + ')' : ' (부가세 별도)'));
    if (url) lines.push('· 계산해 보기: ' + url);
    lines.push('※ 공인중개사법 시행규칙 별표 1 기준 참고용 모의계산');
    return lines.join('\n');
  }

  function rowHtml(label, value, cls, key, won) {
    return '<div class="row' + (cls ? ' ' + cls : '') + '"' + (key ? ' data-key="' + key + '"' : '') + '>' +
      '<dt>' + escapeHtml(label) + '</dt>' +
      '<dd' + (won !== undefined && won !== null ? ' data-won="' + won + '"' : '') + '>' + value + '</dd>' +
      '</div>';
  }

  function clearTableHighlights() {
    $all('.rate-table tr.is-active').forEach(function (tr) { tr.classList.remove('is-active'); });
  }

  function renderResult(r, inp) {
    var totalEl = $('#result-total');
    var subEl = $('#result-sub');
    var eyeEl = $('#result-eyebrow');
    var badgesEl = $('#result-badges');
    var bdEl = $('#breakdown');
    var noteEl = $('#result-note');
    if (!totalEl) return;

    if (!r || !r.ok) {
      totalEl.setAttribute('data-won', '0');
      totalEl.textContent = '0원';
      if (eyeEl) eyeEl.textContent = '중개의뢰인 한쪽 기준 상한 · 부가세 별도';
      if (subEl) subEl.textContent = (r && r.error) ? r.error : '거래 유형과 금액을 입력해 주세요.';
      if (badgesEl) badgesEl.innerHTML = '';
      if (bdEl) bdEl.innerHTML = '';
      if (noteEl) noteEl.textContent = '요율표의 금액은 상한이에요. 실제 중개보수는 이 안에서 중개사와 협의해 정합니다.';
      clearTableHighlights();
      return;
    }

    if (eyeEl) {
      eyeEl.textContent = r.negotiated
        ? '중개의뢰인 한쪽 기준 · 협의 요율 적용 · 부가세 별도'
        : '중개의뢰인 한쪽 기준 상한 · 부가세 별도';
    }
    totalEl.setAttribute('data-won', String(r.appliedFee));
    totalEl.textContent = fmtKorean(r.appliedFee);

    if (subEl) {
      var sub = '거래금액 ' + fmtKorean(r.dealAmount) + ' × 상한요율 ' + r.ratePct + '%';
      if (r.capped) sub += ' → 한도액 ' + fmtKorean(r.cap) + ' 적용';
      if (r.negotiated) sub += ' · 협의 요율 ' + fmtPct(r.negotiated.appliedRate) + '% 반영';
      subEl.textContent = sub;
    }

    if (badgesEl) {
      var badges = [];
      var dealBadge = { sale: 'badge-apricot', jeonse: 'badge-sage', wolse: 'badge-rose' };
      badges.push('<span class="badge ' + dealBadge[r.type] + '">' + escapeHtml(r.typeLabel) + '</span>');
      if (r.type === 'wolse') badges.push('<span class="badge badge-butter">월세 × ' + r.wolseMultiplier + ' 환산</span>');
      badges.push('<span class="badge badge-sand">' + escapeHtml(r.bracketLabel) + '</span>');
      badges.push('<span class="badge badge-sand">상한요율 ' + r.ratePct + '%</span>');
      badges.push('<span class="badge ' + (r.capped ? 'badge-butter' : 'badge-sand') + '">' + (r.cap !== null ? '한도액 ' + fmtKorean(r.cap) + (r.capped ? ' 적용' : '') : '한도액 없음') + '</span>');
      badges.push('<span class="badge badge-blue">' + escapeHtml(VAT_LABELS[r.vatKey] || '') + '</span>');
      if (r.negotiated) badges.push('<span class="badge badge-rose">협의 요율 ' + fmtPct(r.negotiated.appliedRate) + '%</span>');
      badgesEl.innerHTML = badges.join('');
    }

    if (bdEl) {
      var rows = [];
      if (r.type === 'wolse') {
        rows.push(rowHtml('보증금', fmtExact(r.depositWon)));
        rows.push(rowHtml('월세', fmtExact(r.rentWon)));
        rows.push(rowHtml('1차 환산 (보증금 + 월세 × 100)', fmtExact(r.rawWolse)));
        if (r.wolseMultiplier === 70) {
          rows.push(rowHtml('5천만원 미만 → 재산정 (보증금 + 월세 × 70)', fmtExact(r.dealAmount), null, 'deal'));
        } else {
          rows.push(rowHtml('적용 거래금액 (환산보증금)', fmtExact(r.dealAmount), null, 'deal'));
        }
        rows.push(rowHtml('적용 구간', escapeHtml(r.bracketLabel)));
        rows.push(rowHtml('상한요율', r.ratePct + '%'));
        rows.push(rowHtml('한도액', r.cap !== null ? fmtKorean(r.cap) : '없음'));
        rows.push(rowHtml('산출식', comma(r.dealAmount) + '원 × ' + r.ratePct + '% = ' + fmtExact(r.rawFee), null, 'formula'));
        if (r.capped) rows.push(rowHtml('한도 적용', fmtExact(r.rawFee) + ' → ' + fmtExact(r.cap) + ' (한도)', null, 'cap-apply'));
      } else {
        rows.push(rowHtml(r.type === 'sale' ? '매매가 (거래금액)' : '전세금 (거래금액)', fmtKorean(r.dealAmount) + ' (' + fmtExact(r.dealAmount) + ')', null, 'deal'));
        rows.push(rowHtml('적용 구간', escapeHtml(r.bracketLabel)));
        rows.push(rowHtml('상한요율', r.ratePct + '%'));
        rows.push(rowHtml('한도액', r.cap !== null ? fmtKorean(r.cap) : '없음'));
        rows.push(rowHtml('산출식', comma(r.dealAmount) + '원 × ' + r.ratePct + '% = ' + fmtExact(r.rawFee), null, 'formula'));
        if (r.capped) rows.push(rowHtml('한도 적용', fmtExact(r.rawFee) + ' → ' + fmtExact(r.cap) + ' (한도)', null, 'cap-apply'));
      }

      if (r.negotiated) {
        rows.push(rowHtml('협의 요율', r.negotiated.exceeded
          ? '상한요율 초과 입력 → 상한요율 ' + r.ratePct + '% 적용'
          : fmtPct(r.negotiated.appliedRate) + '% 적용', null, 'neg-rate'));
        rows.push(rowHtml('협의 보수 (한쪽 기준)', fmtExact(r.negotiated.fee), null, 'neg-fee', r.negotiated.fee));
      }

      rows.push(rowHtml(
        r.negotiated ? '적용 중개보수 (한쪽 기준 · 부가세 별도)' : '중개보수 상한 (한쪽 기준)',
        fmtKorean(r.appliedFee) + ' (' + fmtExact(r.appliedFee) + ')',
        'is-total', 'fee', r.appliedFee
      ));

      if (r.vatKey === 'none') {
        rows.push(rowHtml('부가세', '미포함 (상한 금액만)', 'is-vat', 'vat'));
      } else {
        rows.push(rowHtml(r.vatLabel, fmtExact(r.vatAmount), 'is-vat', 'vat', r.vatAmount));
        rows.push(rowHtml('부가세 포함 합계 (한쪽 기준)', fmtKorean(r.totalWithVat) + ' (' + fmtExact(r.totalWithVat) + ')', 'is-vat', 'total-vat', r.totalWithVat));
      }
      rows.push(rowHtml(
        '양쪽 합계 최대 (참고)',
        fmtKorean(r.bothSides) + (r.vatKey !== 'none' ? ' · 부가세 포함 ' + fmtKorean(r.bothSidesWithVat) : ' · 부가세 별도'),
        null, 'both', r.bothSides
      ));
      bdEl.innerHTML = rows.join('');
    }

    if (noteEl) {
      var note;
      if (r.type === 'wolse' && r.wolseMultiplier === 70) {
        note = '보증금 + 월세×100 합계가 5천만원 미만이라 월세×70으로 다시 계산한 금액에 요율을 적용했어요. 합계가 정확히 5천만원이면 ×100을 그대로 써요.';
      } else if (r.negotiated && r.negotiated.exceeded) {
        note = '입력한 협의 요율 ' + fmtPct(r.negotiated.inputRate) + '%가 상한요율 ' + r.ratePct + '%보다 높아 상한요율을 적용했어요. 상한을 넘는 요율은 받을 수 없어요.';
      } else if (r.capped) {
        note = '한도액 ' + fmtKorean(r.cap) + '이 적용돼 계산 결과(' + fmtKorean(r.rawFee) + ')가 ' + fmtKorean(r.upperFee) + '으로 제한됐어요.';
      } else if (r.vatKey === 'general') {
        note = '부가세 10%는 일반과세자 기준이에요. 간이과세자라면 약 4% 수준이니 과세유형을 홈택스에서 확인해 보세요.';
      } else if (r.vatKey === 'simple') {
        note = '간이과세자 부가세 상당액은 약 4%(부가가치율 40%×10%) 수준이에요. 별도 청구는 사전 약정이 있을 때 가능해요.';
      } else {
        note = '요율표의 금액은 상한이에요. 실제 중개보수는 이 안에서 중개사와 협의해 정하고, 부가세 별도 여부를 계약서에 적어 두세요.';
      }
      noteEl.textContent = note;
    }

    clearTableHighlights();
    var activeRow = document.querySelector('.rate-table tr[data-row="' + r.bracketKey + '"]');
    if (activeRow) activeRow.classList.add('is-active');
  }

  function recalc(opts) {
    opts = opts || {};
    var inp = readFormInput();
    var r = calculate(inp);
    lastResult = r;
    renderResult(r, inp);
    if (opts.updateUrl !== false) updateUrlFromInput(inp);
  }

  function updateUrlFromInput(inp) {
    try {
      var qs = paramsFromInput(inp).toString();
      var base = location.pathname || '/';
      var target = qs ? base + '?' + qs : base;
      history.replaceState(null, '', target);
    } catch (e) { /* ignore */ }
  }

  function showToast(msg) {
    var t = $('#toast');
    if (!t) return;
    t.textContent = msg;
    t.hidden = false;
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(function () { t.hidden = true; }, 2400);
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () { return legacyCopy(text); });
    }
    return Promise.resolve(legacyCopy(text));
  }

  function legacyCopy(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (e) { return false; }
  }

  /* ------------------------------------------------------------------ *
   *  DOM: 전환율 · 주거비 계산기
   * ------------------------------------------------------------------ */
  function currentCvMode() {
    var el = document.querySelector('input[name="cv-mode"]:checked');
    return el ? el.value : 'to-wolse';
  }

  function syncCvMode() {
    var mode = currentCvMode();
    var rateField = $('#cv-rate-field');
    var rentField = $('#cv-rent-field');
    if (rateField) rateField.hidden = (mode !== 'to-wolse');
    if (rentField) rentField.hidden = (mode !== 'to-rate');
  }

  function recalcConversion() {
    var mode = currentCvMode();
    var r = calcConversion(mode, val('#cv-jeonse'), val('#cv-deposit'), val('#cv-rate'), val('#cv-rent'));
    var labelEl = $('#cv-result-label');
    var valueEl = $('#cv-result-value');
    var bdEl = $('#cv-breakdown');
    var noteEl = $('#cv-note');
    if (!valueEl) return;

    if (!r.ok) {
      if (labelEl) labelEl.textContent = mode === 'to-wolse' ? '월세로 전환하면' : '계산된 전월세 전환율';
      valueEl.textContent = '-';
      valueEl.setAttribute('data-won', '0');
      valueEl.removeAttribute('data-rate');
      if (bdEl) bdEl.innerHTML = '';
      if (noteEl) { noteEl.textContent = r.error; noteEl.className = 'mini-result-note is-warn'; }
      return;
    }

    if (r.mode === 'to-wolse') {
      if (labelEl) labelEl.textContent = '월세로 전환하면 (월)';
      valueEl.textContent = fmtKorean(r.monthly);
      valueEl.setAttribute('data-won', String(r.monthly));
      valueEl.removeAttribute('data-rate');
      if (bdEl) {
        bdEl.innerHTML =
          rowHtml('보증금 차액 (전세 − 월세보증금)', fmtExact(r.diff)) +
          rowHtml('전환율', fmtPct(r.ratePct) + '%') +
          rowHtml('연간 월세', fmtExact(r.annual), null, 'annual', r.annual) +
          rowHtml('법정 상한 (기준금리 ' + POLICY.conversion.baseRate + '% + 2%p)', fmtPct(r.legalCap) + '%');
      }
      if (noteEl) {
        if (r.overCap) {
          noteEl.textContent = '법정 상한 ' + fmtPct(r.legalCap) + '%를 넘어요. 주택임대차보호법 시행령상 전환율 상한을 확인하세요.';
          noteEl.className = 'mini-result-note is-warn';
        } else {
          noteEl.textContent = '법정 상한 ' + fmtPct(r.legalCap) + '% 이내예요. (기준금리 ' + POLICY.conversion.baseRate + '%, ' + POLICY.conversion.baseRateChecked + ' 기준)';
          noteEl.className = 'mini-result-note is-ok';
        }
      }
    } else {
      if (labelEl) labelEl.textContent = '계산된 전월세 전환율 (연)';
      valueEl.textContent = r.ratePct.toFixed(2) + '%';
      valueEl.setAttribute('data-won', '0');
      valueEl.setAttribute('data-rate', r.ratePct.toFixed(4));
      if (bdEl) {
        bdEl.innerHTML =
          rowHtml('연간 월세', fmtExact(r.annual), null, 'annual', r.annual) +
          rowHtml('보증금 차액 (전세 − 월세보증금)', fmtExact(r.diff)) +
          rowHtml('전세로 돌릴 때 필요한 보증금 차액', fmtKorean(r.diff)) +
          rowHtml('법정 상한', fmtPct(r.legalCap) + '% (' + (r.overCap ? '초과 ' + (r.ratePct - r.legalCap).toFixed(2) + '%p' : '여유 ' + (r.legalCap - r.ratePct).toFixed(2) + '%p') + ')');
      }
      if (noteEl) {
        if (r.overCap) {
          noteEl.textContent = '법정 상한 ' + fmtPct(r.legalCap) + '%를 넘어요. 주택임대차보호법 시행령상 전환율 상한을 확인하세요.';
          noteEl.className = 'mini-result-note is-warn';
        } else {
          noteEl.textContent = '법정 상한 ' + fmtPct(r.legalCap) + '% 이내예요. 전환율 = (월세×12) ÷ (전세보증금 − 월세보증금) × 100';
          noteEl.className = 'mini-result-note is-ok';
        }
      }
    }
  }

  function recalcHousing() {
    var r = calcHousing({
      deposit: val('#hc-deposit'),
      rent: val('#hc-rent'),
      maint: val('#hc-maint'),
      other: val('#hc-other'),
      loan: val('#hc-loan'),
      loanRate: val('#hc-loanrate'),
      months: val('#hc-months')
    });
    var valueEl = $('#hc-monthly');
    var bdEl = $('#hc-breakdown');
    var noteEl = $('#hc-note');
    if (!valueEl) return;

    if (!r.ok) {
      valueEl.textContent = '-';
      valueEl.setAttribute('data-won', '0');
      if (bdEl) bdEl.innerHTML = '';
      if (noteEl) { noteEl.textContent = r.error; noteEl.className = 'mini-result-note is-warn'; }
      return;
    }

    valueEl.textContent = fmtKorean(r.monthly);
    valueEl.setAttribute('data-won', String(r.monthly));
    if (bdEl) {
      var rows = [];
      rows.push(rowHtml('월세', fmtExact(r.rent)));
      rows.push(rowHtml('관리비', fmtExact(r.maint)));
      rows.push(rowHtml('기타 월 고정비', fmtExact(r.other)));
      rows.push(rowHtml('보증금 대출이자 (' + fmtExact(r.loan) + ' × ' + fmtPct(r.loanRate) + '% ÷ 12)', fmtExact(r.monthlyInterest), null, 'loan-interest', r.monthlyInterest));
      rows.push(rowHtml('월 총 주거비', fmtExact(r.monthly), 'is-total', 'monthly', r.monthly));
      rows.push(rowHtml('연간 주거비', fmtKorean(r.yearly) + ' (' + fmtExact(r.yearly) + ')', null, 'yearly', r.yearly));
      rows.push(rowHtml('계약기간(' + r.months + '개월) 총 주거비', fmtKorean(r.term) + ' (' + fmtExact(r.term) + ')', null, 'term', r.term));
      rows.push(rowHtml('입주 첫 달 필요 현금 (보증금 + 월 주거비)', fmtKorean(r.movein) + ' (' + fmtExact(r.movein) + ')', null, 'movein', r.movein));
      bdEl.innerHTML = rows.join('');
    }
    if (noteEl) {
      noteEl.textContent = r.loan > 0
        ? '보증금 대출이자(연 ' + fmtPct(r.loanRate) + '%)를 월 주거비에 포함했어요. 보증금 원금은 목돈이라 월 주거비에서 제외했어요.'
        : '보증금은 목돈이라 월 주거비에서 제외했어요. 보증금 대출을 받았다면 대출금·금리를 입력해 보세요.';
      noteEl.className = 'mini-result-note';
    }
  }

  /* ------------------------------------------------------------------ *
   *  DOM: 체크리스트
   * ------------------------------------------------------------------ */
  function loadChecklist() {
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return [];
      var arr = JSON.parse(raw);
      return Array.isArray(arr) ? arr : [];
    } catch (e) { return []; }
  }

  function saveChecklist(ids) {
    try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(ids)); } catch (e) { /* ignore */ }
  }

  function tagHtml(tags) {
    var map = { all: ['공통', 'tag-all'], sale: ['매매', 'tag-sale'], lease: ['전세·월세', 'tag-lease'] };
    return (tags || []).map(function (t) {
      var m = map[t] || [t, 'tag-all'];
      return '<span class="tag ' + m[1] + '">' + escapeHtml(m[0]) + '</span>';
    }).join('');
  }

  function renderChecklist() {
    var wrap = $('#checklist-groups');
    if (!wrap) return;
    var checked = loadChecklist();
    var html = '';
    CHECKLIST.forEach(function (group, gi) {
      var gid = 'check-group-' + gi;
      html += '<section class="check-group card" aria-labelledby="' + gid + '" data-group="' + gi + '">';
      html += '<div class="check-group-head">';
      html += '<h3 id="' + gid + '"><span class="check-group-num">' + (gi + 1) + '</span>' + escapeHtml(group.group) + '</h3>';
      html += '<span class="check-group-count" data-group-count="' + gi + '">0/' + group.items.length + '</span>';
      html += '</div>';
      group.items.forEach(function (item) {
        var isDone = checked.indexOf(item.id) !== -1;
        var cid = 'ck-' + item.id;
        html += '<label class="check-item' + (isDone ? ' done' : '') + '" for="' + cid + '" data-check-id="' + item.id + '">' +
          '<input type="checkbox" id="' + cid + '" data-check-id="' + item.id + '"' + (isDone ? ' checked' : '') + '>' +
          '<span class="check-item-body">' +
            '<span class="check-item-text">' + escapeHtml(item.text) +
              '<span class="check-tags">' + tagHtml(item.tags) + '</span>' +
            '</span>' +
            '<span class="check-item-tip">' + escapeHtml(item.tip) + '</span>' +
          '</span>' +
        '</label>';
      });
      html += '</section>';
    });
    wrap.innerHTML = html;
    updateChecklistProgress();
  }

  function updateChecklistProgress() {
    var all = $all('#checklist-groups input[type="checkbox"]');
    var done = all.filter(function (c) { return c.checked; }).length;
    var total = all.length;
    var pct = total ? Math.round(done / total * 100) : 0;

    var countEl = $('#checklist-count');
    if (countEl) countEl.textContent = done + ' / ' + total;
    var bar = $('#checklist-bar');
    if (bar) bar.style.width = pct + '%';
    var prog = $('#checklist-progress');
    if (prog) prog.setAttribute('aria-valuenow', String(pct));

    CHECKLIST.forEach(function (group, gi) {
      var boxes = $all('#checklist-groups input[data-check-id]').filter(function (c) {
        var id = c.getAttribute('data-check-id');
        return group.items.some(function (it) { return it.id === id; });
      });
      var gDone = boxes.filter(function (c) { return c.checked; }).length;
      var el = document.querySelector('[data-group-count="' + gi + '"]');
      if (el) el.textContent = gDone + '/' + group.items.length;
    });
  }

  function onChecklistChange(e) {
    var box = e.target;
    if (!box || box.type !== 'checkbox' || !box.getAttribute('data-check-id')) return;
    var id = box.getAttribute('data-check-id');
    var ids = loadChecklist();
    var idx = ids.indexOf(id);
    if (box.checked && idx === -1) ids.push(id);
    if (!box.checked && idx !== -1) ids.splice(idx, 1);
    saveChecklist(ids);
    var label = box.closest('.check-item');
    if (label) label.classList.toggle('done', box.checked);
    updateChecklistProgress();
  }

  function resetChecklist() {
    saveChecklist([]);
    $all('#checklist-groups input[type="checkbox"]').forEach(function (c) {
      c.checked = false;
      var label = c.closest('.check-item');
      if (label) label.classList.remove('done');
    });
    updateChecklistProgress();
    showToast('체크리스트를 초기화했어요.');
  }

  /* ------------------------------------------------------------------ *
   *  메타 · 배너 슬롯
   * ------------------------------------------------------------------ */
  function applySiteMeta() {
    var url = (CONFIG.siteUrl || '').trim();
    if (!url) return;
    var base = url.replace(/\/?$/, '/');
    var canon = document.querySelector('link[rel="canonical"]');
    if (canon) canon.setAttribute('href', base);
    var ogUrl = document.querySelector('meta[property="og:url"]');
    if (ogUrl) ogUrl.setAttribute('content', base);
    var ogImg = document.querySelector('meta[property="og:image"]');
    if (ogImg) ogImg.setAttribute('content', base + 'previews/og.png');
    var twImg = document.querySelector('meta[name="twitter:image"]');
    if (twImg) twImg.setAttribute('content', base + 'previews/og.png');
    $all('script[type="application/ld+json"]').forEach(function (s) {
      try {
        var data = JSON.parse(s.textContent);
        if (data && data['@type'] === 'WebApplication') {
          data.url = base;
          s.textContent = JSON.stringify(data);
        }
      } catch (e) { /* ignore */ }
    });
  }

  function renderSlots() {
    /* AI 부수익 1분 진단기 연결 배너 슬롯 */
    var kit = CONFIG.paidKit || {};
    var kitSlot = document.getElementById('paid-kit-slot');
    if (kitSlot) {
      if (kit.enabled && kit.url) {
        kitSlot.hidden = false;
        kitSlot.setAttribute('data-slot-state', 'active');
        var bullets = Array.isArray(kit.bullets) && kit.bullets.length
          ? '<ul class="promo-bullets">' + kit.bullets.map(function (b) { return '<li>' + escapeHtml(b) + '</li>'; }).join('') + '</ul>'
          : '';
        kitSlot.innerHTML =
          '<aside class="promo-card promo-kit" id="paid-kit-card" aria-label="' + escapeHtml(kit.title || '연결 배너') + '">' +
            '<div class="promo-body">' +
              '<span class="promo-badge">' + escapeHtml(kit.badge || '추천') + '</span>' +
              '<h3 class="promo-title">' + escapeHtml(kit.title || '') + '</h3>' +
              '<p class="promo-desc">' + escapeHtml(kit.description || '') + '</p>' +
              bullets +
              (kit.note ? '<p class="promo-note">' + escapeHtml(kit.note) + '</p>' : '') +
            '</div>' +
            '<div class="promo-action">' +
              (kit.priceLabel ? '<p class="promo-price"><span>' + escapeHtml(kit.priceLabel) + '</span></p>' : '') +
              (kit.priceNote ? '<p class="promo-price-note">' + escapeHtml(kit.priceNote) + '</p>' : '') +
              '<a class="btn btn-primary" id="paid-kit-cta" href="' + escapeHtml(kit.url) + '" target="_blank" rel="' + escapeHtml(kit.rel || 'noopener') + '">' + escapeHtml(kit.ctaLabel || '보러 가기') + '</a>' +
            '</div>' +
          '</aside>';
      } else {
        kitSlot.hidden = true;
        kitSlot.setAttribute('data-slot-state', 'off');
        kitSlot.innerHTML = '';
      }
    }

    /* 쿠팡 파트너스 배너 슬롯 */
    var cp = CONFIG.coupangBanner || {};
    var cpSlot = document.getElementById('coupang-banner-slot');
    if (cpSlot) {
      if (cp.enabled && cp.url) {
        cpSlot.hidden = false;
        cpSlot.setAttribute('data-slot-state', 'active');
        cpSlot.innerHTML =
          '<aside class="promo-card promo-coupang" id="coupang-banner" aria-label="' + escapeHtml(cp.title || '쿠팡 파트너스 배너') + '">' +
            (cp.imageUrl ? '<img class="promo-image" src="' + escapeHtml(cp.imageUrl) + '" alt="" loading="lazy">' : '') +
            '<div class="promo-body">' +
              '<span class="promo-badge promo-badge-coupang">' + escapeHtml(cp.badge || '쿠팡 파트너스') + '</span>' +
              '<h3 class="promo-title">' + escapeHtml(cp.title || '') + '</h3>' +
              '<p class="promo-desc">' + escapeHtml(cp.description || '') + '</p>' +
              '<p class="promo-disclosure" id="coupang-disclosure">' + escapeHtml(cp.disclosure || '') + '</p>' +
            '</div>' +
            '<div class="promo-action">' +
              '<a class="btn btn-primary" id="coupang-cta" href="' + escapeHtml(cp.url) + '" target="_blank" rel="noopener sponsored" data-goatcounter-click="coupang:moving-cost-calc-bottom">' + escapeHtml(cp.ctaLabel || '보러 가기') + '</a>' +
            '</div>' +
          '</aside>';
      } else {
        cpSlot.hidden = true;
        cpSlot.setAttribute('data-slot-state', 'off');
        cpSlot.innerHTML = '';
      }
    }

    /* 쿠팡 파트너스 중간 추천 카드 슬롯 (입력 폼 바로 아래 · 첫 로드부터 항상 노출)
       사이트 팔레트에 맞춘 네이티브 팁 카드 — 카드 전체가 링크이고, 쿠팡 파트너스 고지는
       카드 하단의 작은 회색 주석으로 조용히 표시한다. */
    var cm = CONFIG.coupangMidBanner || {};
    var cmSlot = document.getElementById('coupang-mid-slot');
    if (cmSlot) {
      if (cm.enabled && cm.url) {
        cmSlot.hidden = false;
        cmSlot.setAttribute('data-slot-state', 'active');
        cmSlot.innerHTML =
          '<a class="tip-pick" id="coupang-mid-card" href="' + escapeHtml(cm.url) + '" target="_blank" rel="noopener sponsored" data-goatcounter-click="coupang:moving-cost-calc-mid">' +
            (cm.kicker ? '<span class="tip-pick-kicker">' + escapeHtml(cm.kicker) + '</span>' : '') +
            '<span class="tip-pick-title">' + escapeHtml(cm.title || '') + '</span>' +
            '<span class="tip-pick-desc">' + escapeHtml(cm.description || '') + '</span>' +
            '<span class="tip-pick-more" id="coupang-mid-cta">' + escapeHtml(cm.ctaLabel || '자세히 보기') + ' <span aria-hidden="true">→</span></span>' +
            '<span class="tip-pick-foot"><span class="tip-pick-partner">쿠팡 파트너스</span><span id="coupang-mid-disclosure">' + escapeHtml(cm.disclosure || '') + '</span></span>' +
          '</a>';
      } else {
        cmSlot.hidden = true;
        cmSlot.setAttribute('data-slot-state', 'off');
        cmSlot.innerHTML = '';
      }
    }
  }

  /* ------------------------------------------------------------------ *
   *  초기화
   * ------------------------------------------------------------------ */
  function initUI() {
    applySiteMeta();
    renderSlots();

    /* 체크리스트 */
    renderChecklist();
    var checklistWrap = $('#checklist-groups');
    if (checklistWrap) {
      checklistWrap.addEventListener('change', onChecklistChange);
    }
    var checklistReset = $('#checklist-reset');
    if (checklistReset) checklistReset.addEventListener('click', resetChecklist);

    /* 메인 계산기 */
    var form = $('#calc-form');
    if (form) {
      var initial = Object.assign({}, DEFAULTS);
      var fromUrl = inputFromParams(location.search);
      if (fromUrl) initial = Object.assign({}, DEFAULTS, fromUrl);
      /* URL에 type만 있고 금액이 없으면 타입별 예시값 보정 */
      if (fromUrl) {
        if (initial.type === 'jeonse' && !fromUrl.deposit) initial.deposit = '50000';
        if (initial.type === 'wolse' && !fromUrl.deposit) initial.deposit = '1000';
        if (initial.type === 'wolse' && !fromUrl.rent) initial.rent = '50';
        if (initial.type === 'sale' && !fromUrl.price) initial.price = '85000';
      }
      writeFormInput(initial);

      form.addEventListener('change', function (e) {
        if (e.target && e.target.name === 'deal-type') {
          var newType = e.target.value;
          var depEl = $('#deposit');
          var priceEl = $('#price');
          /* 비어 있거나 다른 유형의 예시값이면 자연스러운 예시값으로 채워요 */
          if (newType === 'jeonse' && depEl && (depEl.value === '' || depEl.value === '1000')) depEl.value = '50000';
          if (newType === 'wolse' && depEl && depEl.value === '50000') depEl.value = '1000';
          if (newType === 'sale' && priceEl && priceEl.value === '') priceEl.value = '85000';
          syncTypeFields();
        }
        recalc({ updateUrl: true });
      });
      form.addEventListener('input', function (e) {
        if (e.target && e.target.type === 'number') recalc({ updateUrl: true });
      });
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        recalc({ updateUrl: true });
        var result = $('#result');
        if (result && result.scrollIntoView) result.scrollIntoView({ behavior: 'smooth', block: 'start' });
        var card = $('#result-card');
        if (card) {
          card.classList.remove('flash');
          void card.offsetWidth;
          card.classList.add('flash');
        }
      });

      var resetBtn = $('#calc-reset');
      if (resetBtn) {
        resetBtn.addEventListener('click', function () {
          writeFormInput(DEFAULTS);
          recalc({ updateUrl: true });
          showToast('입력을 처음 상태로 되돌렸어요.');
        });
      }

      /* 금액 빠른 선택 칩 */
      $all('.chip[data-price]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var el = $('#price'); if (el) el.value = btn.getAttribute('data-price');
          recalc({ updateUrl: true });
        });
      });
      $all('.chip[data-deposit]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var el = $('#deposit'); if (el) el.value = btn.getAttribute('data-deposit');
          recalc({ updateUrl: true });
        });
      });
      $all('.chip[data-rent]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var el = $('#rent'); if (el) el.value = btn.getAttribute('data-rent');
          recalc({ updateUrl: true });
        });
      });

      /* 복사 · 공유 */
      var copyBtn = $('#copy-result');
      if (copyBtn) {
        copyBtn.addEventListener('click', function () {
          var r = lastResult || calculate(readFormInput());
          if (!r || !r.ok) { showToast('먼저 금액을 입력해 주세요.'); return; }
          copyText(buildShareText(r, buildShareUrl())).then(function (ok) {
            showToast(ok ? '결과를 복사했어요. 단톡방·커뮤니티에 붙여넣어 보세요!' : '복사에 실패했어요. 결과 영역을 길게 눌러 복사해 주세요.');
          });
        });
      }
      var linkBtn = $('#copy-link');
      if (linkBtn) {
        linkBtn.addEventListener('click', function () {
          copyText(buildShareUrl()).then(function (ok) {
            showToast(ok ? '결과 링크를 복사했어요. 같은 조건으로 다시 계산할 수 있어요!' : '링크 복사에 실패했어요.');
          });
        });
      }
      var nativeBtn = $('#share-native');
      if (nativeBtn) {
        if (navigator.share) {
          nativeBtn.hidden = false;
          nativeBtn.addEventListener('click', function () {
            var r = lastResult || calculate(readFormInput());
            var url = buildShareUrl();
            navigator.share({ title: document.title, text: buildShareText(r, ''), url: url }).catch(function () { /* 사용자가 취소 */ });
          });
        } else {
          nativeBtn.hidden = true;
        }
      }

      recalc({ updateUrl: false });
    }

    /* 전월세 전환 계산기 */
    var cvCard = $('#conversion-card');
    if (cvCard) {
      syncCvMode();
      cvCard.addEventListener('input', recalcConversion);
      cvCard.addEventListener('change', function (e) {
        if (e.target && e.target.name === 'cv-mode') syncCvMode();
        recalcConversion();
      });
      recalcConversion();
    }

    /* 총 주거비 계산기 */
    var hcCard = $('#housing-card');
    if (hcCard) {
      hcCard.addEventListener('input', recalcHousing);
      hcCard.addEventListener('change', recalcHousing);
      recalcHousing();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initUI);
  } else {
    initUI();
  }

  /* 테스트·확장용 공개 API */
  window.MovingCalc = {
    version: '1.0.0',
    POLICY: POLICY,
    DEAL_LABELS: DEAL_LABELS,
    DEFAULTS: DEFAULTS,
    CHECKLIST: CHECKLIST,
    STORAGE_KEY: STORAGE_KEY,
    calculate: calculate,
    calcConversion: calcConversion,
    calcHousing: calcHousing,
    bracketFor: bracketFor,
    fmtKorean: fmtKorean,
    fmtExact: fmtExact,
    buildShareText: buildShareText,
    buildShareUrl: buildShareUrl,
    paramsFromInput: paramsFromInput,
    inputFromParams: inputFromParams
  };
})();
