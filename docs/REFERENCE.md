# First Assist: detailed reference

Detailed notes on each feature, written as the versions were built. Start with the [README](../README.md); where the two differ, the README is current.

AI sorting and describing of your footage: sort, search, rate and approve video footage **before** it goes into an editing project, then send the approved selects to DaVinci Resolve with their metadata and a draft timeline.

Everything runs locally on your Mac.

## How it works

1. **New project:** give it a name, a **source folder** (ingested footage, on any drive) and a **destination folder** (where approved clips will go). You can add more footage folders to a project later.
2. **Processing:** the app reads each clip's technical metadata (camera, lens, timecode, exposure, GPS and Blackmagic Camera app fields), looks up a place name from the GPS, and makes thumbnails and preview proxies. Counters show progress.
3. **Review (Clips tab):** browse, search and filter (scene, status, rating, role, shot type, camera movement, camera/lens), use the **Keyword Filter** (pinned keywords with counts; click to filter, × to clear), play clips with a live source timecode readout, set in/out points, rate, and approve or reject. Approved clips are **A-roll** unless you mark them **B-roll** (B key). Each clip has a **Scene**, a short **Title**, **Shot type** (EST, EWS, WS, MWS, MS, MCU, CU, ECU, OTS, Insert), **Angle**, **Camera movement** (measured automatically, with a confidence score, and you can override it) and **Keywords**. Original files are never renamed. Instead, each clip gets a **Clip Name** for Resolve (Scene · Shot · Title · Clip number, editable).
4. **Controlled Vocabulary (Vocabulary tab):** the approved keyword list shared by all projects. Add synonyms (typed variations are swapped for the main keyword), pin keywords to the filter bar, and rename or merge keywords (every clip in every project is updated). Keywords in use that aren't in the vocabulary are listed so you can add them or map them onto an existing keyword.
5. **Send approved to Resolve:**
   - **moves** approved clips into the destination. On another drive, each clip is copied, verified (size and checksum) and only then removed from the source. Rejected clips stay where they are.
   - writes the Resolve import files into `_Resolve import` inside the destination:
     - `First Assist - Apply Last Send.lua`: Send installs this in Resolve's Scripts folder (it appears straight away, no restart). In Resolve, **select your media bin and run Workspace > Scripts > First Assist - Apply Last Send**. It works in the free version of Resolve, and it:
       - imports any approved clips not yet in the Media Pool into that bin
       - renames each clip to its Clip Name, sets its in/out marks, colours it (A-roll **Green**, B-roll **Apricot**) and **writes its metadata** (Scene, Shot, Shot Type, Shoot Day, People, Description, Keywords, Comments, Rating, Angle, Move and any Metadata panel fields). Clips not yet in the Media Pool are imported from where they are into the selected bin
       - builds the draft timeline by **duplicating your template timeline** (set under Settings > Resolve draft timeline; default: the first timeline in `00_Timelines/00.01_Working`) and placing the clips on **V1**, in recording order, trimmed to their in/out, with their audio on A1. With no template it makes a plain timeline.
       - saves the project.
       To rebuild it for a project's last Send: `python3 sorter/install_script.py <project-id>`.
     - `<Project> - metadata.csv`: a backup of the same metadata. You only need it if the script can't run: **File > Import Metadata To > Media Pool** (match by file name; untick the timecode match). Fills Scene, Shot, Shoot Day, People, Description, Keywords, Comments and Rating; role, scene, movement and keywords become keywords, which become keyword smart bins.
     - `<Project> - draft timeline <date>.fcpxml`: a backup single-track timeline (**File > Import > Timeline**) for use without the script.
     - `<Project> - catalogue report.csv`: every clip, its status and where it now lives.
   - **Undo last send** puts the clips back.

## People, naming and settings (v1.4)

- **People** (sidebar and People tab) are shared across all projects. Add people to a clip in the clip panel, or pause on a good frame, click **Crop face**, drag a box around the face and type the name. People go to Resolve's People field.
- **Clip names** are built from tokens (Project, Person, Title, Scene, SC#, Shot, Day, Date, Clip, Camera, Reel, Role, Location), chosen by **Shoot type** (v1.15) in New Project and above the token editor in Settings:
  - **Scripted** (planned, shot to a script or shot list): SC#, Scene, Shot, Clip, e.g. `SC04_Bus_MS_C0017` linked to Notion, `Bus_MS_C0017` when not linked (SC# is empty).
  - **Unscripted** (filmed as it happens; the default for new projects): Day, Clip, Shot, Title, e.g. `D01_C0017_MS_Couple-dance`. Resolve sorts bins by name, so this sorts by day, then shooting order.
  - **Custom**: drag tokens to reorder, click to add, choose the separator. Editing the tokens by hand switches the selector to Custom; picking Scripted or Unscripted replaces the tokens with that preset.
  - Stored on the project as `shoot_type`. Projects made before v1.15 keep their tokens and show as a preset only if their tokens match it exactly (the old default Title, Day, Shot, Clip shows as Custom). "Start with details from" copies the shoot type and tokens.
  - Empty tokens drop out with no doubled separators. With a Notion scene, SC# carries the code and Scene the plain name, so a scene typed as "SC04 Bus" never gives `SC04_SC04-Bus`.
- **Days are two digits** (v1.15): D01, D02 … D10 (three digits past 99 shoot days), in clip names, Resolve's Shoot Day and the app. One rule: `export.day_label` (the front end's `dayLabel` mirrors it). A re-send renames clips already in Resolve's Media Pool (the script renames every clip it finds) and updates Notion's Caption on the same record; names you typed by hand are never changed.
- **Project details:** name, client, and a default location for clips without GPS.
- **Camera movement confidence:** green (sent to Resolve), yellow (worth a look) or red (needs your input), with a **Confirm** button. Thresholds are set in Settings.
- **JKL** transport: L plays (tap again for 2×, 4×), J plays in reverse, K stops, and holding K with J or L steps one frame.

## Layout (v1.17, Binder Sections)

v1.17 is a layout change only: every control kept its behaviour, and the library's data format is unchanged (v1.16 still opens it).

- **Far left, Binder Section bar (64 px):** the purple First Assist mark, then Library, AI, Filter, People, Metadata, Vocabulary, Send, a gap, Settings, and Quit (red) at the foot. Each icon keeps its section colour; the open section gets its band colour behind it.
- **Section column (300 px):** the wordmark and sub-line at the top, then the section name, its **panel tabs** (icon above label, underline in the section colour) and the open panel with its coloured band. The open section and each section's panel are remembered per project. Clicking the icon of the section that's already open collapses the column (the clips get the 300 px); clicking any icon opens it again. Collapsed or not is remembered per project too.

| Section | Panels |
|---|---|
| Library (purple) | **Project:** search, sort, + New project, project list. **Source:** project name, Linked / Managed Media, shoot type and clip-name tokens, then under Footage folders the action buttons (+ Add footage folder, ↻ Check for new clips; Remove selected clips; ✎ Rename project…, ✕ Remove project…), the Removed clips card (when there are any), then the footage folders (colour dot, counts, Episode picker). **Notion:** the project's link (production, file code, episodes, scenes, characters, last refreshed, Refresh, Open in Notion, Unlink, Scenes not in Notion › Map to). **Details:** client, location, and the project details every clip inherits (locked fields from Notion). |
| AI (indigo) | **Describe:** this project's engine (Off / Local / Claude), ✦ Describe with AI (choice of clips and estimated cost in its window), Automatic and image size (both app-wide). **Scenes:** Tidy scenes. |
| Filter (yellow) | Every filter with counts (Status, Rating, Role, Scene, Episode, Folder, Shot type, Camera movement, People, Keywords, Camera / lens), Reset all. |
| People (green) | **In clip:** people on the selected clip, quick add (a copy of the clip panel's list). **Faces:** Faces to name. **Recognition:** Find people and status. **Manage all:** the People page. |
| Metadata (pink) | **Clip fields:** Resolve fields and Copy to… (several clips: edits them together, as before). **Scene:** the clip's Notion scene and slug line, its Environment, Day / Night and Location (empty = from the scene), GPS place. **Automatic:** what's filled in automatically. **Movement:** the confidence levels, counts and clips to confirm. |
| Vocabulary (blue) | **Keywords:** the selected clip's keywords (a copy of the clip panel's list). **Pinned:** the Keyword Filter chips. **Tidy:** keywords not in the vocabulary (Add / Map to / Remove). **Manage all:** the Vocabulary page. |
| Send (teal) | **Send:** counts, Resolve / Notion toggles, Send, Test export, Show in Finder, the In Resolve steps. **Timeline:** draft timeline template. **History:** every send, Undo last send. |
| Settings (grey) | App-wide only. **AI:** Claude model and key, Ollama model, keep loaded, recommended models. **Faces:** recognition on/off, face models. **Notion:** token and databases. **Defaults:** the AI describer for new projects, the green / red confidence levels (shared by camera movement and people). **App:** version, library folder, tools, Quit. |

- **Middle:** Clips · Viewer · Dashboard tabs. On Clips: the project name, Linked tag and Last sent; **one thin progress bar per running job** in its section's colour (previews and scanning purple, reading clips, locations and movement pink, AI indigo, people green, Notion teal); the seven stat cards on one line; the **Episode bar** (All · EP01 · EP02 · No episode, search, sort, thumbnail size, Dim); the clip grid. **Sort:** date recorded, **scene number** (v1.18: SC01 first by the Notion scene's SC#, then scenes without a number by name, then clips with no scene; by date recorded within a scene), rating, duration, date added. **Filters are per project** (v1.18): search, sort, the Filter panel's choices, the episode chip and keyword Match are saved for each project in this browser (`fs.filt.<project id>`) and come back when you reopen it; a project never opened before starts with none set (a linked project shows its episode). The Episode bar replaces the Notion card's "Show": choosing an episode there (or in Filter › Episode) also narrows the scene picker, as Show did, and is saved on the link as before (`link["episode"]`).
- **Manage all** (People, Vocabulary) replaces the middle and hides the right panel, with ← Back to clips.
- **Right: the clip panel (400 px)**, unchanged apart from 20 px side padding and the purple in/out range bar (`#9333ea`). Shown on Clips; hidden on Viewer (the Viewer carries it), Dashboard and Manage all.
- The old filter dropdowns are still in the page, hidden: they hold the filter state the Filter section and Episode bar use.

## Summary progress bar (v1.18)

Above the per-job bars in the project summary, while more than one job (or step) is in the run: **All jobs**, a stacked 8px bar, and *34 of 80 · about 2 min left*.
- **A run** lasts from the first job starting to the last finishing. Jobs still run one at a time per project; a job started within about 4 seconds of the last one ending (while *All done ✓* shows) joins the same run, and its work is added to the total (the bar may step back).
- **Segments:** each job step's finished clips, in its section colour (`JOBCOL`: previews purple, metadata pink, AI indigo, people green, Send teal), in the order they ran. Steps with no count (Scanning, locations, Tidying scenes) aren't drawn.
- **Status fields:** `job` (a number, new each time a job starts), `steps` (the steps this job has finished, `{stage, total}`, kept by `L._set` when the stage changes, so a step over between two of the page's 2-second checks still counts) and `plan` (an import's steps still to come, `{stage, total}`, from `L._plan`: reading, previews, camera movement, people, AI describing, each counted from the catalogue plus clips not read in yet). The job bar shows *Then: previews, camera movement… waiting* from `plan`.
- **Time left** comes from the last 90 seconds' pace (at least 10 seconds and 2 clips of it), so nothing shows until there's enough to go on.
- **When the run ends:** *All done ✓* for about 4 seconds, then the bars hide. A run that ends in an error just clears. With a single job, only its own bar shows, as before.

## Two-way Notion sync (v1.18)

Five stages: **1, Notion → First Assist**, **2, First Assist → Notion**, **3, conflicts**, **4, Scenes from AI** and **5, People ↔ Characters** (`sorter/sync.py`). Live on the real library since 9 Dec 2026 (first sync wrote and brought in nothing; a Description change confirmed both ways).

- **Production in Notion's trash:** a check stops with “This project's Production is in Notion's trash. Restore it in Notion, or unlink the project.” Nothing is written. The reason shows on the header's sync pill menu and in red on the Library › Notion card.

- **When:** a full check when a linked project is opened and on **Sync now**; while it's open, a check every 1, 2 (default), 5 or 10 minutes (Library › Notion › Sync; *Sync automatically* off = Sync now only). The open project's status poll starts a check when one is due (`sync.maybe_run`), so only the open project is checked.
- **Edited since:** after the first good check, a check asks Notion only for Scenes, Episodes, Characters and Production Assets records edited since the last good check, minus 3 minutes (Notion's edit times are to the minute). If any scene, episode or character changed, the Production is read again (`notion.pull`) and renames follow by page ID, as Refresh did. The last good check is `link["sync"]["last_ok"]`.
- **Sent clips:** each record's synced fields (Title, Description, Keywords, Rating, Role, Scene, Episode, Characters, Shot Size, Camera Angle, Camera Movement, Environment, Day / Night, Location, Notes) are read back in First Assist's terms and compared with the value Notion had at the last sync (`clip["notion"]["synced"]`). Only a difference counts as a change in Notion, so First Assist's own writes never come back. The first look at a record sent before v1.18 only records Notion's values. A scene renamed in Notion doesn't count as a change on its clips (compared by scene page ID). Because Notion's edit times are to the minute, a full check compares every record, and a timed check also compares any record edited in the last 3 minutes.
- **A change from Notion** (when First Assist didn't change the same field) goes into the clip's own values, the old one into the **Sync log**, and the field gets a teal "changed in Notion" dot in the right panel until another clip is selected.
- **Status** (Selected, In Cut…) shows as a read-only teal tag beside the file name on sent clips. First Assist never changes it.
- **Characters → People:** a Character of the Production that isn't in People is added; matched by name once, then by its page ID (`person["notion_char"]`, with `notion_name` = its name at the last sync); a Character renamed in Notion renames the person (unless the person was renamed in First Assist meanwhile: that rename goes out instead).
- **People → Characters (stage 5):** a person on this linked project's clips, or added while it was open (`person["added_in"]`), without a Character gets one: name only, linked to the Production. A Character with the same name already in Notion (another production, say) is linked instead and gets this Production added to its Productions. A person renamed in First Assist renames the Character (by ID). Runs with the writes (`sync.write_people`), so within seconds. Face data and photos never go to Notion. The clip records' Characters use each person's own Character ID. People › a person shows **↗ Character in Notion**.
- **Deleting stays local:** deleting a person never deletes the Character, and the Character isn't brought back into People (`library["notion_chars_dropped"]`); a Character deleted in Notion leaves the person. Merging keeps the merged person's Character as the link when the other has none.
- **Sync log:** `library/projects/<id>/sync-log.json`, newest first, 30 days. ↓ in from Notion, ↑ out to Notion. In the Notion panel it's a collapsible section (closed by default; open/closed remembered app-wide in `fs.synclog`): the header shows *N today* and, in red, *N conflicts*. The log is only fetched when it's open; the closed header asks `GET /api/p/<id>/sync-log?count=1` for today's count. The conflicts card sits above it and is never hidden. The indicator's **Open Sync log** opens the Notion panel and expands it.
- **Indicator** beside the project name: Synced … ✓, Syncing…, Offline (Notion not reachable), Sync stopped (e.g. the Production is in Notion's trash: nothing is changed), with Sync now in its menu.
- **Writing (stage 2):** each sent, approved clip also remembers First Assist's own value of every synced field at the last sync (`clip["notion"]["fa"]`, and a signature of the technical properties, `tech`). When a value moves away from it (any way: the clip panel, Metadata, several clips at once, a scene renamed or its slug changed, project details), the clip is written **3 seconds after its values stop changing**: only the changed fields, plus Caption and the technical properties (Clip #, Duration, File Format, Source In/Out, Camera, File Path). Never Status, Asset Type, Platform or the icon. A clip's scene counts as changed only when it points at a different scene page. After a write, both remembered values are updated from what Notion returned, so the next check doesn't see it as a Notion change.
- **The queue is the catalogue itself:** a change waits until it's written, so changes made offline or with the app closed go out when the project is next open and Notion is reachable. *Sync automatically* off: nothing goes out until Sync now, and the indicator counts the changes waiting. Sync now always writes what's waiting first, then checks.
- **Scenes from First Assist:** Metadata › Scene has a **Notion scene** block for the clip's scene: Scene Name, SC#, Slug: Heading, Slug: Location, Slug: Time and Episode (a scene in several episodes is changed in Notion). Changes are saved on the link straight away (clips follow a rename) and written to that scene page 3 seconds later (`link["sync"]["scene_out"]`). Only scenes of the project's Production; a new Slug: Location value adds an option to Notion's list; nothing is deleted.
- **Conflicts (stage 3):** a field changed in both apps since the last sync (Notion's value ≠ `synced`, First Assist's ≠ `fa`, and the two differ) is a conflict, kept on the clip in `clip["notion"]["conflicts"][field]` (both values, when the last sync was, when it was found). It's found by a check, or just before a write: each write reads the record first, so a change made in Notion meanwhile is never overwritten. Until you choose, First Assist keeps its own value and writes neither (the field is left out of writes; the clip's other fields still go). The same change in both apps is no conflict; Notion going back to its old value clears it. The indicator shows *N conflicts*, and a click opens them; the Notion panel has a conflicts card (**Show**), and the field gets a yellow dot in the right panel that opens its conflict. The conflict window shows both values side by side with **Keep First Assist's** (goes to Notion on the next write, or Sync now when *Sync automatically* is off) and **Keep Notion's** (applied here), plus *Apply to all N conflicts like this* (the same field on other clips in this project). The value that loses goes into the Sync log in full (✓ row) with a **Copy** link. `GET /api/p/<id>/conflicts`, `POST /api/p/<id>/sync-resolve {id, field, keep: fa|notion, all}`.
- **Scenes from AI (stage 4):** Library › Notion › *Scenes from AI*: **Notion only** (the AI describer picks only this Production's scenes; none fits = no scene) or **Notion + AI suggestions** (none fits = the AI keeps its own broad scene name, and Tidy scenes merges those into a few new names). Default from the shoot type: Scripted → Notion only, otherwise AI suggestions. Saved per project in `link["sync"]["ai_scenes"]`.
- **Scenes not in Notion (stage 4):** scene names on clips (typed or from the AI) that match no Notion scene, each with its clip count and shared episode, and **Map to** (an existing Notion scene), **Rename** (on its clips) and **+ Create in Notion**, plus **Create all**. Creating makes a Scene page from the Scenes database's **default template** (its icon and page layout), with a **Still** (what Notion's galleries show) from its first clip in timeline order, and: Scene Name, the next SC# within its episode (after the highest among that episode's scenes, so a new episode starts at SC01; a scene with no shared episode takes the next after the highest in the whole Production), linked to the Production and to the clips' episode when they all share one, Slug: Heading and Slug: Time when all its clips agree; Location is left for you. The plan is then read again, so the clips match the new scene by name and their next write links sent records to it by page ID. Logged as ↑ "Created in Notion · <episode> · N clips, K sent" (or "none sent yet"). **A Scene page lists only sent clips:** its Scene Assets gallery shows Production Assets records, which Send makes; creating a scene sends nothing. So each row also shows *N approved, K sent* (or *none approved yet*), and after creating, a green note replaces the card until you dismiss it (**Later** / **OK**; scene names kept per project in `fs.nkmade.<id>`): how many of those scenes' clips are sent, approved but not sent, and not approved, with **Send N approved clips to Notion** (the same Notion-only send as the Send panel with Resolve off: every approved clip not yet in Notion is created and the rest updated; nothing moved, no Resolve files). Each Notion send also adds one ↑ Sync log line, *N clips sent*, naming the scenes they went to (*SC05 Playground 4 · SC06 Toys 3 · no scene 1*). A scene First Assist created without an episode (its clips had none yet, or different ones) gets its clips' episode once they all share one, while it still has no episode in Notion. Only approved clips count (rejected ones never go to Notion), unless none of its clips is approved; the same rule picks the episode when a scene is created (`link["sync"]["made_scenes"]`, checked every 30 s with the writes). `POST /api/p/<id>/scene-create {names}`; `sync-settings {scenes: notion|suggest}`.
- **Safety:** a Production in Notion's trash stops the check without changing anything. Test servers can set `FA_REAL_LIBRARY=<library>` so no write can reach a production that library is linked to and the test library isn't.

## Spotlight: the selected clip (v1.17)

- **Clips grid:** the selected clip lifts 5 px with a soft shadow and a lighter card (`#2a2a30`), gets a 4 px purple bar (`#a855f7`) across the top inside its status border, and a purple **▶ SELECTED** badge at the bottom-right of the thumbnail. The status border and pill keep their colours. There is no white outline any more.
- **The other clips dim** to the **Dim** setting, with a matching desaturation (about 0.66 at 60%). Nothing selected: nothing dims. Changes animate in 0.18 s.
- **Multi-select:** ticked clips stay at full brightness with their blue ✓; only unticked clips dim. The clip in the right panel also gets the lift, bar and badge.
- **Viewer filmstrip:** the current clip lifts 3 px with a 3 px purple bar under its thumbnail; the others dim the same way.
- **Keys after a dropdown:** a dropdown in the clip panel (Shot type, Angle, Camera movement…) lets go of the keyboard once a choice is made, or when anything else in the panel is clicked (a Mac button click doesn't take focus), so A / X / U / B and the other keys work straight after. Text fields still keep their keys.
- **Dim slider:** in the Episode bar to the right of Sort, next to the thumbnail size slider. 30–100% in 5% steps, 100% = off. App-wide, saved in library settings as `dim` (default 60). The thumbnail size stays per project in the browser, as before.

## Removing clips from a project (v1.17)

- **Remove selected clips** (Library › Source) takes the selected clips (or the one in the player) out of the project after a confirmation. It only marks them in `catalogue.json` (`"removed": "<date>"`): their review, tags, notes, thumbnails and previews stay, and the footage file is never touched.
- Removed clips are hidden everywhere: clip grid, Viewer filmstrip, filters and counts, stat cards, Dashboard, People, AI, Send. `library.load_cat(pid)` leaves them out; `load_cat(pid, removed=True)` includes them; `save_cat` always keeps them, so nothing can drop them by accident.
- They are never sent. Clips already sent stay in Resolve and Notion: Send only creates or updates records for the clips it sends.
- **Getting them back:** Check for new clips opens a dialog with **Include removed clips** (off by default). Off, removed clips stay known and stay removed; on, they come back first, with their reviews as they were. Or the **Removed clips** card: Show › Restore, or Restore all.
- v1.16 ignores the flag and simply shows them.
- **File location (i)** next to the file name in the clip panel (and so in the Viewer): the full path, folder, size, On this Mac / Drive not connected, Copy path, Show in Finder.

## Layout before v1.17 (v1.7.1)

- **Left: Tool Panels.** Library (projects, footage folders), Filter (every filter with counts, linked to the filter bar above the clips), AI (describe, tidy scenes, find people and their settings), Send (Send to Resolve, the steps in Resolve, the draft timeline template) and Settings (project details, clip-name tokens, confidence thresholds). The app remembers which panel was open.
- **Centre:** the Clips, Vocabulary and People tabs, with the stats, Keyword Filter and filter bar above the clips.
- **Right:** the clip panel.

## Viewer and Metadata (v1.8)

- **Viewer tab:** one clip at a time, large. The clip panel moves into the Viewer: big video with all the playback and in/out controls on the left, review fields (clip name, Approve / Reject / Unreviewed, stars, role, people, shot, scene, title, description, keywords…) on the right, and a filmstrip of the clips matching the current filters along the bottom. ← → step through; A / X / U decide and move on. Double-click a clip in the Clips tab to open it here.
- **Metadata tool panel:** fills Resolve's own metadata fields (Shot & Scene, Production, Crew, Second unit, Notes), with dropdowns for Day / Night and Environment and suggestions from values already used. Fill a clip once, then **Copy to All / Approved / Shown**, for everything or per section. Only filled fields are copied. Field names match Resolve exactly, so they import with the metadata CSV. The CSV also now carries Shot Type, Rating, Angle and Move.

## AI describer (v1.6)

The describer looks at a few frames from each clip and fills in its **Scene, Title, Description, Keywords, Shot type, Angle** and a **suggested in/out**. It prefers terms already in your Controlled Vocabulary and reuses the project's existing scene names. Anything you've typed yourself is never overwritten: the AI only fills the suggested values underneath your edits.

Choose an engine under **Settings › AI describer**:

| | Local | Claude |
|---|---|---|
| Runs | on your Mac, through [Ollama](https://ollama.com) | Anthropic's API (internet) |
| Cost | free | about US$0.0006 a clip with Haiku 5.5, about US$0.013 with Sonnet 5.5 |
| Quality | good for "what's in the shot"; weaker on nuance | close to a human assistant editor |
| Privacy | nothing leaves your Mac | frames are sent to Anthropic |

**Local setup:** install Ollama from ollama.com and open it, then pull a vision model in Terminal, for example `ollama pull qwen2.5vl:7b` (about 6 GB; fine on 16 GB of memory). Bigger models describe better but need more memory. The app lists every vision model Ollama has installed.

**Claude setup:** create an API key at platform.claude.com (API usage is billed separately from a Claude chat plan; Pro plans need prepaid credit, Max/Ultra plans include monthly API credit). Paste it into Settings › AI describer. It's checked, then stored only on this Mac (`library/secrets.json`, outside the app folder), or set the `ANTHROPIC_API_KEY` environment variable instead.

**Running it:**
- **✦ Describe with AI** at the top of the clips: choose clips without a description, the clips currently shown, or all clips. It uses the engine chosen in Settings. Claude runs show an estimated cost first and the running cost while they work. **Stop** halts after the clips in progress.
- **✦ Describe again** beside a clip's Description redoes just that clip.
- **Tidy scenes** (beside Describe) merges similar scene names across the whole project, using clip titles and recording times. It also runs automatically after describing more than one clip. Scenes you typed yourself are kept and used as anchors.
- **Automatic** (the switch in Settings) describes new footage at the end of each import.

## People recognition (v1.7)

Off by default. Turn it on under **Settings › People recognition** and click **Download face models** once (two small OpenCV models, about 40 MB, saved in `library/models`). It needs OpenCV (`pip3 install --user opencv-python-headless`). Everything runs on your Mac; no faces or images are sent anywhere.

- After processing (or with **Find people** at the top of the clips) it looks at a few frames of each clip, finds faces and makes a "faceprint" of each.
- **Known people** are tagged automatically with a confidence light (green / orange / red, using the same thresholds as camera movement). Click **✓** to confirm or **×** if they're not in the clip. Only confirmed or green people are sent to Resolve and used in clip names.
- **Faces to name** (top of the People tab) groups faces that don't match anyone. Type a name (new or existing) to tag every clip in the group, or **Reject** to ignore that face from now on. **show** filters the clips to that group.
- Each person's face photo (Crop face), every group you name and every match you confirm improve recognition.
- Small, blurred, side-on or badly lit faces are often missed. Faceprints are stored in `library/people/faceprints.json` and `library/projects/<id>/faces.json`.

## Setup (macOS)

- Python 3: comes with Apple's command line tools (`xcode-select --install`). If Xcode is installed, accept its licence once: `sudo xcodebuild -license accept`.
- ffmpeg, for reading and processing footage: `brew install ffmpeg` (install Homebrew from https://brew.sh if needed). No admin rights? Put static `ffmpeg` and `ffprobe` builds in the `bin` folder instead (see `bin/README.txt`). The app shows a red banner if they're missing.

Optional, for measuring camera movement: `pip3 install --user opencv-python-headless`. Without it, everything else still works and movement can be set by hand.

Optional, for fuller camera details: `brew install exiftool`. When it's installed, the Sorter also reads settings that ffmpeg can't see (for example aperture, ISO and shutter from Sony's frame-by-frame camera data, and lens and focal length on cameras that record them). Existing clips are re-read once after it's installed.

## Use

Double-click **Open First Assist.command**, or run `python3 sorter/server.py`. Then work in the browser at http://localhost:8765. Keep the Terminal window open while you work.

Projects and their thumbnails and proxies live in a `library` folder beside this code folder.

### Shortcuts

| Key | Action |
|---|---|
| ← → | Previous / next clip |
| Space | Play / pause |
| I / O | Set in / out at the playhead |
| P | Play from in to out |
| 1–5, 0 | Rate / clear rating |
| A / X / U | Approve / reject / unreviewed |
| B | Approve as B-roll (or switch an approved clip between A-roll and B-roll) |
| C | Copy the clip name to the clipboard (also the Copy button next to the name) |

## Roadmap

- Local vision-model tagger (Apple Silicon) that uses your term library, with an optional cloud tagger for big batches and a cost estimate shown first
- Plain-language search
- Speech transcription
- Shot detection for long clips
- Saved searches

## Projects and Send modes (v1.9)

**New project** asks how the footage arrives (Linked Media is first and chosen by default, v1.15), the **Shoot type** (clip names, above) and the **AI describer for this project** (Off, Local or Claude, in a **Clip names and AI** fold that starts open; Project details starts closed, and opening one closes the other, so the window fits the screen with Create always in view; starts on the usual choice in Settings › AI describer and can be changed in the project's Settings, where Local's model and Claude's key are still set up). The project list tags each project **Managed** or **Linked**, and you can switch or rename a project from the Library panel:

- **Managed Media (moves selects).** Pick the project folder. The Sorter creates `01_Footage/00_Rushes`, `01_Footage/01_Selects`, `02_Project/_Resolve Import` and `03_Deliverables`, and offers to move any loose clips into `00_Rushes`. Put new footage in `00_Rushes`. **Send** moves approved clips to `01_Selects`, keeping card or day sub-folders. Rejects stay in `00_Rushes`; nothing is deleted.
- **Linked Media (leaves footage in place).** Add any number of footage folders (for example, from an archive drive). **Send moves nothing**: Resolve imports the clips from where they are. Optionally choose a folder for the edit, which gets `02_Project/_Resolve Import` and `03_Deliverables`.

Either way, the Resolve files (script, metadata CSV, catalogue report and backup FCPXML timeline) go to `02_Project/_Resolve Import`. Projects made before v1.9 keep the old behaviour.

The scanner skips `iMovie Cache`, `iMovie Thumbnails`, `_Resolve Import`, `02_Project` and `03_Deliverables`.

`resolve-tests/First Assist - Metadata Test.lua` checks whether a script can write clip metadata directly in your version of Resolve.

### Sending again, and project details (v1.9)

- The script matches clips by their **full file path**, so two clips with the same name (e.g. IMG_0101.MOV from different years) are never confused. The file name is used only when the path doesn't match and the name is unique.
- Each project has **one draft timeline** ("<Project> - draft"). The first Send builds it from your template; later Sends add only the newly approved clips to the end. Renaming the project keeps the same timeline.
- Running the script again updates names, marks, colours and metadata on clips already in Resolve. The app's values win. Empty fields are skipped, and rejected clips are left alone.
- **Project details** (New project window, or the top of the Metadata panel): Production Name, Program, Series, Episode, Genre, Production Company, Producer, Director, DOP, Camera Operator, Sound Mixer, Editor and Location. Every clip inherits them; a value typed on a clip wins for that clip. Production Name defaults to the project name.

## Dashboard (v1.10)

A fifth tab after People, for **This project** or **All projects**.

- **Still to do:** clips to review, camera movement to confirm, faces to name, clips without a description, selects not yet sent. **Show** filters the Clips tab (or opens the People tab for faces).
- **Review progress** and **Pipeline** (found, previews made, described, people checked, reviewed).
- **Day by day:** a 26-week calendar ending at the most recent date, by when clips were Shot, Added or Reviewed. Review dates are recorded from v1.10 onwards.
- **Usage breakdown:** the space used by the app's own files (previews, thumbnails, face data, catalogue), with the size of the original footage shown separately.
- **Top keywords, Scenes, Most seen people, AI describer, Shot on, Shot types.** Claude cost is recorded per clip from v1.10 onwards.
- **All projects** adds a table of every project; click a row to open it.

## Episodes and footage folders (v1.16)

- **One project = one Notion Production**, holding all its episodes. Each clip has its **own episode**, worked out in this order (first match wins):
  1. **Set by hand**: the Episode picker under Scene in the clip panel (orange outline and "edited"), also when editing several clips together. **Automatic** clears it.
  2. **From its Notion scene**, when that scene is in exactly one episode.
  3. **From its recording date** (v1.18), when the date falls in an episode's range (Library › Notion › *Episodes by recording date*). Either end may be left open; where ranges overlap, the episode that starts first wins (a warning shows on both). Kept in First Assist only, as `project["episode_dates"] = {episode id: {from, to}}` (YYYY-MM-DD); nothing goes to Notion. `export.date_episode`, client `dateEpisode`.
  4. **From its footage folder**, when the folder has an episode (Library panel).
  5. **The episode it was last sent to Notion with** (so clips sent before v1.16 keep theirs until one of the above gives them one).
  6. Otherwise **no episode**: shown in amber in the clip panel, the Episode filter ("No episode"), the Notion card and the Dashboard.
  A line under the picker says where the value came from.
- **Several clips at once (v1.18):**
  - **Assign episode ▾** sits on the "N clips selected" line when clips are ticked (⌘-click, Shift-click, ⌘A for all shown). It lists the Production's episodes and **Automatic** (clears the hand-set episode). One click sets all ticked clips, including any hidden by filters, through `POST /api/p/<id>/episode-set {targets, episode}`. A toast says *Episode set to EP02 on 14 clips · Undo*; Undo puts each clip's own previous value back. The right panel's Episode picker for several clips uses the same path.
  - **Drag onto a chip:** drag one clip, or any ticked clip (then all ticked ones go), onto an episode chip in the Episode bar. The chip is outlined while you're over it; **All** and **No episode** don't take drops. Same toast and Undo. Cards are only draggable in linked projects.
  - **The no-episode hint:** with more than one episode and clips without one, a bar under the Episode bar says *12 clips have no episode* with **Assign…** (shows and ticks those clips, then opens Assign episode), **Set by folder** (Library › Source) and **Set by date** (Library › Notion, the date ranges).
  - Sent clips' new episodes go to Notion through the usual v1.18 writes.
- The Notion card's episode choice is now **Show** (All episodes by default): it narrows the Clips tab and the scene picker, and changes no clip's episode. A clip's scene is still matched against all the production's scenes, so it keeps its SC# whatever is shown.
- **Send**: each Production Assets record gets its own clip's episode (empty if none); Resolve gets that clip's Episode # and Episode Name (a value typed on the clip still wins). Every episode with sent clips gets its first clip (timeline order) as its **Still** when that's empty.
- **Footage folders**: the Library panel lists each folder with its name, path, clip and approved counts, and (linked projects) an **Episode** picker. **+ Add footage folder** asks which episode the folder is for when the project is linked. A clip's folder is the one it was found in, remembered after Managed Media moves it to 01_Selects. With more than one folder, each gets a colour dot (grey, steel, sand, sage, clay, stone, in the order added), shown on clip cards, in the clip panel (name, full path on hover), in the **Folder** filter (with counts) and the Library panel. **Folder** is also a clip-name token.
- **Dashboard** (one project): **By episode** and **By folder**, each with clips, approved and sent.

## Notion link (v1.14)

Optional. Notion plans, First Assist logs the footage, Resolve cuts. A project that isn't linked works exactly as before, and people without a Notion token never see any of this.

- **Connect:** Settings › Notion. Save a Notion internal integration token (stored in `library/secrets.json`, next to the Claude key), then enter the five database IDs (Video Productions, Video Episodes, Scenes, Characters, Production Assets) and click **Check databases**. The IDs are stored in the library settings, never in the code. The current Notion API version (2025-09-03) uses data source IDs; a database ID is accepted and its first data source used. Each database must be shared with the connection (in Notion: ••• › Connections), and so must Video Series, for the Series name.
- **Link a project:** Library panel › **Link to Notion production…** lists the shared Productions. One project links to one Production. The card shows File Code, Series, an Episode choice (All episodes, or one), the number of scenes and Characters (matched to People by name), with **Refresh from Notion**, **Open in Notion** and **Unlink…**. Linking and refreshing only read from Notion. Unlinking keeps everything on the clips.
- **What comes from Notion (wins over typed values while linked):** Production Name, Program Name (from Video Series), Episode # and Episode Name, shown as “from Notion” in the Metadata panel's Project details. File Code becomes the **Project** clip-name token. A new **SC#** token gives the scene number (SC04).
- **Scenes:** the scene list is the Production's scenes (linked to the Production, or only to one of its Episodes, as when scenes are added from an Episode page), narrowed to the chosen episode (scenes with no episode stay in). The Scene field becomes a picker (`SC04 Bus`), also when editing several clips together. Clips store the Notion scene's name; matching is by name, ignoring case. **Scenes not in Notion** in the Library panel lists other scene names on clips, with **Map to** a Notion scene. First Assist never creates scenes in Notion. **Refresh** follows scenes renamed in Notion: the link keeps each scene's Notion ID, so when the same scene comes back with a new name, every clip using the old name (your choice or the AI's) gets the new one. A scene deleted in Notion leaves its clips under Scenes not in Notion.
- **Inherited from the scene:** Slug: Heading → Environment, Slug: Time → Day / Night, Slug: Location → Location (v1.17), unless the clip has its own value. Location goes to Resolve's Location field and the Production Assets record's Location. With no value on the clip or the scene, Notion's Location falls back as before: the project's Location, then the GPS place name.
- **Full slug line (v1.17):** Link and Refresh also read the scene's `\ Slug Line` formula (stored as `slug`, with `location`). The clip panel's "From the scene" note and Metadata › Scene show it as Notion gives it, e.g. *EXT. PARK - AFTERNOON*; if the formula is empty it's built from the parts that are set. First Assist only reads the Scenes database, never writes to it.
- **AI:** the describer chooses only from the Notion scenes (or none), and Tidy scenes uses them as fixed anchors.
- **Day / Night and Environment** use Notion's lists: MORNING, MIDDAY, AFTERNOON, EVENING, NIGHT, UNKNOWN and INT., EXT. Earlier values (Day, Night, Dawn, Dusk, Interior, Exterior) stay on existing clips and still show in the menus. Sent to Notion they become Night → NIGHT, Dawn → MORNING, Dusk → EVENING, Interior → INT., Exterior → EXT.; Day is left empty. `resolve-tests/First Assist - Day Night Test.lua` checks that Resolve accepts the new values: all 8 worked in Resolve 21 (free) on 25 Nov 2026. Every clip sent to Resolve is also tagged **Good Take** (Resolve's Tag field; `SetMetadata("Tag", "Good Take")`), checked with `resolve-tests/First Assist - Good Take Test.lua` on 25 Nov 2026. The "Good Take" and "Take" fields aren't used: Take is the free-text take number. Resolve's **camera fields** are filled from what First Assist read off each file (ffprobe, the Sony clip XML, ExifTool when installed): Camera Manufacturer and Camera Type (split from e.g. "Sony A7R II"), Lens Type, Focal Point (mm), ISO, Camera Aperture, Shutter Speed, Shutter Angle, White Point (Kelvin) and Camera FPS; only fields with a value are written. Checked with `resolve-tests/First Assist - Camera Fields Test.lua` (14 of 16 accepted; the plain "Shutter" field refuses script values, so it isn't used). Notion's Camera gets one line, e.g. "Sony A7R II · ISO 800 · f/11 · 1/125 (72°)".
- **Send:** two toggle switches, **Send to Resolve** and **Send to Notion** (linked projects; remembered per project). Managed Media moves files only when Resolve is on. Each approved clip gets one Production Assets record, found again on later sends by **Sorter Clip ID** (`<project id>/<clip id>`), so there are no duplicates. First Assist writes: Caption (clip name), Production, Episode, Scene (empty if not in Notion), Scene Abbrev, Characters (confirmed or green-light people; a Character is created with just the name if missing), Clip, Duration (sec) (in to out), File Format (option added if missing), Shot Size, Camera Angle, Camera Movement (mapped, below), Still (the middle thumbnail, uploaded again only when it changes), Title, Description, Keywords (comma-separated text), Rating, Role, Day / Night, Environment, Location, Source In, Source Out (timecode), Camera, File Path, and notes in the page body. Asset Type `VideoCAM`, Platform `Camera` and Status `Selected` are set **only when the record is created**; Notion owns Status afterwards. The Production gets Clips logged, Approved, Sent and Last sent. Each record gets the Assets template's filmstrip icon (`movie`, purple) when it has no icon. The Production and each Scene with sent clips get a picture in their **Still** property (what Notion's galleries show) only when it's empty (a Still set in Notion is never replaced): the Production uses the project's picture (the frame chosen in First Assist, else the first approved 5-star clip, else the first approved clip), and a Scene uses its first clip in timeline order. The project's **Episode** (the one chosen in its Notion card; skipped with All episodes) gets the same treatment: an empty Still is filled with its first sent clip in timeline order (lowest SC#, then recorded time), or the project's picture if none of the sent clips are on its scenes; nothing else on the Episode is changed. Send also links each of the production's scenes that is linked only through an Episode to the Production itself (Notion doesn't do this on its own); it only adds to the relation. Sending to Notion runs in the background (Notion allows about 3 requests a second; the app waits and retries), with a summary in the Send panel. The clip panel shows **Open in Notion** once a clip has a record.
- **Labels:** First Assist keeps its short labels on screen and in Resolve; the Notion label is written only at Send. One table per field in `sorter/notion.py`:
  - Shot Size: EST, EWS, WS, MWS, MS, MCU, CU, ECU, OTS, Insert → `EST — Establishing Shot` … `OTS — Over the Shoulder`, `Insert`.
  - Camera Angle: Eye level → Eye Level, High → High Angle, Low → Low Angle, Dutch → Dutch Angle, Overhead → Birds Eye.
  - Camera Movement: Push in → Push; Static, Tracking, Handheld, Pan left/right, Tilt up/down, Pull out, Mixed as they are.
- **Notion schema:** `notion.schema_plan()` lists what's missing and `apply_schema()` adds it, sending existing options back unchanged. Nothing in Notion is ever removed or renamed. First Assist never changes AI asset records (VideoAI, StillAI, StillPHOTO, StillREF) or their fields, or any record it didn't create, apart from relations from its own records.
- **Scene numbers in Resolve:** for a linked project, Resolve's Scene field gets the label (`SC04 Bus`), and the draft timeline is ordered by scene number, then recorded time; clips whose scene isn't in Notion go last. Later Sends still only add new clips to the end of an existing draft timeline: delete or rename it in Resolve and run Apply Last Send again to rebuild it in scene order. Clip cards and the Scene filter show `SC04 Bus` too.
- **Templates:** Notion applies a template after a page is saved (the API can't send body blocks with it). Production Assets records are created **without** a template, because both Assets templates are for AI clips (they set Platform Freepik, and the default sets Asset Type VideoAI); the database's page layout still applies. The test Production, Episode and Scenes were given their default templates.
- **Settings:** the Notion section folds away under an arrow, closed once the token and all five databases check out.
- **Testing:** `FA_NO_SCRIPT_INSTALL=1` stops a test copy installing its Resolve script over the real “Apply Last Send”. A send that didn't install it (that setting, or the Scripts folder couldn't be written) says so in its message and under *Last sent* in the Send panel: Resolve's menu copy is still an earlier send's, with **Install in Resolve** (`POST /api/p/<id>/install-script`: copies the last send's own `_Resolve Import` script there, even under the setting, as you asked for it) and **Show in Finder**.

## People's names in titles and descriptions (v1.18)
- **People › a person:** optional **Born** (a year, `5/2013`, `14/5/2013` or `2013-05-14`; stored as `person["born"]` = `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, checked by `library.parse_born`). Only used to tell the AI each person's age on the clip's recording date (`tagger.age_text`, mirrored by `ageText` in index.html); never sent to Notion or Resolve. A chip shows the age range in the open project. **Use this name in AI titles and descriptions** (on unless `person["name_ai"] is False`).
- **Who can be named** (`tagger.named_people`): people you tagged (`review.people`) or recognised at or above the green level, minus `review.people_removed`, minus people turned off. First name = first word of the first name.
- **AI › Describe › Use people's names in titles and descriptions** (setting `ai_names`, default on): new descriptions are told who is in the clip and their ages, and use first names where the AI can tell who is who. `ai.names_for` records the people offered.
- **Name people in this project's clips:** for clips already described (`tagger.names_due`: an AI description, people to name, not offered those people yet, not both title and description typed by you). Text only (no frames), so about US$0.00013 a clip with Haiku. Rewrites the AI title and description; a title or description you typed is kept. The old text is kept in `ai.names_undo` for **Undo** (one clip, from the results card or the clip's Title note, or Undo all); a clip described again since is left alone. The results card is `names-run.json` in the project folder until Closed. **Name people in the selected clips** runs on just the clips you've picked (ticked, else the one in the player; `rmIds()`), even ones done before. Routes: `describe/names`, `names-info`, `names-undo`, `names-close`. Changed titles reach Notion and Resolve on the next sync or Send, like any title change.
- **Describe with AI › The selected clips** (v1.18): a fourth choice, the ticked clips or the one in the player ("The clip in the player: <title>"); greyed out when nothing is selected. Sent as `scope: "ids"`.
- **After a Send, keep sent clips in view** (v1.18): a Send to Resolve turns approved clips into Sent (Linked Media) or Ingested (Managed Media), so a Status: Approved filter then empties the grid. When the filter was Approved, the Send message gets **Show sent clips** (**Show ingested clips** in Managed Media), which sets the Status filter and closes the message. If the grid is later empty for the same reason, it shows "All N approved clips have been sent. Show sent clips · Clear filter" (`SENTHID` in `render()`; Clear filter resets Status only). The filter never changes by itself. A Notion-only Send doesn't mark clips Sent, so it gets nothing. Every message (`toast()`) now stays on screen while the pointer is over it, and closes up to 4 s after the pointer leaves.
