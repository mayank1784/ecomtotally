# Running ecomSetu on macOS

The app runs locally on your Mac and opens in its own window — nothing is sent
anywhere. Two ways to install it; **Option A is easiest.**

## Option A — Double-click launcher (recommended)

**One-time:** install Python 3.12 from <https://www.python.org/downloads/>
(the standard installer is fine).

1. Copy this project folder to your Mac (e.g. `~/ecomSetu`).
2. Open the `macos` folder and **double-click `ecomSetu.command`**.
   - First run installs components (a few minutes, needs internet).
   - macOS may say *"cannot be opened because it is from an unidentified
     developer."* → **right-click `ecomSetu.command` → Open → Open**, once.
3. A Terminal window opens (that's the app running — leave it open) and the
   ecomSetu window appears. To stop, close the Terminal window.

> Tip: make it double-clickable if Terminal complains — once, in Terminal run
> `chmod +x macos/ecomSetu.command`.

## Option B — Standalone ecomSetu.app (no Python needed to run)

Build once on a Mac; the resulting `.app` runs on any compatible Mac.

1. In Terminal: `bash macos/build-app.sh` (several minutes).
2. Result: **`dist/ecomSetu.app`** — drag it to **Applications**.
3. **First launch:** right-click `ecomSetu.app` → **Open** → **Open** (needed
   once because the app isn't notarized — see below).

### Gatekeeper / "unidentified developer"

The `.app` is **not code-signed or notarized**, so macOS quarantines it on first
run. Either:

- **Right-click → Open** the first time (then it launches normally after), or
- clear the quarantine flag once:
  `xattr -dr com.apple.quarantine /Applications/ecomSetu.app`

To remove this friction for customers you'd enrol in the **Apple Developer
Program** (US$99/yr) and code-sign + notarize the app; see
[docs/BUILD.md](../docs/BUILD.md#code-signing).

## Where your data lives
- Item master, saved companies, invoice numbers, the export log **and your
  license** are stored under **`~/.ecomsetu/`** (or the repo's `data/` folder in a
  source checkout). They persist between months and survive app updates.
- Uploaded reports and generated XML are temporary; downloaded XML goes to your
  usual Downloads folder.

## Troubleshooting
- **A browser tab opens instead of an app window** → no Chrome/Edge/Brave found;
  install one, or just use the tab. Force a plain tab with
  `export ECOMSETU_NO_APP_WINDOW=1` before launching.
- **Port already in use** → `export ECOMSETU_PORT=8600` then launch.
- **Window didn't open** → visit <http://localhost:8501> manually.
