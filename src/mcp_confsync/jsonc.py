"""Read Zed's JSON with comments and update only the top-level MCP object."""

import json
import re

# Consume strings whole so comment markers and commas inside them are literal.
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\n]*|/\*.*?\*/|\S', re.DOTALL)


def mask_jsonc(text: str) -> str:
    """Mask comments and trailing commas without shifting JSON offsets."""
    chars = list(text)
    previous = ""
    comma = None
    for match in _TOKEN.finditer(text):
        token = match.group()
        if token.startswith(("//", "/*")):
            chars[match.start():match.end()] = re.sub(r"[^\n]", " ", token)
            continue
        if token in ("}", "]") and comma is not None:
            chars[comma] = " "
        # Never turn invalid empty containers like {,} or [,] into valid ones.
        comma = None
        if token == "," and previous not in ("{", "[", ",", ":"):
            comma = match.start()
        previous = token
    return "".join(chars)


def replace_object(text: str, masked: str, key: str, value: dict) -> str:
    """Replace or insert a top-level object in an already validated document."""
    rendered = json.dumps(value, indent=2, ensure_ascii=False).replace("\n", "\n  ")
    decoder = json.JSONDecoder()
    opening = masked.index("{") + 1
    pos = opening
    span = None
    # Decode whole values to skip nested settings with the same key. Like
    # json.loads, use the last occurrence of a repeated top-level key.
    while True:
        while masked[pos] in " \t\r\n,":
            pos += 1
        if masked[pos] == "}":
            break
        name, pos = decoder.raw_decode(masked, pos)
        while masked[pos] in " \t\r\n:":
            pos += 1
        start = pos
        _, pos = decoder.raw_decode(masked, pos)
        if name == key:
            span = start, pos
    if span:
        start, end = span
        return text[:start] + rendered + text[end:]
    suffix = "," if masked[opening:pos].strip() else "\n"
    field = f"\n  {json.dumps(key)}: {rendered}{suffix}"
    return text[:opening] + field + text[opening:]
