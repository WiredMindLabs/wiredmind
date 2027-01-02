"""Telegram review queue. send(): the rendered short goes to the owner's chat with Approve / Reject / Redo buttons.
poll(): reads button presses and replies; only the owner's chat ID is obeyed. Nothing is ever published from here:
this only flips a short's status to 'approved', which is the one thing publish.py looks for."""
import json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
import requests

HERE = Path(__file__).parent
QUEUE = HERE / "state" / "queue.json"


def env(name):
    if os.environ.get(name): return os.environ[name].strip()
    for f in HERE.glob("*.env"):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="): return line.split("=", 1)[1].strip()
    raise SystemExit(f"missing {name}")


API = lambda m: f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/{m}"
OWNER = lambda: int(env("TELEGRAM_CHAT_ID"))


INCOMING = HERE / "state" / "incoming"       # one file per new short: the render job never edits queue.json, so it needs no lock


def load():
    q = json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else {"offset": 0, "shorts": {}}
    for f in sorted(INCOMING.glob("*.json")) if INCOMING.exists() else []:
        s = json.loads(f.read_text(encoding="utf-8"))
        if s["id"] not in q["shorts"]:
            q["shorts"][s["id"]] = s
            old = q["shorts"].get(s.get("replaces") or "")
            if old and old["status"] == "redo": old["status"] = "replaced"
    return q


def save(q):
    """Only the tick job (which holds the state lock) saves; incoming files it has merged are removed."""
    QUEUE.parent.mkdir(exist_ok=True); QUEUE.write_text(json.dumps(q, indent=1, ensure_ascii=False), encoding="utf-8")
    for f in INCOMING.glob("*.json") if INCOMING.exists() else []:
        if json.loads(f.read_text(encoding="utf-8"))["id"] in q["shorts"]: f.unlink()


def answer(cid, text):
    """Pop-up acknowledgement of a tap. Telegram only accepts it within seconds and we poll every few minutes, so it is best-effort;
    the caption edit below is the real confirmation."""
    try: tg("answerCallbackQuery", callback_query_id=cid, text=text)
    except RuntimeError: pass


def tg(method, files=None, **data):
    for k, v in list(data.items()):
        if isinstance(v, (dict, list)): data[k] = json.dumps(v)
    r = requests.post(API(method), data=data, files=files, timeout=300).json()
    if not r.get("ok"): raise RuntimeError(f"telegram {method}: {r}")
    return r["result"]


BUTTONS = lambda sid: {"inline_keyboard": [[{"text": "✅ Approve", "callback_data": f"ok:{sid}"}, {"text": "❌ Reject", "callback_data": f"no:{sid}"}],
                                           [{"text": "🔁 Redo with notes", "callback_data": f"redo:{sid}"}]]}


def caption(s, status=None):
    tags = " ".join(s.get("hashtags", []))
    if s.get("long"): s = dict(s, description=(s.get("description", "") + "\n(360p preview; the full video is waiting on YouTube as private)"))
    head = {"approved": "✅ APPROVED, queued to post", "rejected": "❌ Rejected, will not post", "redo": "🔁 Redo requested",
            "posted": "📤 Posted"}.get(status or s["status"], "🆕 Needs your review")
    facts = "\n".join(f"• {f['source']}{' · ' + f['ref'][:60] if f.get('ref') else ''}" for f in s.get("facts", [])[:3])
    return (f"{head}\n\n<b>{s['title']}</b>\n{s.get('description', '')}\n{tags}\n\n"
            f"Format: {s.get('format')} · {s.get('duration', 0):.0f}s · music: {s.get('music', '-')}\nSources:\n{facts}")[:1024]


def send(out_dir, yt_id=None, replaces=None):
    """Queue one rendered short (out/<id>/ with short.mp4 + meta.json + spec.json) for review."""
    out = Path(out_dir); meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    spec = json.loads((out / "spec.json").read_text(encoding="utf-8")) if (out / "spec.json").exists() else {}
    sid = meta["id"]
    s = {"id": sid, "status": "pending", "title": spec.get("title") or meta.get("title"), "description": spec.get("description", ""),
         "hashtags": spec.get("hashtags", []), "format": spec.get("format"), "topic": spec.get("topic"), "facts": spec.get("facts", []),
         "music": meta.get("music"), "duration": meta.get("duration", 0), "created": datetime.now(timezone.utc).isoformat(), "posted": {}}
    if meta.get("long"): s.update({"long": True, "yt_id": yt_id, "format": "deep dive"})
    name, (w, h) = ("preview.mp4", (640, 360)) if meta.get("long") else ("short.mp4", (1080, 1920))
    with open(out / name, "rb") as f:
        m = tg("sendVideo", chat_id=OWNER(), caption=caption(s), parse_mode="HTML", supports_streaming=True, width=w, height=h,
               duration=int(s["duration"]), reply_markup=BUTTONS(sid), files={"video": (name, f, "video/mp4")})
    s["msg_id"], s["file_id"] = m["message_id"], m["video"]["file_id"]
    if replaces: s["replaces"] = replaces
    INCOMING.mkdir(parents=True, exist_ok=True)
    (INCOMING / f"{sid}.json").write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    print("sent for review:", sid)


_OFF = None       # in-process offset only. A saved offset once ran ahead of Telegram's ids and silently discarded every tap.


def poll(wait=0):
    """Apply button presses and redo notes from the owner. Returns the list of changes.
    wait > 0 long-polls, so a tap is answered within about a second while the tick loop runs."""
    global _OFF
    q, changes = load(), []
    seen = set(q.get("seen", []))
    extra = {"offset": _OFF} if _OFF else {}          # first call: every unconfirmed update; later calls confirm what was handled
    ups = tg("getUpdates", timeout=wait, allowed_updates=["callback_query", "message"], **extra)
    q.pop("offset", None)
    for u in ups:
        _OFF = u["update_id"] + 1
        if u["update_id"] in seen: continue
        seen.add(u["update_id"]); q["seen"] = sorted(seen)[-300:]
        if "callback_query" in u:
            cq = u["callback_query"]
            if cq["from"]["id"] != OWNER():
                answer(cq["id"], "Not allowed."); continue
            act, sid = cq["data"].split(":", 1); s = q["shorts"].get(sid)
            if not s or s["status"] == "posted":
                answer(cq["id"], "Already handled."); continue
            s["status"] = {"ok": "approved", "no": "rejected", "redo": "redo"}[act]
            s["decided"] = datetime.now(timezone.utc).isoformat()
            answer(cq["id"], {"approved": "Approved. It will post at the next slot.",
                                                                         "rejected": "Rejected. It will not be posted.",
                                                                         "redo": "Reply to the video with what to change."}[s["status"]])
            kb = BUTTONS(sid) if s["status"] != "approved" else {"inline_keyboard": [[{"text": "↩️ Undo approval", "callback_data": f"no:{sid}"}]]}
            try: tg("editMessageCaption", chat_id=OWNER(), message_id=s["msg_id"], caption=caption(s), parse_mode="HTML", reply_markup=kb)
            except RuntimeError as e:
                if "not modified" not in str(e): raise
            changes.append((sid, s["status"])); save(q)
        elif "message" in u:
            msg = u["message"]
            if msg["chat"]["id"] != OWNER(): continue
            rt = (msg.get("reply_to_message") or {}).get("message_id")
            s = next((x for x in q["shorts"].values() if x.get("msg_id") == rt), None)
            if s and msg.get("text"):
                s["status"], s["notes"] = "redo", msg["text"]
                tg("sendMessage", chat_id=OWNER(), reply_to_message_id=s["msg_id"], text="Got it. I'll remake this one with your notes and send it again.")
                changes.append((s["id"], "redo"))
    q["seen"] = sorted(seen)[-300:]
    save(q)
    return changes


def tell(text):
    tg("sendMessage", chat_id=OWNER(), text=text, parse_mode="HTML", disable_web_page_preview=True)


if __name__ == "__main__":
    if sys.argv[1] == "send": send(sys.argv[2])
    elif sys.argv[1] == "poll": print(poll())
