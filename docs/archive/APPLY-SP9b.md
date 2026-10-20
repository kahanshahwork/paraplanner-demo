# SP9b — fixes the startup crash after upgrading

39 files. Cumulative.

## What broke on your machine

`init_db()` runs the database schema on EVERY start, including on a database an
earlier version created. I had put an index in that schema that refers to the
new `sent_at` column. On a brand-new database that works, because the table is
created with the column. On YOUR database the table already existed without it,
so the index failed with `no such column: sent_at` and the app died at startup.

The column is added by `ensure_columns()`, which runs on the very next line —
one line too late.

Every test I wrote used a fresh temporary database, so none of them could ever
see it. The first machine that could was a real one being upgraded.

## The fix

The index moved out of the schema and into `ensure_columns()`, after the column
is guaranteed to exist. There is a new suite, `upgrade_test.py`, which builds a
0.4.0 database by hand and then starts the app against it — I reintroduced the
bug and confirmed it fails with your exact error.

## Apply

1. Run the PowerShell block from the chat message.
2. Rebuild and reinstall:

```powershell
Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
cd C:\paraplanner-platform\frontend ; npm run build
cd ..\installer ; python build.py
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" paraplanner.iss
```

3. Run the new setup.

Your data is intact. Nothing was lost — the app never got far enough to write
anything.

## Note

Your app is installed at `C:\ParaIQ`, not `C:\Program Files\ParaIQ`. Worth
remembering for any future command that needs the app folder.

## Tests — 17 suites

```powershell
cd C:\paraplanner-platform\backend
python upgrade_test.py                 # NEW — starts against an old database
python task_models_test.py ; python telemetry_durability_test.py
python activation_test.py ; python settings_test.py
python telemetry_diag_test.py ; python firstrun_test.py ; python usage_test.py
python backup_test.py ; python coverage_test.py ; python cancel_test.py
python office_shutdown_test.py ; python pipeline_test.py

cd ..\kit-service
node activation_test.mjs ; node control_test.mjs
node admin_page_test.mjs ; node firms_test.mjs
```
