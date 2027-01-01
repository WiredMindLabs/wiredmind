"""Entry points for GitHub Actions.
  python run.py produce [N]   nightly: apply review decisions, remake 'redo' shorts with the owner's notes, make N new ones, send all to Telegram
  python run.py tick          every 15 min: read Telegram taps; at a posting slot, post the oldest approved short
Nothing is posted unless the owner tapped Approve on that exact short."""
import json, os, subprocess, sys, traceback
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


def make(t, notes="", replaces=None):
    import topics, writer
    spec = writer.write(t) if not notes else writer.write_with_notes(t, notes)
    spec["id"] = f"{next_id():04d}-{t['part']}"[:60]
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
    spec["id"] = f"{next_id():04d}-{t['model']}-long"
    out = render(spec)
    yt_id = publish.youtube_private_long(spec, out / "short.mp4")
    review.send(out, yt_id=yt_id); topics.mark_used(f"eng:{t['model']}:long")
    print("long video ready for review:", spec["id"], yt_id)


def tick():
    review.poll()
    q = review.load(); now = datetime.now(IST); today = now.strftime("%Y-%m-%d")
    done = q.setdefault("slots_done", [])
    todays = sorted(SLOTS + [e.split(" ")[1] for e in EXTRA if e.startswith(today + " ")])
    for slot in todays:
        h, m = map(int, slot.split(":"))
        key = f"{today} {slot}"
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if start <= now < start + timedelta(minutes=90) and key not in done:      # a missed slot is skipped, never posted late
            if any(s["status"] == "approved" for s in q["shorts"].values()):
                done.append(key); review.save(q)
                import publish; publish.run(1)
                q = review.load(); q["slots_done"] = done[-60:]; review.save(q)
            break


if __name__ == "__main__":
    {"produce": lambda: produce(int(sys.argv[2]) if len(sys.argv) > 2 else 1), "tick": tick, "long": produce_long}[sys.argv[1]]()
