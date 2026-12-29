/* ==========================================================================
   이사 복비·전월세 비용 계산기 — 사이트 설정
   --------------------------------------------------------------------------
   이 파일만 수정하면 사이트에 바로 반영됩니다. (빌드 과정 없음)

   1) 배포 주소
      - siteUrl: 배포 후 실제 주소를 넣으면 canonical·og:url·og:image와
        "결과 링크 복사"가 절대 주소로 바뀝니다.
        비워 두면 현재 접속 주소를 그대로 사용합니다.

   2) 연결 배너 슬롯 — paidKit (AI 부수익 1분 진단기)
      - enabled: true + url 입력 시 계산기·체크리스트 아래에 안내 카드가
        표시됩니다. (2026-12-20 첫 배포부터 활성)
      - 쿠팡 배너 슬롯과는 위아래 스택 레이아웃으로 겹치지 않게 배치됩니다.

   3) 쿠팡 파트너스 배너 슬롯 — coupangMidBanner(중간) · coupangBanner(하단)
      - 2026-12-20 쿠팡 파트너스 단축 링크 연결로 라이브 활성 (대표님·1팀 전달).
      - coupangMidBanner — 입력 폼 바로 아래에 첫 로드부터 항상 노출되는 팁 카드.
        (사이트 팔레트에 맞춘 네이티브 카드 · 카드 전체가 링크 · 아래에 조용한 쿠팡 파트너스 고지 문구)
      - coupangBanner — 페이지 하단에 노출되는 배너.
      - enabled: true + url 입력 시 노출되고, disclosure(공식 대가성 문구)가 함께 표시됩니다.
      - 비어 있으면(enabled:false 또는 url 없음) 슬롯 자체가 숨겨집니다.
      - 링크는 새 창(target="_blank", rel="noopener sponsored")으로 열립니다.
      - 공식 문구: "이 포스팅은 쿠팡 파트너스 활동의 일환으로,
        이에 따른 일정액의 수수료를 제공받습니다."

   4) 계산 기준(요율·한도액·부가세율·기준금리)은 app.js 상단 POLICY 객체에
      모여 있습니다.
   ========================================================================== */

window.MOVING_CALC_CONFIG = {
  siteName: '이사 복비·전월세 비용 계산기',
  publisherName: '이사비용 계산기',

  /* 배포 주소. 비워 두면 현재 주소 사용 */
  siteUrl: 'https://koreansumilim.github.io/moving-cost-calc/',

  /* AI 부수익 1분 진단기 연결 배너 슬롯 (2026-12-20 라이브 활성) */
  paidKit: {
    enabled: true,
    badge: '주거비 아끼고 부수익 더하기',
    title: '퇴근 후 하루 1시간, 나에게 맞는 AI 부수익 루트 1분 진단',
    description: '얼굴·인스타 공개 없이 집에서 시작할 수 있는 AI 부업 유형을 6문항 1분 진단으로 확인해 보세요.',
    bullets: [],
    priceLabel: '',
    priceNote: '',
    ctaLabel: '1분 무료 진단 해보기',
    url: 'https://koreansumilim.github.io/ai-income-finder/',
    note: '무료 · 회원가입 없음 · 답변은 브라우저에만 저장',
    rel: 'noopener'
  },

  /* 쿠팡 파트너스 중간 추천 카드 (입력 폼 바로 아래 · 첫 로드부터 항상 노출 · 네이티브 팁 카드) */
  coupangMidBanner: {
    enabled: true,
    kicker: '💡 이사 준비하며 같이 챙기는 것',
    title: '이사박스, 막판에 급하게 사지 말고 미리 챙겨 두세요',
    description: '코멧 두꺼운 이사박스 3T 3호~7호 5개입 — 책·그릇처럼 무거운 짐을 옮길 때 파손 걱정을 줄여 주는 두꺼운 박스예요.',
    ctaLabel: '이사박스 살펴보기',
    url: 'https://link.coupang.com/a/jCZCu9Ozeu?subid=webtool',
    disclosure: '이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.'
  },

  /* 쿠팡 파트너스 하단 배너 슬롯 (페이지 하단 · 2026-12-20 라이브 활성 · 공식 대가성 문구 포함) */
  coupangBanner: {
    enabled: true,
    badge: '쿠팡 파트너스',
    title: '이사 온 새집 정리 · 부피 줄이는 압축팩',
    description: '리벤스 매직 이불용 밸브형 압축팩 — 이불·겨울옷 부피를 줄여 이사 짐 정리와 계절 보관에 좋아요',
    imageUrl: '',
    ctaLabel: '쿠팡에서 보기',
    url: 'https://link.coupang.com/a/jCZDWvHXno?subid=webtool',
    disclosure: '이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.'
  }
};
