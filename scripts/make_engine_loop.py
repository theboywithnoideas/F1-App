"""Cuts a seamless engine loop from a recording (run inside Blender, which can decode mp3 via `aud`).

blender -b -P scripts/make_engine_loop.py -- <in.mp3> <out.wav> <start_s> <end_s> [xfade_s]
"""
import sys
import wave

import aud
import numpy as np

src, out, a, b = sys.argv[sys.argv.index("--") + 1:][:4]
xf = float(sys.argv[sys.argv.index("--") + 5]) if len(sys.argv) > sys.argv.index("--") + 5 else 0.2
a, b = float(a), float(b)
RATE = 22050

snd = aud.Sound(src).resample(RATE, aud.RATE_22050 if hasattr(aud, "RATE_22050") else False)
data = np.asarray(snd.data(), dtype=np.float32)
mono = data.mean(axis=1) if data.ndim == 2 else data
i0, i1, X = int(a * RATE), int(b * RATE), int(xf * RATE)
seg = mono[i0:i1 + X].copy()
L = len(seg) - X
loop = seg[:L].copy()
w = np.linspace(0, 1, X, dtype=np.float32)
loop[:X] = seg[:X] * w + seg[L:L + X] * (1 - w)      # end flows into the start
loop -= loop.mean()
loop /= max(1e-6, np.abs(loop).max()) / 0.9
pcm = (loop * 32767).astype("<i2").tobytes()
with wave.open(out, "wb") as f:
    f.setnchannels(1)
    f.setsampwidth(2)
    f.setframerate(RATE)
    f.writeframes(pcm)
print("LOOP", out, round(L / RATE, 3), "s")
