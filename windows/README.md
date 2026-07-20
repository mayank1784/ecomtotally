# Running Jainco Tally XML Generator on Windows

The app runs locally on your PC and opens in your web browser — nothing is sent
anywhere. There are two ways to install it; **Option A is recommended.**

## What the app does

Converts monthly Amazon / Meesho / Flipkart reports into Tally Prime import XML,
per GSTIN. Two modes:

- **Per-invoice** (Import Data → Manage Data → Generate XML): one Tally voucher
  per marketplace order.
- **Aggregated state-wise** (🧮 tab): one voucher per **platform + state** for the
  month — every HSN's sales, returns and Flipkart cashback netted into a single
  stock line — and a **reconciliation** against each platform's own (state, rate)
  aggregate report (download the sample templates from that tab). Flipkart
  cashback is folded into the net.

Companies (one per GSTIN) are managed in the **Tally Company** tab and switched
from the sidebar; processing shows live progress.

---

## Option A — Double-click launcher (easiest, recommended)

**One-time:** install Python 3.12
1. Go to https://www.python.org/downloads/ and install **Python 3.12**.
2. On the first install screen, **tick "Add python.exe to PATH"**, then Install.

**Run the app**
1. Copy this whole project folder to your PC (e.g. `C:\JaincoTally`).
2. Open the `windows` folder and **double-click `JaincoTally.bat`**.
   - The **first run** installs components (a few minutes, needs internet).
   - Every run after that starts in a few seconds.
3. A black window opens (that's the app running — leave it open) and your
   browser opens the dashboard automatically. If it doesn't, go to
   **http://localhost:8501**.
4. To stop the app, close the black window.

**Make a desktop shortcut:** right-click `JaincoTally.bat` → *Send to* →
*Desktop (create shortcut)*. Rename it "Jainco Tally".

---

## Option B — Standalone .exe (no Python needed to run)

Build once on a Windows PC, then the resulting folder runs anywhere without
installing Python.

1. Do **Option A** once first (creates the environment).
2. Double-click `windows\build-exe.bat` and wait (several minutes).
3. Your app is created at **`dist\JaincoTally\JaincoTally.exe`**.
4. Copy the whole **`dist\JaincoTally`** folder wherever you like and run
   `JaincoTally.exe`. Right-click it → *Send to* → *Desktop* for a shortcut.

> Note: PyInstaller + Streamlit is occasionally finicky across versions. If the
> `.exe` misbehaves, use Option A (the launcher) — it's the same app and always
> works.

---

## Where your data lives
- Item master, saved companies, invoice numbers and the export log are stored in
  **`%LOCALAPPDATA%\JaincoTally\jainco.db`** (per Windows user). It persists
  between months and survives app updates.
- Uploaded reports and generated XML are temporary; the XML you download goes to
  your normal Downloads folder.

## Troubleshooting
- **"python is not recognized"** → Python 3.12 isn't installed or wasn't added to
  PATH. Reinstall from python.org and tick *Add python.exe to PATH*.
- **Port already in use** → set a different port before launching:
  `set JAINCO_PORT=8600` then run `JaincoTally.bat`.
- **Browser didn't open** → open http://localhost:8501 manually.
