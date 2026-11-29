"""The small YAML the authoring files use (specs/003-curriculum CUR-D7), read without a dependency.

Supported: block mappings and sequences by indentation (spaces only), comments, plain scalars (strings, integers, decimals,
true, false, null), single- and double-quoted strings, literal (`|`) and folded (`>`) blocks, flow lists of scalars and the
empty `{}`. Not supported, and refused with a typed error: tabs, anchors, aliases, tags, several documents, flow mappings,
nested flow lists and complex keys. `load` is total: it returns a value or raises `YamlError`, whose message names a line
and a reason and never quotes the document (content files hold no child data, but an error message is no place for text).
"""

from __future__ import annotations

import re
from dataclasses import dataclass


class YamlError(ValueError):
    def __init__(self, line: int, reason: str) -> None:
        super().__init__(f"line {line}: {reason}")
        self.line = line
        self.reason = reason


_INT = re.compile(r"[-+]?\d+")
_FLOAT = re.compile(r"[-+]?\d+\.\d+")
_ESCAPES = {"\\": "\\", '"': '"', "n": "\n", "t": "\t", "r": "\r"}
_INDICATOR = re.compile(r"[|>][-+]?")


@dataclass(frozen=True)
class _Line:
    index: int  # position in the raw lines
    indent: int
    text: str  # without its indentation and its trailing comment

    @property
    def number(self) -> int:
        return self.index + 1


def _strip_comment(text: str) -> str:
    quote = ""
    previous = " "
    position = 0
    while position < len(text):
        char = text[position]
        if quote:
            if quote == '"' and char == "\\":
                position += 1
            elif quote == "'" and text[position : position + 2] == "''":
                position += 1
            elif char == quote:
                quote = ""
        elif char in "'\"" and previous in " [,:-":
            quote = char
        elif char == "#" and previous in " \t":
            return text[:position].rstrip()
        previous = char
        position += 1
    return text.rstrip()


def _is_dash(text: str) -> bool:
    return text == "-" or text.startswith("- ")


class _Parser:
    def __init__(self, text: str) -> None:
        self.raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.pos = 0
        self.started = False

    def peek(self) -> _Line | None:
        index = self.pos
        while index < len(self.raw):
            line = self.raw[index]
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                lead = len(line) - len(line.lstrip(" \t"))
                if "\t" in line[:lead]:
                    raise YamlError(index + 1, "tabs are not allowed in indentation")
                if stripped == "---":
                    if self.started:
                        raise YamlError(index + 1, "only one document is supported")
                    self.started = True
                    self.pos = index = index + 1
                    continue
                self.started = True
                return _Line(index, lead, _strip_comment(stripped))
            index += 1
        return None

    # --- blocks ---------------------------------------------------------------------------------------------------

    def block(self, parent_indent: int) -> object:
        entry = self.peek()
        if entry is None or entry.indent <= parent_indent:
            return None
        return self.sequence(entry.indent) if _is_dash(entry.text) else self.mapping(entry.indent)

    def value_of_key(self, indent: int) -> object:
        entry = self.peek()
        if entry is not None and entry.indent == indent and _is_dash(entry.text):
            return self.sequence(indent)  # a list may sit at the indentation of its key
        return self.block(indent)

    def mapping(self, indent: int) -> dict[str, object]:
        result: dict[str, object] = {}
        while (entry := self.peek()) is not None and entry.indent >= indent:
            if entry.indent > indent:
                raise YamlError(entry.number, "unexpected indentation")
            if _is_dash(entry.text):
                raise YamlError(entry.number, "a list and a mapping are mixed")
            key, rest = self.split_key(entry)
            if key in result:
                raise YamlError(entry.number, "a key appears twice")
            self.pos = entry.index + 1
            if rest == "":
                result[key] = self.value_of_key(indent)
            elif _INDICATOR.fullmatch(rest):
                result[key] = self.block_scalar(entry, indent, rest)
            else:
                result[key] = self.scalar(rest, entry.number)
        return result

    def sequence(self, indent: int) -> list[object]:
        result: list[object] = []
        while (entry := self.peek()) is not None and entry.indent >= indent:
            if entry.indent > indent:
                raise YamlError(entry.number, "unexpected indentation")
            if not _is_dash(entry.text):
                raise YamlError(entry.number, "a list and a mapping are mixed")
            rest = entry.text[1:].lstrip()
            self.pos = entry.index + 1
            if rest == "":
                result.append(self.block(indent))
            elif self.looks_like_entry(rest):
                column = indent + len(entry.text) - len(rest)
                self.raw[entry.index] = " " * column + rest  # the first entry of a mapping that starts on the dash line
                self.pos = entry.index
                result.append(self.mapping(column))
            else:
                result.append(self.scalar(rest, entry.number))
        return result

    @staticmethod
    def looks_like_entry(text: str) -> bool:
        if text[0] in "[{'\"":
            return text[0] in "'\"" and re.match(r"""(?:'[^']*'|"[^"]*")\s*:(?:\s|$)""", text) is not None
        return re.search(r":(?:\s|$)", text) is not None

    def split_key(self, entry: _Line) -> tuple[str, str]:
        text = entry.text
        if text[0] in "'\"":
            match = re.match(r"""('(?:[^']|'')*'|"(?:[^"\\]|\\.)*")\s*:(?:\s+(.*))?$""", text)
            if match is None:
                raise YamlError(entry.number, "a line is a key and a value, or a list item")
            return str(self.scalar(match.group(1), entry.number)), (match.group(2) or "").strip()
        match = re.search(r":(?:\s+|$)", text)
        if match is None or text[0] in "?[{&*!":
            raise YamlError(entry.number, "a line is a key and a value, or a list item")
        key = text[: match.start()].strip()
        if not key:
            raise YamlError(entry.number, "a key is missing")
        return key, text[match.end():].strip()

    def block_scalar(self, entry: _Line, indent: int, indicator: str) -> str:
        collected: list[str] = []
        block_indent: int | None = None
        while self.pos < len(self.raw):
            line = self.raw[self.pos]
            if line.strip() == "":
                collected.append("")
            else:
                lead = len(line) - len(line.lstrip(" "))
                if lead <= indent:
                    break
                block_indent = lead if block_indent is None else min(block_indent, lead)
                collected.append(line)
            self.pos += 1
        while collected and collected[-1] == "":
            collected.pop()
            self.pos -= 1  # trailing blank lines belong to what follows
        if block_indent is None:
            raise YamlError(entry.number, "a block scalar needs indented lines")
        lines = [line[block_indent:] if line else "" for line in collected]
        if indicator[0] == ">":
            text = ""
            for line in lines:
                text += "\n" if line == "" else (" " if text and not text.endswith("\n") else "") + line
        else:
            text = "\n".join(lines)
        return text if indicator.endswith("-") else text + "\n"

    # --- scalars --------------------------------------------------------------------------------------------------

    def scalar(self, text: str, number: int) -> object:
        text = text.strip()
        if text[0] in "&*!":
            raise YamlError(number, "anchors, aliases and tags are not supported")
        if text[0] == "{":
            if text == "{}":
                return {}
            raise YamlError(number, "flow mappings are not supported")
        if text[0] == "[":
            return self.flow_list(text, number)
        if text[0] in "'\"":
            value, rest = self.quoted(text, number)
            if rest.strip():
                raise YamlError(number, "text after a quoted string")
            return value
        return self.plain(text)

    @staticmethod
    def plain(text: str) -> object:
        if text in ("null", "~", "Null"):
            return None
        if text in ("true", "True"):
            return True
        if text in ("false", "False"):
            return False
        if _INT.fullmatch(text):
            return int(text)
        if _FLOAT.fullmatch(text):
            return float(text)
        return text

    @staticmethod
    def quoted(text: str, number: int) -> tuple[str, str]:
        quote, position, out = text[0], 1, []
        while position < len(text):
            char = text[position]
            if char == "\\" and quote == '"':
                escaped = _ESCAPES.get(text[position + 1] if position + 1 < len(text) else "")
                if escaped is None:
                    raise YamlError(number, "unknown escape in a quoted string")
                out.append(escaped)
                position += 2
            elif char == quote:
                if quote == "'" and text[position + 1 : position + 2] == "'":
                    out.append("'")
                    position += 2
                else:
                    return "".join(out), text[position + 1 :]
            else:
                out.append(char)
                position += 1
        raise YamlError(number, "a quoted string is not closed")

    def flow_list(self, text: str, number: int) -> list[object]:
        if not text.endswith("]"):
            raise YamlError(number, "a flow list is not closed")
        body, items = text[1:-1].strip(), []
        while body:
            if body[0] == "[":
                raise YamlError(number, "nested flow lists are not supported")
            if body[0] in "'\"":
                value, body = self.quoted(body, number)
                body = body.strip()
                if body and body[0] != ",":
                    raise YamlError(number, "text after a quoted string")
                items.append(value)
                body = body[1:].strip()
            else:
                head, _, body = body.partition(",")
                head = head.strip()
                if head and head[0] in "&*!":
                    raise YamlError(number, "anchors, aliases and tags are not supported")
                if head and head[0] == "{":
                    raise YamlError(number, "flow mappings are not supported")
                items.append(self.plain(head))
                body = body.strip()
        return items


def load(text: str) -> object:
    """The value of a document, or None for an empty one; raises `YamlError` for anything outside the subset."""
    parser = _Parser(text)
    try:
        value = parser.block(-1)
        leftover = parser.peek()
    except RecursionError:
        raise YamlError(1, "the document is nested too deeply") from None
    if leftover is not None:
        raise YamlError(leftover.number, "unexpected indentation")
    return value
