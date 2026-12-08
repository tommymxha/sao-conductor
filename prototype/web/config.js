/* SAO Conductor — 백엔드 연결 설정
 *
 * 기본값 "" 은 "같은 출처" 를 뜻합니다. 즉 FastAPI 가 대시보드를 직접 서빙하는 경우(로컬 실행)
 * 는 이 값을 그대로 두면 됩니다.
 *
 * Cloudflare Pages 에 정적 대시보드만 올리고 백엔드는 별도 호스트에 두는 경우:
 *   apiBase 를 백엔드 공개 주소로 지정하세요. 끝에 슬래시 를 넣지 않습니다.
 *
 *   window.SAO_CONFIG = { apiBase: "https://sao.example.com" };
 */
window.SAO_CONFIG = { apiBase: "" };
