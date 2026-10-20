# SP9a — one model list for everyone, and how updates actually work

38 files. Cumulative — includes SP7, SP7a, SP8 and SP9.

## Corrected from SP9

Model assignment was per-firm. It is now **one list, used by every firm**, under
a new **Models** section on the admin page. Change a model there and every
installation picks it up on its next heartbeat.

If you already pasted the SP9 worker.js, paste this one over it. Nothing is
lost — no firm had a per-firm assignment saved yet.

---

# HOW TO UPDATE AN INSTALLED PARAIQ

This is the part that was missing. Here it is properly.

## Why it is safe

Your data lives at `C:\ProgramData\Paraplanner\data`, completely outside the
app folder. `settings.json` — the licence key, the model key, the addresses —
lives there too. An update replaces the app folder and never touches that
folder. The installer's `AppId` never changes, so Windows treats a new version
as an upgrade of the old one rather than a second copy.

**Nothing is lost: not cases, not clients, not users, not the licence.**

## Step 1 — bump the version number

In `installer\paraplanner.iss`, line 12:

```
#define AppVersion     "0.5.0"
```

If you skip this, Add/Remove Programs keeps saying 0.4.0 and you cannot tell
the machines apart in the control panel.

## Step 2 — build

```powershell
Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
cd C:\paraplanner-platform\frontend ; npm run build
cd ..\installer ; python build.py
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" paraplanner.iss
```

The .exe appears at `installer\build\ParaIQSetup-0.5.0.exe`.

## Step 3 — update your own machine

Double-click `ParaIQSetup-0.5.0.exe` and click through it.

**This zip fixes something that would have bitten you here.** The installer had
no instruction to close a running app, and `pythonw.exe` lives inside the app
folder and holds files open. Installing over a running ParaIQ would have
replaced *some* files and reported success — leaving an app that starts with
half of it on the old version. `CloseApplications=yes` is now set, so the
installer shuts ParaIQ down first and does it properly.

At the end it offers "Start ParaIQ now". Take it.

## Step 4 — update your friend's machine

Send him `ParaIQSetup-0.5.0.exe` — email, WeTransfer, a USB stick, anything.

He double-clicks it and clicks through. That is the whole procedure. He does
**not** need to uninstall first, does not need his licence key again, and does
not lose any cases.

Two things he will see:

- **"Windows protected your PC."** The installer is unsigned. He clicks *More
  info* → *Run anyway*. This will keep happening until you buy an OV
  code-signing certificate.
- **A UAC prompt.** Expected — the installer needs admin for the firewall rule.

## Step 5 — tell installs a version exists

On the admin page, **Release** → type `0.5.0` → *Publish version*. Every
install is told about it on its next heartbeat, so the control panel shows you
who is still behind.

## If an update goes wrong

Reinstall the previous .exe over the top. The data folder is untouched either
way, so you lose nothing by going backwards. Keep the last two setup files.

---

## Setting the models

Admin page → **Models**. Four rows, one list, used by everybody:

| Task | What it is |
|---|---|
| Extraction | reading documents — must handle images and PDFs |
| Review | Initial Review |
| SoA chat | a case-bound chat turn — about 172,000 tokens each |
| Chat | an unbound chat turn — about 56 tokens |

Effort `auto` sends nothing and lets the model decide. Anything else is sent.

Leave a row blank and that task uses its built-in default — the page tells you
which ones are on defaults after you save.

## Reasoning effort

It was not doing anything, and you were right. Two causes: the app defaulted to
"Auto", which is deliberately sent as nothing; and the retry that strips a
rejected parameter was looking for the wrong key name, so it could never strip
the reasoning block. Both fixed. You now set the effort per task next to the
model.

## Deleting a firm

*Change a firm's configuration* → paste the licence hash → **Delete this firm**.
One confirmation. Their licence, machines and roster go. Their licence stops
working immediately. Usage history is kept as your billing record. Nothing on
their own computer is touched.

## Tests — 16 suites

```powershell
cd C:\paraplanner-platform\backend
python task_models_test.py ; python telemetry_durability_test.py
python activation_test.py ; python settings_test.py
python telemetry_diag_test.py ; python firstrun_test.py ; python usage_test.py
python backup_test.py ; python coverage_test.py ; python cancel_test.py
python office_shutdown_test.py ; python pipeline_test.py

cd ..\kit-service
node activation_test.mjs ; node control_test.mjs
node admin_page_test.mjs ; node firms_test.mjs

cd ..\installer
python iss_test.py     # fails until you set AppPublisher
```

## Still not done

- `AppPublisher` in `paraplanner.iss` is still `SET_YOUR_COMPANY_NAME`.
- No code signing, so SmartScreen warns on every install.
- `/api/models` still returns the live OpenRouter catalogue to a signed-in
  owner. Nothing in the UI calls it, but it is reachable.
