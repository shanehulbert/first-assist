"""Folder templates for new projects (v1.20).

A template is a tree of folders. Each folder may have a role the app uses (so renaming a folder never breaks
anything), a condition (`when`), an add-on it belongs to (`addon`), and children. Three kinds of folder repeat:

  each: "episode"   one per episode (EP01 Title, EP02 …). `flat_unless`: without that option, its children go
                    straight into the parent instead (Educational single video, Family without year folders).
  each: "year"      Family year folders: groups the events by the year of their date.
  each: "unit"      the content units (days, scenes or events) of the episode or year above it.

Roles: project, resolve_import, content, episode, content_unit, rushes, selects, deliverables, shared.
`build()` turns a template and the New Project choices into a flat, ordered folder list; `create()` makes them,
only ever creating folders, and stops if the production folder already exists or the location isn't there.
Built-in templates live in the library settings as `folder_templates` (seeded from DEFAULTS).
"""
import copy, os, re
from datetime import date

VERSION = 1


def F(name, *kids, role=None, when=None, addon=None, each=None, flat_unless=None):
    n = {"name": name}
    for k, v in (("role", role), ("when", when), ("addon", addon), ("each", each), ("flat_unless", flat_unless)):
        if v:
            n[k] = v
    if kids:
        n["kids"] = list(kids)
    return n


PROJECT = F("01 Project", F("_Resolve Import", role="resolve_import"), role="project")
MANAGED = (F("00 Rushes", role="rushes", when="managed"), F("01 Selects", role="selects", when="managed"))

DEFAULTS = {
    "studio": {
        "id": "studio", "type": "studio", "name": "Studio Video", "version": VERSION, "builtin": True,
        "sources": {"camera": {"label": "Camera", "unit": "day", "shoot_type": "unscripted"},
                    "ai": {"label": "AI", "unit": "scene", "shoot_type": "scripted"}},
        "addons": [
            {"id": "av", "label": "Audio / Video split", "desc": "Inside each day or scene folder"},
            {"id": "ae", "label": "AE Projects and Graphics", "desc": "Inside each episode"},
            {"id": "dev", "label": "05 Development", "desc": "Mood Boards, References, AI R&D (always on for AI)",
             "forced": "source:ai"},
            {"id": "fonts", "label": "Fonts and Voice Models", "desc": "In 03 Shared"},
            {"id": "archive", "label": "Archive", "desc": "In 04 Deliverables"}],
        "tree": [
            PROJECT,
            F("02 Content",
              F("{episode}",
                F("{unit}", *MANAGED, F("Audio", addon="av"), F("Video", addon="av"), each="unit", role="content_unit"),
                F("AE Projects", addon="ae"), F("Graphics", addon="ae"),
                each="episode", role="episode"),
              role="content"),
            F("03 Shared", F("Music"), F("SFX"), F("LUTs"), F("Fonts", addon="fonts"), F("Voice Models", addon="fonts"),
              role="shared"),
            F("04 Deliverables", F("Masters"), F("Review Copies"), F("Social"), F("Archive", addon="archive"),
              role="deliverables"),
            F("05 Development", F("Mood Boards"), F("References"), F("AI R&D"), addon="dev")]},
    "edu": {
        "id": "edu", "type": "edu", "name": "Educational", "version": VERSION, "builtin": True,
        "shoot_type": "unscripted", "parts": 2,
        "addons": [
            {"id": "gfx", "label": "Graphics", "desc": "In 02 Content"},
            {"id": "caps", "label": "Captions & Transcripts", "desc": "In 02 Content"},
            {"id": "canvas", "label": "Canvas", "desc": "In 04 Deliverables"},
            {"id": "shared", "label": "03 Shared", "desc": "Music, SFX, LUTs"}],
        "tree": [
            PROJECT,
            F("02 Content",
              F("{episode}",
                F("Talking Head", *MANAGED, role="content_unit"),
                F("Screen Recording", *MANAGED, role="content_unit"),
                F("Slides", *MANAGED, role="content_unit"),
                F("Graphics", addon="gfx"), F("Captions & Transcripts", addon="caps"),
                each="episode", flat_unless="multi", role="episode"),
              role="content"),
            F("03 Shared", F("Music"), F("SFX"), F("LUTs"), addon="shared", role="shared"),
            F("04 Deliverables", F("Masters"), F("Review Copies"), F("Social"), F("Canvas", addon="canvas"),
              role="deliverables")]},
    "family": {
        "id": "family", "type": "family", "name": "Family", "version": VERSION, "builtin": True,
        "shoot_type": "unscripted",
        "addons": [{"id": "years", "label": "Year folders", "desc": "Events go inside a folder for their year"}],
        "tree": [
            PROJECT,
            F("02 Content",
              F("{year}", F("{unit}", *MANAGED, each="unit", role="content_unit"),
                each="year", flat_unless="years", role="episode"),
              role="content"),
            F("04 Deliverables", F("Masters"), role="deliverables")]},
}
TYPES = ("studio", "edu", "family")
UNIT_WORD = {"day": "day", "scene": "scene", "event": "event", None: "folder"}


# ---------- templates in the library ----------
def all_templates(settings):
    """The templates in the library settings, with any built-in one that's missing added back."""
    saved = settings.get("folder_templates") if isinstance(settings.get("folder_templates"), dict) else {}
    out = copy.deepcopy(DEFAULTS)
    out.update(copy.deepcopy(saved))
    return out


def get(settings, tid):
    return all_templates(settings).get(tid) or copy.deepcopy(DEFAULTS["studio"])


# ---------- names ----------
BAD = re.compile(r'[/:\x00-\x1f]')


def clean(name):
    """A folder name that's safe on a Mac drive: no slashes or colons, no leading dots or spaces."""
    return BAD.sub("-", str(name or "")).strip().lstrip(".").strip()


def episode_name(n, title=""):
    title = clean(title)
    return f"EP{n:02d}" + (f" {title}" if title else "")


def day_name(n):
    return f"Day{n:02d}"


def scene_name(n, name="", code=""):
    code = clean(code) or f"SC{n:02d}"
    name = clean(name)
    return f"{code}-{name}" if name else code


def event_name(d, title=""):
    title = clean(title)
    return f"{d} {title}" if title else str(d)


# ---------- building the folder list ----------
def options(tpl, o):
    """Fill in defaults for what New Project sends."""
    o = dict(o or {})
    o.setdefault("source", "camera" if tpl.get("sources") else "")
    o["addons"] = dict(o.get("addons") or {})
    o["managed"] = bool(o.get("managed"))
    o["multi"] = bool(o.get("multi"))
    o["days"] = max(1, min(99, int(o.get("days") or 1)))
    o["parts"] = max(1, min(99, int(o.get("parts") or tpl.get("parts") or 2)))
    return o


def addon_on(tpl, o, aid):
    a = next((x for x in tpl.get("addons", []) if x["id"] == aid), None)
    if a and a.get("forced") and cond(a["forced"], o):
        return True
    return bool(o["addons"].get(aid))


def addon_forced(tpl, o, aid):
    a = next((x for x in tpl.get("addons", []) if x["id"] == aid), None)
    return bool(a and a.get("forced") and cond(a["forced"], o))


def cond(expr, o):
    """'managed', 'multi', 'years', 'source:ai', each may start with '!'."""
    if not expr:
        return True
    neg = expr.startswith("!")
    e = expr[1:] if neg else expr
    if e.startswith("source:"):
        v = o.get("source") == e[7:]
    elif e == "years":
        v = bool(o["addons"].get("years"))
    else:
        v = bool(o.get(e))
    return v != neg


def unit_kind(tpl, o):
    if tpl.get("sources"):
        return tpl["sources"].get(o.get("source"), {}).get("unit")
    return "event" if tpl.get("type") == "family" else None


def episodes(tpl, o):
    """[{name, title, notion}] for the episode layer."""
    eps = o.get("episodes")
    if isinstance(eps, list) and eps:  # from a linked Notion Production: [{num, title, notion}]
        out = []
        for i, e in enumerate(eps):
            n = e.get("num")
            code = f"EP{n:02d}" if isinstance(n, int) else (f"EP{n}" if n not in (None, "") else f"EP{i + 1:02d}")
            title = clean(e.get("title", ""))
            nm = clean(e["name"]) if e.get("name") else (
                title if title.upper().replace(" ", "").startswith(code) else episode_name(0, title).replace("EP00", code, 1))
            out.append({"name": nm, "title": title, "notion": e.get("notion", "")})
        return out
    if tpl.get("type") == "edu":
        n = o["parts"] if o["multi"] else 1
        titles = o.get("titles") or []
        return [{"name": episode_name(i + 1, titles[i] if i < len(titles) else (o.get("episode_title", "") if i == 0 else "")),
                 "title": "", "notion": ""} for i in range(n)]
    return [{"name": episode_name(1, o.get("episode_title", "")), "title": o.get("episode_title", ""), "notion": ""}]


def units(tpl, o, ep_index=0):
    """Unit folder names for one episode."""
    names = o.get("unit_names")  # a project's own names, rebuilt from its folder map (Library › Source › Folders)
    if isinstance(names, dict):
        return list(names.get(str(ep_index)) or [])
    kind = unit_kind(tpl, o)
    if kind == "day":
        return [day_name(i + 1) for i in range(o["days"])]
    if kind == "scene":
        sc = [s for s in (o.get("scenes") or []) if int(s.get("episode", 0) or 0) == ep_index]
        if sc:  # from Notion: [{num, name, episode}] -> SC01-Bus
            def code(s):
                n = s.get("num")
                return s.get("code") or (f"SC{n:02d}" if isinstance(n, int) else (f"SC{n}" if n not in (None, "") else ""))
            return [scene_name(i + 1, s.get("name", ""), code(s)) for i, s in enumerate(sc)]
        return [scene_name(1)] if ep_index == 0 or o.get("episodes") else []
    if kind == "event":
        ev = o.get("events") or [{"date": date.today().isoformat(), "title": ""}]
        return [event_name(e.get("date") or date.today().isoformat(), e.get("title", "")) for e in ev]
    return []


def build(tpl, o):
    """Folder list in order: [{path: [parts], role, addon, managed, footage, episode, unit}]. path[0] is the
    production folder (the project name)."""
    o = options(tpl, o)
    name = clean(o.get("name")) or "Production name"
    out = [{"path": [name], "role": "production", "footage": False}]
    eps = episodes(tpl, o)

    def walk(nodes, parent, ctx):
        for n in nodes:
            if n.get("when") and not cond(n["when"], o):
                continue
            if n.get("addon") and not addon_on(tpl, o, n["addon"]):
                continue
            each = n.get("each")
            if each in ("episode", "year") and n.get("flat_unless") and not cond(n["flat_unless"], o):
                if each == "episode":
                    walk(n.get("kids", []), parent, {**ctx, "ep": 0, "ep_name": ""})
                else:
                    walk(n.get("kids", []), parent, {**ctx, "year": None})
                continue
            if each == "episode":
                for i, e in enumerate(eps):
                    emit(n, parent, e["name"], {**ctx, "ep": i, "ep_name": e["name"]})
            elif each == "year":
                yrs = sorted({u[:4] for u in units(tpl, o) if re.match(r"\d{4}", u)})
                for y in yrs:
                    emit(n, parent, y, {**ctx, "year": y, "ep_name": y})
            elif each == "unit":
                us = units(tpl, o, ctx.get("ep", 0))
                if ctx.get("year"):
                    us = [u for u in us if u.startswith(ctx["year"])]
                for u in us:
                    emit(n, parent, u, {**ctx, "unit": u})
            else:
                emit(n, parent, n["name"], {**ctx, "unit": n["name"]} if n.get("role") == "content_unit" else ctx)

    def emit(n, parent, nm, ctx):
        row = {"path": parent + [clean(nm)]}
        if n.get("role"):
            row["role"] = n["role"]
        a = n.get("addon") or ctx.get("addon")
        if a and not addon_forced(tpl, o, a):
            row["addon"] = a
        if n.get("when") == "managed":
            row["managed"] = True
        if n.get("role") in ("content_unit", "rushes", "selects"):
            row["unit"] = ctx.get("unit")
            row["episode"] = ctx.get("ep_name", "")
        if n.get("role") == "episode":
            row["episode"] = ctx.get("ep_name", "")
            if ctx.get("ep") is not None and ctx.get("ep") < len(eps) and eps[ctx["ep"]].get("notion"):
                row["notion"] = eps[ctx["ep"]]["notion"]
        row["footage"] = (n.get("role") == "rushes") or (n.get("role") == "content_unit" and not o["managed"])
        out.append(row)
        kctx = {**ctx, "addon": a} if a and not addon_forced(tpl, o, a) else ctx
        walk(n.get("kids", []), row["path"], kctx)

    walk(tpl.get("tree", []), [name], {})
    return out


def preview(tpl, o, location=""):
    """What New Project shows: the folder list, the full path, and whether it can be made."""
    o = options(tpl, o)
    rows = build(tpl, o)
    name = rows[0]["path"][0]
    full = os.path.join(location, name) if location else name
    st = {"ok": True}
    if not clean(o.get("name")):
        st = {"ok": False, "why": "Give the project a name."}
    elif not location:
        st = {"ok": False, "why": "Choose where to make the folders."}
    elif not os.path.isdir(location):
        st = {"ok": False, "why": f"Can't find {location}. If it's on a drive, check the drive is connected.", "missing": True}
    elif os.path.lexists(full):
        st = {"ok": False, "why": f"There's already a folder called “{name}” there. Nothing will be changed: "
                                  "choose another name or location.", "exists": True}
    kind = unit_kind(tpl, o)
    shoot = (tpl.get("sources", {}).get(o.get("source"), {}).get("shoot_type") or tpl.get("shoot_type") or "unscripted")
    return {"rows": rows, "full": full, "status": st, "unit": kind, "shoot_type": shoot,
            "addons": [{**a, "on": addon_on(tpl, o, a["id"]), "forced": addon_forced(tpl, o, a["id"])}
                       for a in tpl.get("addons", [])]}


def create(tpl, o, location):
    """Make the folders. Only ever creates: stops before making anything if the location is missing or the
    production folder already exists. Returns {root, rows} or {error}."""
    o = options(tpl, o)
    pv = preview(tpl, o, location)
    if not pv["status"]["ok"]:
        return {"error": pv["status"]["why"], **{k: True for k in ("exists", "missing") if pv["status"].get(k)}}
    root = pv["full"]
    made = []
    try:
        os.mkdir(root)  # fails if it appeared since the check: never merge into an existing folder
        made.append(root)
        for r in pv["rows"][1:]:
            p = os.path.join(location, *r["path"])
            os.mkdir(p)
            made.append(p)
    except OSError as e:
        return {"error": f"Couldn't make the folders: {e.strerror or e}. {len(made)} folder(s) were made in {root}.",
                "root": root if made else ""}
    for r in pv["rows"]:
        r["abs"] = os.path.join(location, *r["path"])
    return {"root": root, "rows": pv["rows"]}


def folder_map(tpl, o, rows):
    """What a new project stores about its folders: the template, the path of each role, and its content units."""
    o = options(tpl, o)
    roles, units_, eps = {}, [], []
    for r in rows:
        role = r.get("role")
        if role in ("production", "project", "resolve_import", "content", "deliverables", "shared") and role not in roles:
            roles[role] = r["abs"]
        elif role == "episode":
            eps.append({"name": r["path"][-1], "path": r["abs"], **({"notion": r["notion"]} if r.get("notion") else {})})
        elif role == "content_unit":
            units_.append({"name": r["path"][-1], "path": r["abs"], "episode": r.get("episode", ""),
                           "rushes": "", "selects": ""})
    for r in rows:
        if r.get("role") in ("rushes", "selects"):
            parent = os.path.dirname(r["abs"])
            u = next((x for x in units_ if x["path"] == parent), None)
            if u:
                u[r["role"]] = r["abs"]
    return {"template": tpl.get("id"), "type": tpl.get("type"), "version": tpl.get("version", VERSION),
            "source": o.get("source", ""), "addons": sorted(k for k, v in o["addons"].items() if v),
            "multi": o["multi"], "managed": o["managed"], "unit": unit_kind(tpl, o),
            "root": roles.get("production", ""), "roles": roles, "episodes": eps, "units": units_,
            "made": [r["abs"] for r in rows if r.get("abs")],  # only these can be renamed or removed, and only when empty
            "opts": {k: o[k] for k in ("source", "multi", "parts", "addons", "shoot_type") if k in o}}


def footage_folders(fmap):
    """The folders a new project scans: each unit's 00 Rushes (Managed) or the unit itself (Linked)."""
    return [u["rushes"] or u["path"] for u in fmap.get("units", [])]
