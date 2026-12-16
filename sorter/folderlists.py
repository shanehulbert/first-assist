"""Folder lists for new projects (v1.20): Shane's Everything list, and templates that switch folders off.

The master list is every folder a project could need, each with a fixed code and number. A template never
renumbers anything: it sets each folder to "rule" (follow its include_when), "on" or "off". Templates are only
suggestions: every folder and question is offered in every template, and the person can switch any of them.
(Older saved settings may say "hide": it is read as "off".) DOC_ROWS is the short list used by Documentation
projects made before the full list; it stays only so those projects keep working.

include_when:
  always / optional             on / off unless the template or the person says otherwise
  media=AI, media=camera        the media source (AI-generated, camera or both)
  episodes>1                    more than one episode
  area=<word>                   the Area's name contains the word (area=Research)
  anything else                 a yes/no question in New Project ("platform=Instagram", "uses After Effects" …)

Rows whose path holds "EP01" repeat once per episode (EP01, EP02 …). Turning a folder on turns its parents on.
Nothing here touches the drive except create(), which only ever makes new folders.
"""
import copy
import os
import re

VERSION = 2

# code, path (EP01 stands for every episode), include_when, goes into Resolve, purpose
MASTER = [
    ('01', '01_Project Development', 'always', 'no', 'Planning and pre-production'),
    ('01.01', '01_Project Development/01.01_Mood Boards', 'optional', 'no', 'Project-specific look and feel boards'),
    ('01.02', '01_Project Development/01.02_References', 'always', 'no', 'Visual and research references for this project'),
    ('01.03', '01_Project Development/01.03_Research & Development', 'optional', 'no', 'Tests and experiments'),
    ('01.04', '01_Project Development/01.04_Scripting', 'always', 'no', 'Scripts and treatments'),
    ('01.05', '01_Project Development/01.05_Project Management', 'always', 'no', 'Schedules budgets call sheets notes'),
    ('01.06', '01_Project Development/01.06_Storyboards & Shot Lists', 'optional', 'no', 'Storyboards shot lists scene breakdowns'),
    ('01.07', '01_Project Development/01.07_Autocue', 'presenter-to-camera', 'no', 'Teleprompter scripts'),
    ('01.08', '01_Project Development/01.08_Prompts', 'media=AI', 'no', 'AI prompt drafts and prompt libraries for this project'),
    ('01.09', '01_Project Development/01.09_Locations & Recce', 'media=camera', 'no', 'Location photos and scouting notes'),
    ('02', '02_Media', 'always', 'parent', 'All picture media'),
    ('02.00', '02_Media/00_Shared', 'always', 'yes', 'Media shared across episodes'),
    ('02.00.01', '02_Media/00_Shared/00.01_Characters', 'media=AI', 'no', 'Character reference sheets'),
    ('02.00.02', '02_Media/00_Shared/00.02_Brand & Logos', 'optional', 'yes', 'Logos and brand elements for this project'),
    ('02.00.03', '02_Media/00_Shared/00.03_Recurring Elements', 'episodes>1', 'yes', 'Intros outros bumpers used in every episode'),
    ('02.EP', '02_Media/EP01', 'always', 'parent', 'One per episode'),
    ('02.EP.01', '02_Media/EP01/01_Reference', 'media=AI', 'no', 'AI generation inputs'),
    ('02.EP.01.01', '02_Media/EP01/01_Reference/01.01_Locations', 'media=AI', 'no', ''),
    ('02.EP.01.02', '02_Media/EP01/01_Reference/01.02_Props', 'media=AI', 'no', ''),
    ('02.EP.01.03', '02_Media/EP01/01_Reference/01.03_Alts', 'media=AI', 'no', ''),
    ('02.EP.02', '02_Media/EP01/02_Selects', 'media=AI', 'no', 'Reference images used to generate the video'),
    ('02.EP.03', '02_Media/EP01/03_AI Gen Pipeline', 'media=AI', 'no', 'Staging; never import'),
    ('02.EP.03.01', '02_Media/EP01/03_AI Gen Pipeline/03.01_720 Gen', 'media=AI', 'no', ''),
    ('02.EP.03.02', '02_Media/EP01/03_AI Gen Pipeline/03.02_1080 Upscale', 'media=AI', 'no', ''),
    ('02.EP.03.03', '02_Media/EP01/03_AI Gen Pipeline/03.03_4K Upscale', 'media=AI', 'no', ''),
    ('02.EP.04', '02_Media/EP01/04_Clips', 'media=AI', 'yes', 'Promoted final AI clips; flat'),
    ('02.EP.05', '02_Media/EP01/05_Footage', 'media=camera', 'yes', 'Camera originals; never renamed after import'),
    ('02.EP.06', '02_Media/EP01/06_Production Sound', 'separate sound recorder', 'yes', 'Separately recorded location audio'),
    ('02.EP.07', '02_Media/EP01/07_Screen Recordings', 'screencasts', 'yes', 'Screencasts and software demos'),
    ('02.EP.08', '02_Media/EP01/08_Stills', 'optional', 'yes', 'Photos and stills used in the edit'),
    ('02.EP.09', '02_Media/EP01/09_Archival & Stock', 'optional', 'yes', 'Licensed stock and archival footage'),
    ('02.EP.10', '02_Media/EP01/10_Proxies', 'optional', 'no', 'Proxy or optimised media if made outside Resolve'),
    ('03', '03_Project Audio', 'always', 'parent', 'Project-specific audio only (libraries stay in 90 Collections)'),
    ('03.01', '03_Project Audio/03.01_Voice Over', 'always', 'yes', 'Narration and VO'),
    ('03.02', '03_Project Audio/03.02_Mix & Stems', 'always', 'no', 'Exports out of Fairlight'),
    ('03.03', '03_Project Audio/03.03_Music', 'optional', 'yes', 'Music licensed or composed for this project'),
    ('03.04', '03_Project Audio/03.04_SFX', 'optional', 'yes', 'Project-specific SFX (not library)'),
    ('03.05', '03_Project Audio/03.05_ADR & Pickups', 'optional', 'yes', 'Re-recorded dialogue'),
    ('03.06', '03_Project Audio/03.06_Audio Description', 'accessibility', 'yes', 'Accessibility narration track'),
    ('04', '04_Graphics & VFX', 'always', 'parent', 'Graphics titles effects'),
    ('04.01', '04_Graphics & VFX/04.01_Photoshop Edits', 'optional', 'yes', ''),
    ('04.02', '04_Graphics & VFX/04.02_After Effects', 'uses After Effects', 'parent', ''),
    ('04.02.01', '04_Graphics & VFX/04.02_After Effects/04.02.01_Projects', 'uses After Effects', 'no', ''),
    ('04.02.02', '04_Graphics & VFX/04.02_After Effects/04.02.02_Assets', 'uses After Effects', 'no', ''),
    ('04.02.03', '04_Graphics & VFX/04.02_After Effects/04.02.03_Renders', 'uses After Effects', 'yes', 'AE renders that go into Resolve'),
    ('04.03', '04_Graphics & VFX/04.03_VFX', 'optional', 'parent', 'Fusion and VFX'),
    ('04.03.01', '04_Graphics & VFX/04.03_VFX/04.03.01_Plates', 'optional', 'no', 'Source plates sent to VFX'),
    ('04.03.02', '04_Graphics & VFX/04.03_VFX/04.03.02_Renders', 'optional', 'yes', 'Finished VFX shots'),
    ('04.04', '04_Graphics & VFX/04.04_Animations', 'optional', 'yes', 'Motion graphics and animation'),
    ('04.05', '04_Graphics & VFX/04.05_Titles & Credits', 'always', 'yes', 'Title cards and end credits'),
    ('04.06', '04_Graphics & VFX/04.06_Slates', 'always', 'yes', 'Slates incl. GEN AI disclosure slates'),
    ('04.07', '04_Graphics & VFX/04.07_Lower Thirds', 'optional', 'yes', 'Name supers and captions in picture'),
    ('05', '05_Deliverables', 'always', 'no', 'Everything exported out'),
    ('05.EP.01', '05_Deliverables/EP01/05.01_Production Masters', 'always', 'no', 'PictureLock masters; always'),
    ('05.EP.02', '05_Deliverables/EP01/05.02_Instagram Reels', 'platform=Instagram', 'no', 'Portrait social cuts'),
    ('05.EP.03', '05_Deliverables/EP01/05.03_Web Streaming', 'platform=Web', 'no', 'YouTube Vimeo web'),
    ('05.EP.04', '05_Deliverables/EP01/05.04_RMIT Canvas', 'platform=RMIT Canvas', 'no', 'LMS versions'),
    ('05.EP.05', '05_Deliverables/EP01/05.05_Festival & Gallery', 'platform=Festival/Gallery', 'no', 'Festival screeners gallery playback files DCP'),
    ('05.EP.06', '05_Deliverables/EP01/05.06_Review Cuts', 'optional', 'no', 'Work-in-progress cuts for feedback'),
    ('05.EP.07', '05_Deliverables/EP01/05.07_Subtitles & Captions', 'always', 'no', 'SRT/VTT caption files and transcripts'),
    ('05.EP.08', '05_Deliverables/EP01/05.08_QC Reports', 'optional', 'no', 'Quality-control notes before delivery'),
    ('06', '06_Packaging', 'optional', 'no', 'Promotion and presentation of the work'),
    ('06.01', '06_Packaging/06.01_Thumbnails', 'optional', 'no', ''),
    ('06.02', '06_Packaging/06.02_Trailers & Teasers', 'optional', 'no', 'Promo cuts (edited from this project)'),
    ('06.03', '06_Packaging/06.03_Posters & Key Art', 'optional', 'no', ''),
    ('06.04', '06_Packaging/06.04_Stills & Frame Grabs', 'optional', 'no', 'Publicity stills'),
    ('06.05', '06_Packaging/06.05_Press Kit', 'optional', 'no', 'Synopsis bio artist statement EPK'),
    ('07', '07_Edit Project', 'always', 'no', 'Edit project files (not media)'),
    ('07.01', '07_Edit Project/07.01_Resolve Backups', 'always', 'no', '.drp exports'),
    ('07.02', '07_Edit Project/07.02_Timeline Exports', 'optional', 'no', '.drt XML AAF EDL'),
    ('07.03', '07_Edit Project/07.03_Premiere Projects', 'uses Premiere', 'no', ''),
    ('07.04', '07_Edit Project/07.04_Other Projects', 'optional', 'no', 'ScreenFlow Avid CapCut'),
    ('08', '08_Rights & Provenance', 'public-facing work', 'no', 'Proof you can use everything'),
    ('08.01', '08_Rights & Provenance/08.01_Licences', 'public-facing work', 'no', 'Music SFX stock font licences'),
    ('08.02', '08_Rights & Provenance/08.02_Releases & Consents', 'people on camera', 'no', 'Talent location and participant releases'),
    ('08.03', '08_Rights & Provenance/08.03_GEN AI Disclosure & Logs', 'media=AI', 'no', 'Model versions seeds generation logs disclosure'),
    ('08.04', '08_Rights & Provenance/08.04_Credits & Attribution', 'public-facing work', 'no', 'Filled-in credits template'),
    ('08.05', '08_Rights & Provenance/08.05_Music Cue Sheets', 'festival or broadcast', 'no', ''),
    ('08.06', '08_Rights & Provenance/08.06_Ethics & Approvals', 'area=Research', 'no', 'Research ethics approvals'),
    ('08.07', '08_Rights & Provenance/08.07_Contracts & Agreements', 'optional', 'no', 'Commissions collaborator and funder agreements'),
]

DOC_ROWS = [
    ("01", "01_Footage", "always", "parent", "The documentation footage"),
    ("01.01", "01_Footage/Landscape", "always", "yes", "The documentation footage"),
    ("01.02", "01_Footage/Portrait", "always", "yes", "Shot separately for Instagram"),
    ("02", "02_Project", "always", "no", "Edit project files, ScreenFlow, stills, screenshots"),
    ("03", "03_Deliverables", "always", "no", "Everything exported out"),
    ("03.01", "03_Deliverables/Master", "always", "no", ""),
    ("03.02", "03_Deliverables/Vimeo", "always", "no", ""),
    ("03.03", "03_Deliverables/Instagram Reels", "always", "no", ""),
]

# The yes/no questions New Project asks, by include_when (any other rule in an edited list is asked as written)
QUESTIONS = {
    "platform=Instagram": ("Instagram Reels", "platform"), "platform=Web": ("Web Streaming", "platform"),
    "platform=RMIT Canvas": ("RMIT Canvas", "platform"), "platform=Festival/Gallery": ("Festival & Gallery", "platform"),
    "uses After Effects": ("After Effects", "has"), "uses Premiere": ("Premiere", "has"),
    "presenter-to-camera": ("Presenter to camera", "has"), "separate sound recorder": ("Separate sound recorder", "has"),
    "screencasts": ("Screen recordings", "has"), "accessibility": ("Accessibility audio and captions", "has"),
    "public-facing work": ("Public-facing work", "has"), "people on camera": ("People on camera", "has"),
    "festival or broadcast": ("Festival or broadcast", "has"),
}
AUTO = ("always", "optional", "media=AI", "media=camera", "episodes>1")

FOOTAGE = ["02.EP.04", "02.EP.05", "02.EP.07", "02.EP.09"]  # what First Assist scans for clips
RESOLVE = "07.02"  # 07_Edit Project/07.02_Timeline Exports: where Send puts the Resolve files (always made)


def _rows(raw):
    return [{"code": c, "path": p, "when": w, "resolve": r, "purpose": u} for c, p, w, r, u in raw]


def _set(on=(), off=()):
    s = {c: "on" for c in on}
    s.update({c: "off" for c in off})
    return s


_AI = [c for c, p, w, r, u in MASTER if w == "media=AI"]
_AE = ["04.02", "04.02.01", "04.02.02", "04.02.03"]
_LOOK = ["01.01", "01.03", "04.01", "04.03", "06", "06.01"]  # in all of Shane's examples, though "optional"

_DOC_OFF = ["01", "01.02", "01.04", "01.05", "01.09", "02.00", "03", "03.01", "03.02", "04", "04.05", "04.06", "05.EP.07"]

def _tpl(k, name, st):
    return {"id": k, "kind": "list", "name": name, "version": VERSION, "rows": _rows(MASTER), "footage": FOOTAGE,
            "resolve": RESOLVE, "set": st}

# Suggestions only. Folders that follow the media source or the number of episodes are left to their rule.
DEFAULTS = {
    "studio": _tpl("studio", "Studio", _set(on=_LOOK + ["05.EP.02", "05.EP.03"])),
    "edu": _tpl("edu", "Educational", _set(on=_LOOK + ["05.EP.02", "05.EP.03", "05.EP.04"],
                                           off=["03.05", "05.EP.08", "06.03", "06.05"])),
    "family": _tpl("family", "Family", _set(on=_LOOK + ["05.EP.03"],
                                            off=["01.04", "01.05", "03.05", "04.07", "05.EP.07", "05.EP.08", "06.02",
                                                 "06.03", "06.05"])),
    "doc": _tpl("doc", "Documentation", _set(on=["05.EP.02", "05.EP.03"], off=_DOC_OFF)),
}
ORDER = ("studio", "edu", "family", "doc")


def all_templates(settings):
    """Built-in lists, with Shane's saved changes (settings["folder_lists"][id]["set"] / ["name"]) on top."""
    saved = settings.get("folder_lists") if isinstance(settings.get("folder_lists"), dict) else {}
    out = copy.deepcopy(DEFAULTS)
    for k, v in saved.items():
        if k in out and isinstance(v, dict):
            if isinstance(v.get("set"), dict):
                out[k]["set"] = {c: ("off" if m == "hide" else m) for c, m in v["set"].items()}
            if v.get("name"):
                out[k]["name"] = v["name"]
    return out


def area_template(settings, area):
    """Which template an Area uses: the one chosen in Settings, else a guess from its name."""
    chosen = (settings.get("area_templates") or {}).get(area)
    if chosen in DEFAULTS or chosen == "none":  # "none": not an Area for projects (01 Resolve Support, 90 Collections)
        return chosen
    a = (area or "").lower()
    return "doc" if "document" in a else "edu" if "educat" in a else "family" if "family" in a else "studio"


def areas(base):
    """The numbered folders in the base location (02 Studio Video …): the Areas. Read only."""
    return areas_and_problem(base)[0]


def areas_and_problem(base):
    """(Areas, why they couldn't be read). macOS can refuse an app opened from the Dock access to an external drive."""
    try:
        names = os.listdir(base)
    except PermissionError as e:
        return [], (f"macOS isn't letting First Assist read {base} ({e.strerror}). In System Settings › Privacy & "
                    "Security › Files & Folders, turn on Removable Volumes for First Assist (or Python). If neither "
                    "is listed, add First Assist under Full Disk Access with +. Then Quit First Assist and open it again.")
    except OSError as e:
        return [], f"Can't read {base}: {e.strerror or e}."
    found = sorted(d for d in names if re.match(r"\d{2} ", d) and os.path.isdir(os.path.join(base, d)))
    return found, ("" if found else f"No numbered folders (like “02 Studio Video”) in {base}.")


# ---------- answers → which folders are on ----------
def clean(name):
    name = re.sub(r"[/:\x00-\x1f]", "-", str(name or "")).strip()
    return name.lstrip(".").strip()


def parent(code):
    return code.rsplit(".", 1)[0] if "." in code else None


def answers(tpl, a):
    """Fill in defaults for what New Project sends."""
    a = dict(a or {})
    light = bool(tpl.get("light"))
    a["media"] = a.get("media") if a.get("media") in ("ai", "camera", "both") else "camera"
    eps = a.get("episodes")
    if isinstance(eps, list) and eps and not light:
        a["episodes"] = [{"name": clean(e.get("name")) or ep_name(e.get("num"), i), "notion": e.get("notion", "")}
                         for i, e in enumerate(eps)]
    else:
        n = 0 if light else max(1, min(99, int(a.get("eps") or 1)))
        a["episodes"] = [{"name": ep_name(None, i), "notion": ""} for i in range(n)]
    q = dict(a.get("q") or {})
    for rule in questions(tpl):
        if rule not in q:
            q[rule] = question_default(tpl, rule)
    a["q"] = {k: bool(v) for k, v in q.items()}
    a["me"] = {k: bool(v) for k, v in (a.get("me") or {}).items()}
    a["area"] = a.get("area") or ""
    return a


def ep_name(num, i):
    if isinstance(num, int):
        return f"EP{num:02d}"
    if num not in (None, ""):
        return f"EP{num}"
    return f"EP{i + 1:02d}"


def questions(tpl):
    """The yes/no rules this template asks about, in list order."""
    seen = []
    for r in tpl["rows"]:
        w = r["when"]
        if w in AUTO or w.startswith("area=") or w in seen:
            continue
        seen.append(w)
    return seen


def _rule_has_on(tpl, rule, question):
    """For a question, "off" only counts when another folder of it is "on" (else the question would make nothing)."""
    return not question or any(tpl.get("set", {}).get(r["code"]) == "on" for r in tpl["rows"] if r["when"] == rule)


def set_from(tpl, a):
    """Settings for a template that reproduce what New Project shows now (Save as the template)."""
    a = answers(tpl, a)
    st = state(tpl, a)
    out = {}
    for r in tpl["rows"]:
        c, w = r["code"], r["when"]
        on = st.get(c) is True
        if w in ("always", "optional"):
            if on != (w == "always"):
                out[c] = "on" if on else "off"
        elif w in AUTO or w.startswith("area="):
            if rule_on(w, a) and not on:
                out[c] = "off"
        elif a["q"].get(w):
            out[c] = "on" if on else "off"
    for w in {r["when"] for r in tpl["rows"]}:  # a question with every folder off: leave it off by default
        if w not in AUTO and not any(out.get(r["code"]) == "on" for r in tpl["rows"] if r["when"] == w):
            for r in tpl["rows"]:
                if r["when"] == w:
                    out.pop(r["code"], None)
    return out


def question_default(tpl, rule):
    """A question starts on when the template sets any of its folders to On."""
    return any(tpl.get("set", {}).get(r["code"]) == "on" for r in tpl["rows"] if r["when"] == rule)


def rule_on(rule, a):
    if rule == "always":
        return True
    if rule == "optional":
        return False
    if rule == "media=AI":
        return a["media"] in ("ai", "both")
    if rule == "media=camera":
        return a["media"] in ("camera", "both")
    if rule == "episodes>1":
        return len(a["episodes"]) > 1
    if rule.startswith("area="):
        return rule[5:].lower() in a["area"].lower()
    return bool(a["q"].get(rule))


def state(tpl, a):
    """{code: True | False | "hide"}: what will be made. The person's own switches win, then the template, then
    the rule. The Resolve folder is always on, and a folder that's on turns its parents on."""
    st = {}
    for r in tpl["rows"]:
        c, w, mode = r["code"], r["when"], tpl.get("set", {}).get(r["code"], "rule")
        if mode == "hide":  # older templates: not offered there (a project made then keeps it)
            st[c] = "hide"
            continue
        if c in a["me"]:
            st[c] = a["me"][c]
        elif w in ("always", "optional") and mode in ("on", "off"):
            st[c] = mode == "on"
        else:  # a rule's folders follow the rule; a template "off" keeps one off even then (see set_from)
            st[c] = rule_on(w, a) and not (mode == "off" and _rule_has_on(tpl, w, w not in AUTO))
    if tpl.get("resolve") in st:
        st[tpl["resolve"]] = True
    for c in list(st):
        if st[c] is True:
            p = parent(c)
            while p:
                if st.get(p) is False or st.get(p) == "hide":
                    st[p] = True
                p = parent(p)
    return st


# ---------- the folder list ----------
def build(tpl, a, name, st=None, only_eps=None):
    """Ordered folders to make: [{path: [project, …], code, ep, footage, role}]. Episode rows repeat per episode,
    grouped so that EP01's folders come before EP02's."""
    a = answers(tpl, a)
    st = st or state(tpl, a)
    rows = [r for r in tpl["rows"] if st.get(r["code"]) is True]
    eps = a["episodes"]
    foot = set(tpl.get("footage") or [])
    out = [{"path": [clean(name) or "Project name"], "code": "", "role": "production", "footage": False}]

    def emit(r, ep):
        parts = r["path"].split("/")
        if ep is not None:
            parts = [ep["name"] if x == "EP01" else x for x in parts]
        have = {tuple(x["path"]) for x in out}
        for k in range(1, len(parts)):  # a folder the list has no row for (05_Deliverables/EP01): make it too
            mid = out[0]["path"] + parts[:k]
            if tuple(mid) not in have:
                extra = {"path": mid, "code": "", "footage": False, "ep": ep["name"] if ep else ""}
                if ep is not None and parts[k - 1] == ep["name"]:
                    extra["role"] = "episode"
                out.append(extra)
                have.add(tuple(mid))
        row = {"path": out[0]["path"] + parts, "code": r["code"], "footage": r["code"] in foot, "ep": ep["name"] if ep else ""}
        if r["code"] == tpl.get("resolve"):
            row["role"] = "resolve_import"
        elif ep is not None and parts[-1] == ep["name"]:
            row["role"] = "episode"
            if ep.get("notion"):
                row["notion"] = ep["notion"]
        out.append(row)

    i = 0
    while i < len(rows):
        r = rows[i]
        if "EP01" not in r["path"].split("/"):
            if only_eps is None:
                emit(r, None)
            i += 1
            continue
        j = i
        while j < len(rows) and "EP01" in rows[j]["path"].split("/"):
            j += 1
        for ep in eps:
            if only_eps is None or ep["name"] in only_eps:
                for r2 in rows[i:j]:
                    emit(r2, ep)
        i = j
    return out


def preview(tpl, a, location=""):
    """What New Project shows: every folder of the template with its state, the questions, and whether it can be made."""
    a = answers(tpl, a)
    st = state(tpl, a)
    rows = build(tpl, a, a.get("name", ""), st)
    name = rows[0]["path"][0]
    full = os.path.join(location, name) if location else name
    status = {"ok": True, "why": ""}
    if not location:
        status = {"ok": False, "why": "Choose where to make the project."}
    elif not os.path.isdir(location):
        status = {"ok": False, "missing": True, "why": f"Can't find {location}. If it's on a drive, check the drive is connected."}
    elif os.path.exists(full):
        status = {"ok": False, "exists": True, "why": f"There's already a folder called “{name}” there. Nothing will be changed: choose another name or location."}
    elif not clean(a.get("name")):
        status = {"ok": False, "why": "Type a project name."}
    foot = set(tpl.get("footage") or [])
    shown = [r for r in tpl["rows"] if st[r["code"]] != "hide"]
    eps = [e["name"] for e in a["episodes"]] or ["EP01"]

    def item(r, ep):
        parts = [ep if (ep and x == "EP01") else x for x in r["path"].split("/")]
        return {"code": r["code"], "name": parts[-1], "path": "/".join(parts), "depth": len(parts) - 1, "when": r["when"],
                "resolve": r["resolve"], "purpose": r["purpose"], "on": st[r["code"]], "ep": ep or "",
                "footage": r["code"] in foot, "me": r["code"] in a["me"], "fixed": r["code"] == tpl.get("resolve")}

    lst, i = [], 0
    while i < len(shown):
        if "EP01" not in shown[i]["path"].split("/"):
            lst.append(item(shown[i], None))
            i += 1
            continue
        j = i
        while j < len(shown) and "EP01" in shown[j]["path"].split("/"):
            j += 1
        for ep in eps:
            for r in shown[i:j]:
                parts = r["path"].split("/")
                k = parts.index("EP01")
                head = "/".join(parts[:k] + [ep])
                if k < len(parts) - 1 and not any(x["path"] == head for x in lst):  # 05_Deliverables/EP02: no row of its own
                    lst.append({"code": "", "name": ep, "path": head, "depth": k, "when": "", "resolve": "", "purpose": "",
                                "on": True, "ep": ep, "footage": False, "me": False, "fixed": True, "head": True})
                lst.append(item(r, ep))
        i = j
    qs = [{"rule": w, "label": QUESTIONS.get(w, (w, "has"))[0], "group": QUESTIONS.get(w, (w, "has"))[1],
           "on": a["q"].get(w, False)} for w in questions(tpl)]
    return {"list": lst, "questions": qs, "count": len(rows) - 1, "full": full, "name": name, "status": status,
            "episodes": [e["name"] for e in a["episodes"]], "light": bool(tpl.get("light")), "template": tpl["name"]}


def create(tpl, a, location):
    """Make the project folder and its folders. Only ever makes new folders; stops if the project folder exists."""
    pv = preview(tpl, a, location)
    if not pv["status"]["ok"]:
        return {"error": pv["status"]["why"]}
    a = answers(tpl, a)
    rows = build(tpl, a, a.get("name", ""))
    root = os.path.join(location, rows[0]["path"][0])
    try:
        os.mkdir(root)
    except FileExistsError:
        return {"error": f"There's already a folder called “{rows[0]['path'][0]}” there. Nothing was changed."}
    except PermissionError:
        return {"error": f"macOS didn't let First Assist make folders in {location}. On an external drive, start First "
                         "Assist with “Open First Assist.command” (in its folder) instead of the Dock, then try again. "
                         "Nothing was made."}
    except OSError as e:
        return {"error": f"Couldn't make the project folder: {e.strerror}."}
    for r in rows:
        r["abs"] = os.path.join(location, *r["path"])
        if r is not rows[0]:
            os.makedirs(r["abs"], exist_ok=True)
    return {"root": root, "rows": rows}


def short(name):
    """05_Footage → Footage, 01.02_Props → Props."""
    return re.sub(r"^[\d.]+_?\s*", "", name) or name


def folder_map(tpl, a, rows):
    """What a new project stores about its folders. The template is copied in, so later edits to the template
    never change an existing project."""
    a = answers(tpl, a)
    root = rows[0]["abs"]
    roles = {"production": root}
    eps, units = [], []
    for r in rows:
        if r.get("role") == "resolve_import":
            roles["resolve_import"] = r["abs"]
        elif r.get("role") == "episode" and r["path"][-2] == "02_Media":
            eps.append({"name": r["ep"], "path": r["abs"], **({"notion": r["notion"]} if r.get("notion") else {})})
        if r["code"] == "02":
            roles["content"] = r["abs"]
        if r["code"] == "05":
            roles["deliverables"] = r["abs"]
        if r.get("footage"):
            units.append({"name": (r["ep"] + " " if r["ep"] else "") + short(r["path"][-1]), "path": r["abs"],
                          "episode": r["ep"], "rushes": "", "selects": ""})
    st = state(tpl, a)
    keep = {k: a[k] for k in ("media", "q", "me", "area")}
    return {"kind": "list", "template": tpl["id"], "type": tpl["id"], "version": VERSION, "tpl": copy.deepcopy(tpl),
            "answers": keep, "state": st, "root": root, "roles": roles, "episodes": eps, "units": units,
            "made": [r["abs"] for r in rows], "managed": False, "multi": len(eps) > 1, "unit": None, "addons": []}
