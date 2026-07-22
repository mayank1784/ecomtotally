# ecomSetu — Build, Packaging & Release

> Audience: whoever produces the distributable installers.
> Two distribution shapes per platform: a **launcher** (needs Python once) and a
> **standalone** bundle (no Python needed to run).

## 0. Icons (once / when the logo changes)

```bash
python scripts/make_icons.py
```

Generates `assets/icons/ecomsetu.ico` (Windows), `ecomsetu.icns` (macOS) and
transparent favicons. The `.icns` step requires macOS (`iconutil`).

---

## 1. Windows

### 1a. Launcher (Option A — simplest)
Ship the project folder. The user installs **Python 3.12** once, then
double-clicks `windows\ecomSetu.bat` (first run creates the venv + installs
`requirements.txt`).

### 1b. Standalone `.exe` (Option B)
On a Windows PC, after running the launcher once:
```bat
windows\build-exe.bat
```
→ `dist\ecomSetu\ecomSetu.exe` (a PyInstaller *onedir* folder with the app icon).
`console=True` in `windows/ecomsetu.spec` keeps the server window visible (close
it to stop) — reliable for Streamlit.

### 1c. Installer (recommended for customers)
Turn the onedir folder into a real installer with Start-Menu + Desktop shortcuts:
1. Install **Inno Setup 6** — <https://jrsoftware.org/isdl.php>.
2. Build: open `windows\installer.iss` in Inno Setup → **Build**, or
   `ISCC.exe windows\installer.iss`.
3. → `dist\ecomSetu-Setup-1.0.0.exe` — the single file you distribute.

Per-user install (no admin). User data in `%LOCALAPPDATA%\ecomSetu` is **kept**
on uninstall/upgrade. The `AppId` GUID in `installer.iss` must stay stable across
versions so upgrades replace in place.

---

## 2. macOS

### 2a. Launcher (Option A)
Ship the folder; user installs **Python 3.12** once, then double-clicks
`macos/ecomSetu.command`.

### 2b. Standalone `ecomSetu.app` (Option B)
```bash
bash macos/build-app.sh
```
→ `dist/ecomSetu.app` (windowless, `.icns` icon). Drag to `/Applications`.

### 2c. Code signing & notarization
The `.app` is **unsigned** by default → Gatekeeper requires right-click → Open
on first launch (or `xattr -dr com.apple.quarantine ecomSetu.app`).

To distribute without that friction (Apple Developer Program, US$99/yr):
```bash
codesign --deep --force --options runtime \
  --sign "Developer ID Application: <Your Name> (TEAMID)" dist/ecomSetu.app
xcrun notarytool submit dist/ecomSetu.app --apple-id <id> --team-id <TEAMID> \
  --password <app-specific-pw> --wait
xcrun stapler staple dist/ecomSetu.app
```
Optionally wrap in a `.dmg` for delivery.

---

## 3. What ships / what never ships

| Included | Excluded (never distribute) |
|----------|-----------------------------|
| `app/`, `core/`, `.streamlit/`, `samples/`, `assets/` | `secrets/` (the **private** signing key) |
| The embedded **public** verification key | Any `*.lic` customer license, the SQLite DB, marketplace reports |

The PyInstaller specs bundle only the first column; `secrets/` and `*.lic` are
gitignored and not referenced by the specs.

## 4. Versioning
Follows **Semantic Versioning 2.0.0** (`MAJOR.MINOR.PATCH`). Bump in:
`pyproject.toml`, `windows/installer.iss` (`MyAppVersion`),
`macos/ecomsetu-mac.spec` (`CFBundleShortVersionString`/`CFBundleVersion`), and
record it in [CHANGELOG.md](../CHANGELOG.md).

## 5. Pre-release checklist
- [ ] `python -m pytest -q` all green (106+).
- [ ] `python scripts/make_icons.py` run if the logo changed.
- [ ] Version bumped in all four places above + CHANGELOG updated.
- [ ] Windows installer built & launches; creates shortcuts; data survives reinstall.
- [ ] macOS `.app` built & launches (right-click Open path documented).
- [ ] Licensing gate verified with a freshly issued `.lic`.
