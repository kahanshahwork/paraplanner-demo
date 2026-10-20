# SP8 — licensing and telemetry, finished

29 files. Cumulative: this includes everything from SP7 and SP7a, so it does not
matter whether you applied those.

## What this fixes, in plain terms

**1. Usage can no longer go missing.**
Before, events sat in the computer's memory for up to 30 seconds before being
sent. If the send failed, they were thrown away on purpose. If the app closed
first, they were gone. That is why a comprehension run showed up on your
OpenRouter bill and not on your dashboard.

Now every event is written to the app's own database the instant it happens,
with a flag saying "not sent yet". The sender reads from that. If the send
fails, the flag stays and it tries again. A machine that is offline for a week
sends the whole week the moment it reconnects. Closing the app loses nothing.

**2. Your own runs no longer count against someone else's team.**
You are the owner, so you belong to no team. But every event was stamped with
"whichever team the owner last looked at, or the oldest team in the firm". So
your tokens were quietly added to an adviser's total, and every per-team number
was wrong by that amount. Owner runs now sit on their own **Owner** line, on
your usage page and on the control panel.

**3. The Installations panel is no longer empty.**
That heading has had an empty box under it since it was written — the page only
ever filled in Kits and Licences. It now lists every machine, with its firm,
hostname, version, run count, and when it last reported. Anything silent for
more than two days is marked **quiet**, which is how you spot a machine that has
stopped talking.

**4. Reporting cannot be switched off by a firm.** (from SP7)
The settings page used to have a box saying "leave blank to switch reporting off
entirely". That box is gone. A firm now types one thing — their licence key —
and the model key, addresses and firm name all arrive from your control panel.

## Order to apply

**1. Paste `kit-service/worker.js` into Cloudflare first.** No database changes.

**2. Run the PowerShell block** (in the chat message).

**3. Rebuild.** The frontend build is not optional — there is a new screen.

```powershell
Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
cd C:\paraplanner-platform\frontend ; npm run build
cd ..\installer ; python build.py
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" paraplanner.iss
```

## About the app's own database

One column is added to the local usage table (`sent_at`). It is added
automatically on first start, and no data is touched.

Everything already on disk is marked "already sent". That is deliberate: a
machine upgrading to this version may hold months of unreported runs, and
replaying all of them at once would flood your Worker with old data. Those runs
stay visible on the firm's own usage page. Reporting starts clean from the
upgrade and loses nothing from then on.

## For your friend's machine

His existing licence still works. Two options:

- **Easiest:** issue him a new key from the admin page (with his OpenRouter key
  filled in). He pastes one thing.
- **Or:** use *Change a firm's configuration* to attach the OpenRouter key to
  the licence he already has. He then has to paste your Worker address into the
  "Activation address" box on the activation screen as well, because his old
  `pp_` key does not carry it.

Either way his machine arrives **pending** and you approve it once.

## Tests

Fifteen suites, all passing, run with a `.env` present so they behave the same
on your machine as here.

```powershell
cd C:\paraplanner-platform\backend
python telemetry_durability_test.py    # 27 — nothing is lost, owner is separate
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
  `iss_test.py` still fails. Set it before you build anything for a client.
- The installer is unsigned, so Windows still shows "Windows protected your PC".
- Hiding the model catalogue from firms (§9.2 of the handoff) is untouched.
