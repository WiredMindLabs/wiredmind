"""Sound for a short: synthesised SFX, voice processing, CC0 music bed with ducking, loudness to -14 LUFS (the Shorts/Reels norm)."""
import hashlib, subprocess, tempfile
from pathlib import Path
import numpy as np, soundfile as sf, pyloudnorm as pyln

SR = 48000
HERE = Path(__file__).parent
MUSIC = sorted((HERE / "assets" / "music").glob("*.mp3"))
rng = np.random.default_rng(7)


def _env(n, a, r):
    e = np.ones(n); a = min(n, int(a * SR)); r = min(n - a, int(r * SR))
    if a: e[:a] = np.linspace(0, 1, a)
    if r: e[-r:] = np.linspace(1, 0, r) ** 2
    return e


def _lp(x, cut):                     # one-pole low-pass, cut may vary per sample
    y = np.empty_like(x); s = 0.0; c = np.broadcast_to(cut, x.shape)
    k = 1 - np.exp(-2 * np.pi * c / SR)
    for i in range(len(x)): s += k[i] * (x[i] - s); y[i] = s
    return y


def whoosh(d=0.55):
    n = int(d * SR); t = np.linspace(0, 1, n)
    sweep = 300 + 5200 * np.sin(np.pi * t) ** 2
    x = _lp(rng.standard_normal(n), sweep)
    return x * np.sin(np.pi * t) ** 1.5 * 0.9


def pop(f=880):
    n = int(0.12 * SR); t = np.arange(n) / SR
    fr = f * (1 + 0.8 * np.exp(-t * 60))
    return np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-t * 38) * 0.7


def ding(f=1318.5):
    n = int(1.1 * SR); t = np.arange(n) / SR
    x = sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * k) for a, m, k in [(1, 1, 4), (.45, 2.76, 7), (.25, 5.4, 11), (.12, 8.9, 16)])
    return x * _env(n, .003, .3) * 0.45


def boom():
    n = int(1.4 * SR); t = np.arange(n) / SR
    sub = np.sin(2 * np.pi * np.cumsum(38 + 60 * np.exp(-t * 9)) / SR) * np.exp(-t * 3.2)
    hit = _lp(rng.standard_normal(n), 2400) * np.exp(-t * 14) * .5
    return (sub + hit) * 0.8


def riser(d=1.0):
    n = int(d * SR); t = np.linspace(0, 1, n)
    return _lp(rng.standard_normal(n), 400 + 7000 * t ** 2) * t ** 2.2 * 0.5


def sfx_track(events, total):
    out = np.zeros(int(total * SR) + SR)
    make = {"whoosh": whoosh, "pop": pop, "pop2": lambda: pop(1175), "ding": ding, "boom": boom, "riser": riser}
    for t, kind, gain in events:
        s = make[kind](); i = max(0, int(t * SR)); j = min(len(out), i + len(s))
        out[i:j] += s[: j - i] * gain
    return out[: int(total * SR)]


def ffmpeg(*a):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *a], check=True)


def load(path, filt=None):
    tmp = Path(tempfile.mkdtemp()) / "a.wav"
    ffmpeg("-i", str(path), *(["-af", filt] if filt else []), "-ac", "1", "-ar", str(SR), "-c:a", "pcm_f32le", str(tmp))
    x, _ = sf.read(tmp, dtype="float64"); return x


VOICE_FX = ("highpass=f=85,equalizer=f=220:t=q:w=1:g=-2.5,equalizer=f=3200:t=q:w=1.3:g=4.5,equalizer=f=8500:t=q:w=1:g=2.5,"
            "acompressor=threshold=-22dB:ratio=4:attack=4:release=90:makeup=5dB,alimiter=limit=0.95")


def pick_music(key, total):
    """Same short -> same track; the start point is the first stretch at full energy, so no quiet intro."""
    track = MUSIC[int(hashlib.md5(key.encode()).hexdigest(), 16) % len(MUSIC)]
    m = load(track)
    win = SR // 2; e = np.cumsum(m ** 2); rms = np.sqrt(np.maximum(0, (e[win::win] - e[:-win:win][:len(e[win::win])]) / win))   # running sum, O(n)
    ok = np.where(rms > np.median(rms) * 0.9)[0]
    start = ok[0] * win if len(ok) else 0
    body = m[start:]
    need = int(total * SR)
    if len(body) < need:                 # long videos: loop the track with a 2 s crossfade at each seam
        xf = 2 * SR; out = body.copy()
        while len(out) < need:
            ramp = np.linspace(0, 1, xf)
            out[-xf:] = out[-xf:] * (1 - ramp) + m[start:start + xf] * ramp
            out = np.concatenate([out, m[start + xf:]])
        body = out
    seg = body[:need]
    return seg, track.name


def mix(voice_wav, events, total, key, out_wav):
    n = int(total * SR)
    v = load(voice_wav, VOICE_FX)[:n]; v = np.pad(v, (0, n - len(v)))
    music, name = pick_music(key, total)
    # duck the music under the voice: fast attack, slow release envelope
    env = np.abs(v); k = int(0.03 * SR); c = np.concatenate([[0], np.cumsum(env)]); env = np.pad((c[k:] - c[:-k]) / k, (k // 2, k - 1 - k // 2), mode="edge")   # moving average, O(n)
    rel = np.empty_like(env); s = 0.0; a_up, a_dn = 1 - np.exp(-1 / (0.01 * SR)), 1 - np.exp(-1 / (0.35 * SR))
    for i, e in enumerate(env): s += (a_up if e > s else a_dn) * (e - s); rel[i] = s
    talk = np.clip(rel / (np.percentile(rel, 90) + 1e-9), 0, 1)
    meter = pyln.Meter(SR)
    music *= 10 ** ((-14 - meter.integrated_loudness(music)) / 20)        # music level-matched, then sat under the voice
    gain = 10 ** ((-17 - 7 * talk) / 20)                                 # -17 dB in gaps, -24 dB under speech
    fade = np.minimum(1, np.minimum(np.arange(n) / (0.4 * SR), (n - np.arange(n)) / (1.8 * SR)))
    sfx = sfx_track(events, total)
    y = v + music * gain * fade + sfx * 0.55
    y *= 10 ** ((-14 - meter.integrated_loudness(y)) / 20)
    for _ in range(3):      # soft-knee limiter above 0.7 (ceiling about -1 dBFS), then re-level; quiet parts are untouched
        m = np.abs(y) > 0.7
        y[m] = np.sign(y[m]) * (0.7 + 0.19 * np.tanh((np.abs(y[m]) - 0.7) / 0.19))
        y *= 10 ** ((-14 - meter.integrated_loudness(y)) / 20)
    m = np.abs(y) > 0.7
    y[m] = np.sign(y[m]) * (0.7 + 0.19 * np.tanh((np.abs(y[m]) - 0.7) / 0.19))
    sf.write(out_wav, np.stack([y, y], 1).astype(np.float32), SR)
    return name, round(meter.integrated_loudness(y), 1)
