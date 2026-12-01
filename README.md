# TempAccess AD

*Time-limited Active Directory group access, granted and removed on schedule, tracked by Jira ticket.*

TempAccess AD manages temporary membership in Active Directory groups. Every access request is
recorded with its Jira ticket, user, group and access period. Access can be granted and removed
manually or automatically at a set date and time, including on chosen weekdays. A shared database
keeps a full audit trail, and several admins can work at the same time.

**Main features**
- Grant / remove AD group membership tied to Jira tickets
- Access windows with dates, times and weekday repeats — one record or a separate record per day
- Manual or automatic grant and removal, in any combination
- Dashboard: starting today, ending today, ending soon, expired
- Check against AD: finds manual changes, renamed or disabled accounts, leftover memberships
- Full audit log with Excel / CSV export; PDF, Excel and CSV reports
- Optional e-mail notifications with editable templates (Armenian supported)
- Shared database on a network share with conflict protection, repair, daily local backup, self-update

**Version 1.0.0** · Open this help any time with **❓ Help** in the top bar.

> A Windows desktop application for managing Active Directory group access — track Jira tickets, set access windows, grant/remove AD group membership, and export audit records.

---

## Table of Contents

1. [Requirements](#requirements)
2. [Installation & Launch](#installation--launch)
3. [First-Time Setup](#first-time-setup)
4. [Settings Reference](#settings-reference)
   - [LDAP Connection](#ldap-connection)
   - [Allowed Groups](#allowed-groups)
   - [General — Jira & Colours](#general--jira--colours)
5. [Dashboard](#dashboard)
6. [Records Tab](#records-tab)
   - [Adding a Record](#adding-a-record)
   - [Username Autocomplete](#username-autocomplete)
   - [Calendar Date Picker](#calendar-date-picker)
   - [Duration Calculation](#duration-calculation)
   - [Jira Ticket Link](#jira-ticket-link)
7. [Status Lifecycle](#status-lifecycle)
8. [Action Rules](#action-rules)
9. [Granting Access](#granting-access)
10. [Removing Access](#removing-access)
11. [Multi-Select Operations](#multi-select-operations)
12. [Search & Filter](#search--filter)
13. [Sorting](#sorting)
14. [Export](#export)
15. [Data Files](#data-files)
16. [Editing JSON Files Directly](#editing-json-files-directly)
17. [Running Without a Console Window](#running-without-a-console-window)
18. [Building an EXE](#building-an-exe)

---

## Project Structure

```
TempAccess AD\
├── main.py                 Start the program (python main.py)
├── README.md               This help (also shown by ❓ Help)
├── requirements.txt
├── icon.ico
├── core\                   Settings, database, version, startup
│   ├── app.py              Application startup, error handling, update check
│   ├── config.py           config.json, local folders, recent databases, window state
│   ├── models.py           SQLite database: records, audit log, locks, repair, backup
│   └── version.py          APP_VERSION
├── services\               Work that is not on screen
│   ├── ldap_connector.py   Active Directory connection and lookups
│   ├── access_ops.py       Grant / remove one record (with checks)
│   ├── scheduler.py        Automatic grant / remove
│   ├── ad_check.py         Compare records with AD (Check AD)
│   ├── notifier.py         E-mail notifications and templates
│   ├── updater.py          Self-update from the update folder
│   ├── exporter.py         CSV / Excel export
│   └── pdf_export.py       PDF report
└── ui\                     Windows and dialogs
    ├── main_window.py      Main window: dashboard, records table, toolbar
    ├── db_picker.py        Open Database window
    ├── record_dialog.py    Add / edit record, calendar, username autocomplete
    ├── settings_dialog.py  Settings (LDAP, groups, general, e-mail, templates, data)
    └── dialogs.py          Audit Log, Group Summary, Extend, Excel Import, Check AD, Rename User
```

`config.json` is created in the program folder (next to `main.py` / the exe), not inside `core\`.

---

## Requirements

| Requirement | Version |
|---|---|
| Python | 3.9 or later |
| Operating System | Windows (domain-joined recommended) |
| ldap3 | `pip install ldap3` |
| openpyxl | `pip install openpyxl` (Excel export only) |

Tkinter is included with standard Python on Windows. On Linux: `sudo apt install python3-tk`

---

## Installation & Launch

**Option 1 — Double-click (no console window)**

Double-click `TempAccessAD.vbs`. The app opens silently with no CMD window.

**Option 2 — From CMD (no console)**

```cmd
wscript "C:\path\to\TempAccess AD\TempAccessAD.vbs"
```

**Option 3 — Desktop shortcut with icon**

Right-click `CreateShortcut.ps1` → **Run with PowerShell**.
A shortcut with the blue lock icon appears on your Desktop.

**Option 4 — Direct Python (with console)**

```cmd
cd C:\path\to\TempAccess AD
pip install -r requirements.txt
python main.py
```

**Option 5 — Compiled EXE**

See [Building an EXE](#building-an-exe).

---

## First-Time Setup

1. Launch the app — it opens on the **Dashboard** tab.
2. Click **⚙ Settings** (top-right corner).
3. Configure **LDAP Connection** → click **Test Connection**.
4. Add groups in **Allowed Groups**.
5. Optionally set a Jira base URL in **General**.
6. Click **Save**.

The app connects automatically on startup if a server is configured.

---

## Settings Reference

### LDAP Connection

| Field | Description | Example |
|---|---|---|
| LDAP Server | Hostname or IP of your domain controller | `dc01.company.com` or `192.168.1.10` |
| Port | 389 for plain LDAP, 636 for LDAPS | `389` |
| Base DN | Root of your AD tree | `DC=company,DC=com` |
| User Search Base | Where to search for users (blank = Base DN) | `OU=Users,DC=company,DC=com` |
| Group Search Base | Where to search for groups (blank = Base DN) | `OU=Groups,DC=company,DC=com` |
| Use SSL | Tick for LDAPS (port 636) | ☐ |

**Authentication** uses your current Windows login automatically — no username or password is ever stored. The machine must be domain-joined. After a successful test, the dialog shows:

```
✓ Connected as:  DOMAIN\j.smith
```

The top bar also shows the connected identity:

```
● Connected  (DOMAIN\j.smith)
```

---

### Allowed Groups

This is the list of AD groups that can be assigned via the app. Only groups in this list appear in the **Group** dropdown when adding a record.

**Search from AD:**
1. Type part of a group name in the search box (or leave blank for all).
2. Click **🔍 Search AD** or press Enter.
3. Select one or more results (Ctrl+click for multiple).
4. Click **⬇ Add Selected** or double-click a single result.

**Add manually:**
Type the exact group CN and click **Add Manually**.

**Example allowed groups:**
```
VPN_Users
FileShare_Finance_ReadWrite
RemoteDesktop_Servers
AppAccess_CRM
```

---

### General — Jira & Colours

#### Jira Base URL

Enter the base URL of your Jira/service desk. The ticket number entered in each record is appended automatically.

| Setting | Example value |
|---|---|
| Jira Base URL | `https://jira.example.com/browse/` |

A live preview shows the full link as you type:
```
https://jira.example.com/browse/TICKET-001
```

In the Records table, clicking the **Jira Ticket** cell opens the ticket in your default browser. The cursor changes to a hand 🖐 when hovering over that column.

#### Status Colours

Customise the background and text colour for each status. Click either colour swatch to open the system colour picker.

| Status | Default Background | Default Text |
|---|---|---|
| Pending | `#DBEAFE` (light blue) | `#1E40AF` (dark blue) |
| Active | `#DCFCE7` (light green) | `#166534` (dark green) |
| Last Day ‼ | `#FED7AA` (light orange) | `#9A3412` (dark orange) |
| Expired | `#FECACA` (light red) | `#991B1B` (dark red) |
| Removed | `#F3F4F6` (light grey) | `#6B7280` (grey) |

Changes take effect immediately after clicking **Save**.

---

## Dashboard

The Dashboard is the default tab. It refreshes every time you switch to it.

### Stats Bar

Five summary cards across the top:

| Card | Colour | Shows |
|---|---|---|
| Total Records | Green | All records in the database |
| Pending | Blue | Records awaiting Grant Access |
| Active | Green | Currently active access |
| Last Day ‼ | Orange | Active access expiring today |
| Expired | Red | Records past their end date |

Panels: **Pending — Starting Today**, **Active — Ending Today**, **Ending Soon** (next N days,
set in Settings → General, with an 🔁 Extend button) and **Expired — Remove Access**.

### Three Panels

#### 🟢 Pending — Starting Today
Records with status **Pending** whose start date is today.
- Shows: Display Name, @username, Group, Jira ticket, date range, duration
- Button: **✓ Grant** — grants AD group membership immediately

#### 🟠 Active — Ending Today
Active records whose end date is today.
- Shows the same card info
- Button: **✎ Edit** — open the record to extend the end date if needed

#### 🔴 Expired — Remove Access
All records with status **Expired** (past end date, access not yet removed).
- Buttons: **✕ Remove** (removes from AD group) and **✎ Edit**

> The dashboard panels do not auto-refresh in the background. Switch away and back to refresh, or save/change any record.

---

## Records Tab

The Records tab shows all records in a sortable, filterable table with columns:

| Column | Description |
|---|---|
| Display Name | Full name from AD |
| Username | sAMAccountName |
| Jira Ticket | Clickable link (if Jira URL configured) |
| Group | AD group name |
| Start Date | Access start (YYYY-MM-DD) |
| End Date | Access end (YYYY-MM-DD) |
| Duration (days) | Inclusive count |
| Status | Colour-coded status label |

---

### Adding a Record

1. Click **+ Add** in the toolbar.
2. Fill in the fields (see below).
3. Click **Save Record**.

New records always start with status **Pending** — regardless of the start date entered. You must explicitly grant access via **✓ Grant**.

---

### Username Autocomplete

As you type in the **Username** field (2+ characters), the app queries AD in the background and shows a dropdown of matching usernames after a short delay.

| Action | Result |
|---|---|
| Type 2+ characters | Dropdown appears after ~350ms |
| Click a suggestion | Fills username and triggers full AD lookup |
| Press ↓ arrow | Move keyboard focus into the list |
| Press Enter | Select the highlighted item |
| Press Escape | Close the dropdown |

When a username is selected, the app also fills **Display Name** automatically from AD.

You can also type a full username and click **🔍 Lookup** to fetch the Display Name manually.

---

### Calendar Date Picker

Click the **📅** button next to either date field to open a popup calendar.

| Element | Description |
|---|---|
| ◀ / ▶ | Navigate to previous / next month |
| Day buttons | Click any day to select it |
| Blue highlight | Today's date |
| Bold blue | Currently selected date |
| Red numbers | Weekend days (Sat/Sun) |
| Today button | Jump to today and select it |

You can also type dates directly in `YYYY-MM-DD` format.

**Example:**
- Start date: `2026-05-01`
- End date: `2026-05-31`
- Duration shown: **31 days**

---

### Duration Calculation

Duration is **inclusive** of both start and end dates.

```
May 5, 2026  →  May 15, 2026
= (15 − 5) + 1 = 11 days
```

The duration label updates live as you change either date.

---

### Jira Ticket Link

Enter only the ticket **number/key** in the Jira Ticket field (not the full URL).

| Setting | Value |
|---|---|
| Jira Base URL (in Settings) | `https://jira.example.com/browse/` |
| Ticket entered in record | `HD-1042` |
| Full link shown/opened | `https://jira.example.com/browse/HD-1042` |

- A preview link appears below the field as you type.
- The **🔗 Open** button opens it in the browser.
- In the Records table, clicking the Jira Ticket cell opens the link directly.

---

## Status Lifecycle

```
                   ┌─────────────────────────────────┐
                   │                                 │
        [+ Add]    ▼          [✓ Grant]              │
          ──► PENDING ──────────────► ACTIVE ────────┤
                                        │            │
                              end date  │            │
                              passed    ▼            │
                                    EXPIRED          │
                                        │            │
                               [✕ Remove]            │
                                        ▼            │
                                    REMOVED ◄────────┘
                                                [✕ Remove]
```

| Status | Description | Auto-assigned when |
|---|---|---|
| **Pending** | Record created, no AD action taken | Always on record creation |
| **Pending / Starts Today** | Start date is today, not yet granted | Daily check at startup |
| **Active** | Access granted in AD | After **✓ Grant** |
| **Active / Started Today** | Granted and start date is today | Same as Active |
| **Active / Last Day ‼** | Active and end date is today | Automatically |
| **Expired** | End date has passed | Automatically (checked every minute) |
| **Paused (off-day)** | Recurring access, removed on a non-chosen weekday | Automation |
| **Removed** | Access removed from AD | After **✕ Remove** |

> **Note:** Expired status is detected automatically every 60 seconds. The app does **not** automatically remove access from AD when a record expires — you must click **✕ Remove** manually.

---

## Action Rules

Unavailable buttons are greyed out automatically when you select a row.

| Status | ✓ Grant | ✕ Remove | ✎ Edit | 🗑 Delete | 🔁 Extend |
|---|:---:|:---:|:---:|:---:|:---:|
| Pending / Starts Today | ✅ | ✗ | ✅ all fields | ✅ | ✗ |
| Active (any variant) | ✗ | ✅ | ✅ limited* | ✗ | ✅ |
| Paused (off-day) | ✅ | ✅ | ✅ limited* | ✗ | ✅ |
| Expired | ✗ | ✅ | ✅ limited* | ✗ | ✅ |
| Removed | ✗ | ✗ | ✅ limited* | ✗ | ✗ |

\* **Limited edit** = Username, Display Name, Automation and Notes. Usernames can be changed on
**every** record, including Removed ones (e.g. `a. aaaa` renamed to `a.aaaa` in AD).
If other records still use the old username, the app offers to rename them too.

---

## Automation (auto grant / auto remove)

Each record has an **Automation** setting in the record dialog:

| Option | Behaviour |
|---|---|
| Manual grant / manual remove | Default — exactly as before |
| Auto grant + auto remove | Granted automatically on the start date, removed automatically after the end date |
| Auto grant / manual remove | Granted automatically; when it expires it waits for you to click Remove |
| Manual grant / auto remove | You click ✓ Grant; removed automatically after the End Date (or on it, at *Remove at*) |

**Grant at / Remove at (HH:MM)** — optional times, checked every minute:

| Mode | Grant at | Remove at |
|---|---|---|
| Auto grant / manual remove | Granted on the Start Date at this time (blank = 00:00) | — (you remove manually) |
| Manual grant / auto remove | — (you grant manually) | Removed **on the End Date** at this time (blank = right after the End Date) |
| Auto grant + auto remove | Granted on the Start Date at this time | Removed **on the End Date** at this time (blank = right after the End Date, at midnight) |
| Recurring (weekdays ticked) | Granted at this time on each ticked day | Paused at this time each ticked day — a daily access window |

Example: Start 2026-12-01, End 2026-12-10, Grant at 09:00, Remove at 18:00 → access from
1 Dec 09:00 to 10 Dec 18:00. If no app with an LDAP connection is open at that moment, the action
happens as soon as one is (within the access window).

### Repeating access as separate records (any mode)

When **adding** a record (or using 📋 Copy Record), tick weekdays and keep
**"Create a separate record for each chosen day"** on. On save the app creates one record per matching
day between Start and End — same user, group, Jira ticket, notes, automation and times; only the date
changes (Start = End = that day). You confirm the list of dates first; max 400 records at once.
Each record is then independent: grant, remove, edit or delete it on its own.

- **Manual** and **Manual grant / auto remove**: ticked weekdays always create separate records.
- **Auto grant + auto remove** / **Auto grant / manual remove**: untick the box to keep the alternative —
  one record with a weekday schedule (below).

Example: Start 2026-12-01, End 2026-12-14, Mon + Wed ticked → 4 records: 2, 7, 9 and 14 Dec.

**Recurring on:** tick weekdays (e.g. Mon, Wed) to give access only on those days between the start
and end date. With *Auto grant + auto remove* the user is added on the ticked days and removed
(status **Paused (off-day)**) on the others. No days ticked = every day.

Automation runs every minute but only on **one** PC at a time — the first app that takes the shared
"scheduler" lease in the database. If that PC closes the app, another PC takes over within ~3 minutes.
It needs an LDAP connection. Every automatic action is in the Audit Log as `auto (PC:user)`;
a failed action is logged in red and retried after 30 minutes.

---

## Check against AD

**🔎 Check AD** compares every granted/removed record with the real group membership:

| Issue | Fix button |
|---|---|
| Username changed in AD (found via the account's permanent ID) | ✎ Fix username — renames all that user's records |
| Active, but NOT in group (removed by hand outside the app) | ✓ Re-grant, or ✕ Mark removed |
| Removed, but STILL in group | ✕ Remove from AD |
| User not found in AD | ✕ Mark removed |
| Account disabled / group not found | Information only |

Grant and Remove also find renamed accounts automatically and correct the username, and they
re-check AD afterwards — the record only changes status if the membership change really happened.

**✎ Rename User** renames one username on all of its records at once (with an AD check of the new name).

---

## Email notifications (optional)

Settings → **Notifications**. Off by default; uses your internal SMTP relay without a login.
Emails for: access granted, access removed, a daily summary (after 08:00, sent by one PC only)
of access ending soon / expired, and failed automatic actions. **Send test e-mail** checks the settings.
Option: *one e-mail per record* instead of one list per action.

### Message templates

Settings → **Templates**: edit the subject and body of every message (Armenian text works).
Placeholders in `{braces}` are filled in when sending; a mistyped one is left as typed, so it never
breaks sending.

| Message | Placeholders |
|---|---|
| Access granted / removed / paused | `{count}` `{records}` `{how}` `{performed_by}` `{date}` `{time}` — and with one e-mail per record (or a single record) also every record field below |
| Daily summary | `{date}` `{weekday}` `{days}` `{ending_today}` `{ending_soon}` `{expired}` `{count_ending_today}` `{count_ending_soon}` `{count_expired}` |
| Automatic action failed | `{count}` `{failures}` `{date}` `{time}` |
| Record line (how each record looks inside `{records}` and the summary lists) | `{display_name}` `{username}` `{group}` `{start}` `{end}` `{jira}` `{jira_link}` `{notes}` `{status}` `{automation}` `{schedule}` |

**👁 Preview** shows the message with sample data, **✉ Send as test** e-mails it, **↺ Reset to default**
restores the original. Templates are saved with the other settings on this PC.

---

## Several admins

- **Edit conflicts:** if someone else changed a record while you were editing it, your save is refused
  and the latest data is loaded — nothing is silently overwritten.
- **Version lock:** the database remembers the newest app version that opened it and refuses older
  copies, so outdated exes can't damage it again.
- **Updates:** set an *Update folder* in Settings → General. To publish a build, copy
  `TempAccessAD.exe` and a `version.txt` (e.g. `1.0.1`) there and bump `APP_VERSION` in `version.py`
  before building. Each PC offers the update at startup and restarts itself.

## Shortcuts

| Key | Action |
|---|---|
| Ctrl+F | Jump to search |
| F5 | Reload from database |

The window size and last tab are remembered per user.

---

## Granting Access

Granting access adds the user to the AD group via LDAP.

1. Select a **Pending** record in the table.
2. Click **✓ Grant** (only enabled for Pending rows).
3. Confirm the dialog.
4. Status changes to **Active**.

The app also refreshes the Display Name from AD during the grant operation.

**Example confirmation dialog:**
```
Add 1 user(s) to their AD groups?

  • John Smith  →  VPN_Users

[Yes]  [No]
```

---

## Removing Access

Removing access removes the user from the AD group via LDAP.

1. Select an **Active** or **Expired** record.
2. Click **✕ Remove**.
3. Confirm the dialog.
4. Status changes to **Removed** with a timestamp.

**Example:**
```
Remove 1 user(s) from their AD groups?

  • John Smith  →  VPN_Users

[Yes]  [No]
```

---

## Multi-Select Operations

Grant and Remove support multiple records at once.

| Selection method | How |
|---|---|
| Single row | Click |
| Add individual rows | Ctrl + Click |
| Range of rows | Shift + Click |
| Select all visible | Ctrl + A |

**Example — batch remove:**
1. Shift-click to select 5 expired records.
2. Click **✕ Remove**.
3. One confirmation dialog lists all 5 users.
4. All are removed from AD in one operation.
5. A summary shows successes and any failures.

If a mixed selection includes rows that cannot be acted on, those are skipped and you're asked to confirm before proceeding:
```
2 record(s) cannot be granted and will be skipped:
  ⚠ Jane Doe (active)
  ⚠ Bob Jones (expired)

Continue granting 3 eligible record(s)?
[Yes]  [No]
```

---

## Search & Filter

**Search box** — filters by Display Name, Username, Jira Ticket, or Group (case-insensitive, partial match).

```
Search: smith         → shows all records containing "smith"
Search: VPN           → shows all VPN group records
Search: HD-10        → shows tickets matching "HD-10"
```

**Status filter** radio buttons:

| Filter | Shows |
|---|---|
| All | Every record |
| Pending | Pending + Pending/Starts Today |
| Active | Active records only |
| Removed | Removed records only |
| Expired | Expired records only |

Search and filter work together — both apply simultaneously.

---

## Sorting

Click any column header to sort by that column. Click again to reverse the direction. An arrow (▲ or ▼) shows the active sort column.

| Column | Sort behaviour |
|---|---|
| Display Name | Alphabetical |
| Username | Alphabetical |
| Jira Ticket | Alphabetical |
| Group | Alphabetical |
| Start Date | Chronological (ISO format sorts correctly) |
| End Date | Chronological |
| Duration | Numeric |
| Status | Alphabetical by label |

**Default sort:** End Date descending (most recent first).

---

## Export

Export always applies to the **currently visible rows** (respects active search and filter).

### CSV Export
- Click **⬇ CSV** → choose save location.
- UTF-8 encoded, comma-separated.
- Opens in Excel, Google Sheets, or any text editor.

### Excel Export
- Click **⬇ Excel** → choose save location.
- Colour-coded rows by status.
- Frozen header row with auto-filter enabled.
- Includes a **Summary** sheet with counts by status.
- Column widths auto-fitted.

**Exported columns:**
Display Name, Username, Jira Ticket, Group, Start Date, End Date, Duration (days), Status, Created At, Removed At, Notes

**Example filename:** `ad_access_20260507_143022.xlsx`

---

## Data Files

The **application runs from local disk**; the **database lives on the network share**.

### Opening a database (every start)

Each time the app starts it shows an **Open Database** window (like KeePass):

| Action | Result |
|---|---|
| Pick from *Recent databases* + **Open** (or double-click / Enter) | Opens that DB |
| **Browse…** | Pick any `.db` file — mapped drive or `\\server\share\...` path |
| **Create New…** | Creates an empty TempAccess AD database at the chosen location |
| **Remove from list** / Del | Forgets a recent entry (the file is not touched) |
| **Exit** | Closes the app |

The file is checked (reachable, real TempAccess AD DB, integrity OK) before opening.
To change database while running, click **🗄 Database** in the top bar.
The open DB path is shown in the status bar; it turns **red** if the share becomes unreachable
and the app retries every minute.

### Files and locations

| File | Location | Purpose |
|---|---|---|
| `tempaccess.db` (any name — existing `adgroupmanager.db` works as is) | Network share (you choose) | Records, audit log — shared by all admins |
| `config.json` | Next to the app (local) | LDAP settings, allowed groups, Jira URL, colours |
| `recent_databases.json` | `%LOCALAPPDATA%\TempAccessAD\` | Your recent DB list |
| `backups\<name>_YYYYMMDD.db` | `%LOCALAPPDATA%\TempAccessAD\` | Automatic daily local copy of the DB (last 14 kept) |
| `app.log` | `%LOCALAPPDATA%\TempAccessAD\` | Error log |
| `ui_state.json` | `%LOCALAPPDATA%\TempAccessAD\` | Window size, last tab |

**Database changes made by version 1.0:** two small tables are added (`meta`, `record_options` —
automation settings and each user's AD ID). Your existing tables and columns are not changed.

### Network-share safety

- SQLite runs in classic rollback-journal mode (`journal_mode=DELETE`). **WAL mode is not
  used** — it does not work on network shares and was the main cause of crashes/corruption.
  Old databases are converted automatically on first open.
- Every DB operation is retried with back-off if the share hiccups or another user holds the lock.
- Changes made by colleagues on the same DB are picked up automatically within a minute.
- If AD is changed but the DB cannot be written (share down mid-operation), the app shows a
  clear warning listing the affected records instead of failing silently.

### Speed on the network share

- The app keeps one open connection to the database instead of reopening the file for every query.
- Opening only checks that the file is an TempAccess AD database. The full damage check
  (reads the whole file) runs in the background 30 s after opening; if it finds a problem you get a
  warning. You can also run it any time from the Open Database window: **🛠 Check & Repair**.
- The daily local backup starts ~2 minutes after opening and copies in small steps.
- Settings → Data → **🗜 Compact now** shrinks the file (everyone else must close the app first).
- `app.log` records how long each step took ("Opened/validated … in Xs", "Main window loaded in Xs").

### Restoring a backup

Copy a file from `%LOCALAPPDATA%\TempAccessAD\backups\` to the share and open it from the
**Open Database** window.

---

## Running Without a Console Window

| Method | Command |
|---|---|
| Double-click | `TempAccessAD.vbs` |
| From CMD | `wscript "TempAccessAD.vbs"` |
| Desktop shortcut | Run `CreateShortcut.ps1` once |
| Compiled EXE | `TempAccessAD.exe` (see below) |

The `.vbs` launcher uses `pythonw.exe` which suppresses the console window entirely.

---

## Building an EXE

Produces a single `TempAccessAD.exe` with no Python installation required on the target machine.

**Prerequisites:** Python + pip on the build machine (not needed on target).

**Steps:**
1. Open CMD in the `TempAccess AD` folder.
2. Run:
```cmd
build.bat
```
3. The EXE is created at `dist\TempAccessAD.exe`.
4. Copy it to each admin's **local disk** (not the share). `config.json` is created next to it; the database is chosen at startup.

**Include this README in the exe** so the ❓ Help button works without the file next to it —
add to the PyInstaller command (or `datas` in the .spec):
```
--add-data "README.md;."
```
(Alternatively just keep `README.md` next to `TempAccessAD.exe`.)

**Name, description and version in the exe's file properties** (right-click → Properties → Details):
add `--version-file file_version_info.txt` to the PyInstaller command (or `version='file_version_info.txt'`
in the .spec). When you publish a new version, change the version numbers in that file too.

**Renamed from "AD Group Manager":** name the exe `TempAccessAD.exe` (`--name TempAccessAD` or
`name='TempAccessAD'` in the .spec). Your database, `config.json` and settings carry over unchanged;
the local folder `%LOCALAPPDATA%\ADGroupManager` is copied to `%LOCALAPPDATA%\TempAccessAD` on first start.

**What `build.bat` does:**
```
[1/3] pip install pyinstaller ldap3 openpyxl
[2/3] Clean previous build
[3/3] pyinstaller TempAccessAD.spec --noconfirm
→ dist\TempAccessAD.exe
```

Expected size: ~40–60 MB (Python runtime + all dependencies bundled).

> If your company antivirus flags the EXE, whitelist it or submit for review — this is a common false-positive for PyInstaller executables.

---

## Troubleshooting

| Problem | Solution |
|---|---|
| `● Disconnected` on startup | Check LDAP server address in Settings → Test Connection |
| Username lookup returns nothing | Verify User Search Base in Settings matches your AD structure |
| Groups not found in AD search | Verify Group Search Base in Settings |
| App crashes on start | Check Python version (`python --version`) — must be 3.9+ |
| EXE flagged by antivirus | Whitelist the file or use the `.vbs` launcher instead |
| `records.json` won't save | File may be open in another program — close it and retry |
| Calendar won't open | Ensure you're clicking the 📅 button, not the date entry field |
| Jira link not clickable | Set Jira Base URL in Settings → General |

---

*TempAccess AD — built with Python, tkinter, ldap3*
*Created with [Claude](https://claude.ai)*
