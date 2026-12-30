"""An agent is a settings file (ontagio-agent.json), never code. This reads one strictly; how it is written: docs/agents.md.

Nothing in it is run, looked up or sent anywhere here. Whatever is not in the format is refused, so nothing hides in a field that nobody shows."""
import json
import re
import unicodedata

FILE = "ontagio-agent.json"
MAX_FILE = 32 * 1024
ANSWER = "ontagio-1"
LEVELS = ("L1", "L2", "L3")             # one alert at a time (runner.py)
POSITIONS = ("AEPD", "LEAD")             # the open breach cases, and the whole desk (duties.py)
SIZES = ("small", "medium", "large")
# What Ontagio puts into the question. An agent calls nothing by itself, so these are all its "tools"; none of them changes anything.
TOOLS = {"alert": LEVELS, "events": LEVELS, "service": (*LEVELS, "AEPD"), "related": ("L2", "L3"), "draft": ("L2", "L3", "AEPD"), "case": ("AEPD",), "desk": ("LEAD",)}
NEEDED = dict.fromkeys(LEVELS, "alert") | {"AEPD": "case", "LEAD": "desk"}           # without this there is nothing to look at
FIELDS = {"format", "name", "creator", "version", "level", "instructions", "model", "tools", "answer"}
VERSION = re.compile(r"(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})")
LINK = re.compile(r"(?i)\b[a-z][a-z0-9+.-]{1,20}://|\bwww\.|\bdata:|\bmailto:")


class Wrong(ValueError):
    """The text says what is wrong, for the creator. It never repeats what the file said."""


def _pairs(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Wrong("a field is there twice")
    return out


def hidden(text, lines=False):
    """Characters that a reader does not see: control, format, private and unassigned ones."""
    return any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp") and not (lines and c == "\n") for c in text)


def _line(value, field, low, high, lines=False):
    if not isinstance(value, str) or not low <= len(value) <= high or value != value.strip():
        raise Wrong(f"{field}: a text of {low} to {high} characters, without spaces around it")
    if hidden(value, lines):
        raise Wrong(f"{field}: hidden or control characters are not allowed")
    if LINK.search(value):
        raise Wrong(f"{field}: links are not allowed")
    return value


def read(raw):
    """bytes of the file -> the checked settings, or Wrong."""
    if len(raw) > MAX_FILE:
        raise Wrong(f"the file is larger than {MAX_FILE // 1024} KB")
    try:
        a = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    except Wrong:
        raise
    except (ValueError, RecursionError):
        raise Wrong("the file is not valid JSON in UTF-8") from None
    if not isinstance(a, dict):
        raise Wrong("the file must hold one object")
    if set(a) != FIELDS:
        raise Wrong("the fields must be exactly: " + ", ".join(sorted(FIELDS)))
    if a["format"] != 1 or isinstance(a["format"], bool):
        raise Wrong("format: must be 1")
    _line(a["name"], "name", 3, 60)
    _line(a["creator"], "creator", 2, 60)
    if not isinstance(a["version"], str) or not VERSION.fullmatch(a["version"]):
        raise Wrong("version: three numbers, for example 1.0.0")
    if a["level"] not in (*LEVELS, *POSITIONS):
        raise Wrong("level: L1, L2, L3, AEPD or LEAD")
    _line(a["instructions"], "instructions", 40, 8000, lines=True)
    if "job>" in a["instructions"].lower().replace(" ", ""):           # Ontagio puts them between <job> and </job>
        raise Wrong("instructions: must not contain the mark job>")
    m = a["model"]
    if not isinstance(m, dict) or set(m) != {"size", "context"} or m["size"] not in SIZES or isinstance(m["context"], bool) or not isinstance(m["context"], int) or not 4000 <= m["context"] <= 200_000:
        raise Wrong("model: exactly size (small, medium or large) and context (a whole number from 4000 to 200000)")
    t = a["tools"]
    if not isinstance(t, list) or not all(isinstance(x, str) for x in t) or len(set(t)) != len(t) or NEEDED[a["level"]] not in t:
        raise Wrong(f"tools: a list with {NEEDED[a['level']]} in it, each only once")
    for x in t:
        if x not in TOOLS:
            raise Wrong("tools: only " + ", ".join(TOOLS))
        if a["level"] not in TOOLS[x]:
            raise Wrong(f"tools: {x} is not for {a['level']}")
    if a["answer"] != ANSWER:
        raise Wrong(f"answer: must be {ANSWER}")
    return a
