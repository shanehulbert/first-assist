#!/usr/bin/env python3
"""First Assist - local review app (v2).

    python3 server.py [--port 8765] [--no-browser]

Then open http://localhost:8765. Everything stays on this machine.
"""
import argparse, json, mimetypes, os, re, subprocess, sys, threading, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import library as L  # noqa: E402

REVIEW_KEYS = {"meta", "people_removed", "status", "rating", "in", "out", "notes", "keywords", "description", "scene", "title", "role",
               "shot_type", "angle", "movement", "clip_name", "people", "episode"}


def mac_choose_folder(prompt):
    if sys.platform != "darwin":
        return None
    # Ask Finder to show the dialog: a background process can't show one itself.
    # (The first time, macOS asks whether Terminal may control Finder - click OK.)
    script = ['-e', 'tell application "Finder" to activate',
              '-e', f'tell application "Finder" to set f to choose folder with prompt "{prompt}"',
              '-e', 'POSIX path of (f as alias)']
    r = subprocess.run(["osascript", *script], capture_output=True, text=True)
    if r.returncode != 0:
        if "-128" in r.stderr:  # user pressed Cancel
            return ""
        print("Folder picker problem:", r.stderr.strip())
        return None
    return r.stdout.strip().rstrip("/") or None


class QuietServer(ThreadingHTTPServer):
    """Browsers often open a connection and drop it unused (spare connections, cancelled
    pictures or videos). That's normal, so don't print a scary error in Terminal for it."""

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        if not path or not os.path.isfile(path):
            return self.send_error(404)
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                else:
                    start = size - int(m.group(2))
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        length = end - start + 1
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = length
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_GET(self):
        p = unquote(urlparse(self.path).path)
        if p in ("/", "/index.html"):
            return self.send_file(os.path.join(HERE, "static", "index.html"))
        if p == "/favicon.ico":
            return self.send_file(os.path.join(HERE, "static", "icons", "favicon-32.png"))
        m = re.fullmatch(r"/icons/([\w-]+\.(?:svg|png))", p)
        if m:
            return self.send_file(os.path.join(HERE, "static", "icons", m.group(1)))
        if p == "/api/version":
            from ingest import tools
            return self.send_json({"app": "first-assist", "version": 5, "release": RELEASE, "tools": tools(), "library": str(L.LIB),
                                   "setup": SETUP["reason"] or None})
        if p.startswith("/api/") and SETUP["reason"] and p != "/api/setup/status":
            return self.send_json({"error": "Choose a library first."}, 409)
        if p == "/api/setup/status":
            return self.send_json(setup_status())
        if p == "/api/library":
            lib = L.load_lib()
            for pr in lib["projects"]:
                cat = L.load_cat(pr["id"])
                cs = list(cat["clips"].values())
                arch = pr.get("mode") == "archive"  # nothing moves in an Archive project: "sent" counts as ingested
                st = ["ingested" if arch and c["review"]["status"] == "approved" and c.get("sent") else c["review"]["status"] for c in cs]
                pr["counts"] = {"clips": len(cs), **{k: st.count(k) for k in ("approved", "ingested", "rejected", "unreviewed")}}
                pr["status"] = L.STATUS.get(pr["id"], {"state": "idle"})
                pr["icon_url"] = L.icon_url(pr, cs)
            import export
            lib["options"] = {"meta_fields": export.META_FIELDS, "roles": L.ROLES, "shot_types": L.SHOT_TYPES, "angles": L.ANGLES,
                              "movements": L.MOVEMENTS, "tokens": export.TOKENS,
                              "default_tokens": export.DEFAULT_TOKENS, "default_sep": export.DEFAULT_SEP,
                              "presets": export.PRESETS, "default_shoot_type": export.DEFAULT_SHOOT_TYPE}
            lib["settings"] = {**export.DEFAULT_SETTINGS, **lib.get("settings", {})}
            return self.send_json(lib)
        if p == "/api/dashboard":
            import dashboard
            from urllib.parse import parse_qs
            pid = (parse_qs(urlparse(self.path).query).get("pid") or [""])[0]
            return self.send_json(dashboard.build([pid] if pid else None))
        if p == "/api/vocab/usage":  # how often each keyword is used, per project and overall
            use = {}
            for pr in L.load_lib()["projects"]:
                for c in L.load_cat(pr["id"])["clips"].values():
                    kws = c["review"]["keywords"] if c["review"].get("keywords") is not None else c["ai"].get("keywords", [])
                    for k in kws or []:
                        u = use.setdefault(k.lower(), {"keyword": k, "total": 0, "projects": {}})
                        u["total"] += 1
                        u["projects"][pr["id"]] = u["projects"].get(pr["id"], 0) + 1
            return self.send_json(use)
        if p == "/api/ai":
            import tagger
            st = tagger.settings()
            return self.send_json({"has_key": bool(tagger.get_key()), "key_from_env": bool(os.environ.get("ANTHROPIC_API_KEY")),
                                   "claude_models": tagger.CLAUDE_MODELS, "ollama": tagger.ollama_status(st.get("ollama_url"))})
        if p == "/api/notion":
            import notion
            return self.send_json(notion.status())
        m = re.match(r"^/api/p/([^/]+)/folders$", p)
        if m:  # v1.20: a template project's folders as they are on the drive (new and missing ones marked)
            import folders as FD
            try:
                return self.send_json(FD.tree(m.group(1)))
            except (ValueError, OSError) as e:
                return self.send_json({"error": str(e)})
        if p == "/api/templates":  # v1.20 folder templates
            import folderlists as FL
            st = L.load_lib()["settings"]
            base = L.base_location(st)
            return self.send_json({"templates": L.folder_templates(), "order": FL.ORDER, "base": base,
                                   "base_ok": os.path.isdir(base), "movies": os.path.expanduser("~/Movies"),
                                   "areas": [{"name": a, "template": FL.area_template(st, a)} for a in FL.areas_and_problem(base)[0]],
                                   "areas_why": FL.areas_and_problem(base)[1],
                                   "last_template": st.get("last_template", "")})
        if p == "/api/faces":
            import faces
            return self.send_json({"cv": faces.cv_ok(), "models": faces.models_ready(), "download": faces.DL})
        if p == "/api/people/usage":
            return self.send_json(L.people_usage())
        m = re.match(r"^/people/([^/]+)$", p)
        if m:
            return self.send_file(os.path.join(L.people_dir(), os.path.basename(m.group(1))))
        m = re.match(r"^/api/p/([^/]+)/(catalogue|status|sync-log|conflicts)$", p)
        if m:
            pid, what = m.groups()
            if what == "status":  # the open project's poll; also starts a Notion check when one is due (v1.18)
                import sync
                sync.maybe_run(pid)
                return self.send_json({**L.STATUS.get(pid, {"state": "idle"}), "sync": sync.state(pid)})
            if what == "sync-log":
                import sync
                if "count=1" in (urlparse(self.path).query or ""):  # the collapsed header only needs today's count
                    return self.send_json({"today": sync.today_count(pid)})
                return self.send_json({"log": sync.read_log(pid, 300)})
            if what == "conflicts":
                import sync
                return self.send_json(sync.conflicts(pid))
            cat = L.load_cat(pid)
            for c in cat["clips"].values():  # flag clips whose file can't be found right now
                c["offline"] = not os.path.exists(L.clip_path(c))
            cat["removed"] = L.removed_clips(pid)  # clips taken out of the project (v1.17), for the Removed clips card
            return self.send_json(cat)
        m = re.match(r"^/p/([^/]+)/icon\.jpg$", p)
        if m:
            return self.send_file(L.icon_file(os.path.basename(m.group(1))))
        m = re.match(r"^/p/([^/]+)/(thumbs|proxies|faces)/([^/]+)$", p)
        if m:
            pid, kind, name = m.groups()
            return self.send_file(os.path.join(L.pdir(pid), kind, os.path.basename(name)))
        m = re.match(r"^/p/([^/]+)/original/([^/]+)$", p)
        if m:
            pid, cid = m.groups()
            clip = L.load_cat(pid)["clips"].get(cid)
            return self.send_file(L.clip_path(clip) if clip else None)
        self.send_error(404)

    def do_POST(self):
        with BUSY_LOCK:
            BUSY[0] += 1
        try:
            return self._post()
        finally:
            with BUSY_LOCK:
                BUSY[0] -= 1

    def _post(self):
        p = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(n) or b"{}")
        if SETUP["reason"] and p not in ("/api/quit", "/api/choose-folder", "/api/setup/library"):
            return self.send_json({"error": "Choose a library first."}, 409)
        if p == "/api/setup/library":
            res = L.choose_library(data.get("path"), bool(data.get("existing")))
            if res.get("path"):
                SETUP["reason"] = ""
                print(f"Library: {L.LIB}")
                for pr in L.load_lib()["projects"]:
                    L.start_ingest(pr["id"])
            return self.send_json(res)

        # ----- Quit (the button at the foot of the sidebar) -----
        if p == "/api/quit":
            origin = self.headers.get("Origin") or ""
            if origin and not re.fullmatch(r"https?://(localhost|127\.0\.0\.1)(:\d+)?", origin):
                return self.send_json({"error": "Quit only works from First Assist's own page."}, 403)
            self.send_json({"ok": True})
            if SERVER:
                threading.Timer(0.3, SERVER.shutdown).start()
            return None
        if p == "/api/choose-folder":
            return self.send_json({"path": mac_choose_folder(data.get("prompt", "Choose a folder"))})
        m = re.match(r"^/api/p/([^/]+)/folders$", p)
        if m:  # v1.20 Library › Source › Folders: add, add-ons, rename/remove empty folders, new/missing folders
            import folders as FD
            try:
                return self.send_json(FD.action(m.group(1), data))
            except (ValueError, OSError) as e:
                return self.send_json({"error": str(e)})
        if p == "/api/reveal":
            path = data.get("path", "")
            if sys.platform == "darwin" and os.path.exists(path):
                subprocess.run(["open", "-R", path])
                return self.send_json({"ok": True})
            return self.send_json({"ok": False})
        if p == "/api/people":
            return self.send_json(L.people_action(data))
        if p == "/api/people/photo-options":
            return self.send_json({"faces": L.people_face_options(data.get("id"))})
        if p == "/api/people/photo":
            return self.send_json(L.people_photo_from_face(data.get("id"), data.get("project", ""), data.get("crop", "")))
        if p == "/api/people/face":
            import base64
            img = (data.get("image") or "").split(",")[-1]
            return self.send_json(L.save_face(data.get("id"), base64.b64decode(img)))
        if p == "/api/faces/download":
            import faces
            return self.send_json(faces.download_models())
        if p == "/api/ai/key":
            import tagger
            if data.get("clear"):
                tagger.set_key("")
                return self.send_json({"ok": True, "has_key": False})
            key = (data.get("key") or "").strip()
            res = tagger.check_key(key) if key else tagger.check_key()
            if key and res["ok"]:
                tagger.set_key(key)
            return self.send_json({**res, "has_key": bool(tagger.get_key())})
        if p == "/api/notion/token":  # save (checked first), test, or remove the Notion token
            import notion
            if data.get("clear"):
                notion.set_token("")
                return self.send_json({"ok": True, "has_token": False})
            tok = (data.get("token") or "").strip()
            res = notion.check_token(tok or None)
            if tok and res["ok"]:
                notion.set_token(tok)
            return self.send_json({**res, "has_token": bool(notion.get_token())})
        if p == "/api/notion/ids":
            import notion
            notion.save_ids(data.get("ids") or {})
            return self.send_json(notion.status())
        if p == "/api/notion/pull":  # v1.20 New Project: a Production's episodes and scenes for the folder names (read-only)
            import notion
            try:
                return self.send_json(notion.pull(data.get("production") or ""))
            except notion.NotionError as e:
                return self.send_json({"error": e.friendly})
        if p == "/api/notion/productions":
            import notion
            try:
                return self.send_json({"productions": notion.productions()})
            except notion.NotionError as e:
                return self.send_json({"error": e.friendly})
        if p == "/api/notion/check":
            import notion
            return self.send_json({"results": notion.check_ids(), **notion.status()})
        if p == "/api/settings":
            import export, tagger
            st = {**export.DEFAULT_SETTINGS, **L.update_settings(data)}
            if {"ai_engine", "ollama_model", "ollama_keep"} & set(data):
                tagger.preload(st)   # Local chosen: load the model now so the first clip doesn't wait
            return self.send_json({"settings": st})
        if p == "/api/vocab":
            return self.send_json({"vocab": L.vocab_action(data)})
        if p == "/api/templates/preview":  # v1.20: the live folder tree in New Project
            import folderlists as FL
            tpl = L.folder_templates().get(data.get("template") or "studio")
            if not tpl:
                return self.send_json({"error": "Unknown template."}, 400)
            return self.send_json(FL.preview(tpl, data.get("opts") or {}, (data.get("location") or "").rstrip("/")))
        if p == "/api/templates/save":  # Settings › Templates: a folder's Rule/On/Off/Hide, a name, Areas, or reset
            try:
                return self.send_json({"templates": L.save_folder_list(data.get("id") or "", data)})
            except ValueError as e:
                return self.send_json({"error": str(e)}, 400)
        if p == "/api/projects/check":
            return self.send_json(L.check_folder(data.get("root")))
        if p == "/api/projects" and (data.get("mode") in ("shoot", "archive") or data.get("template")):
            name, mode = (data.get("name") or "").strip(), data.get("mode")
            if not name:
                return self.send_json({"error": "Give the project a name."}, 400)
            if data.get("template"):  # v1.20: make the folders from a template, then the project
                try:
                    pid, fm = L.create_from_template(name, data["template"], data.get("opts") or {},
                                                     (data.get("location") or "").rstrip("/"),
                                                     meta=data.get("meta") if isinstance(data.get("meta"), dict) else None)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
                moved = 0
                data.setdefault("shoot_type", (data.get("opts") or {}).get("shoot_type"))
                L.remember_location(fm["type"], os.path.dirname(fm["root"]))
                L.update_settings({"last_template": data["template"]})
                if data.get("notion"):  # link the Production chosen in New Project (folders already named from it)
                    import notion
                    try:
                        L.set_notion(pid, notion.pull(data["notion"]))
                        L.set_folder_episodes(pid)
                    except notion.NotionError as e:
                        data["_notion_error"] = e.friendly
                mode = "template"
            if mode != "template":
                if mode == "shoot" and not os.path.isdir(data.get("root") or ""):
                    return self.send_json({"error": "Choose the project folder."}, 400)
                srcs = [s for s in data.get("sources") or [] if s]
                if mode == "archive" and not srcs:
                    return self.send_json({"error": "Add at least one footage folder."}, 400)
                bad = [s for s in srcs if not os.path.isdir(s)]
                if bad:
                    return self.send_json({"error": "Can't find: " + "; ".join(bad)}, 400)
                try:
                    pid, moved = L.create_project(name, mode=mode, root=data.get("root"), sources=srcs,
                                                  edit_dir=(data.get("edit_dir") or "").strip() or None, move_loose=bool(data.get("move_loose")),
                                                  meta=data.get("meta") if isinstance(data.get("meta"), dict) else None)
                except Exception as e:  # noqa: BLE001
                    return self.send_json({"error": f"Couldn't set up the folders: {e}"}, 400)
            # "Start with details from": the other project's clip name settings, client and location
            import export
            carry = data.get("carry") if isinstance(data.get("carry"), dict) else {}
            keep = {}
            toks = data.get("name_tokens") or carry.get("name_tokens")
            if isinstance(toks, list) and toks and all(isinstance(t, str) and t in export.TOKENS for t in toks):
                keep["name_tokens"] = toks
            st_ = data.get("shoot_type") or carry.get("shoot_type")
            keep["shoot_type"] = st_ if st_ in export.SHOOT_TYPES else (
                export.shoot_type_of({"name_tokens": keep["name_tokens"]}) if "name_tokens" in keep else export.DEFAULT_SHOOT_TYPE)
            keep.setdefault("name_tokens", export.PRESETS.get(keep["shoot_type"], export.DEFAULT_TOKENS))
            if data.get("ai_engine") in ("off", "local", "claude"):
                keep["ai_engine"] = data["ai_engine"]
            for k in ("name_sep", "client", "location"):
                if isinstance(carry.get(k), str):
                    keep[k] = carry[k]
            if keep:
                L.update_project(pid, **keep)
            L.start_ingest(pid)
            return self.send_json({"id": pid, "moved": moved, **({"warning": "The folders and project were made, but "
                                   "linking to Notion didn't work: " + data["_notion_error"]} if data.get("_notion_error") else {})})
        if p == "/api/projects":
            name = (data.get("name") or "").strip()
            src, dst = (data.get("source") or "").strip(), (data.get("destination") or "").strip()
            if not name or not src:
                return self.send_json({"error": "A project needs a name and a source folder."}, 400)
            if not os.path.isdir(src):
                return self.send_json({"error": f"Can't find the source folder: {src}"}, 400)
            pid, _ = L.create_project(name, src, dst)
            L.start_ingest(pid)
            return self.send_json({"id": pid})

        m = re.match(r"^/api/p/([^/]+)/([\w-]+)(?:/(.+))?$", p)
        if not m:
            return self.send_error(404)
        pid, action, arg = m.groups()
        if not L.project(pid):
            return self.send_json({"error": "No such project"}, 404)
        if action == "clip":
            cid = unquote(arg or "")
            with L.LOCK:
                cat = L.load_cat(pid)
                clip = cat["clips"].get(cid)
                if not clip:
                    return self.send_json({"error": "no such clip"}, 404)
                upd = {k: v for k, v in data.items() if k in REVIEW_KEYS}
                if upd.get("status") and upd["status"] != clip["review"].get("status"):
                    from datetime import datetime
                    clip["review"]["reviewed_at"] = datetime.now().isoformat(timespec="seconds") if upd["status"] != "unreviewed" else ""
                if clip.get("moved_to") and upd.get("status", "ingested") != "ingested":
                    return self.send_json({"error": "This clip is already in the destination. Move it back first."}, 409)
                if not clip.get("moved_to") and upd.get("status") == "ingested":
                    upd.pop("status")
                if upd.get("keywords") is not None:
                    upd["keywords"] = L.normalize(upd["keywords"])
                clip["review"].update(upd)
                if clip["review"]["status"] in L.SELECTED and not clip["review"].get("role"):
                    clip["review"]["role"] = "A-roll"
                L.save_cat(pid, cat)
            return self.send_json(clip["review"])
        if action == "icon":  # use the frame in the player as the project icon, or clear it
            if data.get("clear"):
                return self.send_json(L.clear_icon(pid))
            import base64
            try:
                img = base64.b64decode((data.get("image") or "").split(",")[-1])
            except ValueError:
                img = b""
            r = L.set_icon(pid, data.get("clip", ""), img, data.get("t"))
            return self.send_json(r, 400 if r.get("error") else 200)
        if action == "mode":
            r = L.set_mode(pid, data.get("mode"), data.get("root"))
            return self.send_json(r, 400 if r.get("error") else 200)
        if action == "update":
            if data.get("add_source") and not os.path.isdir(data["add_source"]):
                return self.send_json({"error": "Can't find that folder."}, 400)
            pr = L.update_project(pid, **{k: v for k, v in data.items() if k in ("name", "destination", "add_source", "client", "location", "name_tokens", "name_sep", "mode", "resolve_dir", "meta", "shoot_type", "ai_engine", "folder_episode", "add_source_episode", "episode_date", "autocheck")})
            if data.get("add_source"):
                L.start_ingest(pid)
            return self.send_json(pr)
        if action in ("sync", "sync-settings", "sync-seen", "scene-edit", "sync-resolve", "scene-create"):  # v1.18 two-way Notion sync
            import sync
            if action == "scene-create":
                r = sync.create_scenes(pid, [str(x) for x in data.get("names") or []])
                return self.send_json(r, 400 if r.get("error") and not r.get("made") else 200)
            if action == "sync-resolve":
                r = sync.resolve(pid, data.get("id"), data.get("field"), data.get("keep"), bool(data.get("all")))
                return self.send_json(r, 400 if r.get("error") else 200)
            if action == "scene-edit":
                r = sync.edit_scene(pid, data.get("id"), data.get("fields") or {})
                return self.send_json(r, 400 if r.get("error") else 200)
            if action == "sync":
                return self.send_json(sync.start(pid, full=bool(data.get("full"))))
            if action == "sync-settings":
                return self.send_json(sync.set_settings(pid, data.get("auto"), data.get("every"), data.get("scenes")))
            return self.send_json(sync.seen(pid, data.get("id")))
        if action == "notion":  # link to a Notion Production, refresh, choose the episode, unlink
            import notion
            if arg == "unlink":
                return self.send_json(L.set_notion(pid, None))
            if arg == "episode":
                return self.send_json(L.set_notion_episode(pid, data.get("episode")))
            if arg in ("link", "refresh"):
                prod = data.get("production") if arg == "link" else (L.project(pid).get("notion") or {}).get("production")
                if not prod:
                    return self.send_json({"error": "This project isn't linked to Notion."}, 400)
                try:
                    return self.send_json(L.set_notion(pid, notion.pull(prod)))
                except notion.NotionError as e:
                    return self.send_json({"error": e.friendly})
            return self.send_json({"error": "unknown Notion action"}, 400)
        if action == "scene-set":  # several clips at once, or "Map to" for every clip with an old scene name
            scene = str(data.get("scene") or "").strip()[:80]
            if data.get("from") is not None:
                return self.send_json(L.set_scene(pid, scene, from_name=str(data["from"])))
            return self.send_json(L.set_scene(pid, scene, targets=set(data.get("targets") or [])))
        if action == "episode-set":  # several clips at once: an episode by hand, or "" to go back to automatic
            ep = str(data.get("episode") or "")
            n = 0
            with L.LOCK:
                cat = L.load_cat(pid)
                for cid in set(data.get("targets") or []):
                    c = cat["clips"].get(cid)
                    if c:
                        c["review"]["episode"] = ep
                        n += 1
                L.save_cat(pid, cat)
            return self.send_json({"ok": True, "clips": n})
        if action == "meta-copy":
            values = {k: str(v).strip() for k, v in (data.get("values") or {}).items() if str(v).strip()}
            targets = set(data.get("targets") or [])
            n = 0
            with L.LOCK:
                cat = L.load_cat(pid)
                for cid in targets:
                    c = cat["clips"].get(cid)
                    if c:
                        m = c["review"].get("meta") or {}
                        m.update(values)
                        c["review"]["meta"] = m
                        n += 1
                L.save_cat(pid, cat)
            return self.send_json({"ok": True, "clips": n, "fields": len(values)})
        if action == "faces":
            import faces
            if arg == "scan":
                return self.send_json(faces.start_scan(pid, bool(data.get("redo"))))
            if arg == "groups":
                return self.send_json({"groups": faces.groups_for_ui(pid)})
            if arg == "name":
                person = data.get("person")
                if not person and (data.get("name") or "").strip():
                    person = (L.people_action({"action": "add", "name": data["name"], "project": pid}).get("person") or {}).get("id")
                if not person:
                    return self.send_json({"error": "Type a name first."})
                return self.send_json(faces.name_group(pid, data.get("group"), person))
            if arg == "reject":
                return self.send_json(faces.reject_group(pid, data.get("group")))
            if arg == "confirm":
                return self.send_json(faces.confirm(pid, data.get("clip"), data.get("person")))
            return self.send_json({"error": "unknown faces action"}, 400)
        if action == "describe":
            import tagger
            if arg == "cancel":
                return self.send_json(tagger.cancel(pid))
            if arg == "tidy":
                return self.send_json(tagger.start_tidy(pid, data.get("engine")))
            if arg == "names":  # v1.18: people's first names in the AI title and description
                return self.send_json(tagger.start_names(pid, data.get("engine"), data.get("ids")))
            if arg == "names-info":
                n = len(tagger.names_due(pid))
                return self.send_json({"count": n, "cost": tagger.names_estimate(n), "run": tagger.names_result(pid)})
            if arg == "names-undo":
                return self.send_json(tagger.names_undo(pid, data.get("ids")))
            if arg == "names-close":
                return self.send_json(tagger.names_close(pid))
            if arg == "estimate":
                n = len(tagger.pick_clips(pid, data.get("scope", "untagged"), data.get("ids")))
                return self.send_json({"count": n, "cost": tagger.estimate(n, data.get("model")), "px": tagger.image_size()})
            return self.send_json(tagger.start(pid, data.get("scope", "untagged"), data.get("ids"), data.get("engine")))
        if action == "rescan":
            if data.get("quiet") and L.STATUS.get(pid, {}).get("state") == "running":
                return self.send_json({"ok": True, "busy": True})
            L.start_ingest(pid, include_removed=bool(data.get("include_removed")))
            return self.send_json({"ok": True})
        if action == "import":  # v1.20 Import footage
            import importer as IM
            try:
                if arg == "plan":
                    return self.send_json(IM.plan(pid, data))
                if arg == "start":
                    return self.send_json(IM.start(pid, data))
                if arg == "stop":
                    return self.send_json(IM.stop(pid))
                if arg == "status":
                    return self.send_json(IM.status(pid))
                if arg == "records":
                    return self.send_json({"records": IM.records(pid)})
                if arg == "move-back":
                    return self.send_json(IM.move_back(pid, data.get("id") or ""))
                if arg == "sources":
                    return self.send_json({"sources": IM.sources()})
            except (ValueError, OSError) as e:
                return self.send_json({"error": str(e)})
            return self.send_json({"error": "unknown import action"}, 400)
        if action == "cleanup":  # v1.20: move rejected clips to _Delete, and put them back
            import cleanup as CU
            try:
                if arg == "plan":
                    return self.send_json(CU.plan(pid))
                if arg == "move":
                    ids = data.get("ids")
                    return self.send_json(CU.move(pid, None if ids is None else [str(i) for i in ids]))
                if arg == "status":
                    return self.send_json(CU.status(pid))
                if arg == "put-back":
                    return self.send_json(CU.put_back(pid))
            except (ValueError, OSError) as e:
                return self.send_json({"error": str(e)})
            return self.send_json({"error": "unknown clean-up action"}, 400)
        if action == "remove-clips":  # v1.17: marks them removed; the files are never touched
            return self.send_json(L.remove_clips(pid, [str(i) for i in data.get("ids") or []]))
        if action == "restore-clips":  # ids, or all of them when ids is left out
            ids = data.get("ids")
            return self.send_json(L.restore_clips(pid, None if ids is None else [str(i) for i in ids]))
        if action == "send":  # {"resolve": bool, "notion": bool}; Resolve on by default, as before
            out = {}
            if data.get("resolve", True):
                out = L.send(pid)
                if out.get("error"):
                    return self.send_json(out)
            if data.get("notion"):
                import notion
                if not (L.project(pid) or {}).get("notion"):
                    return self.send_json({**out, "error": "This project isn't linked to Notion."})
                if L.STATUS.get(pid, {}).get("state") == "running":
                    return self.send_json({**out, "error": "The project is busy. Try Notion again when it's finished."})
                out["notion_started"] = bool(notion.start_send(pid).get("ok"))
            if not out:
                return self.send_json({"error": "Turn on Resolve or Notion first."})
            return self.send_json(out)
        if action == "test-export":
            return self.send_json(L.test_export(pid))
        if action == "install-script":  # put the last send's own Resolve script in Workspace › Scripts (asked for by hand)
            import export
            last = ((L.project(pid) or {}).get("sends") or [{}])[-1]
            fl = last.get("files") or {}
            src = fl.get("script") or (os.path.join(fl["folder"], export.SCRIPT_NAME) if fl.get("folder") else "")
            if not os.path.isfile(src):
                return self.send_json({"error": "This send's Resolve script can't be found."})
            with open(src, encoding="utf-8") as fh:
                path = export.install_resolve_script(fh.read(), force=True)
            if not path:
                return self.send_json({"error": "Resolve's Scripts folder couldn't be written."})
            with L.LOCK:
                lib = L.load_lib()
                for pr in lib["projects"]:
                    if pr["id"] == pid and pr.get("sends"):
                        pr["sends"][-1].setdefault("files", {})["script_installed"] = path
                L.save_lib(lib)
            return self.send_json({"ok": True, "path": path})
        if action == "remove":
            return self.send_json(L.remove_project(pid))
        if action == "move-back":
            return self.send_json(L.move_back(pid, unquote(arg or ""), data.get("status", "approved")))
        if action == "undo":
            return self.send_json(L.undo_last(pid))
        self.send_error(404)


RELEASE = "1.20"
SETUP = {"reason": ""}   # "new" or "missing" while the first-run setup page is needed (no library yet)
RESOLVE_DIR = os.path.expanduser("~/Library/Application Support/Blackmagic Design/DaVinci Resolve")


def setup_status():
    """What the first-run setup page shows: the library state and whether Resolve is installed."""
    return {"reason": SETUP["reason"] or None, "library": str(L.LIB), "suggested": L.SUGGESTED,
            "resolve": os.path.isdir(RESOLVE_DIR) or os.path.isdir("/Applications/DaVinci Resolve")}
SERVER = None            # set in main(), so Quit can stop it
BUSY = [0]               # POST requests in progress (Send and friends move files inside one)
BUSY_LOCK = threading.Lock()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--library", help="library folder (default: ../library beside the code folder)")
    a = ap.parse_args()
    if a.library:
        L.LIB = os.path.abspath(a.library)
        os.makedirs(L.LIB, exist_ok=True)
    else:
        L.LIB, SETUP["reason"] = L.find_library()
        if not SETUP["reason"]:
            os.makedirs(L.LIB, exist_ok=True)
    # pick up anything new in each project's source folders, plus missing locations/proxies
    for pr in ([] if SETUP["reason"] else L.load_lib()["projects"]):
        L.start_ingest(pr["id"])
    server = None
    # 8766 is Keyword Generator's port (its Lightroom plug-in only talks to 8766), so never fall back onto it.
    for port in [n for n in range(a.port, a.port + 10) if n != 8766 or a.port == 8766]:
        try:
            server = QuietServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            if port == a.port:
                print(f"Port {port} is busy - probably an older First Assist still running in another "
                      "Terminal window. You can close that window. Using the next free port instead.")
    if not server:
        sys.exit("Couldn't find a free port. Close other First Assist windows and try again.")
    url = f"http://localhost:{server.server_address[1]}"
    print(f"First Assist v{RELEASE} running at {url}")
    print(f"Library: {L.LIB}" if not SETUP["reason"] else
          "No library yet: the first-run setup page will ask where to keep it." if SETUP["reason"] == "new" else
          f"Can't find the library at {L.LIB} (is its drive connected?). The page will ask.")
    print("Leave this window open while you work. Press Ctrl-C to stop.")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    global SERVER
    SERVER = server
    try:
        import tagger
        tagger.preload()   # starting with Local on: load the model in the background
    except Exception:  # noqa: BLE001 - never stop the app starting
        pass
    server.serve_forever()
    # Quit was pressed. Never stop half-way through moving files: wait for any Send, Undo, Move back
    # or New project that is still running (each saves the catalogue when it's done).
    import time
    waited = False
    while True:
        with BUSY_LOCK:
            if BUSY[0] <= 0:
                break
        if not waited:
            print("Quit: waiting for a Send or move to finish first…")
            waited = True
        time.sleep(0.2)
    server.server_close()
    print("First Assist has stopped.")


if __name__ == "__main__":
    main()
