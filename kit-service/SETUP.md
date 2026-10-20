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
PP_RES_URL=https://paraplanner-kits.yourname.workers.dev
PP_LICENCE_KEY=pp_...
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

Edit the files under `backend/app/res_local/`, then `python publish_kits.py`. Every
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

## What the apps tell the Worker (0.7.18)

Each app sends one kind of request in the ordinary way: `/v1/events` carries new events, two rare records (terms accepted, password reset) and, when it changed, a snapshot of the PC; `/v1/hello` registers the PC and carries the same snapshot. The reply carries the current settings version and terms version, so a change you make on the Models screen reaches a PC within about a minute of its next activity.

**Cloudflare free plan.** About 100,000 Worker requests and 100,000 D1 rows written a day; 50 D1 queries per request; 1,000 KV writes a day. The app side keeps well inside: no KV writes on the hot path, a few D1 queries per request, at most 1,500 events a day per PC, and a snapshot at most every 10 minutes and only when it changed. Limits are per account, so a second Worker for a troublesome firm would share them.

**Reading a firm's problem.** Admin panel > **PCs**: a card per PC, worst first. *Last failure* is the exact error the person saw (an AI job that failed), with its front and cause. *Last program problem* is the exact message of a screen crash, server fault, install check failure, upload or prepare failure, sign-in, licence or network problem. *Details and recent jobs* shows the snapshot (version, screens, installed files, Office, disk, memory, model key and lease, supplier and model-service reachability, whether HTTPS is being inspected and by whom, proxy, security software, clock difference) and each job with the provider that served it, the tokens, the thinking, and anything the app changed on its own (a setting dropped, a provider pin dropped or ignored, an output limit refitted, a retry, a key renewed).

**Updating a firm.** There is no remote updating. Send the new setup file. Deploy the Worker first if the build needs it (0.7.18 needs `2026-10-20.3`).
