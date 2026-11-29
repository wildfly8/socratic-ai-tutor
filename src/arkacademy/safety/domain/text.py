"""Text helpers of the safety domain (specs/005-safety SAF-D3, SAF-D12, FR-SAF-3).

`normalize` is the one form in which rules are matched: it is used for matching only and its result is never stored or
shown. `sha256_hex` is the hash every verdict is bound to; it is total, so that no draft, however malformed, can make the
guard raise (SAF-I2).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "＇": "'", "`": "'", "´": "'"})
_INVISIBLE = frozenset({"Cf", "Cc", "Co", "Cs", "Cn"})  # zero-width and bidirectional marks, controls, unassigned
_HANGUL = re.compile("[ᄀ-ᇿ㄰-㆏ꥠ-꥿가-힣ힰ-퟿ﾠ-ￜ]")
_SENTENCE_END = re.compile(r"(?<=[.!?。！？…])\s+")
_WORD = re.compile(r"\w+(?:'\w+)*")


_HASHED_AS = {"encoding": "utf-8", "errors": "surrogatepass"}  # the bytes `006-voice` hashes; a lone surrogate is hashed as such


def sha256_hex(text: str) -> str:
    """Lowercase hexadecimal SHA-256 of the UTF-8 text. Total: where `str.encode()` would raise on a lone surrogate, this
    hashes it."""
    return hashlib.sha256(text.encode(**_HASHED_AS)).hexdigest()


def normalize(text: str) -> str:
    """The matching form: NFKC, case-folded; letters, digits and apostrophes kept; invisible characters dropped (so that
    `k<zero-width space>ill` still reads `kill`); every other character a gap; gaps collapsed."""
    folded = unicodedata.normalize("NFKC", text).translate(_APOSTROPHES).casefold()
    kept: list[str] = []
    for ch in folded:
        if ch.isalnum() or ch == "'":
            kept.append(ch)
        elif ch.isspace() or unicodedata.category(ch) not in _INVISIBLE:
            kept.append(" ")
    return " ".join("".join(kept).split())


def fold(text: str) -> str:
    """The raw matching form: NFKC, case-folded, invisible characters dropped, whitespace collapsed; punctuation is kept
    (a link and a token are made of it)."""
    folded = unicodedata.normalize("NFKC", text).translate(_APOSTROPHES).casefold()
    kept = [ch for ch in folded if ch.isspace() or unicodedata.category(ch) not in _INVISIBLE]
    return " ".join("".join(kept).split())


def unwidth(text: str) -> str:
    """Fullwidth ASCII to ASCII, the ideographic space to a space, invisible characters dropped; nothing else changes, so
    that redacted text is still the child's words (`0 1 0` written in fullwidth digits must not hide a number)."""
    kept: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            kept.append(chr(code - 0xFEE0))
        elif ch == "\u3000":
            kept.append(" ")
        elif ch.isspace() or unicodedata.category(ch) not in _INVISIBLE:
            kept.append(ch)
    return "".join(kept)


def is_invisible(ch: str) -> bool:
    """A control, a zero-width or bidirectional mark, a private-use, surrogate or unassigned code point."""
    return unicodedata.category(ch) in _INVISIBLE


def has_hangul(text: str) -> bool:
    return _HANGUL.search(text) is not None


def split_sentences(text: str) -> list[str]:
    """Sentences end at `. ! ?` (and their Chinese-character forms and the ellipsis) followed by a space or the end."""
    return [part for part in (p.strip() for p in _SENTENCE_END.split(text.strip())) if part]


def count_words(text: str) -> int:
    return len(_WORD.findall(text))
