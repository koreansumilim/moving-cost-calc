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

   3) 쿠팡 파트너스 배너 슬롯 — coupangBanner
      - enabled: true + url 입력 시 페이지 하단에 배너가 표시되고,
        disclosure(공식 대가성 문구)가 함께 노출됩니다.
      - 기본값은 enabled: false (비어 있으면 슬롯 자체가 숨겨집니다).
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

  /* 쿠팡 파트너스 배너 슬롯 (기본 비활성 — enabled:true + url 입력 시 노출) */
  coupangBanner: {
    enabled: false,
    badge: '쿠팡 파트너스',
    title: '이사 준비물, 쿠팡에서 한 번에 보기',
    description: '박스·테이프·완충재·정리용품 등 이사 필수템',
    imageUrl: '',
    ctaLabel: '쿠팡에서 보기',
    url: '',
    disclosure: '이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.'
  }
};
