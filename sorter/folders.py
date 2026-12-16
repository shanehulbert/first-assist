"""Library › Source › Folders (v1.20): a template project's folders after Create.

What it can do, and the rules it keeps:
- Add a day / scene / event / episode, and turn an add-on on: only ever makes new folders, from the project's template.
- Rename and Remove: only folders First Assist made (folders["made"]) and only while they hold no files.
- Folders added in Finder inside a content folder show as new (Add as footage folder / Ignore); folders it knows
  about that have gone show as missing (Find it… / Forget). Nothing on the drive is moved or renamed for either.
- Turning an add-on off, Forget and Ignore change only what First Assist remembers, never the drive.
"""
import copy
import os
import re

import library as L
import templates as T

JUNK = {".DS_Store", "Icon\r", ".localized"}  # Finder's own files: a folder holding only these counts as empty
MAX_ROWS = 2000


def _map(pid):
    p = L.project(pid)
    if not p or not p.get("folders"):
        raise ValueError("This project wasn't made from a folder template.")
    return p, copy.deepcopy(p["folders"])


def _tpl(m):
    tpl = L.legacy_template(m)
    if not tpl:
        raise ValueError("This project's folder template can't be found.")
    return tpl


def _made(m):
    if "made" not in m:  # made before v1.20's folder map recorded it: everything the template would make
        m["made"] = [r["abs"] for r in _rows(_tpl(m), m)]
    return m["made"]


def _under(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _ep_index(m, ep_name):
    names = [e["name"] for e in m.get("episodes", [])]
    return names.index(ep_name) if ep_name in names else 0


def _opts(m, extra_units=None, extra_eps=None, addons=None):
    """The template options that rebuild this project's tree as it is now (its own folder names)."""
    o = dict(m.get("opts") or {})
    o.update(source=m.get("source", o.get("source", "")), managed=bool(m.get("managed")), multi=bool(m.get("multi")),
             name=os.path.basename(m["root"]))
    o["addons"] = {a: True for a in (addons if addons is not None else m.get("addons", []))}
    eps = [e["name"] for e in m.get("episodes", [])] + list(extra_eps or [])
    if eps:
        o["episodes"] = [{"name": n} for n in eps]
        if _tpl(m).get("type") == "edu":
            o["multi"] = True
    names = {}
    byyear = m.get("unit") == "event"  # Family: year folders are worked out from the event dates, so one list
    for u in m.get("units", []):
        names.setdefault("0" if byyear else str(_ep_index(m, u.get("episode", ""))), []).append(u["name"])
    for ep, nm in (extra_units or []):
        names.setdefault(str(ep), []).append(nm)
    o["unit_names"] = names
    return o


def _rows(tpl, m, **kw):
    o = _opts(m, **kw)
    root = m["root"]
    out = []
    for r in T.build(tpl, o):
        r["abs"] = os.path.join(root, *r["path"][1:])
        out.append(r)
    return out


def _make(rows, m, want):
    """Make each wanted folder that isn't there yet, parents first. Never touches a folder that exists."""
    made = []
    for r in rows:
        a = r["abs"]
        if not want(r) or os.path.isdir(a):
            continue
        if not os.path.isdir(os.path.dirname(a)):
            continue  # its parent was removed or renamed: leave it out
        if os.path.exists(a):
            raise ValueError(f"There's already a file called “{os.path.basename(a)}” there.")
        os.mkdir(a)
        made.append(r)
    _made(m).extend(r["abs"] for r in made)
    return made


def _add_rows_to_map(m, rows):
    """New episode / unit rows → the folder map (the rest of the map is left exactly as it was)."""
    eps = {e["path"] for e in m["episodes"]}
    units = {u["path"] for u in m["units"]}
    for r in rows:
        if r.get("role") == "episode" and r["abs"] not in eps:
            m["episodes"].append({"name": r["path"][-1], "path": r["abs"]})
        elif r.get("role") == "content_unit" and r["abs"] not in units:
            m["units"].append({"name": r["path"][-1], "path": r["abs"], "episode": r.get("episode", ""), "rushes": "", "selects": ""})
    for r in rows:
        if r.get("role") in ("rushes", "selects"):
            u = next((x for x in m["units"] if x["path"] == os.path.dirname(r["abs"])), None)
            if u and not u.get(r["role"]):
                u[r["role"]] = r["abs"]


def _save(pid, m, add_sources=(), drop_sources=(), rename=None):
    with L.LOCK:
        lib = L.load_lib()
        pr = next(x for x in lib["projects"] if x["id"] == pid)
        if rename:
            old, new = rename
            fix = lambda s: new + s[len(old):] if _under(s, old) else s
            pr["sources"] = [fix(s) for s in pr["sources"]]
            pr["folder_episodes"] = {fix(k): v for k, v in (pr.get("folder_episodes") or {}).items()}
            if pr.get("resolve_dir"):
                pr["resolve_dir"] = fix(pr["resolve_dir"])
        for s in drop_sources:
            pr["sources"] = [x for x in pr["sources"] if not _under(x, s)]
            pr["folder_episodes"] = {k: v for k, v in (pr.get("folder_episodes") or {}).items() if not _under(k, s)}
        for s in add_sources:
            if s and not any(_under(s, x) for x in pr["sources"]):
                pr["sources"].append(s)
        pr["folders"] = m
        L.save_lib(lib)
        return pr


def _fix_paths(m, old, new):
    """Every path in the folder map under `old` now starts with `new`."""
    fix = lambda s: new + s[len(old):] if isinstance(s, str) and _under(s, old) else s
    m["root"] = fix(m["root"])
    m["roles"] = {k: fix(v) for k, v in m.get("roles", {}).items()}
    for e in m.get("episodes", []):
        was = e["path"]
        e["path"] = fix(was)
        if was == old:
            for u in m["units"]:
                if u.get("episode") == e["name"]:
                    u["episode"] = os.path.basename(new)
            e["name"] = os.path.basename(new)
    for u in m.get("units", []):
        for k in ("path", "rushes", "selects"):
            u[k] = fix(u.get(k, ""))
        if u["path"] == new:
            u["name"] = os.path.basename(new)
    m["made"] = [fix(x) for x in _made(m)]
    m["ignored"] = [fix(x) for x in m.get("ignored", [])]


def _footage(m, u):
    return (u.get("rushes") or u["path"]) if m.get("managed") else u["path"]


# ---------- reading the folder tree ----------
def tree(pid):
    """The project folder as it is on the drive, with what First Assist knows about each folder."""
    p, m = _map(pid)
    if m.get("kind") == "list":
        return tree_list(pid)
    root = m["root"]
    if not os.path.isdir(root):
        return {"offline": True, "root": root, "why": f"Can't find {root}. If it's on a drive, check the drive is connected."}
    made = set(_made(m))
    units = {u["path"]: u for u in m["units"]}
    eps = {e["path"] for e in m["episodes"]}
    ignored = set(m.get("ignored", []))
    sources = set(p["sources"])
    unit_parents = {os.path.dirname(u) for u in units} | eps
    if not m.get("episodes") and m["roles"].get("content"):
        unit_parents.add(m["roles"]["content"])
    roles = {v: k for k, v in m["roles"].items()}
    clips = {}
    for c in L.load_cat(pid)["clips"].values():
        d = c.get("src_dir", "")
        clips[d] = clips.get(d, 0) + 1
    rows, files, size = [], {}, 0
    for d, subs, fs in os.walk(root, topdown=True):
        subs[:] = sorted(x for x in subs if not x.startswith(".") and x != "_Delete")
        files[d] = len([f for f in fs if f not in JUNK and not f.startswith("._")])
        rows.append(d)
        if len(rows) >= MAX_ROWS:
            subs[:] = []
    total = {}
    for d in sorted(rows, key=len, reverse=True):  # files in each folder and everything inside it
        total[d] = total.get(d, 0) + files.get(d, 0)
        par = os.path.dirname(d)
        if d != root and par in files:
            total[par] = total.get(par, 0) + total[d]
    out = []
    for d in rows:
        rel = os.path.relpath(d, root)
        depth = 0 if d == root else rel.count("/") + 1
        n_clips = sum(v for k, v in clips.items() if _under(k, d))
        kind = ""
        if d not in made and d not in units and d not in ignored and d not in sources and os.path.dirname(d) in unit_parents \
                and d not in eps:
            kind = "new"
        out.append({"path": d, "name": os.path.basename(d), "depth": depth, "files": total.get(d, 0), "clips": n_clips,
                    "made": d in made, "footage": d in sources, "unit": d in units, "episode": d in eps,
                    "role": roles.get(d, ""), "kind": kind,
                    "empty": total.get(d, 0) == 0 and n_clips == 0})
    missing = []
    for u in m["units"]:
        if not os.path.isdir(u["path"]):
            missing.append({"path": u["path"], "name": u["name"], "what": "unit"})
    for s in p["sources"]:
        if not os.path.isdir(s) and not any(x["path"] == s or _under(s, x["path"]) for x in missing):
            missing.append({"path": s, "name": os.path.basename(s), "what": "footage"})
    for x in missing:  # place each missing folder in the tree under its parent
        x.update(kind="miss", depth=os.path.relpath(x["path"], root).count("/") + 1 if _under(x["path"], root) else 1,
                 clips=sum(v for k, v in clips.items() if _under(k, x["path"])))
    tpl = L.legacy_template(m)
    o = T.options(tpl, _opts(m))
    addons = [{**a, "on": T.addon_on(tpl, o, a["id"]), "forced": T.addon_forced(tpl, o, a["id"])} for a in tpl.get("addons", [])]
    return {"root": root, "rows": out, "missing": missing, "template": tpl.get("name", ""), "type": tpl.get("type", ""),
            "source": (tpl.get("sources") or {}).get(m.get("source"), {}).get("label", ""), "unit": m.get("unit"),
            "episodes": [e["name"] for e in m["episodes"]], "next": _next_names(tpl, m), "addons": addons,
            "new": sum(1 for r in out if r["kind"] == "new"), "managed": bool(m.get("managed")),
            "can_add_episode": _can_add_episode(tpl, m)}


def _can_add_episode(tpl, m):
    return bool(m.get("episodes")) and tpl.get("type") in ("studio", "edu")


def _next_names(tpl, m):
    """What + Add would make next, per episode: {"0": "Day04", ...}, plus "episode": "EP03"."""
    out = {}
    kind = m.get("unit")
    eps = m.get("episodes") or [{"name": ""}]
    for i, e in enumerate(eps):
        names = [u["name"] for u in m["units"] if (u.get("episode", "") == e["name"])]
        if kind == "day":
            n = max([int(x.group(1)) for x in (re.match(r"Day(\d+)", s) for s in names) if x] or [0]) + 1
            out[str(i)] = T.day_name(n)
        elif kind == "scene":
            n = max([int(x.group(1)) for x in (re.match(r"SC(\d+)", s) for s in names) if x] or [0]) + 1
            out[str(i)] = T.scene_name(n)
    if _can_add_episode(tpl, m):
        n = max([int(x.group(1)) for x in (re.match(r"EP(\d+)", e["name"]) for e in m["episodes"]) if x] or [0]) + 1
        out["episode"] = T.episode_name(n)
    return out


# ---------- changing them ----------
def action(pid, d):
    op = d.get("op")
    p, m = _map(pid)
    if m.get("kind") == "list":
        r = action_list(pid, d)
        if r is not None:
            return r
        p, m = _map(pid)
    if not os.path.isdir(m["root"]):
        raise ValueError(f"Can't find {m['root']}. If it's on a drive, check the drive is connected.")
    tpl = _tpl(m) if m.get("kind") != "list" else m["tpl"]
    if op == "add_unit":
        return _add_unit(pid, p, m, tpl, d)
    if op == "add_episode":
        return _add_episode(pid, m, tpl, d)
    if op == "addon":
        return _addon(pid, m, tpl, d.get("id"), bool(d.get("on")))
    if op == "rename":
        return _rename(pid, p, m, d.get("path", ""), d.get("name", ""))
    if op == "remove":
        return _remove(pid, p, m, d.get("path", ""))
    if op == "add_footage":
        return _add_footage(pid, m, tpl, d.get("path", ""))
    if op == "ignore":
        m.setdefault("ignored", []).append(d.get("path", ""))
        return {"project": _save(pid, m)}
    if op == "forget":
        return _forget(pid, m, d.get("path", ""))
    if op == "find":
        return _find(pid, p, m, d.get("path", ""), d.get("new", ""))
    raise ValueError("Unknown folder action.")


def _ok_name(name):
    nm = T.clean(name)
    if not nm:
        raise ValueError("Type a folder name.")
    return nm


def _add_unit(pid, p, m, tpl, d):
    kind = m.get("unit")
    ep = int(d.get("episode") or 0)
    if kind == "day":
        nm = _next_names(tpl, m).get(str(ep))
    elif kind == "scene":
        nxt = _next_names(tpl, m).get(str(ep))
        nm = T.scene_name(int(nxt[2:]), (d.get("name") or "").strip()) if (d.get("name") or "").strip() else nxt
    elif kind == "event":
        dt = d.get("date") or ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dt):
            raise ValueError("Choose the event's date.")
        nm = T.event_name(dt, d.get("title", ""))
    else:
        raise ValueError("This project type has no days, scenes or events to add.")
    nm = _ok_name(nm)
    rows = _rows(tpl, m, extra_units=[(ep, nm)])
    target = next((r for r in rows if r.get("role") == "content_unit" and r["path"][-1] == nm
                   and (kind == "event" or not m["episodes"] or r.get("episode") == m["episodes"][ep]["name"])), None)
    if not target:
        raise ValueError("Couldn't work out where that folder goes.")
    if os.path.exists(target["abs"]):
        raise ValueError(f"There's already a folder called “{nm}” there. Nothing was changed.")
    tgt = target["abs"]
    made = _make(rows, m, lambda r: _under(r["abs"], tgt) or _under(tgt, r["abs"]))
    _add_rows_to_map(m, made)
    u = next(x for x in m["units"] if x["path"] == tgt)
    pr = _save(pid, m, add_sources=[_footage(m, u)])
    L.start_ingest(pid)
    return {"project": pr, "made": [r["abs"] for r in made]}


def _add_episode(pid, m, tpl, d):
    if not _can_add_episode(tpl, m):
        raise ValueError("This project has no episode folders.")
    nm = _ok_name(T.episode_name(int(_next_names(tpl, m)["episode"][2:]), (d.get("title") or "").strip()))
    first = {"day": T.day_name(1), "scene": T.scene_name(1)}.get(m.get("unit"))
    i = len(m["episodes"])
    rows = _rows(tpl, m, extra_eps=[nm], extra_units=[(i, first)] if first else None)
    target = next((r for r in rows if r.get("role") == "episode" and r["path"][-1] == nm), None)
    if not target:
        raise ValueError("Couldn't work out where that folder goes.")
    if os.path.exists(target["abs"]):
        raise ValueError(f"There's already a folder called “{nm}” there. Nothing was changed.")
    tgt = target["abs"]
    made = _make(rows, m, lambda r: _under(r["abs"], tgt))
    _add_rows_to_map(m, made)
    new_units = [u for u in m["units"] if _under(u["path"], tgt)]
    pr = _save(pid, m, add_sources=[_footage(m, u) for u in new_units])
    L.start_ingest(pid)
    return {"project": pr, "made": [r["abs"] for r in made]}


def _addon(pid, m, tpl, aid, on):
    a = next((x for x in tpl.get("addons", []) if x["id"] == aid), None)
    if not a:
        raise ValueError("Unknown add-on.")
    have = set(m.get("addons", []))
    if not on:  # only First Assist forgets it: its folders stay on the drive
        have.discard(aid)
        m["addons"] = sorted(have)
        return {"project": _save(pid, m), "made": []}
    have.add(aid)
    rows = _rows(tpl, m, addons=sorted(have))
    made = _make(rows, m, lambda r: r.get("addon") == aid)
    m["addons"] = sorted(have)
    _add_rows_to_map(m, made)
    return {"project": _save(pid, m), "made": [r["abs"] for r in made]}


def _check_editable(m, path, what):
    if not path or path == m["root"]:
        raise ValueError(f"The project folder itself can't be {what} here.")
    if path not in set(_made(m)):
        raise ValueError(f"Only folders First Assist made can be {what} here. Use Finder for this one.")
    if not os.path.isdir(path):
        raise ValueError("That folder isn't there any more.")
    for d, subs, fs in os.walk(path):
        if any(f not in JUNK and not f.startswith("._") for f in fs):
            raise ValueError(f"“{os.path.basename(path)}” has files in it, so it can't be {what} here. "
                             "Folders with footage or files stay exactly where they are.")
    if path in (m["roles"].get("resolve_import"), m["roles"].get("content")):
        raise ValueError(f"First Assist uses “{os.path.basename(path)}”, so it can't be {what}.")


def _rename(pid, p, m, path, name):
    _check_editable(m, path, "renamed")
    nm = _ok_name(name)
    new = os.path.join(os.path.dirname(path), nm)
    if new == path:
        return {"project": p}
    if os.path.exists(new):
        raise ValueError(f"There's already a folder called “{nm}” there. Nothing was changed.")
    os.rename(path, new)
    _fix_paths(m, path, new)
    return {"project": _save(pid, m, rename=(path, new))}


def _remove(pid, p, m, path):
    _check_editable(m, path, "removed")
    for d, subs, fs in os.walk(path, topdown=False):  # empty: only Finder's own files and empty folders inside
        for f in fs:
            os.remove(os.path.join(d, f))
        os.rmdir(d)
    m["units"] = [u for u in m["units"] if not _under(u["path"], path)]
    m["episodes"] = [e for e in m["episodes"] if not _under(e["path"], path)]
    m["made"] = [x for x in _made(m) if not _under(x, path)]
    for u in m["units"]:
        for k in ("rushes", "selects"):
            if u.get(k) and _under(u[k], path):
                u[k] = ""
    return {"project": _save(pid, m, drop_sources=[path])}


def _add_footage(pid, m, tpl, path):
    if not path or not os.path.isdir(path) or not _under(path, m["root"]):
        raise ValueError("That folder isn't there any more.")
    ep = next((e["name"] for e in m["episodes"] if e["path"] == os.path.dirname(path)), "")
    u = {"name": os.path.basename(path), "path": path, "episode": ep, "rushes": "", "selects": ""}
    if m.get("managed"):  # footage stays where it is; selects go to a new 01 Selects beside it
        names = {r["role"]: r["name"] for r in L._role_names(tpl.get("tree", []))}
        u["rushes"] = path
        u["selects"] = os.path.join(path, names.get("selects", "01 Selects"))
        if not os.path.isdir(u["selects"]):
            os.mkdir(u["selects"])
            _made(m).append(u["selects"])
    m["units"].append(u)
    pr = _save(pid, m, add_sources=[path])
    L.start_ingest(pid)
    return {"project": pr}


def _forget(pid, m, path):
    m["units"] = [u for u in m["units"] if not _under(u["path"], path)]
    m.setdefault("ignored", []).append(path)
    return {"project": _save(pid, m, drop_sources=[path])}


def _find(pid, p, m, path, new):
    """A missing folder was moved or renamed in Finder: point First Assist (and its clips) at where it is now."""
    if not new or not os.path.isdir(new):
        raise ValueError("Choose the folder where it is now.")
    if os.path.isdir(path):
        raise ValueError("That folder is still there.")
    _fix_paths(m, path, new)
    pr = _save(pid, m, rename=(path, new))
    with L.LOCK:  # clips inside it: same files, new place (nothing on the drive changes)
        cat = L.load_cat(pid, removed=True)
        for c in cat["clips"].values():
            if c.get("src_dir") and _under(c["src_dir"], path):
                c["src_dir"] = new + c["src_dir"][len(path):]
            if c.get("moved_to") and _under(c["moved_to"], path):
                c["moved_to"] = new + c["moved_to"][len(path):]
        L.save_cat(pid, cat)
    L.start_ingest(pid)
    return {"project": pr}


# ---------- projects made from a folder list (v1.20, Shane's Everything list) ----------
def _list_answers(m, episodes=None):
    a = dict(m.get("answers") or {})
    a["episodes"] = episodes if episodes is not None else [{"name": e["name"], "notion": e.get("notion", "")} for e in m["episodes"]]
    if not a["episodes"] and not m["tpl"].get("light"):
        a["episodes"] = [{"name": "EP01"}]
    return a


def _list_rows(m, st, episodes=None):
    import folderlists as FL
    rows = FL.build(m["tpl"], _list_answers(m, episodes), os.path.basename(m["root"]), st)
    base = os.path.dirname(m["root"])
    for r in rows:
        r["abs"] = os.path.join(base, *r["path"])
    return rows


def tree_list(pid):
    """Every folder of the project's list (made or not), as it is on the drive, plus folders added in Finder."""
    p, m = _map(pid)
    root, tpl = m["root"], m["tpl"]
    if not os.path.isdir(root):
        return {"offline": True, "kind": "list", "root": root, "why": f"Can't find {root}. If it's on a drive, check the drive is connected."}
    st = m.get("state") or {}
    every = {c: True for c, v in st.items() if v != "hide"}
    rows = _list_rows(m, every)
    made, sources, ignored = set(_made(m)), set(p["sources"]), set(m.get("ignored", []))
    clips = {}
    for c in L.load_cat(pid)["clips"].values():
        clips[c.get("src_dir", "")] = clips.get(c.get("src_dir", ""), 0) + 1
    known = {r["abs"] for r in rows}
    media = {m["roles"].get("content", "")} | {e["path"] for e in m["episodes"]}
    out, files = [], {}
    for d, subs, fs in os.walk(root):
        subs[:] = sorted(x for x in subs if not x.startswith(".") and x != "_Delete")
        files[d] = len([f for f in fs if f not in JUNK and not f.startswith("._")])
        if d != root and d not in known and os.path.dirname(d) not in known:
            subs[:] = []  # inside a folder added in Finder: don't list its insides
    total = {}
    for d in sorted(files, key=len, reverse=True):
        total[d] = total.get(d, 0) + files[d]
        if d != root and os.path.dirname(d) in files:
            total[os.path.dirname(d)] = total.get(os.path.dirname(d), 0) + total[d]
    count = lambda d: sum(v for k, v in clips.items() if _under(k, d))
    by_parent = {}
    for d in files:
        if d != root and d not in known and os.path.dirname(d) in known:
            by_parent.setdefault(os.path.dirname(d), []).append(d)

    def extras(par):
        for d in sorted(by_parent.get(par, [])):
            kind = "new" if par in media and d not in ignored and d not in sources else ""
            out.append({"path": d, "name": os.path.basename(d), "depth": d.count("/") - root.count("/"), "code": "",
                        "on": True, "exists": True, "made": False, "footage": d in sources, "kind": kind,
                        "files": total.get(d, 0), "clips": count(d), "empty": total.get(d, 0) == 0, "extra": True})

    for r in rows:
        d = r["abs"]
        on = r is rows[0] or not r["code"] or st.get(r["code"]) is True
        ex = os.path.isdir(d)
        kind = "miss" if (d in made and not ex) else ("off" if not ex else "")
        out.append({"path": d, "name": r["path"][-1], "depth": len(r["path"]) - 1, "code": r["code"], "on": on, "exists": ex,
                    "made": d in made, "footage": d in sources, "kind": kind, "files": total.get(d, 0), "clips": count(d),
                    "empty": total.get(d, 0) == 0 and count(d) == 0, "role": r.get("role", ""), "ep": r.get("ep", "")})
        extras(d)
    missing = [x for x in out if x["kind"] == "miss"]
    for s in p["sources"]:
        if not os.path.isdir(s) and s not in {x["path"] for x in missing}:
            missing.append({"path": s, "name": os.path.basename(s), "kind": "miss", "depth": 1, "code": "", "footage": True,
                            "clips": count(s), "files": 0, "empty": True, "exists": False, "made": False, "on": True})
            out.append(missing[-1])
    nxt = {} if tpl.get("light") else {"episode": _next_list_ep(m)}
    # video outside the footage folders (v1.20): loose in 02_Media or an EP folder, or in a folder added in Finder
    from ingest import VIDEO_EXT
    isvid = lambda f: os.path.splitext(f)[1].lower() in VIDEO_EXT and not f.startswith(".")
    loose = []
    for d in sorted(media):
        try:
            fs = sorted(os.path.join(d, f) for f in os.listdir(d) if isvid(f) and os.path.isfile(os.path.join(d, f)))
        except OSError:
            fs = []
        if fs:  # only these files are offered to Import, never the folder (it holds the project's other folders)
            loose.append({"path": d, "name": os.path.relpath(d, root), "videos": len(fs), "loose": True, "files": fs})
    for x in out:
        if x["kind"] == "new":
            x["videos"] = sum(1 for _, _, fs in os.walk(x["path"]) for f in fs if isvid(f))
            if x["videos"]:
                loose.append({"path": x["path"], "name": os.path.relpath(x["path"], root), "videos": x["videos"], "loose": False})
    return {"kind": "list", "root": root, "rows": out, "missing": missing, "loose": loose, "template": tpl.get("name", ""),
            "source": {"ai": "AI-generated", "camera": "Camera", "both": "AI and camera"}.get((m.get("answers") or {}).get("media"), ""),
            "unit": None, "episodes": [e["name"] for e in m["episodes"]], "next": nxt, "addons": [],
            "new": sum(1 for x in out if x["kind"] == "new"), "managed": False, "light": bool(tpl.get("light"))}


def _next_list_ep(m):
    n = max([int(x.group(1)) for x in (re.match(r"EP(\d+)", e["name"]) for e in m["episodes"]) if x] or [0]) + 1
    return f"EP{n:02d}"


def _list_units(m, rows):
    """Footage folders among newly made rows → the folder map's units. Returns their paths."""
    import folderlists as FL
    have = {u["path"] for u in m["units"]}
    new = []
    for r in rows:
        if r.get("footage") and r["abs"] not in have:
            m["units"].append({"name": (r["ep"] + " " if r.get("ep") else "") + FL.short(r["path"][-1]), "path": r["abs"],
                               "episode": r.get("ep", ""), "rushes": "", "selects": ""})
            new.append(r["abs"])
    return new


def _list_make(rows, m):
    made = []
    for r in rows[1:]:
        if os.path.isdir(r["abs"]):
            continue
        if os.path.exists(r["abs"]):
            raise ValueError(f"There's already a file called “{os.path.basename(r['abs'])}” there.")
        if not os.path.isdir(os.path.dirname(r["abs"])):
            os.makedirs(os.path.dirname(r["abs"]))
        os.mkdir(r["abs"])
        made.append(r)
    _made(m).extend(r["abs"] for r in made)
    return made


def action_list(pid, d):
    import folderlists as FL
    op = d.get("op")
    p, m = _map(pid)
    if not os.path.isdir(m["root"]):
        raise ValueError(f"Can't find {m['root']}. If it's on a drive, check the drive is connected.")
    st = m.setdefault("state", {})
    if op == "add_episode":
        if m["tpl"].get("light"):
            raise ValueError("This project has no episodes.")
        name = _next_list_ep(m)
        rows = [r for r in _list_rows(m, st, episodes=[{"name": name}]) if r.get("ep") == name]
        if any(os.path.exists(r["abs"]) for r in rows if r.get("role") == "episode"):
            raise ValueError(f"There's already a {name} folder. Nothing was changed.")
        made = _list_make([None] + rows, m)
        for r in rows:
            if r.get("role") == "episode" and os.path.basename(os.path.dirname(r["abs"])) == "02_Media":
                m["episodes"].append({"name": name, "path": r["abs"]})
        new = _list_units(m, rows)
        pr = _save(pid, m, add_sources=new)
        L.start_ingest(pid)
        return {"project": pr, "made": [r["abs"] for r in made]}
    if op == "make":
        code = d.get("code") or ""
        if st.get(code) == "hide" or code not in st:
            raise ValueError("That folder isn't in this project's template.")
        st[code] = True
        c = FL.parent(code)
        while c:
            if st.get(c) is not True:
                st[c] = True
            c = FL.parent(c)
        rows = _list_rows(m, st)
        want = [r for r in rows[1:] if r["code"] == code or (code.startswith(r["code"] + ".") if r["code"] else False)]
        made = _list_make([None] + want, m)
        new = _list_units(m, want)
        pr = _save(pid, m, add_sources=new)
        if new:
            L.start_ingest(pid)
        return {"project": pr, "made": [r["abs"] for r in made]}
    if op == "rename":
        raise ValueError("Folders from your list keep their numbered names.")
    return None  # the rest work the same for every template project
