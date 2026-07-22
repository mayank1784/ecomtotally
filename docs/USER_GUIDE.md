# ecomSetu — User Guide

> Audience: end users. Aligned with **ISO/IEC/IEEE 26514** (user documentation).
> Platform install steps: [Windows](../windows/README.md) · [macOS](../macos/README.md).

## What ecomSetu does
Turns your monthly Amazon / Meesho / Flipkart reports into **Tally Prime
vouchers**, per GSTIN. It runs on your computer and opens in its own window;
nothing is sent anywhere. You can **download** the Tally import file, or connect
to a running Tally and **import in one click**.

## Install & launch
- **Windows:** double-click `windows\ecomSetu.bat`, or run the installer
  (`ecomSetu-Setup-*.exe`) and use the Desktop/Start-Menu shortcut.
- **macOS:** double-click `macos/ecomSetu.command`, or open `ecomSetu.app`
  (right-click → Open the first time).

Full platform instructions and troubleshooting are in the linked platform READMEs.

## First run — Activate (one time)
ecomSetu is licensed per device.
1. The activation screen shows your **Machine ID** (e.g. `A1B2-C3D4-E5F6`).
2. Send it to **MVNK Group** (for a floating licence, send the ID from each
   computer). You'll receive an `ecomsetu.lic` file.
3. Upload the `.lic` under **Install your license** → the app unlocks. The
   sidebar then shows `🔐 Licensed to … · seat X/Y`. It's **perpetual** (one-time).

## The screen at a glance
- **Sidebar:** connection mode, active **company**, and the **Period**
  (Year/Month). Everything you generate is for the selected company + month.
- **Top nav:** the steps, left→right. Each step has a **"Next →"** button.

## The steps

1. **🏢 Company** — your Tally companies (one per GSTIN). Add/duplicate/edit here;
   detailed ledgers & policies live in *Customize Master*.
2. **📥 Import Data** — upload each marketplace report (2-column grid). Not sure
   where to get them? Open **"Where do I download these reports?"**. Click
   **Process**.
3. **🛠 Manage Data** — review before generating:
   - **HSN check** — fix wrong-length codes (required) and accept legitimate
     multi-rate HSNs.
   - **New / changed items** — confirm so they're remembered next month.
4. **🧮 Aggregate + Reconcile** — build one voucher per **platform + state**;
   upload each marketplace's GSTR-1 report to reconcile. Check **Health checks**
   (all green) and the reconciliation table, then **Generate** / **Import**.
5. **⚙️ Customize Master** — party/tax ledgers, voucher types, stock-name
   strategy, date policies, and the B2C-Large split threshold.
6. **🔌 Tally Connect** — point at a running Tally (`localhost:9000` or a PC on
   your Wi-Fi) and test the connection.
7. **🕘 History** — export log, session **logs**, and tools to clear cached data
   or a month's vouchers.

## Connecting to Tally (one-time in Tally)
**Gateway of Tally → F1 Help → Settings → Connectivity → "TallyPrime acts as
Server", Port 9000.** Open the company you'll import into (its name must match
the one you pick in the app). When connected, ecomSetu creates only the **missing
masters** and **skips vouchers already booked** for that month.

## Where your data lives
Item master, companies, invoice numbers, the export log and your license are
stored per user (`%LOCALAPPDATA%\ecomSetu` on Windows, `~/.ecomsetu/` on macOS).
They persist between months and survive updates. Uploaded reports and generated
XML are temporary.

## Common questions
- **Uploaded the wrong file?** It's flagged and skipped — remove and re-upload.
- **Re-importing a month?** Safe — duplicates are skipped automatically.
- **Need another computer?** Send its Machine ID for an added seat (floating) or a
  new licence.
- **App opened a browser tab, not a window?** Install Chrome/Edge/Brave for the
  app-window look, or just use the tab.
