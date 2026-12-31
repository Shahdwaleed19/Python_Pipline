"""Render promo/video.html to an MP4 for LinkedIn (1080x1350 4:5 feed post, 30 fps, H.264 + AAC).

    python promo/render.py <playwright_dir> <ffmpeg_exe>            full video
    python promo/render.py <playwright_dir> <ffmpeg_exe> 1 9.5 14   stills at those seconds

The page draws any moment with render(t), so frames are rendered one by one
(no screen recording, no dropped frames) and piped to ffmpeg as JPEGs. The
soundtrack is synthesized here from the page's own timeline (hits, risers,
ticks), so picture and sound stay in sync.
"""

import base64
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
FPS = 30
SR = 48000


def open_page(p):
    browser = p.chromium.launch(channel="chrome")
    page = browser.new_page(viewport={"width": 1080, "height": 1350})
    page.goto((HERE / "video.html").as_uri() + "?render=1")
    page.wait_for_function("window.ready !== undefined")
    page.evaluate("window.ready")
    return browser, page


def frame(page, t, quality=0.93):
    url = page.evaluate(f"(render({t}), document.getElementById('c').toDataURL('image/jpeg', {quality}))")
    return base64.b64decode(url.split(",", 1)[1])


# ---------- sound design ----------

def soundtrack(tl: dict) -> np.ndarray:
    dur = tl["duration"]
    n = int(dur * SR)
    t = np.arange(n) / SR
    rnd = np.random.default_rng(11)
    out = np.zeros(n)

    def lowpass(x, a):
        y = np.empty_like(x)
        acc = 0.0
        for i in range(len(x)):  # one-pole filter; short buffers only
            acc += a * (x[i] - acc)
            y[i] = acc
        return y

    # drone: two detuned low sines + a fifth, swelling in and out
    swell = np.clip(t / 3.0, 0, 1) * np.clip((dur - t) / 2.0, 0, 1)
    drone = (np.sin(2 * np.pi * 55 * t) + 0.7 * np.sin(2 * np.pi * 55.4 * t)
             + 0.35 * np.sin(2 * np.pi * 82.4 * t)) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.11 * t))
    out += 0.05 * drone * swell
    # pulse: a soft low heartbeat every beat (100 bpm), after the intro
    beat = 60 / 100
    for bt in np.arange(3.6, dur - 1.5, beat):
        i = int(bt * SR)
        k = np.arange(int(0.18 * SR))
        env = np.exp(-k / SR * 22)
        out[i:i + len(k)] += 0.12 * np.sin(2 * np.pi * (48 + 30 * env) * k / SR) * env

    # hits: sub drop + noise burst
    gains = {"soft": 0.25, "mid": 0.45, "big": 0.7, "huge": 1.0}
    for h in tl["hits"]:
        i = int(h["t"] * SR)
        g = gains[h["kind"]]
        L = int(1.6 * SR)
        k = np.arange(L) / SR
        f = 38 + 90 * np.exp(-k * 9)
        sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-k * 2.6)
        burst = lowpass(rnd.standard_normal(int(0.35 * SR)), 0.08) * np.exp(-np.arange(int(0.35 * SR)) / SR * 14)
        seg = out[i:i + L]
        seg += g * 0.9 * sub[:len(seg)]
        seg[:len(burst)] += g * 0.5 * burst[:len(seg)]

    # risers: noise swelling into the hit, brighter as it rises
    for rt in tl["risers"]:
        L = int(1.4 * SR)
        i = int(rt * SR) - L
        noise = rnd.standard_normal(L)
        bright = lowpass(noise, 0.02) * 0.6 + lowpass(noise, 0.25) * np.linspace(0, 1, L) ** 2
        env = np.linspace(0, 1, L) ** 3
        tone = np.sin(2 * np.pi * np.cumsum(np.linspace(180, 720, L)) / SR) * 0.15
        out[i:i + L] += 0.35 * (bright + tone) * env

    # ticks while numbers count
    for a, b in tl["ticks"]:
        tt = a
        while tt < b:
            i = int(tt * SR)
            k = np.arange(int(0.012 * SR))
            out[i:i + len(k)] += 0.12 * np.sin(2 * np.pi * 2400 * k / SR) * np.exp(-k / SR * 400)
            p = (tt - a) / (b - a)
            tt += 0.09 - 0.05 * p  # speeds up

    # soft clip + normalize, then a little stereo width from a short delay
    out = np.tanh(out * 1.6)
    out /= np.max(np.abs(out)) + 1e-9
    out *= 0.89
    d = int(0.011 * SR)
    right = np.concatenate([np.zeros(d), out[:-d]])
    return np.stack([out, 0.85 * out + 0.15 * right], axis=1)


def write_wav(path: Path, stereo: np.ndarray) -> None:
    pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def main():
    sys.path.insert(0, sys.argv[1])
    ffmpeg = sys.argv[2]
    stills = [float(x) for x in sys.argv[3:] if x != "thumb"]
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser, page = open_page(p)
        if sys.argv[3:] == ["thumb"]:
            url = page.evaluate("(renderThumb(), document.getElementById('c').toDataURL('image/png'))")
            png = HERE / "seismic_2026_thumbnail.png"
            png.write_bytes(base64.b64decode(url.split(",", 1)[1]))
            url = page.evaluate("document.getElementById('c').toDataURL('image/jpeg', 0.92)")
            (HERE / "seismic_2026_thumbnail.jpg").write_bytes(base64.b64decode(url.split(",", 1)[1]))
            print("thumbnail:", png)
            browser.close()
            return
        if stills:
            out = HERE / "stills"
            out.mkdir(exist_ok=True)
            for t in stills:
                (out / f"t{t:05.2f}.jpg").write_bytes(frame(page, t))
            print("stills in", out)
            browser.close()
            return

        tl = page.evaluate("window.TIMELINE")
        build = HERE / "build"
        build.mkdir(exist_ok=True)
        wav = build / "sound.wav"
        write_wav(wav, soundtrack(tl))
        silent = build / "video_silent.mp4"
        n = int(round(tl["duration"] * FPS))
        enc = subprocess.Popen(
            [ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg",
             "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(silent)],
            stdin=subprocess.PIPE,
        )
        for i in range(n):
            enc.stdin.write(frame(page, i / FPS))
            if i % 150 == 0:
                print(f"frame {i}/{n}", flush=True)
        enc.stdin.close()
        enc.wait()
        browser.close()

    final = HERE / "seismic_2026_promo.mp4"
    subprocess.run(
        # JPEG frames are full-range; convert to standard TV-range BT.709 so
        # LinkedIn and phone players show the colors as rendered
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(silent), "-i", str(wav),
         "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "slow",
         "-crf", "18", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-color_range", "tv", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
         str(final)],
        check=True,
    )
    print("done:", final, f"{final.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
