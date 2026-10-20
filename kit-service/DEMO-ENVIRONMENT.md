# The demo app — a separate copy of ParaIQ for trying changes first

You keep **two complete copies of ParaIQ**, each with its own Worker. Every change
lands in the **demo** copy first. When it has proved itself, a tool carries it to the
**live** copy that clients are given, after showing you exactly what will move.

```
   C:\paraplanner-demo                         C:\paraplanner-platform
   the DEMO app  (ParaIQ DEMO)    ── promote ─►  the LIVE app (ParaIQ)  ── installer ─► clients
   port 8001                       (you choose   port 8000
   data  ProgramData\ParaIQ-Demo     when)       data  ProgramData\Paraplanner
   demo Worker + licence                         live Worker + client licences
```

The two apps **install side by side on one PC** and share nothing: not the install
folder, data folder, port, firewall rule, Windows installer identity, sign-in cookie,
or licence. A live key is refused by the demo app and a demo key by the live app,
before anything is saved.

## What differs between the two copies — exactly one file

`backend\channel.json` says "I am the demo" or "I am live". Every other file is
identical, and `sync_apps.py` keeps it that way. That file is never compared or
copied.

---

# Part 1 — Cloudflare (the demo Worker)

If you already created the demo Worker, do **1.6 only**.

## 1.1 KV
Dashboard → **Storage & Databases** → **KV** → **Create a namespace** → `paraiq-kits-demo`.

## 1.2 D1
**Storage & Databases** → **D1** → **Create database** → `paraiq-control-demo`.
Open its **Console** tab, paste **all** of `kit-service\schema-console-clean.sql`, run.
The **Tables** list must show eight tables (`licences`, `machines`, `installs`,
`events`, `roster_teams`, `roster_members`, `release_channel`, `config`).

## 1.3 Worker
**Compute (Workers)** → **Create** → **Start from Hello World!** → name `paraiq-demo` →
**Deploy** → **Edit code**, select all, delete, paste all of `kit-service\worker.js`
→ **Deploy**.

## 1.4 Connect storage and database
Worker → **Settings** → **Bindings** → **Add**:
1. **KV namespace** — variable `KITS` — `paraiq-kits-demo`
2. **D1 database** — variable `DB` — `paraiq-control-demo`

## 1.5 The admin secret
Worker → **Settings** → **Variables and secrets** (may read **Runtime variables and
secrets**; *not* the Secrets Store) → **Add**:
- Type **Secret**, name `ADMIN_SECRET`, a long random password **different from live**.

## 1.6 Say that this Worker is the demo (new)
Same place → **Add**:
- Type **Text**, name `CHANNEL`, value `demo`

Then **Deploy** and **promote the version to 100%**. A change that is saved but not
promoted does nothing. This variable is how the apps tell a demo licence from a live
one. **Do not add it to the live Worker**; a Worker without it is live.

If you set this up before this update, also paste the **new** `worker.js` into the
demo Worker (it is what reports the channel), then Deploy and promote.

## 1.7 Check it
```powershell
$t = Get-Content "$HOME\ParaIQ-targets.json" -Raw | ConvertFrom-Json
Invoke-RestMethod "$($t.demo.url)/admin/status" -Headers @{ "X-Admin-Secret" = $t.demo.secret; "User-Agent" = "paraiq-promote/1.0" } | Select-Object worker_build, channel
```
It must print `channel` = `demo` and a `worker_build`. If `channel` is empty or
`live`, the variable is missing or not deployed.

---

# Part 2 — Your PC, one time

## 2.1 Targets file (names → Worker addresses)
`$HOME\ParaIQ-targets.json` holds your two Workers and their secrets, outside the
repo. You made it earlier; it needs a `demo` and a `live` entry. `live` is protected
(writing to it asks you to type `LIVE`).

## 2.2 The two admin panels
`.\run.ps1` (live, port 8020, red **LIVE** tag) and `.\run-demo.ps1` (demo, port
8021, amber **DEMO** tag) keep separate records and can run together.

## 2.3 Kits and settings on the demo Worker
Done earlier: `python publish_kits.py --target demo`, then
`python promote.py --from live --to demo`. After that, `python promote.py --from live
--to demo` shows everything `same` apart from the worker line.

---

# Part 3 — Make the demo app (once)

The update lands in the **live** folder first, because it is shared code. **Do not
build or hand out a live installer from it yet**: the demo is where it gets tried.

**3.1 Apply the update to `C:\paraplanner-platform`** (the move commands come with
the zip), then:

```powershell
cd C:\paraplanner-platform
python preflight.py                    # must end: PREFLIGHT PASSED
cd frontend ; npm run build ; cd ..    # the screens changed (the DEMO badge)
```

**3.2 Create the demo copy**
```powershell
python sync_apps.py seed --to C:\paraplanner-demo
cd C:\paraplanner-demo
python sync_apps.py status
```
`seed` copies the app, gives the copy its own `backend\channel.json`, and refuses to
write into a folder that already has files. `status` must say the two folders are the
same, with **isolation: OK**. The Worker section will show the `worker` line
**DIFFERENT** until the live Worker gets the new `worker.js` (Part 6).

> Screens: `node_modules` is not copied. Before you first change a screen in the
> demo, run `npm install` in `C:\paraplanner-demo\frontend`.

**3.3 Put the new `worker.js` on the demo Worker**: Part 1.6 (paste, `CHANNEL=demo`,
Deploy, promote), then 1.7.

---

# Part 4 — Build and install the demo app

```powershell
cd C:\paraplanner-demo\installer
python build.py
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" paraplanner.iss
```
`build.py` runs the tests first and says **DEMO** and port 8001 on its first lines.
The installer is `installer\build\ParaIQSetup-demo-<version>.exe`. Run it. It installs
**ParaIQ DEMO** (the wizard offers `C:\Program Files\ParaIQ-Demo`; any folder other than
the live app's is fine) with its own shortcut, and does not touch the live ParaIQ.

Start it from the **ParaIQ DEMO** shortcut. It opens `http://localhost:8001`, and an
amber **DEMO** badge is always visible bottom-left.

1. It asks for a licence key: paste the **demo** key (issued in the **demo** panel).
   A live key is refused with a message saying so.
2. It says it is waiting for approval. In the **demo** panel → **Firms** → your firm →
   **Approve** the machine. Back in the app press **Check again**.
3. Create your owner account. Its data lives only in `ProgramData\ParaIQ-Demo`; the
   live app's accounts and cases are untouched.

The live ParaIQ and the demo can run at the same time (`localhost:8000` and
`localhost:8001`) and you stay signed in to both.

---

# Part 5 — The ParaIQ that is installed at `C:\ParaIQ` now

It is currently pointed at the demo Worker (from the earlier attempt). Put it back on
live:

1. **Live** panel → **Firms** → your firm → make sure the licence is **active** (not
   paused).
2. Quit ParaIQ (tray icon → Stop), open it. If it shows the lock screen, choose
   **I have a new licence key** and paste your **live** key.
3. It is a live app again. Anything you want to try goes in the demo app from now on.

The new build fixes the lock screen so that entering a key takes effect immediately.
Older builds (like 0.7.6) keep the old lock until their next check, so there, quit and
reopen the app after entering the key and wait about two minutes.

---

# Part 6 — Day to day

**The rule: change the demo, try it, compare, promote.** Never edit live first.

| What changed | Try it on the demo | Bring it to clients |
|---|---|---|
| App code, screens | edit `C:\paraplanner-demo`, `python preflight.py`, build + install the demo | `python sync_apps.py promote` |
| Models, provider pins, rates | demo panel | `python kit-service\promote.py --from demo --to live` |
| Knowledge kit text | edit kit files, `publish_kits.py --target demo` | `promote.py --from demo --to live --only kits --apply` |
| `worker.js` | paste into the demo Worker, Deploy, promote | paste the same file into the live Worker |
| Release version announced | demo panel → Release | `promote.py --from demo --to live --only release --apply` |

## One command to see everything
```powershell
cd C:\paraplanner-demo
python sync_apps.py status
```
It lists changed/added files between the two apps, the version of each, and (when the
targets file exists) whether the Workers match. `python sync_apps.py diff
backend\app\services\lease.py` shows one file's changes. `--no-workers` skips the
Worker check.

## Promoting app code
```powershell
cd C:\paraplanner-demo
python sync_apps.py promote            # shows what would move; changes nothing
python sync_apps.py promote --apply    # tests the demo, asks LIVE, backs up, copies, tests live
```
- It runs **only from the demo folder**; running it from the live folder is refused.
- It runs the demo's tests first; failing tests stop it.
- You type `LIVE` before anything is written.
- Everything it overwrites is saved in `C:\paraplanner-platform\_promote-backup-<time>`.
- `backend\channel.json` is never touched, so live stays live.
- Files that exist only in live are left alone unless you add `--prune`.
- It then runs the tests on the live folder and tells you the next steps (rebuild
  screens if they changed, `python build.py`, compile).

## Changing `worker.js`
1. Edit it and change `WORKER_BUILD`.
2. Paste into the demo Worker, Deploy, promote to 100%, test.
3. Paste the **same file** into the live Worker (and do **not** add `CHANNEL` to it).
4. `python sync_apps.py status` — the `worker` line says `same`.

Deploy a changed `worker.js` to live **before** clients install an app build that
depends on it.

---

# Part 7 — Releasing to clients

1. Try the change in the demo app. `python preflight.py` passes in the demo folder.
2. Version number: `backend\app\version.py` and `installer\paraplanner.iss` in the demo.
3. `python sync_apps.py promote --apply` (Part 6).
4. In `C:\paraplanner-platform`: `cd frontend ; npm run build` if screens changed, then
   `cd ..\installer ; python build.py`, then compile with Inno Setup. It produces
   `ParaIQSetup-<version>.exe` (no `-demo`).
5. Give clients that file. Install it over their old one; their data is untouched.
6. When it has reached them, announce it:
   `python kit-service\promote.py --from demo --to live --only release --apply`.

---

# Safety, and what can never cross

- `sync_apps.py` and `promote.py` never copy licences, machines, usage, firm records or
  any OpenRouter key. A demo licence exists only on the demo Worker.
- A dry run is the default for both; nothing is written without `--apply`.
- Writing to live asks for the typed word `LIVE`.
- The demo app, panel and Worker are labelled **DEMO** wherever you look.
- Back up each side separately: both admin panels (**Settings → Export everything**) and
  both data folders (`ProgramData\Paraplanner` and `ProgramData\ParaIQ-Demo`).

# If something looks wrong

| You see | It means | Do this |
|---|---|---|
| `That is a live licence key, and this is the DEMO app` | A live key in the demo app | Use the demo key. If it IS the demo key, the demo Worker has no `CHANNEL=demo` (Part 1.6) |
| `That licence belongs to the DEMO service` (in the live app) | A demo key in the live app | Use a live key |
| `has no backend\channel.json` | The update is not applied to that folder | Apply it (Part 3.1) |
| `share port, …` | The two `channel.json` files collide | Fix the demo's `channel.json` |
| `Changes travel demo -> live only` | You ran promote in the live folder | Run it from `C:\paraplanner-demo` |
| `could not reach … 8001` / "Something is already using port" | Another program holds the port | Close it, or change `port` in the demo's `channel.json` and rebuild |
| Both folders show the same version but differ | Code changed without a new version | Raise the version before a live build |
| `worker` line DIFFERENT | The two Workers run different `worker.js` | "Changing worker.js" above |
| `ADMIN_SECRET is not set` / database error on a Worker page | Missing binding or not promoted | Parts 1.4–1.5, then promote to 100% |
| `the Worker rejected the admin secret` | Targets file secret ≠ Worker secret | Fix the file |
