# Running Jainco Tally XML Generator on Windows

The app runs locally on your PC and opens in your web browser — nothing is sent
anywhere. There are two ways to install it; **Option A is recommended.**

## What the app does

Converts monthly Amazon / Meesho / Flipkart reports into Tally Prime vouchers,
per GSTIN. When it launches it asks how you want to work:

- **🔌 Connect to Tally** — talks to a running Tally over its HTTP server. It
  lists your open companies, checks which masters (ledgers / voucher types /
  units) already exist, and imports vouchers **directly with one click** (or you
  can still download the XML). If Tally is on another PC on the same Wi-Fi, use
  **Scan Wi-Fi for Tally** to find it.
- **📥 Work offline** — the classic flow: enter company details yourself and
  **download** the import XML to load into Tally manually.

Two ways to build the vouchers, in either mode:

- **Per-invoice** (Import Data → Manage Data → Generate XML): one voucher per
  marketplace order.
- **Aggregated state-wise** (🧮 tab): one voucher per **platform + state** for the
  month — every HSN's sales, returns and Flipkart cashback netted into a single
  stock line — plus a **reconciliation** against each platform's own (state, rate)
  aggregate report (download the sample templates from that tab).

Companies are managed in **Tally Company** and switched from the sidebar; the
period is a Year/Month picker. Processing and imports show live progress.

### Connecting to Tally (one-time in Tally)

Enable Tally's HTTP server: **Gateway of Tally → F1 Help → Settings →
Connectivity → "TallyPrime acts as Server", Port 9000**. Open the company you
want to import into (its name must match the one you pick in the app). Then in
the app's start screen or **🔌 Tally Connect** tab, enter `localhost:9000` (or
the Tally PC's IP) and **Test connection**.

When connected the app also:

- **Skips vouchers already in Tally** for that month (queries Tally first), so
  re-importing never duplicates.
- **Creates only the masters that are missing** (voucher types, ledgers, stock
  items, units); the **Customize Master** tab shows ✅/⚠️ per master with a
  one-click **Create** for anything absent.
- Offers **History → 🧹 Clear a month in Tally** to delete this app's eCom
  vouchers for a month (e.g. if that month was booked by another tool before you
  switched) — irreversible, so keep a Tally backup.

### Logs

Every step (parse / build / import) is written to a rotating log next to the
database; view or download it under **History → 🧾 Logs**. A wrong file dropped
into the wrong slot is flagged and skipped rather than crashing the run.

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
