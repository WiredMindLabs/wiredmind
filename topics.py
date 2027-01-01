"""Pick what the next shorts are about. Every topic is a bundle of sourced facts from IoT Visualized plus the camera
targets the writer may use. Nothing here is invented: facts are copied with their datasheet reference."""
import hashlib, json, os, sys
from pathlib import Path

IOTV = Path(os.environ.get("IOTV_REPO", str(Path(__file__).parent / "iotv")))
sys.path.insert(0, str(IOTV / "tools"))
import chipfacts      # the site's own header-pin -> chip GPIO resolver (direct numbers, official variant tables, aliases)
POPULAR = ["hc-sr04", "dht22", "dht11", "bme280", "mpu6050", "ws2812b", "ina219", "ds18b20", "a4988", "tm1637"]
STATE = Path(__file__).parent / "state" / "used.json"


def j(rel): return json.loads((IOTV / rel).read_text(encoding="utf-8"))


def _h(s): return int(hashlib.md5(s.encode()).hexdigest(), 16)


def comp(pid):
    p = IOTV / "components" / pid / "component.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def cams(c, pin_ids=()):
    out = [{"view": "overview"}]
    out += [{"pin": p["id"], "label": p["name"]} for p in c["pins"] if p["id"] in pin_ids]
    out += [{"part": p["id"], "label": p["name"]} for p in c.get("parts", [])]
    return out


def chip_topics():
    _, variants, boards = chipfacts.load()
    out = []
    for f in sorted((IOTV / "data" / "chips").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if "facts" not in d: continue
        chip = f.stem
        cands = [b for b, v in boards.items() if v.get("chip") == chip and comp(b)]
        for x in d["facts"]:
            if x.get("sev") not in ("warn", "danger"): continue
            key = f"chip:{chip}:{x['id']}"
            # rotate boards so the same chip doesn't always show the same board; prefer one that has the pin
            order = sorted(cands, key=lambda b: _h(key + b))
            board, pins = None, []
            for b in order:
                c = comp(b)
                gp = [] if x["gpios"] == "*" else [str(g) for g in x["gpios"]]
                spec = boards[b]; var = variants.get(spec.get("variant")) if spec.get("variant") else None
                pins = [p["id"] for p in c["pins"] if chipfacts.resolve(p, spec, d, var) in gp]
                if pins or x["gpios"] == "*": board = c; break
            if not board: continue
            src = [d["sources"][i] for i in x.get("src", [0]) if i < len(d["sources"])]
            out.append({"key": key, "format": "pin trap" if pins else "never do this", "sev": x["sev"], "part": board["id"],
                        "part_name": board["name"], "chip": d["name"],
                        "facts": [{"text": f"{x['title']}: {x['text']}", "ref": x["ref"], "source": s["label"]} for s in src[:1]] +
                                 [{"text": t, "ref": "", "source": f"{board['name']} notes"} for t in board.get("gotchas", [])
                                  if any(f"GPIO{g}" in t or f"IO{g} " in t for g in (x['gpios'] if x['gpios'] != '*' else []))][:2],
                        "specs": board.get("specs", []), "cams": cams(board, pins[:1]), "focus_pin": pins[0] if pins else None,
                        "source_line": f"{src[0]['label'].split('(')[0].strip()} · {x['ref'].split(';')[0][:48]}" if src else ""})
    return out


def gotcha_topics():
    """Popular parts first, then every sensor, module, display, output, wireless and power part that has a 3D model page."""
    out = []
    rest = sorted(p.parent.name for p in (IOTV / "components").glob("*/component.json") if p.parent.name not in POPULAR)
    rest = [pid for pid in rest if (comp(pid) or {}).get("category") in ("sensor", "module", "display", "output", "wireless", "power")]
    for pid in POPULAR + sorted(rest, key=_h):
        c = comp(pid)
        if not c: continue
        for i, g in enumerate(c.get("gotchas", [])):
            out.append({"key": f"gotcha:{pid}:{i}", "format": "never do this", "sev": "warn", "part": pid, "part_name": c["name"],
                        "facts": [{"text": g, "ref": "", "source": f"IoT Visualized notes on the {c['name']}"},
                                  {"text": c.get("summary", ""), "ref": "", "source": "part summary"}],
                        "specs": c.get("specs", []), "cams": cams(c, [p["id"] for p in c["pins"] if p["name"] in g]),
                        "focus_pin": None, "source_line": (c.get("sources") or [{}])[0].get("label", "")[:60]})
    return out


def how_topics():
    """'How does it work?': an everyday thing (sourced quote) explained with the real part's 3D model and its facts."""
    uses = json.loads((Path(__file__).parent / "data" / "uses.json").read_text(encoding="utf-8")); uses.pop("_comment", None)
    out = []
    for pid, u in uses.items():
        c = comp(pid)
        if not c: continue
        out.append({"key": f"how:{pid}", "format": "how it works", "sev": "info", "part": pid, "part_name": c["name"], "everyday": u["thing"],
                    "facts": [{"text": u["quote"], "ref": "", "source": "Wikipedia: " + u["url"].rsplit("/", 1)[1].replace("_", " ")},
                              {"text": c.get("summary", ""), "ref": "", "source": f"IoT Visualized: {c['name']}"}] +
                             [{"text": g, "ref": "", "source": f"IoT Visualized notes on the {c['name']}"} for g in c.get("gotchas", [])[:2]],
                    "specs": c.get("specs", []), "cams": cams(c, [p["id"] for p in c["pins"]][:6]), "focus_pin": None,
                    "source_line": f"{(c.get('sources') or [{}])[0].get('label', '')[:40]} · Wikipedia"})
    return out


def used():
    return set(json.loads(STATE.read_text())) if STATE.exists() else set()


def mark_used(key):
    s = used(); s.add(key); STATE.parent.mkdir(exist_ok=True); STATE.write_text(json.dumps(sorted(s), indent=0))


def next_topics(n):
    """Dangers first, then alternate pin traps and part gotchas, never two of the same chip family in a row."""
    u = used()
    chips = sorted([t for t in chip_topics() if t["key"] not in u], key=lambda t: (t["sev"] != "danger", t["format"] != "pin trap", _h(t["key"])))
    pop = {p: i for i, p in enumerate(POPULAR)}
    gots = sorted([t for t in gotcha_topics() if t["key"] not in u], key=lambda t: (pop.get(t["part"], 99), _h(t["key"])))
    hows = sorted([t for t in how_topics() if t["key"] not in u], key=lambda t: _h(t["key"]))
    out, last = [], None
    cycle = ["how", "chip", "gotcha"]           # the broad-audience format leads each night's batch
    while len(out) < n and (chips or gots or hows):
        want = cycle[len(out) % 3]
        pool = {"how": hows, "chip": chips, "gotcha": gots}[want] or chips or gots or hows
        pick = next((t for t in pool if t["key"].split(":")[1] != last), pool[0])
        pool.remove(pick); out.append(pick); last = pick["key"].split(":")[1]
    return out


if __name__ == "__main__":
    ts = chip_topics(), gotcha_topics(), how_topics()
    print("chip topics", len(ts[0]), "| gotcha topics", len(ts[1]), "| how-it-works", len(ts[2]))
    for t in next_topics(6): print(t["key"], "|", t["format"], "|", t["part"], "| pin", t["focus_pin"], "|", t["source_line"])
