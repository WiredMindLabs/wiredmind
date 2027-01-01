"""Find story-worthy facts in each subject's full Wikipedia article. One story = one Short.
Every story carries sentences quoted verbatim from the article; a story whose quotes can't be found word-for-word is dropped.
python stories.py [model ...]  ->  data/eng_stories/<model>.json"""
import json, re, sys
from pathlib import Path
import requests
import writer

HERE = Path(__file__).parent
UA = {"User-Agent": "WiredMindBot/1.0 (educational shorts)"}


def article(title):
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=60, params={
        "action": "query", "prop": "extracts", "explaintext": 1, "titles": title, "format": "json", "redirects": 1}).json()
    page = next(iter(r["query"]["pages"].values()))
    text = page.get("extract", "")
    for cut in ("\n== See also ==", "\n== References ==", "\n== Notes ==", "\n== External links =="):
        if cut in text: text = text[:text.index(cut)]
    return text


norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()      # compare words exactly, ignore punctuation and typography


PROMPT = """You find stories for 35-45 second YouTube Shorts about engineering, for a curious general audience (not experts).
From the ARTICLE below about {name}, pick up to 14 different stories. A good story is ONE surprising, concrete idea that makes
people say "wait, really?", and it must be about THE MACHINE ITSELF, because the video shows its 3D model: a clever design trick,
a strange constraint engineers had to solve, a failure and its fix, how a part actually works, an extreme number and what it meant.
NOT what it discovered or observed (no science results), NOT a list of specs, NOT "it was big and launched many times".
Each story needs enough material for 6 beats: a problem or surprise, how it works step by step, and a payoff.

For each story return:
- "hook": a question or bold statement, max 12 words, that makes someone stop scrolling (no "Did you know")
- "payoff": the answer in 1-2 plain sentences
- "quotes": 2 to 5 sentences copied EXACTLY, character for character, from the ARTICLE, that together cover the whole story
- "visual": the best visual from this list: launch, staging, exploded view, x-ray on a part, scale ruler, spinning part, in space
- "part": the physical part the story is about, if any (e.g. "external tank", "rotor blades"), else ""

Return JSON: {{"stories": [{{"hook": "...", "payoff": "...", "quotes": ["..."], "visual": "...", "part": "..."}}]}}

ARTICLE:
{text}"""


def find(mid, m):
    text = article(m["wiki"])
    r = writer.gemini(PROMPT.format(name=m["name"], text=text[:60000]), temp=0.7)
    t, keep = norm(text), []
    for s in r.get("stories", []):
        qs = [q for q in s.get("quotes", []) if len(q) > 25 and norm(q) in t]
        if len(qs) >= 2 and len(qs) == len(s.get("quotes", [])) and s.get("hook") and s.get("payoff"):
            keep.append(dict(s, quotes=qs, url=f"https://en.wikipedia.org/wiki/{m['wiki']}"))
    # the payoff must say nothing beyond its own quotes: rewrite it strictly from them
    if keep:
        fixed = writer.gemini("For each item, rewrite PAYOFF so it states only what its QUOTES say (drop anything extra, keep it plain and short). "
                              "Return JSON {\"payoffs\": [\"...\", ...]} in the same order." + chr(10) +
                              json.dumps([{"PAYOFF": k["payoff"], "QUOTES": k["quotes"]} for k in keep], ensure_ascii=False), temp=0, role="check")
        for k, p in zip(keep, fixed.get("payoffs", [])):
            if p: k["payoff"] = p
    print(f"{mid}: {len(keep)} stories kept of {len(r.get('stories', []))}")
    for s in keep: print("   -", s["hook"], "|", s["visual"])
    return keep


if __name__ == "__main__":
    reg = json.loads((HERE / "data" / "eng_models.json").read_text(encoding="utf-8")); reg.pop("_comment", None)
    out = HERE / "data" / "eng_stories"; out.mkdir(parents=True, exist_ok=True)
    for mid, m in reg.items():
        if len(sys.argv) > 1 and mid not in sys.argv[1:]: continue
        f = out / f"{mid}.json"
        old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        old = [x for x in old if len(x.get("quotes", [])) >= 2]                 # older single-quote stories are too thin
        seen = {norm(x["hook"]) for x in old} | {norm(q) for x in old for q in x["quotes"]}
        new = [x for x in find(mid, m) if norm(x["hook"]) not in seen and not any(norm(q) in seen for q in x["quotes"])]
        f.write_text(json.dumps(old + new, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"   -> {mid}: {len(old) + len(new)} stories in total")
