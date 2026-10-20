# SP7a — activation. Read this before applying.

## If you already applied SP7, this replaces ONE file

`backend/activation_test.py` only. Nothing else changed. The suite cleared the
environment BEFORE importing `app.core.settings`, and that module calls
`load_dotenv()` at import — so `backend\.env` put every variable straight back
and the suite ran against your real licence key and your live Worker. Sixteen
assertions failed describing product bugs that do not exist.

**Check your control plane.** That run sent heartbeats and a roster to
`paraplanner-kits.kahanshah1306.workers.dev` with a freshly generated
`install_id` and your dev machine's real fingerprint. Look at Firms → your
licence: there may be an extra install row, and because the fingerprint matched,
your dev machine's `install_id` may have been rewritten to the test's. Neither
breaks anything, but delete the stray row so the machine list stays truthful.

25 files. Everything changed since the upload, cumulative.

## What changed, in one paragraph

A firm no longer types five settings. They type one licence key. The key
carries the address of the control plane inside itself, the control plane
answers with the firm name, the model key and the addresses, and signup is
refused until all of that has arrived. The model key never appears on a screen
and cannot be written through the settings API. Creating a team or a user now
pushes the roster within three seconds instead of at the next restart.

## Before you apply

The PowerShell block backs up first. If anything below is not true of your
working copy, stop and say so rather than applying:

- `C:\paraplanner-platform` is the repo, matching the 0.4.0 tree.
- No local edits since the zip you sent, to any of the 25 files listed at the
  bottom of this file.

## After you apply

```powershell
cd C:\paraplanner-platform\backend
python activation_test.py        # 39 checks — the new ones
python settings_test.py          # 50 — rewritten for the new contract
python firstrun_test.py ; python usage_test.py ; python backup_test.py
python coverage_test.py ; python telemetry_diag_test.py
python cancel_test.py ; python office_shutdown_test.py ; python pipeline_test.py

cd ..\kit-service
node control_test.mjs ; node admin_page_test.mjs ; node firms_test.mjs
node activation_test.mjs         # 20 checks — key format, approval gate
```

All fourteen suites passed here before this zip was made.

Then rebuild, in this order — the frontend build is NOT optional this time,
because the activation screen is a new component and a stale `dist/` will show
the old signup form on a machine that cannot sign up:

```powershell
Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
cd C:\paraplanner-platform\frontend ; npm run build
cd ..\installer ; python build.py
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" paraplanner.iss
```

## Deploy the Worker FIRST

Paste `kit-service/worker.js` into the Cloudflare dashboard **before** anyone
runs the new app. An app asking `/v1/activate` of an old Worker gets a 404 and
reports "activation was refused (404)", which is accurate and unhelpful.

No schema change. `firm_config` lives inside the existing KV licence record, so
there is nothing to migrate and nothing to roll back.

## Issuing a firm, start to finish

1. Open the admin page. **Issue a licence**: firm name, the OpenRouter key that
   firm's usage should bill to, and leave both address boxes blank — they
   default to the Worker you are looking at.
2. Copy the key. It reads `pp1.<address>.<secret>` and is shown once.
3. On the firm's host machine, install and open ParaIQ. One box. Paste the key.
4. It says **waiting to be approved**. That is correct — approve the machine in
   the control panel, then press *Check again*.
5. They create the owner account. The firm name is already filled in, from the
   licence, and cannot be typed.
6. Teams and users appear in the control panel within about three seconds of
   being created.

## Your two live installs

Both are already configured, so both satisfy `is_activated()` and neither will
see the activation screen — they carry on working. What they will NOT have is a
`pp1` key, so their control address comes from their stored settings, which is
what they already use. Nothing to do unless you want to move them onto the new
scheme, in which case: issue each a new key and paste it into Settings →
Licence key.

## Rotating a key, or moving the control plane

- **Rotate a firm's model key**: admin page → *Change a firm's configuration* →
  paste the licence hash and the new key. Their next activation or heartbeat
  picks it up. Their licence key does not change.
- **Move to a new Worker, domain or Cloudflare account**: set the new address
  on each firm's configuration. Their next heartbeat carries it home and the
  install rewrites its own settings. The old address needs to answer once, not
  forever. New keys issued from the new Worker carry the new address already.
- **If an install misses that window**: the activation screen has an
  *Activation address* disclosure. Owner types it once.

## Still open, unchanged by this zip

- `paraplanner.iss` publisher is still `SET_YOUR_COMPANY_NAME`, so `iss_test.py`
  still fails. Set it before the next build.
- Telemetry still sends from an in-memory queue and still drops a batch on a
  failed send. **This is Step 2** and it is the reason a run showed up on your
  OpenRouter bill and not on the dashboard. Not in this zip.
- Owner/team attribution is still wrong: an owner's runs are stamped with
  `resolve_team()`, which falls back to the oldest team. **Step 3.**

## The 25 files

backend/app/services/activation.py            NEW
backend/app/routers/activation.py             NEW
backend/test_activation_support.py            NEW
backend/activation_test.py                    NEW
kit-service/activation_test.mjs               NEW
frontend/src/features/auth/Activate.jsx       NEW
backend/app/services/telemetry.py             push_roster_soon, address adoption
backend/app/services/auth.py                  roster push on team/user create
backend/app/routers/auth.py                   signup gate, firm from licence
backend/app/core/settings.py                  one editable field, four managed
backend/app/routers/settings.py               managed block, no model key write
backend/app/main.py                           router wired
kit-service/worker.js                         /v1/activate, /admin/firm-config,
                                              pp1 keys, addresses on heartbeat,
                                              admin page config fields
frontend/src/App.jsx                          activation ahead of login
frontend/src/api/client.js                    activate calls
frontend/src/features/auth/AuthContext.jsx    needs_activation
frontend/src/features/auth/Login.jsx          firm name shown, not typed
frontend/src/features/auth/auth.css           two classes
backend/{settings,firstrun,usage,backup,coverage,pipeline,cancel}_test.py
                                              licensed in setup
