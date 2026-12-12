"""Video pipeline: Ken Burns segments + crossfades + ASS captions + music + voiceover.
Ports the proven hippo-short assembly into a reusable renderer."""
import os, re, shutil, subprocess, wave
import numpy as np

try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = shutil.which("ffmpeg") or "ffmpeg"  # Termux / system ffmpeg fallback


def probe_duration(path: str) -> float:
    p = subprocess.run([FFMPEG, "-i", path],
                       capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", p.stderr)
    if not m:
        raise RuntimeError(f"Cannot read duration of {path}")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def synth_music(path: str, duration: float) -> str:
    """Generate the background bed in bounded chunks, so long videos do not eat RAM."""
    sr = 44100
    n = max(0, int(sr * duration))
    fi, fo = min(int(2 * sr), n // 3), min(int(3 * sr), n // 3)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
        for start in range(0, n, sr):
            idx = np.arange(start, min(n, start + sr), dtype=np.float64)
            t = idx / sr
            drone = (np.sin(2*np.pi*55*t)*.5 + np.sin(2*np.pi*55.4*t)*.5 +
                     np.sin(2*np.pi*110*t)*.22 + np.sin(2*np.pi*82.5*t)*.14)
            pulse_t = np.mod(t, 1.4)
            pulse = np.where(pulse_t < .35, np.exp(-pulse_t*9) *
                             np.sin(2*np.pi*(65-22*pulse_t/.35)*pulse_t), 0.)
            sig = .26 * drone * (.75 + .25*np.sin(2*np.pi*t/9)) + .32*pulse
            if fi: sig *= np.minimum(1., idx/fi)
            if fo: sig *= np.minimum(1., np.maximum(0., (n-1-idx)/fo))
            sig = np.clip(sig,-.95,.95)
            stereo = np.stack([sig,sig*.95],axis=1)
            w.writeframes((stereo*32767).astype('<i2').tobytes())
    return path


def _ts(x: float) -> str:
    h = int(x // 3600)
    m = int((x % 3600) // 60)
    s = x - h * 3600 - m * 60
    return f"{h}:{m:02d}:{s:05.2f}"


def write_captions(ass_path: str, scene_texts: list[str], vo_dur: float,
                   vo_delay: float, W: int, H: int, style: str = "bold") -> int:
    chunks = []
    for t in scene_texts:
        ws = t.split()
        for i in range(0, len(ws), 5):
            chunks.append(" ".join(ws[i:i + 5]))
    if not chunks:
        return 0
    tot = sum(len(c.split()) for c in chunks)
    styles = {"bold": (0.061, 5, 2), "clean": (0.047, 3, 1), "cinematic": (0.053, 4, 2)}
    if style not in styles: raise ValueError("caption_style must be bold, clean or cinematic")
    size, outline, shadow = styles[style]
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 0", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,DejaVu Sans,{int(W*size)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,0,0,1,{outline},{shadow},2,60,60,{int(H*0.177)},1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    t0 = vo_delay
    for c in chunks:
        d = len(c.split()) / tot * vo_dur
        c = c.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        lines.append(f"Dialogue: 0,{_ts(t0)},{_ts(t0 + d)},Cap,,0,0,0,,{c}")
        t0 += d
    with open(ass_path, "w") as f:
        f.write("\n".join(lines))
    return len(chunks)


def _run_ff(cmd, timeout=1800):
    """ffmpeg subprocess: low priority so phones stay responsive; friendly errors."""
    def _nice():
        try:
            os.nice(10)
        except Exception:
            pass
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       preexec_fn=_nice)
    return r


def render(images: list[str], scene_texts: list[str], out_path: str,
           narration: str | None = None, width: int = 1080, height: int = 1920,
           fps: int = 30, transition: float = 0.35, music: bool = True,
           captions: bool = True, workdir: str | None = None,
           threads: int = 2, low_mem: bool = False,
           caption_style: str = "bold", motion: str = "cinematic") -> dict:
    """Ken Burns + crossfade renderer.

    Memory notes (Termux / phones): the old pipeline scaled everything to 2x
    output resolution with a large boxblur (~25 MB/frame buffers) and got
    OOM-killed by Android. This version blurs the background at HALF resolution
    and composes at output resolution (1.12x headroom only when not low_mem),
    which cuts ffmpeg's peak memory roughly 4-6x. `low_mem` also drops to
    lighter presets and fewer threads.
    """
    if not images:
        raise ValueError("render: no images provided")
    if not (160 <= width <= 1920 and 240 <= height <= 1920 and width % 2 == 0 and height % 2 == 0):
        raise ValueError("resolution must be even, width 160–1920 and height 240–1920")
    if not 6 <= fps <= 60: raise ValueError("fps must be 6–60")
    if not 0.05 <= float(transition) <= 1.0: raise ValueError("transition_sec must be between 0.05 and 1.0")
    if motion not in ("cinematic", "gentle", "still"): raise ValueError("motion must be cinematic, gentle or still")
    if caption_style not in ("bold", "clean", "cinematic"): raise ValueError("invalid caption style")
    workdir = workdir or os.path.dirname(os.path.abspath(out_path))
    os.makedirs(workdir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    threads = max(1, int(threads or 2))
    preset_seg = "ultrafast" if low_mem else "veryfast"
    preset_out = "ultrafast" if low_mem else "veryfast"
    zoom = (1.08 if low_mem else 1.12) if motion == "cinematic" else (1.04 if motion == "gentle" else 1.0)
    # compose canvas: tiny headroom above output so zoom-in stays sharp
    cw = width if low_mem else int(width * 1.12)
    ch = height if low_mem else int(height * 1.12)

    vo_delay = 0.4
    if narration and os.path.exists(narration):
        vo_dur = probe_duration(narration)
        L = vo_delay + vo_dur + 1.2
    else:
        narration = None
        vo_dur = 3.2 * len(images)
        L = vo_dur + 0.8

    n = len(images)
    sum_needed = L + (n - 1) * transition
    weights = [max(1, len((scene_texts[i] if i < len(scene_texts) else "").split()))
               for i in range(n)]
    if sum(weights) <= 0:
        weights = [1] * n
    frames = [max(2, int(round(sum_needed * w / sum(weights) * fps))) for w in weights]
    durs = [f / fps for f in frames]

    # captions
    ass_path = os.path.join(workdir, "captions.ass")
    cap_chunks = 0
    if captions and scene_texts:
        if narration:
            cap_chunks = write_captions(ass_path, scene_texts, vo_dur, vo_delay, width, height, caption_style)
        else:
            cap_chunks = write_captions(ass_path, scene_texts, max(0.1, L - 0.4), 0.2, width, height, caption_style)

    # ---- segments: blur bg at half res (cheap), compose at canvas res ----
    segs = []
    for i, (img, F) in enumerate(zip(images, frames)):
        z = f"1.0+{zoom-1:.3f}*on/{F}" if i % 2 == 0 else f"{zoom:.2f}-{zoom-1:.3f}*on/{F}"
        # Alternate left-to-right and right-to-left framing while zooming.
        x = (f"(iw-iw/zoom)*{'on' if i % 2 == 0 else f'({F}-on)'}/{F}"
             if motion == "cinematic" else "iw/2-(iw/zoom/2)")
        fc = (
            "[0:v]split=2[bg][fg];"
            f"[bg]scale={max(2, cw//2)}:{max(2, ch//2)}:force_original_aspect_ratio=increase"
            f":flags=bilinear,crop={max(2, cw//2)}:{max(2, ch//2)},"
            f"boxblur=12:2,scale={cw}:{ch}:flags=bilinear[bgb];"
            f"[fg]scale={cw}:{ch}:force_original_aspect_ratio=decrease:flags=bicubic[fgs];"
            "[bgb][fgs]overlay=(W-w)/2:(H-h)/2:shortest=1:format=auto[comp];"
            f"[comp]zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)'"
            f":d={F}:s={width}x{height}:fps={fps},setsar=1,format=yuv420p[v]"
        )
        seg = os.path.join(workdir, f"seg{i}.mp4")
        r = _run_ff([FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                     "-i", img, "-filter_complex", fc, "-map", "[v]",
                     "-frames:v", str(F), "-c:v", "libx264", "-preset", preset_seg,
                     "-crf", "16", "-threads", str(threads), "-r", str(fps), seg])
        if r.returncode != 0:
            raise RuntimeError(
                f"segment {i} failed: {r.stderr[-500:]}"
                + ("  [phone/Termux tip: enable the wakelock, close other apps, "
                   "and set config 'low_memory': 'on' if this keeps happening]"
                   if not low_mem else ""))
        segs.append(seg)

    # ---- crossfade chain + audio ----
    offsets, run = [], durs[0]
    for j in range(1, n):
        offsets.append(run - transition)
        run = run + durs[j] - transition

    chain, prev = "", "[0:v]"
    for j in range(1, n):
        out = f"[x{j}]"
        chain += (f"{prev}[{j}:v]xfade=transition=fade:duration={transition}"
                  f":offset={offsets[j-1]:.3f}{out};")
        prev = out
    if captions and cap_chunks:
        chain += f"{prev}ass=filename={ass_path},format=yuv420p[vout];"
    else:
        chain += f"{prev}format=yuv420p[vout];"

    inputs = []
    for s in segs:
        inputs += ["-i", s]
    if narration:
        inputs += ["-i", narration]
        chain += f"[{n}:a]adelay=400:all=1[vo];"
        if music:
            mus = synth_music(os.path.join(workdir, "music.wav"), L)
            inputs += ["-i", mus]
            chain += (f"[{n+1}:a]atrim=0:{L:.3f},asetpts=PTS-STARTPTS,volume=0.30,"
                      f"afade=t=out:st={L-2:.3f}:d=2[mus];")
            chain += "[vo][mus]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[aout]"
        else:
            chain += "[vo]anull[aout]"
    else:
        if music:
            mus = synth_music(os.path.join(workdir, "music.wav"), L)
            inputs += ["-i", mus]
            chain += (f"[{n}:a]atrim=0:{L:.3f},asetpts=PTS-STARTPTS,volume=0.30,"
                      f"afade=t=out:st={L-2:.3f}:d=2[aout]")
        else:
            inputs += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
            chain += f"[{n}:a]atrim=0:{L:.3f},asetpts=PTS-STARTPTS[aout]"

    cmd = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *inputs,
           "-filter_complex", chain,
           "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", preset_out,
           "-crf", "18", "-threads", str(threads), "-r", str(fps),
           "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", "-t", f"{L:.3f}", out_path]
    r = _run_ff(cmd)
    if r.returncode != 0:
        raise RuntimeError(
            f"final mux failed: {r.stderr[-800:]}"
            + ("  [phone/Termux tip: enable the wakelock and close other apps]"
               if not low_mem else ""))
    for s in segs:
        try:
            os.remove(s)
        except OSError:
            pass
    return {"file": out_path, "duration_sec": round(L, 2), "scenes": n,
            "resolution": f"{width}x{height}", "captions": cap_chunks,
            "low_memory": low_mem, "caption_style": caption_style, "motion": motion,
            "caption_timing": "estimated from word counts" if cap_chunks else "none",
            "narration_included": bool(narration), "music_included": bool(music)}
