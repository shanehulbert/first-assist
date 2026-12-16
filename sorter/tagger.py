"""First Assist - AI describer.

Looks at a few frames from each clip and fills in its Scene, Title, Description,
Keywords, Shot type, Angle and a suggested in/out. Two engines:

  local   a vision model running on this Mac through Ollama (free, private, offline)
  claude  Claude through the Anthropic API (better, small cost, needs an API key and internet)

Results go into each clip's "ai" values. Anything you have typed yourself (the
"review" values) is never overwritten.
"""
import base64, csv, json, os, subprocess, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import library as L
from ingest import find_tool

CLAUDE_MODELS = {  # US$ per million tokens (prompts under 100k tokens)
    "claude-haiku-5-5": {"label": "Claude Haiku 5.5 (fast, cheapest)", "in": 0.10, "out": 0.50},
    "claude-sonnet-5-5": {"label": "Claude Sonnet 5.5 (best descriptions)", "in": 2.00, "out": 10.00},
}
CLAUDE_URL = "https://api.anthropic.com/v1"
FRAMES = {"claude": 6, "local": 4}
IMAGE_SIZES = (768, 1024, 1536)   # "Image size sent to AI": long edge in pixels, both engines
PROXY_HEIGHT = 540                # previews are made at 540 px high (ingest.py)
EST_TOKENS = {"text": 900, "out": 450}  # per clip, plus the frames (worked out from the size), for the cost estimate
# Both apps (First Assist and Keyword Generator) ask Ollama for this same context size. If they asked for
# different sizes, Ollama would reload the model (about 20 s) every time the other app used it.
NUM_CTX = 32768
KEEP_ALIVE_CHOICES = (5, 15, 30, 60)  # minutes the local model stays loaded after the last clip
RECOMMENDED = [  # shown under the local model list; never downloaded by the app
    {"name": "qwen3-vl:4b-instruct", "gb": 3.3, "note": "Small and fast. Suggested new default."},
    {"name": "qwen3-vl:8b-instruct", "gb": 6.1, "note": "Better descriptions, slower."},
    {"name": "gemma3:4b", "gb": 3.3, "note": "Light, reliable keyword lists."},
    {"name": "qwen2.5vl:7b", "gb": 6.0, "note": "The model used until now, kept for comparison."},
]
VISION_HINTS = ("vl", "vision", "llava", "gemma3", "gemma4", "minicpm-v", "moondream", "qwen3.5", "qwen3.6", "mistral-small3")


# ---------- settings and key ----------
def settings():
    import export
    return {**export.DEFAULT_SETTINGS, **L.load_lib().get("settings", {})}


def _secrets_file():
    return os.path.join(L.LIB, "secrets.json")


def get_key():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"].strip()
    try:
        with open(_secrets_file()) as f:
            return (json.load(f).get("anthropic_key") or "").strip()
    except (OSError, ValueError):
        return ""


def set_key(key):
    key = (key or "").strip()
    path = _secrets_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:  # keep other saved secrets (the Notion token)
        with open(path) as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s["anthropic_key"] = key
    with open(path, "w") as f:
        json.dump(s, f)
    os.chmod(path, 0o600)
    return bool(key)


def check_key(key=None):
    """Ask the API to list models: proves the key works and costs nothing."""
    key = key or get_key()
    if not key:
        return {"ok": False, "message": "No API key saved."}
    try:
        _http("GET", f"{CLAUDE_URL}/models?limit=1", headers=_claude_headers(key), timeout=20)
        return {"ok": True, "message": "Key works."}
    except ApiError as e:
        return {"ok": False, "message": e.friendly}


# ---------- http ----------
class ApiError(Exception):
    def __init__(self, status, body, friendly):
        super().__init__(friendly)
        self.status, self.body, self.friendly = status, body, friendly


def _http(method, url, body=None, headers=None, timeout=180):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            msg = json.loads(raw).get("error", {})
            msg = msg.get("message", raw) if isinstance(msg, dict) else str(msg)
        except ValueError:
            msg = raw
        friendly = msg
        if e.code == 401:
            friendly = "Claude didn't accept the API key. Check it in Settings › AI describer."
        elif e.code == 403:
            friendly = "This API key isn't allowed to do that (" + msg + ")."
        elif "credit balance" in msg.lower():
            friendly = "Your Claude API credit has run out. Add credit at platform.claude.com › Billing."
        elif e.code == 429:
            friendly = "Claude is rate-limiting requests. Try again in a minute."
        elif e.code >= 500:
            friendly = "Claude's servers had a problem (" + str(e.code) + "). Try again shortly."
        raise ApiError(e.code, raw, friendly)
    except urllib.error.URLError as e:
        raise ApiError(0, str(e.reason), f"Couldn't connect ({e.reason}).")


def _claude_headers(key):
    return {"x-api-key": key, "anthropic-version": "2023-06-01"}


# ---------- local models (Ollama) ----------
def ollama_status(url=None):
    url = (url or settings().get("ollama_url") or "http://localhost:11434").rstrip("/")
    try:
        tags = _http("GET", f"{url}/api/tags", timeout=4)
    except ApiError:
        return {"running": False, "models": [], "url": url}
    models = []
    for m in tags.get("models", []):
        name = m.get("name") or m.get("model")
        vision = None
        caps = _caps(name, url)
        if caps is not None:
            vision = "vision" in caps
        if vision is None:
            vision = any(h in name.lower() for h in VISION_HINTS)
        size = m.get("size") or 0
        models.append({"name": name, "vision": vision, "gb": round(size / 1e9, 1)})
    return {"running": True, "models": models, "url": url, "recommended": RECOMMENDED, "loaded": _loaded(url)}


_CAPS = {}


def _caps(name, url):
    """What a local model can do (vision, thinking…), from Ollama. None if Ollama doesn't say."""
    if name not in _CAPS:
        try:
            _CAPS[name] = _http("POST", f"{url}/api/show", {"model": name}, timeout=8).get("capabilities")
        except ApiError:
            return None
    return _CAPS[name]


def _loaded(url):
    try:
        return [m.get("name") for m in _http("GET", f"{url}/api/ps", timeout=4).get("models", [])]
    except ApiError:
        return []


def keep_alive(st=None):
    m = int((st or settings()).get("ollama_keep") or 30)
    return f"{m if m in KEEP_ALIVE_CHOICES else 30}m"


def preload(st=None):
    """Load the chosen local model now (in the background), so the first clip doesn't wait for it."""
    st = st or settings()
    model, url = st.get("ollama_model"), (st.get("ollama_url") or "http://localhost:11434").rstrip("/")
    if st.get("ai_engine") != "local" or not model:
        return False

    def go():
        try:
            _http("POST", f"{url}/api/generate", {"model": model, "keep_alive": keep_alive(st),
                                                  "options": {"num_ctx": NUM_CTX}}, timeout=300)
        except ApiError:
            pass  # Ollama not running or model gone: the Settings panel already says so
    threading.Thread(target=go, daemon=True).start()
    return True


# ---------- frames ----------
def image_size(st=None):
    v = int((st or settings()).get("ai_px") or 768)
    return v if v in IMAGE_SIZES else 768


def _proxy_long_edge(clip):
    w, h = float(clip["meta"].get("width") or 16), float(clip["meta"].get("height") or 9)
    return round(PROXY_HEIGHT * max(w, h) / max(1.0, min(w, h)))


def frames(pid, clip, n, size=768):
    """n evenly spaced JPEG frames (bytes) plus their times, at most `size` px on the long edge.
    From the preview when it's big enough, otherwise from the original (read only). Never enlarged."""
    proxy = os.path.join(L.pdir(pid), clip["proxy"]) if clip.get("proxy") else ""
    orig = L.clip_path(clip)
    if proxy and os.path.exists(proxy) and (size <= _proxy_long_edge(clip) or not os.path.exists(orig)):
        src = proxy
    else:
        src = orig if os.path.exists(orig) else proxy
    dur = float(clip["meta"].get("duration") or 0) or 1.0
    out = []
    for k in range(n):
        t = dur * (k + 0.5) / n
        cmd = [find_tool("ffmpeg") or "ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", src, "-frames:v", "1",
               "-vf", f"scale=w='min(iw,{size})':h='min(ih,{size})':force_original_aspect_ratio=decrease",
               "-q:v", "4", "-f", "image2pipe", "-vcodec", "mjpeg", "-"]
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode == 0 and r.stdout:
            out.append((round(t, 2), r.stdout))
    if not out:
        raise RuntimeError("couldn't read frames from the clip")
    return out


# ---------- prompt ----------
SHOT_HELP = ("EST establishing, EWS extreme wide, WS wide (whole subject with surroundings), MWS medium wide (knees up), "
             "MS medium (waist up), MCU medium close-up (chest up), CU close-up (face or object fills frame), "
             "ECU extreme close-up (detail), OTS over the shoulder, Insert (cutaway of an object or detail)")


def schema():
    return {
        "type": "object",
        "properties": {
            "description": {"type": "string"},
            "scene": {"type": "string"},
            "title": {"type": "string"},
            "keywords": {"type": "array", "items": {"type": "string"}},
            "shot_type": {"type": "string", "enum": L.SHOT_TYPES},
            "angle": {"type": "string", "enum": L.ANGLES},
            "suggested_in": {"type": "number"},
            "suggested_out": {"type": "number"},
        },
        "required": ["description", "scene", "title", "keywords", "shot_type", "angle", "suggested_in", "suggested_out"],
        "additionalProperties": False,
    }


def notion_scene_text(project):
    """The linked Notion Production's scenes, for the AI: "Bus (SC04, INT., EVENING)"."""
    import export
    out = []
    for x in export.notion_scenes(project):
        hint = ", ".join(v for v in (export.sc_code(x), x.get("heading"), x.get("location"), x.get("time")) if v)
        out.append(f'"{x["name"]}"' + (f" ({hint})" if hint else ""))
    return out


def _suggest(project):
    """Linked project with Scenes from AI = Notion + AI suggestions (v1.18): the AI may keep its own scene name."""
    if not (project or {}).get("notion"):
        return False
    import sync
    return sync.ai_scenes(project) == "suggest"


def _planned(project, name):
    import export
    return bool(export.find_scene(project, name))


def prompt(project, clip, times, vocab, scenes, names=None):
    m = clip["meta"]
    planned = notion_scene_text(project)
    loc = (clip.get("location") or {}).get("name")
    lines = [
        "You are an assistant editor logging footage for a documentary video editor.",
        f"The images are {len(times)} frames taken evenly through ONE video clip, at "
        + ", ".join(f"{t}s" for t in times) + f" of {round(float(m.get('duration') or 0), 1)}s.",
        f"Project: {project.get('name', '')}." + (f" Filmed near {loc}." if loc else "")
        + (f" Recorded {m.get('recorded', '')[:16].replace('T', ' ')}." if m.get("recorded") else ""),
        "",
        "Describe the clip as a whole and fill in every field:",
        "- description: one or two plain, factual sentences about what is seen and happening. "
        + ("Face recognition has identified these people in the clip: " + people_line(names) + ". Where you can tell "
           "which person on screen is which (for example by age), call them by these first names in the description "
           "and the title. The ages are approximate, only to help tell people apart. Never name anyone else, and if you "
           "can't tell them apart, describe them without names."
           if names else "Don't guess anyone's name or identity."),
        "- title: 2 to 5 words naming what this clip is, specific enough to tell it apart from similar clips (e.g. \"Lute and handpan duo\").",
        ("- scene: the scene from the production's plan that this clip belongs to. Choose exactly one of these, "
         "and give only its name, spelled exactly as shown: " + "; ".join(planned[:80])
         + (". If none of them fits, give an empty string." if not _suggest(project) else
            ". If none of them fits, give a broad label for a new scene that other clips from the same event, activity "
            "or place will share (2 to 4 words, e.g. \"Harbour at dawn\"), not a description of this clip"
            + (", reusing one of these if it fits: " + "; ".join([x for x in scenes if not _planned(project, x)][:40])
               if [x for x in scenes if not _planned(project, x)] else "") + ".") if planned else
         "- scene: a broad group label that many clips from the same event, activity or place will share (2 to 4 words, "
         "e.g. \"Stage music\", \"Exhibition opening\"). It is NOT a description of this clip; the title does that. "
         + ("Use one of these existing scenes unless the clip clearly belongs to a different event or place: "
            + "; ".join(scenes[:40]) + "." if scenes else "Keep it broad so other clips can share it.")),
        "- keywords: 4 to 10 lowercase keywords for searching (subjects, actions, setting, mood). "
        + ("Prefer these existing terms whenever they fit, spelled exactly as shown, and only add new ones when nothing fits: "
           + ", ".join(vocab[:300]) + "." if vocab else ""),
        f"- shot_type: the dominant framing. {SHOT_HELP}.",
        "- angle: camera height relative to the subject.",
        "- suggested_in / suggested_out: the best usable section in seconds, skipping shaky starts, "
        "camera bumps or dead time at either end. Use 0 and the full duration if all of it is usable.",
    ]
    return "\n".join(lines)


# ---------- engines ----------
def ask_claude(images, text, model, key, fmt=None):
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(b).decode()}} for b in images]
    content.append({"type": "text", "text": text})
    body = {"model": model, "max_tokens": 2000, "messages": [{"role": "user", "content": content}],
            "output_config": {"format": {"type": "json_schema", "schema": fmt or schema()}}}
    for attempt in range(4):
        try:
            r = _http("POST", f"{CLAUDE_URL}/messages", body, _claude_headers(key))
            break
        except ApiError as e:
            if e.status in (429, 500, 502, 503, 529) and attempt < 3:
                time.sleep(4 * (attempt + 1))
                continue
            raise
    txt = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
    u = r.get("usage", {})
    price = CLAUDE_MODELS.get(model, CLAUDE_MODELS["claude-haiku-5-5"])
    cost = (u.get("input_tokens", 0) * price["in"] + u.get("output_tokens", 0) * price["out"]) / 1e6
    return _parse(txt), cost


MAX_ANSWER = 2048  # tokens; an answer is usually 150-300. Stops a model that gets stuck repeating itself.
LAST_LOCAL = {}  # Ollama's own counts for the last local request (prompt tokens, load time)


def ask_local(images, text, model, url, fmt=None):
    msg = {"role": "user", "content": text}
    if images:
        msg["images"] = [base64.b64encode(b).decode() for b in images]
    body = {"model": model, "stream": False, "format": fmt or schema(), "keep_alive": keep_alive(),
            "options": {"temperature": 0.2, "num_ctx": NUM_CTX, "num_predict": MAX_ANSWER}, "messages": [msg]}
    if "thinking" in (_caps(model, url.rstrip("/")) or []):
        body["think"] = False   # thinking makes describing much slower and adds nothing here
    try:
        r = _http("POST", f"{url.rstrip('/')}/api/chat", body, timeout=600)
    except ApiError as e:
        if e.status == 0:
            raise ApiError(0, e.body, "The local model isn't reachable. Is Ollama running?")
        if e.status == 404:
            raise ApiError(404, e.body, f"Ollama doesn't have the model “{model}”. Pick one in Settings › AI describer.")
        raise
    LAST_LOCAL.update(prompt_tokens=r.get("prompt_eval_count") or 0, load_s=round((r.get("load_duration") or 0) / 1e9, 1))
    if LAST_LOCAL["prompt_tokens"] >= NUM_CTX - 512:
        raise RuntimeError(f"the request ({LAST_LOCAL['prompt_tokens']} tokens) is too big for the local model's "
                           f"context ({NUM_CTX}). Choose a smaller image size in Settings › AI describer.")
    if r.get("done_reason") == "length":
        raise RuntimeError("the local model got stuck repeating itself and was stopped. Try the clip again, or another model")
    return _parse(r.get("message", {}).get("content", "")), 0.0


def _parse(txt):
    txt = (txt or "").strip()
    try:
        return json.loads(txt)
    except ValueError:
        a, b = txt.find("{"), txt.rfind("}")
        if a >= 0 and b > a:
            return json.loads(txt[a:b + 1])
        raise RuntimeError("the model didn't return usable JSON")


def _pick(value, allowed):
    v = str(value or "").strip().lower()
    return next((a for a in allowed if a.lower() == v), "")


def clean(res, clip):
    dur = float(clip["meta"].get("duration") or 0)
    i = max(0.0, min(dur, float(res.get("suggested_in") or 0)))
    o = max(0.0, min(dur, float(res.get("suggested_out") or dur)))
    if o - i < 0.5:
        i, o = 0.0, dur
    kws = [str(k).strip().lower() for k in res.get("keywords") or [] if str(k).strip()]
    return {"description": str(res.get("description", "")).strip(),
            "scene": str(res.get("scene", "")).strip()[:60],
            "title": str(res.get("title", "")).strip()[:60],
            "keywords": [k for k in L.normalize(list(dict.fromkeys(kws))) if k.lower() not in L.blocked_terms()][:12],
            "shot_type": _pick(res.get("shot_type"), L.SHOT_TYPES),
            "angle": _pick(res.get("angle"), L.ANGLES),
            "suggested_in": round(i, 2), "suggested_out": round(o, 2)}


# ---------- running ----------
def engine_label(engine, st=None):
    st = st or settings()
    if engine == "claude":
        m = st.get("claude_model") or "claude-haiku-5-5"
        return CLAUDE_MODELS.get(m, {"label": m})["label"].split(" (")[0]
    return "Local: " + (st.get("ollama_model") or "?")


def est_tokens_in(size=768):
    """Claude counts an image as about width × height / 750 tokens (16:9 frames assumed)."""
    return EST_TOKENS["text"] + FRAMES["claude"] * round(size * size * 9 / 16 / 750)


def estimate(n, model=None):
    st = settings()
    price = CLAUDE_MODELS.get(model or st.get("claude_model") or "claude-haiku-5-5") or CLAUDE_MODELS["claude-haiku-5-5"]
    return round(n * (est_tokens_in(image_size(st)) * price["in"] + EST_TOKENS["out"] * price["out"]) / 1e6, 4)


def log_timing(pid, row):
    """One line per clip in the project's ai-timing.csv (in the library, never in the code folder)."""
    path = os.path.join(L.pdir(pid), "ai-timing.csv")
    new = not os.path.exists(path)
    try:
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "app", "engine", "model", "image_px", "seconds", "keywords_returned",
                            "keywords_kept", "missing_terms", "clip", "result"])
            w.writerow(row)
    except OSError:
        pass  # a log that can't be written never stops describing


def pick_clips(pid, scope, ids=None):
    cat = L.load_cat(pid)
    cs = cat["clips"]
    if scope == "ids":
        return [cid for cid in (ids or []) if cid in cs]
    if scope == "all":
        return list(cs)
    return [cid for cid, c in cs.items() if not (c.get("ai") or {}).get("description")]  # untagged


def describe(pid, ids, engine, nested=False):
    """Describe the given clips. Runs inside a background thread."""
    st = settings()
    if not nested:
        if L.STATUS.get(pid, {}).get("state") == "running":
            return
        L._set(pid, state="running", failed=0, message="")
    label = engine_label(engine, st)
    L._set(pid, stage=f"Describing clips ({label})", done=0, total=len(ids), cost=0.0, cancel=False, plan=[])
    if engine == "claude":
        key = get_key()
        if not key:
            L._set(pid, state="error" if not nested else "running", message="No Claude API key yet. Add one in Settings › AI describer.")
            return
        model = st.get("claude_model") or "claude-haiku-5-5"
    else:
        url = st.get("ollama_url") or "http://localhost:11434"
        model = st.get("ollama_model") or ""
        if not model:
            L._set(pid, state="error" if not nested else "running", message="Choose a local model in Settings › AI describer.")
            return
    p = L.project(pid) or {}
    lib = L.load_lib()
    vocab = [v["term"] for v in lib.get("vocab", []) if v.get("pinned")] + \
            [v["term"] for v in lib.get("vocab", []) if not v.get("pinned")]
    px = image_size(st)
    totals = {"done": 0, "cost": 0.0, "failed": 0, "fatal": "", "secs": []}
    lock = threading.Lock()

    def _log_fail(cid, name, t0, why):
        log_timing(pid, [datetime.now().isoformat(timespec="seconds"), "First Assist", engine, model, px,
                         round(time.time() - t0, 1), "", "", "", name, "failed: " + why])

    def one(cid):
        if totals["fatal"] or L.STATUS.get(pid, {}).get("cancel"):
            return
        name = cid
        t0 = time.time()
        try:
            with L.LOCK:
                cat = L.load_cat(pid)
            clip = cat["clips"].get(cid)
            if not clip:
                return
            name = clip.get("file", cid)
            scenes = sorted({(c["review"].get("scene") or c["ai"].get("scene") or "") for c in cat["clips"].values()} - {""})
            t0 = time.time()   # the clock starts at the frames, not while waiting for the catalogue
            fr = frames(pid, clip, FRAMES[engine], px)
            names = named_people(clip, lib, st) if st.get("ai_names", True) else []
            text = prompt(p, clip, [t for t, _ in fr], vocab, scenes, names)
            imgs = [b for _, b in fr]
            res, cost = ask_claude(imgs, text, model, key) if engine == "claude" else ask_local(imgs, text, model, url)
            returned = len(res.get("keywords") or [])
            res = clean(res, clip)
            if p.get("notion"):  # linked: a Notion scene, by its exact name; else the AI's own name if suggestions are on
                import export
                hit = export.find_scene(p, str(res.get("scene", "")).strip().strip('"'))
                res["scene"] = hit["name"] if hit else (str(res.get("scene", "")).strip().strip('"')[:60] if _suggest(p) else "")
            secs = round(time.time() - t0, 1)
            res["seconds"], res["image_px"] = secs, px
            log_timing(pid, [datetime.now().isoformat(timespec="seconds"), "First Assist", engine, model, px, secs,
                             returned, len(res["keywords"]), "", name, "ok"])
            with L.LOCK:
                cat = L.load_cat(pid)
                c = cat["clips"].get(cid)
                if c:
                    c["ai"].update(res)
                    c["ai"]["source"] = label
                    c["ai"]["cost"] = round(cost or 0, 5)
                    c["ai"]["described"] = datetime.now().isoformat(timespec="seconds")
                    c["ai"].pop("names_undo", None)  # a fresh description: the old names undo no longer applies
                    if names:
                        c["ai"]["names_for"] = sorted(x["id"] for x in names)
                    else:
                        c["ai"].pop("names_for", None)
                    L.save_cat(pid, cat)
            with lock:
                totals["cost"] += cost
                totals["secs"].append(secs)
        except ApiError as e:
            _log_fail(cid, name, t0, e.friendly)
            with lock:
                totals["failed"] += 1
                if e.status in (0, 401, 403, 404) or "credit" in e.friendly.lower():
                    totals["fatal"] = e.friendly
                else:
                    L._set(pid, message=f"{name}: {e.friendly}")
        except Exception as e:  # noqa: BLE001 - one bad clip shouldn't stop the run
            _log_fail(cid, name, t0, str(e))
            with lock:
                totals["failed"] += 1
                L._set(pid, message=f"{name}: {e}")
        finally:
            with lock:
                totals["done"] += 1
                L._set(pid, done=totals["done"], cost=round(totals["cost"], 4), failed=totals["failed"])

    workers = 3 if engine == "claude" else 1
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, ids))

    ok = totals["done"] - totals["failed"]
    tidy = ""
    if ok > 1 and not totals["fatal"] and not L.STATUS.get(pid, {}).get("cancel"):
        L._set(pid, stage="Tidying scenes", done=0, total=0)
        try:
            a, b = tidy_scenes(pid, engine, st)
            if a != b:
                tidy = f" · scenes tidied {a} → {b}"
        except Exception as e:  # noqa: BLE001 - descriptions are already saved
            tidy = f" · couldn't tidy scenes ({getattr(e, 'friendly', e)})"
    msg = f"Described {ok} clip{'s' if ok != 1 else ''} with {label}" + tidy
    if totals["secs"]:
        msg += f" · {sum(totals['secs']) / len(totals['secs']):.1f} s a clip on average"
    if engine == "claude":
        msg += f" · cost about US${totals['cost']:.3f}"
    if totals["failed"]:
        msg += f" · {totals['failed']} failed"
    if L.STATUS.get(pid, {}).get("cancel"):
        msg += " · stopped"
    if totals["fatal"]:
        msg = totals["fatal"] + (f" ({ok} described before that)" if ok else "")
    if nested:
        L._set(pid, message=msg)
    else:
        L._set(pid, state="error" if totals["fatal"] else "idle", stage="Done", message=msg, cancel=False)


# ---------- people's names in titles and descriptions (v1.18) ----------
NAMES_TOKENS = {"in": 500, "out": 160}  # per clip, text only, for the cost estimate


def first_name(person):
    return ((person.get("given") or person.get("name") or "").split() or [""])[0]


def age_text(born, recorded):
    """How old someone was in a clip: "8 months old", "3 years old", or from a year alone "about 1 to 2 years old"."""
    if not born or not recorded:
        return ""
    try:
        ry, rm, rd = int(recorded[:4]), int(recorded[5:7]), int(recorded[8:10])
        by = int(born[:4])
    except (ValueError, IndexError):
        return ""
    if len(born) >= 7:
        bm, bd = int(born[5:7]), int(born[8:10]) if len(born) >= 10 else 1
        months = (ry - by) * 12 + (rm - bm) - (1 if rd < bd else 0)
        if months < 0:
            return ""
        if months < 24:
            return f"{months} month{'s' if months != 1 else ''} old"
        return f"{months // 12} years old"
    d = ry - by
    if d < 0:
        return ""
    return "under 1 year old" if d == 0 else "under 2 years old" if d == 1 else f"about {d - 1} to {d} years old"


def named_people(clip, lib, st=None):
    """The people the AI may name in this clip: tagged by you, or recognised with a green light, and not turned off
    in People. [{"id", "first", "age"}]."""
    st = st or settings()
    green = st.get("conf_green", 70)
    rv, ai = clip.get("review") or {}, clip.get("ai") or {}
    removed = set(rv.get("people_removed") or [])
    ids = list(dict.fromkeys((rv.get("people") or []) + [x["id"] for x in ai.get("people") or []
                                                          if (x.get("conf") or 0) >= green]))
    byid = {p["id"]: p for p in lib.get("people") or []}
    out = []
    for i in ids:
        p = byid.get(i)
        if not p or i in removed or p.get("name_ai") is False or not first_name(p):
            continue
        out.append({"id": i, "first": first_name(p), "age": age_text(p.get("born"), clip["meta"].get("recorded") or "")})
    return out


def people_line(names):
    return ", ".join(f"{x['first']} ({x['age'] or 'age not given'})" for x in names)


def names_due(pid, cat=None, lib=None, st=None):
    """Clips with an AI description and recognised people that haven't been offered those names yet."""
    cat = cat or L.load_cat(pid)
    lib, st = lib or L.load_lib(), st or settings()
    out = []
    for cid, c in cat["clips"].items():
        ai, rv = c.get("ai") or {}, c.get("review") or {}
        if c.get("removed") or not ai.get("description") or (rv.get("title") and rv.get("description")):
            continue
        names = named_people(c, lib, st)
        if names and sorted(x["id"] for x in names) != ai.get("names_for"):
            out.append(cid)
    return out


def names_estimate(n, model=None):
    st = settings()
    price = CLAUDE_MODELS.get(model or st.get("claude_model") or "claude-haiku-5-5") or CLAUDE_MODELS["claude-haiku-5-5"]
    return round(n * (NAMES_TOKENS["in"] * price["in"] + NAMES_TOKENS["out"] * price["out"]) / 1e6, 4)


NAMES_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "description": {"type": "string"}, "named": {"type": "boolean"},
                   "reason": {"type": "string"}},
    "required": ["title", "description", "named", "reason"], "additionalProperties": False,
}


def _names_file(pid):
    return os.path.join(L.pdir(pid), "names-run.json")


def names_result(pid):
    try:
        with open(_names_file(pid), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save_names_result(pid, run):
    with open(_names_file(pid), "w", encoding="utf-8") as f:
        json.dump(run, f, indent=1)


def names_close(pid):
    try:
        os.remove(_names_file(pid))
    except OSError:
        pass
    return {"ok": True}


def names_text(names, title, desc):
    return "\n".join([
        "You are an assistant editor. Below are the title and description an AI wrote for one video clip.",
        "Face recognition has identified these people in the clip: " + people_line(names) + ".",
        "Rewrite the title and description so they call these people by their first names, wherever the text clearly "
        "refers to them and you can tell which person is which (for example by age: a baby, a toddler, a man). "
        "Keep everything else the same: the same facts, length and plain style. The title stays 2 to 6 words. "
        "Don't add people or facts that aren't in the text, and don't name anyone you can't match for certain. "
        "A name can replace a word like man or child, or be added to it (\"baby Sam\"). "
        "Face recognition is reliable: these people are in the clip. The ages are approximate and only help tell people "
        "apart, so don't hold back because an age seems a little off for what someone is doing. When only one recognised "
        "person fits a person in the text (the only child, the only adult), name them.",
        "Set named to true if you used at least one name. If you used none, set named to false, return the text "
        "unchanged, and give the reason in one short sentence, e.g. \"Two toddlers and the text doesn't say which is which.\" "
        "Otherwise leave reason empty.",
        "",
        f"Title: {title}",
        f"Description: {desc}",
    ])


def name_people(pid, ids, engine):
    """Rewrite the AI title and description of these clips with people's first names. Text only. Background thread."""
    st = settings()
    L._set(pid, state="running", stage="Naming people", done=0, total=len(ids), cost=0.0, cancel=False, plan=[],
           failed=0, message="")
    label = engine_label(engine, st)
    if engine == "claude":
        key, model = get_key(), st.get("claude_model") or "claude-haiku-5-5"
        if not key:
            L._set(pid, state="error", message="No Claude API key yet. Add one in Settings › AI describer.")
            return
    else:
        url, model = st.get("ollama_url") or "http://localhost:11434", st.get("ollama_model") or ""
        if not model:
            L._set(pid, state="error", message="Choose a local model in Settings › AI describer.")
            return
    lib = L.load_lib()
    rows, tot, lock = {}, {"done": 0, "cost": 0.0, "failed": 0, "fatal": ""}, threading.Lock()

    def one(cid):
        if tot["fatal"] or L.STATUS.get(pid, {}).get("cancel"):
            return
        try:
            with L.LOCK:
                c = L.load_cat(pid)["clips"].get(cid)
            if not c:
                return
            names = named_people(c, lib, st)
            ai, rv = c["ai"], c["review"]
            if not names or not ai.get("description"):
                return
            mine_t, mine_d = bool(rv.get("title")), bool(rv.get("description"))
            title, desc = rv.get("title") or ai.get("title") or "", rv.get("description") or ai.get("description") or ""
            text = names_text(names, title, desc)
            res, cost = (ask_claude([], text, model, key, fmt=NAMES_SCHEMA) if engine == "claude"
                         else ask_local([], text, model, url, fmt=NAMES_SCHEMA))
            nt, nd = str(res.get("title") or "").strip()[:60], str(res.get("description") or "").strip()
            named = bool(res.get("named")) and nt and nd
            row = {"id": cid, "file": c.get("file", cid), "title_old": title, "title_new": title, "changed": False,
                   "reason": "", "your_title": mine_t}
            with L.LOCK:
                cat = L.load_cat(pid)
                cc = cat["clips"].get(cid)
                if cc:
                    old = {"title": cc["ai"].get("title", ""), "description": cc["ai"].get("description", "")}
                    new = {"title": old["title"] if mine_t else nt, "description": old["description"] if mine_d else nd}
                    if named and new != old:
                        cc["ai"].update(new)
                        cc["ai"]["names_undo"] = {**old, "named": new}
                        row.update(changed=True, title_new=title if mine_t else nt)
                        if mine_t:
                            row["reason"] = "Your title kept; the description now has the names."
                        elif new["title"] == old["title"]:
                            row["reason"] = "The title stays as it was; the description now has the names."
                    else:
                        row["reason"] = str(res.get("reason") or "").strip() or "The AI couldn't tell who is who."
                    cc["ai"]["names_for"] = sorted(x["id"] for x in names)
                    L.save_cat(pid, cat)
            with lock:
                rows[cid] = row
                tot["cost"] += cost
        except ApiError as e:
            with lock:
                tot["failed"] += 1
                if e.status in (0, 401, 403, 404) or "credit" in e.friendly.lower():
                    tot["fatal"] = e.friendly
                L._set(pid, message=e.friendly)
        except Exception as e:  # noqa: BLE001 - one clip shouldn't stop the run
            with lock:
                tot["failed"] += 1
                L._set(pid, message=f"{cid}: {e}")
        finally:
            with lock:
                tot["done"] += 1
                L._set(pid, done=tot["done"], cost=round(tot["cost"], 4), failed=tot["failed"])

    with ThreadPoolExecutor(3 if engine == "claude" else 1) as ex:
        list(ex.map(one, ids))
    out = [rows[i] for i in ids if i in rows]
    n = sum(r["changed"] for r in out)
    _save_names_result(pid, {"when": datetime.now().isoformat(timespec="seconds"), "engine": label,
                             "cost": round(tot["cost"], 4), "failed": tot["failed"], "rows": out})
    msg = f"Named people in {n} of {len(out)} clip{'s' if len(out) != 1 else ''} with {label}"
    if engine == "claude":
        msg += f" · cost about US${tot['cost']:.3f}"
    if tot["failed"]:
        msg += f" · {tot['failed']} failed"
    if L.STATUS.get(pid, {}).get("cancel"):
        msg += " · stopped"
    if tot["fatal"]:
        msg = tot["fatal"] + (f" ({n} named before that)" if n else "")
    L._set(pid, state="error" if tot["fatal"] else "idle", stage="Done", message=msg, cancel=False)


def start_names(pid, engine=None, ids=None):
    engine = engine or L.project_engine(pid)
    if engine not in ("claude", "local"):
        return {"error": "Choose Local or Claude first, in Settings › AI describer."}
    if L.STATUS.get(pid, {}).get("state") == "running":
        return {"error": "This project is busy. Try again when the current job finishes."}
    todo = [i for i in (ids or names_due(pid))]
    if not todo:
        return {"error": "No clips need names: every clip with recognised people has had them offered."}
    threading.Thread(target=name_people, args=(pid, todo, engine), daemon=True).start()
    return {"ok": True, "count": len(todo)}


def names_undo(pid, ids=None):
    """Put back the title and description from before the names were added (all of the last run's, or these clips).
    A clip described again since then is left alone."""
    run = names_result(pid) or {"rows": []}
    want = set(ids) if ids else {r["id"] for r in run["rows"] if r.get("changed") and not r.get("undone")}
    done = []
    with L.LOCK:
        cat = L.load_cat(pid)
        for cid in want:
            c = cat["clips"].get(cid)
            u = (c or {}).get("ai", {}).get("names_undo")
            if not u:
                continue
            if {"title": c["ai"].get("title", ""), "description": c["ai"].get("description", "")} == u.get("named"):
                c["ai"]["title"], c["ai"]["description"] = u["title"], u["description"]
                done.append(cid)
            c["ai"].pop("names_undo", None)  # names_for stays, so the clip isn't offered the same names again
        L.save_cat(pid, cat)
    if run["rows"]:
        for r in run["rows"]:
            if r["id"] in done:
                r["undone"] = True
        if os.path.exists(_names_file(pid)):
            _save_names_result(pid, run)
    return {"ok": True, "undone": len(done)}


TIDY_SCHEMA = {
    "type": "object",
    "properties": {"mapping": {"type": "array", "items": {
        "type": "object", "properties": {"label": {"type": "string"}, "scene": {"type": "string"}},
        "required": ["label", "scene"], "additionalProperties": False}}},
    "required": ["mapping"], "additionalProperties": False,
}


def tidy_scenes(pid, engine, st=None):
    """Merge the AI's scene labels into a small shared set, looking at the whole project at once.
    Scenes you typed yourself are kept exactly and used as anchors. Returns (before, after) counts."""
    st = st or settings()
    with L.LOCK:
        cat = L.load_cat(pid)
    clips = sorted(cat["clips"].values(), key=lambda c: (c["meta"].get("recorded", ""), c["file"]))
    import export
    proj = L.project(pid) or {}
    days = export.shoot_days(clips, proj)
    planned = [x["name"] for x in export.notion_scenes(proj)]  # linked to Notion: its scenes are fixed anchors
    fixed = sorted({c["review"].get("scene") for c in clips if c["review"].get("scene")} | set(planned))
    groups = {}
    for c in clips:
        if c["review"].get("scene") or not c["ai"].get("scene"):
            continue
        if planned and export.find_scene(proj, c["ai"]["scene"]):
            continue  # already a Notion scene
        g = groups.setdefault(c["ai"]["scene"], {"n": 0, "times": [], "titles": []})
        g["n"] += 1
        rec = c["meta"].get("recorded") or ""
        if rec:
            g["times"].append(f"{export.clip_day(c, days, proj)} {rec[11:16]}")
        if len(g["titles"]) < 3 and c["ai"].get("title"):
            g["titles"].append(c["ai"]["title"])
    if len(groups) < (1 if planned else 2):
        return len(groups), len(groups)
    n = sum(g["n"] for g in groups.values())
    target = min(len(groups) + len(fixed), max(3, -(-(n + len(fixed)) // 4)))  # about 1 per 4 clips, at least 3
    lines = [f'- "{k}": {g["n"]} clip{"s" if g["n"] != 1 else ""}'
             + (f', filmed {g["times"][0]}' + (f' to {g["times"][-1]}' if g["times"][-1] != g["times"][0] else "") if g["times"] else "")
             + (f', e.g. {"; ".join(g["titles"])}' if g["titles"] else "")
             for k, g in groups.items()]
    text = "\n".join([
        "You are an assistant editor tidying the scene labels of a video project so related clips share one scene.",
        f"Project: {proj.get('name', '')}.",
        ("Scenes the editor set by hand (keep these names exactly, and reuse them when a label belongs with them): "
         + "; ".join(fixed) + ".") if fixed else "",
        "Current AI scene labels, with how many clips use each, when they were filmed, and example clip titles:",
        *lines,
        "",
        ("These scenes come from the production's plan. For EVERY label above, give the planned scene it belongs to, spelled "
         "exactly as listed. If a label clearly fits none of them, give the label itself unchanged." if planned and not _suggest(proj) else
         "These scenes come from the production's plan. For EVERY label above, give the planned scene it belongs to, spelled "
         "exactly as listed. Labels that clearly fit none of them become new scenes: merge those that are the same event, "
         "activity or place into one short, broad name (2 to 4 words). Return one entry for EVERY label above." if planned else
        f"Merge labels that are the same event, activity or place into one shared scene. Aim for roughly {target} scenes in total: "
        "fewer if the clips really are one event, more if they are clearly different events or places. "
        "Clips filmed in the same place within a few minutes of each other usually belong together. Use short, broad names "
        "(2 to 4 words, e.g. \"Stage music\", \"Exhibition opening\"). Return one entry for EVERY label above, giving the scene it becomes."),
    ])
    if engine == "claude":
        res, _ = ask_claude([], text, st.get("claude_model") or "claude-haiku-5-5", get_key(), fmt=TIDY_SCHEMA)
    else:
        res, _ = ask_local([], text, st.get("ollama_model"), st.get("ollama_url") or "http://localhost:11434", fmt=TIDY_SCHEMA)
    fixed_ci = {f.lower(): f for f in fixed}
    mapping = {}
    for m in res.get("mapping") or []:
        old, new = str(m.get("label", "")).strip(), str(m.get("scene", "")).strip()[:60]
        if old in groups and new:
            hit = export.find_scene(proj, new) if planned else None
            mapping[old] = hit["name"] if hit else fixed_ci.get(new.lower(), new)
    # keep identical names identical regardless of capitalisation
    canon = {}
    for v in mapping.values():
        canon.setdefault(v.lower(), v)
    with L.LOCK:
        cat = L.load_cat(pid)
        for c in cat["clips"].values():
            s_ = c["ai"].get("scene")
            if not c["review"].get("scene") and s_ in mapping:
                c["ai"]["scene"] = canon[mapping[s_].lower()]
        L.save_cat(pid, cat)
        after = {c["ai"].get("scene") for c in cat["clips"].values() if not c["review"].get("scene") and c["ai"].get("scene")}
    return len(groups), len(after)


def start_tidy(pid, engine=None):
    engine = engine or L.project_engine(pid)
    if engine not in ("claude", "local"):
        return {"error": "Choose Local or Claude first, in Settings › AI describer."}
    if L.STATUS.get(pid, {}).get("state") == "running":
        return {"error": "This project is busy. Try again when the current job finishes."}

    def run():
        L._set(pid, state="running", stage="Tidying scenes", done=0, total=0, message="", failed=0, plan=[])
        try:
            a, b = tidy_scenes(pid, engine)
            L._set(pid, state="idle", stage="Done", message=f"Scenes tidied: {a} → {b}")
        except Exception as e:  # noqa: BLE001
            L._set(pid, state="error", stage="Done", message=f"Couldn't tidy scenes: {getattr(e, 'friendly', e)}")
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}


def start(pid, scope="untagged", ids=None, engine=None):
    engine = engine or L.project_engine(pid)
    if engine not in ("claude", "local"):
        return {"error": "Choose Local or Claude first, in Settings › AI describer."}
    if L.STATUS.get(pid, {}).get("state") == "running":
        return {"error": "This project is busy. Try again when the current job finishes."}
    todo = pick_clips(pid, scope, ids)
    if not todo:
        return {"error": "No clips to describe." + (" All clips already have descriptions; choose “All clips” to redo them." if scope == "untagged" else "")}
    threading.Thread(target=describe, args=(pid, todo, engine), daemon=True).start()
    return {"ok": True, "count": len(todo), "engine": engine}


def cancel(pid):
    L._set(pid, cancel=True)
    return {"ok": True}
