"""First Assist - link to a Notion video production system (optional).

Notion plans, First Assist logs the footage, Resolve cuts. Nothing here runs unless a
Notion token has been saved in Settings, so people without Notion never see it.

The token lives in library/secrets.json (like the Claude key). The database IDs live in
library.json settings, never in the code.
"""
import json, os, re, urllib.error, urllib.request

import library as L

API = "https://api.notion.com/v1"
VERSION = "2025-09-03"  # the data sources version of the API
# key -> label shown in Settings. The IDs themselves come from the library, not from here.
DATABASES = {"productions": "Video Productions", "episodes": "Video Episodes", "scenes": "Scenes",
             "characters": "Characters", "assets": "Production Assets"}


class NotionError(Exception):
    def __init__(self, status, code, friendly):
        super().__init__(friendly)
        self.status, self.code, self.friendly = status, code, friendly


# ---------- token ----------
def _secrets():
    try:
        with open(os.path.join(L.LIB, "secrets.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def get_token():
    return (_secrets().get("notion_token") or "").strip()


def set_token(token):
    s = _secrets()
    s["notion_token"] = (token or "").strip()
    if not s["notion_token"]:
        s.pop("notion_token")
    path = os.path.join(L.LIB, "secrets.json")
    os.makedirs(L.LIB, exist_ok=True)
    with open(path, "w") as f:
        json.dump(s, f)
    os.chmod(path, 0o600)


# ---------- http ----------
_GUARD = None


def _guard_ids():
    """Testing only (FA_REAL_LIBRARY=<real library>[:<another>]): every Notion ID those libraries know, except the
    ones the test library itself is linked to (the shared databases and the test production). So a test library can
    write to its test production but never to a real production's pages. Read once."""
    global _GUARD
    if _GUARD is None:
        import re as _re
        ids = set()
        roots = [r for r in os.environ.get("FA_REAL_LIBRARY", "").split(os.pathsep) if r]
        for dirpath, _, files in (w for r in roots for w in os.walk(r)):
            for f in files:
                if f.endswith(".json"):
                    try:
                        txt = open(os.path.join(dirpath, f), encoding="utf-8").read()
                    except OSError:
                        continue
                    ids.update(m.replace("-", "") for m in _re.findall(
                        r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}", txt))
        own = set()  # what this (test) library is linked to itself stays allowed: the test production and its records
        for dirpath, _, files in os.walk(L.LIB):
            for f in files:
                if f.endswith(".json"):
                    try:
                        own.update(m.replace("-", "") for m in _re.findall(
                            r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}",
                            open(os.path.join(dirpath, f), encoding="utf-8").read()))
                    except OSError:
                        pass
        _GUARD = ids - own
    return _GUARD


def _check_guard(method, path, body):
    if method == "GET" or not os.environ.get("FA_REAL_LIBRARY"):
        return
    blob = (path + json.dumps(body or {})).replace("-", "")
    import re as _re
    for m in _re.findall(r"[0-9a-f]{32}", blob):
        if m in _guard_ids():
            raise NotionError(0, "guard", "Test safety guard: this would write to your real Notion, so it was stopped.")


def _http(method, path, body=None, token=None, timeout=60):
    _check_guard(method, path, body)
    token = token or get_token()
    if not token:
        raise NotionError(0, "no_token", "Notion isn't connected. Add the Notion token in Settings first.")
    req = urllib.request.Request(f"{API}/{path.lstrip('/')}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Notion-Version": VERSION,
                                          "Content-Type": "application/json"})
    for attempt in range(4):  # Notion allows about 3 requests a second: wait and retry when it says so
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if (e.code == 429 or e.code >= 500) and attempt < 3:
                import time
                time.sleep(min(30.0, float(e.headers.get("Retry-After") or 0) or 1.5 * (attempt + 1)))
                continue
            _raise(e)
        except urllib.error.URLError as e:
            raise NotionError(0, "network", f"Couldn't reach Notion ({e.reason}). Check the internet connection.")


def _raise(e):
    """Turn Notion's error into a plain-English NotionError."""
    raw = e.read().decode("utf-8", "replace")
    try:
        j = json.loads(raw)
    except ValueError:
        j = {}
    code, msg = j.get("code", ""), j.get("message", raw[:200])
    if e.code == 401:
        friendly = "Notion didn't accept the token. Check it in Settings › Notion."
    elif e.code == 404 or code == "object_not_found":
        friendly = "Notion can't find that, or it isn't shared with your Notion connection (in Notion: the database's ••• menu › Connections)."
    elif e.code == 403:
        friendly = "Your Notion connection isn't allowed to do that in Notion (" + msg + ")."
    elif e.code == 429:
        friendly = "Notion is limiting requests. Try again in a minute."
    elif e.code >= 500:
        friendly = f"Notion's servers had a problem ({e.code}). Try again shortly."
    else:
        friendly = msg
    raise NotionError(e.code, code, friendly)


def check_token(token=None):
    """Ask Notion who the token belongs to: proves it works, changes nothing."""
    try:
        me = _http("GET", "users/me", token=token, timeout=20)
        name = (me.get("bot") or {}).get("workspace_name") or me.get("name") or "Notion"
        return {"ok": True, "message": f"Connected to {name}."}
    except NotionError as e:
        return {"ok": False, "message": e.friendly}


# ---------- database IDs ----------
def clean_id(s):
    """Accept an ID with or without dashes, or a Notion link that contains one."""
    s = str(s or "").split("?")[0].split("#")[0]  # a link's ?v= part is a view ID, not the database
    m = re.findall(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}", s, re.I)
    if not m:
        return ""
    h = m[-1].replace("-", "").lower()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def ids():
    return L.load_lib().get("settings", {}).get("notion_ids") or {}


def save_ids(new):
    with L.LOCK:
        lib = L.load_lib()
        cur = lib["settings"].get("notion_ids") or {}
        for k in DATABASES:
            if k in (new or {}):
                v = clean_id(new[k])
                if v:
                    cur[k] = v
                else:
                    cur.pop(k, None)
        lib["settings"]["notion_ids"] = cur
        lib["settings"].pop("notion_ds", None)  # IDs changed: test again
        L.save_lib(lib)
    return cur


def _title(obj):
    return "".join(t.get("plain_text", "") for t in obj.get("title") or []) or obj.get("name") or ""


def check_ids():
    """Look up each saved ID. The current API wants data source IDs; if a database ID was
    given instead, use its first data source. Read-only."""
    out, ds = {}, {}
    for k, label in DATABASES.items():
        i = ids().get(k)
        if not i:
            out[k] = {"ok": False, "missing": True, "message": "No ID yet."}
            continue
        try:
            d = _http("GET", f"data_sources/{i}")
            ds[k] = d["id"]
            out[k] = {"ok": True, "form": "data source", "title": _title(d), "properties": len(d.get("properties") or {})}
            continue
        except NotionError as e:
            if e.status in (0, 401, 429) or e.status >= 500:
                out[k] = {"ok": False, "message": e.friendly}
                continue
            first = e
        try:
            db = _http("GET", f"databases/{i}")
            srcs = db.get("data_sources") or []
            if not srcs:
                raise NotionError(404, "", "That database has no data source.")
            d = _http("GET", f"data_sources/{srcs[0]['id']}")
            ds[k] = d["id"]
            out[k] = {"ok": True, "form": "database", "title": _title(d), "properties": len(d.get("properties") or {}),
                      "note": "This is a database ID; using its data source." + (" It has more than one data source." if len(srcs) > 1 else "")}
        except NotionError:
            out[k] = {"ok": False, "message": first.friendly}
    with L.LOCK:
        lib = L.load_lib()
        lib["settings"]["notion_ds"] = ds
        L.save_lib(lib)
    return out


def status():
    s = L.load_lib().get("settings", {})
    return {"has_token": bool(get_token()), "ids": s.get("notion_ids") or {}, "ds": s.get("notion_ds") or {},
            "databases": DATABASES}


# ---------- reading the plan (link a project to a Production) ----------
# Property names in the First Assist Notion template. Kept here, in one place, so they're easy to change.
P_PROD = {"name": "Name", "file_code": "File Code", "status": "Status", "series": "Video Series",
          "episodes": "Episodes➚", "scenes": "Scenes", "characters": "Characters ➚"}
P_EP = {"title": "Episode Title", "num": "Episode #", "production": "Production ⇱"}
P_SCENE = {"name": "Scene Name", "num": "SC#", "heading": "Slug: Heading", "time": "Slug: Time",
           "location": "Slug: Location", "slug": "\\ Slug Line",
           "production": "Video Productions", "episodes": "Video Episodes"}
P_CHAR = {"name": "Name", "productions": "Productions ➚"}


def _ds(key):
    d = status()["ds"].get(key)
    if not d:
        raise NotionError(0, "no_ids", "Notion's databases haven't been checked yet. Open Settings › Notion and click Check databases.")
    return d


def _val(prop):
    """A property's plain value: text, number, select name, or a list of related page IDs."""
    if not prop:
        return None
    t = prop.get("type")
    v = prop.get(t)
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in v or []).strip()
    if t == "number":
        return v
    if t in ("select", "status"):
        return (v or {}).get("name", "")
    if t == "multi_select":
        return [o.get("name", "") for o in v or []]
    if t == "relation":
        return [r["id"] for r in v or []]
    if t == "formula":
        return (v or {}).get((v or {}).get("type"))
    return v


def _query(key, flt=None, sorts=None):
    out, cursor = [], None
    while True:
        body = {"page_size": 100}
        if flt:
            body["filter"] = flt
        if sorts:
            body["sorts"] = sorts
        if cursor:
            body["start_cursor"] = cursor
        r = _http("POST", f"data_sources/{_ds(key)}/query", body)
        out += r.get("results", [])
        if not r.get("has_more"):
            return out
        cursor = r.get("next_cursor")


def _related(prop_name, page_id):
    return {"property": prop_name, "relation": {"contains": page_id}}


def productions():
    """Every Production the connection can see, for the link list. Read-only."""
    out = []
    ep_prod = {}  # episode -> its productions, so scenes linked only to an episode still count
    for e in _query("episodes"):
        ep_prod[e["id"]] = _val(e.get("properties", {}).get(P_EP["production"])) or []
    per_prod = {}
    for sc in _query("scenes"):
        sp = sc.get("properties", {})
        prods = set(_val(sp.get(P_SCENE["production"])) or [])
        for eid in _val(sp.get(P_SCENE["episodes"])) or []:
            prods.update(ep_prod.get(eid, []))
        for pid in prods:
            per_prod[pid] = per_prod.get(pid, 0) + 1
    for pg in _query("productions"):
        pr = pg.get("properties", {})
        out.append({"id": pg["id"], "url": pg.get("url", ""), "name": _val(pr.get(P_PROD["name"])) or "(untitled)",
                    "file_code": _val(pr.get(P_PROD["file_code"])) or "", "status": _val(pr.get(P_PROD["status"])) or "",
                    "episodes": len(_val(pr.get(P_PROD["episodes"])) or []), "scenes": per_prod.get(pg["id"], 0)})
    return sorted(out, key=lambda x: x["name"].lower())


def _page_title(page_id):
    pg = _http("GET", f"pages/{page_id}")
    for p in pg.get("properties", {}).values():
        if p.get("type") == "title":
            return _val(p)
    return ""


def _num(n):
    return int(n) if isinstance(n, float) and n.is_integer() else n


def pull(prod_id):
    """Read one Production with its episodes, scenes and characters. Read-only."""
    from datetime import datetime
    pg = _http("GET", f"pages/{prod_id}")
    if pg.get("in_trash") or pg.get("archived"):  # nothing would match: never treat its scenes as gone
        raise NotionError(0, "trashed", "This project's Production is in Notion's trash. Restore it in Notion, or unlink the project.")
    pr = pg.get("properties", {})
    series = ""
    for sid in (_val(pr.get(P_PROD["series"])) or [])[:1]:
        try:
            series = _page_title(sid)
        except NotionError:
            series = ""  # Video Series not shared with the connection: leave it empty
    eps = []
    for e in _query("episodes", _related(P_EP["production"], prod_id)):
        ep = e.get("properties", {})
        eps.append({"id": e["id"], "url": e.get("url", ""), "title": _val(ep.get(P_EP["title"])) or "",
                    "num": _num(_val(ep.get(P_EP["num"])))})
    eps.sort(key=lambda x: (x["num"] is None, x["num"] or 0, x["title"].lower()))
    scenes = []  # linked to the Production, or only to one of its Episodes
    flt = {"or": [_related(P_SCENE["production"], prod_id)] + [_related(P_SCENE["episodes"], e["id"]) for e in eps][:99]}
    for s in _query("scenes", flt):
        sp = s.get("properties", {})
        scenes.append({"id": s["id"], "url": s.get("url", ""), "name": _val(sp.get(P_SCENE["name"])) or "",
                       "num": _num(_val(sp.get(P_SCENE["num"]))), "heading": _val(sp.get(P_SCENE["heading"])) or "",
                       "time": _val(sp.get(P_SCENE["time"])) or "",
                       "location": _val(sp.get(P_SCENE["location"])) or "", "slug": str(_val(sp.get(P_SCENE["slug"])) or "").strip(),
                       "episodes": _val(sp.get(P_SCENE["episodes"])) or []})
    scenes.sort(key=lambda x: (x["num"] is None, x["num"] or 0, x["name"].lower()))
    chars = []
    for c in _query("characters", _related(P_CHAR["productions"], prod_id)):
        chars.append({"id": c["id"], "url": c.get("url", ""), "name": _val(c.get("properties", {}).get(P_CHAR["name"])) or ""})
    return {"production": pg["id"], "url": pg.get("url", ""), "name": _val(pr.get(P_PROD["name"])) or "",
            "file_code": _val(pr.get(P_PROD["file_code"])) or "", "series": series, "episodes": eps,
            "scenes": [s for s in scenes if s["name"]], "characters": [c for c in chars if c["name"]],
            "refreshed": datetime.now().isoformat(timespec="seconds")}


# ---------- shared lists: First Assist's labels -> Notion's labels (one table per field; change them here) ----------
SHOT_SIZE = {"EST": "EST — Establishing Shot", "EWS": "EWS — Extreme Wide Shot", "WS": "WS — Wide Shot",
             "MWS": "MWS — Medium Wide Shot", "MS": "MS — Medium Shot", "MCU": "MCU — Medium Close Up",
             "CU": "CU — Close Up", "ECU": "ECU — Extreme Close Up", "OTS": "OTS — Over the Shoulder", "Insert": "Insert"}
CAMERA_ANGLE = {"Eye level": "Eye Level", "High": "High Angle", "Low": "Low Angle", "Dutch": "Dutch Angle", "Overhead": "Birds Eye"}
CAMERA_MOVEMENT = {"Static": "Static", "Tracking": "Tracking", "Handheld": "Handheld", "Push in": "Push",
                   "Pan left": "Pan left", "Pan right": "Pan right", "Tilt up": "Tilt up", "Tilt down": "Tilt down",
                   "Pull out": "Pull out", "Mixed": "Mixed"}
SLUG_TIMES = ["MORNING", "MIDDAY", "AFTERNOON", "EVENING", "UNKNOWN", "NIGHT"]
OLD_DAY_NIGHT = {"Night": "NIGHT", "Dawn": "MORNING", "Dusk": "EVENING"}  # First Assist's old values; "Day" has no match
ENVIRONMENT = {"Interior": "INT.", "Exterior": "EXT.", "INT.": "INT.", "EXT.": "EXT."}

# Properties First Assist adds (never removes or renames anything)
NEW_ASSET_PROPS = {"Sorter Clip ID": "rich_text", "Title": "rich_text", "Description": "rich_text", "Keywords": "rich_text",
                   "Rating": "number", "Role": ("select", ["A-roll", "B-roll"]), "Day / Night": ("select", SLUG_TIMES),
                   "Environment": ("select", ["INT.", "EXT."]), "Location": "rich_text", "Source In": "rich_text",
                   "Source Out": "rich_text", "Camera": "rich_text", "File Path": "rich_text"}
NEW_PROD_PROPS = {"Clips logged": "number", "Approved": "number", "Sent": "number", "Last sent": "date"}


def _prop_def(spec):
    if isinstance(spec, tuple):
        t, opts = spec
        return {t: {"options": [{"name": o} for o in opts]}}
    return {spec: {"number_format": "number"} if spec == "number" else {}}


def _add_options(prop, names):
    """A select property's options with any missing names added. Existing options are sent back unchanged (by id),
    so nothing is removed or renamed."""
    t = prop["type"]
    have = (prop.get(t) or {}).get("options") or []
    low = {o["name"].lower() for o in have}
    extra = [n for n in names if n.lower() not in low]
    if not extra:
        return None
    return {t: {"options": [{"id": o["id"], "name": o["name"]} for o in have] + [{"name": n} for n in extra]}}


def schema_plan():
    """What First Assist would add to Notion now: {database: {property: change}}. Read-only."""
    plan = {}
    a = _http("GET", f"data_sources/{_ds('assets')}")["properties"]
    ch = {}
    for name, table in (("Shot Size", SHOT_SIZE), ("Camera Movement", CAMERA_MOVEMENT), ("Camera Angle", CAMERA_ANGLE)):
        if name in a:
            u = _add_options(a[name], list(dict.fromkeys(table.values())))
            if u:
                ch[name] = u
    for name, spec in NEW_ASSET_PROPS.items():
        if name not in a:
            ch[name] = _prop_def(spec)
    if ch:
        plan["assets"] = ch
    s = _http("GET", f"data_sources/{_ds('scenes')}")["properties"]
    if P_SCENE["time"] in s:
        u = _add_options(s[P_SCENE["time"]], SLUG_TIMES)
        if u:
            plan["scenes"] = {P_SCENE["time"]: u}
    pr = _http("GET", f"data_sources/{_ds('productions')}")["properties"]
    ch = {n: _prop_def(t) for n, t in NEW_PROD_PROPS.items() if n not in pr}
    if ch:
        plan["productions"] = ch
    return plan


def apply_schema(plan=None):
    plan = schema_plan() if plan is None else plan
    for key, props in plan.items():
        _http("PATCH", f"data_sources/{_ds(key)}", {"properties": props})
    return plan


def add_select_option(key, prop_name, name):
    """Add one option (e.g. a new File Format) if it's missing. Used at Send."""
    p = _http("GET", f"data_sources/{_ds(key)}")["properties"].get(prop_name)
    u = p and _add_options(p, [name])
    if u:
        _http("PATCH", f"data_sources/{_ds(key)}", {"properties": {prop_name: u}})


# ---------- Send: one Production Assets record per approved clip ----------
P_ASSET = {"title": "Caption", "type": "Asset Type", "platform": "Platform", "status": "Status", "production": "Production ⇱",
           "episode": "Episode", "scene": "Scene", "abbrev": "Scene Abbrev", "characters": "Characters", "clip": "Clip",
           "duration": "Duration (sec)", "format": "File Format", "shot": "Shot Size", "angle": "Camera Angle",
           "movement": "Camera Movement", "still": "Still", "sorter_id": "Sorter Clip ID"}


def _txt(v):
    v = str(v or "")[:2000]
    return {"rich_text": [{"text": {"content": v}}] if v else []}


def _sel(v):
    return {"select": {"name": v} if v else None}


def _tc(start, secs, fps):
    """Camera timecode at secs into the clip (non-drop-frame)."""
    try:
        h, m, s_, f = (int(x) for x in (start or "00:00:00:00").replace(";", ":").split(":"))
        r = int(round(fps or 25))
        total = ((h * 60 + m) * 60 + s_) * r + f + int(round(float(secs) * r))
        f, total = total % r, total // r
        return f"{total // 3600 % 24:02d}:{total // 60 % 60:02d}:{total % 60:02d}:{f:02d}"
    except (ValueError, TypeError):
        return ""


def day_night_for_notion(v):
    v = str(v or "").strip()
    return v if v in SLUG_TIMES else OLD_DAY_NIGHT.get(v, "")


def upload_file(path, content_type="image/jpeg"):
    """Notion's file upload (single part, up to 20 MB). Returns the file upload id."""
    name = os.path.basename(path)
    up = _http("POST", "file_uploads", {"filename": name, "content_type": content_type})
    with open(path, "rb") as f:
        data = f.read()
    boundary = "----FirstAssist" + os.urandom(8).hex()
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            f"Content-Type: {content_type}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{API}/file_uploads/{up['id']}/send", method="POST", data=body,
                                 headers={"Authorization": f"Bearer {get_token()}", "Notion-Version": VERSION,
                                          "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            r.read()
    except urllib.error.HTTPError as e:
        _raise(e)
    return up["id"]


def _existing_records(prod_id):
    """Sorter Clip ID -> page, for this Production's records that First Assist made."""
    out = {}
    for pg in _query("assets", {"and": [_related(P_ASSET["production"], prod_id),
                                        {"property": P_ASSET["sorter_id"], "rich_text": {"is_not_empty": True}}]}):
        sid = _val(pg["properties"].get(P_ASSET["sorter_id"]))
        if sid:
            out[sid] = pg
    return out


class _Characters:
    """Characters by name (any production); creates one with just the name when it's missing."""
    def __init__(self):
        self.by_name, self.created = {}, []
        for c in _query("characters"):
            n = _val(c["properties"].get(P_CHAR["name"])) or ""
            if n:
                self.by_name.setdefault(n.strip().lower(), c["id"])

    def ids(self, names):
        out = []
        for n in names:
            k = n.strip().lower()
            if k not in self.by_name:
                pg = _http("POST", "pages", {"parent": {"type": "data_source_id", "data_source_id": _ds("characters")},
                                             "properties": {P_CHAR["name"]: {"title": [{"text": {"content": n.strip()}}]}}})
                self.by_name[k] = pg["id"]
                self.created.append(n.strip())
            out.append(self.by_name[k])
        return list(dict.fromkeys(out))


def asset_properties(clip, e, project, meta, creating):
    """The First Assist-owned properties of one clip's record. Status, Asset Type and Platform only on creation."""
    import export
    link = project["notion"]
    m = clip["meta"]
    x = export.find_scene(project, e["scene"])
    num = re.search(r"(\d+)$", re.sub(r"\.[^.]+$", "", clip["file"]))
    ext = os.path.splitext(clip["file"])[1].lower()
    cam = export.camera_summary(clip)
    fps = m.get("fps") or 25
    props = {
        P_ASSET["title"]: {"title": [{"text": {"content": e["clip_name"][:2000]}}]},
        P_ASSET["production"]: {"relation": [{"id": link["production"]}]},
        P_ASSET["episode"]: {"relation": [{"id": e["episode"]}] if e.get("episode") else []},  # the clip's own episode
        P_ASSET["scene"]: {"relation": [{"id": x["id"]}] if x else []},
        P_ASSET["abbrev"]: _txt(x["name"] if x else e["scene"]),
        P_ASSET["clip"]: {"number": int(num.group(1)) if num else None},
        P_ASSET["duration"]: {"number": round(e["out"] - e["in"], 2)},
        P_ASSET["format"]: _sel(ext),
        P_ASSET["shot"]: _sel(SHOT_SIZE.get(e["shot_type"], "")),
        P_ASSET["angle"]: _sel(CAMERA_ANGLE.get(e["angle"], "")),
        P_ASSET["movement"]: _sel(CAMERA_MOVEMENT.get(e["movement"], "")),
        P_ASSET["sorter_id"]: _txt(f'{project["id"]}/{clip["id"]}'),
        "Title": _txt(e["title"]), "Description": _txt(e["description"]), "Keywords": _txt(", ".join(e["keywords"])),
        "Rating": {"number": e["rating"] or 0}, "Role": _sel(e["role"]),
        "Day / Night": _sel(day_night_for_notion(meta.get("Day / Night"))),
        "Environment": _sel(ENVIRONMENT.get(meta.get("Environment", ""), "")),
        "Location": _txt(meta.get("Location") or project.get("location") or ((clip.get("location") or {}).get("name") or "")),
        "Source In": _txt(_tc(m.get("timecode"), e["in"], fps)), "Source Out": _txt(_tc(m.get("timecode"), e["out"], fps)),
        "Camera": _txt(cam), "File Path": _txt(export.path_of(clip)),
    }
    if creating:
        props.update({P_ASSET["type"]: _sel("VideoCAM"), P_ASSET["platform"]: _sel("Camera"), P_ASSET["status"]: _sel("Selected")})
    return props, ext


FILM_ICON = {"type": "icon", "icon": {"name": "movie", "color": "purple"}}  # the filmstrip, as on the Assets template


def send_clips(pid, progress=None):
    """Create or update one Production Assets record per approved clip. Never changes Status after creation,
    and never touches a record First Assist didn't make. Returns a summary."""
    import export
    import library as L
    from datetime import date, datetime
    p = L.project(pid)
    link = (p or {}).get("notion")
    if not link:
        return {"error": "This project isn't linked to Notion."}
    with L.LOCK:
        cat = L.load_cat(pid)
    lib = L.load_lib()
    clips = sorted(cat["clips"].values(), key=lambda c: (c["meta"].get("recorded", ""), c["file"]))
    ctx = export.context(p, clips, lib["people"], lib["settings"])
    sel = [c for c in clips if c["review"]["status"] in L.SELECTED]
    if not sel:
        return {"error": "No approved clips yet."}
    have = _existing_records(link["production"])
    chars = _Characters()
    fmt = _http("GET", f"data_sources/{_ds('assets')}")["properties"].get(P_ASSET["format"]) or {}
    formats = {o["name"].lower() for o in (fmt.get("select") or {}).get("options", [])}
    created, updated, failed, no_scene, results, scene_pics, ep_pics = 0, 0, [], [], {}, {}, {}
    by_scene = {}  # scene label -> clips sent this time, for the Sync log
    for i, c in enumerate(sel):
        if progress:
            progress(i, len(sel))
        try:
            e = export.effective(c, ctx)
            meta = {**export.project_meta(p), **export.scene_meta(p, e["scene"]),
                    **{k: v for k, v in (c["review"].get("meta") or {}).items() if str(v).strip()}}
            sid = f'{p["id"]}/{c["id"]}'
            page = have.get(sid)
            props, ext = asset_properties(c, e, p, meta, creating=not page)
            if ext and ext not in formats:
                add_select_option("assets", P_ASSET["format"], ext)
                formats.add(ext)
            props[P_ASSET["characters"]] = {"relation": [{"id": i_} for i_ in chars.ids(e["people"])]}
            mine = c.get("notion") or {}
            th = c["thumbs"][len(c["thumbs"]) // 2]["src"] if c.get("thumbs") else ""
            if th and (not page or mine.get("still") != th):
                fid = upload_file(os.path.join(L.pdir(pid), th))
                props[P_ASSET["still"]] = {"files": [{"type": "file_upload", "file_upload": {"id": fid}, "name": os.path.basename(th)}]}
            notes = (e.get("notes") or "").strip()
            if page:
                upd = {"properties": props}
                if not page.get("icon"):  # an icon chosen in Notion is kept
                    upd["icon"] = FILM_ICON
                pg = _http("PATCH", f"pages/{page['id']}", upd)
                updated += 1
                if notes != mine.get("notes", ""):
                    _set_notes(pg["id"], mine.get("notes_block"), notes, mine)
            else:
                body = {"parent": {"type": "data_source_id", "data_source_id": _ds("assets")}, "properties": props,
                        "icon": FILM_ICON}
                if notes:
                    body["children"] = [{"object": "block", "type": "paragraph",
                                         "paragraph": {"rich_text": [{"text": {"content": notes[:2000]}}]}}]
                pg = _http("POST", "pages", body)
                created += 1
                if notes:
                    kids = _http("GET", f"blocks/{pg['id']}/children?page_size=5").get("results") or []
                    mine["notes_block"] = kids[0]["id"] if kids else None
            mine.update({"page": pg["id"], "url": pg.get("url", ""), "still": th or mine.get("still"), "notes": notes,
                         "episode": e.get("episode") or "", "sent": datetime.now().isoformat(timespec="seconds")})
            import sync  # v1.18: remember what Notion now holds, so this write never comes back as a change
            mine.update(sync.snapshot(pg, link, notes, {chars.ids([n])[0]: n for n in e["people"]}))
            mine["fa"], mine["tech"] = sync.fa_values(p, c, e, meta), sync.tech_sig(props)
            results[c["id"]] = mine
            x = export.find_scene(p, e["scene"]) if e["scene"] else None
            lab = export.scene_label(x) if x else "no scene"
            by_scene[lab] = by_scene.get(lab, 0) + 1
            if e["scene"] and not x:
                no_scene.append(c["file"])
            if x and th:
                scene_pics.setdefault(x["id"], []).append(c)
            if e.get("episode") and th:
                ep_pics.setdefault(e["episode"], []).append(c)
        except NotionError as err:
            failed.append({"id": c["id"], "file": c["file"], "message": err.friendly})
    if results:  # one Sync log line per send, naming the scenes its clips went to
        import sync
        k = len(results)
        sync.add_log(pid, [sync._row("out", "send", f"{k} clip{'s' if k != 1 else ''} sent", note=" · ".join(
            f"{lab} {n}" for lab, n in sorted(by_scene.items(), key=lambda t: (t[0] == "no scene", t[0]))))])
    with L.LOCK:  # remember each clip's record, for Open in Notion and the next send
        cat = L.load_cat(pid)
        for cid, mine in results.items():
            if cid in cat["clips"]:
                cat["clips"][cid]["notion"] = mine
        L.save_cat(pid, cat)
        allc = list(cat["clips"].values())
    nums_ok = True
    try:
        _http("PATCH", f"pages/{link['production']}", {"properties": {
            "Clips logged": {"number": len(allc)},
            "Approved": {"number": sum(1 for c in allc if c["review"]["status"] in L.SELECTED)},
            "Sent": {"number": sum(1 for c in allc if (c.get("notion") or {}).get("page"))},
            "Last sent": {"date": {"start": date.today().isoformat()}}}})
    except NotionError:
        nums_ok = False
    stills, scenes_linked = _set_stills(pid, p, link, allc, scene_pics, ep_pics)
    if progress:
        progress(len(sel), len(sel))
    return {"created": created, "stills": stills, "scenes_linked": scenes_linked, "updated": updated, "failed": failed, "characters_added": chars.created,
            "no_scene": no_scene, "numbers": nums_ok, "total": len(sel),
            "when": datetime.now().isoformat(timespec="seconds"), "url": link.get("url", "")}


def _set_stills(pid, p, link, allc, scene_pics, ep_pics=None):
    """Fill the Still (the picture Notion's galleries show) on the Production, and on each Episode and Scene with sent
    clips, only when it's empty: the project's picture from First Assist; the episode's or scene's first sent clip in
    timeline order. A Still
    set in Notion is never replaced. Also links each of the production's scenes that is linked only through an
    episode to the Production itself (adds to the relation, never removes). Returns (stills added, scenes linked)."""
    import export
    import library as L
    stills, linked = 0, 0
    prod_id = link["production"]
    jobs = {prod_id: L.picture_file(p, allc)}
    ep_ids = set((ep_pics or {}).keys())  # each clip's own episode (v1.16)
    for eid, cl in (ep_pics or {}).items():
        c = export.timeline_order(p, cl)[0]
        jobs[eid] = os.path.join(L.pdir(pid), c["thumbs"][len(c["thumbs"]) // 2]["src"])
    for sid, cl in scene_pics.items():
        c = export.timeline_order(p, cl)[0]
        jobs[sid] = os.path.join(L.pdir(pid), c["thumbs"][len(c["thumbs"]) // 2]["src"])
    for x in link.get("scenes") or []:
        jobs.setdefault(x["id"], "")
    for page_id, path in jobs.items():
        try:
            pr = _http("GET", f"pages/{page_id}").get("properties", {})
            upd = {}
            if page_id != prod_id and page_id not in ep_ids:  # scenes only: an Episode gets nothing but its Still
                rel = [r["id"] for r in (pr.get(P_SCENE["production"]) or {}).get("relation", [])]
                if prod_id.replace("-", "") not in [r.replace("-", "") for r in rel]:
                    upd[P_SCENE["production"]] = {"relation": [{"id": r} for r in rel] + [{"id": prod_id}]}
            if path and os.path.exists(path) and "Still" in pr and not (pr["Still"].get("files") or []):
                fid = upload_file(path)
                upd["Still"] = {"files": [{"type": "file_upload", "file_upload": {"id": fid}, "name": os.path.basename(path)}]}
            if upd:
                _http("PATCH", f"pages/{page_id}", {"properties": upd})
                stills += "Still" in upd
                linked += P_SCENE["production"] in upd
        except NotionError:
            pass  # a missing picture or link never fails the send
    return stills, linked


def _set_notes(page_id, block_id, notes, mine):
    """Notes live in the page body: update the paragraph First Assist wrote, or add one."""
    rt = {"rich_text": [{"text": {"content": notes[:2000]}}] if notes else []}
    if block_id:
        try:
            _http("PATCH", f"blocks/{block_id}", {"paragraph": rt})
            return
        except NotionError:
            pass  # the paragraph was deleted in Notion: add a new one
    if notes:
        r = _http("PATCH", f"blocks/{page_id}/children", {"children": [{"object": "block", "type": "paragraph", "paragraph": rt}]})
        mine["notes_block"] = (r.get("results") or [{}])[0].get("id")


def start_send(pid):
    """Run send_clips in the background, with progress in the project status."""
    import threading
    import library as L

    def run():
        L._set(pid, state="running", stage="Sending to Notion", done=0, total=0, message="", failed=0, plan=[])
        try:
            res = send_clips(pid, progress=lambda d, t: L._set(pid, done=d, total=t))
        except NotionError as err:
            res = {"error": err.friendly}
        except Exception as err:  # noqa: BLE001
            res = {"error": f"Something went wrong sending to Notion: {err}"}
        with L.LOCK:
            lib = L.load_lib()
            pr = next(x for x in lib["projects"] if x["id"] == pid)
            pr["notion_last"] = res
            L.save_lib(lib)
        msg = res.get("error") or (f"Notion: {res['created']} created, {res['updated']} updated"
                                   + (f", {len(res['failed'])} not sent" if res.get("failed") else ""))
        L._set(pid, state="idle", stage="", message=msg)

    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}
