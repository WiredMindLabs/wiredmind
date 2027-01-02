"""Entry points for GitHub Actions.
  python run.py produce [N]   nightly: apply review decisions, remake 'redo' shorts with the owner's notes, make N new ones, send all to Telegram
  python run.py tick          every 15 min: read Telegram taps; at a posting slot, post the oldest approved short
Nothing is posted unless the owner tapped Approve on that exact short."""
import json, os, subprocess, sys, time, traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
import review          # topics and writer need the IoT Visualized checkout; only produce() imports them

HERE = Path(__file__).parent
IST = timezone(timedelta(hours=5, minutes=30))
SLOTS = [s for s in os.environ.get("SLOTS", "18:30").split(",") if s]        # IST posting times, every day
# one-off extra slots: "YYYY-MM-DD HH:MM" entries (IST) that only apply on that date, so nothing needs undoing afterwards
EXTRA = [s.strip() for s in os.environ.get("EXTRA_SLOTS", "").split(",") if s.strip()]


def render(spec):
    path = HERE / "shorts" / f"{spec['id']}.json"
    path.write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    subprocess.run([sys.executable, str(HERE / "render.py"), str(path)], check=True)
    return HERE / "out" / spec["id"]


def next_id():
    ids = [int(p.stem.split("-")[0]) for p in (HERE / "shorts").glob("*.json") if p.stem.split("-")[0].isdigit()]
    ids += [int(k.split("-")[0]) for k in review.load()["shorts"] if k.split("-")[0].isdigit()]
    return max(ids, default=0) + 1


def make(t, notes="", replaces=None, num=None):
    import topics, writer
    spec = writer.write(t) if not notes else writer.write_with_notes(t, notes)
    spec["id"] = (f"{num}-{t['part']}" if num else f"{next_id():04d}-{t['part']}")[:60]
    out = render(spec); review.send(out, replaces=replaces); topics.mark_used(t["key"])
    return spec["id"]


def produce(n):
    """Runs without the state lock: it only adds files (shorts/, state/incoming/, state/marks/), never edits queue.json."""
    import topics
    q = review.load(); made = []
    by_key = {t["key"]: t for t in topics.chip_topics() + topics.gotcha_topics() + topics.how_topics() + topics.eng_topics()}
    for s in [s for s in q["shorts"].values() if s["status"] == "redo" and s.get("notes") and s.get("topic") in by_key]:
        if any(x.get("replaces") == s["id"] for x in q["shorts"].values()): continue
        try: made.append(make(by_key[s["topic"]], s["notes"], replaces=s["id"]))
        except Exception as e: review.tell(f"⚠️ Could not remake {s['id']}: {str(e)[:300]}")
    fresh, spare = 0, 4                     # a failed topic hands its slot to the next one (up to 4 extra tries a night)
    queue = topics.next_topics(n + spare)
    for t in queue:
        if fresh >= n: break
        try: made.append(make(t)); fresh += 1
        except Exception as e:
            traceback.print_exc()
            nf = topics.mark_failed(t["key"])
            if nf >= 2: topics.mark_used(t["key"])     # one retry on a later night, then dropped
            review.tell(f"⚠️ Skipped {t['key']} ({'dropped' if nf >= 2 else 'will retry later'}): {str(e)[:250]}")
    pend = sum(1 for s in review.load()["shorts"].values() if s["status"] == "pending")
    print("made", made, "| pending review:", pend)


def plan(n):
    """Parallel nightly run, step 1: choose topics. Each job gets a main topic and a backup, plus its own id number."""
    import topics
    q = review.load()
    by_key = {t["key"]: t for t in topics.chip_topics() + topics.gotcha_topics() + topics.how_topics() + topics.eng_topics()}
    redo = [s for s in q["shorts"].values() if s["status"] == "redo" and s.get("notes") and s.get("topic") in by_key
            and not any(x.get("replaces") == s["id"] for x in q["shorts"].values())]
    if str(n) == "auto":        # keep a buffer: BUFFER shorts waiting (made, not yet posted), at most MAX_PER_RUN new ones per run
        stock = sum(1 for s in q["shorts"].values() if s["status"] in ("pending", "approved", "redo") and not s.get("posted"))
        n = max(0, min(int(os.environ.get("MAX_PER_RUN") or 8), int(os.environ.get("BUFFER") or 15) - stock - len(redo)))
        print(f"buffer: {stock} waiting, making {n}", file=sys.stderr)
    n = int(n)
    ts = [t["key"] for t in topics.next_topics(2 * n)] if n else []
    stamp, jobs = datetime.now(IST).strftime("%y%m%d%H%M"), []     # ids like 2701011930-1-saturn-v: unique even across overlapping runs
    for r in redo: jobs.append({"keys": r["topic"], "redo": r["id"], "notes": r["notes"]})
    used = topics.used()
    ready = [f for f in sorted((HERE / "scripts" / "ready").glob("*.json")) if json.loads(f.read_text(encoding="utf-8")).get("topic") not in used]
    ready = ready[:int(os.environ.get("MAX_PER_RUN") or 8)]         # finished, checked scripts are always rendered, even when the buffer is full
    for f in ready: jobs.append({"keys": "file:" + f.relative_to(HERE).as_posix()})
    taken = {json.loads(f.read_text(encoding="utf-8")).get("topic") for f in ready}
    n = max(0, n - len(ready)); ts = [k for k in ts if k not in taken]
    mains = ts[:n]; used_parts = {k.split(":")[1] for k in mains}
    backups = [k for k in ts[n:] if k.split(":")[1] not in used_parts]      # a backup never repeats a part already in this run
    for i in range(n): jobs.append({"keys": ",".join(mains[i:i + 1] + backups[i:i + 1])})
    for i, j in enumerate(jobs): j["num"] = f"{stamp}-{i + 1}"
    print(json.dumps(jobs))


def make_job(keys, num, redo="", notes=""):
    """Parallel nightly run, step 2 (one machine per short): try the main topic, then the backup."""
    import topics
    if keys.startswith("file:"):         # a finished script from scripts/ready/ (already checked by scripts/handwrite.py)
        spec = json.loads(Path(keys[5:]).read_text(encoding="utf-8"))
        spec["id"] = f"{num}-{spec['part']}"[:60]
        out = render(spec); review.send(out); topics.mark_used(spec["topic"]); return
    by_key = {t["key"]: t for t in topics.chip_topics() + topics.gotcha_topics() + topics.how_topics() + topics.eng_topics()}
    why = []
    for k in [k for k in keys.split(",") if k in by_key]:
        try:
            make(by_key[k], notes, replaces=redo or None, num=num); return      # a skipped main topic is silent when the backup works
        except Exception as e:
            traceback.print_exc()
            nf = topics.mark_failed(k)
            if nf >= 2: topics.mark_used(k)
            why.append("Gemini's free daily limit was reached" if "429" in str(e) or "unavailable on every free model" in str(e)
                       else f"{k.split(':')[1]} failed the quality checks")
            if "429" in str(e): break          # out of quota: the backup would fail the same way
    review.tell("⚠️ One short couldn't be made this run (" + "; ".join(dict.fromkeys(why)) + "). The buffer covers it; the next run tries again.")


def produce_long():
    """Weekly: a 5-minute deep dive on an engineering subject that hasn't had one yet. Like produce(), it only adds files."""
    import topics, writer, publish
    used = topics.used()
    subjects = {}
    for t in topics.eng_topics(): subjects.setdefault(t["model"], []).append(t)
    todo = [m for m in subjects if f"eng:{m}:long" not in used and len(subjects[m]) >= 5]
    if not todo: review.tell("ℹ️ No engineering subject left for a long video. Add models to data/eng_models.json and run stories.py."); return
    ts = subjects[todo[0]]
    spec = writer.write_long(dict(ts[0], stories=[x["story"] for x in ts]))
    model = ts[0]["model"]
    spec["id"] = f"{next_id():04d}-{model}-long"
    out = render(spec)
    yt_id = publish.youtube_private_long(spec, out / "short.mp4")
    review.send(out, yt_id=yt_id); topics.mark_used(f"eng:{model}:long")
    print("long video ready for review:", spec["id"], yt_id)


def long_from_file(path):
    """A hand-written deep dive (scripts/<model>-long.json): same mechanical checks, no Gemini; uploaded private, sent for review."""
    import topics, writer, publish
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    model = Path(path).stem.replace("-long", "")
    ts = [t for t in topics.eng_topics() if t["model"] == model]
    t = dict(ts[0], facts=[{"text": q, "source": ts[0]["source_line"]} for x in ts for q in x["story"]["quotes"]] + ts[0]["facts"][-4:])
    errs = writer.mechanical_eng(spec, t, nbeats=(25, 50), nwords=(600, 1100), hook=22)
    if errs: raise SystemExit("script fails checks: " + "; ".join(errs))
    spec.update({"format": "deep dive", "part": model, "topic": f"eng:{model}:long", "source": t["source_line"], "facts": t["facts"][:6],
                 "voice": "af_heart", "speed": 1.08, "kind": "eng", "model": model, "aspect": "16:9", "long": True,
                 "id": f"{datetime.now(IST).strftime('%y%m%d%H%M')}-{model}-long"})
    out = render(spec)
    yt_id = publish.youtube_private_long(spec, out / "short.mp4")
    review.send(out, yt_id=yt_id); topics.mark_used(f"eng:{model}:long")
    print("long video ready for review:", spec["id"], yt_id)


def flag_prep(path):
    """Flagship render, step 1: the voice and timing for a finished script. Prints the output folder for the chunk jobs."""
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    spec["id"] = f"{datetime.now(IST).strftime('%y%m%d%H%M')}-{spec['part']}-flag"
    p = HERE / "shorts" / f"{spec['id']}.json"; p.write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    import render as R
    out = HERE / "out" / spec["id"]; out.mkdir(parents=True, exist_ok=True)
    (out / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    tl, total = R.voice(spec, out / "voice.wav")
    (out / "timeline.json").write_text(json.dumps({"beats": spec["beats"], "tl": tl, "total": total}))
    print(spec["id"])


def flag_send(sid, replaces=""):
    """Flagship render, last step: send the stitched video for review and mark its topic used."""
    import topics
    out = HERE / "out" / sid; spec = json.loads((out / "spec.json").read_text(encoding="utf-8"))
    review.send(out, replaces=replaces or None); topics.mark_used(spec["topic"])


def merge_queue(mine, theirs):
    """Combine two versions of queue.json without ever losing a post record or a decision."""
    out = dict(theirs); out.update({k: v for k, v in mine.items() if k not in ("shorts", "slots_done", "seen", "report_sent")})
    out["slots_done"] = sorted(set(theirs.get("slots_done", [])) | set(mine.get("slots_done", [])))[-60:]
    out["seen"] = sorted(set(theirs.get("seen", [])) | set(mine.get("seen", [])))[-300:]
    out["report_sent"] = max(theirs.get("report_sent") or "", mine.get("report_sent") or "")
    shorts = dict(theirs.get("shorts", {}))
    for k, v in mine.get("shorts", {}).items():
        t = shorts.get(k)
        if not t: shorts[k] = v; continue
        m = dict(t); m.update(v)
        m["posted"] = {**t.get("posted", {}), **v.get("posted", {})}
        later = v if (v.get("decided") or "") >= (t.get("decided") or "") else t
        m["status"] = "posted" if "posted" in (t["status"], v["status"]) else later["status"]
        m["decided"] = later.get("decided", m.get("decided"))
        r = {}
        for p in set(t.get("retries", {})) | set(v.get("retries", {})):
            a, b = t.get("retries", {}).get(p, {}), v.get("retries", {}).get(p, {})
            r[p] = a if (a.get("n") or 0) >= (b.get("n") or 0) else b
        if r: m["retries"] = r
        shorts[k] = m
    out["shorts"] = shorts
    return out


def push_state(msg="tick: review state"):
    """Save state to the repo. Never rebases: it merges our queue.json into the latest one field by field, so a post
    record can't be lost to a conflict. Returns True only when the push is confirmed."""
    import subprocess
    if not os.environ.get("CI"): return True
    sh = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True)
    sh("rebase", "--abort")
    xtok = HERE / "state" / "x_token.enc"
    for _ in range(6):
        mine = json.loads((HERE / "state" / "queue.json").read_text(encoding="utf-8"))
        xbytes = xtok.read_bytes() if xtok.exists() else None
        if sh("fetch", "-q", "origin", "main").returncode != 0: time.sleep(5); continue
        r = sh("show", "origin/main:state/queue.json")
        merged = merge_queue(mine, json.loads(r.stdout)) if r.returncode == 0 else mine
        sh("reset", "-q", "--hard", "origin/main")
        review.save(merged)
        if xbytes is not None: xtok.write_bytes(xbytes)
        sh("add", "-A", "state")
        if sh("diff", "--cached", "--quiet").returncode == 0: return True
        sh("-c", "user.name=WiredMindLabs", "-c", "user.email=376109463+WiredMindLabs@users.noreply.github.com", "commit", "-qm", msg)
        if sh("push", "-q", "origin", "HEAD:main").returncode == 0: return True
        time.sleep(5)
    print("push_state: could not save state")
    return False


def tick(minutes=None):
    """Listen to Telegram (long polling, taps answered within a second) and post at slot times, for about `minutes`.
    GitHub starts a new tick every 15 min; with concurrency 'state' the next one waits and takes over when this one ends."""
    minutes = float(minutes if minutes is not None else os.environ.get("TICK_MINUTES", 0))
    end = time.time() + minutes * 60
    while True:
        try:
            if review.poll(wait=25 if minutes else 0): push_state()
        except Exception: traceback.print_exc(); time.sleep(10)
        try:
            slot_check(); push_state()
        except Exception: traceback.print_exc()
        try:
            daily_report()
        except Exception as e: print("daily_report:", e)
        try:
            import publish; publish.retry_missing(); push_state()
        except Exception as e: print("retry_missing:", e)
        if time.time() >= end: break


def daily_report():
    """Once a day after 09:00 IST: views, likes and subscribers to Telegram."""
    q = review.load(); now = datetime.now(IST); today = now.strftime("%Y-%m-%d")
    if now.hour < 9 or q.get("report_sent") == today: return
    import analytics
    review.tell(analytics.daily())
    q = review.load(); q["report_sent"] = today; review.save(q); push_state()


def slot_check():
    q = review.load(); now = datetime.now(IST); today = now.strftime("%Y-%m-%d")
    done = q.setdefault("slots_done", [])
    todays = sorted(SLOTS + [e.split(" ")[1] for e in EXTRA if e.startswith(today + " ")])
    for slot in todays:
        h, m = map(int, slot.split(":"))
        key = f"{today} {slot}"
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if start <= now < start + timedelta(minutes=90) and key not in done:      # a missed slot is skipped, never posted late
            if any(s["status"] == "approved" and not s.get("posted") for s in q["shorts"].values()):
                done.append(key); review.save(q)
                if not push_state():            # the slot claim must be in the repo before anything is posted
                    print("slot", key, "not claimed: state could not be saved; not posting"); return
                import publish; publish.run(1)
                push_state()
            break


if __name__ == "__main__":
    {"produce": lambda: produce(int(sys.argv[2]) if len(sys.argv) > 2 else 1), "tick": tick, "long": produce_long,
     "longfile": lambda: long_from_file(sys.argv[2]),
     "flagprep": lambda: flag_prep(sys.argv[2]), "flagsend": lambda: flag_send(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""),
     "plan": lambda: plan(sys.argv[2] if len(sys.argv) > 2 else "auto"),
     "make": lambda: make_job(*sys.argv[2:6])}[sys.argv[1]]()
