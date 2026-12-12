"""Video pipeline: Ken Burns segments + crossfades + ASS captions + music + voiceover.
Ports the proven hippo-short assembly into a reusable renderer."""
import os, re, shutil, subprocess, wave, json, hashlib, math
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


def _speech_words(narration: str | None, scene_texts: list[str], vo_dur: float):
    """Use speech timestamps only when they match BOTH the audio file and scene text."""
    if not narration: return None
    try:
        sidecar = narration + '.words.json'
        if os.path.getsize(sidecar) > 2_000_000: return None
        with open(sidecar, encoding='utf-8') as f: data = json.load(f)
        hasher = hashlib.sha256()
        with open(narration, 'rb') as f:
            for chunk in iter(lambda: f.read(1024*1024), b''): hasher.update(chunk)
        if data.get('version') != 1 or hasher.hexdigest() != data.get('audio_sha256'): return None
        words = data['words']
        if not isinstance(words,list) or not 0 < len(words) <= 10000: return None
        previous = -1.0
        for w in words:
            start, duration = float(w['start']), float(w['duration'])
            if not all(map(math.isfinite,(start,duration))) or start < previous or duration <= 0 or start+duration > vo_dur+1: return None
            if not isinstance(w['text'],str) or len(w['text']) > 200: return None
            previous = start
        # Punctuation differs across TTS services; compare alphanumeric characters.
        norm = lambda x: ''.join(c.casefold() for c in x if c.isalnum())
        if norm(' '.join(scene_texts)) != norm(' '.join(w['text'] for w in words)): return None
        # Only use boundaries when one whitespace token corresponds to one TTS word.
        text_words = ' '.join(scene_texts).split()
        if len(text_words) != len(words) or any(norm(t) != norm(w['text']) for t,w in zip(text_words,words)):
            return None
        return words
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def caption_events(scene_texts, vo_dur, vo_delay, words=None):
    chunks = []
    offset = 0
    for text in scene_texts:
        items = text.split()
        for i in range(0, len(items), 5):
            part = items[i:i+5]
            chunks.append((" ".join(part), offset+i, len(part)))
        offset += len(items)
    if not chunks: return []
    events = []
    cursor = vo_delay
    for text, start_index, count in chunks:
        if words:
            start = vo_delay + float(words[start_index]['start'])
            last = words[start_index+count-1]
            end = vo_delay + float(last['start']) + float(last['duration'])
        else:
            start = cursor; end = start + count / offset * vo_dur; cursor = end
        events.append((start, end, text))
    return events


def write_captions(ass_path: str, scene_texts: list[str], vo_dur: float,
                   vo_delay: float, W: int, H: int, style: str = "bold", words=None,
                   srt_path=None) -> int:
    events = caption_events(scene_texts, vo_dur, vo_delay, words)
    if not events: return 0
    styles = {"bold": (0.061, 5, 2), "clean": (0.047, 3, 1), "cinematic": (0.053, 4, 2)}
    if style not in styles: raise ValueError("caption_style must be bold, clean or cinematic")
    size, outline, shadow = styles[style]
    margin=max(8,int(W*.055))
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 0", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,DejaVu Sans,{int(W*size)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,0,0,1,{outline},{shadow},2,{margin},{margin},{int(H*0.177)},1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    def srt_time(t):
        ms = max(0,round(t*1000)); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); sec,ms=divmod(ms,1000)
        return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"
    subtitles=[]
    for i,(start,end,text) in enumerate(events,1):
        safe = text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
        lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{safe}")
        subtitles.append(f"{i}\n{srt_time(start)} --> {srt_time(end)}\n{text}\n")
    with open(ass_path, "w", encoding='utf-8') as f: f.write("\n".join(lines))
    if srt_path:
        with open(srt_path, "w", encoding='utf-8') as f: f.write("\n".join(subtitles))
    return len(events)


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

    timed_words = _speech_words(narration, scene_texts, vo_dur)
    n = len(images)
    sum_needed = L + (n - 1) * transition
    weights = [max(1, len((scene_texts[i] if i < len(scene_texts) else "").split()))
               for i in range(n)]
    if sum(weights) <= 0:
        weights = [1] * n
    frames = [max(2, int(round(sum_needed * w / sum(weights) * fps))) for w in weights]
    durs = [f / fps for f in frames]
    scene_timing = "estimated from word counts"
    if timed_words and len(scene_texts) == n and n > 1 and all(t.split() for t in scene_texts):
        # Place each crossfade halfway through the natural pause at a scene boundary.
        indexes, position = [], 0
        for text in scene_texts[:-1]:
            position += len(text.split())
            indexes.append(position)
        centers = []
        for idx in indexes:
            prev, nxt = timed_words[idx-1], timed_words[idx]
            centers.append(vo_delay + (float(prev['start']) + float(prev['duration']) + float(nxt['start'])) / 2)
        offsets_target = [center - transition/2 for center in centers]
        if (offsets_target[0] > 0.15 and offsets_target[-1] + transition < L - .15 and
                all(b-a > transition + .15 for a,b in zip(offsets_target, offsets_target[1:]))):
            lengths = [offsets_target[0] + transition]
            lengths.extend(b-a+transition for a,b in zip(offsets_target, offsets_target[1:]))
            lengths.append(L-offsets_target[-1])
            frames = [max(2,int(round(length*fps))) for length in lengths]
            durs = [f/fps for f in frames]
            scene_timing = "speech word boundaries"

    # captions
    ass_path = os.path.join(workdir, "captions.ass")
    srt_path = os.path.join(workdir, "captions.srt")
    final_srt = os.path.splitext(out_path)[0] + ".srt"
    cap_chunks = 0
    if captions and scene_texts:
        if narration:
            cap_chunks = write_captions(ass_path, scene_texts, vo_dur, vo_delay, width, height, caption_style, timed_words, srt_path)
        else:
            cap_chunks = write_captions(ass_path, scene_texts, max(0.1, L - 0.4), 0.2, width, height, caption_style, None, srt_path)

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
    if cap_chunks:
        # Publish only after the render succeeds; never expose a half-written SRT.
        tmp_srt = final_srt + '.tmp'
        shutil.copyfile(srt_path, tmp_srt)
        os.replace(tmp_srt, final_srt)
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
    if cap_chunks:
        # Publish only after the render succeeds; never expose a half-written SRT.
        tmp_srt = final_srt + '.tmp'
        shutil.copyfile(srt_path, tmp_srt)
        os.replace(tmp_srt, final_srt)
    for s in segs:
        try:
            os.remove(s)
        except OSError:
            pass
    return {"file": out_path, "duration_sec": round(L, 2), "scenes": n,
            "resolution": f"{width}x{height}", "captions": cap_chunks,
            "low_memory": low_mem, "caption_style": caption_style, "motion": motion,
            "caption_timing": ("speech word boundaries" if timed_words else "estimated from word counts") if cap_chunks else "none",
            "subtitle_file": final_srt if cap_chunks else None,
            "scene_timing": scene_timing, "narration_included": bool(narration), "music_included": bool(music)}
