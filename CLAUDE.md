# First Assist: notes for Claude

First Assist (called Ingest Sorter until 23 November 2026) is a local macOS app that sorts, tags, rates and approves video footage before the edit, then sends the selects to DaVinci Resolve. The owner is Shane Hulbert (GitHub: shanehulbert). Explain changes in plain language, by what will be seen on screen, not by what changed in the code.

## How to work here

- **Read the code before changing it.** `sorter/static/index.html` is one large single-page app with dense, one-line functions. Search for the function, read it, then make a small exact edit.
- **Small changes, one at a time.** Commit after each working change with a plain-language message.
- After Shane confirms a change works, commit and push it to GitHub. Never push untested changes.
- **Say what was tested and what wasn't.** If you could not see it on screen or run it in Resolve, say so.
- **Never touch footage.** Don't move, rename or delete anything on the Video Drive or in a footage folder. Test with copies or generated clips in a temp folder. (The app itself moves footage only when Shane chooses to: Import's Move, and Move rejected clips to _Delete. It never deletes.)
- **Never commit personal data.** The library (projects, people, faces, API key) lives outside this folder, in `../library`. Keep real names and personal paths out of code, examples and docs.
- **Restart rule:** Python changes need the app restarted. Changes to `index.html` only need a browser refresh. Tell him which applies.

## Layout

```
Open First Assist.command   backup launcher in Terminal: runs sorter/server.py, opens http://localhost:8765
tools/make_app.sh            builds First Assist.app (default /Applications): starts the server in the background, opens a tab
tools/launch.sh              the app's launcher script (copied into the app by make_app.sh, and by the release build)
tools/make_release.sh        builds the free download, dist/First-Assist-<version>.dmg, from a tag
branding/                    the studio icon artwork (app icon 1024, tiles); sorter/static/icons/ holds the browser-tab copies
Check Setup.command          runs sorter/check_setup.py
sorter/server.py             HTTP server (Python standard library only), all /api routes
sorter/library.py            library.json, catalogues, projects, ingest pipeline, Send, vocabulary, people
sorter/export.py             effective() values, metadata, CSV, FCPXML, the generated Resolve Lua script
sorter/tagger.py             AI describer: Ollama (local) and Claude API
sorter/notion.py             optional Notion link: token, reading Productions/scenes, label tables, schema, Send to Notion
sorter/faces.py              people recognition (OpenCV YuNet + SFace)
sorter/ingest.py             ffprobe/ffmpeg, Sony XML, ExifTool
sorter/motion.py             camera-movement measurement (OpenCV)
sorter/dashboard.py          numbers for the Dashboard tab
sorter/static/index.html     the whole front end (HTML, CSS, JS in one file)
resolve-tests/               small Lua scripts for checking what Resolve scripting allows
docs/REFERENCE.md            detailed feature notes, by version
```

No build step and no third-party Python packages are required. `opencv-python-headless` and `numpy` are optional (movement and people). ffmpeg and ffprobe are required. ExifTool and Ollama are optional.

Run it: `python3 sorter/server.py` (options: `--port`, `--no-browser`, `--library <folder>`).
Test against a throwaway library: `python3 sorter/server.py --port 8799 --no-browser --library /tmp/testlib`.
If 8765 is busy the server falls back to the next free port, but never 8766 (Keyword Generator's; its Lightroom
plug-in only talks to 8766).

**Mac launcher (Stage 3, Nov 2026; same shape as Keyword Generator's).** `tools/make_app.sh` builds a small bundle
(Info.plist, a bash `launch` script, an .icns made with sips + iconutil, ad-hoc signed). The launch script has this
folder's path baked in, so rebuild after moving it. It checks `/api/version` on 8765 (`"app"` first-assist, or the
old footage-sorter → just `open` the URL), alerts if another program holds the port (so the app never ends up on a
fallback port), else starts `/usr/bin/python3 sorter/server.py --port 8765 --no-browser` with nohup (log:
`library/first-assist.log`), waits up to 15 s and opens the URL. **On Apple silicon it starts Python with
`arch -arm64`** (from Finder/the Dock the script can run under Rosetta, and the arm64 OpenCV/NumPy then fail to load;
`LSRequiresNativeExecution` is set too). `FA_APP_PORT` / `FA_APP_LIBRARY` exist only to build test copies.
**Quit** (foot of the section bar, and Settings › App) asks once, and again if a project's status is running; it POSTs `/api/quit` (refused
if the Origin isn't localhost). The server shuts down after replying, then **waits for every POST still in progress**
(`BUSY` counter: Send, Undo, Move back and New project move files inside one request) before exiting, so a move is
never cut off half-way. Background threads (scan, previews, AI, faces) just stop. The page shows “has stopped” and
reloads itself when the app is back (the status poll also shows that page if the server disappears).

## Naming presets, two-digit days, per-project AI (v1.15)

- `project["shoot_type"]`: `scripted` / `unscripted` / `custom`. Presets live in `export.PRESETS`; `export.shoot_type_of()`
  gives the saved type, else a preset whose tokens match exactly, else custom. Saving `name_tokens` without a
  `shoot_type` makes it custom. New projects default to Unscripted. Never change an existing project's tokens.
- Day labels: `export.day_label()` / `shoot_days()` is the only rule (D01, three digits past 99 days); `tagger` uses it;
  `dayLabel` in index.html mirrors it.
  v1.20: a clip in a `Day_NN` folder takes that number (`export.clip_day`, `dayOf` in index.html), and a project with
  `project["days"]` numbers dates by those days, so D03 always means Day_03 (Day_00 → D00). Other projects: unchanged.
- With a Notion scene, the Scene token is the plain Notion name and SC# the code (no doubling).
- `project["ai_engine"]` (off/local/claude) overrides `settings.ai_engine` for that project: `library.project_engine()`
  in Python, `engOf()` in the front end. Model choice and keys stay app-wide in Settings › AI describer.
- New Project: Linked Media first and the default.

## Episodes and footage folders (v1.16)

- **One First Assist project = one Notion Production**, all its episodes. Each clip has its own episode,
  `export.clip_episode()` (mirrored by `epOf()` in index.html), first match wins: `review.episode` (by hand; "" =
  automatic) → its Notion scene when that scene is in exactly one episode → its folder's episode
  (`project["folder_episodes"]`, folder path → episode ID) → the episode it was last sent to Notion with
  (`clip["notion"]["episode"]`) → none. `effective()` gives `episode`, `episode_from`, `folder`.
- The project's episode view (`link["episode"]`; v1.17: set by the **Episode bar** above the clips, no longer the Notion card) is only a view filter: it narrows the Clips tab and the scene
  picker (`notion_scenes()`); a clip's scene is always matched against **all** scenes (`notion_scenes(every=True)`,
  `findScene` in the front end). New links start on All episodes. It never affects Send.
- Send: each Production Assets record gets its clip's own episode; Resolve gets the clip's Episode # / Episode Name
  (`episode_meta`), no longer the project's. Each episode with sent clips gets its first clip as its Still when empty.
- A clip's folder is the `project["sources"]` entry containing its `src_dir` (`folder_of()`); `src_dir` survives
  Managed Media moves. Folder dots (`FOLDER_COLOURS`: greys and muted tones, never purple, orange or status colours)
  and the Folder filter show only with more than one folder. Folder clip-name token: `folder`.
- Dashboard (one project): By episode and By folder (clips, approved, sent).
- Unlinked projects have no episodes; with one folder they look exactly as before.

## Where the library is, and first-run setup (v1.19, in progress)
- `library.find_library()` at start-up: a library beside the code folder (`../library`) always wins, so a git copy works as before. Otherwise the library chosen on first run, saved in `~/Library/Application Support/First Assist/settings.json` (`FA_CONFIG_DIR` overrides the folder, for tests). `--library` skips all this.
- No library yet ("new") or the saved one can't be found ("missing", usually a drive that isn't connected): the server runs in setup mode (`SETUP` in server.py) and refuses every other `/api/` call with 409 until `/api/setup/library` succeeds. Nothing is created until then.
- The page shows the first-run setup (`#fsu`, `runSetup()` in index.html): library, AI, Notion, Resolve, Ready. Each step uses the normal endpoints. When a missing library comes back, it skips straight to the app.
- `choose_library()` won't use a folder inside an app bundle, makes a `First Assist Library` folder inside a chosen folder that already holds other things, and checks it can write there.
- **One launcher, two kinds of app** (`tools/launch.sh`, v1.19). If `Contents/Resources/app/sorter/server.py` exists it is the self-contained download: its own Python in `Contents/Resources/python`, ffmpeg/ffprobe in `Contents/Resources/app/bin` (ingest's `find_tool` already looks in `bin/` beside `sorter/` first), no `--library` (first-run setup decides), log in `~/Library/Logs/First Assist/first-assist.log`, and `PYTHONDONTWRITEBYTECODE` so nothing is written into the signed app. Otherwise it reads `Contents/Resources/dev.conf` (written by `make_app.sh`: code folder, port, library) and runs as before with `/usr/bin/python3 --library ../library`. `FA_TEST_PORT` / `FA_TEST_OPEN` exist only to test a built download from Terminal.
- **The download** (`tools/make_release.sh <tag>`; `FA_RELEASE_TEST=1 … HEAD` for a test build named `-test-<commit>`). Code from `git archive` of the tag; the app shell from that tag's `make_app.sh` (then `dev.conf` removed, bundle ID `io.github.shanehulbert.first-assist`, macOS 13 minimum because of OpenCV's wheel). Pinned and SHA-256-checked: python-build-standalone 3.12 (arm64), NumPy, opencv-python-headless 5.0 (the major tested here; 5.1 needs macOS 15). ffmpeg/ffprobe are built from ffmpeg.org source as **LGPL** (`--disable-autodetect`, VideoToolbox, no `--enable-gpl`; the script stops if GPL, no `h264_videotoolbox`, or any non-Apple library), with `FFMPEG-LICENSE.txt` and `FFMPEG-SOURCE.txt` in `bin/`; attach the ffmpeg source tarball to each GitHub Release. Python files are compiled with `--invalidation-mode unchecked-hash`, so copying the app (which changes file dates) never makes Python rewrite them and break the ad-hoc signature. Every Mach-O is signed ad hoc, then the app. The .dmg has the app, an Applications link and "How to open First Assist.txt" (Gatekeeper steps for macOS 13–14 and 15+). Downloads and the ffmpeg build are cached in `~/Library/Caches/First Assist Release` (first build about 3 minutes, then about 25 s). Output in `dist/` (ignored by git). About 110 MB.

## Folder templates from the Everything list (v1.20, in progress on `v1.20-templates`)
- `sorter/folderlists.py`: the master list (80 numbered folders, `MASTER`, from Shane's Master Folder List CSV). Every template (studio, edu, family, doc) is the full list with suggestions only: each folder is rule/on/off, nothing is hidden (old "hide" reads as off), and numbers never change, so an off folder leaves a gap. For rule folders, "off" keeps a folder off even when its rule applies (for a question, only if another of its folders is "on"). New Project's "Save as the template" uses `folderlists.set_from`. Rows with `EP01` repeat per episode (02_Media and 05_Deliverables). Footage folders 02.EP.04/05/07/09; Resolve files 07.02. `DOC_ROWS` and `light` remain only for Documentation projects made before the full list.
- Saved edits live in `settings.folder_lists[id]` (`library.save_folder_list`). New Project has template buttons and a folder with Choose… (`settings.last_location[template]`, `last_template`); Areas were dropped on 16 Dec 2026 because the Dock app's launcher is a bash script, so macOS checks /bin/bash for Removable Volumes access and won't let it list or write an external drive. `Open First Assist.command` (Terminal) works; a compiled launcher would be the proper fix. `area=` rules use the chosen folder's name.
- New projects from a list have `folders.kind == "list"` and are **Linked Media only**. Folders view: `folders.tree_list` / `action_list` (make, add_episode; no rename). Older projects keep their tree template through `library.legacy_template(m)`; never convert them.

## Import footage (v1.20, `sorter/importer.py`)
- Only for projects made from a folder list (`folders.kind == "list"`). Library › Source › Folders › Import footage opens `#impView`; `/api/p/<id>/import/{sources,plan,start,status,stop,records,move-back}`.
- Sorting: video → `02_Media/EPxx/05_Footage`, sound → `06_Production Sound`, photos → `08_Stills` (switched on if off), each in `Day_NN`. Sidecars (Sony `C0001M01.XML`, THM) go with their clip and are skipped only with it. Card folder layouts are flattened.
- Days: `project["days"]` = {"Day_01": "2026-12-09"}, shared by every episode, numbered in date order. The first import starts at Day_01. Later new dates take the next number, a date before Day_01 becomes Day_00, and anything earlier still is held until Shane picks a day. Existing day folders are never renamed. Shoot date = recording time minus `settings.day_start` hours (default 4). Times: ffprobe tags (UTC → local; BWF date + time are local), ExifTool for photos, else the file date.
- Camera clocks: dates more than 30 days from the median are flagged, and default to the import's busiest date.
- Safety: a card (volume with DCIM/PRIVATE/AVCHD … at the top) is only ever copied, even with Move. Every copy goes through a hidden `.name.fa-part` file, is read back and compared (blake2b) and then renamed into place. Nothing is overwritten: a clash gets `_2`, and the same name and size already in 02_Media is skipped. Move on the same drive is `os.rename` and can be moved back (the clips are then marked removed). Move from another drive copies and checks, then moves the original into that drive's `.Trashes/<uid>` (or `~/.Trash`), never deleting it. Each import writes `library/projects/<id>/imports/<time>.json`.
- A stopped or failed import takes back any new day it put no files in.
- Scans: `_scan_soon` waits for a running check and then runs one more, so every day's clips are added.
- Also: `project["autocheck"]` {open, every} (default on for list projects): check for new clips when the project opens and every 5 minutes. `folders.tree_list` `loose` lists video outside the footage folders. For loose files only the files go to Import (never the EP folder).

## Move rejected clips to _Delete (v1.20, `sorter/cleanup.py`)
- Filter › Status › Rejected shows **Move N rejected clips to _Delete…** (`#fsDel`, `openDelete`). Works for every project. `_Delete` goes in the project's folder (template projects: `folders.root`; Managed Media: `project["root"]`), otherwise in the footage folder (`project["sources"]` entry) the clip is in. So the move is always `os.rename` on the same drive, keeping the clip's path, with its sidecars (`C0001M01.XML`, THM, LRV). A `_Delete - read me.txt` lists what came from where.
- **First Assist never deletes.** Shane deletes `_Delete` in Finder. Clips leave the project via `L.remove_clips` (marked removed, never erased). Records live in `library/projects/<id>/deleted/<time>.json`. **Put back** (Library › Source `#srcDel`, and Undo in the message) renames back whatever is still there, restores the clips, and removes the folders it made once they're empty.
- Left alone, and listed: clips sent to Resolve or Notion (`sent` / `notion`), missing files, files outside the project's folders, and a name already in `_Delete`. Scans skip `_delete` (`SKIP_DIRS`), and the Folders view ignores `_Delete`.
- `/api/p/<id>/cleanup/{plan,move,status,put-back}`.

## Data model

- `library/library.json`: projects, vocabulary, people, settings, blocked keywords.
- `library/projects/<id>/catalogue.json`: `{"clips": {id: clip}}`, plus `thumbs/`, `proxies/`, `faces/`. A clip with `"removed": "<date>"` (v1.17) is taken out of the project: `load_cat` leaves it out unless `removed=True`, and `save_cat` always keeps it. Never delete clip entries.
- A clip has `meta` (read from the file), `ai` (describer output), `review` (the user's own values), `motion`, `faces`.
- **`review` always wins over `ai`.** Never overwrite what the user typed. `export.effective(clip, ctx)` is the single place that merges them. Use it; don't re-derive.
- Statuses: `unreviewed`, `approved`, `rejected`, `ingested` (moved to the destination).
- Project `mode`: `"shoot"` or `"archive"` internally. **On screen these are "Managed Media" and "Linked Media".** Never show the words Shoot or Archive.
  - Managed Media: footage in `01_Footage/00_Rushes`; Send moves approved clips to `01_Footage/01_Selects`.
  - Linked Media: Send moves nothing. A sent clip keeps status `approved` and gets `clip["sent"]`; the UI shows it green as "sent" (`vstat()` in the front end, the same rule in `dashboard.py` and `/api/library`).
- Resolve files go to `<project folder>/02_Project/_Resolve Import`.

## AI describer decisions (v1.11, Local AI Speed brief)

- The AI never sees the whole clip: it gets evenly spaced still frames (4 for Local, 6 for Claude), JPEG.
- "Image size sent to AI" (setting `ai_px`): 768 / 1024 / 1536 px long edge, **default 768** (Shane's choice; Keyword Generator uses 1024). Applies to both engines. Previews are 540 px high (960 wide for 16:9), so above that the frames are read from the original (read only); if the original isn't connected the preview is used. Frames are never enlarged.
- Claude's cost estimate is worked out from the image size (about width × height / 750 tokens a frame).
- Ollama: `num_ctx` is fixed at 32768 in **both** apps. Different values make Ollama reload the model (about 20 s) every time the other app uses it. Don't change it in one app only.
- `keep_alive` comes from the setting `ollama_keep` (5/15/30/60 minutes, default 30). The model is pre-loaded when Local is chosen, the model changes, or the app starts with Local on.
- `num_predict` is capped at 2048: qwen2.5vl sometimes gets stuck repeating itself and would otherwise write until the context is full (seen: 14,000+ tokens on one clip).
- Thinking is turned off (`think: false`) only for models whose Ollama capabilities include "thinking".
- Answers use Ollama's `format` with the JSON schema (they already did before v1.11).
- Recommended models are listed in Settings with their `ollama pull` line; the app never downloads a model. The default model isn't changed by the app.
- Each described clip records `ai.seconds` and `ai.image_px` (shown as "AI time" in the clip details), the run message gives the average, and every clip adds a line to `ai-timing.csv` in the project folder in the library (never in the repo).

## New projects start from another project (v1.12)

- The New project window has "Start with details from", set to the most recently created project, or None.
- It copies the Project details fields (into the form, where they can be changed before Create), the clip name
  tokens and separator, client and location. Never the name, folders, Send mode, destination, timeline name,
  sends or clips. Production Name only carries over if it was typed (the default is still the project name).
- Episode # and Episode Name are marked "check this", because they usually change for each project.
- Clips whose in or out you set (review.in/out, not the AI's suggestion) show an orange In/Out tag on the card and an
  orange bar along the foot of the thumbnail (Clips grid and Viewer film strip) marking where the range sits.

## DaVinci Resolve facts (free version, tested on Resolve 21, macOS)

- Scripts in `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/` appear under Workspace > Scripts without a restart.
- Get the app object with `resolve or (Resolve and Resolve()) or (app and app:GetResolve())`. A bare `Resolve()` fails silently when run from the menu.
- Menu scripts print nothing to the Console, and can't read files (`io` is blocked). The data is embedded in the generated Lua. To report from a test script, create bins.
- These work: `ImportMedia`, `SetName`, `SetClipProperty`, `SetMarkInOut` (then `pm:SaveProject()`), `SetClipColor`, `SetMetadata` (most fields, including Rating, Scene, Shot, Keywords, Description, People, "Day / Night"). Tested 25 Nov 2026 (`resolve-tests/First Assist - Day Night Test.lua`): Day / Night accepts MORNING, MIDDAY, AFTERNOON, EVENING, NIGHT, UNKNOWN, and Environment accepts INT. and EXT., Location: check with `resolve-tests/First Assist - Location Test.lua` (v1.17, not yet run), `DuplicateTimeline`, `AppendToTimeline`.
- These don't: `SetMetadata("Good Take", ...)`, `SetClipProperty("Rating", ...)`.
- Clips are matched by full file path, falling back to file name only when the name is unique.
- One draft timeline per project ("<Project> - draft"); later Sends append only new clips.

## Interface rules Shane has set

- Toggle switches, not checkboxes.
- **Binder Sections (v1.17):** section bar (64 px) → section column (300 px) with panel tabs → clips → clip panel (400 px). Sections and colours: Library `#a855f7`, AI `#818cf8`, Filter `#e2b23a`, People `#46b866`, Metadata `#e879a8`, Vocabulary `#38bdf8`, Send `#3fb6a8`, Settings `#a9a59d` (icon, band, tab underline, progress bar). Each setting lives in one place; Settings is app-wide only. Panels are `.tp#bp-<section>-<panel>`, switched by `showSec(section, panel)` (`showTP` maps the old names). Clicking the open section's icon collapses the column (`body.shut`, `setShut`, `fs.shut.<PID>`); any other way of opening a section opens it again. The stats row and the Episode bar sit above the clip grid; the old filter dropdowns stay in the page, hidden, as the filter state. Details and the full table: `docs/REFERENCE.md` › Layout (v1.17).
- **The clip panel (right) and the Viewer are not to change** without asking: same markup, order and behaviour (v1.17 only made the in/out range bar purple).
- **Spotlight (v1.17):** the selected card (`.card.sel`) lifts with a purple top bar and a `▶ SELECTED` badge; the other cards and filmstrip items dim via CSS `:has()` and the `--dim` / `--sat` variables set by `applyDim()` from the app-wide setting `dim` (30–100, 100 = off). Ticked (`.msel`) clips never dim. Never bring back the white selection outline; the status borders and pills don't change.
- Colours: blue approved, green ingested or sent, red rejected, purple for filled metadata. See `:root` in `index.html`.
- Studio livery shared with Keyword Generator (decided 23 Nov 2026): icon = white bars and chevron on brand purple `#9333ea`
  (icon tiles only; artwork in `branding/`, browser-tab copies in `sorter/static/icons/`, served at `/icons/…` and
  `/favicon.ico`); the section bar starts with the 64 px purple square and the white mark, beside the wordmark `#a855f7` (flat, no gradient).
  **Orange `#e8873a` (`--me`) means “your edits” only**: star ratings, and a clip card's scene line when you set the
  scene yourself. The general accent (`--accent`, `--proj`) is neutral off-white `#e8e6e1` (primary buttons with dark
  text, selected segments); focus rings are blue `--set`; running status is grey;
  the selected project and Managed tag are neutral grey. AI colours (`#a58cf0` and its shades), the Filter tab's yellow,
  warnings (amber) and Resolve clip colours (A-roll green, B-roll apricot) are unchanged. Don't use purple as a general accent (it is the Library section's colour and the brand square only).
- Class names in `index.html` are global. Prefix new ones (the Dashboard uses `d...`) and check a name isn't already used: `.row` and `.r` have clashed before.
- Australian English in all user-facing text. Plain words; explain a term the first time.
- Mock up bigger interface changes and agree them before building.

## Not done yet

- Speech transcription and dialogue search.
- Several selects per clip (markers or subclips).
- Watch folders.
- Windows and Linux (the folder picker and Resolve script install are Mac-only).
- The Claude prices in `tagger.py` (`CLAUDE_MODELS`) were written by hand and have not been checked against Anthropic's price list.

## Selecting several clips (v1.13)
- ⌘-click adds or removes a clip, Shift-click selects a range in the order shown, ⌘A selects every clip shown, and Esc clears. This works in the Clips grid and the Viewer film strip.
- `SEL` stays the one clip in the player. `MSEL` is the wider selection and counts only when it holds 2 or more clips. Selected clips get a blue (`--set`) tick.
- With 2 or more selected, the Metadata panel edits them together. A field shows the shared value or "Mixed". A value chosen there is saved to every selected clip through `meta-copy`, and fields left alone aren't changed. Clearing a field on several clips isn't supported yet.
- Keyboard shortcuts (A, X, U, stars, I/O, J/K/L) still change only the clip in the player.
- **Shortcuts keep breaking, so check them after every `index.html` change** (27 Dec 2026). Only two rules may silence them: `keysTyping()` (a visible text box has the keyboard) and `keysBlocked()` (a `.modal.on`, New Project or Crop face is open). Sliders, menus and switches never do; don't go back to blocking on every INPUT/SELECT. With real key presses, J K L I O must work: on a fresh clip; after using a slider; after choosing from Sort; after Crop face then another clip; after leaving a text box with Esc; and in the Viewer. Typing "jkl io ax" in Title must only type.

## Two-way Notion sync (v1.18, live since 9 Dec 2026)
- Ownership (replaces "Notion owns the plan"): Scenes both ways (linked by page ID; deleting only in Notion); Episodes created and edited in Notion, a clip's episode both ways; People ↔ Characters both ways (no face data, deleting stays local); sent clips' fields both ways; Clip name / Caption and technical metadata First Assist → Notion; **Status Notion only** (shown read-only); rushes and rejects never in Notion; Production admin and AI records untouched.
- `sorter/sync.py`: checks (open, every N minutes, Sync now), `clip["notion"]["synced"]` = Notion's values at the last sync (Send sets it from the page Notion returns), the Sync log, `person["notion_char"]`. `clip["notion"]["fa"]` = First Assist's values at the last sync; a difference is written 3 s after the clip settles (only changed fields + technical ones, never Status). Scenes edited in Metadata › Scene go out via `link["sync"]["scene_out"]`. A field changed in both apps since the last sync is a conflict (`clip["notion"]["conflicts"]`): held out of writes until settled with Keep First Assist's / Keep Notion's (`sync.resolve`); writes read the record first so Notion's changes are never overwritten; the losing value goes into the log. Scenes from AI (`link["sync"]["ai_scenes"]`, default from shoot type) lets the describer keep its own scene names; Scenes not in Notion can Map to / Rename / Create in Notion (`sync.create_scenes`: Scenes' default template, Still from the first clip, next free SC#, Production + shared episode, Heading/Time when all clips agree, never Location). People ↔ Characters both ways by `person["notion_char"]` (`sync.write_people`: create name-only Character linked to the Production, or link an existing one by name; renames by ID; deletes stay local, `notion_chars_dropped`). All five stages done; confirmed both ways on the real library, merged and tagged v1.18. Details: `docs/REFERENCE.md` › Two-way Notion sync.
- Never delete or archive anything in Notion. **Test guard:** when the environment variable `FA_REAL_LIBRARY` is set (a list of library folders), `notion._check_guard` blocks any Notion write that mentions a page or database ID found in those libraries, except IDs in the library being run. Test on a throwaway copy of a library with `FA_REAL_LIBRARY=../library` and a test Production only. The everyday launchers never set it.

## Notion link (v1.14)
Details are in `docs/REFERENCE.md`. The decisions:
- **Notion plans, First Assist logs, Resolve cuts.** Notion owns Productions, Episodes, Scenes, Characters and admin; First Assist owns footage until Send; after Send, Notion owns each record's **Status** (only set to Selected on creation). Rushes and rejects never go to Notion. AI asset records and fields are never touched.
- Unlinked projects, and people without a token, must behave exactly like v1.13 and never see Notion errors.
- Token in `library/secrets.json`; database IDs (data source IDs, API version 2025-09-03) in library settings. Never in the code or repo.
- Icons and pictures: add the filmstrip icon and the Production/Episode/Scene **Still** (not the cover) only where Notion has none; never replace one chosen in Notion. Send adds the Production to scenes linked only through an Episode (add only).
- Match records by **Sorter Clip ID** (`<project id>/<clip id>`), never by Notion's auto-number Clip ID. Re-sends update; never duplicate.
- Shared lists: write **Notion's** label where the meaning matches (tables in `notion.py`, one per field); add options in Notion's style only where Notion has none. Keywords are **text**, not multi-select (Notion caps select options at 100).
- Day / Night and Environment use Notion's lists (MORNING…NIGHT, INT./EXT.). Old clip values are never converted on the clip; at Send: Night→NIGHT, Dawn→MORNING, Dusk→EVENING, Day→empty, Interior/Exterior→INT./EXT.
- Scenes: the Production's scenes (linked to the Production, or only to one of its Episodes), narrowed to the chosen episode; Series from the Production's **Video Series** relation (not the hidden Series➚). First Assist doesn't create scenes in Notion. Clips store the scene **name**; Refresh follows renames by comparing scene IDs in the old and new link (`library.set_notion`).
- Workflow: plan in Notion first (Production, Episodes, Scenes, Characters), then create and link the First Assist project. Footage logged before the plan is mapped later with Scenes not in Notion › Map to. Scenes are only created or renamed in Notion.
- Send has separate Resolve and Notion toggles; Managed Media moves files only with Resolve.
- Schema changes: add only, never remove or rename; show Shane the list first.
- Test against the "First Assist Test" Production in Notion, never a real one, and start throwaway test servers with `FA_NO_SCRIPT_INSTALL=1`. The everyday app (port 8765, `../library`) is the only one that installs the Resolve script.
- Coming later: shoot dates to the Scene's Production Date, Scene Script in the Viewer, creating scenes, AI clips, Dialogue from transcription.
