"""Ekranın İngilizcesi eksiksiz mi? Yeni bir Türkçe metin eklenip çevirisi unutulursa burada görünür."""
import json
import re

from app import config

PAGE = (config.ROOT / "app/static/index.html").read_text(encoding="utf-8")
EN = json.loads(re.search(r'<script type="application/json" id="en">(.*?)</script>', PAGE, re.S)[1])
DEMO = (config.ROOT / "demo/demo.js").read_text(encoding="utf-8")
SLOT = r"\$\{(?:[^{}]|\{[^{}]*\})*\}"


def used_keys(js: str) -> set[str]:
    keys = {re.sub(SLOT, "{}", m) for m in re.findall(rf"\bT`((?:[^`$]|{SLOT})*)`", js)}
    keys |= set(re.findall(r'\bT\("([^"]+)"\)', js))
    for m in re.findall(r'\[((?:"[^"]+",? ?)+)\]\.map\(h => T', js):
        keys |= set(re.findall(r'"([^"]+)"', m))
    for m in re.findall(r"(?:MARK|OFFER|ACTION|ROLE|names) = (\{.*?\})[;,]", js):
        keys |= {k for k in re.findall(r'"([^"]+)"', m) if not k.startswith("var(")}
    return keys


def test_every_screen_text_has_english():
    main = PAGE[PAGE.index("<main>"):PAGE.index("</main>")]
    static = {t.strip() for t in re.findall(r">([^<>]+)<", main) if t.strip()} - {"TR", "EN"}
    js = PAGE[PAGE.index("const $ = id"):]
    assert len(static) > 30 and len(used_keys(js)) > 90
    assert sorted((static | used_keys(js)) - EN.keys()) == []


def test_every_server_message_has_english():
    found = set()
    for name in ("main", "model", "pricing", "attract", "ingest"):
        code = (config.ROOT / f"app/{name}.py").read_text(encoding="utf-8")
        found |= set(re.findall(r'(?:HTTPException\(\d+, |DataIncomplete\(|ValueError\(|super\(\).__init__\()f?"((?:[^"\\]|\\.)+)"', code))
    # Yüklemeyi durduran iletiler yalnızca komut satırında görünür, ekrana gelmez.
    screen = {re.sub(r"\{[^{}]*\}(_\{[^{}]*\})?", "{}", m) for m in found if "eski veri korunur" not in m and not m.startswith("Tarih")}
    assert len(screen) > 20 and sorted(screen - EN["server"].keys()) == []


def test_placeholders_match():
    for tr, en in [*((k, v) for k, v in EN.items() if k != "server"), *EN["server"].items()]:
        assert tr.count("{}") == en.count("{}"), tr


def test_demo_texts_have_english():
    own = json.loads(re.search(r"Object\.assign\(EN, (\{.*?\n\})\)", DEMO, re.S)[1])
    keys = used_keys(DEMO)
    assert len(keys) > 7 and sorted(keys - own.keys() - EN.keys()) == []
