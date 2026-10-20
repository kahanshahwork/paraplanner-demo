# Kit service — setup from the Cloudflare dashboard

No command line for the setup. You paste one file into a web editor, click a few
things, and you have a working service with a page you can look at.

The only thing that stays on your machine is `publish_kits.py`, and it talks to
the Worker over normal HTTPS.

> **Want a second, separate Worker for your demo?** Follow this file once for
> the demo Worker, then read `DEMO-ENVIRONMENT.md` for how the two are kept apart
> and how a change is brought from the demo to the Worker your clients use.

---

## 1. Create the storage box

Cloudflare dashboard → **Storage & Databases** → **KV** → **Create a namespace**

Name it `paraplanner-kits`. That is all — nothing goes in it yet.

## 2. Create the Worker

**Compute (Workers)** → **Create** → **Start from Hello World!** → **Deploy**

Name it something like `paraplanner-kits`. It deploys a placeholder; ignore it.

Then **Edit code**, select everything in the editor, delete it, and paste the
whole of `worker.js`. Click **Deploy**.

## 3. Connect the storage box

Worker → **Settings** → **Bindings** → **Add** → **KV namespace**

- Variable name: `KITS`   ← must be exactly this, the code looks for it
- KV namespace: `paraplanner-kits`

**Deploy** again.

## 4. Set your admin secret

Worker → **Settings** → **Variables and secrets** (the section may be titled
**Runtime variables and secrets**; it is *not* the Secrets Store) → **Add**

- Type: **Secret**
- Variable name: `ADMIN_SECRET`   ← exactly this
- Value: a long random password you invent. This is what protects publishing and
  licence-issuing, so make it long and keep it in a password manager.

**Deploy**.

## 5. Look at it

Your Worker URL is on its overview page, something like
`https://paraplanner-kits.yourname.workers.dev`.

Open it in a browser. You get an admin page. Enter your admin secret and you
will see three kits marked **not published** and no licences. That is correct —
you have not published anything yet.

## 6. Publish the kits

This is the one step that runs on your machine, because the kits have to be
assembled in the right order first and a browser cannot do that reliably.

```powershell
setx PP_KIT_ADMIN_URL    https://paraplanner-kits.yourname.workers.dev
setx PP_KIT_ADMIN_SECRET your-admin-secret
```

`setx` only affects NEW terminals — close this one and open another. Then:

```powershell
cd C:\paraplanner-platform\kit-service
python publish_kits.py --dry-run     # check sizes and checksums first
python publish_kits.py               # publish
```

Refresh the admin page. All three now show **published**, with their version,
size and checksum.

The Worker recomputes the checksum on arrival and refuses anything that does not
match, and the script compares the server's answer against what it sent. A
truncated upload cannot become the kit your firms read.

## 7. Give a firm access

On the admin page, type the firm name under **Issue a licence** and press
**Issue**. A token appears **once**. Copy it.

Give them two lines for their `.env`:

```
PP_KIT_API_URL=https://paraplanner-kits.yourname.workers.dev
PP_KIT_API_KEY=pp_...
```

Issue one licence per firm, never a shared one. It costs nothing and it means
you can cut off a single firm and see who is fetching what.

## 8. Cutting someone off

Press **Revoke** next to their name. Their next fetch fails and their install
deletes its cached kits immediately, rather than coasting for the cache period.

A plain network outage is treated differently on purpose: that lets them keep
working from cache, because a bad afternoon at Cloudflare should not stop a
paraplanner finishing a Statement of Advice.

## Updating a kit later

Edit the files under `backend/app/kits/`, then `python publish_kits.py`. Every
firm picks it up on their next fetch. No redeploy, no installer, nothing sent to
anyone.

---

## What each thing does

| | |
|---|---|
| `worker.js` | the whole service — paste this into the dashboard editor |
| `publish_kits.py` | assembles kits in order and uploads them over HTTPS |
| `wrangler.toml` | only needed if you ever deploy from the command line instead |

## The two doors

`/kits/*` is read-only and needs a **firm token**. It can only hand back a kit.

`/admin/*` needs your **admin secret**. A firm token cannot reach it — so a
leaked firm token cannot publish a kit, revoke a competitor, or list your
customers. Verified by test.

---

# Part 2 — the control plane (usage, installs, versions)

This is optional. The kit service works without it; you just see nothing about
who is using the app.

## 1. Create the database

Cloudflare dashboard → **Storage & Databases** → **D1** → **Create database**

Name it `paraplanner-control`. Then open its **Console** tab, paste the whole of
`schema-console-clean.sql`, and run it. That one file is the complete schema, with
the comments removed, made for the dashboard console. (It is the
same tables as `schema-full.sql`, which you use if you ever run it from the
command line; a test keeps the two identical. The older `schema.sql` and
`schema-v2.sql` are each only a part - a database built from either alone fails
as soon as an install reports usage.)

## 2. Bind it to the Worker

Worker → **Settings** → **Bindings** → **Add** → **D1 database**

- Variable name: `DB`   ← exactly this
- Database: `paraplanner-control`

**Deploy**, then **promote the version to 100%** — a binding that is saved but
not promoted does nothing, which is the trap that cost an hour last time.

## 3. Paste the updated worker.js

Same as before: **Edit code**, select all, paste, Deploy, promote.

## 4. Point an install at it

In the firm's settings (or your `.env` while developing):

```
PP_CONTROL_URL=https://paraplanner-kits.<subdomain>.workers.dev
```

The licence key it already has is what authenticates it — no second secret.

## 5. Look at it

Your admin page now opens with usage: runs, tokens in and out, cached tokens,
how many people and teams, a breakdown per feature, per team, and every failure.
Below that, every installation with its version, OS and when it was last seen.

## What is stored, and what is not

Stored: opaque install, team and user ids; which feature ran; which model;
token counts; how long it took; whether it failed and a short reason.

Never stored: client names, case names, file names, document contents, CCM
contents, message text, prompts, completions, or the kit. The app filters to an
allowlist before sending and the Worker filters again on arrival — two
independent checks, because the cost of one being wrong is a firm's client
information in a database that was promised never to hold any.

Tested by deliberately sending client names and message text and confirming
none of it reaches the database.

## Telling installs to update

Under **Release**, enter a version and publish it. Every install learns about it
on its next heartbeat. It does not force anything — a firm mid-Statement of
Advice should not have the app restart under them.

## Fleet monitoring (0.7.14) — nothing extra to set up

Paste the new `worker.js` as in Part 2, step 3. The Worker creates the new tables
and columns itself the first time it is called (it checks once per instance), so
**`/admin/migrate` is optional**. The admin panel gains four screens: **Fleet**
(every machine, health, alerts, "Refresh all screens", reporting level, support
bundle), **Errors**, **Sign-ins**, **Changes**.

**Free tier.** Fleet reporting adds no new request type: health rides on the
hourly hello, and sign-in/error/health records ride on the usage batch that was
already being sent. Rough load per active install per day: about 170 Worker
requests and 390 KV reads. Fleet > "Cloudflare free tier today" shows today's
estimate against the limits (writes: 100,000 rows/day; requests: 100,000/day;
KV reads: 100,000/day). When any bar passes about 60%, upgrade the Worker to the
$5/month paid plan before it matters. Lowering **Reporting level** to *lean* or
*off* is the emergency valve; usage is always sent because it is the bill.

**Retention.** Sign-in/ops records 90 days, error groups 180 days, change audit
400 days, usage 400 days, support bundles 30 days. A bounded purge runs with
normal traffic (no cron needed).

**Support bundle.** Sent only when you press **Request support bundle** on a
machine. It holds the health snapshot and the last log lines with paths, file
names, emails, ids and long numbers removed. Names written as ordinary words in
a third-party log line cannot be recognised, so the privacy page says a bundle
exists.

## Password resets and the terms of use (0.7.14) — nothing extra to set up

Paste the new `worker.js`; it creates its own `reset_requests` table the first time it needs it. (`schema-full.sql` has it too, for a fresh database.)

**Owner forgot their password.** The firm presses "Forgot password" on their sign-in page and reads you a four-digit number. In the admin panel open **Resets**. Check that the firm, the PC name and the number match who is on the phone, then **Approve** (or **Deny**). The firm's screen moves on by itself and shows their user ID. An approval works once and lapses after 30 minutes. Requests are deleted after 60 days. Never approve one you did not just speak to someone about.

**The Copyright and Privacy Policy.** In the admin panel open **Terms**, edit the text, and Save. The first line is the title. The page understands a little markup: `## 1. Heading` starts a part, `**bold**`, `*italic*`, `- ` for bullets, `1. ` for numbered items, and `| a | b |` rows (with a `| --- | --- |` line under the first) for tables. Anything else is a paragraph, and tags typed into the box are shown as words, never run. Maximum 60,000 characters.
- Tick **new version** when the meaning changed: everybody is asked to accept again at their next sign-in.
- Leave it unticked for a typo fix: nobody is asked again.
- Installs pick up the change the next time they report in (once, in the background). Until then, and if they never can, they show the copy built into the app.
- The short copyright notice (the bar before sign-in) is not edited here. It is fixed in the program, so it cannot be removed from the Worker side.
- To start from the current text, copy the contents of `backend/app/legal/terms.md`.

## Updating, repairing and removing ParaIQ on a client PC (0.7.15)

Everything below is done from your side. A client never runs a script, opens a console or presses anything.

**How it works in one paragraph.** Every PC has a small update service (a Windows scheduled task, running as the system account, started at boot and every four hours). It asks the Worker whether there is an order for it. An order is *signed on your PC with your private signing key*; the PC checks the signature against the public key that was installed with it. The Worker only passes orders and packages along, so a hacked Worker, a hacked admin page or a stolen licence key cannot make a client's PC install or delete anything. Without your signature nothing verifies.

### One-time: make your signing key (do this before the first 0.7.15 build)

```powershell
python installer\updater\release_keys.py new D:\Keys\paraiq-signing.key
```

- Choose a folder that is **not inside any repo and not synced** to OneDrive, Google Drive or similar. Keep an **offline copy** (a USB stick in a drawer). Never paste the key into a chat, an email, the Worker or the admin panel.
- It prints the public key and writes `installer\updater\pubkey.txt`. **Commit that file**: every install carries it. The build refuses to run without it.
- Lose the key and no installed PC can be updated again from here (you would have to run a full installer, carrying a new public key, on each PC). Anyone who holds the key can install code on, or remove ParaIQ from, every client PC.
- In the admin panel (**Settings → Signing key file**) type the file's **path**. The panel never stores the key, only the path, and shows the public half so you can compare it with `pubkey.txt`.
- The demo and the live apps can share one key (orders and releases are also tied to their channel, so a demo order is useless on a live PC).

### Every release

1. Build as usual, but give the build your key's path: `$env:PARAIQ_SIGNING_KEY = "D:\Keys\paraiq-signing.key"; python installer\build.py`. Next to the bundle it writes `installer\build\release-<channel>-<version>\` (a zip plus `release.json` and `release.sig`). A key that does not match `pubkey.txt` stops the build.
2. Admin panel → **Updates** → type that folder's path → **Upload release**. The panel checks the signature and that the zip is the one that was signed before sending anything.
3. Click **Update** on one PC first (yours, or a friendly firm). When its row shows the new version and "ok", use **Update every PC** (type ALL).
4. The PC downloads, checks every file, tries the new code in a trial run, **waits until nobody is mid-run**, stops the app, keeps a backup, swaps the files, proves they are the right ones, starts the app, and checks that the **new** version answers. If anything fails after the app was stopped it puts the old files back and starts the old app, and says so under *What the PCs reported*.
5. **Repair** re-lays every file of the same release on one PC (a damaged install). It is the same procedure.

An order lasts 7 days (the PC acts on it at its next check; a laptop that was off acts on waking). Cancel removes it from the Worker; a PC that already fetched it may still act, so the expiry is the hard stop.

**What cannot be updated remotely.** The interpreter and its libraries (the `python` folder) are never replaced. A release whose `requirements.txt` changed is reported as *needs the full installer*. A PC that is not on 0.7.15 has no update service yet: **0.7.15 itself goes to each PC as a full installer, once.** After that, remotely.

### The kill switch (Remove ParaIQ)

Updates → the PC's row → **Remove ParaIQ…**. You must type the firm's name exactly and the word REMOVE. It names **one PC**; there is no "remove from all". At the PC's next check it stops the app and runs the program's own uninstaller, then deletes what is left of the program folder. **The firm's data folder is never touched**, and the code refuses to remove anything if the data folder and the program folder could overlap. A note is left in the data folder saying the licence has ended and the data is theirs to keep.

- It works for a PC whose licence you have **paused or withdrawn**: such a PC is told about removal orders and nothing else. (Withdraw the licence in the panel first if you want the app to stop at once; do not delete the firm, or the PC has nothing to ask.)
- Only an **explicit, signed order** removes anything. A refused or failed network request (HTTP 401/403 on the lease, no internet) never triggers it.
- It reaches only PCs that can reach the Worker. A PC kept offline keeps running until its lease runs out (the existing lock). The order lasts 14 days.
- **Have the right in your agreement before you use it.** Remotely removing software from a customer's computer without their agreement can create liability (for example under the Information Technology Act 2000, ss. 43 and 66). Ask your lawyer to add a clause to the licence or policy: that the supplier may remove the program remotely when the licence ends or is breached, that the customer's data is left untouched, and how much notice is given. The current policy text does not say this. This is not legal advice.

### One firm having trouble: diagnostic mode (no new Worker)

Updates → the PC's row → **Diagnostic mode…** (hours, at most 72). For that one PC only, for that time: full reporting even if the fleet is on "lean", ten times the normal daily limit, and a list of every ParaIQ process on the PC with its start time. It switches itself off. Nothing extra is sent that identifies a client or a case.

Why not a second Worker for that firm? Cloudflare's free limits are **per account**, so a second Worker in the same account shares the same limits; only a separate account separates them, and then you pay in two places and keep two of everything. Instead: each install sends at most 300 operations and 100 error groups a day (a fuse for a crash loop; usage is never capped), a sick PC can be put in diagnostic mode for a while, and the **Fleet** screen shows the free-tier meter. When the meter passes about 60%, move the Worker to the paid plan (about US$5 a month; check the current price).

### "The app is running but it is an older build": what to look at

Fleet → the PC → Details shows, from the health snapshot:

| What you see | What it means |
|---|---|
| `install.stale = true` | The files on disk are newer than the running process: the update was copied in but the old program is still running. Send a **Repair** (it restarts the app), or ask them to sign out and in once the app restarts. |
| `ui_seen` lists an older screen build than `ui_build` | A browser tab is holding old pages. It reloads itself on its next request; an open tab left overnight can lag. |
| `install.others` is not empty, or `install.app_dir` is not where you expect | Another ParaIQ folder (a demo, an old copy) exists and the shortcut may start that one. |
| `install.exe` / `app_dir` / `port` differ from the others | Which copy is actually answering. |
| `updater.state` / `last_outcome` | What the update service last did on that PC: `ok`, `rolled_back`, `refused`, `needs_full_installer`... |
| `updater` is missing | This PC has no update service (a build before 0.7.15): it needs the full installer once. |
| `integrity = bad` + file names | Files differ from the shipped build (antivirus quarantine or a locked file): Repair. |
| `capped` | The PC hit its daily send limit, which usually means something is looping. |
| diagnostic mode → `diag.processes` | Every ParaIQ process on the PC, with start time and path: shows an old process still serving. |

### Check the update service on a real PC (not yet done)

The tests prove every decision the update service makes, and the real Worker and the update service talk to each other over HTTP in a test. They do **not** prove the Windows parts. On a test PC, as administrator, after installing the 0.7.15 installer:

```powershell
schtasks /Query /TN "ParaIQ DEMO Updater" /V /FO LIST          # the task exists, runs as SYSTEM
& "C:\Program Files\ParaIQ-Demo\python\python.exe" "C:\Program Files\ParaIQ-Demo\updater\updater.py" --selftest
& "C:\Program Files\ParaIQ-Demo\python\python.exe" "C:\Program Files\ParaIQ-Demo\updater\updater.py" --now
& "C:\Program Files\ParaIQ-Demo\python\python.exe" "C:\Program Files\ParaIQ-Demo\updater\updater.py" --status
```

Then try, in this order: an Update order, a Repair, an Update while a review is running (it must wait), a deliberately broken release (it must roll back), and last a Remove on a spare PC. Things to watch: that the app comes back **in the signed-in person's session** (tray icon, Word) after an update, that the uninstaller leaves the data folder, and that Sophos does not block the scheduled task.
