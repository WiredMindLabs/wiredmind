"""Render one short: python render.py shorts/<id>.json  ->  out/<id>/short.mp4 (+ voice.wav, meta.json)
Voice: Kokoro TTS, one clip per beat, word times from Kokoro's own token timestamps.
Picture: stage/stage.html in headless Edge/Chrome, rendered frame by frame (deterministic), piped into ffmpeg."""
import asyncio, base64, functools, http.server, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.request
from pathlib import Path
import numpy as np, soundfile as sf

HERE = Path(__file__).parent
IOTV = Path(os.environ.get("IOTV_REPO", str(Path(__file__).parent / "iotv")))
IOTV_RAW = "https://raw.githubusercontent.com/JSA-Masterchief/iot-visualized/main/"
SITE = "https://jsa-masterchief.github.io/iot-visualized/"
FPS, SR, GAP, LEAD, TAIL = 30, 24000, 0.14, 0.25, 1.6
# one encode that every platform accepts: H.264 High 4.1, yuv420p, 30 fps, closed 2 s GOP, bitrate capped well under IG/X limits
VENC = ["-c:v", "libx264", "-profile:v", "high", "-level:v", "4.1", "-preset", "medium", "-crf", "19", "-maxrate", "10M", "-bufsize", "20M",
        "-pix_fmt", "yuv420p", "-color_range", "tv", "-r", str(FPS), "-g", str(FPS * 2), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
AENC = ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
BROWSERS = [os.environ.get("BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"]


def repo_json(rel):
    p = IOTV / rel
    if p.exists(): return json.loads(p.read_text(encoding="utf-8"))
    return json.load(urllib.request.urlopen(IOTV_RAW + rel))


# words the voice mispronounces, spelled the way they should sound (the captions keep the real spelling)
SAY_AS = [(r"\bkilohms?\b", lambda m: "kilo ohms" if m.group(0).endswith("s") else "kilo ohm"),
          (r"\bmegohms?\b", lambda m: "mega ohms" if m.group(0).endswith("s") else "mega ohm"),
          (r"\bkilohertz\b", lambda m: "kilo hertz")]


def say_as(text):
    for pat, rep in SAY_AS: text = re.sub(pat, rep, text, flags=re.I)
    return text


def voice(spec, out):
    from kokoro import KPipeline
    pipe = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
    audio, tl, t = [np.zeros(int(LEAD * SR), np.float32)], [], LEAD
    for b in spec["beats"]:
        clips, spoken = [], []
        for res in pipe(say_as(b["say"]), voice=spec.get("voice", "am_michael"), speed=spec.get("speed", 1.08)):
            off = sum(len(c) for c in clips) / SR
            clips.append(res.audio.numpy())
            for tok in res.tokens or []:
                if re.search(r"\w", tok.text) and tok.start_ts is not None:
                    spoken.append((tok.text, t + off + tok.start_ts, t + off + (tok.end_ts or tok.start_ts + .2)))
        a = np.concatenate(clips); dur = len(a) / SR
        shown = b.get("show", b["say"]).split()
        if len(shown) == len(spoken):
            words = [{"w": w, "t0": s[1], "t1": s[2]} for w, s in zip(shown, spoken)]
        else:        # different wording on screen ("3.3 V" for "three point three volts"): spread by length over the speech span
            s0, s1 = (spoken[0][1], spoken[-1][2]) if spoken else (t, t + dur)
            wt = [len(w) + 2 for w in shown]; acc, words = s0, []
            for w, k in zip(shown, wt):
                d = (s1 - s0) * k / sum(wt); words.append({"w": w, "t0": acc, "t1": acc + d}); acc += d
        tl.append({"start": t, "end": t + dur, "words": words})
        audio += [a, np.zeros(int(GAP * SR), np.float32)]; t += dur + GAP
    audio.append(np.zeros(int(TAIL * SR), np.float32))
    tl[-1]["end"] += TAIL
    sf.write(out, np.concatenate(audio), SR)
    return tl, t + TAIL


class CDP:
    def __init__(self, root, w=1080, h=1920): self.root, self.w, self.h = root, w, h

    async def __aenter__(self):
        import websockets
        class Q(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a): pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(self.root)))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        self.prof = tempfile.mkdtemp()
        exe = next(b for b in BROWSERS if b and Path(b).exists())
        self.proc = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={self.prof}", "--no-first-run",
                                      "--enable-unsafe-swiftshader", "--hide-scrollbars", "--mute-audio", *(["--use-angle=swiftshader", "--use-gl=angle"] if os.environ.get("SWIFTSHADER") else []), "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(80):
            try: tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json")); break
            except Exception: time.sleep(.25)
        self.ws = await websockets.connect([t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"], max_size=500_000_000)
        self.n, self.pending, self.logs = 0, {}, []
        self.reader = asyncio.create_task(self._read())
        await self.cmd("Runtime.enable"); await self.cmd("Page.enable")
        await self.cmd("Emulation.setDeviceMetricsOverride", width=self.w, height=self.h, deviceScaleFactor=1, mobile=False)
        return self

    async def _read(self):
        async for msg in self.ws:
            r = json.loads(msg)
            if "id" in r and r["id"] in self.pending: self.pending.pop(r["id"]).set_result(r)
            elif r.get("method") == "Runtime.exceptionThrown": self.logs.append(str(r["params"]["exceptionDetails"])[:400])
            elif r.get("method") == "Runtime.consoleAPICalled": self.logs.append(" ".join(str(a.get("value", a.get("description", ""))) for a in r["params"]["args"])[:300])

    async def cmd(self, m, **pa):
        self.n += 1; i = self.n; fut = asyncio.get_event_loop().create_future(); self.pending[i] = fut
        await self.ws.send(json.dumps({"id": i, "method": m, "params": pa}))
        r = await asyncio.wait_for(fut, 120)
        if "error" in r: raise RuntimeError(m + ": " + json.dumps(r["error"]))
        return r.get("result", {})

    async def ev(self, js):
        r = await self.cmd("Runtime.evaluate", expression=js, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r: raise RuntimeError(json.dumps(r["exceptionDetails"])[:600] + "\n" + "\n".join(self.logs[-5:]))
        return r["result"].get("value")

    async def __aexit__(self, *a):
        try: await self.ws.close()
        except Exception: pass
        self.proc.kill(); self.proc.wait(); self.srv.shutdown()
        shutil.rmtree(self.prof, ignore_errors=True)


async def frames(spec, tl, total, comp, mp4, wav, only=None, rng=None):
    wide = spec.get("aspect") == "16:9"
    if spec.get("kind") == "eng":
        m = json.loads((HERE / "data" / "eng_models.json").read_text(encoding="utf-8"))[spec["model"]]
        S, page = {"spec": spec, "tl": tl, "total": total, "model": {"url": m["url"], "rig": m.get("rig", {})},
                   "fast": bool(os.environ.get("CI") or os.environ.get("FAST")), "opts": json.loads(os.environ.get("OPTS", "{}"))}, "eng.html"
    elif spec.get("kind") == "studio":        # flagship, hand-built videos (stage/studio.html)
        S, page = {"spec": spec, "tl": tl, "total": total, "modelUrl": f"{SITE}components/{spec['part']}/model.glb",
                   "fast": bool(os.environ.get("CI") or os.environ.get("FAST"))}, "studio.html"
    else:
        S, page = {"spec": spec, "tl": tl, "total": total, "pins": comp["pins"], "camera": comp.get("camera"),
                   "modelUrl": f"{SITE}components/{spec['part']}/model.glb"}, "stage.html"
    async with CDP(HERE / "stage", *((1920, 1080) if wide else (1080, 1920))) as c:
        await c.cmd("Page.navigate", url=f"http://127.0.0.1:{c.srv.server_address[1]}/{page}")
        url = f"http://127.0.0.1:{c.srv.server_address[1]}/{page}"
        for attempt in range(3):            # the page pulls three.js and fonts from a CDN; a slow network once left a render machine without it
            ok = False
            for _ in range(360):
                await asyncio.sleep(.25)
                try:
                    if await c.ev("document.title") == "stage-ready" and await c.ev("typeof window.boot") == "function": ok = True; break
                except Exception: pass
            if ok: break
            print(f"  stage not ready after 90 s, reloading (attempt {attempt + 2})", flush=True)
            await c.cmd("Page.navigate", url=url)
        print("stage:", await c.ev(f"boot({json.dumps(S)})"))
        if only is not None:        # stills for checking the layout
            for t in only:
                await c.ev(f"seek({t})")
                shot = await c.cmd("Page.captureScreenshot", format="png")
                (mp4.parent / f"still_{t:05.1f}.png").write_bytes(base64.b64decode(shot["data"]))
            return
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                               "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p", *VENC, "-an", str(mp4)], stdin=subprocess.PIPE)
        n, t0 = int(total * FPS), time.time()
        a, b = rng or (0, n)
        for i in range(a, min(b, n)):
            await c.ev(f"seek({i / FPS})")
            shot = await c.cmd("Page.captureScreenshot", format="jpeg", quality=92)
            ff.stdin.write(base64.b64decode(shot["data"]))
            if i % 150 == 0: print(f"  frame {i}/{n}  {time.time() - t0:.0f}s", flush=True)
        ff.stdin.close(); ff.wait()
        if ff.returncode: raise SystemExit("ffmpeg failed")


def sfx_events(spec, tl):
    ev, prev = [(0.05, "boom", .7)], None
    for i, (b, T) in enumerate(zip(spec["beats"], tl)):
        cam = json.dumps(b.get("cam") or [a for a in b.get("do") or [] if "cam" in a], sort_keys=True)
        acts = {k for a in b.get("do") or [] for k in a}
        if acts & {"lift", "drop"} and i: ev.append((T["start"] + .1, "boom", .9))
        if "explode" in acts and i: ev.append((T["start"], "riser", .5))
        pin, ppin = (b.get("cam") or {}).get("pin"), (spec["beats"][i - 1].get("cam") or {}).get("pin") if i else None
        if i and cam != prev and not b.get("end"): ev.append((T["start"] - .12, "whoosh", .8 if pin != ppin else .45))
        if pin and pin != ppin: ev.append((T["start"] + .5, "ding", .8))
        for k, _ in enumerate(b.get("cards") or []): ev.append((T["start"] + .35 + k * .18, "pop" if k % 2 == 0 else "pop2", .7))
        if b.get("end"): ev += [(T["start"] - .9, "riser", .8), (T["start"], "boom", 1.0)]
        prev = cam
    return ev


def main():
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = HERE / "out" / spec["id"]; out.mkdir(parents=True, exist_ok=True)
    (out / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
    comp = repo_json(f"components/{spec['part']}/component.json") if spec.get("kind") != "eng" else {"pins": []}
    pins = {p["id"] for p in comp["pins"]}
    for b in spec["beats"] if spec.get("kind") != "eng" else []:
        p = (b.get("cam") or {}).get("pin")
        if p and p not in pins: raise SystemExit(f"unknown pin {p}")
    wav = out / "voice.wav"
    cache = out / "timeline.json"
    says = [b.get("say") for b in spec["beats"]]          # the voice depends only on the words, not on the animation
    if cache.exists() and [b.get("say") for b in json.loads(cache.read_text())["beats"]] == says:
        d = json.loads(cache.read_text()); tl, total = d["tl"], d["total"]
    else:
        tl, total = voice(spec, wav)
        cache.write_text(json.dumps({"beats": spec["beats"], "tl": tl, "total": total}))
    print(f"voice: {total:.1f}s, {len(tl)} beats")
    stills = os.environ.get("STILLS")
    if os.environ.get("CHUNK"):             # parallel render: this machine draws frames [i*N/n, (i+1)*N/n) only
        i, k = map(int, os.environ["CHUNK"].split("/")); n = int(total * FPS)
        asyncio.run(frames(spec, tl, total, comp, out / f"part_{i:02d}.mp4", wav, rng=(n * i // k, n * (i + 1) // k))); return
    if os.environ.get("MERGE"):             # stitch the parts (same encoder settings, each starts on a keyframe) and finish as usual
        parts = sorted(out.glob("part_*.mp4")); lst = out / "parts.txt"
        lst.write_text("".join("file '" + p.name + "'" + chr(10) for p in parts))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out / "short.mp4")], check=True)
    else:
        asyncio.run(frames(spec, tl, total, comp, out / "short.mp4", wav, [float(x) for x in stills.split(",")] if stills else None))
    if stills: return
    import audio, specs
    mixwav = out / "mix.wav"
    track, lufs = audio.mix(wav, sfx_events(spec, tl), total, spec["id"], mixwav)
    print(f"audio: music '{track}', {lufs} LUFS")
    video = out / "short.mp4"; tmp = out / "video_only.mp4"; video.replace(tmp)
    audio.ffmpeg("-i", str(tmp), "-i", str(mixwav), "-map", "0:v", "-map", "1:a", "-c:v", "copy", *AENC, "-shortest", "-movflags", "+faststart", str(video))
    if spec.get("long"):
        prev = out / "preview.mp4"      # what Telegram shows you; the full file goes to YouTube as private
        audio.ffmpeg("-i", str(video), "-vf", "scale=640:360", "-c:v", "libx264", "-crf", "30", "-preset", "fast", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(prev))
        (out / "meta.json").write_text(json.dumps({"id": spec["id"], "title": spec.get("title"), "music": track, "duration": round(total, 2), "long": True,
                                                   "files": {"youtube": "short.mp4", "preview": "preview.mp4"}}, indent=1))
        tmp.unlink(missing_ok=True)
        ok = specs.check(video, ["youtube_long"])
        print("wrote", video, "| platform checks:", "PASS" if ok else "FAIL")
        if not ok: raise SystemExit(1)
        return
    if video.stat().st_size > 19e6:          # Telegram bots can only download files up to 20 MB, and the review copy is the one that gets posted
        kbps = int(18.5e6 * 8 / total / 1000) - 140
        tmp2 = out / "big.mp4"; video.replace(tmp2)
        audio.ffmpeg("-i", str(tmp2), *[a for a in VENC if a not in ("-crf", "19")], "-b:v", f"{kbps}k", *AENC, "-movflags", "+faststart", str(video))
        tmp2.unlink()
    xv = out / "short_x.mp4"      # X's API caps portrait video at 1200x1900, so it gets a 720x1280 copy
    xs = "1280:720" if spec.get("aspect") == "16:9" else "720:1280"
    audio.ffmpeg("-i", str(video), "-vf", f"scale={xs}:flags=lanczos:out_range=tv,format=yuv420p", *VENC, *AENC, "-movflags", "+faststart", str(xv))
    tmp.unlink()
    (out / "meta.json").write_text(json.dumps({"id": spec["id"], "title": spec.get("title"), "music": track, "duration": round(total, 2),
                                               "files": {"youtube": "short.mp4", "instagram": "short.mp4", "x": "short_x.mp4"}}, indent=1))
    ok = specs.check(video, ["youtube", "instagram"]) & specs.check(xv, ["x"])
    print("wrote", video, "and", xv, "| platform checks:", "PASS" if ok else "FAIL")
    if not ok: raise SystemExit(1)


if __name__ == "__main__":
    main()
