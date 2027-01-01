"""Check a rendered file against each platform's published upload rules before it can go into the review queue."""
import json, subprocess
from pathlib import Path

RULES = {   # from YouTube Shorts, Instagram Graph API (Reels) and X media upload docs
    "youtube":   dict(max_s=180, min_s=1, max_w=3840, max_h=3840, max_mb=1000, max_abr=512, max_vbr=50, fps=(1, 60), aspect=(0.5, 0.6)),
    "instagram": dict(max_s=900, min_s=3, max_w=1920, max_h=3840, max_mb=300, max_abr=128, max_vbr=25, fps=(23, 60), aspect=(0.5, 0.6), max_ar=48000),
    "youtube_long": dict(max_s=43200, min_s=60, max_w=3840, max_h=2160, max_mb=5000, max_abr=512, max_vbr=50, fps=(1, 60), aspect=(1.7, 1.8)),
    "x":         dict(max_s=140, min_s=0.5, max_w=1200, max_h=1900, max_mb=512, max_abr=256, max_vbr=25, fps=(1, 60), aspect=(0.5, 0.6)),
}


def moov_first(path):
    with open(path, "rb") as f:
        while True:
            h = f.read(8)
            if len(h) < 8: return False
            size, kind = int.from_bytes(h[:4], "big"), h[4:]
            if kind == b"moov": return True
            if kind == b"mdat": return False
            if size == 1: size = int.from_bytes(f.read(8), "big"); f.seek(size - 16, 1)
            else: f.seek(size - 8, 1)


def check(path, platforms):
    d = json.loads(subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                                  capture_output=True, text=True, check=True).stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video"); a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    dur, mb = float(d["format"]["duration"]), Path(path).stat().st_size / 1e6
    w, h = v["width"], v["height"]; n, dd = map(int, v["r_frame_rate"].split("/")); fps = n / dd
    vbr = int(v.get("bit_rate") or d["format"]["bit_rate"]) / 1e6; abr = int(a["bit_rate"]) / 1e3 if a else 0
    ok = True
    for p in platforms:
        r, bad = RULES[p], []
        if v["codec_name"] != "h264" or v["pix_fmt"] != "yuv420p": bad.append("video must be H.264 yuv420p")
        if not a or a["codec_name"] != "aac": bad.append("audio must be AAC")
        if not r["min_s"] <= dur <= r["max_s"]: bad.append(f"duration {dur:.1f}s")
        if w > r["max_w"] or h > r["max_h"]: bad.append(f"size {w}x{h}")
        if not r["aspect"][0] <= w / h <= r["aspect"][1]: bad.append(f"aspect {w}/{h} is not 9:16")
        if not r["fps"][0] <= fps <= r["fps"][1]: bad.append(f"fps {fps}")
        if mb > r["max_mb"]: bad.append(f"{mb:.0f} MB")
        if vbr > r["max_vbr"]: bad.append(f"video {vbr:.1f} Mbps")
        if abr > r["max_abr"] + 2: bad.append(f"audio {abr:.0f} kbps")
        if a and int(a["sample_rate"]) > r.get("max_ar", 96000): bad.append(f"audio {a['sample_rate']} Hz")
        if not moov_first(path): bad.append("not faststart")
        print(f"  {p:9s} {Path(path).name}: {w}x{h} {fps:.0f}fps {dur:.1f}s {mb:.1f}MB v{vbr:.1f}Mbps a{abr:.0f}k ->", "OK" if not bad else "FAIL: " + "; ".join(bad))
        ok &= not bad
    return ok
