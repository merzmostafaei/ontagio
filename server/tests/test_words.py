"""The pages speak English only (web/lang.js), and every text is written as L('español', 'english'). A call that lacks one of the two fails here."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"


def arguments(code, start):
    """The arguments of the call whose "(" is just before `start`, split at the commas of its own level."""
    depth, quote, out, at, i = [], "", [], start, start
    while i < len(code):
        c = code[i]
        if quote:
            if c == "\\":
                i += 1
            elif quote == "`" and code.startswith("${", i):
                depth.append("`")
                quote, i = "", i + 1
            elif c == quote:
                quote = ""
        elif c in "'\"`":
            quote = c
        elif c in "([{":
            depth.append(c)
        elif c in ")]}":
            if not depth:
                return out + [code[at:i].strip()]
            if depth.pop() == "`":
                quote = "`"
        elif c == "," and not depth:
            out.append(code[at:i].strip())
            at = i + 1
        i += 1
    raise AssertionError("a call that does not end")


def calls(code):
    import re
    for m in re.finditer(r"(?<![\w.$])L\(", code):
        yield code[:m.start()].count("\n") + 1, arguments(code, m.end())


def test_the_reader_sees_a_missing_language():
    assert [a for _, a in calls("L('uno', 'one') + L(...x.name) + L(`a ${L('b', 'c')}, d`, 'e')")] == [["'uno'", "'one'"], ["...x.name"], ["`a ${L('b', 'c')}, d`", "'e'"], ["'b'", "'c'"]]
    assert [len(a) for _, a in calls("L('solo')")] == [1]


def test_every_text_has_both_languages():
    files = [WEB / "app.js", WEB / "link.js", *sorted(WEB.glob("parts/*.js")), *sorted(WEB.glob("os/*.js"))]
    seen, wrong = 0, []
    for f in files:
        for line, args in calls(f.read_text(encoding="utf-8")):
            seen += 1
            spread = len(args) == 1 and args[0].startswith("...")
            if not spread and (len(args) != 2 or any(a in ("", "''", '""', "``") for a in args)):
                wrong.append(f"{f.relative_to(WEB)}:{line} {args}")
    assert seen > 500 and not wrong, wrong


def test_english_only():
    assert "export const lang = 'en';" in (WEB / "lang.js").read_text(encoding="utf-8")
    pages = [*WEB.glob("*.html"), *WEB.glob("*.js"), *WEB.glob("parts/*.js"), *WEB.glob("os/*.js"), *(WEB.parent / "web-staff").iterdir()]
    for f in pages:
        text = f.read_text(encoding="utf-8")
        assert 'lang="es"' not in text and "data-l=" not in text and "ontagio-lang" not in text, f.name
