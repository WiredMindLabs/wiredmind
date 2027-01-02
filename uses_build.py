"""Grow data/uses.json (everyday hooks for 'how it works' shorts) from Wikipedia.

1. Gemini names the general Wikipedia article for each part's type (e.g. a US1881 -> "Hall effect sensor").
2. The article's plain text is fetched; Gemini picks sentences that name an everyday thing people know.
3. A sentence is kept only if it appears word for word in the article, and the short hook label ("thing")
   only uses words from that sentence. One distinct quote per part; existing entries are never changed.

Usage: python uses_build.py [max_parts]      (network only, light on CPU; progress is cached in data/uses_cache.json)
"""
import json, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
import writer

HERE = Path(__file__).parent
USES, CACHE = HERE / "data" / "uses.json", HERE / "data" / "uses_cache.json"
COMP = HERE / "iotv" / "components"
CATS = ("sensor", "module", "output", "display", "wireless", "power")
STOP = set("a an the of in on at to for and or with that which is are be can by from as its it their this these into used use uses such".split())
NL = chr(10)
UA = {"User-Agent": "wiredmind-uses-builder/1.0 (open-source educational shorts)"}


def words(s): return re.findall(r"[a-z0-9]+", s.lower())


def wiki_text(title):
    for i in range(5):
        try: return _wiki(title)
        except urllib.error.HTTPError as e:
            if e.code != 429: raise
            time.sleep(20 * (i + 1))
    raise RuntimeError("wikipedia keeps rate-limiting")


def _wiki(title):
    time.sleep(2)
    q = urllib.parse.urlencode({"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1, "titles": title, "format": "json"})
    r = json.load(urllib.request.urlopen(urllib.request.Request(f"https://en.wikipedia.org/w/api.php?{q}", headers=UA), timeout=60))
    page = next(iter(r["query"]["pages"].values()))
    return page.get("title"), page.get("extract") or ""


def verbatim(quote, text):
    flat = lambda s: " ".join(s.split())
    return flat(quote) in flat(text)


def thing_ok(thing, quote):
    tw = [w for w in words(thing) if w not in STOP]
    qw = set(words(quote)); qs = {w.rstrip("s") for w in qw}
    return tw and sum(w in qw or w.rstrip("s") in qs for w in tw) / len(tw) >= 0.75


def main(limit=400):
    uses = json.loads(USES.read_text(encoding="utf-8"))
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {"article": {}, "quotes": {}}
    parts = []
    for f in sorted(COMP.glob("*/component.json")):
        c = json.loads(f.read_text(encoding="utf-8"))
        if c.get("category") in CATS and c["id"] not in uses and (f.parent / "build.py").exists():
            parts.append(c)
    parts = parts[:limit]

    # 1. article per part type (batched)
    todo = [c for c in parts if c["id"] not in cache["article"]]
    for i in range(0, len(todo), 40):
        batch = todo[i:i + 40]
        lines = "\n".join(f'{c["id"]}: {c["name"]} ({c.get("category")}): {c.get("summary", "")[:140]}' for c in batch)
        out = writer.gemini(
            "For each electronic part below, give the title of the English Wikipedia article about its GENERAL TYPE of device "
            "(e.g. 'Hall effect sensor', 'Passive infrared sensor', 'Servomotor', 'Liquid-crystal display', 'Thermistor'), "
            "an article that exists and that a general audience would find interesting. Use null if there is no good one.\n"
            'Return JSON {"<id>": "<article title or null>", ...}.\n\n' + lines, temp=0.2, role="check")
        for c in batch: cache["article"][c["id"]] = out.get(c["id"])
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        print(f"articles: {min(i + 40, len(todo))}/{len(todo)}")

    # 2. everyday quotes per article
    arts = sorted({a for c in parts if (a := cache["article"].get(c["id"]))})
    for a in arts:
        if a in cache["quotes"]: continue
        try:
            title, text = wiki_text(a)
        except Exception as e:
            print("wiki fail", a, e); continue
        good = []
        if len(text) > 800:
            out = writer.gemini(
                "From this Wikipedia article, copy up to 4 sentences EXACTLY as written (character for character) that each name an everyday "
                "thing ordinary people know and use, where this kind of device is found (e.g. 'Photoresistors can be placed in streetlights to "
                "control when the light is on.'). Skip sentences about history, theory or industry-only uses. For each, give 'thing': a hook "
                "label of 3 to 8 words made ONLY of words from that sentence (e.g. 'street lights that switch on').\n"
                'Return JSON {"items": [{"quote": "...", "thing": "..."}]}. Return {"items": []} if none fit.\n\n'
                f"ARTICLE: {title}\n{text[:14000]}", temp=0.2, role="check")
            for it in out.get("items", []) or []:
                q, t = (it.get("quote") or "").strip(), (it.get("thing") or "").strip()
                if 30 < len(q) < 320 and verbatim(q, text) and thing_ok(t, q): good.append({"quote": q, "thing": t})
        cache["quotes"][a] = {"title": title, "items": good}
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        print(f"{a}: {len(good)} quotes")

    # 3a. score each quote once: does an ordinary viewer know and care about the everyday thing? (cheap model, 30 per call)
    cache.setdefault("everyday", {})
    allq = [(a, it) for a, qd in cache["quotes"].items() for it in qd.get("items", []) if it["quote"] not in cache["everyday"]]
    for i in range(0, len(allq), 30):
        batch = allq[i:i + 30]
        lines = NL.join(f'{j}. HOOK: {it["thing"]} | QUOTE: {it["quote"]}' for j, (a, it) in enumerate(batch))
        out = writer.gemini("Score each HOOK 0-10: how well an ordinary non-engineer viewer knows and cares about that everyday thing "
                            "(phones, cars, TV remotes, street lights, games consoles = 9-10; industrial systems, protocols, lab equipment, "
                            "history = 0-3). Return JSON {\"0\": n, ...}." + NL + NL + lines, temp=0.1, role="check")
        for j, (a, it) in enumerate(batch): cache["everyday"][it["quote"]] = int(out.get(str(j)) or 0)
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        print(f"everyday {min(i + 30, len(allq))}/{len(allq)}")

    # 3b. strict truth check only for the pairs we would actually use: the best quotes, at most 2 parts per article
    cache.setdefault("judged", {})
    by_art = {}
    for c in parts:
        a = cache["article"].get(c["id"])
        if a: by_art.setdefault(a, []).append(c)
    pairs = []
    for a, cs in by_art.items():
        good = sorted([it for it in cache["quotes"].get(a, {}).get("items", []) if cache["everyday"].get(it["quote"], 0) >= 7],
                      key=lambda it: -cache["everyday"][it["quote"]])
        for c, it in zip(cs[:2], good):
            k = f'{c["id"]}|{it["quote"][:80]}'
            if k not in cache["judged"]: pairs.append((k, c, it))
    for i in range(0, len(pairs), 25):
        batch = pairs[i:i + 25]
        lines = NL.join(f'{j}. PART: {c["name"]}: {c.get("summary", "")[:160]}{NL}   QUOTE: {it["quote"]}' for j, (k, c, it) in enumerate(batch))
        out = writer.gemini(
            "A short video will say: 'this kind of part does the job in the QUOTE'. For each item, answer true only if the QUOTE is about "
            "the same kind of device as the PART, so the claim is TRUE for this part (an accelerometer quote for an accelerometer: true; an "
            "inductive-charger quote for a wired charger chip: false; a dithering quote for an ADC chip: false). "
            "Return JSON {\"0\": true|false, ...}." + NL + NL + lines, temp=0.1, role="judge")
        for j, (k, c, it) in enumerate(batch): cache["judged"][k] = out.get(str(j)) is True
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        print(f"judged {min(i + 25, len(pairs))}/{len(pairs)}")

    # 4. one distinct quote per part, at most 2 parts per article so the channel doesn't repeat itself
    taken = {(u.get("quote")) for k, u in uses.items() if k != "_comment"}
    per_art, added = {}, 0
    for c in parts:
        a = cache["article"].get(c["id"]); qd = cache["quotes"].get(a or "", {})
        if per_art.get(a, 0) >= 2: continue
        it = next((x for x in qd.get("items", []) if x["quote"] not in taken and cache["judged"].get(f'{c["id"]}|{x["quote"][:80]}')), None)
        if not it: continue
        taken.add(it["quote"]); added += 1; per_art[a] = per_art.get(a, 0) + 1
        uses[c["id"]] = {"thing": it["thing"], "quote": it["quote"],
                         "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(qd["title"].replace(" ", "_"))}
    USES.write_text(json.dumps(uses, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"added {added}; uses.json now has {len(uses) - 1} parts")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 400)
