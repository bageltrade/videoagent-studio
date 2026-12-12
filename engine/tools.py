"""Tool schemas and executor for the VideoAgent engine."""
import ast, base64, io, json, math, os, re, shlex, shutil, subprocess, sys, time
import urllib.parse, zipfile
from datetime import datetime
import httpx

# ------------------------------------------------------------------ schemas
def _fn(name, desc, props, required=None):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props,
                       "required": required or []}}}


TOOL_SCHEMAS = [
    _fn("generate_image",
        "Generate an AI image from a text prompt and save it to the workspace. "
        "Use consistent style descriptions across scenes of the same video. Returns the file path.",
        {"prompt": {"type": "string", "description": "Detailed description. For video scenes include: '3D animated movie render, Pixar-quality cartoon style, cinematic dramatic lighting, rich saturated colors, no text, no watermark, vertical 9:16 composition' and keep character descriptions identical across scenes."},
         "filename": {"type": "string"}, "width": {"type": "integer"}, "height": {"type": "integer"}},
        ["prompt"]),
    _fn("android_build_environment", "Check locally installed Android APK build tools and android.jar. Does not install or download anything.", {}, []),
    _fn("create_android_icon", "Turn an existing workspace image into Android legacy, round, and adaptive launcher icon resources. Returns manifest attributes; add them to <application> before building. No network, no automatic manifest changes.",
        {"project_dir":{"type":"string"}, "image_path":{"type":"string"}, "background":{"type":"string", "description":"Hex #RRGGBB, default #143A35"}, "overwrite":{"type":"boolean", "description":"Replace existing icon resources only when explicitly requested"}}, ["project_dir","image_path"]),
    _fn("inspect_android_apk", "Verify an APK signature and inspect its package, launcher, icon and declared permissions. This is not a malware scan or device test.", {"path":{"type":"string", "description":"Workspace-relative APK path"}}, ["path"]),
    _fn("build_android_apk", "Build and locally sign a simple Android Java project in the workspace using aapt2, ecj or javac, d8 and apksigner. Project must contain AndroidManifest.xml, src/**/*.java, optional res/ and assets/ and optional libs/*.jar (plain Java bytecode; no AAR/resource merging). No Gradle, Kotlin, AndroidX resource merging, or native code. Returns a downloadable signed APK with v1/v2/v3 verification. Self-signed for local testing, not a production release key.",
        {"project_dir": {"type":"string", "description":"Workspace-relative project directory"}, "output_name": {"type":"string", "description":"APK filename"},
         "min_sdk": {"type":"integer", "description":"Default 23"}, "target_sdk": {"type":"integer", "description":"Default 35; use a matching Android platform jar"}}, ["project_dir"]),
    _fn("inspect_images", "Check images for dimensions, obvious exposure problems and exact duplicates before rendering. Heuristic only: cannot assess anatomy, watermark, or visual subject matter.",
        {"paths": {"type": "array", "items": {"type": "string"}, "description": "Workspace-relative image paths, up to 30"}}, ["paths"]),
    _fn("generate_speech",
        "Convert text to narration speech (TTS, mp3). Returns file path.",
        {"text": {"type": "string"}, "filename": {"type": "string"},
         "voice": {"type": "string", "description": "default en-US-GuyNeural; see list_tts_voices"},
         "rate": {"type": "string", "description": "e.g. '+10%'"}},
        ["text"]),
    _fn("render_video",
        "Render a vertical video from scene images: Ken Burns motion, crossfades, estimated-timing "
        "captions, narration and background music. Returns mp4 path + metadata.",
        {"scene_images": {"type": "array", "items": {"type": "string"}},
         "scene_texts": {"type": "array", "items": {"type": "string"}},
         "narration_audio": {"type": "string"}, "output_name": {"type": "string"},
         "music": {"type": "boolean"}, "captions": {"type": "boolean"},
         "width": {"type": "integer"}, "height": {"type": "integer"},
         "fps": {"type": "integer"}, "transition_sec": {"type": "number"},
         "caption_style": {"type": "string", "enum": ["bold", "clean", "cinematic"]},
         "motion": {"type": "string", "enum": ["cinematic", "gentle", "still"], "description": "Default still keeps images completely steady. Use gentle or cinematic zoom/pan only if requested."}},
        ["scene_images", "scene_texts"]),
    _fn("edit_image",
        "Edit an existing image with operations (fix artifacts, crop, adjust, annotate). "
        "ops is a list applied in order.",
        {"path": {"type": "string"}, "output_name": {"type": "string"},
         "ops": {"type": "array", "items": {"type": "object"}, "description":
                 "Each op: {op:'crop',left,top,right,bottom (0-1 fractions)} | "
                 "{op:'resize',width,height} | {op:'rotate',deg} | {op:'flip',dir:'h'|'v'} | "
                 "{op:'brightness'|'contrast'|'saturation'|'sharpness',value:0-2} | "
                 "{op:'blur',radius} | {op:'grayscale'} | {op:'invert'} | "
                 "{op:'border',px,color} | {op:'text',text,size,color,x,y,font:'bold'}"}},
        ["path", "ops"]),
    _fn("image_variations",
        "Generate N variations of one prompt (consistent style, different seeds/compositions).",
        {"prompt": {"type": "string"}, "count": {"type": "integer"},
         "filename_base": {"type": "string"}, "width": {"type": "integer"}, "height": {"type": "integer"}},
        ["prompt"]),
    _fn("web_search",
        "Search the web. Returns top results: title, url, snippet. Great for research and facts.",
        {"query": {"type": "string"}, "max_results": {"type": "integer"}}, ["query"]),
    _fn("web_fetch", "Fetch a web page and return readable text.",
        {"url": {"type": "string"}, "max_chars": {"type": "integer"}}, ["url"]),
    _fn("web_screenshot",
        "Screenshot a live web page (desktop browser) and save as PNG. Full page optional.",
        {"url": {"type": "string"}, "filename": {"type": "string"},
         "width": {"type": "integer"}, "height": {"type": "integer"},
         "full_page": {"type": "boolean"}}, ["url"]),
    _fn("download_url",
        "Download a file (image/audio/video/zip/any) from a URL into the workspace. Returns path.",
        {"url": {"type": "string"}, "filename": {"type": "string"}}, ["url"]),
    _fn("video_info",
        "Probe a video/audio file: duration, resolution, fps, codecs, audio presence.",
        {"path": {"type": "string"}}, ["path"]),
    _fn("trim_video", "Cut a segment from a video. Returns new file.",
        {"path": {"type": "string"}, "start_sec": {"type": "number"},
         "end_sec": {"type": "number"}, "output_name": {"type": "string"}},
        ["path", "start_sec", "end_sec"]),
    _fn("concat_videos", "Join multiple videos end-to-end into one file.",
        {"paths": {"type": "array", "items": {"type": "string"}}, "output_name": {"type": "string"}},
        ["paths"]),
    _fn("extract_audio", "Extract the audio track of a video as mp3/wav.",
        {"path": {"type": "string"}, "output_name": {"type": "string"}, "format": {"type": "string"}},
        ["path"]),
    _fn("mix_audio",
        "Replace ('replace') or mix ('mix') a video's audio with an audio file. Optional fade in/out seconds.",
        {"video": {"type": "string"}, "audio": {"type": "string"}, "mode": {"type": "string"},
         "volume": {"type": "number"}, "fade_in": {"type": "number"}, "fade_out": {"type": "number"},
         "output_name": {"type": "string"}}, ["video", "audio"]),
    _fn("list_files", "List workspace files recursively with sizes.", {"path": {"type": "string"}}),
    _fn("write_file", "Write a text file to the workspace.",
        {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _fn("read_file", "Read a text file from the workspace.", {"path": {"type": "string"}}, ["path"]),
    _fn("zip_files", "Bundle workspace files into one zip (for download).",
        {"paths": {"type": "array", "items": {"type": "string"}}, "output_name": {"type": "string"}},
        ["paths"]),
    _fn("run_python",
        "Execute Python code in the workspace. Returns stdout/stderr. For data, analysis, custom media.",
        {"code": {"type": "string"}, "timeout_sec": {"type": "integer"}}, ["code"]),
    _fn("ffmpeg_run",
        "Run a raw ffmpeg command (advanced video/audio processing). Args as a string after 'ffmpeg'. "
        "All file paths must stay inside the workspace. Example args: '-i in.mp4 -vf eq=brightness=0.1 out.mp4'",
        {"args": {"type": "string"}}, ["args"]),
    _fn("calculate", "Evaluate a math expression safely (supports math functions). Returns the value.",
        {"expression": {"type": "string"}}, ["expression"]),
    _fn("current_datetime", "Get current date/time info (for 'today' content, timestamps, scheduling).",
        {"timezone": {"type": "string"}}),
    _fn("list_tts_voices", "List available TTS voices (optionally filtered by language prefix like 'en').",
        {"language_prefix": {"type": "string"}}),
    _fn("spawn_subagent",
        "Delegate a self-contained task to a subagent with its own context and tools. "
        "For parallelizable research or asset prep. Returns its final report.",
        {"task": {"type": "string"}, "label": {"type": "string"}}, ["task"]),
]


_LOGO_TPL = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "assets", "poll_logo.png")


class ToolError(Exception):
    pass


# NOTE: ast.Num/NameConstant were removed in Python 3.14 — build this tuple with
# getattr() so the module imports cleanly on every Python (3.10-3.14+). The parser
# has emitted ast.Constant for all literals since 3.8, so this is purely defensive.
_SAFE_NODES = tuple(
    n for n in (
        ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Load,
        getattr(ast, "Num", None), getattr(ast, "NameConstant", None),
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
        ast.USub, ast.UAdd, ast.Call, ast.Name, ast.Attribute, ast.Tuple, ast.List,
    ) if n is not None
)


class ToolExecutor:
    def __init__(self, workspace: str, cfg: dict, subagent_runner=None, max_depth: int = 2,
                 depth: int = 0, on_progress=None):
        self.ws = os.path.abspath(workspace)
        os.makedirs(self.ws, exist_ok=True)
        self.cfg = cfg
        self.subagent_runner = subagent_runner
        self.max_depth = max_depth
        self.depth = depth
        self.on_progress = on_progress

    # ---------- path safety ----------
    def _resolve(self, rel: str) -> str:
        p = os.path.abspath(os.path.join(self.ws, rel.lstrip("/")))
        if not (p == self.ws or p.startswith(self.ws + os.sep)):
            raise ToolError(f"path escapes workspace: {rel}")
        return p

    def _rel(self, p: str) -> str:
        return os.path.relpath(p, self.ws)

    def _ff(self, *args, timeout=300):
        try:
            import imageio_ffmpeg
            exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            exe = shutil.which("ffmpeg") or "ffmpeg"  # Termux / system fallback
        r = subprocess.run([exe, *args],
                           capture_output=True, text=True, timeout=timeout)
        return r

    def inspect_images(self, paths: list[str], **_) -> dict:
        import hashlib
        from PIL import Image, ImageStat
        if not isinstance(paths, list) or not 1 <= len(paths) <= 30:
            raise ToolError("Provide 1 to 30 image paths")
        results, hashes = [], {}
        for path in paths:
            p = self._resolve(path)
            entry = {"path": path, "warnings": []}
            try:
                hasher = hashlib.sha256()
                with open(p, 'rb') as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b''):
                        hasher.update(chunk)
                digest = hasher.hexdigest()
                with Image.open(p) as im:
                    entry.update(width=im.width, height=im.height, format=im.format)
                    sample = im.convert('L').resize((64, 64))
                    brightness = ImageStat.Stat(sample).mean[0]
                entry['mean_brightness'] = round(brightness, 1)
                if min(entry['width'], entry['height']) < 256: entry['warnings'].append('low resolution')
                if brightness < 20: entry['warnings'].append('very dark')
                if brightness > 245: entry['warnings'].append('very bright')
                if digest in hashes: entry['warnings'].append('exact duplicate of ' + hashes[digest])
                else: hashes[digest] = path
            except (OSError, ValueError) as exc:
                entry['error'] = str(exc)
            results.append(entry)
        return {"images": results, "note": "Basic technical heuristics only; not an assessment of image content or anatomy."}

    def android_build_environment(self, **_) -> dict:
        from .apk_builder import discover
        info = discover()
        return {"ready": info['ready'], "missing": info['missing'],
                "tools": {k: bool(v) for k, v in info['tools'].items()},
                "android_jar": info['android_jar'],
                "help": "Install java keytool aapt2 ecj d8 apksigner (and optionally zipalign); set ANDROID_JAR to an Android SDK platform android.jar. No automatic download or install is performed."}

    def create_android_icon(self, project_dir: str, image_path: str, background: str = '#143A35', overwrite: bool = False, **_) -> dict:
        from .apk_icons import create_launcher_icons
        project = os.path.realpath(self._resolve(project_dir))
        source = os.path.realpath(self._resolve(image_path))
        if not (project == self.ws or project.startswith(self.ws + os.sep)):
            raise ToolError("Project directory must be inside workspace")
        if not source.startswith(self.ws + os.sep) or not os.path.isfile(source):
            raise ToolError("Icon image must be a workspace file")
        os.makedirs(project, exist_ok=True)
        result = create_launcher_icons(project, source, background, overwrite)
        result['file'] = self._rel(os.path.join(project,'res','mipmap-xxxhdpi','ic_launcher.png'))
        return result

    def inspect_android_apk(self, path: str, **_) -> dict:
        from .apk_builder import inspect
        apk = os.path.realpath(self._resolve(path))
        if not apk.startswith(self.ws + os.sep) or not apk.lower().endswith('.apk'):
            raise ToolError("APK must be a workspace .apk file")
        result = inspect(apk)
        result['file'] = self._rel(apk)
        return result

    def build_android_apk(self, project_dir: str, output_name: str = "app.apk", min_sdk: int = 23, target_sdk: int = 35, **_) -> dict:
        from .apk_builder import build
        from .config import DATA
        project = os.path.realpath(self._resolve(project_dir))
        if not (project == self.ws or project.startswith(self.ws + os.sep)) or not os.path.isdir(project):
            raise ToolError("Project directory must exist inside the workspace")
        name = os.path.basename(output_name or 'app.apk')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.apk', name, re.I):
            raise ToolError("Use a simple APK filename, for example app.apk")
        out = self._resolve(os.path.join('apks', name))
        if not os.path.realpath(out).startswith(self.ws + os.sep):
            raise ToolError("APK output must remain inside the workspace")
        result = build(project, out, os.path.join(DATA, 'apk_signing'), min_sdk, target_sdk)
        result['file'] = self._rel(out)
        return result

    # ================= media: images =================
    def _gen_image_pollinations(self, prompt: str, w: int, h: int) -> bytes:
        last_err = ""
        for attempt in range(5):
            seed = int(time.time() * 1000) % 10_000_000
            url = (f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt[:1200])}"
                   f"?width={w}&height={h}&nologo=true&model=flux&seed={seed}")
            try:
                r = httpx.get(url, timeout=240, follow_redirects=True)
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
                time.sleep(6 + attempt * 6)
                continue
            ct = r.headers.get("content-type", "")
            if r.status_code == 200 and ct.startswith("image"):
                return r.content
            last_err = f"{r.status_code}: {r.text[:150]}"
            if r.status_code in (402, 429, 503):
                wait = 0.0
                try:
                    wait = float(r.headers.get("retry-after", 0) or 0)
                except ValueError:
                    pass
                if not wait:
                    m = re.search(r"retry[ -]?after[^\d]*(\d+)", r.text or "", re.I)
                    if m:
                        wait = float(m.group(1))
                time.sleep(min(wait + 3, 70))
                continue
            time.sleep(6 + attempt * 6)
        raise ToolError(f"image provider failed after retries: {last_err}")

    def _gen_image_openai(self, prompt: str, w: int, h: int) -> bytes:
        base = self.cfg["base_url"].rstrip("/")
        r = httpx.post(f"{base}/images/generations",
                       headers={"Authorization": f"Bearer {self.cfg['api_key']}",
                                "Content-Type": "application/json"},
                       json={"model": self.cfg.get("image_model", "flux"), "prompt": prompt,
                             "size": f"{w}x{h}"}, timeout=180)
        if r.status_code != 200:
            raise ToolError(f"images endpoint failed: {r.status_code} {r.text[:200]}")
        d = r.json()["data"][0]
        if d.get("b64_json"):
            return base64.b64decode(d["b64_json"])
        img = httpx.get(d["url"], timeout=120, follow_redirects=True)
        img.raise_for_status()
        return img.content

    @staticmethod
    def _scrub_pil(im):
        """Detect + inpaint the pollinations.ai corner watermark. Returns (im, removed)."""
        try:
            import numpy as np
            from PIL import Image, ImageDraw, ImageFilter
        except Exception:
            return im, False
        if not os.path.exists(_LOGO_TPL):
            return im, False
        im = im.convert("RGB")
        W, H = im.size
        gray = im.convert("L")
        tpl = Image.open(_LOGO_TPL).convert("L")
        tW, tH = tpl.size
        if tW < 5 or tH < 5:
            return im, False
        ga = np.asarray(gray, dtype=np.float32)

        def _edges(a):
            gx = np.abs(np.diff(a, axis=1, prepend=a[:, :1]))
            gy = np.abs(np.diff(a, axis=0, prepend=a[:1, :]))
            return gx + gy

        # the logo flips ink color with the background (dark on light, white on
        # dark), so match three ways: gray, inverted gray, edge magnitude
        ga_inv = 255.0 - ga
        ga_edge = _edges(ga)
        best_score, best_box = -1.0, None
        for scale in (0.85, 1.0, 1.15):
            tw = int(W * 0.268 * scale)          # logo ≈ 26.8% of width (calibrated)
            th = max(8, int(tH * tw / tW))
            if tw < 12 or tw > W * 0.6 or th > H * 0.15:
                continue
            ts_raw = np.asarray(tpl.resize((tw, th)), dtype=np.float32)
            variants = (ts_raw, 255.0 - ts_raw, _edges(ts_raw))
            search = (ga, ga_inv, ga_edge)
            for ts, gs in zip(variants, search):
                ts_n = ts - ts.mean()
                ts_norm = float(np.sqrt((ts_n * ts_n).sum()))
                if ts_norm < 1e-6:
                    continue
                y0 = max(0, int(H * 0.90) - th)
                x0 = max(0, int(W * 0.45) - tw)
                for yy in range(y0, H - th, 3):
                    for xx in range(x0, W - tw, 3):
                        win = gs[yy:yy + th, xx:xx + tw]
                        wn = win - win.mean()
                        denom = float(np.sqrt((wn * wn).sum())) * ts_norm
                        if denom < 1e-6:
                            continue
                        score = float((wn * ts_n).sum() / denom)
                        if score > best_score:
                            best_score, best_box = score, (xx, yy, tw, th)
        thr = 0.32 if best_box is not None and best_box[2] == 0 else 0.42
        if best_score < 0.42 or best_box is None:
            return im, False
        bx, by, bw, bh = best_box
        pad = 12  # cover the logo's white outline glow so no edge fragments survive
        bx0, by0 = max(0, bx - pad), max(0, by - pad)
        # extend toward the image edges: the logo hugs the corner and its outline
        # glow + descenders can reach past a tight box
        bx1, by1 = min(W, bx + bw + 14), min(H, by + bh + 14)
        # if the match sits in the corner margin, smooth all the way to the edges
        if bx + bw > W - 25:
            bx1 = W
        if by + bh > H - 25:
            by1 = H
        # inpaint: bilinear 2D interpolation from clean borders + feathered blend
        # (pure horizontal interpolation leaves seams across soft shadows)
        xl, xr = max(0, bx0 - 2), min(W - 1, bx1 + 2)
        yt, yb = max(0, by0 - 2), min(H - 1, by1 + 2)
        bh_px, bw_px = by1 - by0, bx1 - bx0
        Lcol = np.asarray(im.crop((xl, by0, xl + 1, by1)), dtype=np.float32)
        Rcol = np.asarray(im.crop((xr, by0, xr + 1, by1)), dtype=np.float32)
        xs = np.linspace(0.0, 1.0, bw_px).reshape(1, -1, 1)
        patch_h = Lcol * (1.0 - xs) + Rcol * xs
        Trow = np.asarray(im.crop((bx0, yt, bx1, yt + 1)), dtype=np.float32)
        Brow = np.asarray(im.crop((bx0, yb, bx1, yb + 1)), dtype=np.float32)
        ys = np.linspace(0.0, 1.0, bh_px).reshape(-1, 1, 1)
        patch_v = Trow * (1.0 - ys) + Brow * ys
        patch = (patch_h + patch_v) * 0.5
        pim = Image.fromarray(np.clip(patch, 0, 255).astype("uint8"), "RGB")
        pim = pim.filter(ImageFilter.GaussianBlur(1.8))
        # feathered mask so the patch border never shows as a rectangle
        # feather ring lives OUTSIDE the logo box (in the pad zone) so the
        # mask can never fade over surviving logo pixels
        mask = Image.new("L", (bw_px, bh_px), 0)
        mdraw = ImageDraw.Draw(mask)
        lx0, ly0 = bx - bx0 - 7, by - by0 - 7
        lx1, ly1 = bx - bx0 + bw + 7, by - by0 + bh + 7
        mdraw.rectangle([max(0, lx0), max(0, ly0),
                         min(bw_px - 1, lx1), min(bh_px - 1, ly1)], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(2.5))
        region = im.crop((bx0, by0, bx1, by1))
        im.paste(Image.composite(pim, region, mask), (bx0, by0))
        return im, True

    def _scrub_watermark(self, data: bytes) -> bytes:
        if not self.cfg.get("image_scrub_watermark", True):
            return data
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data))
            im.load()
            im2, removed = self._scrub_pil(im)
            if not removed:
                return data
            buf = io.BytesIO()
            im2.save(buf, "PNG")
            return buf.getvalue()
        except Exception:
            return data

    def generate_image(self, prompt: str, filename: str = "", width: int = 1080,
                       height: int = 1920, **_) -> dict:
        if not filename:
            filename = f"image_{int(time.time()*1000) % 100000}.png"
        if not os.path.splitext(filename)[1]:
            filename += ".png"
        out = self._resolve(os.path.join("images", filename))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        provider = self.cfg.get("image_provider", "auto")
        errs, data = [], None
        if provider in ("pollinations", "auto"):
            try:
                data = self._gen_image_pollinations(prompt, width, height)
            except Exception as e:
                errs.append(f"pollinations: {e}")
        if data is None and provider in ("auto", "openai"):
            try:
                data = self._gen_image_openai(prompt, width, height)
            except Exception as e:
                errs.append(f"openai: {e}")
        if data is None:
            raise ToolError("all image providers failed: " + " | ".join(errs))
        data = self._scrub_watermark(data)
        with open(out, "wb") as f:
            f.write(data)
        return {"file": self._rel(out), "bytes": len(data), "size": f"{width}x{height}"}

    def image_variations(self, prompt: str, count: int = 3, filename_base: str = "",
                         width: int = 1080, height: int = 1920, **_) -> dict:
        count = max(1, min(int(count or 3), 6))
        base = filename_base or f"var_{int(time.time()*1000) % 100000}"
        files = []
        for i in range(count):
            r = self.generate_image(
                f"{prompt} — variation {i+1}, slightly different composition and angle",
                filename=f"{base}_{i+1}.png", width=width, height=height)
            files.append(r["file"])
        return {"files": files, "count": len(files)}

    def edit_image(self, path: str, ops: list, output_name: str = "", **_) -> dict:
        from PIL import Image, ImageEnhance, ImageFilter, ImageDraw, ImageFont
        src = self._resolve(path)
        if not os.path.exists(src):
            raise ToolError(f"image not found: {path}")
        img = Image.open(src).convert("RGB")
        for op in ops or []:
            name = op.get("op", "")
            if name == "crop":
                w, h = img.size
                img = img.crop((int(op.get("left", 0) * w), int(op.get("top", 0) * h),
                                int(op.get("right", 1) * w), int(op.get("bottom", 1) * h)))
            elif name == "resize":
                img = img.resize((int(op.get("width", img.width)), int(op.get("height", img.height))))
            elif name == "rotate":
                img = img.rotate(float(op.get("deg", 90)), expand=True)
            elif name == "flip":
                from PIL import ImageOps
                img = ImageOps.mirror(img) if op.get("dir", "h") == "h" else ImageOps.flip(img)
            elif name in ("brightness", "contrast", "saturation", "sharpness"):
                cls = {"brightness": ImageEnhance.Brightness, "contrast": ImageEnhance.Contrast,
                       "saturation": ImageEnhance.Color, "sharpness": ImageEnhance.Sharpness}[name]
                img = cls(img).enhance(float(op.get("value", 1.1)))
            elif name == "blur":
                img = img.filter(ImageFilter.GaussianBlur(float(op.get("radius", 2))))
            elif name == "grayscale":
                img = img.convert("L").convert("RGB")
            elif name == "invert":
                from PIL import ImageOps
                img = ImageOps.invert(img)
            elif name == "border":
                from PIL import ImageOps
                img = ImageOps.expand(img, border=int(op.get("px", 20)),
                                      fill=op.get("color", "#ffffff"))
            elif name == "text":
                try:
                    font = ImageFont.truetype(
                        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                        int(op.get("size", 64)))
                except Exception:
                    font = ImageFont.load_default()
                d = ImageDraw.Draw(img)
                x, y = int(op.get("x", 40)), int(op.get("y", 40))
                d.text((x + 3, y + 3), op.get("text", ""), font=font, fill="black")
                d.text((x, y), op.get("text", ""), font=font, fill=op.get("color", "#ffffff"))
        out = self._resolve(os.path.join("images", output_name or
                                         f"edit_{int(time.time()*1000) % 100000}.png"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        img.save(out)
        return {"file": self._rel(out), "size": f"{img.width}x{img.height}", "ops": len(ops or [])}

    # ================= media: speech =================
    def generate_speech(self, text: str, filename: str = "", voice: str = "",
                        rate: str = "", **_) -> dict:
        import asyncio
        import edge_tts
        if not filename:
            filename = f"speech_{int(time.time()*1000) % 100000}.mp3"
        if not os.path.splitext(filename)[1]:
            filename += ".mp3"
        out = self._resolve(os.path.join("audio", filename))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        voice = voice or self.cfg.get("tts_voice", "en-US-GuyNeural")
        rate = rate or self.cfg.get("tts_rate", "+0%")

        async def _go():
            import hashlib, tempfile
            words = []
            fd, tmp = tempfile.mkstemp(prefix='.speech_', suffix='.mp3', dir=os.path.dirname(out))
            os.close(fd)
            try:
                digest = hashlib.sha256()
                communicate = edge_tts.Communicate(text, voice=voice, rate=rate, boundary='WordBoundary')
                with open(tmp, 'wb') as f:
                    async for chunk in communicate.stream():
                        if chunk['type'] == 'audio':
                            f.write(chunk['data']); digest.update(chunk['data'])
                        elif chunk['type'] == 'WordBoundary':
                            words.append({'text': chunk['text'], 'start': chunk['offset']/10000000,
                                          'duration': chunk['duration']/10000000})
                os.replace(tmp, out)
                sidecar = out + '.words.json'
                payload = {'version': 1, 'audio_sha256': digest.hexdigest(), 'words': words}
                fd2, meta_tmp = tempfile.mkstemp(prefix='.words_', suffix='.json', dir=os.path.dirname(out))
                try:
                    with os.fdopen(fd2, 'w', encoding='utf-8') as f:
                        json.dump(payload, f, ensure_ascii=False)
                    os.replace(meta_tmp, sidecar)
                finally:
                    if os.path.exists(meta_tmp): os.remove(meta_tmp)
                return len(words)
            finally:
                if os.path.exists(tmp): os.remove(tmp)
        try:
            word_count = asyncio.run(_go())
        except Exception as e:
            raise ToolError(f"TTS failed ({voice}): {e}")
        return {"file": self._rel(out), "chars": len(text), "voice": voice,
                "word_timestamps": word_count, "timing_file": self._rel(out + '.words.json')}

    def list_tts_voices(self, language_prefix: str = "", **_) -> dict:
        import asyncio
        import edge_tts

        async def _go():
            return await edge_tts.list_voices()

        voices = asyncio.run(_go())
        names = [v["ShortName"] for v in voices
                 if not language_prefix or v["ShortName"].startswith(language_prefix)]
        return {"voices": names[:200], "count": len(names)}

    # ================= media: video =================
    def render_video(self, scene_images: list[str], scene_texts: list[str],
                     narration_audio: str = "", output_name: str = "short.mp4",
                     music: bool = True, captions: bool = True,
                     width: int = 0, height: int = 0, fps: int = 0,
                     transition_sec: float = 0.35, caption_style: str = "bold",
                     motion: str = "still", **_) -> dict:
        from . import videogen
        from .config import low_memory_active
        low = low_memory_active(self.cfg)
        imgs = [self._resolve(p) for p in scene_images]
        for p in imgs:
            if not os.path.exists(p):
                raise ToolError(f"image not found: {p}")
        narr = self._resolve(narration_audio) if narration_audio else None
        if narr and not os.path.exists(narr):
            raise ToolError(f"narration not found: {narration_audio}")
        if not output_name:
            output_name = "short.mp4"
        if not os.path.splitext(output_name)[1]:
            output_name += ".mp4"
        out = self._resolve(os.path.join("videos", output_name))
        import tempfile
        os.makedirs(self._resolve("_render"), exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="job_", dir=self._resolve("_render")) as jobdir:
            meta = videogen.render(
                images=imgs, scene_texts=list(scene_texts), out_path=out, narration=narr,
                width=width or int(self.cfg.get("video_width", 1080)),
                height=height or int(self.cfg.get("video_height", 1920)),
                fps=int(fps) or (24 if low else 30), transition=transition_sec,
                music=music, captions=captions,
                workdir=jobdir, threads=(1 if low else 2),
                low_mem=low, caption_style=caption_style, motion=motion)
        meta["file"] = self._rel(out)
        if meta.get("subtitle_file"):
            meta["subtitle_file"] = self._rel(meta["subtitle_file"])
            meta["files"] = [meta["subtitle_file"]]
        return meta

    def video_info(self, path: str, **_) -> dict:
        p = self._resolve(path)
        if not os.path.exists(p):
            raise ToolError(f"not found: {path}")
        r = self._ff("-i", p)  # metadata only; do not decode the entire video
        s = r.stderr
        dm = re.search(r"Duration: (\d+):(\d+):([\d.]+)", s)
        dur = (int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3))) if dm else 0
        vm = re.search(r"Video: (\w+)[^\n]*?(\d{2,5})x(\d{2,5})[^\n]*?([\d.]+) fps", s)
        am = re.search(r"Audio: (\w+)", s)
        return {
            "path": self._rel(p), "duration_sec": round(dur, 2),
            "video_codec": vm.group(1) if vm else None,
            "resolution": f"{vm.group(2)}x{vm.group(3)}" if vm else None,
            "fps": float(vm.group(4)) if vm else None,
            "audio_codec": am.group(1) if am else None,
            "bytes": os.path.getsize(p),
        }

    def trim_video(self, path: str, start_sec: float = 0, end_sec: float = 0,
                   output_name: str = "", **_) -> dict:
        src = self._resolve(path)
        if not os.path.exists(src):
            raise ToolError(f"not found: {path}")
        out = self._resolve(os.path.join("videos", output_name or
                                         f"trim_{int(time.time()*1000) % 100000}.mp4"))
        dur = max(0.0, float(end_sec) - float(start_sec))
        if dur <= 0:
            raise ToolError("end_sec must be > start_sec")
        r = self._ff("-y", "-ss", str(start_sec), "-t", str(dur), "-i", src,
                     "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                     "-c:a", "aac", "-b:a", "192k", out)
        if r.returncode != 0:
            raise ToolError(f"trim failed: {r.stderr[-400:]}")
        return {"file": self._rel(out), "start_sec": start_sec, "duration_sec": dur}

    def concat_videos(self, paths: list[str], output_name: str = "", **_) -> dict:
        srcs = [self._resolve(p) for p in paths]
        for p in srcs:
            if not os.path.exists(p):
                raise ToolError(f"not found: {p}")
        if len(srcs) < 2:
            raise ToolError("need at least 2 videos")
        info = self.video_info(paths[0])
        W, H = (info.get("resolution") or "1080x1920").split("x")
        W, H = int(W), int(H)
        cmd = ["-y"]
        for s in srcs:
            cmd += ["-i", s]
        fc = ""
        for i in range(len(srcs)):
            fc += (f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,"
                   f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{i}];")
        concat_in = "".join(f"[v{i}]" for i in range(len(srcs)))
        fc += f"{concat_in}concat=n={len(srcs)}:v=1:a=0[vout]"
        out = self._resolve(os.path.join("videos", output_name or
                                         f"concat_{int(time.time()*1000) % 100000}.mp4"))
        r = self._ff(*cmd, "-filter_complex", fc, "-map", "[vout]",
                     "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-r", "30", out)
        if r.returncode != 0:
            raise ToolError(f"concat failed: {r.stderr[-400:]}")
        return {"file": self._rel(out), "inputs": len(srcs)}

    def extract_audio(self, path: str, output_name: str = "", format: str = "mp3", **_) -> dict:
        src = self._resolve(path)
        fmt = (format or "mp3").lstrip(".")
        out = self._resolve(os.path.join("audio", output_name or
                                         f"audio_{int(time.time()*1000) % 100000}.{fmt}"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        codec = ["-c:a", "libmp3lame", "-q:a", "2"] if fmt == "mp3" else ["-c:a", "pcm_s16le"]
        r = self._ff("-y", "-i", src, "-vn", *codec, out)
        if r.returncode != 0:
            raise ToolError(f"extract failed: {r.stderr[-400:]}")
        return {"file": self._rel(out), "format": fmt}

    def mix_audio(self, video: str, audio: str, mode: str = "replace", volume: float = 1.0,
                  fade_in: float = 0, fade_out: float = 0, output_name: str = "", **_) -> dict:
        v, a = self._resolve(video), self._resolve(audio)
        for p in (v, a):
            if not os.path.exists(p):
                raise ToolError(f"not found: {p}")
        out = self._resolve(os.path.join("videos", output_name or
                                         f"mix_{int(time.time()*1000) % 100000}.mp4"))
        vol = float(volume or 1.0)
        af = f"volume={vol}"
        if fade_in:
            af += f",afade=t=in:d={float(fade_in)}"
        if fade_out:
            af += f",afade=t=out:st=0:d={float(fade_out)}"
        if mode == "mix":
            fc = f"[0:a][1:a]amix=inputs=2:duration=first:normalize=0,{af}[aout]"
        else:
            fc = f"[1:a]{af}[aout]"
        r = self._ff("-y", "-i", v, "-i", a, "-filter_complex", fc,
                     "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
                     "-c:a", "aac", "-b:a", "192k", "-shortest", out)
        if r.returncode != 0:
            raise ToolError(f"mix failed: {r.stderr[-400:]}")
        return {"file": self._rel(out), "mode": mode}

    def ffmpeg_run(self, args: str = "", **_) -> dict:
        import imageio_ffmpeg
        tokens = shlex.split(args or "")
        for t in tokens:
            if t.startswith("/") and not (t.startswith(self.ws) or t.startswith("/tmp")):
                raise ToolError(f"path outside workspace not allowed: {t}")
            if ".." in t:
                raise ToolError("relative parent paths not allowed")
        r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", *tokens],
                           capture_output=True, text=True, timeout=600, cwd=self.ws)
        return {"returncode": r.returncode,
                "stdout": r.stdout[-2000:], "stderr": r.stderr[-3000:]}

    # ================= web =================
    def web_search(self, query: str, max_results: int = 6, **_) -> dict:
        results = []
        try:
            r = httpx.post("https://html.duckduckgo.com/html/",
                           data={"q": query},
                           headers={"User-Agent": "Mozilla/5.0 VideoAgent"},
                           timeout=30, follow_redirects=True)
            for m in re.finditer(
                    r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>', r.text):
                url = m.group(1)
                if "uddg=" in url:
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                    url = q.get("uddg", [url])[0]
                results.append({"title": re.sub(r"<[^>]+>", "", m.group(2)).strip(), "url": url})
            for i, m in enumerate(re.finditer(
                    r'class="result__snippet"[^>]*>([\s\S]*?)</a>', r.text)):
                if i < len(results):
                    results[i]["snippet"] = re.sub(r"<[^>]+>", "", m.group(1)).strip()[:300]
        except Exception:
            pass
        if not results:
            try:
                r = httpx.get(f"https://lite.duckduckgo.com/lite/?q={urllib.parse.quote(query)}",
                              headers={"User-Agent": "Mozilla/5.0 VideoAgent"},
                              timeout=30, follow_redirects=True)
                for m in re.finditer(r'<a[^>]+class="result-link"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>', r.text):
                    results.append({"title": re.sub(r"<[^>]+>", "", m.group(2)).strip(),
                                    "url": m.group(1)})
                for i, m in enumerate(re.finditer(r'class="result-snippet"[^>]*>([\s\S]*?)</td>', r.text)):
                    if i < len(results):
                        results[i]["snippet"] = re.sub(r"<[^>]+>", "", m.group(1)).strip()[:300]
            except Exception:
                pass
        if not results:
            raise ToolError("no results parsed (search engine may be rate-limiting)")
        return {"results": results[:max_results]}

    def web_fetch(self, url: str, max_chars: int = 8000, **_) -> dict:
        if not re.match(r"https?://", url):
            raise ToolError("only http(s) URLs allowed")
        r = httpx.get(url, timeout=30, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0 VideoAgent"})
        text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", r.text)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return {"url": str(r.url), "status": r.status_code, "text": text[:max_chars]}

    def web_screenshot(self, url: str, filename: str = "", width: int = 1280,
                       height: int = 800, full_page: bool = False, **_) -> dict:
        from playwright.sync_api import sync_playwright
        if not re.match(r"https?://", url):
            raise ToolError("only http(s) URLs allowed")
        out = self._resolve(os.path.join("screenshots", filename or
                                         f"shot_{int(time.time()*1000) % 100000}.png"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": int(width), "height": int(height)})
            pg.goto(url, wait_until="networkidle", timeout=45000)
            pg.wait_for_timeout(600)
            pg.screenshot(path=out, full_page=bool(full_page))
            b.close()
        return {"file": self._rel(out), "url": url}

    def download_url(self, url: str, filename: str = "", **_) -> dict:
        if not re.match(r"https?://", url):
            raise ToolError("only http(s) URLs allowed")
        name = filename or os.path.basename(urllib.parse.urlparse(url).path) or \
            f"download_{int(time.time()*1000) % 100000}"
        out = self._resolve(os.path.join("downloads", name))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with httpx.stream("GET", url, timeout=300, follow_redirects=True,
                          headers={"User-Agent": "Mozilla/5.0 VideoAgent"}) as r:
            if r.status_code != 200:
                raise ToolError(f"download failed: {r.status_code}")
            size = 0
            with open(out, "wb") as f:
                for chunk in r.iter_bytes(1 << 16):
                    size += len(chunk)
                    if size > 300 * 1024 * 1024:
                        raise ToolError("file exceeds 300MB limit")
                    f.write(chunk)
        return {"file": self._rel(out), "bytes": size}

    # ================= files / code / utils =================
    def write_file(self, path: str, content: str, **_) -> dict:
        p = self._resolve(path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(content)
        return {"file": self._rel(p), "bytes": len(content)}

    def read_file(self, path: str, **_) -> dict:
        p = self._resolve(path)
        if not os.path.exists(p):
            raise ToolError(f"not found: {path}")
        with open(p, errors="replace") as f:
            return {"content": f.read()[:20000]}

    def list_files(self, path: str = ".", **_) -> dict:
        root = self._resolve(path)
        items = []
        for dp, _, fns in os.walk(root):
            for fn in fns:
                fp = os.path.join(dp, fn)
                items.append({"path": self._rel(fp), "bytes": os.path.getsize(fp)})
        return {"files": sorted(items, key=lambda x: x["path"])[:500]}

    def zip_files(self, paths: list[str], output_name: str = "", **_) -> dict:
        out = self._resolve(os.path.join("downloads", output_name or
                                         f"bundle_{int(time.time()*1000) % 100000}.zip"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in paths:
                p = self._resolve(rel)
                if os.path.isfile(p):
                    z.write(p, self._rel(p))
        return {"file": self._rel(out), "bytes": os.path.getsize(out), "items": len(paths)}

    def run_python(self, code: str, timeout_sec: int = 60, **_) -> dict:
        timeout = max(5, min(int(timeout_sec or 60), 300))
        tmp = self._resolve("_py")
        os.makedirs(tmp, exist_ok=True)
        f = os.path.join(tmp, f"script_{int(time.time()*1000)}.py")
        with open(f, "w") as fh:
            fh.write(code)
        try:
            r = subprocess.run([sys.executable, f], capture_output=True, text=True,
                               timeout=timeout, cwd=self.ws)
            return {"stdout": r.stdout[-8000:], "stderr": r.stderr[-4000:],
                    "returncode": r.returncode}
        except subprocess.TimeoutExpired:
            raise ToolError(f"python timed out after {timeout}s")

    def calculate(self, expression: str = "", **_) -> dict:
        try:
            tree = ast.parse(expression or "0", mode="eval")
            for node in ast.walk(tree):
                if not isinstance(node, _SAFE_NODES):
                    raise ToolError(f"unsupported expression element: {type(node).__name__}")
            env = {k: getattr(math, k) for k in
                   ("sqrt", "sin", "cos", "tan", "log", "log10", "exp", "pi", "e",
                    "floor", "ceil", "factorial", "pow", "gcd")}
            env.update({"abs": abs, "round": round, "min": min, "max": max})
            value = eval(compile(tree, "<calc>", "eval"), {"__builtins__": {}}, env)
            return {"expression": expression, "value": value}
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(f"calc error: {e}")

    def current_datetime(self, timezone: str = "", **_) -> dict:
        now = datetime.now()
        return {"iso": now.isoformat(timespec="seconds"), "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M:%S"), "weekday": now.strftime("%A"),
                "unix": int(now.timestamp()), "note": "server local time"}

    def spawn_subagent(self, task: str, label: str = "", **_) -> dict:
        if self.depth >= self.max_depth - 1 or not self.subagent_runner:
            raise ToolError("subagents unavailable at this depth")
        return self.subagent_runner(task=task, label=label or task[:40])

    # ---------- dispatch ----------
    def execute(self, name: str, args: dict) -> dict:
        fn = getattr(self, name, None)
        if not fn or name.startswith("_"):
            return {"ok": False, "error": f"unknown tool: {name}"}
        try:
            result = fn(**args)
            return {"ok": True, **result}
        except TypeError as e:
            return {"ok": False, "error": f"bad arguments for {name}: {e}"}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}
