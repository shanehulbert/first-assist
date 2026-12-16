"""Import footage (v1.20): copy or move a card or a folder into a project made from a folder list.

Sorting: video → 02_Media/EPxx/05_Footage, sound → 06_Production Sound, photos → 08_Stills, each in a Day_NN
folder per shoot date. Days are shared by every episode (project["days"]: {"Day_01": "2026-12-09", …}), numbered
in date order; a later import's new dates take the next number, and a date before Day_01 becomes Day_00. A shoot
day starts at settings["day_start"] (default 4 am), so a night shoot stays one day.

Safety:
  - A card is only ever read. Even with Move, files on a card are copied.
  - Every copy is written as a hidden part file, read back and compared (size and checksum) before it is renamed
    into place. Nothing is ever overwritten: a file that already exists is skipped (same size) or given a new name.
  - Move on the same drive is a rename (nothing copied or deleted) and can be moved back. Move from another drive
    copies and checks first, then puts the original in that drive's Bin (never deleted outright).
  - A record of every import is kept in the library: library/projects/<id>/imports/<time>.json.
"""
import datetime as DT
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import threading
import time

import library as L
from ingest import VIDEO_EXT, find_tool

SOUND_EXT = {".wav", ".bwf", ".aif", ".aiff", ".mp3", ".m4a", ".flac"}
PHOTO_EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff", ".dng", ".arw", ".cr2", ".cr3", ".nef",
             ".raf", ".orf", ".rw2", ".srw"}
SIDECAR_EXT = {".xml", ".thm", ".srt", ".lrf", ".lrv", ".sidecar"}
SYSTEM = {".spotlight-v100", ".fseventsd", ".trashes", ".temporaryitems", "system volume information", "avf_info",
          "sub", "thmbnl", "general", "dcim/.thumbnails"}
CARD_MARKS = ("DCIM", "PRIVATE", "AVCHD", "M4ROOT", "CLIP", "XDROOT", "CONTENTS", "BPAV", "MP_ROOT")
TYPE_CODE = {"video": "02.EP.05", "sound": "02.EP.06", "photo": "02.EP.08"}
CLOCK_DAYS = 30  # a date this far from the rest is flagged ("Check camera clocks")
JOBS = {}  # pid -> progress of the running import


# ---------- where files can come from ----------
def is_card(path):
    """A camera or recorder card: a volume in /Volumes whose top level has a camera folder (DCIM, PRIVATE …)."""
    vol = volume_of(path)
    if not vol or vol == "/":
        return False
    try:
        top = {x.upper() for x in os.listdir(vol)}
    except OSError:
        return False
    return any(m in top for m in CARD_MARKS)


def volume_of(path):
    path = os.path.abspath(path)
    if path.startswith("/Volumes/"):
        parts = path.split("/")
        return "/".join(parts[:3])
    return "/"


def sources():
    """Connected cards, for the Copy from list. Read only."""
    out = []
    try:
        vols = sorted(os.listdir("/Volumes"))
    except OSError:
        return out
    for v in vols:
        p = os.path.join("/Volumes", v)
        if os.path.islink(p) or not os.path.isdir(p) or not is_card(p):
            continue
        try:
            du = shutil.disk_usage(p)
            size = du.total
        except OSError:
            size = 0
        out.append({"path": p, "name": v, "size": size, "card": True})
    return out


# ---------- reading the files ----------
def _skip_dir(rel):
    low = rel.lower()
    return any(part.startswith(".") for part in rel.split("/")) or any(low == s or low.endswith("/" + s) for s in SYSTEM)


def kind_of(name):
    ext = os.path.splitext(name)[1].lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in SOUND_EXT:
        return "sound"
    if ext in PHOTO_EXT:
        return "photo"
    if ext in SIDECAR_EXT:
        return "sidecar"
    return "other"


def walk(src):
    """Every file under src (or src itself), skipping hidden and card system folders."""
    if os.path.isfile(src):
        yield src
        return
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        dirs[:] = sorted(d for d in dirs if not _skip_dir(os.path.normpath(os.path.join(rel, d))))
        for f in sorted(files):
            if not f.startswith("."):
                yield os.path.join(root, f)


def _parse_time(s):
    """A recording time from metadata → local naive datetime, or None."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"(\d{4})[:\-](\d\d)[:\-](\d\d)[ T](\d\d):(\d\d):(\d\d)(\.\d+)?\s*(Z|[+\-]\d\d:?\d\d)?", s)
    if not m:
        return None
    y, mo, d, h, mi, se = (int(x) for x in m.groups()[:6])
    tz = m.group(8)
    try:
        t = DT.datetime(y, mo, d, h, mi, se)
    except ValueError:
        return None
    if y < 1990:
        return None
    if tz:
        off = DT.timedelta(0) if tz == "Z" else DT.timedelta(hours=int(tz[1:3]), minutes=int(tz[-2:])) * (1 if tz[0] == "+" else -1)
        t = (t - off).replace(tzinfo=DT.timezone.utc).astimezone().replace(tzinfo=None)
    return t


def _ffprobe_time(path):
    tool = find_tool("ffprobe")
    if not tool:
        return None
    try:
        out = subprocess.run([tool, "-v", "error", "-show_entries", "format_tags", "-of", "json", path],
                             capture_output=True, text=True, timeout=20).stdout
        tags = {k.lower(): v for k, v in (json.loads(out or "{}").get("format", {}).get("tags") or {}).items()}
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    for k in ("com.apple.quicktime.creationdate", "creation_time", "date"):
        t = _parse_time(tags.get(k))
        if t:
            return t
    d, t = tags.get("date", ""), tags.get("creation_time", "")
    if re.fullmatch(r"\d{4}-\d\d-\d\d", d) and re.fullmatch(r"\d\d:\d\d:\d\d", t):  # BWF (Zoom, Sound Devices): local time
        return _parse_time(f"{d} {t}")
    if tags.get("origination_date"):  # BWF sound files
        return _parse_time(f"{tags['origination_date']} {tags.get('origination_time', '00:00:00')}".replace(".", ":"))
    return None


def _exif_times(paths):
    """Photos' DateTimeOriginal in one ExifTool call (if ExifTool is installed)."""
    tool = find_tool("exiftool")
    if not tool or not paths:
        return {}
    out = {}
    for i in range(0, len(paths), 200):
        try:
            r = subprocess.run([tool, "-j", "-q", "-DateTimeOriginal", "-CreateDate", *paths[i:i + 200]],
                               capture_output=True, text=True, timeout=120).stdout
            for d in json.loads(r or "[]"):
                t = _parse_time(d.get("DateTimeOriginal") or d.get("CreateDate"))
                if t:
                    out[d["SourceFile"]] = t
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return out


def day_start():
    try:
        return max(0, min(12, int(L.load_lib()["settings"].get("day_start", 4))))
    except (TypeError, ValueError):
        return 4


def shoot_date(t, start):
    return (t - DT.timedelta(hours=start)).date()


# ---------- the plan ----------
def _footage_names(p):
    """(name, size) → paths of the files already in the project's media folders, to skip repeats."""
    have = {}
    root = (p.get("folders") or {}).get("root", "")
    media = os.path.join(root, "02_Media")
    for f in walk(media) if os.path.isdir(media) else []:
        try:
            have.setdefault((os.path.basename(f).lower(), os.path.getsize(f)), set()).add(os.path.abspath(f))
        except OSError:
            pass
    return have


def _sidecar_owner(path, videos):
    """Sony's C0001M01.XML and the like belong to C0001.MP4 beside it."""
    d, n = os.path.split(path)
    stem = os.path.splitext(n)[0].upper()
    for v in videos.get(d, []):
        vs = os.path.splitext(os.path.basename(v))[0].upper()
        if stem == vs or (stem.startswith(vs) and re.fullmatch(r"M\d\d|_\w+|\.\w+", stem[len(vs):] or "_")):
            return v
    return None


def plan(pid, data):
    """What Import will do, without touching anything. data: sources, episode, how (copy/move), types{sound, photo,
    other}, days (bool), clock (bool), assign {group: "Day_03" | "keep"}."""
    p = L.project(pid)
    m = (p or {}).get("folders") or {}
    if m.get("kind") != "list":
        raise ValueError("Import works with projects made from a folder template in New Project.")
    root = m["root"]
    if not os.path.isdir(root):
        raise ValueError(f"Can't find {root}. If it's on a drive, check the drive is connected.")
    srcs = [os.path.abspath(s) for s in data.get("sources") or [] if s]
    if not srcs:
        raise ValueError("Choose a card or a folder to copy from.")
    for s in srcs:
        if not os.path.exists(s):
            raise ValueError(f"Can't find {s}.")
        if _under(s, root):
            pass  # files already inside the project (clips in the wrong place): fine, moved into their day
    types = {"video": True, "sound": True, "photo": True, "other": False, **(data.get("types") or {})}
    types["video"] = True
    how = "move" if data.get("how") == "move" else "copy"
    use_days, clock, assign = data.get("days", True) is not False, data.get("clock", True) is not False, data.get("assign") or {}
    start = day_start()
    eps = [e["name"] for e in m.get("episodes", [])]
    ep = data.get("episode") or (eps[0] if eps else "")
    new_ep = ep not in eps and not m["tpl"].get("light")

    files, videos = [], {}
    for s in srcs:
        card = is_card(s)
        for f in walk(s):
            if _under(f, os.path.join(root, "02_Media", ep)) and ("/05_Footage/" in f or "/06_Production Sound/" in f or "/08_Stills/" in f):
                continue  # already where it belongs
            k = kind_of(f)
            files.append({"src": f, "kind": k, "card": card, "base": s})
            if k == "video":
                videos.setdefault(os.path.dirname(f), []).append(f)
    photos = [x["src"] for x in files if x["kind"] == "photo"]
    ex = _exif_times(photos)
    for x in files:
        k = x["kind"]
        if k == "sidecar":
            x["owner"] = _sidecar_owner(x["src"], videos)
            if not x["owner"]:
                x["kind"] = "other"
            continue
        t = ex.get(x["src"]) if k == "photo" else (_ffprobe_time(x["src"]) if k in ("video", "sound") else None)
        x["from"] = "metadata" if t else "file date"
        if not t:
            try:
                t = DT.datetime.fromtimestamp(os.path.getmtime(x["src"]))
            except OSError:
                t = DT.datetime.now()
        x["time"] = t
        x["date"] = shoot_date(t, start)
        x["late"] = t.date() != x["date"]
        try:
            x["size"] = os.path.getsize(x["src"])
        except OSError:
            x["size"] = 0
    owners = {x["src"]: x for x in files if x["kind"] == "video"}
    for x in files:
        if x["kind"] == "sidecar":
            o = owners.get(x["owner"])
            x.update(date=o.get("date"), time=o.get("time"), late=False)
            try:
                x["size"] = os.path.getsize(x["src"])
            except OSError:
                x["size"] = 0
    files = [x for x in files if x["kind"] == "video" or (x["kind"] == "sidecar") or types.get(x["kind"])]
    files = [x for x in files if x.get("date")] + [x for x in files if not x.get("date") and x["kind"] == "other" and types.get("other")]

    # camera clocks: dates far from the rest
    days = dict(p.get("days") or {})
    known = [DT.date.fromisoformat(v) for v in days.values()]
    dated = [x["date"] for x in files if x["kind"] in ("video", "sound", "photo")]
    flags = {}
    if clock and dated:
        ref = known + dated
        mid = DT.date.fromordinal(int(statistics.median(d.toordinal() for d in ref)))
        for x in files:
            if x["kind"] in ("video", "sound", "photo") and abs((x["date"] - mid).days) > CLOCK_DAYS:
                g = "clock:" + x["date"].isoformat()
                flags.setdefault(g, {"group": g, "date": x["date"].isoformat(), "count": 0, "kinds": {}})
                flags[g]["count"] += 1
                flags[g]["kinds"][x["kind"]] = flags[g]["kinds"].get(x["kind"], 0) + 1
                x["group"] = g
    # where flagged clips go: a chosen day's date, their own ("keep"), or to begin with the import's busiest date
    usual = [x["date"] for x in files if x["kind"] in ("video", "sound", "photo") and not x.get("group")]
    busiest = statistics.mode(usual).isoformat() if usual else ""
    for f in flags.values():
        f["default"] = busiest or "keep"
        f["choice"] = assign.get(f["group"]) or f["default"]
    for x in files:
        g = x.get("group")
        target = flags[g]["choice"] if g else None
        if target and target != "keep":
            x["date"] = DT.date.fromisoformat(days[target]) if target in days else DT.date.fromisoformat(target)
    for x in files:  # sidecars follow their clip again after reassigning
        if x["kind"] == "sidecar":
            o = owners.get(x["owner"])
            x["date"] = o.get("date")

    # day numbers: existing days keep theirs; new dates after the last take the next; before Day_01 → Day_00
    asks = []
    new_dates = sorted({x["date"] for x in files if x.get("date")} - {DT.date.fromisoformat(v) for v in days.values()})
    nums = sorted(int(k[4:]) for k in days if re.fullmatch(r"Day_\d+", k))
    first = DT.date.fromisoformat(days["Day_01"]) if "Day_01" in days else None
    proposed = dict(days)
    nxt = (max(nums) if nums else 0) + 1
    for d in new_dates:
        if first and d < first:
            if "Day_00" not in proposed:
                proposed["Day_00"] = d.isoformat()
            else:
                asks.append(d.isoformat())
            continue
        if not days:  # the first import numbers from its earliest date
            proposed[f"Day_{nxt:02d}"] = d.isoformat()
            nxt += 1
            continue
        proposed[f"Day_{nxt:02d}"] = d.isoformat()
        nxt += 1
    if not use_days:
        proposed = dict(days)
    by_date = {v: k for k, v in proposed.items()}
    if asks and use_days:
        for d in asks:
            g = "early:" + d
            if not assign.get(g):
                flags[g] = {"group": g, "date": d, "count": sum(1 for x in files if x.get("date") and x["date"].isoformat() == d),
                            "early": True, "kinds": {}}
            else:
                tgt = assign[g]
                to = DT.date.fromisoformat(proposed[tgt] if tgt in proposed else tgt)
                for x in files:
                    if x.get("date") and x["date"].isoformat() == d:
                        x["date"] = to
        by_date = {v: k for k, v in proposed.items()}

    # destinations
    mroot = os.path.join(root, "02_Media", ep)
    tpl_rows = {r["code"]: r["path"] for r in m["tpl"]["rows"]}
    st = m.get("state") or {}

    def folder(kind):
        code = TYPE_CODE["video" if kind in ("sidecar", "other") else kind]
        rel = tpl_rows.get(code, "").split("/")
        return os.path.join(mroot, rel[-1]) if rel and rel[-1] else os.path.join(mroot, "05_Footage"), code

    have = _footage_names(p)
    make_codes = set()
    out, taken = [], set()
    for x in files:
        dest_dir, code = folder(x["kind"])
        if st.get(code) is not True:
            make_codes.add(code)
        day = by_date.get(x["date"].isoformat()) if (use_days and x.get("date")) else None
        if use_days and x.get("date") and not day:
            x["held"] = True  # an early date waiting for a name
        if day:
            dest_dir = os.path.join(dest_dir, day)
        name = os.path.basename(x["src"])
        dst = os.path.join(dest_dir, name)
        skip = ""
        if have.get((name.lower(), x.get("size", -1)), set()) - {os.path.abspath(x["src"])}:
            skip = "already in the project"
        elif os.path.exists(dst) or dst in taken:
            stem, ext = os.path.splitext(name)
            n = 2
            while os.path.exists(os.path.join(dest_dir, f"{stem}_{n}{ext}")) or os.path.join(dest_dir, f"{stem}_{n}{ext}") in taken:
                n += 1
            dst = os.path.join(dest_dir, f"{stem}_{n}{ext}")
        taken.add(dst)
        op = "copy" if (how == "copy" or x["card"]) else ("rename" if _same_dev(x["src"], root) else "copy+bin")
        out.append({**{k: v for k, v in x.items() if k not in ("time", "date")},
                    "time": x["time"].isoformat(timespec="seconds") if x.get("time") else "",
                    "date": x["date"].isoformat() if x.get("date") else "", "day": day or "", "dst": dst, "op": op,
                    "skip": skip})
    skip_of = {x["src"]: x["skip"] for x in out if x["kind"] != "sidecar"}
    for x in out:  # a sidecar is skipped only when its clip is (they're small and often the same size)
        if x["kind"] == "sidecar":
            x["skip"] = skip_of.get(x.get("owner"), "")
    todo = [x for x in out if not x["skip"] and not x.get("held")]
    bytes_needed = sum(x.get("size", 0) for x in todo if x["op"] != "rename")
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        free = 0
    groups = {}
    for x in out:
        key = x["day"] or "(no day)"
        g = groups.setdefault(key, {"day": x["day"], "date": x["date"], "new": x["day"] not in days, "files": 0,
                                    "bytes": 0, "late": 0, "folders": {}, "skipped": 0})
        if x["skip"]:
            g["skipped"] += 1
            continue
        if x.get("held"):
            continue
        g["files"] += 1
        g["bytes"] += x.get("size", 0)
        g["late"] += 1 if x.get("late") and x["kind"] != "sidecar" else 0
        rel = os.path.relpath(os.path.dirname(x["dst"]), os.path.join(root, "02_Media")) + "/"
        tf = os.path.dirname(os.path.dirname(x["dst"])) if x["day"] else os.path.dirname(x["dst"])
        f = g["folders"].setdefault(rel, {"path": rel, "video": 0, "sidecar": 0, "sound": 0, "photo": 0, "other": 0,
                                          "make": not os.path.isdir(tf)})
        f[x["kind"]] += 1
    gl = sorted((dict(g, folders=list(g["folders"].values())) for g in groups.values()), key=lambda g: (g["date"] or "9999", g["day"]))
    return {"root": root, "episode": ep, "new_episode": new_ep, "how": how, "files": out, "days": gl,
            "proposed_days": proposed, "flags": list(flags.values()), "make": sorted(make_codes),
            "make_names": [tpl_rows.get(c, c).split("/")[-1] for c in sorted(make_codes)],
            "count": len(todo), "bytes": bytes_needed, "free": free, "skipped": sum(1 for x in out if x["skip"]),
            "card": any(x["card"] for x in out), "moves": sum(1 for x in todo if x["op"] != "copy"),
            "cards_copied": how == "move" and any(x["card"] for x in todo), "day_start": start,
            "held": sum(1 for x in out if x.get("held")),
            "kinds": {k: sum(1 for x in todo if x["kind"] == k) for k in ("video", "sound", "photo", "sidecar", "other")},
            "ok": bool(todo) and not any(x.get("held") for x in out) and bytes_needed < free}


def _under(path, folder):
    path, folder = os.path.abspath(path), os.path.abspath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _same_dev(a, b):
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


# ---------- doing it ----------
def _hash_copy(src, dst, job):
    """Copy src to a hidden part file beside dst, read it back, compare, then rename into place."""
    part = os.path.join(os.path.dirname(dst), "." + os.path.basename(dst) + ".fa-part")
    h1 = hashlib.blake2b(digest_size=20)
    with open(src, "rb") as fi, open(part, "wb") as fo:
        for chunk in iter(lambda: fi.read(8 << 20), b""):
            if job.get("stop"):
                fo.close()
                os.remove(part)
                raise InterruptedError
            h1.update(chunk)
            fo.write(chunk)
            job["bytes_done"] += len(chunk)
        fo.flush()
        os.fsync(fo.fileno())
    shutil.copystat(src, part)
    job["stage"] = f"Checking {os.path.basename(dst)}"
    h2 = hashlib.blake2b(digest_size=20)
    with open(part, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h2.update(chunk)
    if os.path.getsize(part) != os.path.getsize(src) or h1.hexdigest() != h2.hexdigest():
        os.remove(part)
        raise IOError(f"The copy of {os.path.basename(src)} didn't match the original, so it was thrown away. The original is untouched.")
    if os.path.exists(dst):
        os.remove(part)
        raise FileExistsError(f"{os.path.basename(dst)} appeared in the destination while copying; left alone.")
    os.rename(part, dst)
    return h1.hexdigest()


def _to_bin(path):
    """Put a file in the Bin of its own drive (never deleted outright)."""
    vol = volume_of(path)
    if vol == "/":
        bin_dir = os.path.expanduser("~/.Trash")
    else:
        bin_dir = os.path.join(vol, ".Trashes", str(os.getuid()))
    os.makedirs(bin_dir, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(path))
    dst, n = os.path.join(bin_dir, stem + ext), 2
    while os.path.exists(dst):
        dst = os.path.join(bin_dir, f"{stem} {n}{ext}")
        n += 1
    os.rename(path, dst)
    return dst


def start(pid, data):
    if JOBS.get(pid, {}).get("state") == "running":
        raise ValueError("An import is already running for this project.")
    pl = plan(pid, data)
    if pl["held"]:
        raise ValueError("Choose a day for the clips dated before Day_00 first.")
    if not pl["count"]:
        raise ValueError("There's nothing new to import.")
    if pl["bytes"] >= pl["free"]:
        raise ValueError("There isn't enough space on the drive for this import.")
    job = {"state": "running", "stage": "Starting", "done": 0, "total": pl["count"], "bytes_done": 0,
           "bytes": pl["bytes"], "errors": [], "started": time.time(), "days_done": [], "stop": False}
    JOBS[pid] = job
    threading.Thread(target=_run, args=(pid, data, pl, job), daemon=True).start()
    return {"ok": True}


def _run(pid, data, pl, job):
    import folders as FD
    rec = {"time": DT.datetime.now().isoformat(timespec="seconds"), "episode": pl["episode"], "how": pl["how"],
           "sources": data.get("sources"), "files": []}
    try:
        if pl["new_episode"]:
            job["stage"] = f"Making {pl['episode']}"
            FD.action(pid, {"op": "add_episode"})
        for code in pl["make"]:
            job["stage"] = "Making folders"
            FD.action(pid, {"op": "make", "code": code})
        # days are saved before copying, so a stopped import keeps its numbering
        before = dict((L.project(pid) or {}).get("days") or {})
        _save_days(pid, pl["proposed_days"])
        todo = [x for x in pl["files"] if not x["skip"] and not x.get("held")]
        by_day = {}
        for x in todo:
            by_day.setdefault(x["day"], []).append(x)
        for day in sorted(by_day, key=lambda d: (pl["proposed_days"].get(d, "9999"), d)):
            for x in by_day[day]:
                if job["stop"]:
                    raise InterruptedError
                os.makedirs(os.path.dirname(x["dst"]), exist_ok=True)
                job["stage"] = f"{'Moving' if x['op'] == 'rename' else 'Copying'} {os.path.basename(x['src'])}"
                job["day"] = day
                entry = {"src": x["src"], "dst": x["dst"], "op": x["op"], "size": x.get("size", 0), "kind": x["kind"], "day": day}
                try:
                    if x["op"] == "rename":
                        if os.path.exists(x["dst"]):
                            raise FileExistsError(f"{os.path.basename(x['dst'])} is already there; left alone.")
                        os.rename(x["src"], x["dst"])
                        job["bytes_done"] += 0
                    else:
                        entry["checksum"] = _hash_copy(x["src"], x["dst"], job)
                        if x["op"] == "copy+bin":
                            entry["bin"] = _to_bin(x["src"])
                    entry["ok"] = True
                except InterruptedError:
                    raise
                except Exception as e:
                    entry["ok"] = False
                    entry["error"] = str(e)
                    job["errors"].append(f"{os.path.basename(x['src'])}: {e}")
                rec["files"].append(entry)
                job["done"] += 1
            job["days_done"].append(day)
            _scan_soon(pid)  # clips appear as each day finishes
        job["state"] = "done"
    except InterruptedError:
        job["state"] = "stopped"
    except Exception as e:
        job["state"] = "error"
        job["errors"].append(str(e))
    finally:
        job["stage"] = ""
        rec["result"] = job["state"]
        _write_record(pid, rec)
        job["record"] = rec["time"]
        job["moved_back_ok"] = any(f.get("op") == "rename" and f.get("ok") for f in rec["files"])
        if job["state"] != "done" and "before" in locals():
            # a day this import added but put nothing in (stopped or failed) is taken back off the list
            used = {f["day"] for f in rec["files"] if f.get("ok")}
            keep = {k: v for k, v in pl["proposed_days"].items() if k in before or k in used}
            if keep != pl["proposed_days"]:
                _save_days(pid, keep)
        _scan_soon(pid)


_KICK = {}
_KICK_LOCK = threading.Lock()


def _scan_soon(pid):
    """Check for new clips now, or as soon as the check that's running finishes (one waiting check per project)."""
    with _KICK_LOCK:
        if _KICK.get(pid):
            return
        _KICK[pid] = True

    def wait():
        try:
            for _ in range(7200):
                if L.STATUS.get(pid, {}).get("state") != "running":
                    break
                time.sleep(0.5)
        finally:
            with _KICK_LOCK:
                _KICK[pid] = False
        L.start_ingest(pid)
    threading.Thread(target=wait, daemon=True).start()


def _save_days(pid, days):
    with L.LOCK:
        lib = L.load_lib()
        pr = next(x for x in lib["projects"] if x["id"] == pid)
        pr["days"] = dict(sorted(days.items()))
        L.save_lib(lib)


def _rec_dir(pid):
    return os.path.join(L.pdir(pid), "imports")


def _write_record(pid, rec):
    d = _rec_dir(pid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, rec["time"].replace(":", "-") + ".json"), "w") as f:
        json.dump(rec, f, indent=1)


def records(pid):
    d = _rec_dir(pid)
    out = []
    for n in sorted(os.listdir(d), reverse=True) if os.path.isdir(d) else []:
        try:
            with open(os.path.join(d, n)) as f:
                r = json.load(f)
        except (OSError, ValueError):
            continue
        ok = [x for x in r["files"] if x.get("ok")]
        out.append({"id": n[:-5], "time": r["time"], "episode": r.get("episode"), "how": r.get("how"),
                    "files": len(ok), "errors": len(r["files"]) - len(ok), "result": r.get("result"),
                    "moved": sum(1 for x in ok if x["op"] == "rename" and not x.get("moved_back")),
                    "binned": sum(1 for x in ok if x["op"] == "copy+bin"), "moved_back": bool(r.get("moved_back"))})
    return out


def move_back(pid, rid):
    """Undo a same-drive Move: each file goes back where it came from, if that place is free. Copies stay."""
    path = os.path.join(_rec_dir(pid), os.path.basename(rid) + ".json")
    with open(path) as f:
        r = json.load(f)
    back, left = 0, []
    for x in r["files"]:
        if x.get("op") != "rename" or not x.get("ok") or x.get("moved_back"):
            continue
        if not os.path.exists(x["dst"]):
            left.append(f"{os.path.basename(x['dst'])} isn't in the project any more")
            continue
        if os.path.exists(x["src"]):
            left.append(f"something called {os.path.basename(x['src'])} is already back where it came from")
            continue
        try:
            os.makedirs(os.path.dirname(x["src"]), exist_ok=True)
            os.rename(x["dst"], x["src"])
            x["moved_back"] = True
            back += 1
        except OSError as e:
            left.append(f"{os.path.basename(x['dst'])}: {e.strerror}")
    r["moved_back"] = True
    gone = {x["dst"] for x in r["files"] if x.get("moved_back")}
    ids = [cid for cid, c in L.load_cat(pid)["clips"].items() if L.clip_path(c) in gone]
    if ids:  # their clips leave the project (marked removed; the files are back where they were)
        L.remove_clips(pid, ids)
    with open(path, "w") as f:
        json.dump(r, f, indent=1)
    _scan_soon(pid)
    return {"back": back, "left": left}


def status(pid):
    j = JOBS.get(pid)
    if not j:
        return {"state": "idle"}
    el = time.time() - j["started"]
    left = (el / j["bytes_done"] * (j["bytes"] - j["bytes_done"])) if j["bytes_done"] and j["state"] == "running" else None
    return {k: v for k, v in j.items() if k != "stop"} | {"seconds_left": round(left) if left else None}


def stop(pid):
    j = JOBS.get(pid)
    if j and j["state"] == "running":
        j["stop"] = True
    return {"ok": True}
