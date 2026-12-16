"""Move rejected clips to _Delete (v1.20), and put them back.

First Assist never deletes footage. Rejected clips (and their camera sidecar files) are renamed into a _Delete
folder on the same drive, keeping their folder path, and taken out of the project (marked removed, never erased).
Shane checks _Delete in Finder and deletes it himself. Until then Put back returns every file that's still there.

Where _Delete goes: the project's folder for projects made from a template (folders.kind == "list") or Managed
Media (project["root"]); otherwise the footage folder (project["sources"] entry) the clip is in. Either way it's
inside a folder the clip is already in, so the move is a rename on the same drive: instant, nothing copied.
"""
import datetime as DT
import json
import os
import re

import library as L

DELETE = "_Delete"
SIDECAR_EXT = {".xml", ".thm", ".srt", ".lrf", ".lrv", ".sidecar"}
README = "_Delete - read me.txt"


def _inside(path, folder):
    return L._inside(path, folder)


def _base(p, path):
    """The folder _Delete goes in for a file at path, or None if it's in none of the project's folders."""
    fl = p.get("folders") or {}
    roots = [fl.get("root")] if fl.get("kind") == "list" else []
    if p.get("mode") == "shoot" and p.get("root"):
        roots.append(p["root"])
    for r in roots:
        if r and _inside(path, r):
            return r.rstrip("/")
    best = ""
    for s in p.get("sources") or []:
        s = s.rstrip("/")
        if _inside(path, s) and len(s) > len(best):
            best = s
    return best or None


def _sidecars(path):
    """Sony's C0001M01.XML, a GoPro .THM/.LRV and the like, beside the clip."""
    d, n = os.path.split(path)
    stem = os.path.splitext(n)[0].upper()
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for f in names:
        s, e = os.path.splitext(f)
        if f == n or e.lower() not in SIDECAR_EXT or f.startswith("."):
            continue
        s = s.upper()
        if s == stem or (s.startswith(stem) and re.fullmatch(r"M\d\d|_\w+", s[len(stem):])):
            out.append(os.path.join(d, f))
    return sorted(out)


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def plan(pid):
    """Which rejected clips would move, where to, and which stay (with why). Touches nothing."""
    p = L.project(pid)
    if not p:
        raise ValueError("No such project.")
    cat = L.load_cat(pid)
    moves, left = [], []
    for c in sorted(cat["clips"].values(), key=lambda c: L.clip_path(c)):
        if (c.get("review") or {}).get("status") != "rejected":
            continue
        src = L.clip_path(c)
        name = os.path.basename(src)
        if c.get("sent") or c.get("notion"):
            left.append({"id": c["id"], "file": name, "why": "it was sent to Resolve or Notion before it was rejected"})
            continue
        if not os.path.isfile(src):
            left.append({"id": c["id"], "file": name, "why": "the file isn't there (drive not connected?)"})
            continue
        base = _base(p, src)
        if not base:
            left.append({"id": c["id"], "file": name, "why": "it isn't inside any of this project's folders"})
            continue
        rel = os.path.relpath(src, base)
        if rel.split(os.sep)[0] == DELETE:
            continue
        dst = os.path.join(base, DELETE, rel)
        files = [src] + _sidecars(src)
        pairs = [(f, os.path.join(base, DELETE, os.path.relpath(f, base))) for f in files]
        if any(os.path.exists(b) for _, b in pairs):
            left.append({"id": c["id"], "file": name, "why": f"{DELETE} already has a file called {name} there"})
            continue
        moves.append({"id": c["id"], "file": name, "base": base, "rel": rel, "dst": dst,
                      "files": [{"src": a, "dst": b, "size": _size(a)} for a, b in pairs],
                      "size": sum(_size(a) for a in files), "rating": (c.get("review") or {}).get("rating", 0)})
    bases = sorted({m["base"] for m in moves})
    return {"moves": moves, "left": left, "count": len(moves), "bytes": sum(m["size"] for m in moves),
            "bases": bases, "where": [os.path.join(b, DELETE) for b in bases]}


def _rec_dir(pid):
    return os.path.join(L.pdir(pid), "deleted")


def move(pid, ids=None):
    """Move the planned clips (only these ids, if given) into _Delete. Returns counts and any problems."""
    pl = plan(pid)
    todo = [m for m in pl["moves"] if ids is None or m["id"] in ids]
    now = DT.datetime.now()
    rec = {"time": now.isoformat(timespec="seconds"), "clips": [], "put_back": False}
    done, problems = [], []
    for m in todo:
        moved = []
        try:
            for f in m["files"]:
                if os.path.exists(f["dst"]):
                    raise FileExistsError(f"{os.path.basename(f['dst'])} is already in {DELETE}")
                os.makedirs(os.path.dirname(f["dst"]), exist_ok=True)
                os.rename(f["src"], f["dst"])
                moved.append(f)
        except OSError as e:
            for f in reversed(moved):  # half a clip never stays in _Delete: put its files straight back
                try:
                    os.rename(f["dst"], f["src"])
                except OSError:
                    pass
            problems.append(f"{m['file']}: {getattr(e, 'strerror', None) or e}")
            continue
        done.append(m["id"])
        rec["clips"].append({"id": m["id"], "file": m["file"], "size": m["size"], "base": m["base"], "files": m["files"]})
    if done:
        L.remove_clips(pid, done)
        d = _rec_dir(pid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, rec["time"].replace(":", "-") + ".json"), "w") as f:
            json.dump(rec, f, indent=1)
        for base in sorted({c["base"] for c in rec["clips"]}):
            _readme(base, [c for c in rec["clips"] if c["base"] == base], now)
    return {"ok": True, "moved": len(done), "bytes": sum(c["size"] for c in rec["clips"]), "problems": problems,
            "where": sorted({os.path.join(c["base"], DELETE) for c in rec["clips"]})}


def _readme(base, clips, when):
    """A note in _Delete listing each file and where it came from (added to on each clean-up)."""
    path = os.path.join(base, DELETE, README)
    new = not os.path.exists(path)
    try:
        with open(path, "a") as f:
            if new:
                f.write("First Assist moved these rejected clips here. Nothing has been deleted.\n"
                        "Delete this folder in Finder when you're sure, or use Put back in First Assist "
                        "(Library > Source) to return them.\n")
            f.write(f"\n{when.strftime('%d %b %Y, %I:%M %p')}\n")
            for c in clips:
                for x in c["files"]:
                    f.write(f"  {os.path.relpath(x['src'], base)}\n")
    except OSError:
        pass


def _records(pid):
    d = _rec_dir(pid)
    out = []
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if n.endswith(".json"):
            try:
                with open(os.path.join(d, n)) as f:
                    out.append((os.path.join(d, n), json.load(f)))
            except (OSError, ValueError):
                continue
    return out


def status(pid):
    """What's still sitting in _Delete from this project's clean-ups (files deleted in Finder drop out)."""
    clips, size, last, where = 0, 0, "", set()
    for _, r in _records(pid):
        for c in r["clips"]:
            if c.get("back"):
                continue
            here = [x for x in c["files"] if os.path.exists(x["dst"])]
            if os.path.exists(c["files"][0]["dst"]):  # the clip itself is still there
                clips += 1
                size += sum(_size(x["dst"]) for x in here)
                last = max(last, r["time"])
                where.add(os.path.join(c["base"], DELETE))
    return {"clips": clips, "bytes": size, "last": last, "where": sorted(where)}


def put_back(pid):
    """Return every file still in _Delete to where it was, and bring its clip back into the project."""
    back, left, ids = 0, [], []
    for path, r in _records(pid):
        for c in r["clips"]:
            if c.get("back"):
                continue
            main = c["files"][0]
            if not os.path.exists(main["dst"]):
                continue  # deleted in Finder: nothing to put back
            if os.path.exists(main["src"]):
                left.append(f"{c['file']}: something is already in its old place")
                continue
            ok = True
            for x in c["files"]:
                if not os.path.exists(x["dst"]) or os.path.exists(x["src"]):
                    continue
                try:
                    os.makedirs(os.path.dirname(x["src"]), exist_ok=True)
                    os.rename(x["dst"], x["src"])
                except OSError as e:
                    ok = ok and x is not main
                    left.append(f"{os.path.basename(x['dst'])}: {e.strerror}")
            if ok:
                c["back"] = True
                back += 1
                ids.append(c["id"])
                _tidy(os.path.dirname(main["dst"]), os.path.join(c["base"], DELETE))
        r["put_back"] = all(c.get("back") or not os.path.exists(c["files"][0]["dst"]) for c in r["clips"])
        with open(path, "w") as f:
            json.dump(r, f, indent=1)
    if ids:
        L.restore_clips(pid, ids)
    return {"ok": True, "back": back, "left": left}


def _tidy(d, top):
    """Remove folders First Assist made in _Delete once they're empty (only Finder's own files inside)."""
    while _inside(d, top):
        try:
            names = [n for n in os.listdir(d) if n not in (".DS_Store", README)]
            if names:
                return
            for n in os.listdir(d):
                os.remove(os.path.join(d, n))
            os.rmdir(d)
        except OSError:
            return
        if d == top:
            return
        d = os.path.dirname(d)
