export function preorderError(message: string) {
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
