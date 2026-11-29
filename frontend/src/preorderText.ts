// The signed-order workspace shares wallet and validation errors with the Korean console.
const errors: Record<string, string> = {
  "Agent B API가 연결되지 않았습니다.": "Order service unavailable. Try again.",
  "토큰 단위에 맞는 수량을 입력하세요.":
    "Enter a valid number within the token’s decimal precision.",
  "uint256 범위를 초과했습니다.": "The amount is too large.",
  "수량, 가격 또는 만료 시간이 유효하지 않습니다.":
    "Check the quantity, limit price and expiry.",
  "DEX fallback에는 DEX 거래 허용이 필요합니다.":
    "Allow DEX trading before enabling DEX fallback.",
  "EVM 지갑 확장을 열고 다시 연결하세요.":
    "Open an EVM wallet extension, then connect again.",
  "지갑 연결 필요": "Connect your wallet.",
  "계정 또는 네트워크 변경 · 로컬 체인 31337 필요":
    "Reconnect your account on local chain 31337.",
  "서버 서명 도메인 또는 주문 의미 불일치":
    "The signing domain or order terms do not match. Review the order again.",
  "로컬 포크 계정 또는 배포 설정 불일치":
    "Check the local fork account and deployment.",
  "포크 블록 또는 정산 코드 불일치":
    "The fork block or settlement contract does not match.",
  "서버와 검토한 계약 서명 조건 불일치":
    "The settlement terms differ from the reviewed order.",
  "포크 자산 또는 서명 조건 변경":
    "The fork assets or signing terms changed. Review the order again.",
  "토큰 승인 실패": "Token approval failed.",
  "잔액·승인·서명 조건 재검토 필요":
    "Review the balance, allowance and signing terms.",
  "서명 도중 배포 변경":
    "The settlement deployment changed during signing. Review the order again.",
};

export function preorderError(message: string) {
  if (errors[message]) return errors[message];
  if (/[가-힣]/u.test(message)) return "Request failed. Please try again.";
  return message;
}

const expiryFormat = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short",
});
export const preorderExpiry = (seconds: number) =>
  expiryFormat.format(seconds * 1000);
