# Going back to v1.16

v1.17 (the Binder Sections redesign) is a layout change only. If it ever needs to be put aside, this is how to get v1.16 back.

## Where things are

- `first-assist/` is the folder First Assist.app runs from. During the v1.17 work it stays on v1.16 (branch `v1.16-episodes`, tag `v1.16`).
- `first-assist-v1.17/` is a second checkout of the same repo, on branch `v1.17-redesign`. v1.17 runs from there, on port 8799, against `library-test`:

  ```
  cd "~/Movies/First Assist/first-assist-v1.17"
  FA_NO_SCRIPT_INSTALL=1 python3 sorter/server.py --port 8799 --library "../library-test"
  ```

- `library-backup-v1.16/` is a copy of the library made just before any v1.17 work. `library-test/` is the copy v1.17 is tested against.

## Switching the app back to v1.16

If the `first-assist/` folder was later moved to v1.17 (after a merge, say):

1. Quit First Assist (Quit at the foot of the sidebar).
2. In Terminal: `cd "~/Movies/First Assist/first-assist"` then `git checkout v1.16`.
3. Open First Assist again. The footer should say v1.16.

`git checkout v1.16-episodes` does the same and leaves you on a branch rather than a fixed point.

## Restoring the library backup

v1.17 doesn't change the data format, so this should never be needed. If it is:

1. Quit First Assist.
2. Rename `library` to `library-v1.17` (keep it, don't delete it, until you're sure).
3. Copy `library-backup-v1.16` and name the copy `library`.
4. Open First Assist.

Anything done in the app after the backup was made (new clips, edits, sends) is only in `library-v1.17`.
