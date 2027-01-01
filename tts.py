import sys, numpy as np, soundfile as sf
from kokoro import KPipeline
text, out, voice = open(sys.argv[1], encoding="utf-8").read(), sys.argv[2], (sys.argv[3] if len(sys.argv) > 3 else "am_michael")
pipe = KPipeline(lang_code="a")
chunks = [a for _, _, a in pipe(text, voice=voice, speed=1.08, split_pattern=r"\n+")]
sf.write(out, np.concatenate(chunks), 24000)
print(out, round(sum(len(c) for c in chunks) / 24000, 1), "s")
