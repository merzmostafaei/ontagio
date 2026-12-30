"""The export of a panel: the person's own panel and company, what they see on the screen and nothing secret, personal data hidden
when asked, no formula in a CSV, cut rows said, every export written down, limited."""
import base64
import csv
import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from test_server import H, PW, env, ev, new_agent, send, state          # noqa: F401

from ontagio import desk, export
from ontagio.__main__ import add_user

ALL = [w for w in desk.WIDGETS]


async def panel(c, ids=ALL, note="llamar a one, ana@acme.es, 198.51.100.200"):
    d = await (await c.post("/api/desk", json={"action": "start"}, headers=H)).json()
    p = d["panels"][0]
    w = [{"id": k, "x": 0, "y": 0, "w": .3, "h": .3, "z": 1} | ({"text": note} if k == "note" else {}) for k in ids]
    assert (await c.post("/api/desk", json={"action": "layout", "id": p["id"], "w": w, "ic": []}, headers=H)).status == 200
    return p["id"]


async def take(c, n, format="pdf", range="24h", lang="es", hide=False):
    r = await c.post("/api/export", json={"panel": n, "range": range, "format": format, "lang": lang, "hide": hide}, headers=H)
    return r.status, await r.json()


async def files(c, n, **kw):
    status, d = await take(c, n, format="zip", **kw)
    assert status == 200, d
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(d["zip"])))
    return {name: z.read(name).decode("utf-8-sig") for name in z.namelist()}


def lines(text):
    return list(csv.reader(io.StringIO(text)))


@pytest.fixture
async def world(env, db):            # noqa: F811
    con, client = env
    a, b = await client("a@one.test"), await client("b@two.test")
    one, two = await new_agent(a, "web-uno"), await new_agent(b, "secreto-dos")
    await send(a, one["token"], [ev(i, ip="203.0.113.9", reason="=cmd|x /home/pepito/.ssh") for i in range(10)])
    await send(b, two["token"], [ev(i, ip="198.51.100.77") for i in range(10)])
    return con, client, a, b


async def test_every_widget_in_three_formats_and_two_languages(world):
    con, client, a, b = world
    n = await panel(a)
    status, d = await take(a, n)
    assert status == 200
    report = d["report"]
    assert {s["id"] for s in report["sections"]} == set(desk.WIDGETS) and report["org"] and report["from"] < report["to"] and report["kept"] == 30
    for s in report["sections"]:
        assert all(len(line) == len(s["columns"]) == len(s["explain"]) for line in s["rows"]) and s["scope"] in ("range", "now")
    z = await files(a, n)
    assert len(z) == len(report["sections"]) + 1 and "LEEME.txt" in z and "Periodo" in z["LEEME.txt"] and "Tickets" in z["LEEME.txt"]
    tickets = lines(z[next(k for k in z if k.endswith("-tk.csv"))])
    assert tickets[0][:3] == ["número", "alerta", "gravedad"] and tickets[1][1] == "Fuerza bruta SSH" and tickets[1][5] == "203.0.113.9"
    (status, en), zen = await take(a, n, lang="en"), await files(a, n, lang="en")
    assert status == 200 and "README.txt" in zen and "Time range" in zen["README.txt"]
    assert [s["title"] for s in en["report"]["sections"]] != [s["title"] for s in report["sections"]]
    assert lines(zen[next(k for k in zen if k.endswith("-tk.csv"))])[1][1] == "SSH brute force"
    assert (await take(a, n, format="png"))[0] == 200


async def test_the_time_range(world):
    con, client, a, b = world
    n = await panel(a, ["logs", "stats", "analytics"])
    con.execute("UPDATE events SET ts=now()-interval '3 days' WHERE org_id=1")
    for span, count in (("24h", 0), ("7d", 10), ("30d", 10)):
        s = (await take(a, n, range=span))[1]["report"]["sections"]
        assert len(s[0]["rows"]) == count and s[1]["rows"][1][1] == count, span


async def test_cut_rows_are_said(world, monkeypatch):
    con, client, a, b = world
    n = await panel(a, ["logs"])
    monkeypatch.setattr(export, "ROWS", 4)
    (s,) = (await take(a, n))[1]["report"]["sections"]
    assert s["cut"] and len(s["rows"]) == 4 and s["total"] == 10
    z = await files(a, n)
    assert "CORTADO: 4 filas de 10" in z["LEEME.txt"] and len(lines(z["01-logs.csv"])) == 5


async def test_a_large_panel(world):
    con, client, a, b = world
    n = await panel(a)
    con.execute("INSERT INTO events(org_id,agent_id,uid,ts,kind,service,src_ip,suspicious,data) "
                "SELECT org_id,agent_id,'many-'||g,now(),kind,service,src_ip,suspicious,data FROM (SELECT * FROM events WHERE org_id=1 LIMIT 1) e, generate_series(1,6000) g")
    s = {x["id"]: x for x in (await take(a, n))[1]["report"]["sections"]}
    assert len(s["logs"]["rows"]) == export.ROWS and s["logs"]["total"] == 6010 and s["logs"]["cut"]
    assert len(lines((await files(a, n))[next(k for k in (await files(a, n)) if k.endswith("-logs.csv"))])) == export.ROWS + 1


async def test_personal_data_is_hidden_in_all_formats(world):
    con, client, a, b = world
    con.execute("UPDATE users SET name='Marta López' WHERE email='a@one.test'")
    n = await panel(a, note="llamar a Marta, marta@acme.es, 198.51.100.200")
    secret = re.compile(r"203\.0\.113\.9|198\.51\.100\.200|a@one\.test|marta|lópez|pepito", re.I)
    shown = json.dumps((await take(a, n))[1], ensure_ascii=False)
    assert secret.search(shown) and "pepito" in shown
    status, d = await take(a, n, hide=True)
    text = json.dumps(d, ensure_ascii=False)
    assert status == 200 and not secret.search(text), secret.search(text)
    assert "IP-1" in text and "(oculto)" in text
    z = await files(a, n, hide=True)
    assert not secret.search("".join(z.values())) and "ocultos" in z["LEEME.txt"]


@pytest.mark.parametrize("before,after", [
    ("from 10.1.2.3:22 ok", "from IP-1:22 ok"), ("2001:db8::1.", "IP-1."), ("::1", "IP-1"), ("::ffff:10.0.0.1", "IP-1"), ("10.0.0.0/24", "IP-1/24"),
    ("at 12:30:45 port 8080", "at 12:30:45 port 8080"), ("version 1.2.3.4.5", "version 1.2.3.4.5"), ("2026-12-26 10:00:00Z", "2026-12-26 10:00:00Z"),
    ("root@server", "EMAIL-1"), ("Ana <ana@x.es>", "USER-1 <EMAIL-1>"), ("banana", "banana"), ("/home/juan/x and C:\\Users\\Eva\\y", "/home/USER-1/x and C:\\Users\\USER-2\\y"),
])
def test_the_hider(before, after):
    assert export.Hider("en", ["Ana"])(before) == after


def test_a_server_name_stays_whole():
    h = export.Hider("en", ["Demo"], ["web-demo"])
    assert h("demo saw it on web-demo") == "USER-1 saw it on web-demo"
    assert export.Hider("en", ["marta"], ["Marta"])("Marta") == "USER-1"          # a server called exactly like a person is hidden


@pytest.mark.parametrize("value", ["=1+1", "+34 600", "-2", "@SUM(A1)", "\t=x", "\r=x", "  =x", "\n=x", "＝1+1"])
def test_no_formula_reaches_a_spreadsheet(value):
    assert export.as_csv(["a"], [[value]]).decode("utf-8-sig").split("\r\n", 1)[1].startswith('"\'')
    assert export.cell(-2) == -2 and export.cell("normal") == "normal"


@pytest.mark.parametrize("before,after", [("a;=1", "a;'=1"), ('a; "+2', "a; \"'+2"), ("a\t@x", "a\t'@x"), ("a\n-1", "a\n'-1"), ("a, =1 b-c x=y", "a, =1 b-c x=y"), (";=1;=2", ";'=1;'=2")])
def test_no_formula_after_a_cut(before, after):
    assert export.cell(before) == after


async def test_the_notices(world):
    con, client, a, b = world
    n = await panel(a, ["tk"])
    for lang, name, said in (("es", "AVISO.txt", "puede que queden nombres en texto libre"), ("en", "NOTICE.txt", "some names in free text may remain")):
        report = (await take(a, n, hide=True, lang=lang))[1]["report"]
        z = await files(a, n, hide=True, lang=lang)
        assert said in report["notice"] and said in z[name] and said in z["LEEME.txt" if lang == "es" else "README.txt"]
    z = await files(a, n)
    assert (await take(a, n))[1]["report"]["notice"] == "" and "AVISO.txt" not in z and "texto libre" not in z["LEEME.txt"]
    for span, said in (("30d", False), ("90d", True)):
        report = (await take(a, n, range=span))[1]["report"]
        readme = (await files(a, n, range=span))["LEEME.txt"]
        assert ("solo 30 días" in report["short"]) is said and ("solo 30 días" in readme) is said
    assert (await state(a))["export"] == {"kept": 30}


async def test_only_the_own_panel_and_company(world, db):
    con, client, a, b = world
    n = await panel(a)
    m = await panel(b)
    assert (await take(b, n))[0] == 404 and (await take(a, m))[0] == 404
    text = json.dumps((await take(a, n))[1])
    assert "secreto" not in text and "198.51.100.77" not in text and "b@two.test" not in text
    await add_user(db, "one", "lisa@one.test", "lisa", PW, "analyst")
    c = await client("lisa@one.test")
    assert (await take(c, n))[0] == 404                             # a colleague's panel
    mine = await panel(c)
    ids = {s["id"] for s in (await take(c, mine))[1]["report"]["sections"]}
    assert "ai" not in ids and "tk" in ids
    await add_user(db, "one", "vera@one.test", "vera", PW, "viewer")
    v = await client("vera@one.test")
    assert (await take(v, await panel(v)))[0] == 200                # a viewer takes away what they can see
    out = await client()
    assert (await take(out, n))[0] == 401


async def test_nothing_secret(world):
    con, client, a, b = world
    token = (await new_agent(a, "otro"))["token"]
    con.execute("INSERT INTO model_connections(org_id,name,kind,url,model,month_tokens,consent_by,consent_to) VALUES(1,'modelo','openai','https://secret-url.test','m',9,1,'secret-url.test')")
    text = json.dumps((await take(a, await panel(a)))[1])
    assert "modelo" in text and token not in text and "secret-url" not in text and "scrypt" not in text


async def test_written_down_and_limited(world, monkeypatch):
    con, client, a, b = world
    n = await panel(a, ["tk"])
    for bad in ({"range": "1y"}, {"format": "html"}, {"lang": "fr"}, {"hide": 1}, {"panel": "1"}, {"panel": True}, {"panel": 2**70}):
        body = {"panel": n, "range": "24h", "format": "pdf", "lang": "es", "hide": False} | bad
        assert (await a.post("/api/export", json=body, headers=H)).status == 400, bad
    assert not con.execute("SELECT 1 FROM audit WHERE action='panel.export'").fetchone()
    monkeypatch.setattr(export, "EXPORTS", 3)
    assert [(await take(a, n, hide=True))[0] for _ in range(4)] == [200, 200, 200, 429]
    found = con.execute("SELECT org_id,user_id,target,details FROM audit WHERE action='panel.export' ORDER BY id").fetchall()
    assert len(found) == 3 and found[0][2] == f"panel:{n}" and found[0][3] == {"format": "pdf", "range": "24h", "hidden": True, "rows": 1}
    monkeypatch.setattr(export, "SIZE", 10)
    assert (await take(b, await panel(b)))[1] == {"error": "export_too_big"}


def test_the_rules_have_the_names_of_the_page():
    text = (Path(__file__).resolve().parents[2] / "web" / "words.js").read_text()
    block = text.split("export const RULE = {", 1)[1].split("\n};", 1)[0]
    page = {k: (es.replace("\\'", "'"), en.replace("\\'", "'")) for k, es, en in re.findall(r"(\w+): \['((?:[^'\\]|\\.)*)', '((?:[^'\\]|\\.)*)'\]", block)}
    assert page == export.NAMES
