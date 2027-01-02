"""Turn a topic (sourced facts) into a short spec. Gemini writes; two checks decide whether it's usable:
1) mechanical: structure, word budget, camera targets that exist, every number on screen present in the facts;
2) a second Gemini pass that lists every claim and marks it supported or not by the facts. Any unsupported claim rejects the script."""
import json, os, re, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
# Free-tier models by job. Writing gets the strongest models; checking and judging use the Lite ones so writing keeps its daily quota.
# Each list is tried in order; a rate-limited model (HTTP 429) passes the job to the next.
ROLES = {"write": os.environ.get("GEMINI_WRITE", "gemini-3.5-flash,gemini-flash-latest,gemini-3-flash-preview,gemini-3.5-flash-lite").split(","),
         "judge": os.environ.get("GEMINI_JUDGE", "gemini-3-flash-preview,gemini-flash-latest,gemini-3.5-flash").split(","),   # a different strong model grades the writer
         "check": os.environ.get("GEMINI_CHECK", "gemini-3.1-flash-lite,gemini-3.5-flash-lite,gemini-3-flash-preview,gemini-flash-latest").split(",")}
MODELS = ROLES["write"]


def key():
    k = os.environ.get("GEMINI_API_KEY")
    if not k:
        for line in (HERE / "gemini.env").read_text(encoding="utf-8").splitlines():
            if line.startswith("GEMINI_API_KEY="): k = line.split("=", 1)[1].strip()
    return k


def gemini(prompt, temp=0.9, role="write"):
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temp, "responseMimeType": "application/json"}}
    last = ""
    for model in ROLES[role]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key()}"
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
                r = json.load(urllib.request.urlopen(req, timeout=300))
                txt = "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought"))
                out = json.loads(txt)
                if isinstance(out, list): out = next((x for x in out if isinstance(x, dict)), {})    # sometimes wrapped in a list
                return out
            except urllib.error.HTTPError as e:            # before URLError: HTTPError is a subclass of it
                last = f"{model} {e.code}: {e.read()[:200]}"
                if e.code == 429: break                    # quota: move to the next free model
                if e.code in (500, 503): time.sleep(15 * (attempt + 1)); continue
                if e.code == 404: break
                raise RuntimeError(f"Gemini {last}")
            except (TimeoutError, urllib.error.URLError, json.JSONDecodeError, KeyError) as e:
                last = f"{model}: {e}"; time.sleep(10); continue
    raise RuntimeError(f"Gemini unavailable on every free model: {last}")


STYLE = """You write scripts for "Wired Mind", a YouTube Shorts / Instagram Reels channel about electronics and microcontrollers.
Voice: a friendly, quick, confident maker talking to another maker. Plain words. No hype words (insane, crazy, mind-blowing), no emojis in speech.

HARD RULES
- Use ONLY the facts given below. Do not add any number, pin, voltage, part name, cause, consequence or advice that is not stated in them.
  If the facts don't say why, don't explain why. Rephrasing is fine; new information is not.
- Every line must make sense heard once, on its own. Short sentences. Never quote a source's awkward wording; say it plainly.
- 6 to 8 beats. Total spoken words (all "say" fields) between 60 and 90.
- Beat 1 is the hook: at most 12 words, a problem the viewer has had or a surprising claim from the facts. Never start with "Did you know".
- The viewer knows nothing about this board. Before naming a second chip, a header or a signal, say in a few plain words what it is
  or what it does, using only the facts (e.g. "this board has a second chip just for Wi-Fi" only if the facts say so). One idea per beat.
- The camera must show what the beat talks about: a pin beat shows that pin, a chip beat shows that chip. Never point the camera at one thing while talking about another.
- "say" is for a text-to-speech voice: write numbers as digits with units as words ("3.3 volts", "40 milliamps"), pins as "GPIO 12", "pin D8".
- "show" is the same sentence for on-screen captions, same words in the same order, but units as symbols ("3.3 V", "40 mA") and pins joined ("GPIO12").
- "head": optional headline when the topic shifts, max 4 words, wrap the key word in <em></em>. Use it on beat 1 and 2-3 other beats.
- "cards": optional, at most 2 per beat, each {"k": label max 18 chars, "v": value max 18 chars, "tone": "ok"|"bad"|""}. Only values from the facts.
- "cam": pick one object from CAMERAS (copy it exactly, without the label). Change the camera at least 3 times. If a focus pin is given, use it on the beats about that pin.
- The last beat has "end": true and is the call to action, max 16 words: first a short question that makes viewers comment
  (about their own experience with this trap/part, e.g. "Has GPIO 12 ever bitten you? Tell me below."), then ask them to follow for one every day.
  Vary the wording every time. Don't say "smash", "like and subscribe", "link in bio" or name any website.
- Also return "title" (max 60 chars, no clickbait lies, end with " #shorts"), "description" (2 short lines, no hashtags) and "hashtags" (5 to 7, no #shorts).

Return JSON: {"title":..., "description":..., "hashtags":[...], "beats":[{"say":..., "show":..., "head":..., "cards":[...], "cam":{...}, "end":false}, ...]}"""


FORMATS = {
    "pin trap": "a boot/pin trap on one specific pin",
    "never do this": "a mistake that damages or breaks things, and how to avoid it",
    "how it works": ("for a general audience, not only makers. Hook with the everyday thing viewers already know (EVERYDAY THING below) as a question, "
                     "e.g. 'How does your car know the wall is there?'. Then reveal the part on screen is how that kind of thing works, then explain "
                     "the mechanism simply, only from the facts. Never claim this exact part is inside a named product: say 'this kind of sensor'. "
                     "The TITLE is that everyday question or claim in plain words (e.g. 'How Does Your Car Know the Wall Is There?'): "
                     "no part numbers, no jargon (I2C, GPIO, gameport, MEMS), no 'explained'."),
}


def prompt(t, notes=""):
    cams = [{k: v for k, v in c.items()} for c in t["cams"]]
    return f"""{STYLE}

FORMAT: {t['format']}  ({FORMATS.get(t['format'], '')})
BOARD / PART SHOWN: {t['part_name']}{'  (chip: ' + t['chip'] + ')' if t.get('chip') else ''}
FOCUS PIN: {t.get('focus_pin') or 'none'}
EVERYDAY THING: {t.get('everyday') or 'n/a'}
FACTS:
{json.dumps(t['facts'], indent=1)}
SPECS OF THE PART (usable as facts):
{json.dumps(t.get('specs', []))}
CAMERAS:
{json.dumps(cams)}
{('REVIEWER NOTES FROM LAST ATTEMPT (fix these): ' + notes) if notes else ''}"""


NUM = re.compile(r"\d+(?:\.\d+)?")


def mechanical(spec, t):
    errs, beats = [], spec.get("beats", [])
    if not 6 <= len(beats) <= 8: errs.append(f"{len(beats)} beats")
    words = sum(len(b.get("say", "").split()) for b in beats)
    if not 55 <= words <= 95: errs.append(f"{words} spoken words")
    if beats and len(beats[0].get("say", "").split()) > 13: errs.append("hook too long")
    if beats and not beats[-1].get("end"): errs.append("last beat must be the end card")
    if t.get("format") == "how it works":
        title = spec.get("title", "").replace("#shorts", "")
        if re.search(r"[A-Za-z]*\d[A-Za-z0-9-]{2,}|\b(I2C|SPI|GPIO|UART|MEMS|PWM|explained)\b", title, re.I):
            errs.append("title must be the everyday question in plain words: no part numbers or jargon")
    if beats and beats[-1].get("end"):
        e = beats[-1].get("say", "").lower()
        if "follow" not in e or "?" not in e: errs.append("end beat needs a comment question and 'follow'")
        if len(e.split()) > 18: errs.append("end beat too long")
    allowed = [json.dumps({k: v for k, v in c.items() if k != "label"}, sort_keys=True) for c in t["cams"]]
    corpus = json.dumps(t["facts"]) + json.dumps(t.get("specs", [])) + t["part_name"] + " " + " ".join(c.get("label", "") for c in t["cams"])
    known = set(NUM.findall(corpus)) | {str(float(n)).rstrip("0").rstrip(".") for n in NUM.findall(corpus)}
    cams_used = set()
    for i, b in enumerate(beats):
        cam = {k: v for k, v in (b.get("cam") or {}).items() if k not in ("label", "az", "zoom")}
        if json.dumps(cam, sort_keys=True) not in allowed: errs.append(f"beat {i + 1}: camera {cam} not allowed")
        cams_used.add(json.dumps(cam, sort_keys=True))
        if len(b.get("show", "").split()) == 0: errs.append(f"beat {i + 1}: empty")
        for c in b.get("cards") or []:
            if len(c.get("k", "")) > 20 or len(c.get("v", "")) > 20: errs.append(f"beat {i + 1}: card too long")
        on_screen = " ".join([b.get("show", ""), re.sub("<[^>]+>", "", b.get("head") or "")] + [c.get("k", "") + " " + c.get("v", "") for c in b.get("cards") or []])
        for n in NUM.findall(on_screen):
            if n not in known and not b.get("end"): errs.append(f"beat {i + 1}: number {n} is not in the facts")
    if len(cams_used) < 2: errs.append("camera never changes")
    if len(spec.get("title", "")) > 75: errs.append("title too long")
    return errs


def verify(spec, t):
    extra = lambda b: [f"[{k}: {v}]" for a in b.get("do") or [] for k, v in a.items() if k in ("callout", "ruler_label", "ruler_note")]
    lines = "\n".join(f"{i + 1}. {b.get('show')}" + (f"  [cards: {b.get('cards')}]" if b.get("cards") else "") + (f"  [headline: {b.get('head')}]" if b.get("head") else "") + " ".join(extra(b))
                      for i, b in enumerate(spec["beats"]) if not b.get("end"))
    r = gemini(f"""You are a strict fact checker for an electronics video. Compare the SCRIPT with the FACTS.
List every factual claim in the script (including cards and headlines). A claim is supported only if the FACTS or SPECS state it or it follows
directly from them with no outside knowledge. Generic framing ("this trips people up", "here's the fix") is not a claim.
FACTS: {json.dumps(t['facts'])}
SPECS: {json.dumps(t.get('specs', []))}
PART: {t['part_name']}
SCRIPT:
{lines}
TITLE: {spec.get('title')}
Also act as a listener hearing each line once at speed: list any line that is ambiguous, garbled, or could be misheard to mean
something else (for example "the docs say nothing will work" heard as "the docs say nothing").
Return JSON: {{"claims": [{{"claim": "...", "supported": true|false, "why": "..."}}], "unclear": [{{"line": "...", "why": "..."}}]}}""", temp=0, role="check")
    return [c for c in r.get("claims", []) if not c.get("supported")] +            [{"claim": "UNCLEAR: " + u.get("line", ""), "why": u.get("why", "")} for u in r.get("unclear", [])]


JUDGE = """You are a tough YouTube Shorts editor. The script may only use its sourced facts, so never ask for claims, hype or drama
that go beyond what it already says; judge how well it tells the story with those facts. Score 1-10 on:
hook (would a stranger stop scrolling in the first 2 seconds?), story (one clear idea that builds to a payoff, not a list of facts),
clarity (a 12-year-old follows it on one listen), visuals (each beat's actions show what is being said).
Your "fix" may only use information from FACTS below (no outside facts, comparisons or analogies that add information).
Return JSON: {{"hook": n, "story": n, "clarity": n, "visuals": n, "fix": "the single most important change"}}
FACTS:
{facts}
SCRIPT:
{lines}"""


def judge(spec, t=None):
    lines = chr(10).join(f"{i + 1}. {b.get('say')}   [visual: {b.get('do') or b.get('cam')}]" for i, b in enumerate(spec["beats"]))
    facts = json.dumps([f["text"] for f in (t or {}).get("facts", [])], ensure_ascii=False)
    r = gemini(JUDGE.format(lines=lines, facts=facts), temp=0, role="judge")
    need = {"hook": 6, "story": 5, "clarity": 5, "visuals": 4}      # blocks the dull ones (2-4); perfect is the enemy of daily
    low = {k: r.get(k, 0) for k in need if r.get(k, 0) < need[k]}
    return [f"editor: {low} -> {r.get('fix', '')}"] if low else []


def write(t, tries=6):
    notes, last, eng, history = "", None, t.get("format") == "engineering", []
    for k in range(tries):
        spec = gemini(prompt_eng(t, notes) if eng else prompt(t, notes))
        errs = mechanical_eng(spec, t) if eng else mechanical(spec, t)
        if not errs:
            bad = verify(spec, t)
            errs = [f"{c['claim'] if c['claim'].startswith('UNCLEAR') else 'unsupported claim: ' + c['claim']} ({c.get('why', '')})" for c in bad]
        if not errs and eng: errs = judge(spec, t)
        print(f"  attempt {k + 1}: {'OK' if not errs else '; '.join(errs)[:300]}", flush=True)
        if not errs:
            for b in spec["beats"]:
                if b.get("head"): b["head"] = re.sub(r"\*{1,2}([^*]+)\*{1,2}", lambda m: "<em>" + m.group(1) + "</em>", b["head"])     # markdown emphasis -> gold word
                if eng: continue
                b["cam"] = {k2: v for k2, v in (b.get("cam") or {}).items() if k2 != "label"}
                if b.get("end"): b["cam"] = {"view": "overview", "az": 40}
                for f in ("head", "cards"):
                    if not b.get(f): b.pop(f, None)
            spec.update({"format": t["format"], "part": t["part"], "topic": t["key"], "source": t["source_line"],
                         "facts": t["facts"][:6], "voice": "af_heart", "speed": 1.15})
            if eng: spec.update({"kind": "eng", "model": t["model"], "aspect": "9:16"})
            return spec
        history.append("; ".join(errs)[:400]); last = spec
        notes = " | ".join(f"attempt {i + 1}: {h}" for i, h in enumerate(history[-4:]))
    raise RuntimeError(f"no usable script for {t['key']}: {history[-1] if history else ''}")


def write_with_notes(t, notes):
    """Remake after the owner pressed Redo and replied with what to change."""
    global prompt
    base = prompt
    prompt = lambda tt, n="": base(tt, ("OWNER'S NOTES (follow them unless they ask for facts that are not given): " + notes + ". " + n).strip())
    try: return write(t)
    finally: prompt = base


# ---------------- engineering shorts (stage/eng.html) ----------------
ENG_ACTIONS = """ACTIONS (each beat has a "do" list of one-key objects; values persist until a later beat changes them; each change animates in):
  {"env": "studio"|"space"|"sky"}                 background. Use "sky" on the ground, "space" once in space.
  {"cam": {"target": GROUP, "dist": 0.5-3, "az": -180..180, "el": -20..60, "follow": true|false}}   camera shot; smaller dist = closer
  {"explode": 0-1.2}                              exploded view (0 = assembled)
  {"spread": 0-1.5}                               pull the stacked sections apart along the height (rockets)
  {"drop": N}                                     the lowest N sections fall away (staging). Set 0 to stop.
  {"ghost": GROUP or null}                        x-ray: everything except GROUP turns to glass
  {"callout": {"group": GROUP, "text": "...", "note": "..."}}   label pointing at a part (this beat only; max 2 per beat)
  {"spin": {"group": GROUP, "axis": "x"|"y"|"z", "rpm": number}}   spin a named part (rotors, wheels); rpm 0 stops it
  {"clip": INDEX}                                 play the model's own animation clip INDEX (only if CLIPS > 0)
  {"exhaust": 0-1}, {"shake": 0-1}, {"lift": 0|1} rocket launch: flame plume, camera shake, rocket rises. Set lift 0 when you cut away.
  {"ruler": 0|1}, {"ruler_label": "...", "ruler_note": "..."}   height ruler beside the model, label is a number from the facts
RULES FOR ACTIONS
- Every beat has at least one action, and something visible changes on at least every other beat (not just the camera).
- GROUP must be one of GROUPS. "sliceN" are height sections counted from the bottom; they are NOT guaranteed to match real stages or parts,
  so a callout on a slice may only say things like "lowest section" or show a number; only named groups may be called by their name.
- Callout text, cards, ruler labels and headlines may only contain numbers that appear in the facts (same units as the facts).
- Environments tell a continuous story: "sky" while on or near the ground, "space" only after the subject is in space (never in the same beat as liftoff).
  Start launches with {"lift": 1} + exhaust in "sky"; cut to "space" on a later beat and set lift 0 there."""

ENG_STYLE = STYLE.replace('"cam": pick one object from CAMERAS (copy it exactly, without the label). Change the camera at least 3 times. If a focus pin is given, use it on the beats about that pin.',
                          'Use the ACTIONS below in a "do" list on every beat instead of "cam".').replace(
    'Return JSON: {"title":..., "description":..., "hashtags":[...], "beats":[{"say":..., "show":..., "head":..., "cards":[...], "cam":{...}, "end":false}, ...]}',
    'Return JSON: {"title":..., "description":..., "hashtags":[...], "beats":[{"say":..., "show":..., "head":..., "cards":[...], "do":[{...}], "end":false}, ...]}')


def prompt_eng(t, notes=""):
    reg = json.loads((HERE / "data" / "eng_models.json").read_text(encoding="utf-8"))[t["model"]]
    return f"""{ENG_STYLE}

{ENG_ACTIONS}

FORMAT: engineering story for a general audience. ONE story per short:
  STORY HOOK: {t.get('story', {}).get('hook', t['angle'])}
  STORY PAYOFF: {t.get('story', {}).get('payoff', '')}
  BEST VISUAL: {t.get('story', {}).get('visual', '')}   PART: {t.get('story', {}).get('part', '') or 'none'}
STRUCTURE (follow it):
  beat 1  the strongest possible opener for this story: a surprise, a conflict or a question, using only the facts (the STORY HOOK is a starting point). Visual: a dramatic shot.
  beat 2  raise the stakes: what was the problem, or why is this surprising? NO definitions, NO history, NO "X was a ...": the viewer can see it.
  beats 3-5  tell the story step by step, one idea per beat, each with a visual that shows exactly what's being said.
  beat 6  the payoff or twist that answers the hook.
  last   the comment question + follow (end card).
  Use at most 3 numbers in the whole short, and only numbers that matter to the story. Never list specs.
SUBJECT: {t['part_name']} (a real NASA 3D model, {t['kind']})
GROUPS: {json.dumps(t['groups'])}   (named parts: {json.dumps(t['named_groups']) or 'none'})
CLIPS: {reg.get('clips', 0)}
FACTS (the only source of information):
{json.dumps([{'text': f['text'], 'source': f['source']} for f in t['facts']], indent=1, ensure_ascii=False)}
{('YOUR LAST DRAFTS WERE REJECTED. Fix every point, the editor notes first: ' + notes) if notes else ''}"""


OK_KEYS = {"env", "cam", "explode", "spread", "drop", "ghost", "callout", "spin", "clip", "exhaust", "shake", "lift", "ruler", "ruler_label", "ruler_note"}


def mechanical_eng(spec, t, nbeats=(5, 9), nwords=(45, 100), hook=13):
    errs, beats = [], spec.get("beats", [])
    for b in beats:      # {"ruler_label": .., "ruler_note": ..} -> two one-key actions
        b["do"] = [{k: v} for a in (b.get("do") or []) if isinstance(a, dict) for k, v in a.items()]
        # repair instead of reject: a height slice isn't guaranteed to be a real stage, so a label naming one is dropped (the beat stays)
        b["do"] = [a for a in b["do"] if not ("callout" in a and isinstance(a["callout"], dict) and str(a["callout"].get("group", "")).startswith("slice")
                   and re.search(r"stage|module|engine|tank|capsule|booster", str(a["callout"].get("text", "")) + str(a["callout"].get("note", "")), re.I))]
    if not nbeats[0] <= len(beats) <= nbeats[1]: errs.append(f"{len(beats)} beats (need {nbeats[0]}-{nbeats[1]})")
    words = sum(len(b.get("say", "").split()) for b in beats)
    if not nwords[0] <= words <= nwords[1]: errs.append(f"{words} spoken words (need {nwords[0]}-{nwords[1]})")
    if beats and len(beats[0].get("say", "").split()) > hook: errs.append("hook too long")
    if not beats or not beats[-1].get("end"): errs.append("last beat must be the end card")
    elif "follow" not in beats[-1].get("say", "").lower() or "?" not in beats[-1].get("say", ""): errs.append("end beat needs a comment question and 'follow'")
    corpus = json.dumps(t["facts"], ensure_ascii=False) + t["part_name"]
    known = set(NUM.findall(corpus)) | {n.replace(",", "") for n in NUM.findall(corpus.replace(",", ""))}
    named = set(t["named_groups"])
    for i, b in enumerate(beats):
        acts = b.get("do") or []
        if not acts and not b.get("end"): errs.append(f"beat {i + 1}: no actions")
        texts = [b.get("show", ""), re.sub("<[^>]+>", "", b.get("head") or "")] + [c.get("k", "") + " " + str(c.get("v", "")) for c in b.get("cards") or []]
        for a in acts:
            if not isinstance(a, dict) or len(a) != 1: errs.append(f"beat {i + 1}: bad action {a}"); continue
            k, v = next(iter(a.items()))
            if k not in OK_KEYS: errs.append(f"beat {i + 1}: unknown action {k}"); continue
            grp = (v.get("target") if k == "cam" else v.get("group")) if isinstance(v, dict) else (v if k == "ghost" else None)
            if grp is not None and grp not in t["groups"]: errs.append(f"beat {i + 1}: unknown group {grp}")
            if k == "callout":
                texts.append(v.get("text", "") + " " + v.get("note", ""))
                if v.get("group", "").startswith("slice") and re.search(r"stage|module|engine|tank|capsule|booster", v.get("text", "") + v.get("note", ""), re.I):
                    errs.append(f"beat {i + 1}: callout names a real part on a height slice ({v.get('text')})")
            if k in ("ruler_label", "ruler_note"): texts.append(str(v))
            if k in ("explode", "spread", "exhaust", "shake") and not (isinstance(v, (int, float)) and 0 <= v <= 1.6): errs.append(f"beat {i + 1}: {k} out of range")
        for n in NUM.findall(" ".join(texts)):
            if n not in known and n.replace(",", "") not in known and not b.get("end"): errs.append(f"beat {i + 1}: number {n} is not in the facts")
    if len(spec.get("title", "")) > 75: errs.append("title too long")
    return errs


if __name__ == "__main__":
    import topics
    t = next(x for x in topics.chip_topics() + topics.gotcha_topics() + topics.how_topics() + topics.eng_topics() if x["key"] == sys.argv[1]) if len(sys.argv) > 1 else topics.next_topics(1)[0]
    print("topic:", t["key"], t["part"])
    s = write(t)
    print(json.dumps({k: s[k] for k in ("title", "description", "hashtags")}, indent=1))
    for b in s["beats"]: print(" -", b["show"], "|", b.get("head", ""), "|", b.get("cards", ""), "|", b.get("cam") or b.get("do"))


# ---------------- long-form deep dives (16:9, about 5 minutes, chapters) ----------------
def write_long(t, tries=6):
    """A deep dive: hook, then 5 chapters, each one sourced story about the subject (t["stories"])."""
    stories = t["stories"][:5]
    base = prompt_eng(dict(t, story=stories[0]))
    a = base.index("FORMAT: engineering story"); b = base.index("Never list specs.") + len("Never list specs.")
    plan = chr(10).join(f"  Chapter {i + 1}: HOOK: {st['hook']} | PAYOFF: {st['payoff']} | VISUAL: {st['visual']}" for i, st in enumerate(stories))
    base = base[:a] + f"""FORMAT: a 16:9 YouTube deep dive (about 5 minutes) for a curious general audience.
STRUCTURE:
  beat 1-2  a hook for the whole video: the most surprising of the stories below, as a promise of what they'll understand by the end.
  then 5 chapters, in this order, each telling ONE story: open with its hook, build it step by step (5-7 beats), land its payoff.
{plan}
  last beat  the comment question + follow.
  The first beat of each chapter has "chapter": {{"n": "Chapter N", "title": "2-4 words"}}.
  Use numbers only where they matter to a story. Never list specs.""" + base[b:]
    base = base.replace("- 6 to 8 beats. Total spoken words (all \"say\" fields) between 60 and 90.",
                        "- 30 to 45 beats in total. Total spoken words between 650 and 1000.")
    base = base.replace("Beat 1 is the hook: at most 12 words", "Beat 1 is the hook: at most 20 words")
    base = base.replace("end with \" #shorts\")", "no #shorts; a curiosity question or promise)")
    t = dict(t, facts=[f for st in stories for f in [{"text": q, "source": t["source_line"]} for q in st["quotes"]]] + t["facts"][-4:])
    notes = ""
    for k in range(tries):
        spec = gemini(base + ((chr(10) + "REVIEWER NOTES FROM LAST ATTEMPT (fix these): " + notes) if notes else ""), temp=0.8)
        errs = mechanical_eng(spec, t, nbeats=(25, 50), nwords=(600, 1100), hook=22)
        if not errs:
            bad = verify(spec, t)
            errs = [f"{c['claim'] if c['claim'].startswith('UNCLEAR') else 'unsupported claim: ' + c['claim']} ({c.get('why', '')})" for c in bad]
        print(f"  long attempt {k + 1}: {'OK' if not errs else '; '.join(errs)[:300]}", flush=True)
        if not errs:
            spec.update({"format": "deep dive", "part": t["part"], "topic": f"eng:{t['model']}:long", "source": t["source_line"],
                         "facts": t["facts"][:6], "voice": "af_heart", "speed": 1.08, "kind": "eng", "model": t["model"], "aspect": "16:9", "long": True})
            spec["title"] = spec.get("title", "").replace("#shorts", "").strip()
            return spec
        notes = "; ".join(errs)
    raise RuntimeError(f"no usable long script for {t['model']}: {notes}")
