"""Two-way Notion sync (v1.18). Stage 1: the read side.

First Assist checks Notion (it can't be told about changes): when a project is opened, every few minutes while it's
open, and on Sync now. A check reads only what was edited since the last good check, applies it and logs it.

What comes in: the Production's scenes, episodes and characters (renames follow by page ID), and the synced fields
of the Production Assets records First Assist made (sent clips). Status is shown, never changed.

A sent clip remembers, per field, the value Notion had at the last sync (clip["notion"]["synced"]). A field counts as
changed in Notion only when Notion's value differs from that, so First Assist's own writes never come back as
changes. Until stage 3 (conflicts), Notion wins and the old value goes into the log."""
import json
import os
import threading
import time
from datetime import datetime, timedelta

import library as L
import notion as N

# Synced clip fields: key -> label (the label is also the Production Assets property, except where noted)
FIELDS = {"title": "Title", "description": "Description", "keywords": "Keywords", "rating": "Rating", "role": "Role",
          "scene": "Scene", "episode": "Episode", "characters": "Characters", "shot": "Shot Size",
          "angle": "Camera Angle", "movement": "Camera Movement", "environment": "Environment",
          "day_night": "Day / Night", "location": "Location", "notes": "Notes"}
META_KEYS = {"environment": "Environment", "day_night": "Day / Night", "location": "Location"}  # clip meta overrides
REV = {"shot": {v: k for k, v in N.SHOT_SIZE.items()}, "angle": {v: k for k, v in N.CAMERA_ANGLE.items()},
       "movement": {v: k for k, v in N.CAMERA_MOVEMENT.items()}}
OVERLAP = 3            # minutes: Notion's edit times are to the minute, so each check looks back a little further
LOG_DAYS = 30
STATE = {}             # pid -> {"state", "message", "seq", "attempt"}; in memory only
_RUNNING = set()
_LK = threading.Lock()


def now():
    return datetime.now().isoformat(timespec="seconds")


def settings(project):
    s = ((project or {}).get("notion") or {}).get("sync") or {}
    return {"auto": s.get("auto", True), "every": int(s.get("every") or 2), "last_ok": s.get("last_ok", "")}


def state(pid):
    p = L.project(pid) or {}
    if not p.get("notion"):
        return {"state": "none"}
    st = {"state": "idle", "message": "", "seq": 0, **STATE.get(pid, {})}
    st.pop("attempt", None)
    return {**st, **settings(p), "waiting": 0, "conflicts": 0,
            "token": bool(N.get_token())}


def _st(pid, **kw):
    STATE.setdefault(pid, {}).update(kw)


# ---------- the log (newest first, 30 days) ----------
def log_path(pid):
    return os.path.join(L.pdir(pid), "sync-log.json")


def read_log(pid, limit=None):
    rows = L._read(log_path(pid), [])
    return rows[:limit] if limit else rows


def add_log(pid, rows):
    if not rows:
        return
    with _LK:
        old = L._read(log_path(pid), [])
        cut = (datetime.now() - timedelta(days=LOG_DAYS)).isoformat(timespec="seconds")
        L._write(log_path(pid), [r for r in list(reversed(rows)) + old if r.get("t", "") >= cut][:5000])


def _row(direction, kind, item, field="", old=None, new=None, note=""):
    return {"t": now(), "dir": direction, "kind": kind, "item": item, "field": field,
            "old": _show(old), "new": _show(new), "note": note}


def _show(v):
    if v is None:
        return None
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


# ---------- reading one Production Assets record, in First Assist's terms ----------
def read_asset(pg, link, names=None):
    """The synced fields of one record, as First Assist values (shot "WS", not "WS — Wide Shot")."""
    pr = pg.get("properties") or {}
    v = lambda k: N._val(pr.get(k))
    scenes = {x["id"]: x["name"] for x in link.get("scenes") or []}
    rel = lambda k: [i for i in (v(k) or [])]
    sc = rel(N.P_ASSET["scene"])
    ep = rel(N.P_ASSET["episode"])
    names = names if names is not None else {}
    chars = []
    for cid in rel(N.P_ASSET["characters"]):
        if cid not in names:
            try:
                names[cid] = N._page_title(cid)
            except N.NotionError:
                names[cid] = ""
        if names[cid]:
            chars.append(names[cid])
    kw = str(v("Keywords") or "")
    sel = lambda k, rev=None: (rev or {}).get(v(k) or "", v(k) or "") if rev is not None else (v(k) or "")
    return {
        "title": str(v("Title") or ""), "description": str(v("Description") or ""),
        "keywords": [k.strip() for k in kw.split(",") if k.strip()], "rating": int(v("Rating") or 0),
        "role": v("Role") or "", "scene": scenes.get(sc[0], "") if sc else "", "scene_id": sc[0] if sc else "",
        "episode": ep[0] if ep else "", "characters": sorted(chars, key=str.lower),
        "shot": sel(N.P_ASSET["shot"], REV["shot"]), "angle": sel(N.P_ASSET["angle"], REV["angle"]),
        "movement": sel(N.P_ASSET["movement"], REV["movement"]),
        "environment": v("Environment") or "", "day_night": v("Day / Night") or "", "location": str(v("Location") or ""),
        "status": v(N.P_ASSET["status"]) or "",
    }


def read_notes(page_id, mine):
    """The notes paragraph in the page body: the one First Assist wrote, else the first paragraph."""
    try:
        kids = N._http("GET", f"blocks/{page_id}/children?page_size=20").get("results") or []
    except N.NotionError:
        return None
    paras = [b for b in kids if b.get("type") == "paragraph"]
    pick = next((b for b in paras if b["id"] == mine.get("notes_block")), None) or (paras[0] if paras else None)
    if not pick:
        return ""
    mine["notes_block"] = pick["id"]
    return "".join(t.get("plain_text", "") for t in pick["paragraph"].get("rich_text") or []).strip()


def snapshot(pg, link, notes, names=None):
    """What First Assist remembers about a record after it wrote it or read it."""
    s = read_asset(pg, link, names)
    s["notes"] = notes
    return {"synced": {**{k: s[k] for k in FIELDS}, "scene_id": s["scene_id"]}, "edited": pg.get("last_edited_time", ""),
            "status": s["status"]}


# ---------- applying a Notion value to a clip (Notion wins in stage 1) ----------
def _apply(c, key, val, project, people_by_name, ctx_people):
    rv = c["review"]
    if key in ("title", "description", "role", "notes"):
        rv[key] = val
    elif key == "keywords":
        rv["keywords"] = list(val)
    elif key == "rating":
        rv["rating"] = int(val or 0)
    elif key == "shot":
        rv["shot_type"] = val
    elif key in ("angle", "movement", "scene"):
        rv[key] = val
    elif key == "episode":
        rv["episode"] = val or ""
    elif key in META_KEYS:
        rv.setdefault("meta", {})[META_KEYS[key]] = val
    elif key == "characters":
        ids, missing = [], []
        for n in val:
            pid_ = people_by_name.get(n.strip().lower())
            (ids.append(pid_) if pid_ else missing.append(n))
        rv["people"] = ids
        ai_sure = [x["id"] for x in (c.get("ai") or {}).get("people") or []]
        rv["people_removed"] = [i for i in ai_sure if i not in ids]
        return missing
    return []


def _clip_label(c, e=None):
    return (c["review"].get("title") or (c.get("ai") or {}).get("title") or c["file"])


# ---------- the Production's plan: scenes, episodes, characters ----------
def _diff_plan(old, new):
    rows = []
    o = {x["id"]: x for x in old.get("scenes") or []}
    n = {x["id"]: x for x in new.get("scenes") or []}
    lab = lambda x: (f"SC{int(x['num']):02d} " if isinstance(x.get("num"), (int, float)) else "") + x["name"]
    for i, x in n.items():
        if i not in o:
            rows.append(_row("in", "scene", lab(x), note="Scene added in Notion"))
            continue
        y = o[i]
        for k, label in (("name", "Scene Name"), ("num", "SC#"), ("heading", "Slug: Heading"),
                         ("location", "Slug: Location"), ("time", "Slug: Time")):
            if (y.get(k) or "") != (x.get(k) or ""):
                rows.append(_row("in", "scene", lab(x), label, y.get(k), x.get(k)))
        if sorted(y.get("episodes") or []) != sorted(x.get("episodes") or []):
            eps = {e["id"]: e["title"] for e in (old.get("episodes") or []) + (new.get("episodes") or [])}
            rows.append(_row("in", "scene", lab(x), "Episode", [eps.get(e, "?") for e in y.get("episodes") or []],
                             [eps.get(e, "?") for e in x.get("episodes") or []]))
    for i, y in o.items():
        if i not in n:
            rows.append(_row("in", "scene", lab(y), note="Gone from Notion: its clips keep the name (Scenes not in Notion)"))
    oe = {e["id"]: e for e in old.get("episodes") or []}
    ne = {e["id"]: e for e in new.get("episodes") or []}
    for i, e in ne.items():
        if i not in oe:
            rows.append(_row("in", "episode", e["title"], note="Episode added in Notion"))
        elif oe[i]["title"] != e["title"] or oe[i].get("num") != e.get("num"):
            rows.append(_row("in", "episode", e["title"], "Episode", oe[i]["title"], e["title"]))
    for i, e in oe.items():
        if i not in ne:
            rows.append(_row("in", "episode", e["title"], note="Gone from Notion"))
    return rows


def _people_from_characters(link, old_link):
    """Characters of the Production -> People. Matched by name once, then by the Character's page ID
    (person["notion_char"]). A Character renamed in Notion renames the person. Nothing is deleted."""
    rows = []
    with L.LOCK:
        lib = L.load_lib()
        ppl = lib["people"]
        by_char = {p.get("notion_char"): p for p in ppl if p.get("notion_char")}
        by_name = {p["name"].strip().lower(): p for p in ppl if p.get("name")}
        changed = False
        for ch in link.get("characters") or []:
            p = by_char.get(ch["id"])
            if p:
                if p["name"] != ch["name"] and ch["name"].strip():
                    rows.append(_row("in", "person", ch["name"], "Name", p["name"], ch["name"],
                                     "Character renamed in Notion"))
                    p["name"] = ch["name"].strip()
                    p.update(L.split_name(p["name"]))
                    changed = True
                continue
            p = by_name.get(ch["name"].strip().lower())
            if p and not p.get("notion_char"):
                p["notion_char"] = ch["id"]  # matched by name once; by ID from now on
                changed = True
                continue
            if not p:
                base = "".join(ch_ if ch_.isalnum() else "-" for ch_ in ch["name"].lower()).strip("-") or "person"
                ids = {x["id"] for x in ppl}
                new_id, k = base, 2
                while new_id in ids:
                    new_id, k = f"{base}-{k}", k + 1
                person = {"id": new_id, "name": ch["name"].strip(), "face": "", "added": now(), "notion_char": ch["id"],
                          **L.split_name(ch["name"].strip())}
                ppl.append(person)
                by_name[person["name"].lower()] = person
                rows.append(_row("in", "person", person["name"], note="Character added in Notion: now in People"))
                changed = True
        if changed:
            L.save_lib(lib)
    return rows


# ---------- one check ----------
def _since_filter(since):
    return {"timestamp": "last_edited_time", "last_edited_time": {"on_or_after": since}}


def check(pid, full=False):
    """Read what changed in Notion and apply it. full=True (project opened, Sync now) reads everything."""
    p = L.project(pid)
    link = (p or {}).get("notion")
    if not link or not N.get_token():
        return {"skipped": True}
    started = datetime.now()
    s = settings(p)
    since = ""
    if s["last_ok"] and not full:
        since = (datetime.fromisoformat(s["last_ok"]) - timedelta(minutes=OVERLAP)).astimezone().isoformat(timespec="seconds")
    rows = []
    prod = link["production"]
    plan_changed = full or not since
    if not plan_changed:
        eps = [e["id"] for e in link.get("episodes") or []]
        tests = [("scenes", {"and": [{"or": [N._related(N.P_SCENE["production"], prod)]
                                      + [N._related(N.P_SCENE["episodes"], e) for e in eps][:99]}, _since_filter(since)]}),
                 ("episodes", {"and": [N._related(N.P_EP["production"], prod), _since_filter(since)]}),
                 ("characters", {"and": [N._related(N.P_CHAR["productions"], prod), _since_filter(since)]})]
        for key, flt in tests:
            if N._query(key, flt):
                plan_changed = True
                break
    if plan_changed:
        new = N.pull(prod)
        rows += _diff_plan(link, new)
        res = L.set_notion(pid, new)
        if res.get("renamed", {}).get("clips"):
            rows.append(_row("in", "scene", "", note=f"{res['renamed']['clips']} clips follow the renamed scenes"))
        link = (L.project(pid) or {}).get("notion") or new
        rows += _people_from_characters(link, None)
    # sent clips
    flt = [N._related(N.P_ASSET["production"], prod), {"property": N.P_ASSET["sorter_id"], "rich_text": {"is_not_empty": True}}]
    if since:
        flt.append(_since_filter(since))
    pages = N._query("assets", {"and": flt})
    rows += _apply_pages(pid, p, link, pages, full=full or not since)
    with L.LOCK:  # remember the good check (per project, in the link)
        lib = L.load_lib()
        pr = next(x for x in lib["projects"] if x["id"] == pid)
        if pr.get("notion"):
            pr["notion"].setdefault("sync", {})["last_ok"] = started.isoformat(timespec="seconds")
            L.save_lib(lib)
    add_log(pid, rows)
    return {"rows": len(rows)}


def _apply_pages(pid, p, link, pages, full=False):
    rows = []
    if not pages:
        return rows
    by_sid = {}
    for pg in pages:
        sid = N._val((pg.get("properties") or {}).get(N.P_ASSET["sorter_id"])) or ""
        if sid.startswith(pid + "/"):
            by_sid[sid.split("/", 1)[1]] = pg
    if not by_sid:
        return rows
    names = {c["id"]: c["name"] for c in link.get("characters") or []}
    lib = L.load_lib()
    people_by_name = {x["name"].strip().lower(): x["id"] for x in lib.get("people") or [] if x.get("name")}
    eps = {e["id"]: e["title"] for e in link.get("episodes") or []}
    # notes need one more request per record, and only when the page changed since we last saw it
    with L.LOCK:
        cat = L.load_cat(pid)
    notes_now = {}
    for cid, pg in by_sid.items():
        c = cat["clips"].get(cid)
        mine = (c or {}).get("notion") or {}
        if c and mine.get("synced") is not None and (pg.get("last_edited_time") != mine.get("edited") or _recent(pg)):
            notes_now[cid] = read_notes(pg["id"], mine)
    with L.LOCK:
        cat = L.load_cat(pid)
        for cid, pg in by_sid.items():
            c = cat["clips"].get(cid)
            if not c:
                continue
            mine = c.setdefault("notion", {})
            nv = read_asset(pg, link, names)
            mine["status"] = nv["status"]
            if mine.get("synced") is None:  # first look at a record sent before v1.18: start from Notion's values
                nv["notes"] = mine.get("notes", "")
                mine.update({"synced": {**{k: nv[k] for k in FIELDS}, "scene_id": nv["scene_id"]},
                             "edited": pg.get("last_edited_time", "")})
                continue
            if pg.get("last_edited_time") == mine.get("edited") and not _recent(pg) and not full:
                continue  # Notion's edit time is to the minute: recent pages, and every page on a full check, are compared
            nv["notes"] = notes_now.get(cid) if notes_now.get(cid) is not None else mine["synced"].get("notes", "")
            label = _clip_label(c)
            if mine["synced"].get("scene_id") == nv["scene_id"]:  # same scene page, maybe renamed: the clips already follow
                mine["synced"]["scene"] = nv["scene"]
            mine["synced"]["scene_id"] = nv["scene_id"]
            for key, field in FIELDS.items():
                old = mine["synced"].get(key)
                new = nv[key]
                if _same(old, new):
                    continue
                missing = _apply(c, key, new, p, people_by_name, None)
                show_old, show_new = old, new
                if key == "episode":
                    show_old, show_new = eps.get(old, old or ""), eps.get(new, new or "")
                rows.append({**_row("in", "clip", label, field, show_old, show_new), "cid": cid})
                if missing:
                    rows.append({**_row("in", "clip", label, field, note="Not in People yet: " + ", ".join(missing)), "cid": cid})
                mine.setdefault("changed", {})[key] = now()
                mine["synced"][key] = new
            mine["edited"] = pg.get("last_edited_time", "")
        L.save_cat(pid, cat)
    return rows


def _recent(pg):
    try:
        t = datetime.fromisoformat(pg.get("last_edited_time", "").replace("Z", "+00:00"))
    except ValueError:
        return True
    return (datetime.now(t.tzinfo) - t) < timedelta(minutes=OVERLAP)


def _same(a, b):
    if isinstance(a, list) or isinstance(b, list):
        return list(a or []) == list(b or [])
    return (a if a is not None else "") == (b if b is not None else "")


# ---------- running checks in the background ----------
def start(pid, full=False):
    p = L.project(pid)
    if not (p or {}).get("notion") or not N.get_token():
        return state(pid)
    with _LK:
        if pid in _RUNNING:
            return state(pid)
        _RUNNING.add(pid)
    _st(pid, state="busy", attempt=time.time())

    def run():
        try:
            res = check(pid, full=full)
            seq = STATE.get(pid, {}).get("seq", 0) + (1 if res.get("rows") else 0)
            _st(pid, state="ok", message="", seq=seq)
        except N.NotionError as e:
            _st(pid, state="offline" if e.code == "network" else "error", message=e.friendly)
        except Exception as e:  # noqa: BLE001
            _st(pid, state="error", message=f"Sync stopped: {e}")
        finally:
            with _LK:
                _RUNNING.discard(pid)

    threading.Thread(target=run, daemon=True).start()
    return state(pid)


def maybe_run(pid):
    """Called by the open project's status poll: start a check when one is due."""
    p = L.project(pid)
    if not (p or {}).get("notion"):
        return
    s = settings(p)
    if not s["auto"] or pid in _RUNNING:
        return
    last = STATE.get(pid, {}).get("attempt", 0)
    if not last:  # not checked since the app started: opening the project does a full check
        return
    if time.time() - last >= s["every"] * 60:
        start(pid)


def set_settings(pid, auto=None, every=None):
    with L.LOCK:
        lib = L.load_lib()
        pr = next(x for x in lib["projects"] if x["id"] == pid)
        if not pr.get("notion"):
            return {"error": "This project isn't linked to Notion."}
        s = pr["notion"].setdefault("sync", {})
        if auto is not None:
            s["auto"] = bool(auto)
        if every is not None and int(every) in (1, 2, 5, 10):
            s["every"] = int(every)
        L.save_lib(lib)
    return state(pid)


def seen(pid, cid):
    """The "changed in Notion" dots go once the clip has been looked at."""
    with L.LOCK:
        cat = L.load_cat(pid)
        c = cat["clips"].get(cid)
        if c and (c.get("notion") or {}).get("changed"):
            c["notion"].pop("changed", None)
            L.save_cat(pid, cat)
    return {"ok": True}
