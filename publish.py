"""Post approved shorts. The ONLY input is review queue entries with status 'approved' (set by the owner's tap in Telegram).
Each platform is tried independently and recorded, so a failure on one never re-posts on another."""
import base64, json, os, subprocess, sys, tempfile, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
import review
from review import env

HERE = Path(__file__).parent
PLATFORMS = [p for p in os.environ.get("PLATFORMS", "youtube,instagram").split(",") if p]


def fetch_video(s, dest):
    f = review.tg("getFile", file_id=s["file_id"])
    url = f"https://api.telegram.org/file/bot{env('TELEGRAM_BOT_TOKEN')}/{f['file_path']}"
    dest.write_bytes(requests.get(url, timeout=300).content)
    return dest


def credit(s):
    """A plain credit for where the 3D model and facts came from (not a promotion)."""
    if s.get("format") == "engineering":
        return "3D model: NASA 3D Resources (public domain). Facts: Wikipedia."
    return "3D model and pin data: IoT Visualized, an open-source pinout library: https://jsa-masterchief.github.io/iot-visualized/"


def text_for(s, limit=None):
    t = s["title"].replace(" #shorts", "").strip()
    body = f"{t}\n\n{s.get('description', '')}\n\n{credit(s)}\nVoiceover is AI-generated; facts are from the cited sources.\n\n{' '.join('#' + h.lstrip('#') for h in s.get('hashtags', []))}"
    return body[:limit] if limit else body


# ---------- YouTube ----------
def _yt():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    info = json.loads(os.environ["YT_TOKEN"]) if os.environ.get("YT_TOKEN") else json.loads((HERE / "token_youtube.json").read_text())
    c = Credentials.from_authorized_user_info(info); c.refresh(Request())
    return build("youtube", "v3", credentials=c, cache_discovery=False)


def youtube_private_long(spec, mp4):
    """Upload a long video as PRIVATE while it waits for review. Returns the video id."""
    from googleapiclient.http import MediaFileUpload
    chap, t, lines = spec.get("chapters") or [], 0.0, []
    tl = json.loads((mp4.parent / "timeline.json").read_text())["tl"]
    for b, T in zip(spec["beats"], tl):
        if b.get("chapter"): lines.append(f"{int(T['start'] // 60)}:{int(T['start'] % 60):02d} {b['chapter'].get('title', '')}")
    if lines and not lines[0].startswith("0:00"): lines.insert(0, "0:00 Intro")
    desc = f"{spec.get('description', '')}\n\n" + "\n".join(lines) + "\n\nSources: " + spec.get("source", "") + \
           "\n3D model: NASA (public domain). Voiceover is AI-generated; facts are from the cited sources.\n\n" + " ".join(spec.get("hashtags", []))
    body = {"snippet": {"title": spec["title"][:100], "description": desc[:4900], "tags": [h.lstrip("#") for h in spec.get("hashtags", [])], "categoryId": "28"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
    req = _yt().videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(str(mp4), mimetype="video/mp4", resumable=True))
    r = None
    while r is None: _, r = req.next_chunk()
    return r["id"]


def youtube_make_public(s):
    _yt().videos().update(part="status", body={"id": s["yt_id"], "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                                                                              "containsSyntheticMedia": True}}).execute()
    return f"https://youtu.be/{s['yt_id']}"


def youtube(s, mp4):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    info = json.loads(os.environ["YT_TOKEN"]) if os.environ.get("YT_TOKEN") else json.loads((HERE / "token_youtube.json").read_text())
    c = Credentials.from_authorized_user_info(info); c.refresh(Request())
    yt = build("youtube", "v3", credentials=c, cache_discovery=False)
    body = {"snippet": {"title": s["title"][:100], "description": text_for(s) + "\n\nVoiceover is AI-generated; facts are from official datasheets.",
                        "tags": [h.lstrip("#") for h in s.get("hashtags", [])], "categoryId": "28"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
    req = yt.videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(str(mp4), mimetype="video/mp4", resumable=True))
    r = None
    while r is None: _, r = req.next_chunk()
    return f"https://youtube.com/shorts/{r['id']}"


# ---------- Instagram (Graph API, resumable Reels upload: no public URL needed) ----------
def instagram(s, mp4):
    tok, uid, G = env("IG_TOKEN"), env("IG_USER_ID"), "https://graph.facebook.com/v21.0"
    c = requests.post(f"{G}/{uid}/media", data={"media_type": "REELS", "upload_type": "resumable", "caption": text_for(s, 2200),
                                                 "share_to_feed": "true", "access_token": tok}, timeout=60).json()
    if "id" not in c: raise RuntimeError(f"ig container: {c}")
    data = mp4.read_bytes()
    up = requests.post(f"https://rupload.facebook.com/ig-api-upload/v21.0/{c['id']}", data=data, timeout=600,
                       headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(len(data))}).json()
    if not up.get("success"): raise RuntimeError(f"ig upload: {up}")
    for _ in range(60):
        st = requests.get(f"{G}/{c['id']}", params={"fields": "status_code,status", "access_token": tok}, timeout=60).json()
        if st.get("status_code") == "FINISHED": break
        if st.get("status_code") == "ERROR": raise RuntimeError(f"ig processing: {st}")
        time.sleep(10)
    else: raise RuntimeError("ig processing timed out")
    p = requests.post(f"{G}/{uid}/media_publish", data={"creation_id": c["id"], "access_token": tok}, timeout=60).json()
    if "id" not in p: raise RuntimeError(f"ig publish: {p}")
    link = requests.get(f"{G}/{p['id']}", params={"fields": "permalink", "access_token": tok}, timeout=60).json().get("permalink")
    return link or p["id"]


# ---------- X (OAuth 2 user token; the refresh token rotates every use, so the new one is saved encrypted) ----------
XTOK = HERE / "state" / "x_token.enc"


def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(env("STATE_KEY").encode())


def x_tokens():
    if XTOK.exists(): return json.loads(_fernet().decrypt(XTOK.read_bytes()))
    return {"refresh_token": env("X_REFRESH_TOKEN")}


def x_access():
    t = x_tokens()
    auth = base64.b64encode(f"{env('X_CLIENT_ID')}:{env('X_CLIENT_SECRET')}".encode()).decode()
    r = requests.post("https://api.x.com/2/oauth2/token", headers={"Authorization": f"Basic {auth}"},
                      data={"grant_type": "refresh_token", "refresh_token": t["refresh_token"], "client_id": env("X_CLIENT_ID")}, timeout=60).json()
    if "access_token" not in r: raise RuntimeError(f"x refresh: {r}")
    XTOK.parent.mkdir(exist_ok=True); XTOK.write_bytes(_fernet().encrypt(json.dumps({"refresh_token": r["refresh_token"]}).encode()))
    return r["access_token"]


def x(s, mp4):
    small = mp4.with_name("short_x.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-vf", "scale=720:1280:flags=lanczos", "-c:v", "libx264", "-profile:v", "high",
                    "-pix_fmt", "yuv420p", "-crf", "20", "-maxrate", "6M", "-bufsize", "12M", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
                    "-movflags", "+faststart", str(small)], check=True)
    H = {"Authorization": f"Bearer {x_access()}"}
    data = small.read_bytes()
    init = requests.post("https://api.x.com/2/media/upload/initialize", headers=H, timeout=60,
                         json={"media_type": "video/mp4", "total_bytes": len(data), "media_category": "tweet_video"}).json()
    mid = init.get("data", {}).get("id")
    if not mid: raise RuntimeError(f"x init: {init}")
    step = 4 * 1024 * 1024
    for i in range(0, len(data), step):
        a = requests.post(f"https://api.x.com/2/media/upload/{mid}/append", headers=H, timeout=300,
                          files={"media": ("c", data[i:i + step], "application/octet-stream")}, data={"segment_index": i // step})
        if a.status_code >= 300: raise RuntimeError(f"x append: {a.status_code} {a.text[:300]}")
    fin = requests.post(f"https://api.x.com/2/media/upload/{mid}/finalize", headers=H, timeout=60).json()
    info = fin.get("data", {}).get("processing_info")
    while info and info.get("state") in ("pending", "in_progress"):
        time.sleep(info.get("check_after_secs", 5))
        info = requests.get("https://api.x.com/2/media/upload", headers=H, params={"command": "STATUS", "media_id": mid}, timeout=60).json().get("data", {}).get("processing_info")
    if info and info.get("state") == "failed": raise RuntimeError(f"x processing: {info}")
    t = s["title"].replace(" #shorts", "").strip()
    post = requests.post("https://api.x.com/2/tweets", headers=H, timeout=60,
                         json={"text": f"{t}\n\n{(s.get('description') or '').splitlines()[0] if s.get('description') else ''}\n\n{' '.join(('#' + h.lstrip('#')) for h in s.get('hashtags', [])[:3])}"[:280],
                               "media": {"media_ids": [mid]}}).json()
    if "data" not in post: raise RuntimeError(f"x post: {post}")
    return f"https://x.com/wiredmindlabs/status/{post['data']['id']}"


def existing(p, s):
    """Safety net against double posts: look on the platform itself for a post with this short's title.
    Returns its URL if it is already there (whatever our records say), else None."""
    title = s["title"][:100]; bare = s["title"].replace(" #shorts", "").strip()
    if p == "youtube":
        yt = _yt()
        up = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        for i in yt.playlistItems().list(part="snippet,contentDetails", playlistId=up, maxResults=50).execute().get("items", []):
            if i["snippet"]["title"].strip() == title.strip(): return f"https://youtube.com/shorts/{i['contentDetails']['videoId']}"
    if p == "instagram":
        r = requests.get(f"https://graph.facebook.com/v21.0/{env('IG_USER_ID')}/media", params={"fields": "caption,permalink", "limit": 50, "access_token": env("IG_TOKEN")}, timeout=60).json()
        if "error" in r: raise RuntimeError(f"ig list: {r['error']}")
        for m in r.get("data", []):
            if (m.get("caption") or "").startswith(bare): return m["permalink"]
    return None


def post_once(p, s, mp4):
    """Upload to one platform unless the post is already there."""
    url = existing(p, s)
    if url: return url
    return {"youtube": youtube, "instagram": instagram, "x": x}[p](s, mp4)


def run(limit=1):
    q = review.load()
    # a short that already went out on at least one platform has had its slot; failed platforms are retried by hand, never at the cost of the next short
    due = [s for s in q["shorts"].values() if s["status"] == "approved" and not s["posted"]]
    due.sort(key=lambda s: s.get("decided", ""))
    for s in due[:limit]:
        if s.get("long"):            # long videos already sit on YouTube as private; approval just makes them public
            try:
                s["posted"] = {p: {"url": "n/a (long video: YouTube only)"} for p in PLATFORMS if p != "youtube"}
                s["posted"]["youtube"] = {"url": youtube_make_public(s), "at": datetime.now(timezone.utc).isoformat()}
                s["status"] = "posted"; review.save(q); review.tell(f"📤 <b>{s['title']}</b>\nyoutube: {s['posted']['youtube']['url']}")
            except Exception as e:
                s.setdefault("errors", {})["youtube"] = str(e)[:500]; review.save(q); review.tell(f"⚠️ Could not publish {s['title']}: {str(e)[:200]}")
            continue
        tmp = Path(tempfile.mkdtemp()) / "short.mp4"; fetch_video(s, tmp)
        done = []
        for p in PLATFORMS:
            if p in s["posted"]: continue
            try:
                s["posted"][p] = {"url": post_once(p, s, tmp), "at": datetime.now(timezone.utc).isoformat()}
                done.append(f"{p}: {s['posted'][p]['url']}")
            except Exception as e:
                s.setdefault("errors", {})[p] = str(e)[:500]; done.append(f"{p}: FAILED {str(e)[:200]}")
            review.save(q)
        if all(p in s["posted"] for p in PLATFORMS): s["status"] = "posted"
        review.save(q)
        review.tell(f"📤 <b>{s['title']}</b>\n" + "\n".join(done))
        print("\n".join(done))


def retry_missing():
    """An approved short that reached some platforms but not others (e.g. a token was broken) gets the missing ones later.
    Each platform is tried at most 4 times, at least 3 hours apart; Telegram hears only about successes and the final give-up."""
    q = review.load(); now = datetime.now(timezone.utc)
    for s in q["shorts"].values():
        if s["status"] != "approved" or not s["posted"] or s.get("long"): continue
        missing = [p for p in PLATFORMS if p not in s["posted"]]
        tries = s.setdefault("retries", {})
        missing = [p for p in missing if tries.get(p, {}).get("n", 0) < 4 and
                   now - datetime.fromisoformat(tries.get(p, {}).get("at", "2000-01-01T00:00:00+00:00")) > timedelta(hours=3)]
        if not missing: continue
        tmp = Path(tempfile.mkdtemp()) / "short.mp4"; fetch_video(s, tmp)
        for p in missing:
            t = tries.setdefault(p, {"n": 0}); t["n"] += 1; t["at"] = now.isoformat()
            try:
                s["posted"][p] = {"url": post_once(p, s, tmp), "at": now.isoformat()}
                review.tell(f"📤 <b>{s['title']}</b> (late)\n{p}: {s['posted'][p]['url']}")
            except Exception as e:
                s.setdefault("errors", {})[p] = str(e)[:500]
                if t["n"] >= 4: review.tell(f"⚠️ Gave up posting <b>{s['title']}</b> to {p}: {str(e)[:200]}")
            review.save(q)
        if all(p in s["posted"] for p in PLATFORMS): s["status"] = "posted"
        review.save(q)
        return          # one short per loop, so slots are never delayed


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
