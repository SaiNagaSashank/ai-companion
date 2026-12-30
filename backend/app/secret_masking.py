"""Mask recognizable secrets at the chat boundary."""

import re


SECRET_PLACEHOLDER = "[Secret hidden]"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
    re.IGNORECASE,
)
_SECRET_LINE = re.compile(
    r"^[^\r\n]*?\b(?:password|passphrase|api[ _-]?key|aws[ _-]+secret[ _-]+access[ _-]+key|"
    r"(?:access|auth|bearer|refresh|session)[ _-]?token|client[ _-]?secret|private[ _-]?key|"
    r"one[ _-]?time[ _-]?(?:password|code)|otp|pin)\b"
    r"(?:[ \t]+(?:for|of|to)[ \t]+[^\r\n:=]{1,100}?)?"
    r"""(?:["'`]?[ \t]*(?:[:=])[ \t]*|[ \t]+(?:is|was)[ \t]+)"""
    r"(?:[ \t]*\r?\n[ \t]*)?[^\s][^\r\n]*",
    re.IGNORECASE | re.MULTILINE,
)
_TOKEN = re.compile(
    r"\b(?:Bearer[ \t]+[A-Za-z0-9._~+/=-]{12,}|(?:AKIA|ASIA)[A-Z0-9]{16}|"
    r"(?:gh[pousr]_|github_pat_|sk-(?:proj-|ant-)?|xox[baprs]-)[A-Za-z0-9_-]{12,}|"
    r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b",
)


def mask_chat_secrets(text: str) -> str:
    text = _PRIVATE_KEY.sub(SECRET_PLACEHOLDER, text)
    text = _SECRET_LINE.sub(SECRET_PLACEHOLDER, text)
    return _TOKEN.sub(SECRET_PLACEHOLDER, text)


def contains_chat_secret(text: str) -> bool:
    return SECRET_PLACEHOLDER in text or mask_chat_secrets(text) != text
