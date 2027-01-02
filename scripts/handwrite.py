"""Scripts written outside the pipeline (by a person or any model), with the same rules and checks as writer.py.

  python scripts/handwrite.py packets N     the next N topics -> scripts/packets/<name>.md (the full writer prompt: rules + sourced facts)
  python scripts/handwrite.py check FILE    checks a script (JSON) against its topic; if it passes, finishes it into scripts/ready/
The nightly run renders everything in scripts/ready/ whose topic hasn't been used yet (job key "file:<path>")."""
import json, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import topics, writer

def all_topics(): return {t["key"]: t for t in topics.chip_topics() + topics.gotcha_topics() + topics.how_topics() + topics.eng_topics()}
def safe(key): return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")

def packets(n):
    taken = {json.loads(f.read_text(encoding="utf-8")).get("topic") for f in (HERE / "ready").glob("*.json")}
    out = []
    for t in topics.next_topics(n + len(taken)):
        if t["key"] in taken or len(out) >= n: continue
        p = writer.prompt_eng(t) if t.get("format") == "engineering" else writer.prompt(t)
        f = HERE / "packets" / f"{safe(t['key'])}.md"
        f.write_text(f"TOPIC: {t['key']}\n\n{p}\n", encoding="utf-8"); out.append(str(f.relative_to(ROOT)))
    print("\n".join(out))

def check(path):
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    key = spec.get("topic") or Path(path).read_text(encoding="utf-8")
    t = all_topics().get(spec.get("topic"))
    if not t: raise SystemExit(f"unknown topic {spec.get('topic')!r}: put the TOPIC line from the packet in a \"topic\" field")
    eng = t.get("format") == "engineering"
    errs = writer.mechanical_eng(spec, t) if eng else writer.mechanical(spec, t)
    if errs: print("FAIL: " + "; ".join(errs)); return False
    for b in spec["beats"]:
        if b.get("head"): b["head"] = re.sub(r"\*{1,2}([^*]+)\*{1,2}", lambda m: "<em>" + m.group(1) + "</em>", b["head"])
        if eng: continue
        b["cam"] = {k: v for k, v in (b.get("cam") or {}).items() if k != "label"}
        if b.get("end"): b["cam"] = {"view": "overview", "az": 40}
        for f in ("head", "cards"):
            if not b.get(f): b.pop(f, None)
    spec.update({"format": t["format"], "part": t["part"], "topic": t["key"], "source": t["source_line"],
                 "facts": t["facts"][:6], "voice": "af_heart", "speed": 1.15})
    if eng: spec.update({"kind": "eng", "model": t["model"], "aspect": "9:16"})
    dst = HERE / "ready" / f"{safe(t['key'])}.json"
    dst.write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    print("PASS ->", dst.relative_to(ROOT)); return True

if __name__ == "__main__":
    {"packets": lambda: packets(int(sys.argv[2])), "check": lambda: check(sys.argv[2])}[sys.argv[1]]()
