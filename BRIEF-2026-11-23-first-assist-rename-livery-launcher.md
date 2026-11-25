# Brief for Claude Code: Ingest Sorter becomes First Assist, with the studio livery and a Mac launcher

Written 23 November 2026 in the "Application Building" chat. Give me your plan first and wait for my OK before changing anything. Work in stages and stop after each one so I can check it.

Read `CLAUDE.md` first. The artwork is in `branding/` beside this brief.

**Before you start:** the Notion link work (v1.11, stage 1 is in the last commit) may be part-way through. Tell me where it stands. I'd rather finish or park it cleanly (committed, pushed) before the rename, so the two don't get tangled. Do this work on its own branch.

**Never touch the Video Drive.** No moving or renaming anything on it.

---

## Stage 1: the new name

Decided 23 November 2026: **Ingest Sorter is now First Assist.** It does the assistant editor's whole pre-edit job (ingest, log, select, prep for Resolve), with AI as the assistant, for solo creatives.

- Tagline to use where a subtitle fits (README, sidebar subtitle, GitHub description): **"AI logging and selects for DaVinci Resolve"**. There is an unrelated older Mac utility called "First Assistant"; the tagline helps keep us distinct.
- Change every user-facing name: page `<title>`, sidebar wordmark (`.wm`) and subtitle (`.wmsub`), launcher name, README, CLAUDE.md, messages and toasts, and anything Resolve shows (bin names, script names, metadata notes), if any say "Ingest Sorter".
- Internal ids (for example `"app": "footage-sorter"` in `/api/version`, Python package `sorter/`): only rename them if nothing depends on them. List them in the plan with your recommendation. Old Resolve import scripts already written onto the Video Drive must keep working or fail clearly.

### Folders on my Mac

Now: `~/Movies/Video Footage Sorter/footage-sorter/` (code) and `~/Movies/Video Footage Sorter/library/` (my projects, people, face data, API key).

Proposed: `~/Movies/First Assist/first-assist/` and `~/Movies/First Assist/library/`.

Before proposing the move, **search the library and the code for absolute paths** to these folders (project files, settings, Resolve import scripts, Notion settings, anything) and list what you find. Then give me the move as step-by-step instructions with a check after each step, and a way back if something goes wrong. If the move is risky, say so and we'll keep the folder names.

### GitHub

Rename the repository `shanehulbert/ingest-sorter` to `shanehulbert/first-assist`. Walk me through it step by step (I'm still learning GitHub): Settings › rename, then update the remote on my Mac (`git remote set-url`). GitHub redirects the old address, but update the README links anyway. Update the repository description to the tagline.

### Check for me after Stage 1

The app opens with "First Assist" everywhere I can see; my projects, people and API key are all still there; a Send to Resolve still works; GitHub shows the new name.

---

## Stage 2: studio livery (shared with Keyword Generator)

Decided on 23 November 2026. Both apps now share one look; the full record is in the project handover notes.

- **Icon:** three rounded bars getting shorter (clips narrowing) leading into a forward chevron, white on a solid purple rounded square. Files in `branding/`:
  - `first-assist-app-icon.svg` and `first-assist-app-icon-1024.png`: the Mac app icon, drawn on Apple's 1024 grid (824 px tile with margin).
  - `first-assist-tile.svg` / `first-assist-tile-512.png`: full-bleed tile, for the title area and touch icon.
  - `first-assist-tile-small.svg`: slightly heavier strokes for the 16 and 32 px browser tab icon.
- **Colours:**
  - Brand purple `#9333ea`: icon tiles only.
  - Wordmark `#a855f7`: the "First Assist" title text, flat. **Remove the red-to-orange gradient** on `.wm`.
  - AI colours stay exactly as they are (`#a58cf0`, `#6b4fb3`, `#2b2140`, `#e6dcff`, `#cbbcf7`).
  - **Orange `#e8873a` is for "your edits" only.** It's currently also the general accent (`--accent`, `--proj`, the Library band, the Managed Media tag and others). List every orange use in the plan and propose a neutral replacement for each one that isn't "something I changed". Don't make the purple the new general accent: it stays on the icon and wordmark.
  - Resolve clip colours (A-roll green, B-roll apricot) are unchanged.
- **Title area:** the tile icon (about 26 px) to the left of the wordmark in the sidebar.
- **Browser tab:** favicon (SVG plus 16 and 32 px PNG) and `apple-touch-icon` (180 px).

### Check for me after Stage 2

The tab shows the purple icon; the sidebar shows icon plus purple wordmark; the AI panel looks as before; orange only shows on things I changed.

---

## Stage 3: Mac launcher and Quit

Decided: it opens as a normal **browser tab**, not its own window.

- Build `First Assist.app` (a small app bundle: `Info.plist`, a shell-script executable, and an `.icns` made from `first-assist-app-icon-1024.png` with `sips` and `iconutil`, both built into macOS).
- Double-clicking it:
  1. checks whether the app is already running on port 8765 (`/api/version`);
  2. if not, starts the server in the background with no Terminal window, using the same Python the `.command` uses, logging to a file in the library folder;
  3. waits until it answers, then opens `http://localhost:8765` in my default browser.
- Add a **Quit** button in the app (sidebar or settings, your suggestion) that shuts the server down cleanly after a confirmation, and leaves the page saying it's stopped.
- Keep a `.command` launcher (renamed `Open First Assist.command`) as a backup way in.
- Tell me where to put the `.app` (Applications, so I can drag it to the Dock) with step-by-step instructions, including what to do if macOS blocks it the first time.

### Check for me after Stage 3

Open from the Dock: it starts, the tab opens, no Terminal window. Open again while running: no second copy. Quit button: it stops.

---

## Keep in step with Keyword Generator

Keyword Generator gets the same livery and launcher in its own brief. Use the same approach (same launcher script shape, same Quit behaviour, same favicon set-up) so the two apps stay alike. Don't change anything in Keyword Generator's folder from here.
