# SP9 — models in your hands, reasoning fixed, firm delete

37 files. Cumulative — includes SP7, SP7a and SP8, so it does not matter which
of those you applied.

## Apply in this order

**1. Paste `kit-service/worker.js` into Cloudflare.** Do this first. No database
changes on the Worker side.

**2. Run the PowerShell block** (in the chat message). It backs up first.

**3. Rebuild — the frontend build is required, screens changed.**

```powershell
Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
cd C:\paraplanner-platform\frontend ; npm run build
cd ..\installer ; python build.py
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" paraplanner.iss
```

Bump `AppVersion` in `paraplanner.iss` first or Add/Remove Programs keeps
saying 0.4.0.

**4. Set the models for each firm** on the admin page (see below). Until you do,
each task falls back to its built-in default and keeps working.

## What changed

**Model choice is yours.** The pickers are gone from Extraction and Review. The
app no longer sends a model id or a reasoning effort anywhere — the server
ignores them if an old cached page sends them anyway. You assign four models
per firm on the admin page:

| Task | What it is |
|---|---|
| Extraction | reading documents — needs a model that can see images |
| Review | Initial Review |
| SoA chat | a case-bound chat turn — about 172,000 tokens each |
| Chat | an unbound chat turn — about 56 tokens |

SoA and Chat are separate because their costs are nothing alike.

Change a model any time from *Change a firm's configuration*. Installs pick it
up on their next heartbeat — no rebuild, no reinstall.

**Reasoning effort now actually works.** Two things were wrong:

- The app defaulted to "Auto", and Auto is deliberately sent as *nothing*, so
  the model used its own default. Correct behaviour, looked completely broken.
  You now set the effort yourself, per task, next to the model.
- A real bug: the retry that strips a rejected parameter was looking for
  `reasoning_effort`, but OpenRouter is sent `reasoning`. Different name, so it
  could never strip it — a provider refusing it got the same request twice and
  the firm saw a failure that should have been rescued. Fixed.

Set effort to `auto` if you want the model to decide. Anything else is sent.

**Delete a firm.** *Change a firm's configuration* → paste the licence hash →
**Delete this firm**. One confirmation, nothing else. It removes their licence,
their machines and their roster. Their licence stops working immediately.

Their usage history is **kept**, as you asked — it is your billing record for
work already done.

Nothing on their own computer is touched. Their cases and documents stay
theirs.

## Case attach is unchanged

Binding a case to a chat works exactly as before. The only thing that reads it
now is the choice between the SoA and Chat model assignments.

## For your existing licences

They have no model assignment yet, so every task uses its built-in default and
nothing breaks. Set them from *Change a firm's configuration* when you are
ready — paste the hash, fill the four model rows, save.

## Tests — 16 suites, all passing

```powershell
cd C:\paraplanner-platform\backend
python task_models_test.py             # 29 — models and reasoning
python telemetry_durability_test.py    # 27
python activation_test.py              # 39
python settings_test.py                # 50
python telemetry_diag_test.py ; python firstrun_test.py ; python usage_test.py
python backup_test.py ; python coverage_test.py ; python cancel_test.py
python office_shutdown_test.py ; python pipeline_test.py

cd ..\kit-service
node activation_test.mjs ; node control_test.mjs
node admin_page_test.mjs ; node firms_test.mjs
```

## Still not done

- `paraplanner.iss` publisher is still `SET_YOUR_COMPANY_NAME`, so
  `iss_test.py` fails and the installer is unsigned. Windows will keep showing
  "Windows protected your PC" until you buy an OV code-signing certificate.
- `/api/models` still exists and still returns the live catalogue to a
  signed-in owner. Nothing in the UI calls it now, but it is reachable. Worth
  closing next.
