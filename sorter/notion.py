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
def _http(method, path, body=None, token=None, timeout=60):
    token = token or get_token()
    if not token:
        raise NotionError(0, "no_token", "Notion isn't connected. Add the Notion token in Settings first.")
    req = urllib.request.Request(f"{API}/{path.lstrip('/')}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Notion-Version": VERSION,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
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
    except urllib.error.URLError as e:
        raise NotionError(0, "network", f"Couldn't reach Notion ({e.reason}). Check the internet connection.")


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
# Property names in Shane's Notion system. Kept here, in one place, so they're easy to change.
P_PROD = {"name": "Name", "file_code": "File Code", "status": "Status", "series": "Video Series",
          "episodes": "Episodes➚", "scenes": "Scenes", "characters": "Characters ➚"}
P_EP = {"title": "Episode Title", "num": "Episode #", "production": "Production ⇱"}
P_SCENE = {"name": "Scene Name", "num": "SC#", "heading": "Slug: Heading", "time": "Slug: Time",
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
    for pg in _query("productions"):
        pr = pg.get("properties", {})
        out.append({"id": pg["id"], "url": pg.get("url", ""), "name": _val(pr.get(P_PROD["name"])) or "(untitled)",
                    "file_code": _val(pr.get(P_PROD["file_code"])) or "", "status": _val(pr.get(P_PROD["status"])) or "",
                    "episodes": len(_val(pr.get(P_PROD["episodes"])) or []), "scenes": len(_val(pr.get(P_PROD["scenes"])) or [])})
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
    scenes = []
    for s in _query("scenes", _related(P_SCENE["production"], prod_id)):
        sp = s.get("properties", {})
        scenes.append({"id": s["id"], "url": s.get("url", ""), "name": _val(sp.get(P_SCENE["name"])) or "",
                       "num": _num(_val(sp.get(P_SCENE["num"]))), "heading": _val(sp.get(P_SCENE["heading"])) or "",
                       "time": _val(sp.get(P_SCENE["time"])) or "", "episodes": _val(sp.get(P_SCENE["episodes"])) or []})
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
