"""Write testdata/search-fixture.json, the cases both search implementations must agree on.

  python3 -I scripts/search_fixture.py

hub.py's tests check the file is current; the connector keeps a copy and runs the same cases.
Every page in testdata/sample-hub is invented. Never add words from the real hub here.
"""
import importlib.util
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location("hub", os.path.join(HERE, "hub.py"))
hub = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hub)

SAMPLE = os.path.join(HERE, "testdata", "sample-hub")
OUT = os.path.join(HERE, "testdata", "search-fixture.json")
COMMIT = "0" * 40

# Example words for each step of Porter's 1980 paper, so every suffix rule is exercised.
PORTER = """caresses ponies ties caress cats feed agreed plastered bled motoring sing conflated troubled
sized hopping tanned falling hissing fizzed failing filing happy sky relational conditional rational
valenci hesitanci digitizer conformabli radicalli differentli vileli analogousli vietnamization
predication operator feudalism decisiveness hopefulness callousness formaliti sensitiviti sensibiliti
triplicate formative formalize electriciti electrical hopeful goodness revival allowance inference
airliner gyroscopic adjustable defensible irritant replacement adjustment dependent adoption homologou
communism activate angulariti homologous effective bowdlerize probate rate cease controll roll
generalizations oscillators""".split()

EDGE = [
    "don't user's rock'n'roll",
    "e-mail sign-in co-op well-known",
    "2026 3x v2 10ms 7 42 007 1e6 3.14",
    "ø Ø ß ẞ Straße æ Æ œ ł đ þ",
    "CAPITALS MiXeD Ünïcödé naïve naïves café résumé",
    "İstanbul ıi I",
    "ΣΊΣΥΦΟΣ σοφός",
    "привет мир приветs",
    "हिन्दी भाषा",
    "日本語のテキスト 中文",
    "😀x 👍🏽ok ✓done",
    "a ab abc I go",
    "x" * 70,
    "relational" * 7,
    "ж" * 40,
    "é" * 40,
    "́abc é äb",
    "￾￿a￾b",
    "a\ud800b \udc00c",
    "a䎎ing a䎎ed",
    "tab\tnew\nline\r\nend",
    "under_score dot.ted slash/path back\\slash",
    "",
]

QUESTIONS = [
    "when do the plants need water",
    "phone alerts",
    "retry after failures",
    "mqtt broker",
    "solar charger",
    "batteries",
    "the and of",
    "zebra",
    "Searching notes",
    "constructor mqtt",
]

PATHS = {
    "projects/garden-sensors.md": True,
    "decisions/2026-01-10-use-mqtt-for-sensor-messages.md": True,
    "inbox/2026-01-13-solar-charger-idea.md": True,
    "learned/a.md": True,
    "inbox/2026-01-13-Phone_Idea.md": False,
    "projects/Garden.md": False,
    "projects/-garden.md": False,
    "projects/sub/garden.md": False,
    "projects/garden.txt": False,
    "notes/garden.md": False,
    "AGENTS.md": False,
    "INDEX.md": False,
    "../projects/garden.md": False,
}


def make():
    saved = hub.ROOT
    hub.ROOT = SAMPLE
    try:
        meta, shards, docs = hub.build_index(COMMIT, "2026-01-14T00:00:00Z")
        texts = PORTER + EDGE + [doc[1] + "\n" + doc[2] for doc in docs]
        terms = hub.tokens(texts)
        queries = []
        for question in QUESTIONS:
            hits = hub.rank(meta, lambda term: shards[hub.shard_of(term)].get(term), hub.tokens([question])[0])
            queries.append([question, [[key, path] for key, path in hits[:5]]])
    finally:
        hub.ROOT = saved
    meta["sqlite"] = "any"  # the real build stamps its version; the fixture must not depend on it
    return {
        "format": hub.INDEX_FORMAT,
        "branch": hub.INDEX_BRANCH,
        "k1": hub.K1,
        "b": hub.B,
        "paths": {path: bool(hub.PAGE_PATH.match(path)) for path in PATHS},
        "terms": [[text, found] for text, found in zip(texts, terms)],
        "index": {"docs": meta, "shards": shards},
        "queries": queries,
    }


def render(fixture):
    return json.dumps(fixture, ensure_ascii=True, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    fixture = make()
    wrong = [path for path, ok in PATHS.items() if fixture["paths"][path] != ok]
    if wrong:
        raise SystemExit(f"PAGE_PATH judges these paths differently from PATHS: {wrong}")
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write(render(fixture))
    print(f"wrote {os.path.relpath(OUT)}")
