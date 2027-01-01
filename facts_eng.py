"""Sourced facts for engineering subjects: the Wikipedia lead plus infobox numbers, each with its article URL.
python facts_eng.py            -> refresh data/eng_facts/<model>.json for every model in data/eng_models.json
The writer may only use these facts (same rule as the electronics shorts)."""
import json, re, sys
from pathlib import Path
import requests

HERE = Path(__file__).parent
UA = {"User-Agent": "WiredMindBot/1.0 (educational shorts)"}
KEEP = re.compile(r"height|length|diameter|width|wingspan|mass|weight|stages|thrust|payload|capacity|speed|range|power|engine|fuel|propellant|crew|"
                  r"launch|first|last|flights|success|cost|manufacturer|apogee|orbit|altitude|rotor|wheels|aperture|wavelength|focal|mirror|instrument|"
                  r"burn|impulse|dimensions|volume|landing|operator|duration|lifetime|distance|temperature", re.I)


def _convert(m):
    """{{convert|2,822,000|to|2,950,000|kg|lb}} -> '2,822,000 to 2,950,000 kg' (numbers, connectors, then the first unit)."""
    out = []
    for x in [x.strip() for x in m.group(1).split("|") if x.strip() and "=" not in x]:
        if re.fullmatch(r"[-+]?[\d,.]+", x) or x in ("to", "-", "–", "and", "or", "x", "×", "by"): out.append(x)
        else: out.append(x); break
    return " ".join(out)


def clean(t):
    t = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->", "", t, flags=re.S)
    conv = lambda m: " ".join(p.strip() for p in m.group(1).split("|")[:2] if p.strip()) if m.group(1) else ""
    for _ in range(3):
        t = re.sub(r"\{\{(?:convert|cvt)\|([^{}]*)\}\}", _convert, t, flags=re.I)
        t = re.sub(r"\{\{(?:nowrap|nobr|small)\|([^{}]*)\}\}", r"\1", t, flags=re.I)
        t = re.sub(r"\{\{(?:plainlist|ubl|unbulleted list|flatlist)\|?([^{}]*)\}\}", lambda m: "; ".join(x.strip() for x in m.group(1).split("|") if x.strip()), t, flags=re.I)
        t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", t); t = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", t)
    t = re.sub(r"'''?|<br\s*/?>|<[^>]+>", " ", t); t = re.sub(r"&nbsp;", " ", t)
    return re.sub(r"\s+", " ", t).strip(" ;,")


def infobox(raw):
    m = re.search(r"\{\{Infobox", raw, re.I)
    if not m: return []
    depth, i = 0, m.start()
    while i < len(raw):
        if raw.startswith("{{", i): depth += 1; i += 2; continue
        if raw.startswith("}}", i):
            depth -= 1; i += 2
            if depth == 0: break
            continue
        i += 1
    body, out = raw[m.start():i], []
    for line in re.split(r"\n\s*\|", body):
        if "=" not in line: continue
        k, v = line.split("=", 1); k, v = k.strip().replace("_", " "), clean(v.split("}}")[0] if "{{Infobox" in v else v)
        broken = re.search(r"(to|x|-|–|by|and)$", v) or "{" in v or "}" in v or re.fullmatch(r"[\d,.\s]+", v) and k.lower() not in ("stages", "launches", "success", "failures", "flights", "crew", "engines")
        if v and KEEP.search(k) and re.search(r"\d", v) and len(v) < 160 and not broken: out.append((k, v))
    return out


def fetch(title):
    url = f"https://en.wikipedia.org/wiki/{title}"
    raw = requests.get(f"https://en.wikipedia.org/w/index.php?title={title}&action=raw", headers=UA, timeout=60).text
    red = re.match(r"#REDIRECT\s*\[\[([^\]]+)\]\]", raw, re.I)
    if red: return fetch(red.group(1).replace(" ", "_"))
    lead = requests.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}", headers=UA, timeout=60).json().get("extract", "")
    facts = [{"text": s, "ref": "lead", "source": f"Wikipedia: {title.replace('_', ' ')}", "url": url} for s in re.split(r"(?<=[.!?])\s+", lead) if len(s) > 25]
    facts += [{"text": f"{k}: {v}", "ref": "infobox", "source": f"Wikipedia: {title.replace('_', ' ')}", "url": url} for k, v in infobox(raw)]
    return facts


if __name__ == "__main__":
    reg = json.loads((HERE / "data" / "eng_models.json").read_text(encoding="utf-8")); reg.pop("_comment", None)
    out = HERE / "data" / "eng_facts"; out.mkdir(parents=True, exist_ok=True)
    for mid, m in reg.items():
        if len(sys.argv) > 1 and mid not in sys.argv[1:]: continue
        f = fetch(m["wiki"]); (out / f"{mid}.json").write_text(json.dumps(f, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{mid}: {len(f)} facts")
        for x in f[:14]: print("   ", x["text"][:130])
