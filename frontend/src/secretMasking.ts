// Mirror the chat-boundary patterns in backend/app/secret_masking.py.
const hidden = "[Secret hidden]";
const privateKey = /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|(?![\s\S]))/gi;
const secretLine = /^[^\r\n]*?\b(?:password|passphrase|api[ _-]?key|aws[ _-]+secret[ _-]+access[ _-]+key|(?:access|auth|bearer|refresh|session)[ _-]?token|client[ _-]?secret|private[ _-]?key|one[ _-]?time[ _-]?(?:password|code)|otp|pin)\b(?:[ \t]+(?:for|of|to)[ \t]+[^\r\n:=]{1,100}?)?(?:["'`]?[ \t]*[:=][ \t]*|[ \t]+(?:is|was)[ \t]+)(?:[ \t]*\r?\n[ \t]*)?[^\s][^\r\n]*/gim;
const token = /\b(?:Bearer[ \t]+[A-Za-z0-9._~+/=-]{12,}|(?:AKIA|ASIA)[A-Z0-9]{16}|(?:gh[pousr]_|github_pat_|sk-(?:proj-|ant-)?|xox[baprs]-)[A-Za-z0-9_-]{12,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b/g;

export function maskChatSecrets(text: string) {
  return text.replace(privateKey, hidden).replace(secretLine, hidden).replace(token, hidden);
}
