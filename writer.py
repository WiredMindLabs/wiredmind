"""Turn a topic (sourced facts) into a short spec. Gemini writes; two checks decide whether it's usable:
1) mechanical: structure, word budget, camera targets that exist, every number on screen present in the facts;
2) a second Gemini pass that lists every claim and marks it supported or not by the facts. Any unsupported claim rejects the script."""
import json, os, re, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")


def key():
    k = os.environ.get("GEMINI_API_KEY")
    if not k:
        for line in (HERE / "gemini.env").read_text(encoding="utf-8").splitlines():
            if line.startswith("GEMINI_API_KEY="): k = line.split("=", 1)[1].strip()
    return k


def gemini(prompt, temp=0.9):
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temp, "responseMimeType": "application/json"}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={key()}"
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=300))
            txt = "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"] if not p.get("thought"))
            return json.loads(txt)
        except urllib.error.HTTPError as e:            # before URLError: HTTPError is a subclass of it
            if e.code in (429, 500, 503): time.sleep(20 * (attempt + 1)); continue
            raise RuntimeError(f"Gemini {e.code}: {e.read()[:300]}")
        except (TimeoutError, urllib.error.URLError):
            time.sleep(10); continue
    raise RuntimeError("Gemini kept refusing (rate limit)")


STYLE = """You write scripts for "Wired Mind", a YouTube Shorts / Instagram Reels channel about electronics and microcontrollers.
Voice: a friendly, quick, confident maker talking to another maker. Plain words. No hype words (insane, crazy, mind-blowing), no emojis in speech.

HARD RULES
- Use ONLY the facts given below. Do not add any number, pin, voltage, part name, cause, consequence or advice that is not stated in them.
  If the facts don't say why, don't explain why. Rephrasing is fine; new information is not.
- Every line must make sense heard once, on its own. Short sentences. Never quote a source's awkward wording; say it plainly.
- 6 to 8 beats. Total spoken words (all "say" fields) between 60 and 90.
- Beat 1 is the hook: at most 12 words, a problem the viewer has had or a surprising claim from the facts. Never start with "Did you know".
- "say" is for a text-to-speech voice: write numbers as digits with units as words ("3.3 volts", "40 milliamps"), pins as "GPIO 12", "pin D8".
- "show" is the same sentence for on-screen captions, same words in the same order, but units as symbols ("3.3 V", "40 mA") and pins joined ("GPIO12").
- "head": optional headline when the topic shifts, max 4 words, wrap the key word in <em></em>. Use it on beat 1 and 2-3 other beats.
- "cards": optional, at most 2 per beat, each {"k": label max 18 chars, "v": value max 18 chars, "tone": "ok"|"bad"|""}. Only values from the facts.
- "cam": pick one object from CAMERAS (copy it exactly, without the label). Change the camera at least 3 times. If a focus pin is given, use it on the beats about that pin.
- The last beat has "end": true and is the call to action, max 16 words: first a short question that makes viewers comment
  (about their own experience with this trap/part, e.g. "Has GPIO 12 ever bitten you? Tell me below."), then ask them to follow for one every day.
  Vary the wording every time. Don't say "smash", "like and subscribe" or "link in bio" (the link is on screen).
- Also return "title" (max 60 chars, no clickbait lies, end with " #shorts"), "description" (2 short lines, no hashtags) and "hashtags" (5 to 7, no #shorts).

Return JSON: {"title":..., "description":..., "hashtags":[...], "beats":[{"say":..., "show":..., "head":..., "cards":[...], "cam":{...}, "end":false}, ...]}"""


FORMATS = {
    "pin trap": "a boot/pin trap on one specific pin",
    "never do this": "a mistake that damages or breaks things, and how to avoid it",
    "how it works": ("for a general audience, not only makers. Hook with the everyday thing viewers already know (EVERYDAY THING below) as a question, "
                     "e.g. 'How does your car know the wall is there?'. Then reveal the part on screen is how that kind of thing works, then explain "
                     "the mechanism simply, only from the facts. Never claim this exact part is inside a named product: say 'this kind of sensor'."),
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
    lines = "\n".join(f"{i + 1}. {b.get('show')}" + (f"  [cards: {b.get('cards')}]" if b.get("cards") else "") + (f"  [headline: {b.get('head')}]" if b.get("head") else "")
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
Return JSON: {{"claims": [{{"claim": "...", "supported": true|false, "why": "..."}}], "unclear": [{{"line": "...", "why": "..."}}]}}""", temp=0)
    return [c for c in r.get("claims", []) if not c.get("supported")] +            [{"claim": "UNCLEAR: " + u.get("line", ""), "why": u.get("why", "")} for u in r.get("unclear", [])]


def write(t, tries=4):
    notes, last = "", None
    for k in range(tries):
        spec = gemini(prompt(t, notes))
        errs = mechanical(spec, t)
        if not errs:
            bad = verify(spec, t)
            errs = [f"{c['claim'] if c['claim'].startswith('UNCLEAR') else 'unsupported claim: ' + c['claim']} ({c.get('why', '')})" for c in bad]
        print(f"  attempt {k + 1}: {'OK' if not errs else '; '.join(errs)[:300]}", flush=True)
        if not errs:
            for b in spec["beats"]:
                b["cam"] = {k2: v for k2, v in (b.get("cam") or {}).items() if k2 != "label"}
                if b.get("end"): b["cam"] = {"view": "overview", "az": 40}
                for f in ("head", "cards"):
                    if not b.get(f): b.pop(f, None)
            spec.update({"format": t["format"], "part": t["part"], "topic": t["key"], "source": t["source_line"],
                         "facts": t["facts"], "voice": "af_heart", "speed": 1.15})
            return spec
        notes, last = "; ".join(errs), spec
    raise RuntimeError(f"no usable script for {t['key']}: {notes}")


if __name__ == "__main__":
    import topics
    t = next(x for x in topics.chip_topics() + topics.gotcha_topics() + topics.how_topics() if x["key"] == sys.argv[1]) if len(sys.argv) > 1 else topics.next_topics(1)[0]
    print("topic:", t["key"], t["part"])
    s = write(t)
    print(json.dumps({k: s[k] for k in ("title", "description", "hashtags")}, indent=1))
    for b in s["beats"]: print(" -", b["show"], "|", b.get("head", ""), "|", b.get("cards", ""), "|", b["cam"])


def write_with_notes(t, notes):
    """Remake after the owner pressed Redo and replied with what to change."""
    global prompt
    base = prompt
    prompt = lambda tt, n="": base(tt, ("OWNER'S NOTES (follow them unless they ask for facts that are not given): " + notes + ". " + n).strip())
    try: return write(t)
    finally: prompt = base
