"""Two-way Notion sync (v1.18). Stage 1: the read side.

First Assist checks Notion (it can't be told about changes): when a project is opened, every few minutes while it's
open, and on Sync now. A check reads only what was edited since the last good check, applies it and logs it.

What comes in: the Production's scenes, episodes and characters (renames follow by page ID), and the synced fields
of the Production Assets records First Assist made (sent clips). Status is shown, never changed.

A sent clip remembers, per field, the value Notion had at the last sync (clip["notion"]["synced"]). A field counts as
changed in Notion only when Notion's value differs from that, so First Assist's own writes never come back as
changes. A field changed in both apps since the last sync is a conflict (stage 3): First Assist keeps its value and
writes neither until you choose; the value that loses goes into the log."""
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
    return {"auto": s.get("auto", True), "every": int(s.get("every") or 2), "last_ok": s.get("last_ok", ""),
            "ai_scenes": ai_scenes(project)}


def ai_scenes(project):
    """Scenes from AI (stage 4): "notion" = only the Production's scenes; "suggest" = when no Notion scene fits,
    the AI's own scene name is kept (it shows under Scenes not in Notion). Default from the shoot type."""
    v = (((project or {}).get("notion") or {}).get("sync") or {}).get("ai_scenes")
    if v in ("notion", "suggest"):
        return v
    import export
    return "notion" if export.shoot_type_of(project) == "scripted" else "suggest"


def state(pid):
    p = L.project(pid) or {}
    if not p.get("notion"):
        return {"state": "none"}
    st = {"state": "idle", "message": "", "seq": 0, **STATE.get(pid, {})}
    st.pop("attempt", None)
    st.pop("wscan", None)
    if "conflicts" not in st:
        st["conflicts"] = count_conflicts(pid)
        _st(pid, conflicts=st["conflicts"])
    return {"waiting": 0, **st, **settings(p), "token": bool(N.get_token())}


def _st(pid, **kw):
    STATE.setdefault(pid, {}).update(kw)


# ---------- the log (newest first, 30 days) ----------
def log_path(pid):
    return os.path.join(L.pdir(pid), "sync-log.json")


def read_log(pid, limit=None):
    rows = L._read(log_path(pid), [])
    return rows[:limit] if limit else rows


def today_count(pid):
    day = datetime.now().date().isoformat()
    return sum(1 for r in read_log(pid) if (r.get("t") or "").startswith(day))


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
def read_asset(pg, link, names=None, want_chars=True):
    """The synced fields of one record, as First Assist values (shot "WS", not "WS — Wide Shot")."""
    pr = pg.get("properties") or {}
    v = lambda k: N._val(pr.get(k))
    scenes = {x["id"]: x["name"] for x in link.get("scenes") or []}
    rel = lambda k: [i for i in (v(k) or [])]
    sc = rel(N.P_ASSET["scene"])
    ep = rel(N.P_ASSET["episode"])
    names = names if names is not None else {}
    chars = []
    for cid in rel(N.P_ASSET["characters"]) if want_chars else []:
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


# ---------- First Assist's side: the same fields, worked out from the clip (what Send would write) ----------
TECH = ("title", "production", "clip", "duration", "format", "sorter_id")  # P_ASSET keys First Assist always owns
TECH_NAMES = ("Source In", "Source Out", "Camera", "File Path")


def clip_meta(p, c, e):
    import export
    return {**export.project_meta(p), **export.scene_meta(p, e["scene"]),
            **{k: v for k, v in (c["review"].get("meta") or {}).items() if str(v).strip()}}


def fa_values(p, c, e, meta):
    import export
    x = export.find_scene(p, e["scene"]) if e["scene"] else None
    loc = meta.get("Location") or p.get("location") or ((c.get("location") or {}).get("name") or "")
    return {"title": e["title"] or "", "description": e["description"] or "", "keywords": list(e["keywords"] or []),
            "rating": int(e["rating"] or 0), "role": e["role"] or "", "scene": x["name"] if x else "",
            "scene_id": x["id"] if x else "",
            "episode": e.get("episode") or "", "characters": sorted(e["people"], key=str.lower),
            "shot": e["shot_type"] if e["shot_type"] in N.SHOT_SIZE else "",
            "angle": e["angle"] if e["angle"] in N.CAMERA_ANGLE else "",
            "movement": e["movement"] if e["movement"] in N.CAMERA_MOVEMENT else "",
            "environment": N.ENVIRONMENT.get(meta.get("Environment", ""), ""),
            "day_night": N.day_night_for_notion(meta.get("Day / Night")), "location": loc,
            "notes": (e.get("notes") or "").strip()}


def tech_props(props):
    keep = {N.P_ASSET[k] for k in TECH} | set(TECH_NAMES)
    return {k: v for k, v in props.items() if k in keep}


def tech_sig(props):
    return json.dumps(tech_props(props), sort_keys=True)


def fa_all(p, cat, lib, only=None):
    """cid -> (values, tech signature, effective, meta, record properties) for sent, approved clips."""
    import export
    clips = sorted(cat["clips"].values(), key=lambda c: (c["meta"].get("recorded", ""), c["file"]))
    ctx = export.context(p, clips, lib.get("people"), lib.get("settings"))
    out = {}
    for c in clips:
        if only is not None and c["id"] not in only:
            continue
        if not (c.get("notion") or {}).get("page") or c["review"].get("status") not in L.SELECTED:
            continue
        e = export.effective(c, ctx)
        meta = clip_meta(p, c, e)
        props, _ = N.asset_properties(c, e, p, meta, creating=False)
        out[c["id"]] = (fa_values(p, c, e, meta), tech_sig(props), e, meta, props)
    return out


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
        dropped = {x.replace("-", "") for x in lib.get("notion_chars_dropped") or []}
        changed = False
        for ch in link.get("characters") or []:
            if ch["id"].replace("-", "") in dropped:
                continue  # you deleted this person in First Assist: the Character stays in Notion only
            p = by_char.get(ch["id"])
            if p:
                was = p.get("notion_name", p["name"])
                # renamed in Notion (and not meanwhile in First Assist, whose rename goes out instead)
                if ch["name"].strip() and ch["name"] != was and p["name"] == was:
                    rows.append(_row("in", "person", ch["name"], "Name", p["name"], ch["name"],
                                     "Character renamed in Notion"))
                    p["name"] = ch["name"].strip()
                    p.update(L.split_name(p["name"]))
                    p["notion_name"] = p["name"]
                    changed = True
                elif "notion_name" not in p:
                    p["notion_name"] = ch["name"]
                    changed = True
                continue
            p = by_name.get(ch["name"].strip().lower())
            if p and not p.get("notion_char"):
                p["notion_char"], p["notion_name"] = ch["id"], ch["name"]  # matched by name once; by ID from now on
                changed = True
                continue
            if not p:
                base = "".join(ch_ if ch_.isalnum() else "-" for ch_ in ch["name"].lower()).strip("-") or "person"
                ids = {x["id"] for x in ppl}
                new_id, k = base, 2
                while new_id in ids:
                    new_id, k = f"{base}-{k}", k + 1
                person = {"id": new_id, "name": ch["name"].strip(), "face": "", "added": now(), "notion_char": ch["id"],
                          "notion_name": ch["name"].strip(),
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
        for sid, ent in ((link.get("sync") or {}).get("scene_out") or {}).items():  # edits not yet written stay
            for x in new.get("scenes") or []:
                if x["id"] == sid:
                    x.update(ent.get("fields") or {})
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
    _recount(pid)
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
    baseline, applied = set(), {}
    since = settings(p)["last_ok"]
    with L.LOCK:
        cat = L.load_cat(pid)
        # First Assist's values now, for the records about to be compared: a field changed in both apps is a conflict
        look = {cid for cid, pg in by_sid.items() if cid in cat["clips"]
                and (cat["clips"][cid].get("notion") or {}).get("fa") is not None
                and (full or _recent(pg) or pg.get("last_edited_time") != cat["clips"][cid]["notion"].get("edited"))}
        fa_now = fa_all(p, cat, lib, only=look) if look else {}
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
                baseline.add(cid)
                continue
            if pg.get("last_edited_time") == mine.get("edited") and not _recent(pg) and not full:
                continue  # Notion's edit time is to the minute: recent pages, and every page on a full check, are compared
            nv["notes"] = notes_now.get(cid) if notes_now.get(cid) is not None else mine["synced"].get("notes", "")
            label = _clip_label(c)
            if mine["synced"].get("scene_id") == nv["scene_id"]:  # same scene page, maybe renamed: the clips already follow
                mine["synced"]["scene"] = nv["scene"]
            took = applied.setdefault(cid, [])
            cf = mine.get("conflicts") or {}
            fv = (fa_now.get(cid) or (None,))[0]
            for key, field in FIELDS.items():
                old = mine["synced"].get(key)
                new = nv[key]
                if key == "scene" and mine["synced"].get("scene_id") == nv["scene_id"]:
                    new = old
                if _same(old, new):
                    if key in cf:  # Notion went back to what it was: no conflict, First Assist's change goes out
                        cf.pop(key)
                    continue
                if fv is not None and _fa_changed(key, fv, mine["fa"]):
                    if _agree(key, fv, nv):  # both apps made the same change
                        cf.pop(key, None)
                        mine["synced"][key] = new
                        mine["fa"][key] = fv[key]
                        if key == "scene":
                            mine["synced"]["scene_id"] = mine["fa"]["scene_id"] = nv["scene_id"]
                        continue
                    prev = cf.get(key)
                    cf[key] = {"notion": new, "notion_sid": nv["scene_id"], "fa": fv[key],
                               "since": (prev or {}).get("since") or since, "t": (prev or {}).get("t") or now(),
                               "t_notion": pg.get("last_edited_time", ""), "t_fa": (prev or {}).get("t_fa", "")}
                    if not prev:
                        rows.append({**_row("cf", "clip", label, field, note="Changed in both apps: waiting for you"), "cid": cid})
                    continue
                cf.pop(key, None)
                missing = _apply(c, key, new, p, people_by_name, None)
                show_old, show_new = old, new
                if key == "episode":
                    show_old, show_new = eps.get(old, old or ""), eps.get(new, new or "")
                rows.append({**_row("in", "clip", label, field, show_old, show_new), "cid": cid})
                if missing:
                    rows.append({**_row("in", "clip", label, field, note="Not in People yet: " + ", ".join(missing)), "cid": cid})
                mine.setdefault("changed", {})[key] = now()
                mine["synced"][key] = new
                if key == "scene":
                    mine["synced"]["scene_id"] = nv["scene_id"]
                took.append(key)
            if cf:
                mine["conflicts"] = cf
            else:
                mine.pop("conflicts", None)
            mine["edited"] = pg.get("last_edited_time", "")
        # First Assist's side of each field now: for a first look, and for fields Notion just changed, so neither
        # goes back out as a change of First Assist's (a Character not in People stays in Notion, for instance)
        follow = baseline | {cid for cid, ks in applied.items() if ks} | {
            cid for cid in by_sid if cid in cat["clips"] and (cat["clips"][cid].get("notion") or {}).get("synced") is not None
            and cat["clips"][cid]["notion"].get("fa") is None}
        if follow:
            fa = fa_all(p, cat, L.load_lib(), only=follow)
            for cid in follow:
                if cid not in fa:
                    continue
                mine = cat["clips"][cid]["notion"]
                if cid in baseline or mine.get("fa") is None:
                    mine["fa"], mine["tech"] = fa[cid][0], fa[cid][1]
                else:
                    for k in applied.get(cid, []):
                        mine["fa"][k] = fa[cid][0][k]
                        if k == "scene":
                            mine["fa"]["scene_id"] = fa[cid][0]["scene_id"]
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


def _notion_changed(key, nv, synced):
    if key == "scene":
        return nv["scene_id"] != synced.get("scene_id")
    return not _same(nv[key], synced.get(key))


def _fa_changed(key, fv, fa):
    """Did First Assist change this field since the last sync? A scene counts only when it's a different scene page."""
    if key == "scene" and "scene_id" in fa:
        return fv["scene_id"] != fa["scene_id"]
    return not _same(fv[key], fa.get(key))


def _agree(key, fv, nv):
    if key == "scene":
        return fv["scene_id"] == nv["scene_id"]
    if key == "characters":
        return sorted(x.lower() for x in fv[key]) == sorted(x.lower() for x in nv[key])
    return _same(fv[key], nv[key])


# ---------- stage 2: First Assist -> Notion, a few seconds after you stop editing ----------
DEBOUNCE = 3           # seconds a clip's values must stay the same before they're written
RETRY = 60             # seconds before trying a record again after Notion refused it
PEND = {}              # pid -> {cid: [signature, first seen, retry after]}
PROP_OF = {"title": ["Title"], "description": ["Description"], "keywords": ["Keywords"], "rating": ["Rating"],
           "role": ["Role"], "scene": [N.P_ASSET["scene"], N.P_ASSET["abbrev"]], "episode": [N.P_ASSET["episode"]],
           "characters": [N.P_ASSET["characters"]], "shot": [N.P_ASSET["shot"]], "angle": [N.P_ASSET["angle"]],
           "movement": [N.P_ASSET["movement"]], "environment": ["Environment"], "day_night": ["Day / Night"],
           "location": ["Location"]}


def pending(pid):
    """Sent clips whose First Assist values changed since the last sync: cid -> (fields, tech changed, fa row)."""
    p = L.project(pid)
    if not (p or {}).get("notion"):
        return {}
    with L.LOCK:
        cat = L.load_cat(pid)
    out = {}
    ready = {cid for cid, c in cat["clips"].items() if (c.get("notion") or {}).get("fa") is not None}
    if not ready:
        return {}
    for cid, row in fa_all(p, cat, L.load_lib(), only=ready).items():
        mine = cat["clips"][cid]["notion"]
        fields = [k for k in FIELDS if _fa_changed(k, row[0], mine["fa"])]  # scene: a different scene page only
        fields = [k for k in fields if k not in (mine.get("conflicts") or {})]  # held until you choose
        tech = row[1] != mine.get("tech")
        if fields or tech:
            out[cid] = (fields, tech, row, mine)
    return out


def write_due(pid, force=False):
    """Write the clips whose changes have settled (all of them with force, e.g. Sync now). Returns rows logged."""
    p = L.project(pid)
    link = (p or {}).get("notion")
    if not link:
        return []
    fill_scene_episodes(pid)
    srows = write_people(pid) + write_scenes(pid, force)
    pend = pending(pid)
    mem = PEND.setdefault(pid, {})
    for cid in list(mem):
        if cid not in pend:
            mem.pop(cid)
    t = time.time()
    due = []
    for cid, (fields, tech, row, mine) in pend.items():
        sig = json.dumps([row[0], row[1]], sort_keys=True, default=str)
        m = mem.get(cid)
        if not m or m[0] != sig:
            mem[cid] = m = [sig, t, 0]
        if t < m[2] and not force:
            continue
        if force or t - m[1] >= DEBOUNCE:
            due.append(cid)
    scenes_left = len(((link.get("sync") or {}).get("scene_out") or {})) if not srows else 0
    _st(pid, waiting=len(pend) + scenes_left)
    if not due:
        return srows
    rows, done, chars = [], {}, None
    clash, agree = {}, {}
    cnames = {x["id"]: x["name"] for x in link.get("characters") or []}
    for cid in due:
        fields, tech, row, mine = pend[cid]
        fa, sig, e, meta, props = row
        body = tech_props(props)
        try:  # read the record first: a field Notion changed since the last sync is a conflict, not overwritten
            cur = N._http("GET", f"pages/{mine['page']}")
            nv = read_asset(cur, link, dict(cnames), want_chars="characters" in fields)
            if "notes" in fields:
                got = read_notes(cur["id"], {"notes_block": mine.get("notes_block")})
                nv["notes"] = mine["synced"].get("notes", "") if got is None else got
            for k in list(fields):
                if not _notion_changed(k, nv, mine["synced"]):
                    continue
                fields.remove(k)
                (agree if _agree(k, fa, nv) else clash).setdefault(cid, {})[k] = (nv[k], nv["scene_id"])
            for k in fields:
                for name in PROP_OF.get(k, []):
                    if name in props:
                        body[name] = props[name]
            if "characters" in fields:
                chars = chars or _chars_with_links()
                body[N.P_ASSET["characters"]] = {"relation": [{"id": i} for i in chars.ids(e["people"])]}
            if not fields and not tech:
                mem.pop(cid, None)
                continue
            pg = N._http("PATCH", f"pages/{mine['page']}", {"properties": body})
            notes_block = mine.get("notes_block")
            if "notes" in fields:
                tmp = {"notes_block": notes_block}
                N._set_notes(pg["id"], notes_block, fa["notes"], tmp)
                notes_block = tmp.get("notes_block")
        except N.NotionError as err:
            if err.code == "network":
                raise
            mem[cid][2] = time.time() + RETRY
            rows.append({**_row("out", "clip", fa["title"] or cid, note=f"Couldn't write to Notion: {err.friendly}"), "cid": cid})
            continue
        names = {chars.ids([n])[0]: n for n in e["people"]} if "characters" in fields else None
        snap = read_asset(pg, link, names, want_chars="characters" in fields)
        done[cid] = (fields, fa, sig, snap, notes_block)
        for k in fields:
            rows.append({**_row("out", "clip", fa["title"] or cid, FIELDS[k], _out_show(k, mine["fa"].get(k), link),
                                _out_show(k, fa[k], link)), "cid": cid})
        mem.pop(cid, None)
    if done or clash or agree:
        with L.LOCK:
            cat = L.load_cat(pid)
            since = settings(L.project(pid))["last_ok"]
            for cid, ks in list(clash.items()) + list(agree.items()):
                c = cat["clips"].get(cid)
                if not c:
                    continue
                mine = c.setdefault("notion", {})
                fa = pend[cid][2][0]
                for k, (nval, nsid) in ks.items():
                    if cid in clash and k in clash[cid]:
                        cf = mine.setdefault("conflicts", {})
                        if k not in cf:
                            rows.append({**_row("cf", "clip", _clip_label(c), FIELDS[k],
                                                note="Changed in both apps: waiting for you"), "cid": cid})
                        cf[k] = {"notion": nval, "notion_sid": nsid, "fa": fa[k], "since": (cf.get(k) or {}).get("since") or since,
                                 "t": (cf.get(k) or {}).get("t") or now(), "t_notion": "",
                                 "t_fa": datetime.fromtimestamp(mem.get(cid, [0, t])[1]).isoformat(timespec="seconds")}
                    else:  # Notion already has First Assist's value
                        mine["synced"][k], mine["fa"][k] = nval, fa[k]
                        if k == "scene":
                            mine["synced"]["scene_id"] = mine["fa"]["scene_id"] = nsid
            for cid, (fields, fa, sig, snap, notes_block) in done.items():
                c = cat["clips"].get(cid)
                if not c:
                    continue
                mine = c.setdefault("notion", {})
                mine.setdefault("fa", {})
                for k in fields:  # only what was written: a field Notion changed meanwhile is still noticed
                    mine["fa"][k] = fa[k]
                    if k == "scene":
                        mine["fa"]["scene_id"] = fa["scene_id"]
                    mine["synced"][k] = fa["notes"] if k == "notes" else snap[k]
                if "scene" in fields:
                    mine["synced"]["scene_id"] = snap["scene_id"]
                if "notes" in fields:
                    mine["notes"], mine["notes_block"] = fa["notes"], notes_block
                mine["tech"] = sig
            L.save_cat(pid, cat)
    _st(pid, waiting=max(0, len(pend) - len(done) - len([c for c in clash if c not in done])))
    if clash:
        _recount(pid)
    add_log(pid, rows)
    return srows + rows


# ---------- scenes edited in First Assist (Metadata › Scene) ----------
SCENE_FIELDS = {"name": "Scene Name", "num": "SC#", "heading": "Slug: Heading", "location": "Slug: Location",
                "time": "Slug: Time", "episodes": "Episode"}


def edit_scene(pid, sid, data):
    """Change a Notion scene from First Assist: saved on the link straight away (clips follow a rename), and
    written to Notion a few seconds later. Only scenes of this project's Production; never deleted."""
    import copy
    p = L.project(pid)
    link = copy.deepcopy((p or {}).get("notion") or {})
    x = next((x for x in link.get("scenes") or [] if x["id"] == sid), None)
    if not x:
        return {"error": "That scene isn't one of this project's Notion scenes."}
    eps = {e["id"] for e in link.get("episodes") or []}
    new = {}
    for k in SCENE_FIELDS:
        if k not in data:
            continue
        v = data[k]
        if k == "name":
            v = str(v or "").strip()[:200]
            if not v:
                return {"error": "A scene needs a name."}
            if any(o["id"] != sid and o["name"].strip().lower() == v.lower() for o in link["scenes"]):
                return {"error": f"There's already a scene called {v}."}
        elif k == "num":
            v = None if v in (None, "") else (int(float(v)) if float(v).is_integer() else float(v))
        elif k == "episodes":
            v = [e for e in (v or []) if e in eps]
        else:
            v = str(v or "").strip().upper() if k != "heading" else str(v or "").strip()
        if v != x.get(k):
            new[k] = v
    if not new:
        return {"ok": True, "link": link}
    old = {k: x.get(k) for k in new}
    x.update(new)
    if any(k in new for k in ("heading", "location", "time")):
        x["slug"] = ""  # Notion's formula catches up on the next check; until then it's built from the parts
    sync_ = link.setdefault("sync", {})
    out = sync_.setdefault("scene_out", {})
    ent = out.setdefault(sid, {"fields": {}, "old": {}})
    for k, v in new.items():
        ent["old"].setdefault(k, old[k])
        ent["fields"][k] = v
    ent["t"] = time.time()
    res = L.set_notion(pid, link)
    return {"ok": True, "renamed": res.get("renamed"), "link": (L.project(pid) or {}).get("notion")}


def _scene_props(fields):
    props = {}
    for k, v in fields.items():
        name = N.P_SCENE[k] if k in N.P_SCENE else SCENE_FIELDS[k]
        if k == "name":
            props[name] = {"title": [{"text": {"content": v}}]}
        elif k == "num":
            props[name] = {"number": v}
        elif k == "episodes":
            props[N.P_SCENE["episodes"]] = {"relation": [{"id": e} for e in v]}
        else:
            props[name] = {"select": {"name": v} if v else None}
    return props


def write_scenes(pid, force=False):
    p = L.project(pid)
    link = (p or {}).get("notion") or {}
    out = (link.get("sync") or {}).get("scene_out") or {}
    due = [sid for sid, ent in out.items() if force or time.time() - ent.get("t", 0) >= DEBOUNCE]
    rows, done = [], []
    names = {x["id"]: x for x in link.get("scenes") or []}
    eps = {e["id"]: e["title"] for e in link.get("episodes") or []}
    for sid in due:
        ent = out[sid]
        x = names.get(sid)
        if not x:  # gone from Notion meanwhile: nothing to write
            done.append(sid)
            continue
        try:
            N._http("PATCH", f"pages/{sid}", {"properties": _scene_props(ent["fields"])})
        except N.NotionError as err:
            if err.code == "network":
                raise
            rows.append(_row("out", "scene", x["name"], note=f"Couldn't write to Notion: {err.friendly}"))
            done.append(sid)
            continue
        lab = (f"SC{int(x['num']):02d} " if isinstance(x.get("num"), (int, float)) else "") + x["name"]
        for k, v in ent["fields"].items():
            o = ent["old"].get(k)
            if k == "episodes":
                o, v = [eps.get(e, "?") for e in o or []], [eps.get(e, "?") for e in v or []]
            rows.append(_row("out", "scene", lab, SCENE_FIELDS[k], o, v))
        done.append(sid)
    if done:
        with L.LOCK:
            lib = L.load_lib()
            pr = next(x for x in lib["projects"] if x["id"] == pid)
            so = ((pr.get("notion") or {}).get("sync") or {}).get("scene_out") or {}
            for sid in done:
                if sid in so and (force or so[sid].get("t", 0) <= out[sid].get("t", 0)):
                    so.pop(sid)
            L.save_lib(lib)
    add_log(pid, rows)
    return rows


def _out_show(k, v, link):
    if k == "episode":
        return {e["id"]: e["title"] for e in link.get("episodes") or []}.get(v, v or "")
    return v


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
            wrote = write_due(pid, force=True)  # Sync now and checks send what's waiting first
            res = check(pid, full=full)
            seq = STATE.get(pid, {}).get("seq", 0) + (1 if res.get("rows") or wrote else 0)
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
    if pid in _RUNNING:
        return
    if not s["auto"]:  # off: nothing goes out until Sync now, but the indicator still counts what's waiting
        if time.time() - STATE.get(pid, {}).get("wscan", 0) >= 10:
            _st(pid, wscan=time.time(), waiting=len(pending(pid)))
        return
    last = STATE.get(pid, {}).get("attempt", 0)
    if not last:  # not checked since the app started (e.g. just linked while open): a full check now
        start(pid, full=True)
        return
    if time.time() - last >= s["every"] * 60:
        start(pid)
        return
    if time.time() - STATE.get(pid, {}).get("wscan", 0) < 2:
        return
    _st(pid, wscan=time.time())
    with _LK:
        if pid in _RUNNING:
            return
        _RUNNING.add(pid)

    def writer():
        try:
            if write_due(pid):
                _st(pid, state="ok", message="", seq=STATE.get(pid, {}).get("seq", 0) + 1)
        except N.NotionError as e:
            _st(pid, state="offline" if e.code == "network" else "error", message=e.friendly)
        except Exception as e:  # noqa: BLE001
            _st(pid, state="error", message=f"Sync stopped: {e}")
        finally:
            with _LK:
                _RUNNING.discard(pid)
    threading.Thread(target=writer, daemon=True).start()


def set_settings(pid, auto=None, every=None, scenes=None):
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
        if scenes in ("notion", "suggest"):
            s["ai_scenes"] = scenes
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


# ---------- stage 3: conflicts (the same field changed in both apps since the last sync) ----------
def count_conflicts(pid):
    if not ((L.project(pid) or {}).get("notion")):
        return 0
    cat = L.load_cat(pid)
    return sum(len((c.get("notion") or {}).get("conflicts") or {}) for c in cat["clips"].values())


def _recount(pid):
    _st(pid, conflicts=count_conflicts(pid))


def _cf_show(k, v, link):
    if k == "episode":
        return _out_show(k, v, link)
    return _show(v) or ""


def conflicts(pid):
    """Every open conflict, oldest first, with both values as you'd read them."""
    p = L.project(pid) or {}
    link = p.get("notion") or {}
    cat = L.load_cat(pid)
    out = []
    for cid, c in cat["clips"].items():
        for k, cf in ((c.get("notion") or {}).get("conflicts") or {}).items():
            out.append({"cid": cid, "clip": _clip_label(c), "field": k, "label": FIELDS.get(k, k),
                        "fa": _cf_show(k, cf.get("fa"), link), "notion": _cf_show(k, cf.get("notion"), link),
                        "since": cf.get("since", ""), "t": cf.get("t", ""), "t_fa": cf.get("t_fa", ""),
                        "t_notion": cf.get("t_notion", "")})
    out.sort(key=lambda x: (x["t"], x["clip"].lower(), x["label"]))
    return {"conflicts": out, "project": p.get("name", "")}


def resolve(pid, cid, field, keep, all_like=False):
    """Settle a conflict. keep="fa": First Assist's value goes to Notion on the next write. keep="notion": Notion's
    value is applied here. all_like: every open conflict on the same field in this project, the same way.
    The value that loses goes into the Sync log, in full, so it can be copied back."""
    if keep not in ("fa", "notion"):
        return {"error": "Choose whose value to keep."}
    p = L.project(pid)
    link = (p or {}).get("notion") or {}
    rows, took = [], set()
    with L.LOCK:
        cat = L.load_cat(pid)
        lib = L.load_lib()
        people_by_name = {x["name"].strip().lower(): x["id"] for x in lib.get("people") or [] if x.get("name")}
        targets = [(x, field) for x, c in cat["clips"].items() if field in ((c.get("notion") or {}).get("conflicts") or {})] \
            if all_like else [(cid, field)]
        for x, k in targets:
            c = cat["clips"].get(x)
            mine = (c or {}).get("notion") or {}
            cf = (mine.get("conflicts") or {}).pop(k, None)
            if not cf:
                continue
            if not mine["conflicts"]:
                mine.pop("conflicts")
            label = _clip_label(c)
            mine["synced"][k] = cf["notion"]  # Notion's value has now been seen either way
            if k == "scene":
                mine["synced"]["scene_id"] = cf.get("notion_sid", "")
            if keep == "fa":
                rows.append({**_row("cf", "clip", label, FIELDS[k], note="Kept First Assist's"), "cid": x,
                             "lost": _cf_show(k, cf["notion"], link), "lost_from": "Notion"})
            else:
                missing = _apply(c, k, cf["notion"], p, people_by_name, None)
                mine.setdefault("changed", {})[k] = now()
                took.add(x)
                rows.append({**_row("cf", "clip", label, FIELDS[k], note="Kept Notion's"), "cid": x,
                             "lost": _cf_show(k, cf["fa"], link), "lost_from": "First Assist"})
                if missing:
                    rows.append({**_row("in", "clip", label, FIELDS[k], note="Not in People yet: " + ", ".join(missing)),
                                 "cid": x})
        if took:  # First Assist's side now matches Notion's, so nothing goes back out
            fa = fa_all(p, cat, lib, only=took)
            for x in took:
                if x in fa:
                    m = cat["clips"][x]["notion"]
                    m["fa"][field] = fa[x][0][field]
                    if field == "scene":
                        m["fa"]["scene_id"] = fa[x][0]["scene_id"]
        if rows:
            L.save_cat(pid, cat)
    add_log(pid, rows)
    _recount(pid)
    n = len([r for r in rows if r["dir"] == "cf"])
    _st(pid, seq=STATE.get(pid, {}).get("seq", 0) + 1)
    return {"ok": True, "settled": n, **conflicts(pid), "sync": state(pid)}


# ---------- stage 4: Scenes not in Notion -> Create in Notion ----------
def orphans(pid):
    """Scene names on clips that match no Notion scene: name -> {clips, episode (shared, else ""), heading, time}."""
    import export
    p = L.project(pid) or {}
    if not p.get("notion"):
        return {}
    cat = L.load_cat(pid)
    clips = sorted(cat["clips"].values(), key=lambda c: (c["meta"].get("recorded", ""), c["file"]))
    ctx = export.context(p, clips, L.load_lib().get("people"), L.load_lib().get("settings"))
    out = {}
    for c in clips:
        e = export.effective(c, ctx)
        name = (e.get("scene") or "").strip()
        if not name or export.find_scene(p, name):
            continue
        meta = clip_meta(p, c, e)
        g = out.setdefault(name, {"clips": [], "episodes": set(), "picked": set(), "heading": set(), "time": set()})
        g["clips"].append(c["id"])
        g["episodes"].add(e.get("episode") or "")
        if c["review"].get("status") in L.SELECTED:  # approved clips decide the episode; rejected ones never go to Notion
            g["picked"].add(e.get("episode") or "")
        g["heading"].add(N.ENVIRONMENT.get(meta.get("Environment", ""), ""))
        g["time"].add(N.day_night_for_notion(meta.get("Day / Night")))
    one = lambda xs: next(iter(xs)) if len(xs) == 1 else ""
    return {k: {"clips": g["clips"], "episode": one(g["picked"] or g["episodes"]), "heading": one(g["heading"]), "time": one(g["time"])}
            for k, g in out.items()}


_CREATE_LK = threading.Lock()
LAST_SC = {}           # (pid, episode or "") -> highest SC# First Assist gave out this session


def create_scenes(pid, names):
    """One at a time, so scenes created in quick succession each get their own SC#."""
    with _CREATE_LK:
        return _create_scenes(pid, names)


def _create_scenes(pid, names):
    """Make a Scene page in Notion for each name (Scenes not in Notion): Scene Name, the next free SC#, linked to the
    Production and to the clips' episode when they all share one (SC# then counts within that episode), Slug: Heading / Time when all the clips agree.
    Location is left for you. The clips then link to it by page ID (their next write sends the Scene)."""
    p = L.project(pid) or {}
    link = p.get("notion")
    if not link:
        return {"error": "This project isn't linked to Notion."}
    if not N.get_token():
        return {"error": "Notion isn't connected. Add the token in Settings › Notion."}
    orph = orphans(pid)
    names = [n for n in names if n in orph]
    if not names:
        return {"error": "Those scenes are already in Notion."}
    eps = {e["id"]: e["title"] for e in link.get("episodes") or []}
    bare = lambda i: str(i or "").replace("-", "")

    def next_num(ep):
        """SC# runs per episode: the next after the highest among that episode's scenes, so a new episode starts at
        SC01. A scene with no episode (yet) takes the next after the highest in the whole Production."""
        key = ep if ep in eps else ""
        nums = [x["num"] for x in link.get("scenes") or [] if isinstance(x.get("num"), (int, float))
                and (not key or bare(key) in {bare(i) for i in x.get("episodes") or []})]
        return max([int(n) for n in nums] + [LAST_SC.get((pid, key), 0)]) + 1  # Notion's search can lag a new page
    rows, made, made_ids = [], [], []
    sent = {cid for cid, c in L.load_cat(pid)["clips"].items() if (c.get("notion") or {}).get("page")}
    try:
        for name in names:
            g = orph[name]
            nxt = next_num(g["episode"])
            props = {N.P_SCENE["name"]: {"title": [{"text": {"content": name[:200]}}]}, N.P_SCENE["num"]: {"number": nxt},
                     N.P_SCENE["production"]: {"relation": [{"id": link["production"]}]}}
            if g["episode"] and g["episode"] in eps:
                props[N.P_SCENE["episodes"]] = {"relation": [{"id": g["episode"]}]}
            if g["heading"]:
                props[N.P_SCENE["heading"]] = {"select": {"name": g["heading"]}}
            if g["time"]:
                props[N.P_SCENE["time"]] = {"select": {"name": g["time"]}}
            pg = N._http("POST", "pages", {"parent": {"type": "data_source_id", "data_source_id": N._ds("scenes")},
                                           "template": {"type": "default"},  # the Scenes database's own template
                                           "properties": props})
            _scene_still(pid, pg.get("id"), g["clips"])
            made.append(name)
            made_ids.append(pg.get("id", ""))
            LAST_SC[(pid, g["episode"] if g["episode"] in eps else "")] = nxt
            n = len(g["clips"])
            k = sum(1 for cid in g["clips"] if cid in sent)  # its clips show on the Scene page only once sent
            rows.append(_row("out", "scene", f"SC{nxt:02d} {name}", note="Created in Notion"
                             + (f" · {eps[g['episode']]}" if g["episode"] in eps else "")
                             + f" · {n} clip{'s' if n != 1 else ''}, " + (f"{k} sent" if k else "none sent yet")))
    except N.NotionError as err:
        add_log(pid, rows)
        if made:
            _refresh_plan(pid)
        return {"error": f"Made {len(made)} of {len(names)} scenes, then Notion said: {err.friendly}", "made": made}
    add_log(pid, rows)
    _remember_made(pid, made_ids)
    _refresh_plan(pid)
    return {"ok": True, "made": made, "link": (L.project(pid) or {}).get("notion")}


def _scene_still(pid, page_id, cids):
    """The new scene's Still (what Notion's galleries show): its first clip in timeline order, as Send does."""
    import export
    if not page_id or not cids:
        return
    p = L.project(pid) or {}
    cat = L.load_cat(pid)
    clips = [cat["clips"][c] for c in cids if c in cat["clips"] and cat["clips"][c].get("thumbs")]
    if not clips:
        return
    c = export.timeline_order(p, clips)[0]
    path = os.path.join(L.pdir(pid), c["thumbs"][len(c["thumbs"]) // 2]["src"])
    if not os.path.exists(path):
        return
    try:
        fid = N.upload_file(path)
        N._http("PATCH", f"pages/{page_id}", {"properties": {"Still": {"files": [
            {"type": "file_upload", "file_upload": {"id": fid}, "name": os.path.basename(path)}]}}})
    except N.NotionError:
        pass  # a missing picture never stops the scene being made


def _remember_made(pid, ids):
    ids = [i for i in ids if i]
    if not ids:
        return
    with L.LOCK:
        lib = L.load_lib()
        pr = next(x for x in lib["projects"] if x["id"] == pid)
        if pr.get("notion"):
            m = pr["notion"].setdefault("sync", {}).setdefault("made_scenes", [])
            m.extend(i for i in ids if i not in m)
            L.save_lib(lib)


_FILLED = {}


def fill_scene_episodes(pid):
    """A scene First Assist created without an episode (its clips had none, or different ones) gets its clips'
    episode once they all share one. Only scenes First Assist made, and only while they have no episode. Rejected
    clips don't count (they never go to Notion), unless none of the scene's clips is approved."""
    import export
    if time.time() - _FILLED.get(pid, 0) < 30:
        return
    _FILLED[pid] = time.time()
    p = L.project(pid) or {}
    link = p.get("notion") or {}
    made = {i.replace("-", "") for i in (link.get("sync") or {}).get("made_scenes") or []}
    out = (link.get("sync") or {}).get("scene_out") or {}
    todo = [x for x in link.get("scenes") or [] if x["id"].replace("-", "") in made and not x.get("episodes")
            and x["id"] not in out]
    if not todo:
        return
    eps = {e["id"] for e in link.get("episodes") or []}
    cat = L.load_cat(pid)
    clips = list(cat["clips"].values())
    ctx = export.context(p, clips, L.load_lib().get("people"), L.load_lib().get("settings"))
    seen, picked = {}, {}  # every clip's episode, and the approved clips' (only they go to Notion)
    for c in clips:
        e = export.effective(c, ctx)
        x = export.find_scene(p, e.get("scene"))
        if x:
            seen.setdefault(x["id"], set()).add(e.get("episode") or "")
            if c["review"].get("status") in L.SELECTED:
                picked.setdefault(x["id"], set()).add(e.get("episode") or "")
    for x in todo:
        got = picked.get(x["id"]) or seen.get(x["id"]) or set()
        if len(got) == 1 and next(iter(got)) in eps:
            edit_scene(pid, x["id"], {"episodes": [next(iter(got))]})


def _refresh_plan(pid):
    p = L.project(pid) or {}
    link = p.get("notion") or {}
    new = N.pull(link["production"])
    for sid, ent in ((link.get("sync") or {}).get("scene_out") or {}).items():
        for x in new.get("scenes") or []:
            if x["id"] == sid:
                x.update(ent.get("fields") or {})
    L.set_notion(pid, new)


# ---------- stage 5: People -> Characters ----------
PEOPLE_RETRY = {}      # person id -> retry after (a Character Notion refused)


def _chars_with_links():
    """Characters by name, with each linked person's own Character (by ID) taking precedence."""
    chars = N._Characters()
    for x in L.load_lib().get("people") or []:
        if x.get("notion_char") and x.get("name"):
            chars.by_name[x["name"].strip().lower()] = x["notion_char"]
    return chars


def people_due(pid):
    """("create", person) for people of this linked project without a Character (on its clips, or added while it was
    open); ("rename", person) for linked people renamed in First Assist since the last sync."""
    p = L.project(pid) or {}
    if not p.get("notion"):
        return []
    lib = L.load_lib()
    cat = L.load_cat(pid)
    on_clips = set()
    for c in cat["clips"].values():
        on_clips |= set(c["review"].get("people") or [])
    out, t = [], time.time()
    for x in lib.get("people") or []:
        if not x.get("name") or PEOPLE_RETRY.get(x["id"], 0) > t:
            continue
        if x.get("notion_char"):
            if "notion_name" in x and x["name"] != x["notion_name"]:
                out.append(("rename", x))
        elif x["id"] in on_clips or x.get("added_in") == pid:
            out.append(("create", x))
    return out


def write_people(pid):
    """A person added in First Assist becomes a Character (name only) linked to this project's Production; one with
    the same name already in Notion is linked instead (and gets this Production added). Renames follow by ID.
    Deleting stays local: nothing is ever deleted in Notion. Face data never goes to Notion."""
    due = people_due(pid)
    if not due:
        return []
    link = (L.project(pid) or {}).get("notion") or {}
    prod = link["production"]
    rows, done = [], {}
    chars = None
    for act, x in due:
        try:
            if act == "rename":
                N._http("PATCH", f"pages/{x['notion_char']}",
                        {"properties": {N.P_CHAR["name"]: {"title": [{"text": {"content": x["name"][:200]}}]}}})
                rows.append(_row("out", "person", x["name"], "Name", x["notion_name"], x["name"], "Character renamed"))
                done[x["id"]] = {"notion_name": x["name"]}
                continue
            chars = chars or N._Characters()
            cid = chars.by_name.get(x["name"].strip().lower())
            if cid:  # already a Character (another production, perhaps): link it, and add this Production
                pg = N._http("GET", f"pages/{cid}")
                prods = N._val((pg.get("properties") or {}).get(N.P_CHAR["productions"])) or []
                if not any(i.replace("-", "") == prod.replace("-", "") for i in prods):
                    N._http("PATCH", f"pages/{cid}", {"properties": {N.P_CHAR["productions"]: {
                        "relation": [{"id": i} for i in prods] + [{"id": prod}]}}})
                rows.append(_row("out", "person", x["name"], note="Linked to its Character in Notion"))
            else:
                pg = N._http("POST", "pages", {"parent": {"type": "data_source_id", "data_source_id": N._ds("characters")},
                                               "properties": {N.P_CHAR["name"]: {"title": [{"text": {"content": x["name"][:200]}}]},
                                                              N.P_CHAR["productions"]: {"relation": [{"id": prod}]}}})
                cid = pg["id"]
                chars.by_name[x["name"].strip().lower()] = cid
                rows.append(_row("out", "person", x["name"], note="Character added in Notion"))
            done[x["id"]] = {"notion_char": cid, "notion_name": x["name"]}
        except N.NotionError as err:
            if err.code == "network":
                break
            first = x["id"] not in PEOPLE_RETRY
            PEOPLE_RETRY[x["id"]] = time.time() + 10 * RETRY
            if first:  # logged once; tried again every 10 minutes
                rows.append(_row("out", "person", x["name"], note=f"Couldn't write the Character: {err.friendly}"))
    if done:
        with L.LOCK:
            lib = L.load_lib()
            for x in lib["people"]:
                if x["id"] in done:
                    x.update(done[x["id"]])
                    x.pop("added_in", None)
            L.save_lib(lib)
    add_log(pid, rows)
    return rows
