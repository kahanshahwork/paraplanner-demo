/**
 * Kit service — serves the three assembled shipment kits to licensed installs.
 *
 * PASTE-DEPLOYABLE. This whole file goes into the Cloudflare dashboard editor;
 * there is no build step, no npm, no wrangler. Everything else — publishing
 * kits, issuing and revoking tokens — happens over HTTPS against the /admin
 * endpoints below, so the only tool needed on your machine is Python.
 *
 * TWO SURFACES, DELIBERATELY SEPARATE
 *   /kits/*   read-only, authenticated by a FIRM token. This is what installs
 *             call. It can only ever hand back a kit.
 *   /admin/*  read-write, authenticated by ADMIN_SECRET. This is what you call.
 *             A firm token can never reach it.
 * Keeping them apart means a leaked firm token cannot publish a kit, revoke a
 * rival, or enumerate your customers — it can only fetch what that firm was
 * already entitled to fetch.
 *
 * The body of /kits/:name IS the kit, as text/plain with no JSON envelope.
 * Escaping would be one more transformation between the bytes stored and the
 * bytes the model sees, and those bytes are a cached prompt prefix on a
 * 175k-token prompt.
 *
 * KV LAYOUT
 *   kit:<name>            the assembled kit text
 *   kitmeta:<name>        {version, sha256, files[], bytes, published_at}
 *   token:<sha256(tok)>   {firm, status, note, issued_at}
 *
 * Tokens are stored HASHED. A KV namespace is visible to anyone with dashboard
 * access, and a plaintext token sitting there is a working licence.
 */

const KNOWN_KITS = ["comprehension", "readiness", "soa"];

// WHICH worker.js IS DEPLOYED HERE?
// The file is pasted into the Cloudflare editor by hand, once per Worker, so
// the demo Worker and the live Worker can silently run different code. This
// string is reported by /admin/status so promote.py can say "live is older than
// demo" instead of leaving it to memory. Change it whenever worker.js changes.
const WORKER_BUILD = "2026-10-20.1";

// WHICH ParaIQ THIS CONTROL PLANE SERVES: "live" (clients) or "demo" (the
// supplier's own copy). Set by the plain-text variable CHANNEL on the Worker; a
// Worker with no such variable is live, which is what every existing Worker is.
// Every reply the app reads carries it, and an app of the other channel refuses
// the reply, so a demo key cannot be used in a client's app or the reverse.
function channelOf(env) {
  const c = String((env && env.CHANNEL) || "live").trim().toLowerCase();
  return /^[a-z][a-z0-9-]{0,15}$/.test(c) ? c : "live";
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === "OPTIONS") return preflight();
    if (path === "/health") return json({ ok: true, service: "kit-service" });
    if (path === "/" || path === "/admin") return html(ADMIN_PAGE);
    if (path.startsWith("/admin/")) return admin(request, env, path);

    if (path.startsWith("/v1/")) return control(request, env, path);

    const m = path.match(/^\/kits\/([a-z0-9_-]+)$/);
    if (!m) return json({ error: "not found" }, 404);
    return serveKit(request, env, ctx, m[1]);
  },
};

/* ------------------------------------------------------------------ *
 * The read surface — what every install calls
 * ------------------------------------------------------------------ */

async function serveKit(request, env, ctx, name) {
  if (request.method !== "GET") return json({ error: "method not allowed" }, 405);
  if (!KNOWN_KITS.includes(name)) return json({ error: "no kit named '" + name + "'" }, 404);

  const token = bearer(request);
  if (!token) return json({ error: "missing bearer token" }, 401);

  const licenceHash = await sha256(token);
  const licence = await env.KITS.get("token:" + licenceHash, "json");
  if (!licence || licence.status !== "active") {
    // Same answer for unknown and revoked. Distinguishing them tells whoever
    // is probing which of their guesses was once a real licence.
    return json({ error: "licence not valid" }, 403);
  }

  // THE MACHINE GATE. A valid licence is no longer sufficient — the PC asking
  // has to be one this licence is approved for. Without this, a key handed to a
  // colleague worked everywhere it was typed, and nothing anywhere recorded
  // that it had been.
  //
  // 403, matching the licence failure above, because the app already treats a
  // 403 as unambiguous and purges its cached kits on the spot. A pending
  // machine therefore stops working rather than running on for the cache's
  // seven-day lease.
  if (env.DB) {
    const gate = await machineAllowed(env, request, licenceHash);
    if (!gate.ok) {
      return json({ error: "this machine is not approved for this licence",
                    status: gate.status, reason: gate.reason }, 403);
    }
  }

  const results = await Promise.all([
    env.KITS.get("kit:" + name, "text"),
    env.KITS.get("kitmeta:" + name, "json"),
  ]);
  const text = results[0];
  const meta = results[1];
  if (!text || !meta) {
    return json({ error: "kit '" + name + "' has not been published yet" }, 503);
  }

  // The kit changes a few times a year and is fetched constantly, so the
  // overwhelmingly common response is a 304 of about 200 bytes.
  const etag = '"' + meta.sha256 + '"';
  const headers = {
    "Content-Type": "text/plain; charset=utf-8",
    "ETag": etag,
    "X-Kit-Version": String(meta.version),
    "X-Kit-SHA256": meta.sha256,
    "X-Kit-Files": (meta.files || []).join(","),
    "Cache-Control": "no-cache",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Expose-Headers": "ETag, X-Kit-Version, X-Kit-SHA256, X-Kit-Files",
  };

  if ((request.headers.get("If-None-Match") || "") === etag) {
    ctx.waitUntil(meter(env, licence.firm, name, 304));
    return new Response(null, { status: 304, headers: headers });
  }
  ctx.waitUntil(meter(env, licence.firm, name, 200));
  return new Response(text, { status: 200, headers: headers });
}

/* ------------------------------------------------------------------ *
 * The admin surface — what you call
 * ------------------------------------------------------------------ */

async function admin(request, env, path) {
  // THE CHANGE LOG. Every successful admin write is recorded (who, what, which
  // firm), with anything secret-looking blanked, so "what did we change, and
  // when" has an answer. Done around the surface rather than inside each
  // handler, so a handler added tomorrow is covered without anyone remembering.
  const mutating = request.method === "POST" || request.method === "DELETE";
  let bodyText = "";
  if (mutating) { try { bodyText = await request.clone().text(); } catch (e) { bodyText = ""; } }
  const res = await adminInner(request, env, path);
  if (mutating && env.DB && res && res.status < 400) {
    try { await ensureSchema(env); await writeAudit(env, request, path, bodyText); }
    catch (e) { /* a failed audit write must never fail the action itself */ }
  }
  return res;
}

async function adminInner(request, env, path) {
  if (!env.ADMIN_SECRET) {
    return json({ error: "ADMIN_SECRET is not set on this Worker" }, 500);
  }
  const given = request.headers.get("X-Admin-Secret") || bearer(request) || "";
  if (!timingSafeEqual(given, env.ADMIN_SECRET)) {
    return json({ error: "admin secret rejected" }, 403);
  }

  // ---- status: everything published and everyone licensed ----
  if (path === "/admin/status" && request.method === "GET") {
    const kits = {};
    for (const name of KNOWN_KITS) {
      const meta = await env.KITS.get("kitmeta:" + name, "json");
      kits[name] = meta || { published: false };
    }
    const listed = await env.KITS.list({ prefix: "token:" });
    const tokens = [];
    for (const k of listed.keys) {
      const rec = await env.KITS.get(k.name, "json");
      if (rec) {
        tokens.push({
          firm: rec.firm, status: rec.status, note: rec.note || "",
          issued_at: rec.issued_at, hash: k.name.slice(6, 18),
        });
      }
    }
    return json({ kits: kits, tokens: tokens, worker_build: WORKER_BUILD,
                  channel: channelOf(env) });
  }

  // ---- publish a kit ----
  const pm = path.match(/^\/admin\/kits\/([a-z0-9_-]+)$/);
  if (pm && request.method === "PUT") {
    const name = pm[1];
    if (!KNOWN_KITS.includes(name)) return json({ error: "unknown kit '" + name + "'" }, 400);

    const body = await request.json();
    const text = body.text;
    const meta = body.meta;
    if (typeof text !== "string" || !text.trim() || !meta) {
      return json({ error: "body must be {text, meta}" }, 400);
    }
    // Re-derive the checksum rather than trusting the one sent. If the upload
    // was truncated in flight, this is the last place it can be caught before
    // a partial kit becomes the thing every firm reads.
    const actual = await sha256(text);
    if (meta.sha256 && meta.sha256 !== actual) {
      return json({
        error: "checksum mismatch — the upload was corrupted, nothing was stored",
        expected: meta.sha256, actual: actual,
      }, 400);
    }
    meta.sha256 = actual;
    meta.bytes = new TextEncoder().encode(text).length;
    meta.published_at = new Date().toISOString();

    await env.KITS.put("kit:" + name, text);
    await env.KITS.put("kitmeta:" + name, JSON.stringify(meta));
    return json({ ok: true, kit: name, meta: meta });
  }

  // ---- usage: installs, totals, and a per-day series ----
  if (path === "/admin/usage" && request.method === "GET") {
    if (!env.DB) return json({ error: "D1 is not bound to this Worker" }, 503);
    const days = Math.min(365, Math.max(1, Number(new URL(request.url)
      .searchParams.get("days") || 30)));
    const since = new Date(Date.now() - days * 864e5).toISOString().slice(0, 10);

    const [installs, configAt, totals, byEvent, byTeam, byDay, failures] = await Promise.all([
      env.DB.prepare(
        // hostname and runs come from here now, because the Installations
        // panel shows both. It previously selected neither, so the panel — had
        // anything ever rendered it — would have shown two blanks.
        `SELECT i.install_id, i.firm, i.app_version, i.os, i.first_seen, i.last_seen,
                COALESCE(m.hostname, '') AS hostname,
                (SELECT COUNT(*) FROM events e WHERE e.install_id = i.install_id
                   AND e.day >= ?1) AS events,
                (SELECT COUNT(*) FROM events e WHERE e.install_id = i.install_id
                   AND e.day >= ?1) AS runs
         FROM installs i
         LEFT JOIN machines m ON m.install_id = i.install_id
         ORDER BY i.last_seen DESC`).bind(since).all(),
      // WHEN THE SETTINGS LAST CHANGED, so the panel can say which installs are
      // still behind. last_seen is written in exactly one place — the hello
      // handler — and hello is the only call that applies models, providers and
      // rates. So last_seen already IS "when this install last took its
      // settings", and an install whose last_seen predates this is running on
      // the previous ones. No new column, no counter to forget to bump.
      env.DB.prepare(
        `SELECT MAX(updated_at) AS v FROM config
          WHERE key IN ('models', 'model_providers', 'rates')`).first(),
      env.DB.prepare(
        `SELECT COUNT(*) AS runs,
                COALESCE(SUM(tokens_in),0)  AS tokens_in,
                COALESCE(SUM(tokens_out),0) AS tokens_out,
                COALESCE(SUM(cached_tokens),0) AS cached,
                COUNT(DISTINCT user_id) AS users,
                COUNT(DISTINCT team_id) AS teams
         FROM events WHERE day >= ?1`).bind(since).first(),
      env.DB.prepare(
        `SELECT event, COUNT(*) AS runs,
                COALESCE(SUM(tokens_in + tokens_out),0) AS tokens,
                COALESCE(AVG(ms),0) AS avg_ms,
                SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS failed
         FROM events WHERE day >= ?1 GROUP BY event ORDER BY runs DESC`)
        .bind(since).all(),
      env.DB.prepare(
        `SELECT install_id, team_id, COUNT(*) AS runs,
                COUNT(DISTINCT user_id) AS users,
                COALESCE(SUM(tokens_in + tokens_out),0) AS tokens
         FROM events WHERE day >= ?1
         GROUP BY install_id, team_id ORDER BY tokens DESC LIMIT 50`)
        .bind(since).all(),
      env.DB.prepare(
        `SELECT day, COUNT(*) AS runs,
                COALESCE(SUM(tokens_in + tokens_out),0) AS tokens
         FROM events WHERE day >= ?1 GROUP BY day ORDER BY day`).bind(since).all(),
      // Failures matter more than successes here: this is the only place a
      // firm's broken run is visible at all, now that traces are gone.
      env.DB.prepare(
        `SELECT day, event, model, error, COUNT(*) AS n
         FROM events WHERE day >= ?1 AND ok = 0
         GROUP BY day, event, model, error ORDER BY day DESC, n DESC LIMIT 40`)
        .bind(since).all(),
    ]);

    return json({
      days,
      // The panel compares each install's last_seen against this. An install
      // that checked in before the settings changed is running on the old ones
      // — which is the question that cost an hour to answer by hand.
      config_at: (configAt && configAt.v) ? String(configAt.v) : "",
      installs: installs.results || [],
      totals: totals || {},
      by_event: byEvent.results || [],
      by_team: byTeam.results || [],
      by_day: byDay.results || [],
      failures: failures.results || [],
    });
  }

  // ---- set the version installs are told to upgrade to ----
  if (path === "/admin/release" && request.method === "POST") {
    if (!env.DB) return json({ error: "D1 is not bound to this Worker" }, 503);
    const b = await request.json();
    if (!b.app_version) return json({ error: "app_version is required" }, 400);
    await env.DB.prepare(
      `INSERT INTO release_channel (id, app_version, notes, updated_at)
       VALUES (1, ?1, ?2, ?3)
       ON CONFLICT(id) DO UPDATE SET app_version = excluded.app_version,
         notes = excluded.notes, updated_at = excluded.updated_at`)
      .bind(String(b.app_version).slice(0, 32), String(b.notes || "").slice(0, 500),
            new Date().toISOString()).run();
    return json({ ok: true });
  }

  // ---- issue a token ----
  if (path === "/admin/tokens" && request.method === "POST") {
    const body = await request.json();
    if (!body.firm) return json({ error: "firm is required" }, 400);

    // THE KEY CARRIES ITS OWN CONTROL-PLANE ADDRESS.
    //
    // Nothing about where this Worker lives is compiled into the app. A key
    // reads pp1.<base64url(control_url)>.<secret>, so an app given a key knows
    // where to activate without ever having been told at build time. Move to a
    // different Cloudflare account, a different domain, a different Worker
    // name: issue keys carrying the new address and nothing needs rebuilding.
    //
    // Existing installs are moved separately, by /v1/hello handing down a new
    // control_url on its next heartbeat — so a migration needs the old address
    // to work exactly once, not forever.
    //
    // Defaults to the origin this request arrived on, which is almost always
    // right and is what makes the common case a single field on a form.
    const controlUrl = String(body.control_url || new URL(request.url).origin)
      .replace(/\/+$/, "");
    const token = "pp1." + b64url(new TextEncoder().encode(controlUrl)) + "."
                + b64url(crypto.getRandomValues(new Uint8Array(32)));
    // Hashed WHOLE. The app sends the entire key as its bearer token, so the
    // stored hash must cover every character of it — hashing only the secret
    // segment would mean a key that authenticates without its address and an
    // address nobody verified.
    const hash = await sha256(token);
    const now = new Date().toISOString();
    // One seat by default: a firm runs ONE host machine and the office reaches
    // it over the LAN, so a second machine on the same key is a real event
    // rather than ordinary growth.
    const seats = Math.max(1, Number(body.seats || 1));

    // THE FIRM'S WHOLE CONFIGURATION, HELD HERE AND NOWHERE ELSE.
    // This is the point of the change: a firm types a licence key and receives
    // everything else. They never see a model key, never learn which router is
    // behind it, and cannot substitute their own.
    const config = {
      openrouter_key: String(body.openrouter_key || ""),
      kit_url: String(body.kit_url || controlUrl).replace(/\/+$/, ""),
      control_url: controlUrl,
    };

    await env.KITS.put("token:" + hash, JSON.stringify({
      firm: body.firm, note: body.note || "", status: "active",
      seats, issued_at: now, config,
    }));
    // Mirrored into D1 so the admin screens can join a firm to its machines
    // and its usage. KV stays authoritative for the auth check on the kit
    // path, which has to be fast and must not depend on the database.
    if (env.DB) {
      await env.DB.prepare(
        `INSERT INTO licences (licence_hash, firm, note, seats, status, issued_at)
         VALUES (?1, ?2, ?3, ?4, 'active', ?5)
         ON CONFLICT(licence_hash) DO UPDATE SET
           firm = excluded.firm, note = excluded.note, seats = excluded.seats,
           status = 'active', revoked_at = NULL`
      ).bind(hash, body.firm, body.note || "", seats, now).run();
    }
    return json({ ok: true, firm: body.firm, seats, token: token,
                  control_url: config.control_url, kit_url: config.kit_url,
                  // Whether, not what. A control panel that echoes the model
                  // key back turns one shoulder-surfed screen into a bill.
                  model_key_set: Boolean(config.openrouter_key) });
  }

  // ---- change a firm's configuration without re-issuing their licence ----
  //
  // Rotating a model key must not mean re-keying every firm. The licence is
  // their identity; the configuration behind it is yours to change, and the
  // app picks it up on its next activation or heartbeat.
  if (path === "/admin/firm-config" && request.method === "POST") {
    const body = await request.json();
    const key = await tokenKey(env, body);
    if (!key) return json({ error: "token or hash is required" }, 400);
    const rec = await env.KITS.get(key, "json");
    if (!rec) return json({ error: "no such licence" }, 404);

    const config = rec.config || {};
    // Only fields actually submitted are touched. A blank model key means
    // "leave it", exactly as it does on the firm's own settings page — a form
    // that cannot show a secret must never clear one by being submitted.
    //
    // A CHANGED KEY IS STAMPED, AND THE STAMP IS WHAT REACHES THE MACHINES.
    // Rotating one firm's key used to change a value nothing ever re-read: the
    // app took its model key at activation and at no other time, and the
    // settings version it polls was global, so a change to ONE firm's key could
    // not tell that firm's installs anything. key_updated_at joins the version
    // that firm sees (see configVersion), so their next event batch or hello
    // fetches the key — and nobody else's installs are disturbed. An
    // UNCHANGED key is not stamped: re-saving a form must not make every
    // machine of that firm refresh each time.
    const before = config.openrouter_key || "";
    if (typeof body.openrouter_key === "string" && body.openrouter_key !== "") {
      config.openrouter_key = body.openrouter_key;
    }
    if (body.clear_openrouter_key === true) config.openrouter_key = "";
    if ((config.openrouter_key || "") !== before) {
      config.key_updated_at = new Date().toISOString();
    }
    if (typeof body.kit_url === "string" && body.kit_url !== "") {
      config.kit_url = body.kit_url.replace(/\/+$/, "");
    }
    if (typeof body.control_url === "string" && body.control_url !== "") {
      config.control_url = body.control_url.replace(/\/+$/, "");
    }
    // RENAMING A FIRM, WITHOUT CUTTING THEM OFF.
    //
    // The name was set once when the licence was minted and nothing could
    // change it afterwards. A typo therefore meant revoke and reissue — the
    // firm re-activating and their machines re-approved — to fix a spelling
    // mistake. And it is not a private label: the firm reads it on their own
    // screen as "Licensed to", so a wrong one is wrong in front of them.
    //
    // Written to D1 as well as KV. The panel's firm list reads D1, and updating
    // only KV would rename the licence while leaving the old name on the very
    // screen the rename was meant to correct.
    if (typeof body.firm === "string" && body.firm.trim() !== "") {
      rec.firm = body.firm.trim().slice(0, 120);
      if (env.DB) {
        await env.DB.prepare(
          "UPDATE licences SET firm = ?2 WHERE licence_hash = ?1"
        ).bind(key.slice(6), rec.firm).run();
      }
    }

    rec.config = config;
    await env.KITS.put(key, JSON.stringify(rec));
    return json({ ok: true, firm: rec.firm,
                  kit_url: config.kit_url, control_url: config.control_url,
                  model_key_set: Boolean(config.openrouter_key) });
  }

  // ---- the model assignment, read and written ----
  // ---- rates: what the SUPPLIER charges, not what the router charges ----
  //
  // These are the supplier's own prices. What OpenRouter bills is a cost of
  // goods and is nobody else's business — a firm is quoted per million tokens
  // at a rate the supplier sets, and the same rate produces the figure they see
  // in their own app and the figure on their invoice. One source, so the two
  // can never disagree.
  //
  // Stored in D1 for the same reason as models: KV is eventually consistent and
  // a settings screen that cannot read back what it just wrote is unusable.
  // ---- the log: every run, filtered ----
  //
  // The raw record behind every total on every screen. Totals answer "how
  // much"; only rows answer "which run, when, by whom, how long, and what did
  // it cost" — and a disputed invoice is settled with rows, not totals.
  //
  // Names are joined from the roster so a row reads "Kahan Shah", not
  // "usr_9f3a2b". Client names, case names and message text are NOT here and
  // never were: this side counts, it does not read.
  if (path === "/admin/logs" && request.method === "GET") {
    if (!env.DB) return json({ error: "control plane not configured" }, 503);
    const q = new URL(request.url).searchParams;
    const from = (q.get("from") || "").slice(0, 10);
    const to = (q.get("to") || "").slice(0, 10);
    const limit = Math.min(2000, Math.max(1, Number(q.get("limit") || 500)));

    const where = [], args = [];
    if (from) { args.push(from); where.push(`e.day >= ?${args.length}`); }
    if (to) { args.push(to); where.push(`e.day <= ?${args.length}`); }
    if (q.get("event")) {
      args.push(q.get("event")); where.push(`e.event = ?${args.length}`);
    }
    // Filtering by firm means filtering by that licence's installs.
    if (q.get("licence_hash")) {
      args.push(q.get("licence_hash"));
      where.push(`e.install_id IN (SELECT install_id FROM machines
                                    WHERE licence_hash = ?${args.length})`);
    }
    args.push(limit);

    const rows = await env.DB.prepare(
      `SELECT e.id, e.ts, e.day, e.install_id, e.event, e.model, e.role,
              e.team_id, e.user_id,
              e.tokens_in, e.tokens_out, e.reasoning_tokens, e.cached_tokens,
              e.ms, e.ok, e.error,
              COALESCE(MAX(t.name), '')  AS team_name,
              COALESCE(MAX(m.name), '')  AS user_name,
              COALESCE(MAX(i.firm), '')  AS firm,
              COALESCE(MAX(mc.licence_hash), '') AS licence_hash
         FROM events e
         LEFT JOIN roster_teams t
                ON t.team_id = e.team_id AND t.install_id = e.install_id
         LEFT JOIN roster_members m
                ON m.user_id = e.user_id AND m.install_id = e.install_id
         LEFT JOIN installs i ON i.install_id = e.install_id
         LEFT JOIN machines mc ON mc.install_id = e.install_id
        ${where.length ? "WHERE " + where.join(" AND ") : ""}
        GROUP BY e.id
        ORDER BY e.ts DESC
        LIMIT ?${args.length}`
    ).bind(...args).all();

    return json({ ok: true, rows: rows.results || [], limit });
  }

  if (path === "/admin/rates" && request.method === "GET") {
    return json({ ok: true, rates: await globalRates(env) });
  }

  if (path === "/admin/rates" && request.method === "POST") {
    if (!env.DB) return json({ error: "D1 is not bound to this Worker" }, 503);
    const b = await request.json();
    const r = b.rates || {};
    const num = (v) => {
      const n = Number(v);
      return Number.isFinite(n) && n >= 0 ? n : 0;
    };
    // NO REASONING RATE, DELIBERATELY.
    //
    // OpenAI-compatible providers report reasoning_tokens as a SUBSET of
    // completion_tokens, not in addition to them. Pricing reasoning separately
    // therefore charges the same tokens twice — once inside output, once again
    // on their own line — and silently inflates every bill that used a
    // reasoning model. Reasoning is still counted and shown, because knowing a
    // task burns thinking tokens is useful; it is simply not charged twice.
    //
    // PER TASK, NOT ONE SET FOR EVERYTHING. The four tasks do not cost the same
    // to serve: an SoA turn is roughly 172,000 tokens of bound context and a
    // chat turn about 56. One blended rate has to be wrong for both — high
    // enough to cover drafting makes chat absurd, low enough for chat gives
    // drafting away. Four sets let each be priced for what it actually is.
    const one = (x) => ({
      input: num((x || {}).input), output: num((x || {}).output),
      cached: num((x || {}).cached),
    });
    const rates = {
      extraction: one(r.extraction), review: one(r.review),
      soa: one(r.soa), chat: one(r.chat),
      currency: String(r.currency || "USD").slice(0, 8).toUpperCase(),
    };
    await env.DB.prepare(
      `INSERT INTO config (key, value, updated_at) VALUES ('rates', ?1, ?2)
       ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                                      updated_at = excluded.updated_at`
    ).bind(JSON.stringify(rates), new Date().toISOString()).run();
    return json({ ok: true, rates });
  }

  /* HAVE THE INSTALLS ACTUALLY TAKEN IT?
   *
   * Asked at the moment it matters — right after a save on the Models screen —
   * rather than buried in a panel nobody opens. installs.last_seen is written in
   * exactly one place, the hello handler, and hello is the only call that
   * applies models, providers and rates. So an install whose last_seen predates
   * the config's updated_at is demonstrably still running the previous ones.
   *
   * This is the question that cost an hour: a provider pin was saved, the panel
   * showed it correctly, and the app kept 404ing because it had not been picked
   * up yet. There was no way to see that from either side. */
  if (path === "/admin/adoption" && request.method === "GET") {
    if (!env.DB) return json({ error: "D1 is not bound to this Worker" }, 503);
    const at = await configVersion(env);
    if (!at) return json({ ok: true, config_at: "", current: 0, pending: 0 });
    const row = await env.DB.prepare(
      `SELECT SUM(CASE WHEN last_seen >= ?1 THEN 1 ELSE 0 END) AS current,
              SUM(CASE WHEN last_seen <  ?1 THEN 1 ELSE 0 END) AS pending
         FROM installs`).bind(at).first();
    return json({ ok: true, config_at: at,
                  current: Number((row && row.current) || 0),
                  pending: Number((row && row.pending) || 0) });
  }

  if (path === "/admin/model-providers" && request.method === "GET") {
    return json({ ok: true, providers: await globalProviders(env) });
  }

  if (path === "/admin/model-providers" && request.method === "POST") {
    if (!env.DB) return json({ error: "D1 is not bound to this Worker" }, 503);
    const b = await request.json();
    // An EMPTY table is a legitimate save — it is how a pin is removed from the
    // panel. So this does not refuse an empty result the way /admin/models
    // does; there the empty case means "nothing valid was sent", here it means
    // "unpin everything".
    const providers = cleanProviders(b.providers);
    await env.DB.prepare(
      `INSERT INTO config (key, value, updated_at) VALUES ('model_providers', ?1, ?2)
       ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                                      updated_at = excluded.updated_at`
    ).bind(JSON.stringify(providers), new Date().toISOString()).run();
    return json({ ok: true, providers });
  }

  if (path === "/admin/models" && request.method === "GET") {
    // The release row rides along: both are "what is configured right now", the
    // status page shows them together, and two round trips to answer one
    // question is two chances for one of them to fail on its own.
    let release = null;
    try {
      if (env.DB) {
        release = await env.DB.prepare(
          "SELECT app_version, notes, updated_at FROM release_channel WHERE id = 1"
        ).first();
      }
    } catch (e) { /* a missing release must not hide the models */ }
    return json({ ok: true, models: await globalModels(env), tasks: TASKS,
                  efforts: EFFORTS, release: release || null });
  }
  if (path === "/admin/models" && request.method === "POST") {
    const body = await request.json();
    const models = cleanModels(body.models);
    if (!Object.keys(models).length) {
      return json({ error: "no valid task models were supplied" }, 400);
    }
    // REPLACED WHOLESALE. A merge would make removing an assignment
    // impossible to express, and a half-set table is worse than none: three
    // tasks on your choice and one on a built-in default, with nothing saying
    // which is which.
    // D1 FIRST, BECAUSE D1 IS WHAT globalModels READS.
    // Writing only to KV meant a save that could not be seen for up to a
    // minute — the screen reset itself and the person saved again, and again.
    if (env.DB) {
      await env.DB.prepare(
        `INSERT INTO config (key, value, updated_at) VALUES ('models', ?1, ?2)
         ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                                        updated_at = excluded.updated_at`
      ).bind(JSON.stringify(models), new Date().toISOString()).run();
    }
    // Kept as a fallback for a Worker with no database bound.
    await env.KITS.put(MODELS_KEY, JSON.stringify(models));
    return json({ ok: true, models });
  }

  // ---- delete a firm outright ----
  //
  // NO WARNINGS, NO EXPORT, NO SOFT STATE. Revoking leaves a firm listed for
  // ever; this removes them. What sits on their own machine stays theirs and is
  // none of our business — their cases, their documents, their database. What
  // goes is everything on OUR side that lets them keep working: the licence,
  // the machines allowed to run it, and the roster of who they are.
  //
  // USAGE ROWS SURVIVE ON PURPOSE. They are the billing record for work already
  // done, and deleting a firm the day after an invoice is queried would destroy
  // the only evidence of what was actually run. They are keyed by install_id,
  // which no longer resolves to anything, so they stop appearing under a firm
  // and remain queryable by anyone who needs them.
  if (path === "/admin/firm-delete" && request.method === "POST") {
    const body = await request.json();
    const key = await tokenKey(env, body);
    if (!key) return json({ error: "token or hash is required" }, 400);
    const rec = await env.KITS.get(key, "json");
    if (!rec) return json({ error: "no such licence" }, 404);
    const hash = key.slice(6);

    // KV FIRST. The kit path authenticates against KV and never touches D1, so
    // removing it here is what actually stops them working. If the D1 tidy-up
    // below failed halfway, the firm is already locked out rather than left
    // running against a licence the dashboard says is gone.
    await env.KITS.delete(key);

    let removed = { machines: 0, installs: 0, roster: 0 };
    if (env.DB) {
      const ids = await env.DB.prepare(
        "SELECT install_id FROM machines WHERE licence_hash = ?1 AND install_id IS NOT NULL"
      ).bind(hash).all();
      const installIds = (ids.results || []).map((r) => r.install_id).filter(Boolean);

      const m = await env.DB.prepare(
        "DELETE FROM machines WHERE licence_hash = ?1").bind(hash).run();
      removed.machines = (m.meta && m.meta.changes) || 0;

      const i = await env.DB.prepare(
        "DELETE FROM installs WHERE licence_hash = ?1").bind(hash).run();
      removed.installs = (i.meta && i.meta.changes) || 0;

      if (installIds.length) {
        const marks = installIds.map((_, n) => "?" + (n + 1)).join(",");
        const rt = await env.DB.prepare(
          `DELETE FROM roster_teams WHERE install_id IN (${marks})`).bind(...installIds).run();
        const rm = await env.DB.prepare(
          `DELETE FROM roster_members WHERE install_id IN (${marks})`).bind(...installIds).run();
        removed.roster = ((rt.meta && rt.meta.changes) || 0)
                       + ((rm.meta && rm.meta.changes) || 0);
      }

      await env.DB.prepare("DELETE FROM licences WHERE licence_hash = ?1")
        .bind(hash).run();
    }
    return json({ ok: true, firm: rec.firm, removed,
                  note: "usage history kept as the billing record" });
  }

  // ---- revoke a token, by plaintext or by hash prefix ----
  // ---- pause / resume: revoke's reversible sibling ----
  //
  // Revoke is for "this firm is gone" and blocks every machine on the way out,
  // so re-issuing forces a fresh look at each PC. Pause is for "this firm has
  // not paid this month": the app locks at the next lease check, and resuming
  // puts it back exactly as it was. Machines are deliberately NOT touched, so
  // a firm that pays on Friday is working again on Friday without anyone
  // re-approving three PCs by hand.
  if (path === "/admin/licence-status" && request.method === "POST") {
    const body = await request.json();
    const want = String(body.status || "").trim().toLowerCase();
    if (want !== "paused" && want !== "active") {
      return json({ error: "status must be 'paused' or 'active'" }, 400);
    }

    let key = null;
    if (body.token) {
      key = "token:" + (await sha256(body.token));
    } else if (body.hash) {
      const listed = await env.KITS.list({ prefix: "token:" });
      const found = listed.keys.find((k) => k.name.slice(6).startsWith(body.hash));
      if (found) key = found.name;
    }
    if (!key) return json({ error: "token or hash is required" }, 400);

    const rec = await env.KITS.get(key, "json");
    if (!rec) return json({ error: "no such token" }, 404);
    if (rec.status === "revoked") {
      return json({ error: "this licence was revoked — issue a new one" }, 409);
    }

    rec.status = want;
    rec.paused_reason = want === "paused"
      ? String(body.reason || "").slice(0, 300) : "";
    await env.KITS.put(key, JSON.stringify(rec));

    if (env.DB) {
      await env.DB.prepare(
        "UPDATE licences SET status=?2 WHERE licence_hash=?1"
      ).bind(key.slice(6), want).run();
    }
    return json({ ok: true, firm: rec.firm, status: want });
  }

  if (path === "/admin/revoke" && request.method === "POST") {
    const body = await request.json();
    let key = null;
    if (body.token) {
      key = "token:" + (await sha256(body.token));
    } else if (body.hash) {
      const listed = await env.KITS.list({ prefix: "token:" });
      const found = listed.keys.find((k) => k.name.slice(6).startsWith(body.hash));
      if (found) key = found.name;
    }
    if (!key) return json({ error: "token or hash is required" }, 400);
    const rec = await env.KITS.get(key, "json");
    if (!rec) return json({ error: "no such token" }, 404);
    rec.status = "revoked";
    rec.revoked_at = new Date().toISOString();
    await env.KITS.put(key, JSON.stringify(rec));
    if (env.DB) {
      const hash = key.slice(6);
      await env.DB.prepare(
        "UPDATE licences SET status='revoked', revoked_at=?2 WHERE licence_hash=?1"
      ).bind(hash, rec.revoked_at).run();
      // Every machine on a revoked licence stops too. Revoking the key while
      // leaving its machines "active" would mean the next re-issue silently
      // re-approved PCs nobody had looked at again.
      await env.DB.prepare(
        "UPDATE machines SET status='blocked', reason='licence revoked' WHERE licence_hash=?1"
      ).bind(hash).run();
    }
    return json({ ok: true, firm: rec.firm });
  }

  // ---- firms: one row per licence, with its machines and its usage ----
  if (path === "/admin/firms" && request.method === "GET") {
    if (!env.DB) return json({ error: "control plane not configured" }, 503);
    // EVERY LICENCE, INCLUDING THE ONES ISSUED BEFORE THIS TABLE EXISTED.
    // Tokens have always lived in KV; the D1 mirror is new. Without this the
    // page read "No licences issued yet" on a control plane with live firms on
    // it, and their machines had nowhere to be listed because machines are
    // shown under their firm. Self-healing on read, so there is no migration
    // step to remember and no order to get wrong.
    await syncLicencesFromKV(env);
    const days = Math.min(365, Math.max(1, Number(new URL(request.url)
      .searchParams.get("days") || 30)));
    const since = new Date(Date.now() - days * 86400000).toISOString().slice(0, 10);

    // Per firm, not cumulative. The old usage screen summed every firm on the
    // Worker into one figure, which answered nobody's question: a supplier
    // wants to know what THIS licensee is doing, and a licensee's totals mean
    // nothing mixed with four others'.
    const lic = await env.DB.prepare(
      "SELECT licence_hash, firm, note, seats, status, issued_at FROM licences ORDER BY firm"
    ).all();

    const out = [];
    for (const l of (lic.results || [])) {
      const machines = await env.DB.prepare(
        `SELECT fingerprint, hostname, os, app_version, status, reason,
                install_id, first_seen, last_seen, approved_at
           FROM machines WHERE licence_hash = ?1 ORDER BY last_seen DESC`
      ).bind(l.licence_hash).all();

      const ids = (machines.results || []).map((m) => m.install_id).filter(Boolean);
      let usage = { runs: 0, tokens_in: 0, tokens_out: 0, ms: 0, people: 0 };
      if (ids.length) {
        const marks = ids.map((_, i) => "?" + (i + 2)).join(",");
        const u = await env.DB.prepare(
          `SELECT COUNT(*) AS runs, SUM(tokens_in) AS tokens_in,
                  SUM(tokens_out) AS tokens_out, SUM(ms) AS ms,
                  COUNT(DISTINCT user_id) AS people
             FROM events WHERE day >= ?1 AND install_id IN (${marks})`
        ).bind(since, ...ids).first();
        if (u) usage = {
          runs: u.runs || 0, tokens_in: u.tokens_in || 0,
          tokens_out: u.tokens_out || 0, ms: u.ms || 0, people: u.people || 0,
        };
      }
      out.push({
        licence_hash: l.licence_hash, hash_short: l.licence_hash.slice(0, 12),
        firm: l.firm, note: l.note, seats: l.seats, status: l.status,
        issued_at: l.issued_at,
        machines: machines.results || [],
        active_machines: (machines.results || []).filter((m) => m.status === "active").length,
        pending_machines: (machines.results || []).filter((m) => m.status === "pending").length,
        usage,
      });
    }
    return json({ ok: true, days, firms: out });
  }

  // ---- one firm, broken down by team and by person, BY NAME ----
  if (path === "/admin/firm" && request.method === "GET") {
    if (!env.DB) return json({ error: "control plane not configured" }, 503);
    const q = new URL(request.url).searchParams;
    const hash = q.get("licence_hash") || "";
    const days = Math.min(365, Math.max(1, Number(q.get("days") || 30)));
    const since = new Date(Date.now() - days * 86400000).toISOString().slice(0, 10);
    if (!hash) return json({ error: "licence_hash is required" }, 400);

    // FULL ROWS, NOT JUST IDS.
    //
    // This used to select install_id alone, so the firm detail response carried
    // no machines — and the admin app's firm page, which is the ONLY place with
    // Approve and Block buttons, rendered "0 known" while the firms list beside
    // it said "1 waiting approval". Both were reading honestly from different
    // endpoints. The effect was a machine that could be seen waiting and could
    // not be approved from anywhere.
    const machines = await env.DB.prepare(
      `SELECT fingerprint, install_id, hostname, os, app_version, status,
              reason, first_seen, last_seen, approved_at
         FROM machines WHERE licence_hash = ?1
        ORDER BY (status = 'pending') DESC, last_seen DESC`).bind(hash).all();
    const rows = machines.results || [];
    const ids = rows.map((m) => m.install_id).filter(Boolean);

    // A MACHINE WITH NO INSTALL ID IS STILL A MACHINE. One that registered but
    // has never reported usage has no install_id yet, which used to take this
    // early return and hide it from the only screen that could approve it.
    if (!ids.length) return json({ ok: true, days, machines: rows, teams: [],
                                   members: [], activities: [], matrix: [],
                                   totals: {} });
    const marks = ids.map((_, i) => "?" + (i + 2)).join(",");

    // LEFT JOIN on the roster, so a team with no name yet still appears with
    // its id rather than vanishing from the totals.
    const teams = await env.DB.prepare(
      `SELECT e.team_id,
              -- NULL team_id is the OWNER, not a missing name. An owner belongs to
              -- no team by design, so their runs arrive unstamped and must be
              -- shown on their own line rather than as a blank row.
              CASE WHEN e.team_id IS NULL THEN 'Owner'
                   ELSE COALESCE(MAX(r.name), '') END AS name,
              COUNT(*) AS runs, SUM(e.tokens_in) AS tokens_in,
              SUM(e.tokens_out) AS tokens_out, SUM(e.ms) AS ms,
              COUNT(DISTINCT e.user_id) AS people
         FROM events e
         LEFT JOIN roster_teams r
                ON r.team_id = e.team_id AND r.install_id = e.install_id
        WHERE e.day >= ?1 AND e.install_id IN (${marks})
        GROUP BY e.team_id ORDER BY (SUM(e.tokens_in)+SUM(e.tokens_out)) DESC`
    ).bind(since, ...ids).all();

    const members = await env.DB.prepare(
      `SELECT e.user_id,
              COALESCE(MAX(m.name), '') AS name,
              COALESCE(MAX(m.role), '') AS role,
              COALESCE(MAX(t.name), '') AS team_name,
              COUNT(*) AS runs, SUM(e.tokens_in) AS tokens_in,
              SUM(e.tokens_out) AS tokens_out, SUM(e.ms) AS ms
         FROM events e
         LEFT JOIN roster_members m
                ON m.user_id = e.user_id AND m.install_id = e.install_id
         LEFT JOIN roster_teams t
                ON t.team_id = e.team_id AND t.install_id = e.install_id
        WHERE e.day >= ?1 AND e.install_id IN (${marks})
        GROUP BY e.user_id ORDER BY (SUM(e.tokens_in)+SUM(e.tokens_out)) DESC`
    ).bind(since, ...ids).all();

    const activities = await env.DB.prepare(
      `SELECT event, COUNT(*) AS runs, SUM(tokens_in) AS tokens_in,
              SUM(tokens_out) AS tokens_out, SUM(ms) AS ms,
              SUM(CASE WHEN ok = 0 AND IFNULL(error,'') <> 'cancelled' THEN 1 ELSE 0 END) AS failed,
              SUM(CASE WHEN error = 'cancelled' THEN 1 ELSE 0 END) AS cancelled
         FROM events WHERE day >= ?1 AND install_id IN (${marks})
        GROUP BY event ORDER BY (SUM(tokens_in)+SUM(tokens_out)) DESC`
    ).bind(since, ...ids).all();

    // THE CROSS-TAB: EVERY ACCOUNT AGAINST EVERY TASK.
    //
    // The three queries above answer "which team spent most", "which person
    // spent most" and "which task cost most" — but never the question actually
    // asked of a bill, which is "what did THIS team spend on THAT task". Three
    // separate totals cannot be combined into it afterwards: knowing a team
    // spent 400k and that reviews cost 900k across the firm says nothing about
    // how much of that 900k was theirs.
    //
    // NULL team_id is the owner. Owners created before owners had teams report
    // unstamped, and their work belongs on its own line rather than being
    // folded into whichever team happens to sort first.
    const matrix = await env.DB.prepare(
      `SELECT e.team_id,
              CASE WHEN e.team_id IS NULL THEN 'Owner'
                   ELSE COALESCE(MAX(r.name), '') END AS name,
              e.event,
              COUNT(*) AS runs, SUM(e.tokens_in) AS tokens_in,
              SUM(e.tokens_out) AS tokens_out,
              SUM(e.reasoning_tokens) AS reasoning,
              SUM(e.cached_tokens) AS cached, SUM(e.ms) AS ms,
              SUM(CASE WHEN e.ok = 0 AND IFNULL(e.error,'') <> 'cancelled'
                       THEN 1 ELSE 0 END) AS failed
         FROM events e
         LEFT JOIN roster_teams r
                ON r.team_id = e.team_id AND r.install_id = e.install_id
        WHERE e.day >= ?1 AND e.install_id IN (${marks})
        GROUP BY e.team_id, e.event`
    ).bind(since, ...ids).all();

    // Firm-wide totals, computed here rather than summed in the browser: a
    // total assembled client-side drifts the moment one row is filtered out of
    // a view and nobody notices the bottom line changed with it.
    const totals = await env.DB.prepare(
      `SELECT COUNT(*) AS runs, SUM(tokens_in) AS tokens_in,
              SUM(tokens_out) AS tokens_out,
              SUM(reasoning_tokens) AS reasoning, SUM(cached_tokens) AS cached,
              SUM(ms) AS ms, COUNT(DISTINCT user_id) AS people,
              COUNT(DISTINCT team_id) AS teams
         FROM events WHERE day >= ?1 AND install_id IN (${marks})`
    ).bind(since, ...ids).first();

    return json({ ok: true, days,
                  machines: rows,
                  teams: teams.results || [],
                  members: members.results || [],
                  activities: activities.results || [],
                  matrix: matrix.results || [],
                  totals: totals || {} });
  }

  // ---- approve, block or forget a machine ----
  if (path === "/admin/machine" && request.method === "POST") {
    if (!env.DB) return json({ error: "control plane not configured" }, 503);
    const body = await request.json();
    const fp = String(body.fingerprint || "");
    const action = String(body.action || "");
    if (!fp) return json({ error: "fingerprint is required" }, 400);
    const now = new Date().toISOString();

    if (action === "approve") {
      // Checked at the moment of approval, not only on first sight: seats may
      // have been filled by another machine since this one appeared.
      const row = await env.DB.prepare(
        "SELECT licence_hash FROM machines WHERE fingerprint = ?1").bind(fp).first();
      if (!row) return json({ error: "no such machine" }, 404);
      const lic = await env.DB.prepare(
        "SELECT seats FROM licences WHERE licence_hash = ?1"
      ).bind(row.licence_hash).first();
      const seats = lic ? Number(lic.seats || 1) : 1;
      const used = await env.DB.prepare(
        `SELECT COUNT(*) AS n FROM machines
          WHERE licence_hash = ?1 AND status = 'active' AND fingerprint <> ?2`
      ).bind(row.licence_hash, fp).first();
      if (used && used.n >= seats) {
        return json({ error: `that licence allows ${seats} machine(s) and ` +
                             `${used.n} are already active. Block one first, ` +
                             `or raise the seat count.` }, 409);
      }
      await env.DB.prepare(
        "UPDATE machines SET status='active', reason=NULL, approved_at=?2 WHERE fingerprint=?1"
      ).bind(fp, now).run();
      return json({ ok: true, status: "active" });
    }

    if (action === "block") {
      await env.DB.prepare(
        "UPDATE machines SET status='blocked', reason=?2 WHERE fingerprint=?1"
      ).bind(fp, String(body.reason || "blocked by the supplier").slice(0, 200)).run();
      return json({ ok: true, status: "blocked" });
    }

    if (action === "forget") {
      // For a machine that genuinely no longer exists — a replaced PC. It frees
      // the seat; if that machine ever returns it comes back as pending.
      await env.DB.prepare("DELETE FROM machines WHERE fingerprint = ?1").bind(fp).run();
      return json({ ok: true, status: "forgotten" });
    }
    return json({ error: "action must be approve, block or forget" }, 400);
  }

  // ---- change how many machines a licence allows ----
  if (path === "/admin/seats" && request.method === "POST") {
    if (!env.DB) return json({ error: "control plane not configured" }, 503);
    const body = await request.json();
    const hash = String(body.licence_hash || "");
    const seats = Math.max(1, Number(body.seats || 1));
    if (!hash) return json({ error: "licence_hash is required" }, 400);
    await env.DB.prepare("UPDATE licences SET seats=?2 WHERE licence_hash=?1")
      .bind(hash, seats).run();
    const rec = await env.KITS.get("token:" + hash, "json");
    if (rec) { rec.seats = seats; await env.KITS.put("token:" + hash, JSON.stringify(rec)); }
    return json({ ok: true, seats });
  }

  // ---- one-time migration, re-runnable ----
  if (path === "/admin/migrate" && request.method === "POST") {
    if (!env.DB) return json({ error: "control plane not configured" }, 503);
    // ALTER TABLE has no IF NOT EXISTS in SQLite, so re-running would throw on
    // a column that already exists. Each is tried alone and a duplicate is
    // treated as success — the same pattern the app uses for its own schema.
    const alters = [
      "ALTER TABLE installs ADD COLUMN fingerprint TEXT DEFAULT ''",
      "ALTER TABLE installs ADD COLUMN hostname TEXT DEFAULT ''",
      "ALTER TABLE events ADD COLUMN meta TEXT",
    ];
    const done = [];
    for (const sql of alters) {
      try { await env.DB.prepare(sql).run(); done.push(sql); }
      catch (e) { if (!String(e).includes("duplicate column")) throw e; }
    }
    // The fleet tables (health, logins, errors, change log, diagnostics).
    await ensureSchema(env);
    return json({ ok: true, applied: done.length, fleet_tables: true });
  }

  // ---- fleet: health, errors, logins, change log, diagnostics ----
  const fleet = await fleetAdmin(request, env, path);
  if (fleet) return fleet;

  // ---- signed updates, repairs and removals ----
  const upd = await updateAdmin(request, env, path);
  if (upd) return upd;

  return json({ error: "not found" }, 404);
}

/* ------------------------------------------------------------------ *
 * Control plane — installs, usage, versions
 *
 * Authenticated by the SAME firm token that fetches kits, because it answers
 * the same question: is this a licensed installation. It is strictly
 * write-and-ask: an install may report what it did and ask what version it
 * should be on. It can read nothing back about itself or anyone else.
 *
 * NO CLIENT DATA REACHES THIS. The app sends counts and opaque ids; the fields
 * accepted below are an allowlist, so anything unexpected in a payload is
 * discarded here as well as at the sender. Two independent filters, because
 * the cost of one of them being wrong is a firm's client information landing
 * in a database that was promised never to hold any.
 * ------------------------------------------------------------------ */

/* Bring KV's licences into D1 so they can be joined against machines and
 * usage. KV stays authoritative for the auth check on the kit path — that has
 * to be fast and must not depend on the database. */
async function syncLicencesFromKV(env) {
  const listed = await env.KITS.list({ prefix: "token:" });
  const stmts = [];
  for (const k of listed.keys) {
    const rec = await env.KITS.get(k.name, "json");
    if (!rec) continue;
    const hash = k.name.slice(6);
    stmts.push(env.DB.prepare(
      `INSERT INTO licences (licence_hash, firm, note, seats, status, issued_at)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6)
       ON CONFLICT(licence_hash) DO UPDATE SET
         firm = excluded.firm, note = excluded.note, status = excluded.status`
    ).bind(hash, rec.firm || "", rec.note || "",
           Math.max(1, Number(rec.seats || 1)), rec.status || "active",
           rec.issued_at || new Date().toISOString()));
  }
  if (stmts.length) await env.DB.batch(stmts);
  return stmts.length;
}

/* ------------------------------------------------------------------ *
 * The machine registry — one row per PC, not per installation.
 * ------------------------------------------------------------------ */

async function registerMachine(env, request, body, licenceHash, licence,
                               installId, now) {
  const fp = String(body.fingerprint || request.headers.get("x-machine") || "")
    .slice(0, 64);
  // No fingerprint means an older app. It still works — refusing would break
  // every existing install the moment this deploys — but it cannot be counted
  // as a seat, because we cannot tell it apart from any other machine.
  if (!fp) return { status: "active", reason: null, unknown: true };

  const existing = await env.DB.prepare(
    "SELECT fingerprint, status, reason FROM machines WHERE fingerprint = ?1"
  ).bind(fp).first();

  let status = existing ? existing.status : "pending";
  let reason = existing ? existing.reason : null;

  if (!existing) {
    // A NEW MACHINE ARRIVES PENDING, ALWAYS. Seats are not auto-granted even
    // when spare: the supplier said every new machine waits for approval, and
    // an automatic first seat would mean a copied licence quietly working on
    // whichever PC ran it first.
    const seats = Number(licence.seats || 1);
    const used = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM machines WHERE licence_hash = ?1 AND status = 'active'"
    ).bind(licenceHash).first();
    reason = (used && used.n >= seats)
      ? `this licence allows ${seats} machine(s) and ${used.n} are already active`
      : "waiting for approval";
  }

  await env.DB.prepare(
    `INSERT INTO machines (fingerprint, licence_hash, install_id, firm, hostname,
                           os, app_version, status, reason, first_seen, last_seen)
     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?10)
     ON CONFLICT(fingerprint) DO UPDATE SET
       licence_hash = excluded.licence_hash, install_id = excluded.install_id,
       firm = excluded.firm, hostname = excluded.hostname, os = excluded.os,
       app_version = excluded.app_version, last_seen = excluded.last_seen`
  ).bind(fp, licenceHash, installId,
         String(body.firm || licence.firm || "").slice(0, 120),
         String(body.hostname || "").slice(0, 120),
         String(body.os || "").slice(0, 64),
         String(body.app_version || "").slice(0, 32),
         status, reason, now).run();

  return { status, reason, fingerprint: fp };
}

/* Is this machine allowed to take kits? The one gate that matters: without
 * kits there is no extraction, no review and no SoA. */
async function machineAllowed(env, request, licenceHash) {
  const fp = String(request.headers.get("x-machine") || "").slice(0, 64);

  // NO FINGERPRINT, NO SERVICE.
  //
  // This used to read `if (!fp) return { ok: true }` — a deliberate allowance
  // for app versions predating machine registration. The cost of that
  // allowance was that the one install which most needed watching, an old one,
  // was the one exempt from the gate: it fetched kits happily while never
  // appearing for approval and never recording which machine it was. A firm's
  // second install went unnoticed for weeks that way.
  //
  // Every supported version sends this header. An app that does not is either
  // too old to be supported or is not our app, and neither should be served.
  if (!fp) {
    return { ok: false, status: "unidentified",
             reason: "this app version cannot identify its machine — please update" };
  }
  const row = await env.DB.prepare(
    "SELECT status, reason FROM machines WHERE fingerprint = ?1"
  ).bind(fp).first();
  if (!row) {
    // Kits asked for by a machine that never said hello. Record it so it shows
    // up for approval rather than failing invisibly and repeatedly.
    const now = new Date().toISOString();
    await env.DB.prepare(
      `INSERT INTO machines (fingerprint, licence_hash, hostname, status, reason,
                             first_seen, last_seen)
       VALUES (?1, ?2, ?3, 'pending', 'seen fetching kits before registering', ?4, ?4)
       ON CONFLICT(fingerprint) DO UPDATE SET last_seen = excluded.last_seen`
    ).bind(fp, licenceHash,
           String(request.headers.get("x-hostname") || "").slice(0, 120), now).run();
    return { ok: false, status: "pending", reason: "waiting for approval" };
  }
  return { ok: row.status === "active", status: row.status, reason: row.reason };
}

const EVENT_COLUMNS = [
  "team_id", "user_id", "role", "event", "model",
  "tokens_in", "tokens_out", "reasoning_tokens", "cached_tokens",
  "ms", "ok", "error", "kit_version", "meta",
];

async function control(request, env, path) {
  if (!env.DB) {
    // The kit service keeps working without D1 bound. Losing usage reporting
    // must never take document conversion and reviews down with it.
    return json({ error: "control plane is not configured on this Worker" }, 503);
  }
  if (request.method !== "POST") return json({ error: "method not allowed" }, 405);

  const token = bearer(request);
  if (!token) return json({ error: "missing bearer token" }, 401);
  const licenceHash = await sha256(token);
  const licence = await env.KITS.get("token:" + licenceHash, "json");
  if (!licence) return json({ error: "licence not valid" }, 403);

  // A PAUSED OR REVOKED LICENCE STILL GETS AN ANSWER FROM /v1/lease, because
  // telling an app that it is paused is the entire purpose of that endpoint.
  // Rejecting it here with a bare 403 would leave the app unable to tell
  // "your licence was withdrawn" apart from "the network ate the request" —
  // and those two must produce different behaviour: one locks immediately, the
  // other waits out the grace period.
  //
  // /v1/update/* is the one other exception: a paused or withdrawn licence must
  // still be able to RECEIVE a removal order (updateRoutes serves it nothing else).
  if (licence.status !== "active" && path !== "/v1/lease" &&
      !path.startsWith("/v1/update/")) {
    return json({ error: "licence not valid" }, 403);
  }

  let body;
  try {
    body = await request.json();
  } catch (e) {
    return json({ error: "body must be JSON" }, 400);
  }
  const installId = String(body.install_id || "").slice(0, 64);
  if (!installId) return json({ error: "install_id is required" }, 400);

  const now = new Date().toISOString();
  try { await ensureSchema(env); } catch (e) { /* the lease must still answer */ }

  if (path.startsWith("/v1/update/")) {
    return updateRoutes(request, env, path, licence, installId, body, now);
  }

  // ---- the lease: "am I still allowed to run?" ----
  //
  // Asked roughly every twelve hours. The app locks on 'paused' or 'revoked',
  // carries on for the grace period when it cannot reach us at all, and treats
  // anything it does not understand as a failed check rather than a verdict.
  //
  // A BLOCKED MACHINE COUNTS AS PAUSED. Blocking one PC of a firm with three
  // should stop that PC, not the firm — and since the lease is answered per
  // machine, that falls out naturally.
  if (path === "/v1/lease") {
    const fp = String(body.fingerprint ||
                      request.headers.get("x-machine") || "").slice(0, 64);

    let status = licence.status === "active" ? "active" : licence.status;
    let reason = "";

    if (status === "active" && fp) {
      const m = await env.DB.prepare(
        "SELECT status, reason FROM machines WHERE fingerprint = ?1"
      ).bind(fp).first();
      if (m && m.status === "blocked") {
        status = "paused";
        reason = m.reason || "This machine's access has been withdrawn.";
      }
    }

    if (status !== "active" && status !== "paused") status = "revoked";

    if (!reason) {
      reason = status === "paused"
        ? (licence.paused_reason ||
           "This installation has been paused. Please contact your supplier.")
        : status === "revoked"
          ? "This installation's licence has been withdrawn."
          : "";
    }

    // Keep last_seen honest even while paused: knowing a locked-out firm is
    // still switching the app on is exactly what tells you they want it back.
    if (fp) {
      await env.DB.prepare(
        "UPDATE machines SET last_seen = ?1 WHERE fingerprint = ?2"
      ).bind(now, fp).run();
    }

    const cfg = licence.config || {};
    return json({
      ok: true,
      channel: channelOf(env),
      status: status,
      reason: reason,
      // Per-licence timings, so a firm on a bad connection can be given a
      // longer rope from the panel rather than from a new build.
      every_hours: Number(cfg.lease_every_hours) || null,
      grace_hours: Number(cfg.lease_grace_hours) || null,
    });
  }

  if (path === "/v1/hello") {
    await env.DB.prepare(
      `INSERT INTO installs (install_id, firm, licence_hash, app_version, os,
                             first_seen, last_seen)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?6)
       ON CONFLICT(install_id) DO UPDATE SET
         firm = excluded.firm, licence_hash = excluded.licence_hash,
         app_version = excluded.app_version, os = excluded.os,
         last_seen = excluded.last_seen`
    ).bind(installId, String(body.firm || "").slice(0, 120), licenceHash,
           String(body.app_version || "").slice(0, 32),
           String(body.os || "").slice(0, 64), now).run();

    // Register the MACHINE. install_id lives in a file on the firm's disk, so
    // copying that file makes two PCs report as one install. The fingerprint
    // comes from the hardware, so a shared licence shows up as two rows.
    const machine = await registerMachine(env, request, body, licenceHash,
                                          licence, installId, now);

    // WHAT THE INSTALL SAYS ABOUT ITSELF, kept as one row per install and only
    // rewritten when it changed or has aged six hours. Never allowed to fail the
    // heartbeat: a health write that errors must not stop a firm being told its
    // model key or its settings.
    try { await storeHealth(env, installId, body.health, now); } catch (e) { /* ignore */ }
    try { await maybePurge(env, now); } catch (e) { /* ignore */ }

    const rel = await env.DB.prepare(
      "SELECT app_version, notes FROM release_channel WHERE id = 1").first();
    const cfg = licence.config || {};
    return json({ ok: true, firm: licence.firm,
                  channel: channelOf(env),
                  latest_version: rel ? rel.app_version : null,
                  notes: rel ? rel.notes : "",
                  // THE ADDRESSES, ON EVERY HEARTBEAT. This is how a live
                  // install is moved to a different Worker or a different
                  // Cloudflare account without anyone touching the machine:
                  // change the config here, and the next heartbeat carries the
                  // new address home. It needs the OLD address to work once,
                  // not forever, which is the whole difference between a
                  // migration and a re-installation.
                  control_url: cfg.control_url || null,
                  kit_url: cfg.kit_url || null,
                  // Handed down on every heartbeat, so changing which model
                  // runs a task is one edit here rather than a release.
                  models: await globalModels(env),
                  // Endpoints per model, alongside the models themselves. Sent
                  // as its own field because it is keyed by MODEL where models
                  // are keyed by TASK, and merging the two shapes is how a
                  // lookup silently misses.
                  model_providers: await globalProviders(env),
                  // Stamped on what the install is about to apply, so it knows
                  // which version it now holds without a second call.
                  // Per licence: the newer of the global settings and THIS
                  // firm's own key change, so rotating one firm's key moves
                  // only that firm's installs.
                  config_version: await configVersion(env, licence),
                  // THE FIRM'S CURRENT MODEL KEY, ON THE HEARTBEAT.
                  //
                  // It used to reach an install only through /v1/activate, so a
                  // key that expired or was rotated stayed dead on every
                  // machine until somebody re-entered the licence key by hand —
                  // at each firm, because each firm has its own key and its own
                  // expiry. The same rule as activation applies: released only
                  // to an APPROVED machine, never to a pending one. Absent (not
                  // empty) when there is nothing to send, and the app treats a
                  // blank as "keep what you have", so a firm without a key set
                  // here can never have a working key wiped by this.
                  model_key: (machine.status === "active" && cfg.openrouter_key)
                    ? cfg.openrouter_key : null,
                  // THE RATES TRAVEL WITH THE MODELS. The firm's own usage page
                  // shows what their work cost, and it must show the supplier's
                  // price rather than compute one locally — a rate typed in two
                  // places is two rates, and the day they differ is the day an
                  // invoice is disputed.
                  rates: await globalRates(env),
                  // Told plainly, on the heartbeat. A new machine that learns
                  // it is pending can say so on screen, instead of the firm
                  // discovering it when a kit fetch fails for no stated reason.
                  install_status: machine.status,
                  install_reason: machine.reason || null,
                  // What we can ask of this install without anyone there doing
                  // anything: refresh its screens, thin its reporting, send a
                  // support bundle. See commandsFor().
                  commands: await commandsFor(env, installId) });
  }

  // ---- activation: the app asks who it is and what it may use ----
  //
  // WHY THIS ENDPOINT EXISTS. A firm used to type five values into a settings
  // page: firm name, model key, kit address, licence key, reporting address.
  // Four of them were ours, one of them was a live credential, and every one of
  // them could be changed or emptied by the person who typed it. A firm that
  // blanked the reporting address kept working and stopped being visible.
  //
  // Now they type one thing. This endpoint answers with the rest.
  //
  // THE MODEL KEY IS RELEASED ONLY TO AN APPROVED MACHINE. A pending machine
  // gets its firm name — enough to show "waiting for approval" and name the
  // firm doing the waiting — and nothing it could spend money with. That
  // ordering matters: registration happens first, so a new machine appears in
  // the control panel for approval as a result of trying to activate, rather
  // than needing to be added by hand before it can ask.
  if (path === "/v1/activate") {
    const machine = await registerMachine(env, request, body, licenceHash,
                                          licence, installId, now);
    const cfg = licence.config || {};
    const approved = machine.status === "active";

    return json({
      ok: true,
      channel: channelOf(env),
      firm: licence.firm,
      seats: Number(licence.seats || 1),
      status: machine.status,
      reason: machine.reason || null,
      fingerprint: machine.fingerprint,
      // Present and complete, or absent entirely. A half-configuration is
      // worse than none: the app would save what it got, look configured, and
      // fail at the first model call with an error about a missing key that
      // the firm has no way to supply.
      config: approved ? {
        openrouter_key: cfg.openrouter_key || "",
        kit_url: cfg.kit_url || "",
        control_url: cfg.control_url || "",
        // GLOBAL, NOT PER FIRM. Which model runs which task is a product
        // decision, the same for everybody — a per-firm table would mean four
        // fields to fill in every time a licence is issued and four places to
        // forget when a model is retired.
        models: await globalModels(env),
        model_providers: await globalProviders(env),
      } : null,
      // Said plainly rather than inferred from a null config. "Approved but we
      // never set your model key" and "not approved yet" are different phone
      // calls, and the app cannot tell them apart without being told.
      configured: Boolean(cfg.openrouter_key && cfg.kit_url && cfg.control_url),
    });
  }

  // ---- the names behind the ids ----
  if (path === "/v1/roster") {
    const teams = Array.isArray(body.teams) ? body.teams.slice(0, 200) : [];
    const members = Array.isArray(body.members) ? body.members.slice(0, 500) : [];

    const stmts = [];
    for (const t of teams) {
      if (!t || !t.team_id) continue;
      stmts.push(env.DB.prepare(
        `INSERT INTO roster_teams (install_id, team_id, name, updated_at)
         VALUES (?1, ?2, ?3, ?4)
         ON CONFLICT(install_id, team_id) DO UPDATE SET
           name = excluded.name, updated_at = excluded.updated_at`
      ).bind(installId, String(t.team_id).slice(0, 64),
             String(t.name || "").slice(0, 120), now));
    }
    for (const m of members) {
      if (!m || !m.user_id) continue;
      stmts.push(env.DB.prepare(
        `INSERT INTO roster_members
           (install_id, user_id, team_id, name, role, status, updated_at)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)
         ON CONFLICT(install_id, user_id) DO UPDATE SET
           team_id = excluded.team_id, name = excluded.name,
           role = excluded.role, status = excluded.status,
           updated_at = excluded.updated_at`
      ).bind(installId, String(m.user_id).slice(0, 64),
             m.team_id ? String(m.team_id).slice(0, 64) : null,
             String(m.name || "").slice(0, 120),
             String(m.role || "").slice(0, 32),
             String(m.status || "").slice(0, 32), now));
    }
    if (stmts.length) await env.DB.batch(stmts);
    return json({ ok: true, teams: teams.length, members: members.length });
  }

  if (path === "/v1/events") {
    const events = Array.isArray(body.events) ? body.events.slice(0, 200) : [];
    const cmds = await commandsFor(env, installId);
    const level = cmds.telemetry;

    // Health, logins, errors: the same request as the usage events, so the
    // fleet screens cost no extra Worker request, ever.
    try { await storeHealth(env, installId, body.health, now); } catch (e) { /* ignore */ }
    const extra = [
      ...opsRows(env, installId, body.ops, level, now),
      ...errorRows(env, installId, body.errors, level, now),
    ];
    if (extra.length) { try { await env.DB.batch(extra); } catch (e) { /* ignore */ } }

    if (!events.length) {
      return json({ ok: true, stored: 0, commands: cmds,
                    config_version: await configVersion(env, licence) });
    }

    const stmt = env.DB.prepare(
      `INSERT INTO events (install_id, ts, day, team_id, user_id, role, event,
                           model, tokens_in, tokens_out, reasoning_tokens,
                           cached_tokens, ms, ok, error, kit_version, meta)
       VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12,?13,?14,?15,?16,?17)`);

    const rows = [];
    for (const e of events) {
      if (!e || typeof e !== "object" || !e.event) continue;
      // Allowlist again, on this side. Anything the sender did not intend to
      // include cannot be written by being present in the payload.
      const f = {};
      for (const c of EVENT_COLUMNS) f[c] = e[c];
      const ts = typeof e.ts === "number"
        ? new Date(e.ts * 1000).toISOString() : now;
      let meta = null;
      if (f.meta && typeof f.meta === "object") meta = JSON.stringify(f.meta).slice(0, 500);
      else if (typeof f.meta === "string") meta = f.meta.slice(0, 500);
      rows.push(stmt.bind(
        installId, ts, ts.slice(0, 10),
        str(f.team_id, 64), str(f.user_id, 64), str(f.role, 20),
        str(f.event, 60), str(f.model, 120),
        num(f.tokens_in), num(f.tokens_out), num(f.reasoning_tokens),
        num(f.cached_tokens), num(f.ms),
        f.ok === false ? 0 : 1, str(f.error, 200), str(f.kit_version, 60), meta));
    }
    if (rows.length) await env.DB.batch(rows);
    // THE VERSION RIDES BACK ON A REQUEST THAT ALREADY HAPPENS.
    //
    // Config used to reach a running install only via hello(), on a one hour
    // timer, so a change on the control panel landed somewhere between nought
    // and sixty minutes later. That is not slow so much as UNPREDICTABLE: a
    // supplier could not tell "not applied yet" from "did not save" from
    // "broken", and the usual advice was to restart an app the whole office is
    // working through.
    //
    // This response was discarded. Events already post every thirty seconds
    // whenever there is unsent work, authenticated, to this same Worker — so
    // the version costs one indexed read on a round trip already being made,
    // and no new request from any install, ever.
    return json({ ok: true, stored: rows.length, commands: cmds,
                  config_version: await configVersion(env, licence) });
  }

  // ---- a support bundle, sent only when we asked for one ----
  if (path === "/v1/diag") {
    const token = String(body.token || "").slice(0, 64);
    let bundle = JSON.stringify(body.bundle || {});
    if (bundle.length > 60000) bundle = JSON.stringify({ truncated: true,
      keys: Object.keys(body.bundle || {}).slice(0, 30) });
    const cur = await env.DB.prepare(
      "SELECT token, received_at FROM diag WHERE install_id = ?1").bind(installId).first();
    // Only against an open request, with its own token: nothing can be pushed
    // into this table unasked.
    if (!cur || !cur.token || cur.received_at || cur.token !== token)
      return json({ error: "no open request" }, 409);
    await env.DB.prepare(
      "UPDATE diag SET received_at = ?1, bundle = ?2, token = NULL WHERE install_id = ?3"
    ).bind(now, bundle, installId).run();
    return json({ ok: true });
  }

  // ---- the firm owner's forgotten password: a request the supplier approves ----
  //
  // WHY IT LOOKS LIKE THIS. Nobody can be shown a password (they are stored
  // one-way), and nobody at a firm should be asked to run a script. So the
  // owner presses a button; we get a request carrying a four-digit number the
  // owner reads out over the phone; we approve it in the admin panel; the
  // owner's own screen then lets them choose a new password. The Worker never
  // sees a password. It only says yes or no to a request this install made.
  //
  // Cheap by construction: one row per request, a few requests a year per
  // firm, and the polling that follows is one tiny read.
  if (path === "/v1/reset/request") {
    const since = new Date(Date.parse(now) - 3600000).toISOString();
    const recent = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM reset_requests WHERE install_id = ?1 AND created_at > ?2"
    ).bind(installId, since).first();
    if (recent && recent.n >= 5)
      return json({ error: "too many requests - try again in an hour" }, 429);
    const rnd = new Uint8Array(12);
    crypto.getRandomValues(rnd);
    const id = "rst_" + Array.from(rnd.slice(0, 8), (b) => b.toString(16).padStart(2, "0")).join("");
    // Four digits, from the same random source. Not a secret (it is read aloud);
    // it only lets the supplier be sure they approve the request the owner is
    // looking at.
    const code = String(((rnd[8] << 24 | rnd[9] << 16 | rnd[10] << 8 | rnd[11]) >>> 0) % 10000)
      .padStart(4, "0");
    const expires = new Date(Date.parse(now) + RESET_TTL_MIN * 60000).toISOString();
    await env.DB.batch([
      env.DB.prepare(
        "UPDATE reset_requests SET status = 'expired' WHERE install_id = ?1 AND status IN ('pending', 'approved')"
      ).bind(installId),
      env.DB.prepare(
        `INSERT INTO reset_requests (id, install_id, hostname, code, status, created_at, expires_at)
         VALUES (?1, ?2, ?3, ?4, 'pending', ?5, ?6)`
      ).bind(id, installId, String(body.hostname || "").slice(0, 80), code, now, expires),
    ]);
    return json({ ok: true, id, code, expires_at: expires });
  }

  if (path === "/v1/reset/status") {
    const row = await env.DB.prepare(
      "SELECT status, expires_at FROM reset_requests WHERE id = ?1 AND install_id = ?2"
    ).bind(String(body.id || "").slice(0, 40), installId).first();
    if (!row) return json({ ok: true, status: "unknown" });
    let status = row.status;
    if ((status === "pending" || status === "approved") && row.expires_at < now) status = "expired";
    return json({ ok: true, status, expires_at: row.expires_at });
  }

  if (path === "/v1/reset/used") {
    await env.DB.prepare(
      `UPDATE reset_requests SET status = 'used', used_at = ?3
        WHERE id = ?1 AND install_id = ?2 AND status = 'approved'`
    ).bind(String(body.id || "").slice(0, 40), installId, now).run();
    return json({ ok: true });
  }

  // ---- the terms of use: one text for every firm, edited in the admin panel ----
  if (path === "/v1/terms") {
    const r = await env.DB.prepare(
      "SELECT key, value FROM config WHERE key IN ('terms_version', 'terms_title', 'terms_text')"
    ).all();
    const t = {};
    for (const x of ((r && r.results) || [])) t[x.key] = x.value;
    return json({ ok: true, version: t.terms_version || "", title: t.terms_title || "",
                  text: t.terms_text || "" });
  }

  return json({ error: "not found" }, 404);
}

function str(v, max) {
  if (v === undefined || v === null) return null;
  return String(v).slice(0, max);
}

function num(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.trunc(n) : 0;
}

/* ------------------------------------------------------------------ *
 * Helpers
 * ------------------------------------------------------------------ */

/* Find a licence's KV key from either the plaintext token or a hash prefix.
 * Lifted out of /admin/revoke so /admin/firm-config identifies a licence the
 * same way: two endpoints that resolve "which licence" differently is how one
 * of them ends up editing the wrong firm. */
/* THE ONE MODEL ASSIGNMENT, FOR EVERY FIRM.
 *
 * Kept in KV under a single key rather than on each licence. Which model runs
 * an extraction is a product decision, not a per-customer one: a per-firm table
 * meant four fields to fill in on every licence issued, four places to forget
 * when a model was retired, and firms silently running different models with
 * nothing to say which. One key, read on activation and on every heartbeat, so
 * changing a model everywhere is one edit and no release.
 */
const MODELS_KEY = "config:models";

async function globalRates(env) {
  // The supplier's prices, per MILLION tokens. Zeroes rather than a guess when
  // unset: a made-up default would put a plausible, wrong number on a firm's
  // invoice, and a plausible wrong number is far more dangerous than a zero
  // that visibly needs attention.
  const zero = { input: 0, output: 0, cached: 0 };
  const empty = { extraction: zero, review: zero, soa: zero, chat: zero,
                  currency: "USD" };
  try {
    if (env.DB) {
      const row = await env.DB.prepare(
        "SELECT value FROM config WHERE key = 'rates'").first();
      if (row && row.value) return { ...empty, ...JSON.parse(row.value) };
    }
  } catch (e) { /* unset rates must never break a heartbeat */ }
  return empty;
}


/* WHICH ENDPOINTS MAY SERVE WHICH MODEL. Keyed by the model's OpenRouter slug,
 * never by task: providers belong to a model, so choosing the same model for
 * two tasks must not mean choosing its endpoints twice.
 *
 *   { "z-ai/glm-5.2": ["coreweave/fp4", "decart/fp4"] }
 *
 * First is primary, second is the fallback, and the app sends allow_fallbacks
 * false so nothing outside the pair may serve. An absent entry means a plain
 * call, which is what every unconfigured model gets.
 *
 * D1 for the same reason globalModels uses D1 — KV is eventually consistent and
 * a settings screen that reads back last minute's value looks broken. */
function cleanProviders(input) {
  const out = {};
  if (!input || typeof input !== "object") return out;
  for (const key of Object.keys(input)) {
    const slug = String(key || "").trim().slice(0, 160);
    if (!slug) continue;
    const list = Array.isArray(input[key]) ? input[key] : [];
    const picks = [];
    for (const p of list) {
      const name = String(p || "").trim().toLowerCase().slice(0, 80);
      // Duplicates dropped: the same endpoint as primary AND fallback is a
      // shortlist of one wearing a disguise, and it removes the fallback.
      if (name && !picks.includes(name)) picks.push(name);
      if (picks.length === 2) break;
    }
    if (picks.length) out[slug] = picks;
  }
  return out;
}

/* WHEN THE SUPPLIER-WIDE SETTINGS LAST CHANGED.
 *
 * Derived, never maintained. A counter somebody has to remember to bump is a
 * counter that eventually is not bumped, and then every install is confidently
 * stale with a version number saying it is current. config already stamps
 * updated_at on every write, so the newest of those three rows IS the version:
 * it cannot be forgotten because it is not a separate act.
 *
 * Empty string when nothing has ever been saved, which reads as "no config to
 * be behind on" rather than as version zero. */
async function configVersion(env, licence) {
  // THIS FIRM'S OWN KEY CHANGE COUNTS TOO. The three rows above are global, so
  // on their own a rotated model key — which is per firm — could never move the
  // version an install polls, and the install would never think to fetch it.
  // The stamp lives on the licence record (written by /admin/firm-config) and
  // ISO timestamps compare correctly as strings. Called without a licence (the
  // admin adoption count) it is exactly the global figure it always was.
  const own = (licence && licence.config && licence.config.key_updated_at)
    ? String(licence.config.key_updated_at) : "";
  if (!env.DB) return own;
  try {
    const row = await env.DB.prepare(
      `SELECT MAX(updated_at) AS v FROM config
        WHERE key IN ('models', 'model_providers', 'rates')`
    ).first();
    const global = (row && row.v) ? String(row.v) : "";
    return own > global ? own : global;
  } catch (e) {
    // Unreadable means "cannot say", and the install treats an empty version as
    // no reason to refresh. Better a missed refresh than a refresh storm from
    // every install at once because a query failed.
    return "";
  }
}

async function globalProviders(env) {
  if (!env.DB) return {};
  try {
    const row = await env.DB.prepare(
      "SELECT value FROM config WHERE key = 'model_providers'"
    ).first();
    if (!row || !row.value) return {};
    const parsed = JSON.parse(row.value);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch (e) {
    // A missing row, a missing table or a bad parse all mean the same thing to
    // an install: no pin, plain call. None of them may break a heartbeat.
    return {};
  }
}

async function globalModels(env) {
  // D1, NOT KV, AND THIS IS THE WHOLE POINT.
  //
  // Models used to live in KV. KV is EVENTUALLY CONSISTENT: a write can take up
  // to a minute to become visible to reads. So saving the four assignments
  // genuinely succeeded, the Worker genuinely answered ok, and reading them
  // back seconds later genuinely returned the previous value — every dropdown
  // reset to "not set" and the panel showed nothing. Nothing was broken and
  // nothing was miswired; the storage simply does not promise what a settings
  // screen needs.
  //
  // D1 is strongly consistent. A save is visible on the next read, always.
  //
  // KV IS STILL WRITTEN, as a fallback only. Reads happen on every heartbeat,
  // and if D1 is ever unbound or empty the fallback keeps firms running on
  // their assigned models rather than dropping them onto built-in defaults.
  try {
    if (env.DB) {
      const row = await env.DB.prepare(
        "SELECT value FROM config WHERE key = 'models'").first();
      if (row && row.value) {
        const parsed = JSON.parse(row.value);
        if (parsed && Object.keys(parsed).length) return parsed;
      }
    }
  } catch (e) { /* fall through to KV */ }
  try {
    return (await env.KITS.get(MODELS_KEY, "json")) || {};
  } catch (e) {
    return {};
  }
}

/* The four tasks, and the only efforts we will forward.
 *
 * VALIDATED HERE RATHER THAN AT THE APP. An unknown effort reaching OpenRouter
 * is a 400 on somebody's review, and the person who typed it is not the person
 * who sees the failure. */
const TASKS = ["extraction", "review", "soa", "chat"];
const EFFORTS = ["auto", "minimal", "low", "medium", "high", "xhigh"];

function cleanModels(input) {
  const out = {};
  if (!input || typeof input !== "object") return out;
  for (const task of TASKS) {
    const entry = input[task];
    if (!entry || typeof entry !== "object") continue;
    const model = String(entry.model || "").trim().slice(0, 160);
    if (!model) continue;
    const effort = String(entry.effort || "auto").trim().toLowerCase();
    out[task] = { model, effort: EFFORTS.includes(effort) ? effort : "auto" };
  }
  return out;
}

async function tokenKey(env, body) {
  if (body.token) return "token:" + (await sha256(body.token));
  if (body.hash) {
    const listed = await env.KITS.list({ prefix: "token:" });
    const found = listed.keys.find((k) => k.name.slice(6).startsWith(body.hash));
    return found ? found.name : null;
  }
  return null;
}

function bearer(request) {
  const a = request.headers.get("Authorization") || "";
  return a.startsWith("Bearer ") ? a.slice(7).trim() : "";
}

/**
 * Length-independent comparison. A plain === on a secret leaks its length and
 * its matching prefix through timing, and doing it properly costs nothing.
 */
function timingSafeEqual(a, b) {
  const ab = new TextEncoder().encode(a);
  const bb = new TextEncoder().encode(b);
  if (ab.length !== bb.length) return false;
  let diff = 0;
  for (let i = 0; i < ab.length; i++) diff |= ab[i] ^ bb[i];
  return diff === 0;
}

async function sha256(s) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

function b64url(bytes) {
  return btoa(String.fromCharCode.apply(null, Array.from(bytes)))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/**
 * Usage metering. Records WHO fetched WHAT and WHEN — never client content,
 * because none passes through this service and none ever should. Optional: if
 * the Analytics Engine binding is absent the service behaves identically,
 * which keeps dashboard setup to one binding instead of two.
 */
async function meter(env, firm, kit, status) {
  if (!env.METER) return;
  try {
    env.METER.writeDataPoint({
      blobs: [firm, kit, String(status)], doubles: [1], indexes: [firm],
    });
  } catch (e) { /* metering must never break a fetch */ }
}

function json(obj, status) {
  return new Response(JSON.stringify(obj, null, 2), {
    status: status || 200,
    headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
  });
}

function html(body) {
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/html; charset=utf-8" },
  });
}

function preflight() {
  return new Response(null, {
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, PUT, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Authorization, If-None-Match, X-Admin-Secret, Content-Type",
    },
  });
}

/* ------------------------------------------------------------------ *
 * The admin page — the visual view of what is published and who can read it.
 * The secret is typed in, held in the tab only, and never stored anywhere.
 * ------------------------------------------------------------------ */

/* THE PANEL IS READ-ONLY FROM 0.6.0 ONWARDS.
 *
 * WHY EVERY BUTTON WAS REMOVED
 * Two places could do the same jobs — this page and the ParaIQ Admin app — and
 * one of those jobs could not be undone. Issuing a licence here printed the key
 * on screen once and stored it nowhere, because the Worker keeps only a hash.
 * Close the tab and the licence exists, is billable, and can never be sent to
 * anybody. That happened.
 *
 * The admin app writes the key to the supplier's own record BEFORE showing it,
 * so the same accident costs nothing. Everything else — pausing, revoking,
 * approving machines, setting models, publishing a release — moved with it, not
 * because those are dangerous but because a control surface split across two
 * screens means checking both and trusting neither.
 *
 * This page stays as a window, deliberately. If the admin app will not start,
 * you can still see what is licensed, which machines are live and what version
 * they run, and no page that only reads can make things worse while you fix it.
 *
 * The /admin/* API is unchanged. The admin app calls it.
 */
/* ------------------------------------------------------------------ *
 * FLEET: health, logins, errors, changes and remote diagnostics (0.7.14)
 *
 * WHY THIS EXISTS. The supplier could see a version number and a token count
 * per install, and nothing else. A client running an old screen on a new
 * backend, a half-installed update, a Word that would not start or a login
 * that kept failing were all invisible from here, and the only way to find out
 * was to ask the firm to run commands. This block is the other half of that
 * conversation: what an install reports about itself, and what we can ask of
 * it without anyone at the firm doing anything.
 *
 * THE FREE-TIER RULES THIS FILE IS WRITTEN TO (checked against Cloudflare's
 * published limits: Workers 100,000 requests/day and 10 ms CPU, 50 D1 queries
 * per invocation; D1 100,000 rows written/day, index rows included; KV 100,000
 * reads, 1,000 writes and 1,000 list calls/day):
 *
 *   1. NO NEW REQUEST TYPE ON THE HOT PATH. Health rides the hourly hello, and
 *      logins, errors and changes ride the events batch that already posts. The
 *      only new calls are rare: a support bundle, when we ask for one.
 *   2. FEW ROWS. Health is one row per install, rewritten only when it changed
 *      or is six hours old. An error is one row per (fingerprint, install) with
 *      a counter, however often it recurs. Logins are one row each, with a
 *      single index.
 *   3. NO KV LIST, NO KV WRITE, in any of this. The fleet screens read D1 only
 *      (licences are mirrored there), because KV list is capped at 1,000 a day
 *      and a panel left open would spend it.
 *   4. AT MOST A HANDFUL OF D1 QUERIES PER INVOCATION (always batched), because
 *      the free plan allows 50.
 *   5. RETENTION. One bounded purge per day, run from whichever hello arrives
 *      first, so storage cannot creep up on the 5 GB limit and no cron trigger
 *      is needed.
 *   6. A VALVE. config.telemetry_level (full | lean | off) is handed to every
 *      install on its next reply, so if a limit ever gets close, one edit
 *      thins everything out. Cost events (what billing reads) are never
 *      thinned.
 * ------------------------------------------------------------------ */

const OPS_KINDS = new Set([
  "session.login", "session.login_failed", "session.logout",
  "app.start", "change.applied", "install.check",
  "terms.accepted", "password.reset",
]);
// What "lean" keeps: the things that say something is wrong or something moved.
const LEAN_OPS = new Set(["session.login_failed", "app.start", "install.check",
                          "change.applied", "terms.accepted", "password.reset"]);
const ERROR_KINDS = new Set(["server", "browser", "stream", "install", "other"]);
const HEALTH_MAX = 6000;
const RETENTION_DAYS = { ops: 90, errors: 180, audit: 400, events: 400, diag: 30, resets: 60, updates: 180 };

const RESET_TTL_MIN = 30;

let _schemaReady = null;

const FLEET_DDL = [
  `CREATE TABLE IF NOT EXISTS install_health (
     install_id     TEXT PRIMARY KEY,
     updated_at     TEXT NOT NULL,
     hash           TEXT NOT NULL DEFAULT '',
     ui_build       TEXT NOT NULL DEFAULT '',
     integrity      TEXT NOT NULL DEFAULT '',
     integrity_bad  INTEGER NOT NULL DEFAULT 0,
     data           TEXT NOT NULL DEFAULT '{}'
   )`,
  `CREATE TABLE IF NOT EXISTS ops_events (
     id          INTEGER PRIMARY KEY AUTOINCREMENT,
     install_id  TEXT NOT NULL,
     ts          TEXT NOT NULL,
     day         TEXT NOT NULL,
     kind        TEXT NOT NULL,
     team_id     TEXT,
     user_id     TEXT,
     role        TEXT,
     ok          INTEGER NOT NULL DEFAULT 1,
     detail      TEXT
   )`,
  `CREATE INDEX IF NOT EXISTS idx_ops_install_ts ON ops_events(install_id, ts)`,
  `CREATE TABLE IF NOT EXISTS errors (
     fp           TEXT NOT NULL,
     install_id   TEXT NOT NULL,
     kind         TEXT NOT NULL DEFAULT 'other',
     where_at     TEXT NOT NULL DEFAULT '',
     cls          TEXT NOT NULL DEFAULT '',
     message      TEXT NOT NULL DEFAULT '',
     app_version  TEXT NOT NULL DEFAULT '',
     ui_build     TEXT NOT NULL DEFAULT '',
     first_seen   TEXT NOT NULL,
     last_seen    TEXT NOT NULL,
     count        INTEGER NOT NULL DEFAULT 1,
     status       TEXT NOT NULL DEFAULT 'open',
     PRIMARY KEY (fp, install_id)
   )`,
  `CREATE INDEX IF NOT EXISTS idx_errors_last ON errors(last_seen)`,
  `CREATE TABLE IF NOT EXISTS audit (
     id      INTEGER PRIMARY KEY AUTOINCREMENT,
     ts      TEXT NOT NULL,
     actor   TEXT NOT NULL DEFAULT 'admin',
     action  TEXT NOT NULL,
     target  TEXT NOT NULL DEFAULT '',
     detail  TEXT NOT NULL DEFAULT ''
   )`,
  `CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts)`,
  `CREATE TABLE IF NOT EXISTS reset_requests (
     id          TEXT PRIMARY KEY,
     install_id  TEXT NOT NULL,
     hostname    TEXT NOT NULL DEFAULT '',
     code        TEXT NOT NULL,
     status      TEXT NOT NULL DEFAULT 'pending',
     created_at  TEXT NOT NULL,
     expires_at  TEXT NOT NULL,
     decided_at  TEXT,
     decided_by  TEXT,
     used_at     TEXT
   )`,
  `CREATE INDEX IF NOT EXISTS idx_reset_status ON reset_requests(status, created_at)`,
  `CREATE TABLE IF NOT EXISTS diag (
     install_id    TEXT PRIMARY KEY,
     requested_at  TEXT NOT NULL,
     token         TEXT,
     received_at   TEXT,
     bundle        TEXT
   )`,
  `CREATE TABLE IF NOT EXISTS releases (
     channel      TEXT NOT NULL,
     version      TEXT NOT NULL,
     build_seq    INTEGER NOT NULL DEFAULT 0,
     release_json TEXT NOT NULL,
     sig          TEXT NOT NULL,
     zip_size     INTEGER NOT NULL DEFAULT 0,
     zip_sha256   TEXT NOT NULL DEFAULT '',
     has_package  INTEGER NOT NULL DEFAULT 0,
     uploaded_at  TEXT NOT NULL,
     PRIMARY KEY (channel, version)
   )`,
  `CREATE TABLE IF NOT EXISTS update_orders (
     nonce        TEXT PRIMARY KEY,
     install_id   TEXT NOT NULL,
     channel      TEXT NOT NULL,
     action       TEXT NOT NULL,
     version      TEXT NOT NULL DEFAULT '',
     order_b64    TEXT NOT NULL,
     sig          TEXT NOT NULL,
     issued_at    INTEGER NOT NULL DEFAULT 0,
     expires_at   INTEGER NOT NULL,
     note         TEXT NOT NULL DEFAULT '',
     created_at   INTEGER NOT NULL,
     created_by   TEXT NOT NULL DEFAULT 'admin',
     cancelled_at INTEGER
   )`,
  `CREATE INDEX IF NOT EXISTS idx_orders_install ON update_orders(install_id, expires_at)`,
  `CREATE TABLE IF NOT EXISTS update_status (
     install_id      TEXT PRIMARY KEY,
     updated_at      TEXT NOT NULL,
     updater_version TEXT NOT NULL DEFAULT '',
     version         TEXT NOT NULL DEFAULT '',
     build_seq       INTEGER NOT NULL DEFAULT 0,
     app_running     INTEGER NOT NULL DEFAULT 0,
     idle            INTEGER,
     last_outcome    TEXT NOT NULL DEFAULT ''
   )`,
  `CREATE TABLE IF NOT EXISTS update_reports (
     id           INTEGER PRIMARY KEY AUTOINCREMENT,
     install_id   TEXT NOT NULL,
     nonce        TEXT NOT NULL DEFAULT '',
     outcome      TEXT NOT NULL,
     terminal     INTEGER NOT NULL DEFAULT 0,
     detail       TEXT NOT NULL DEFAULT '',
     from_version TEXT NOT NULL DEFAULT '',
     to_version   TEXT NOT NULL DEFAULT '',
     at           INTEGER NOT NULL DEFAULT 0,
     received_at  TEXT NOT NULL
   )`,
  `CREATE INDEX IF NOT EXISTS idx_upd_reports_nonce ON update_reports(install_id, nonce)`,
  `CREATE TABLE IF NOT EXISTS install_diag (
     install_id TEXT PRIMARY KEY,
     until      INTEGER NOT NULL,
     set_at     INTEGER NOT NULL,
     note       TEXT NOT NULL DEFAULT ''
   )`,
];

/* Create what the fleet code needs, once per Worker isolate. A pasted Worker
 * whose operator forgot POST /admin/migrate must still work: the first request
 * after a deploy builds the tables itself. Reads only when nothing is missing. */
function ensureSchema(env) {
  if (!env.DB) return Promise.resolve();
  if (!_schemaReady) {
    _schemaReady = (async () => {
      // One round trip for all of it (a cold isolate is the costliest request we
      // serve, and the free plan allows 50 D1 queries per invocation).
      await env.DB.batch(FLEET_DDL.map((sql) => env.DB.prepare(sql)));
      const cols = await env.DB.prepare("PRAGMA table_info(events)").all();
      const have = new Set(((cols && cols.results) || []).map((c) => c.name));
      if (have.size && !have.has("meta")) {
        try { await env.DB.prepare("ALTER TABLE events ADD COLUMN meta TEXT").run(); }
        catch (e) { if (!String(e).includes("duplicate column")) throw e; }
      }
    })().catch((e) => { _schemaReady = null; throw e; });
  }
  return _schemaReady;
}

/* What every reply to an install carries back: the things we can ask of it.
 * One batched round trip, two cheap reads. */
async function commandsFor(env, installId) {
  const out = { ui_epoch: "", telemetry: "full", diag: null, terms_version: "",
                diag_mode: null };
  try {
    const [cfg, dg, dm] = await env.DB.batch([
      env.DB.prepare(
        "SELECT key, value FROM config WHERE key IN ('ui_epoch', 'telemetry_level', 'terms_version')"),
      env.DB.prepare(
        "SELECT token FROM diag WHERE install_id = ?1 AND received_at IS NULL AND token IS NOT NULL"
      ).bind(installId),
      env.DB.prepare("SELECT until FROM install_diag WHERE install_id = ?1 AND until > ?2")
        .bind(installId, Math.floor(Date.now() / 1000)),
    ]);
    for (const r of ((cfg && cfg.results) || [])) {
      if (r.key === "ui_epoch") out.ui_epoch = String(r.value || "");
      if (r.key === "terms_version") out.terms_version = String(r.value || "");
      if (r.key === "telemetry_level" && ["full", "lean", "off"].includes(r.value))
        out.telemetry = r.value;
    }
    const d = dg && dg.results && dg.results[0];
    if (d && d.token) out.diag = String(d.token);
    // ONE install in diagnostic mode: fuller reporting for a limited time, set
    // by the supplier for a firm that is having trouble. It overrides a
    // fleet-wide "lean" or "off" for that install only, and lapses by itself.
    const m = dm && dm.results && dm.results[0];
    if (m && m.until) {
      out.diag_mode = { until: Number(m.until) };
      out.telemetry = "full";
    }
  } catch (e) { /* asking for nothing is always safe */ }
  return out;
}

async function storeHealth(env, installId, health, now) {
  if (!health || typeof health !== "object" || Array.isArray(health)) return;
  let data = JSON.stringify(health);
  if (data.length > HEALTH_MAX) {
    data = JSON.stringify({ truncated: true, ui_build: health.ui_build,
                            integrity: health.integrity, v: health.v });
  }
  const hash = await sha256(data);
  const prev = await env.DB.prepare(
    "SELECT hash, updated_at FROM install_health WHERE install_id = ?1"
  ).bind(installId).first();
  if (prev && prev.hash === hash &&
      Date.parse(now) - Date.parse(prev.updated_at) < 6 * 3600 * 1000) return;
  await env.DB.prepare(
    `INSERT INTO install_health (install_id, updated_at, hash, ui_build,
                                 integrity, integrity_bad, data)
     VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)
     ON CONFLICT(install_id) DO UPDATE SET
       updated_at = excluded.updated_at, hash = excluded.hash,
       ui_build = excluded.ui_build, integrity = excluded.integrity,
       integrity_bad = excluded.integrity_bad, data = excluded.data`
  ).bind(installId, now, hash, str(health.ui_build, 40) || "",
         str(health.integrity, 12) || "", num(health.integrity_bad), data).run();
}

function opsRows(env, installId, ops, level, now) {
  const stmts = [];
  if (level === "off" || !Array.isArray(ops)) return stmts;
  for (const o of ops.slice(0, 60)) {
    if (!o || !OPS_KINDS.has(o.kind)) continue;
    if (level === "lean" && !LEAN_OPS.has(o.kind)) continue;
    const ts = typeof o.ts === "number" ? new Date(o.ts * 1000).toISOString() : now;
    let detail = null;
    if (o.detail && typeof o.detail === "object") {
      detail = JSON.stringify(o.detail).slice(0, 500);
    }
    stmts.push(env.DB.prepare(
      `INSERT INTO ops_events (install_id, ts, day, kind, team_id, user_id, role, ok, detail)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)`
    ).bind(installId, ts, ts.slice(0, 10), str(o.kind, 40), str(o.team_id, 64),
           str(o.user_id, 64), str(o.role, 20), o.ok === false ? 0 : 1, detail));
  }
  return stmts;
}

function errorRows(env, installId, errors, level, now) {
  const stmts = [];
  if (level === "off" || !Array.isArray(errors)) return stmts;
  for (const e of errors.slice(0, 30)) {
    if (!e || !e.fp) continue;
    const kind = ERROR_KINDS.has(e.kind) ? e.kind : "other";
    stmts.push(env.DB.prepare(
      `INSERT INTO errors (fp, install_id, kind, where_at, cls, message,
                           app_version, ui_build, first_seen, last_seen, count)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?9, ?10)
       ON CONFLICT(fp, install_id) DO UPDATE SET
         last_seen = excluded.last_seen, count = errors.count + excluded.count,
         message = excluded.message, app_version = excluded.app_version,
         ui_build = excluded.ui_build,
         status = CASE WHEN errors.status = 'resolved' THEN 'open' ELSE errors.status END`
    ).bind(str(e.fp, 40), installId, kind, str(e.where, 120) || "",
           str(e.cls, 80) || "", str(e.message, 200) || "",
           str(e.v, 32) || "", str(e.ui, 40) || "", now,
           Math.max(1, Math.min(100000, num(e.n) || 1))));
  }
  return stmts;
}

/* One bounded purge a day, claimed first so two hellos cannot both run it. */
async function maybePurge(env, now) {
  const today = now.slice(0, 10);
  const row = await env.DB.prepare(
    "SELECT value FROM config WHERE key = 'last_purge'").first();
  if (row && row.value === today) return;
  await env.DB.prepare(
    `INSERT INTO config (key, value, updated_at) VALUES ('last_purge', ?1, ?2)
     ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at`
  ).bind(today, now).run();
  const ago = (d) => new Date(Date.parse(now) - d * 86400000).toISOString();
  await env.DB.batch([
    env.DB.prepare(
      "DELETE FROM ops_events WHERE id IN (SELECT id FROM ops_events WHERE day < ?1 LIMIT 3000)"
    ).bind(ago(RETENTION_DAYS.ops).slice(0, 10)),
    env.DB.prepare(
      "DELETE FROM errors WHERE last_seen < ?1 AND (status != 'open' OR last_seen < ?2)"
    ).bind(ago(RETENTION_DAYS.ops), ago(RETENTION_DAYS.errors)),
    env.DB.prepare(
      "DELETE FROM audit WHERE id IN (SELECT id FROM audit WHERE ts < ?1 LIMIT 1000)"
    ).bind(ago(RETENTION_DAYS.audit)),
    env.DB.prepare(
      "DELETE FROM events WHERE id IN (SELECT id FROM events WHERE day < ?1 LIMIT 3000)"
    ).bind(ago(RETENTION_DAYS.events).slice(0, 10)),
    env.DB.prepare("DELETE FROM diag WHERE requested_at < ?1")
      .bind(ago(RETENTION_DAYS.diag)),
    env.DB.prepare("DELETE FROM reset_requests WHERE created_at < ?1")
      .bind(ago(RETENTION_DAYS.resets)),
    env.DB.prepare("DELETE FROM update_reports WHERE received_at < ?1")
      .bind(ago(RETENTION_DAYS.updates)),
    env.DB.prepare("DELETE FROM update_orders WHERE expires_at < ?1")
      .bind(Math.floor(Date.parse(now) / 1000) - RETENTION_DAYS.updates * 86400),
    env.DB.prepare("DELETE FROM install_diag WHERE until < ?1")
      .bind(Math.floor(Date.parse(now) / 1000)),
  ]);
}

/* ---- the change log: every admin action, written by the wrapper ---- */

function redactBody(text) {
  let obj;
  try { obj = JSON.parse(text); } catch (e) { return ""; }
  if (!obj || typeof obj !== "object") return "";
  const walk = (v, depth) => {
    if (depth > 4 || v === null || typeof v !== "object") return v;
    if (Array.isArray(v)) return v.slice(0, 20).map((x) => walk(x, depth + 1));
    const o = {};
    for (const k of Object.keys(v).slice(0, 40)) {
      o[k] = /key|secret|token|password|authorization/i.test(k)
        ? "***" : walk(v[k], depth + 1);
    }
    return o;
  };
  return JSON.stringify(walk(obj, 0)).slice(0, 500);
}

async function writeAudit(env, request, path, bodyText) {
  let body = {};
  try { body = JSON.parse(bodyText) || {}; } catch (e) { /* not JSON */ }
  const target = String(body.firm || body.licence_hash || body.fingerprint ||
                        body.install_id || body.app_version || body.fp || "").slice(0, 120);
  await env.DB.prepare(
    "INSERT INTO audit (ts, actor, action, target, detail) VALUES (?1, ?2, ?3, ?4, ?5)"
  ).bind(new Date().toISOString(),
         String(request.headers.get("x-actor") || "admin").slice(0, 40),
         (request.method + " " + path.replace(/^\/admin\//, "")).slice(0, 80),
         target, redactBody(bodyText)).run();
}

/* ---- alerts: what needs a person's attention, computed from the rows ---- */

function buildAlerts(m, h, agg, latest, nowMs) {
  const A = [];
  const add = (level, code, text) => A.push({ level, code, text });
  const seen = Date.parse(m.last_seen || "");
  if (m.status && m.status !== "active")
    add("warn", "machine_" + m.status, "This machine is " + m.status + ".");
  if (!isNaN(seen) && nowMs - seen > 2 * 86400000)
    add("warn", "quiet", "No contact for over two days.");
  if (latest && m.app_version && m.app_version !== latest)
    add("info", "old_version", "Runs " + m.app_version + "; latest is " + latest + ".");
  if (h) {
    if (h.integrity === "bad")
      add("error", "integrity", (h.integrity_bad || "Some") +
          " installed file(s) differ from the shipped build" +
          (h.integrity_files && h.integrity_files.length
            ? ": " + h.integrity_files.slice(0, 3).join(", ") : "") + ".");
    if (h.ui_build && m.app_version && h.v && !String(h.ui_build).startsWith(h.v))
      add("error", "ui_build", "The screen files on disk (" + h.ui_build +
          ") do not match the app version " + h.v + ".");
    const us = h.ui_seen || {};
    if (us.legacy > 0 || us.other > 0)
      add("error", "ui_stale", "Browsers are running an older screen than the server (" +
          (us.legacy || 0) + " legacy and " + (us.other || 0) +
          " other-build recently).");
    if (h.key && h.key !== "ok") add("error", "key", "Model key: " + h.key + ".");
    if (h.kit && h.kit.ok === false) add("error", "kit", "The knowledge kits cannot be fetched.");
    if (h.lease && h.lease !== "active") add("error", "lease", "Licence lease: " + h.lease + ".");
    if (Math.abs(h.clock_skew_s || 0) > 300)
      add("warn", "clock", "PC clock is " + Math.round((h.clock_skew_s || 0) / 60) + " min off.");
    const o = h.office || {};
    if (o.word === false || o.excel === false || o.powerpoint === false)
      add("warn", "office", "Office cannot be driven for: " +
          ["word", "excel", "powerpoint"].filter((k) => o[k] === false).join(", ") + ".");
    if (h.disk_free_gb !== undefined && h.disk_free_gb < 5)
      add("warn", "disk", "Only " + h.disk_free_gb + " GB free on the data drive.");
    if (h.tls_inspected) add("info", "tls", "HTTPS appears to be inspected by a proxy.");
    // "Running, but an older build": the evidence the app collects about itself.
    const inst = h.install || {};
    if (inst.stale === true)
      add("error", "stale_process", "The files on disk are newer than the running program: the OLD version is " +
          "still running. Send a Repair, or restart the app.");
    if (Array.isArray(inst.others) && inst.others.length)
      add("info", "other_installs", "Other ParaIQ folder(s) on this PC: " + inst.others.slice(0, 3).join(", ") +
          ". The shortcut may be starting one of those.");
    const up = h.updater;
    if (up && ["rolled_back", "failed_dirty", "refused", "needs_full_installer"].includes(up.last_outcome))
      add("warn", "updater_" + up.last_outcome, "The last update or repair here ended '" + up.last_outcome + "'.");
    if (up && up.state === "crashed") add("warn", "updater_crashed", "The update service crashed on its last run.");
    const ver = String(h.v || "").split(".").map(Number);
    const atLeast = ver.length === 3 && (ver[0] > 0 || ver[1] > 7 || (ver[1] === 7 && ver[2] >= 15));
    if (!up && atLeast && m.app_version === h.v)
      add("warn", "no_updater", "This PC runs 0.7.15 or later but its update service has never reported: the " +
          "scheduled task may be missing or blocked.");
    if (h.capped && (h.capped.ops || h.capped.errors))
      add("warn", "capped", "This PC hit its daily send limit today (" + (h.capped.ops || 0) + " operations, " +
          (h.capped.errors || 0) + " error groups dropped). Something may be looping.");
  }
  if (agg.errors_open > 0)
    add(agg.errors_open_24h > 0 ? "warn" : "info", "errors",
        agg.errors_open + " open error group(s); " + agg.errors_open_24h + " seen in 24 h.");
  if (agg.cutoff_7d > 0)
    add("warn", "cutoff", agg.cutoff_7d + " run(s) in 7 days stopped at the output limit.");
  if (agg.failed_24h > 0)
    add("warn", "failed_runs", agg.failed_24h + " failed run(s) in 24 h.");
  if (agg.login_failed_24h >= 5)
    add("warn", "logins", agg.login_failed_24h + " failed sign-ins in 24 h.");
  if (agg.reset_pending > 0)
    add("error", "reset", "The firm owner is asking for a password reset. Open Resets.");
  return A;
}

/* ---- the admin side: all D1, no KV, few queries ---- */

async function fleetAdmin(request, env, path) {
  const known = ["/admin/fleet", "/admin/errors", "/admin/errors/status",
                 "/admin/logins", "/admin/audit", "/admin/diag-request",
                 "/admin/diag", "/admin/ui-refresh", "/admin/telemetry-level",
                 "/admin/budget", "/admin/resets", "/admin/resets/decide",
                 "/admin/terms"];
  if (!known.includes(path)) return null;
  if (!env.DB) return json({ error: "control plane not configured" }, 503);
  await ensureSchema(env);
  const q = new URL(request.url).searchParams;
  const now = new Date();
  const nowIso = now.toISOString();
  const day = (d) => new Date(now.getTime() - d * 86400000).toISOString().slice(0, 10);
  const ago = (d) => new Date(now.getTime() - d * 86400000).toISOString();
  const limit = (def, max) => Math.min(max, Math.max(1, Number(q.get("limit") || def)));

  if (path === "/admin/fleet" && request.method === "GET") {
    const [mach, health, logins, errs, runs, cut, rel, pend] = await env.DB.batch([
      env.DB.prepare(
        `SELECT m.fingerprint, m.licence_hash, m.install_id, m.hostname, m.os,
                m.app_version, m.status, m.reason, m.first_seen, m.last_seen,
                COALESCE(l.firm, m.firm, '') AS firm, COALESCE(l.status, '') AS licence_status
           FROM machines m LEFT JOIN licences l ON l.licence_hash = m.licence_hash
          ORDER BY m.last_seen DESC LIMIT 500`),
      env.DB.prepare("SELECT install_id, updated_at, data FROM install_health"),
      env.DB.prepare(
        `SELECT install_id,
                MAX(CASE WHEN kind = 'session.login' THEN ts END) AS last_login,
                SUM(CASE WHEN kind = 'session.login' AND ts > ?1 THEN 1 ELSE 0 END) AS logins_24h,
                SUM(CASE WHEN kind = 'session.login_failed' AND ts > ?1 THEN 1 ELSE 0 END) AS login_failed_24h
           FROM ops_events WHERE day >= ?2 GROUP BY install_id`
      ).bind(ago(1), day(8)),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS n,
                SUM(CASE WHEN last_seen > ?1 THEN 1 ELSE 0 END) AS n24
           FROM errors WHERE status = 'open' GROUP BY install_id`).bind(ago(1)),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS runs,
                SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS failed,
                CAST(AVG(CASE WHEN event IN ('extraction.run','review.run','soa.chat') THEN ms END) AS INTEGER) AS avg_ms
           FROM events WHERE day >= ?1 AND event != 'telemetry.test' GROUP BY install_id`
      ).bind(day(1)),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS n FROM events
          WHERE day >= ?1 AND meta LIKE '%"finish":"length"%' GROUP BY install_id`
      ).bind(day(7)),
      env.DB.prepare("SELECT app_version FROM release_channel WHERE id = 1"),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS n FROM reset_requests
          WHERE status = 'pending' AND expires_at > ?1 GROUP BY install_id`).bind(nowIso),
    ]);
    const by = (r) => { const m = {}; for (const x of (r.results || [])) m[x.install_id] = x; return m; };
    const H = by(health), L = by(logins), E = by(errs), R = by(runs), C = by(cut), P = by(pend);
    const latest = rel.results && rel.results[0] ? rel.results[0].app_version : null;
    const rows = (mach.results || []).map((m) => {
      let h = null;
      const hr = H[m.install_id];
      if (hr) { try { h = JSON.parse(hr.data); } catch (e) { h = null; } }
      const l = L[m.install_id] || {}, e = E[m.install_id] || {}, r = R[m.install_id] || {};
      const agg = {
        errors_open: e.n || 0, errors_open_24h: e.n24 || 0,
        cutoff_7d: (C[m.install_id] || {}).n || 0,
        failed_24h: r.failed || 0, login_failed_24h: l.login_failed_24h || 0,
        reset_pending: (P[m.install_id] || {}).n || 0,
      };
      return {
        ...m, health: h, health_at: hr ? hr.updated_at : null,
        last_login: l.last_login || null, logins_24h: l.logins_24h || 0,
        login_failed_24h: l.login_failed_24h || 0,
        errors_open: agg.errors_open, errors_open_24h: agg.errors_open_24h,
        runs_24h: r.runs || 0, failed_24h: agg.failed_24h, avg_run_ms: r.avg_ms || 0,
        reset_pending: agg.reset_pending,
        alerts: buildAlerts(m, h, agg, latest, now.getTime()),
      };
    });
    return json({ ok: true, latest_version: latest, rows });
  }

  if (path === "/admin/resets" && request.method === "GET") {
    const r = await env.DB.prepare(
      `SELECT r.id, r.install_id, r.hostname, r.code, r.status, r.created_at,
              r.expires_at, r.decided_at, r.decided_by, r.used_at,
              COALESCE(i.firm, '') AS firm
         FROM reset_requests r LEFT JOIN installs i ON i.install_id = r.install_id
        ORDER BY r.created_at DESC LIMIT ?1`).bind(limit(40, 200)).all();
    const rows = (r.results || []).map((x) => ({
      ...x,
      status: (x.status === "pending" || x.status === "approved") && x.expires_at < nowIso
        ? "expired" : x.status,
    }));
    return json({ ok: true, waiting: rows.filter((x) => x.status === "pending").length, rows });
  }

  if (path === "/admin/resets/decide" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const verdict = b.decision === "approve" ? "approved" : b.decision === "deny" ? "denied" : null;
    if (!b.id || !verdict) return json({ error: "id and decision (approve or deny) are required" }, 400);
    const by = String(request.headers.get("x-actor") || "admin").slice(0, 40);
    const res = await env.DB.prepare(
      `UPDATE reset_requests SET status = ?2, decided_at = ?3, decided_by = ?4
        WHERE id = ?1 AND status = 'pending' AND expires_at > ?3`
    ).bind(String(b.id).slice(0, 40), verdict, nowIso, by).run();
    const changed = res && res.meta ? res.meta.changes : 0;
    if (!changed) return json({ error: "that request is no longer waiting (expired, decided or unknown)" }, 409);
    return json({ ok: true, status: verdict });
  }

  if (path === "/admin/terms" && request.method === "GET") {
    const [cfg, acc] = await env.DB.batch([
      env.DB.prepare(
        "SELECT key, value, updated_at FROM config WHERE key IN ('terms_version', 'terms_title', 'terms_text', 'terms_by')"),
      env.DB.prepare(
        `SELECT json_extract(detail, '$.v') AS v, COUNT(*) AS accepted, COUNT(DISTINCT user_id) AS people
           FROM ops_events WHERE kind = 'terms.accepted' GROUP BY v ORDER BY MAX(ts) DESC LIMIT 20`),
    ]);
    const t = {}; let at = null;
    for (const x of (cfg.results || [])) { t[x.key] = x.value; if (x.key === "terms_text") at = x.updated_at; }
    return json({ ok: true, version: t.terms_version || "", title: t.terms_title || "",
                  text: t.terms_text || "", updated_at: at, updated_by: t.terms_by || "",
                  accepted: acc.results || [] });
  }

  if (path === "/admin/terms" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const text = String(b.text || "").replace(/\r\n/g, "\n").trim();
    const title = String(b.title || "Terms of use").trim().slice(0, 120);
    if (text.length < 200) return json({ error: "the terms are too short to be a real text (200 characters minimum)" }, 400);
    if (text.length > 60000) return json({ error: "the terms are too long (60,000 characters maximum)" }, 400);
    const cur = await env.DB.prepare("SELECT value FROM config WHERE key = 'terms_version'").first();
    const prev = cur ? String(cur.value || "") : "";
    // A new version makes every user accept again. Leaving "bump" off saves a
    // typo fix without asking a whole office to click through it twice.
    const bump = b.bump !== false || !prev;
    const version = bump ? String((parseInt(prev, 10) || 0) + 1) : prev;
    const by = String(request.headers.get("x-actor") || "admin").slice(0, 40);
    const put = (k, v) => env.DB.prepare(
      `INSERT INTO config (key, value, updated_at) VALUES (?1, ?2, ?3)
       ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at`
    ).bind(k, v, nowIso);
    await env.DB.batch([put("terms_text", text), put("terms_title", title),
                        put("terms_by", by), put("terms_version", version)]);
    return json({ ok: true, version, bumped: bump });
  }

  if (path === "/admin/errors" && request.method === "GET") {
    const status = q.get("status") || "open";
    const r = await env.DB.prepare(
      `SELECT fp, MAX(kind) AS kind, MAX(where_at) AS where_at, MAX(cls) AS cls,
              MAX(message) AS message, MIN(first_seen) AS first_seen,
              MAX(last_seen) AS last_seen, SUM(count) AS total,
              COUNT(DISTINCT install_id) AS installs, MAX(app_version) AS app_version,
              MAX(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS is_open,
              MAX(CASE WHEN status = 'ignored' THEN 1 ELSE 0 END) AS is_ignored
         FROM errors GROUP BY fp
       HAVING (?1 = 'all') OR (?1 = 'open' AND is_open = 1)
           OR (?1 = 'resolved' AND is_open = 0 AND is_ignored = 0)
           OR (?1 = 'ignored' AND is_ignored = 1)
        ORDER BY last_seen DESC LIMIT ?2`
    ).bind(status, limit(200, 500)).all();
    let per = [];
    if (q.get("fp")) {
      const p = await env.DB.prepare(
        `SELECT e.install_id, e.count, e.last_seen, e.app_version, e.ui_build, e.status,
                COALESCE(MAX(i.firm), '') AS firm
           FROM errors e LEFT JOIN installs i ON i.install_id = e.install_id
          WHERE e.fp = ?1 GROUP BY e.install_id ORDER BY e.last_seen DESC LIMIT 100`
      ).bind(q.get("fp")).all();
      per = p.results || [];
    }
    return json({ ok: true, rows: r.results || [], per_install: per });
  }

  if (path === "/admin/errors/status" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const st = ["open", "resolved", "ignored"].includes(b.status) ? b.status : null;
    if (!b.fp || !st) return json({ error: "fp and a valid status are required" }, 400);
    await env.DB.prepare("UPDATE errors SET status = ?1 WHERE fp = ?2")
      .bind(st, String(b.fp).slice(0, 40)).run();
    return json({ ok: true });
  }

  if (path === "/admin/logins" && request.method === "GET") {
    const since = day(Math.min(90, Math.max(1, Number(q.get("days") || 14))));
    const r = await env.DB.prepare(
      `SELECT o.id, o.ts, o.kind, o.install_id, o.team_id, o.user_id, o.role, o.ok, o.detail,
              COALESCE(MAX(m.name), '') AS user_name, COALESCE(MAX(i.firm), '') AS firm
         FROM ops_events o
         LEFT JOIN roster_members m ON m.user_id = o.user_id AND m.install_id = o.install_id
         LEFT JOIN installs i ON i.install_id = o.install_id
        WHERE o.day >= ?1 AND o.kind LIKE 'session.%'
          AND (?2 = '' OR o.install_id = ?2)
        GROUP BY o.id ORDER BY o.ts DESC LIMIT ?3`
    ).bind(since, String(q.get("install_id") || ""), limit(300, 1000)).all();
    return json({ ok: true, rows: r.results || [] });
  }

  if (path === "/admin/audit" && request.method === "GET") {
    const r = await env.DB.prepare(
      "SELECT id, ts, actor, action, target, detail FROM audit ORDER BY id DESC LIMIT ?1"
    ).bind(limit(200, 1000)).all();
    return json({ ok: true, rows: r.results || [] });
  }

  if (path === "/admin/diag-request" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const id = String(b.install_id || "").slice(0, 64);
    if (!id) return json({ error: "install_id is required" }, 400);
    const token = b64url(crypto.getRandomValues(new Uint8Array(12)));
    await env.DB.prepare(
      `INSERT INTO diag (install_id, requested_at, token, received_at, bundle)
       VALUES (?1, ?2, ?3, NULL, NULL)
       ON CONFLICT(install_id) DO UPDATE SET requested_at = excluded.requested_at,
         token = excluded.token, received_at = NULL, bundle = NULL`
    ).bind(id, nowIso, token).run();
    return json({ ok: true, install_id: id,
                  note: "The install picks this up on its next contact, usually within a minute while it is in use, otherwise within the hour." });
  }

  if (path === "/admin/diag" && request.method === "GET") {
    const id = String(q.get("install_id") || "");
    const r = await env.DB.prepare(
      "SELECT install_id, requested_at, token, received_at, bundle FROM diag WHERE install_id = ?1"
    ).bind(id).first();
    if (!r) return json({ ok: true, requested: false });
    let bundle = null;
    if (r.bundle) { try { bundle = JSON.parse(r.bundle); } catch (e) { bundle = { raw: r.bundle }; } }
    return json({ ok: true, requested: true, requested_at: r.requested_at,
                  received_at: r.received_at, waiting: !r.received_at, bundle });
  }

  if (path === "/admin/ui-refresh" && request.method === "POST") {
    await env.DB.prepare(
      `INSERT INTO config (key, value, updated_at) VALUES ('ui_epoch', ?1, ?1)
       ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at`
    ).bind(nowIso).run();
    return json({ ok: true, ui_epoch: nowIso });
  }

  if (path === "/admin/telemetry-level") {
    if (request.method === "POST") {
      const b = await request.json().catch(() => ({}));
      if (!["full", "lean", "off"].includes(b.level))
        return json({ error: "level must be full, lean or off" }, 400);
      await env.DB.prepare(
        `INSERT INTO config (key, value, updated_at) VALUES ('telemetry_level', ?1, ?2)
         ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at`
      ).bind(b.level, nowIso).run();
      return json({ ok: true, level: b.level });
    }
    const r = await env.DB.prepare(
      "SELECT value FROM config WHERE key = 'telemetry_level'").first();
    return json({ ok: true, level: r && r.value ? r.value : "full" });
  }

  if (path === "/admin/budget" && request.method === "GET") {
    const today = nowIso.slice(0, 10);
    const [ev, ops, er, ins, hl, au] = await env.DB.batch([
      env.DB.prepare("SELECT COUNT(*) AS n FROM events WHERE day = ?1").bind(today),
      env.DB.prepare("SELECT COUNT(*) AS n FROM ops_events WHERE day = ?1").bind(today),
      env.DB.prepare("SELECT COUNT(*) AS n FROM errors WHERE last_seen >= ?1").bind(today),
      env.DB.prepare("SELECT COUNT(*) AS n FROM machines WHERE status = 'active' AND last_seen >= ?1").bind(ago(2)),
      env.DB.prepare("SELECT COUNT(*) AS n FROM install_health WHERE updated_at >= ?1").bind(today),
      env.DB.prepare("SELECT COUNT(*) AS n FROM audit WHERE ts >= ?1").bind(today),
    ]);
    const n = (r) => (r.results && r.results[0] ? r.results[0].n : 0);
    const installs = n(ins);
    // Rows written, as D1 counts them: the row plus one per index. events has
    // three indexes, ops_events one, errors one (plus the key), audit one.
    const writes = n(ev) * 4 + n(ops) * 2 + n(er) * 3 + n(au) * 2 + n(hl) * 2 + installs * 24 * 4;
    return json({
      ok: true, day: today, active_installs: installs,
      today: { events: n(ev), ops_events: n(ops), errors_touched: n(er),
               health_rows: n(hl), audit_rows: n(au) },
      estimate: {
        d1_rows_written: writes, d1_rows_written_limit: 100000,
        d1_percent: Math.round((writes / 1000) * 10) / 10,
        // ~170 Worker requests and ~390 KV reads per active install per day is
        // the working estimate (hello hourly, lease twice, event batches while
        // in use, kit revalidations). The authoritative figures are in the
        // Cloudflare dashboard; these are for headroom planning only.
        workers_requests: installs * 170, workers_requests_limit: 100000,
        kv_reads: installs * 390, kv_reads_limit: 100000,
      },
      note: "Estimates. The authoritative numbers are in the Cloudflare dashboard (Workers & Pages, then Metrics, and the D1 database's Metrics).",
    });
  }

  return null;
}

const ADMIN_PAGE = `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kit service &mdash; status</title><style>
*{box-sizing:border-box}
body{font:15px/1.6 system-ui,-apple-system,sans-serif;max-width:880px;margin:0 auto;
padding:32px 20px;color:#1c1c1a;background:#faf9f6}
h1{font-size:22px;font-weight:500;margin:0 0 4px}
h2{font-size:15px;font-weight:600;margin:28px 0 8px}
h3{font-size:13px;font-weight:600;margin:14px 0 4px;color:#6b6a65}
.sub{color:#6b6a65;margin:0 0 18px}
.card{background:#fff;border:1px solid #e3e1d9;border-radius:10px;padding:14px 16px;
margin:10px 0}
.mrow{padding:8px 0;border-bottom:1px solid #f2f0ea;display:flex;gap:10px;
align-items:baseline;flex-wrap:wrap}
.mrow:last-child{border-bottom:0}
.tcard{border:1px solid #e8e5dd;border-radius:8px;padding:6px 10px;margin:8px 0}
.tcard .mrow{border-bottom:0;padding:4px 0}
.prow{padding:4px 0 4px 16px;display:flex;gap:8px;align-items:baseline;
flex-wrap:wrap;font-size:13px;border-top:1px solid #f5f3ee}
.muted{color:#6b6a65;font-size:13px}
.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.sp{flex:1}
.pill{font-size:11px;padding:2px 8px;border-radius:99px;border:1px solid}
.ok{background:#e1f5ee;color:#0f6e56;border-color:#9fe1cb}
.warn{background:#fdf3e2;color:#8a5b12;border-color:#f0d9ab}
.bad{background:#fbeaea;color:#a32d2d;border-color:#f0cbcb}
.dim{background:#f3f2ee;color:#5c5a53;border-color:#e1ded4}
.banner{background:#eef2fb;border:1px solid #cfd9ef;color:#2f4a80;border-radius:10px;
padding:12px 14px;margin:0 0 18px;font-size:14px}
#err{color:#a32d2d;font-size:13px;margin:10px 0}
button{padding:6px 12px;border:1px solid #d9d7cf;border-radius:7px;background:#fff;
font:inherit;font-size:13px;cursor:pointer}
input{padding:8px 10px;border:1px solid #d9d7cf;border-radius:8px;font:inherit;
font-size:13px;width:100%;max-width:340px}
</style></head><body>
<h1>Kit service</h1>
<p class="sub">Status only. What is published, who is licensed, and what is running.</p>

<div class="banner">
  <strong>This page cannot change anything.</strong> Issuing licences, pausing,
  revoking, approving machines, models and releases are all in the ParaIQ Admin
  app. Issuing here used to show a licence key once and save it nowhere &mdash;
  the admin app records it against the firm before showing it to you.
</div>

<div id="err"></div>
<div id="gate" class="card">
  <h3>Admin secret</h3>
  <input id="sec" type="password" placeholder="ADMIN_SECRET" autofocus>
  <div style="margin-top:8px"><button id="go">View</button></div>
</div>

<div id="body" style="display:none">
  <h2>Kits</h2><div id="kits"></div>
  <h2>Firms <span class="muted">(last 30 days)</span></h2><div id="firms"></div>
  <h2>Models</h2><div id="models"></div>
  <h2>Release</h2><div id="rel" class="card"></div>
</div>

<script>
var SECRET="";
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){
  return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
function num(n){return (Number(n)||0).toLocaleString()}
function api(path){
  return fetch(path,{headers:{"X-Admin-Secret":SECRET}}).then(function(r){
    return r.text().then(function(t){
      var d=null; try{d=JSON.parse(t)}catch(e){d=t}
      if(!r.ok) throw new Error((d&&d.error)||t||r.status);
      return d })})
}

function showKits(d){
  var h="";
  Object.keys(d.kits||{}).forEach(function(n){
    var m=d.kits[n];
    h+='<div class="card"><div class="mrow"><b>'+esc(n)+'</b><span class="sp"></span>'
      +(m&&m.published===false
        ? '<span class="pill warn">not published</span>'
        : '<span class="pill ok">published</span><span class="muted">'
          +num(m.bytes)+' bytes &middot; '+esc((m.published_at||"").slice(0,10))
          +'</span>')
      +'</div></div>';
  });
  document.getElementById("kits").innerHTML=h||'<div class="card muted">No kits published.</div>';
}

function showFirms(d){
  var fs=d.firms||[];
  if(!fs.length){document.getElementById("firms").innerHTML=
    '<div class="card muted">No licences issued yet.</div>';return}
  var h="";
  fs.forEach(function(f){
    var cls=f.status==="active"?"ok":f.status==="paused"?"warn":"bad";
    h+='<div class="card"><div class="mrow"><b>'+esc(f.firm)+'</b>'
      +'<span class="pill '+cls+'">'+esc(f.status)+'</span>'
      +'<span class="muted">'+num(f.active_machines)+' of '+num(f.seats)
      +' seat(s) used</span>'
      +(f.pending_machines?'<span class="pill warn">'+f.pending_machines
        +' waiting approval</span>':'')
      +'<span class="sp"></span>'
      +'<span class="muted mono">'+esc(f.hash_short)+'</span></div>';
    (f.machines||[]).forEach(function(m){
      var mc=m.status==="active"?"ok":m.status==="pending"?"warn":"bad";
      h+='<div class="mrow"><span class="pill '+mc+'">'+esc(m.status)+'</span>'
        +'<b>'+esc(m.hostname||"(unnamed)")+'</b><span class="muted">'
        +esc(m.os||"")+(m.app_version?' &middot; v'+esc(m.app_version)
          :' &middot; version unknown')+'</span>'
        +'<span class="sp"></span><span class="muted">seen '
        +esc((m.last_seen||"").slice(0,16).replace("T"," "))+'</span></div>';
    });
    h+='<div id="d-'+esc(f.hash_short)+'"></div>'
      +'<div class="mrow"><button data-drill="'+esc(f.licence_hash)+'" '
      +'data-short="'+esc(f.hash_short)+'">Teams &amp; usage</button></div></div>';
  });
  document.getElementById("firms").innerHTML=h;
}

/* Teams with their people nested inside, and each team's tasks beneath that.
   The same shape the firm sees in their own app, so a support call is not spent
   translating between two layouts of the same facts. */
function drill(hash,short){
  var box=document.getElementById("d-"+short);
  if(box.innerHTML){box.innerHTML="";return}
  box.innerHTML='<div class="muted">Loading&hellip;</div>';
  api("/admin/firm?days=30&licence_hash="+encodeURIComponent(hash)).then(function(r){
    var members=r.members||[], matrix=r.matrix||[], h="";
    var t=r.totals||{};
    h+='<div class="mrow"><b>Firm total</b><span class="muted">'
      +num(t.runs)+' runs &middot; '+num((t.tokens_in||0)+(t.tokens_out||0))
      +' tokens &middot; '+num(t.people)+' people</span></div>';
    (r.teams||[]).forEach(function(x){
      var name=x.name||x.team_id||"(no team)";
      h+='<div class="tcard"><div class="mrow"><b>'+esc(name)+'</b>'
        +'<span class="sp"></span><span class="muted">'+num(x.people)
        +' people &middot; '+num((x.tokens_in||0)+(x.tokens_out||0))
        +' tokens</span></div>';
      members.filter(function(m){return (m.team_name||"")===name}).forEach(function(m){
        h+='<div class="prow"><b>'+esc(m.name||m.user_id)+'</b><span class="muted">'
          +(m.role?esc(String(m.role).replace("_"," "))+' &middot; ':"")
          +num((m.tokens_in||0)+(m.tokens_out||0))+' tokens</span></div>';
      });
      matrix.filter(function(z){return (z.name||"")===name}).forEach(function(z){
        h+='<div class="prow"><span class="muted">'+esc(z.event)+'</span>'
          +'<span class="sp"></span><span class="muted">'+num(z.runs)+' runs &middot; '
          +num((z.tokens_in||0)+(z.tokens_out||0))+' tokens</span></div>';
      });
      h+='</div>';
    });
    box.innerHTML=h||'<div class="muted">No usage reported yet.</div>';
  }).catch(function(e){box.innerHTML='<div class="muted">'+esc(e.message)+'</div>'})
}

/* SHOWN, NOT EDITABLE. Removing the buttons from this page was right; removing
   the readout with them was not. "What is assigned right now" is the first
   thing anyone checks when a firm reports the wrong model being used, and
   sending them to another app to answer it defeats the point of a status
   page. */
function showModels(m){
  var order=["extraction","review","soa","chat"];
  var names={extraction:"Extraction",review:"Initial review",
             soa:"SoA drafting",chat:"Chat"};
  var h="",any=false;
  order.forEach(function(k){
    var v=(m||{})[k];
    if(v&&v.model)any=true;
    h+='<div class="mrow"><b>'+esc(names[k])+'</b><span class="sp"></span>'
      +(v&&v.model
        ? '<span class="mono">'+esc(v.model)+'</span>'
          +'<span class="pill dim">'+esc(v.effort||"auto")+'</span>'
        : '<span class="pill warn">not set</span>')+'</div>';
  });
  document.getElementById("models").innerHTML='<div class="card">'+h
    +(any?'':'<div class="muted" style="margin-top:8px">Set these in the '
      +'ParaIQ Admin app before issuing licences.</div>')+'</div>';
}

function load(){
  Promise.all([api("/admin/status"),api("/admin/firms?days=30"),
               api("/admin/models")])
  .then(function(res){
    document.getElementById("gate").style.display="none";
    document.getElementById("body").style.display="";
    document.getElementById("err").textContent="";
    showKits(res[0]); showFirms(res[1]);
    showModels((res[2]||{}).models);
    var rel=(res[2]||{}).release;
    document.getElementById("rel").innerHTML= rel && rel.app_version
      ? '<div class="mrow"><b>v'+esc(rel.app_version)+'</b><span class="muted">'
        +esc(rel.notes||"")+'</span></div>'
      : '<span class="muted">No release version set. Set it in the ParaIQ '
        +'Admin app.</span>';
  })
  .catch(function(e){document.getElementById("err").textContent=e.message})
}

document.getElementById("go").onclick=function(){
  SECRET=document.getElementById("sec").value.trim();
  if(!SECRET){document.getElementById("err").textContent="Enter the admin secret.";return}
  load();
};
document.getElementById("sec").addEventListener("keydown",function(e){
  if(e.key==="Enter")document.getElementById("go").click()});

document.addEventListener("click",function(ev){
  var b=ev.target.closest?ev.target.closest("button"):null;
  if(!b)return;
  var d=b.getAttribute("data-drill");
  if(d)drill(d,b.getAttribute("data-short"));
});
</script></body></html>`;

/* ------------------------------------------------------------------ *
 * Signed updates, repairs and removals - the Worker only RELAYS
 *
 * The supplier signs every release and every order on their own PC; the
 * private key never comes here. This Worker stores what it is given and hands
 * it to the install it is meant for. It does not (and could not) decide that an
 * order is genuine: each install checks the signature against the public key
 * built into the program. A hacked Worker can therefore delay or withhold an
 * update, but it cannot make a client PC install or delete anything.
 *
 * Cost, on the free plan: an install checks every few hours (one D1 write, two
 * reads, no KV); a package download is one KV read and happens only while an
 * order for that install is open. Uploading a release is a few KV writes, done
 * by a person, a handful of times a year.
 * ------------------------------------------------------------------ */

const UPDATE_TERMINAL = new Set(["ok", "ok_not_started", "rolled_back", "failed_dirty",
                                 "refused", "needs_full_installer", "removing"]);
const UPDATE_OUTCOMES = new Set([...UPDATE_TERMINAL, "failed", "deferred"]);
const MAX_PACKAGE_BYTES = 24 * 1024 * 1024;       // a KV value may be 25 MiB
const MAX_RELEASE_JSON = 900 * 1024;              // a D1 row may be 2 MB
const MAX_ORDER_DAYS = 30;
const VERSION_RE = /^\d{1,3}\.\d{1,3}\.\d{1,3}$/;
const NONCE_RE = /^[0-9a-f]{16,64}$/;
const INSTALL_RE = /^[A-Za-z0-9_-]{3,64}$/;

function relZipKey(channel, version) { return "relzip:" + channel + ":" + version; }

/* /v1/update/check | package | report - called by the updater on a client PC.
 * `licence` has already been looked up. A paused or withdrawn licence is allowed
 * here for ONE reason: so that a removal order can still reach it. */
async function updateRoutes(request, env, path, licence, installId, body, now) {
  const active = licence.status === "active";
  const channel = channelOf(env);
  const nowS = Math.floor(Date.parse(now) / 1000);

  if (path === "/v1/update/check") {
    await env.DB.prepare(
      `INSERT INTO update_status (install_id, updated_at, updater_version, version,
                                  build_seq, app_running, idle, last_outcome)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)
       ON CONFLICT(install_id) DO UPDATE SET
         updated_at = excluded.updated_at, updater_version = excluded.updater_version,
         version = excluded.version, build_seq = excluded.build_seq,
         app_running = excluded.app_running, idle = excluded.idle,
         last_outcome = excluded.last_outcome`
    ).bind(installId, now, str(body.updater_version, 20) || "", str(body.version, 20) || "",
           num(body.build_seq), body.app_running ? 1 : 0,
           body.idle === true ? 1 : body.idle === false ? 0 : null,
           str(body.last_outcome, 30) || "").run();

    const q = await env.DB.prepare(
      `SELECT o.nonce, o.action, o.version, o.order_b64, o.sig
         FROM update_orders o
        WHERE o.channel = ?1 AND o.cancelled_at IS NULL AND o.expires_at > ?2
          AND (o.install_id = ?3 OR o.install_id = '*')
          AND NOT EXISTS (SELECT 1 FROM update_reports r
                           WHERE r.install_id = ?3 AND r.nonce = o.nonce AND r.terminal = 1)
        ORDER BY o.created_at LIMIT 10`
    ).bind(channel, nowS, installId).all();
    let orders = (q && q.results) || [];
    // A paused or withdrawn licence is told about removals and nothing else.
    if (!active) orders = orders.filter((o) => o.action === "remove");

    const releases = {};
    for (const o of orders) {
      if (o.action === "remove" || releases[o.version]) continue;
      const rel = await env.DB.prepare(
        `SELECT release_json, sig FROM releases
          WHERE channel = ?1 AND version = ?2 AND has_package = 1`
      ).bind(channel, o.version).first();
      if (rel) releases[o.version] = { release_json: rel.release_json, sig: rel.sig };
    }
    return json({ ok: true, channel: channel, now: nowS,
                  orders: orders.map((o) => ({ order_b64: o.order_b64, sig: o.sig })),
                  releases: releases });
  }

  if (path === "/v1/update/package") {
    if (!active) return json({ error: "licence not valid" }, 403);
    const version = String(body.version || "");
    if (!VERSION_RE.test(version)) return json({ error: "version looks wrong" }, 400);
    // Only while an order for THIS install (or every install) names this
    // version. A stolen licence key cannot be used to pull our packages.
    const open = await env.DB.prepare(
      `SELECT 1 AS yes FROM update_orders o
        WHERE o.channel = ?1 AND o.version = ?2 AND o.action IN ('update', 'repair')
          AND o.cancelled_at IS NULL AND o.expires_at > ?3
          AND (o.install_id = ?4 OR o.install_id = '*') LIMIT 1`
    ).bind(channel, version, nowS, installId).first();
    if (!open) return json({ error: "no open order for this release" }, 403);
    const bytes = await env.KITS.get(relZipKey(channel, version), "arrayBuffer");
    if (!bytes) return json({ error: "release package not found" }, 404);
    return new Response(bytes, { status: 200, headers: {
      "Content-Type": "application/zip", "Cache-Control": "no-store",
      "Content-Length": String(bytes.byteLength) } });
  }

  if (path === "/v1/update/report") {
    const outcome = String(body.outcome || "");
    if (!UPDATE_OUTCOMES.has(outcome)) return json({ error: "unknown outcome" }, 400);
    const nonce = String(body.nonce || "");
    if (nonce && !NONCE_RE.test(nonce)) return json({ error: "nonce looks wrong" }, 400);
    const at = typeof body.at === "number" ? Math.trunc(body.at) : nowS;
    await env.DB.prepare(
      `INSERT INTO update_reports (install_id, nonce, outcome, terminal, detail,
                                   from_version, to_version, at, received_at)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)`
    ).bind(installId, nonce, outcome, UPDATE_TERMINAL.has(outcome) ? 1 : 0,
           str(body.detail, 300) || "", str(body.from_version, 20) || "",
           str(body.to_version, 20) || "", at, now).run();
    // THE PANEL'S LIST SHOWS THE VERSION EACH PC LAST REPORTED, and a PC reports its version
    // when it CHECKS IN - which is hours before it updates. Without this, a successful update
    // sat beside the OLD version number (and a "behind" mark) until the PC's next check, so a
    // working update looked as though it had not worked. Only a success moves the version: a
    // rollback, a refusal or a deferral leaves the PC where it was. UPDATE, not INSERT: a PC
    // that has never checked in does not get a row from a report.
    const reached = str(body.to_version, 20) || "";
    if ((outcome === "ok" || outcome === "ok_not_started") && VERSION_RE.test(reached)) {
      await env.DB.prepare(
        `UPDATE update_status
            SET version = ?2, last_outcome = ?3,
                build_seq = COALESCE((SELECT build_seq FROM releases WHERE channel = ?4 AND version = ?2), build_seq)
          WHERE install_id = ?1`
      ).bind(installId, reached, outcome, channel).run();
    }
    return json({ ok: true });
  }
  return json({ error: "not found" }, 404);
}

/* ---- the admin side ---- */

async function updateAdmin(request, env, path) {
  const known = ["/admin/releases", "/admin/release-package", "/admin/orders",
                 "/admin/orders/cancel", "/admin/updates", "/admin/install-diag"];
  if (!known.includes(path)) return null;
  if (!env.DB) return json({ error: "control plane not configured" }, 503);
  await ensureSchema(env);
  const channel = channelOf(env);
  const q = new URL(request.url).searchParams;
  const nowIso = new Date().toISOString();
  const nowS = Math.floor(Date.now() / 1000);
  const actor = String(request.headers.get("x-actor") || "admin").slice(0, 40);
  const audit = (action, target, detail) => env.DB.prepare(
    "INSERT INTO audit (ts, actor, action, target, detail) VALUES (?1, ?2, ?3, ?4, ?5)"
  ).bind(nowIso, actor, action, target, detail).run().catch(() => {});

  // ---- the signed description of a release (the package follows) ----
  if (path === "/admin/releases" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    let raw, doc;
    try {
      raw = new TextDecoder().decode(Uint8Array.from(atob(String(b.release_json_b64 || "")), (c) => c.charCodeAt(0)));
      doc = JSON.parse(raw);
    } catch (e) { return json({ error: "release_json_b64 is not a release description" }, 400); }
    if (raw.length > MAX_RELEASE_JSON) return json({ error: "release description is too large" }, 400);
    if (!doc || doc.format !== 1 || !VERSION_RE.test(String(doc.version || "")) ||
        !Number.isInteger(doc.build_seq) || !/^[0-9a-f]{64}$/.test(String(doc.zip_sha256 || "")) ||
        !Number.isInteger(doc.zip_size) || doc.zip_size <= 0)
      return json({ error: "that is not a release description" }, 400);
    if (doc.channel !== channel)
      return json({ error: "this release is for channel '" + doc.channel + "'; this Worker serves '" + channel + "'" }, 400);
    if (doc.zip_size > MAX_PACKAGE_BYTES)
      return json({ error: "the package is over " + (MAX_PACKAGE_BYTES >> 20) + " MB, the most this Worker can hold" }, 400);
    if (!/^[0-9a-f]{128}$/.test(String(b.sig || "")))
      return json({ error: "sig must be the 128-character release signature" }, 400);
    const prev = await env.DB.prepare(
      "SELECT has_package FROM releases WHERE channel = ?1 AND version = ?2").bind(channel, doc.version).first();
    await env.DB.prepare(
      `INSERT INTO releases (channel, version, build_seq, release_json, sig, zip_size,
                             zip_sha256, has_package, uploaded_at)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, 0, ?8)
       ON CONFLICT(channel, version) DO UPDATE SET
         build_seq = excluded.build_seq, release_json = excluded.release_json,
         sig = excluded.sig, zip_size = excluded.zip_size, zip_sha256 = excluded.zip_sha256,
         has_package = 0, uploaded_at = excluded.uploaded_at`
    ).bind(channel, doc.version, doc.build_seq, raw, String(b.sig), doc.zip_size, doc.zip_sha256, nowIso).run();
    return json({ ok: true, version: doc.version, replaced: !!prev, next: "PUT the package to /admin/release-package?version=" + doc.version });
  }

  // ---- the package itself: raw zip bytes ----
  if (path === "/admin/release-package" && request.method === "PUT") {
    const version = String(q.get("version") || "");
    if (!VERSION_RE.test(version)) return json({ error: "version looks wrong" }, 400);
    const rel = await env.DB.prepare(
      "SELECT zip_size, zip_sha256 FROM releases WHERE channel = ?1 AND version = ?2").bind(channel, version).first();
    if (!rel) return json({ error: "send the release description (POST /admin/releases) first" }, 400);
    const bytes = await request.arrayBuffer();
    if (bytes.byteLength !== rel.zip_size)
      return json({ error: "the package is " + bytes.byteLength + " bytes; the signed description says " + rel.zip_size }, 400);
    if ((await sha256Bytes(bytes)) !== rel.zip_sha256)
      return json({ error: "the package does not match the signed description (sha-256)" }, 400);
    await env.KITS.put(relZipKey(channel, version), bytes);
    await env.DB.prepare(
      "UPDATE releases SET has_package = 1 WHERE channel = ?1 AND version = ?2").bind(channel, version).run();
    await audit("PUT release-package", version, "bytes " + bytes.byteLength);
    return json({ ok: true, version: version, bytes: bytes.byteLength });
  }

  if (path === "/admin/releases" && request.method === "GET") {
    const r = await env.DB.prepare(
      `SELECT version, build_seq, zip_size, has_package, uploaded_at FROM releases
        WHERE channel = ?1 ORDER BY build_seq DESC LIMIT 30`).bind(channel).all();
    return json({ ok: true, channel: channel, rows: (r && r.results) || [] });
  }

  // ---- an order, signed on the supplier's PC and relayed from here ----
  if (path === "/admin/orders" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    let doc;
    try {
      doc = JSON.parse(atob(String(b.order_b64 || "")));
    } catch (e) { return json({ error: "order_b64 is not an order" }, 400); }
    if (!doc || doc.v !== 1 || !["update", "repair", "remove"].includes(doc.action))
      return json({ error: "that is not an order" }, 400);
    if (!/^[0-9a-f]{128}$/.test(String(b.sig || ""))) return json({ error: "sig must be 128 hex characters" }, 400);
    if (!NONCE_RE.test(String(doc.nonce || ""))) return json({ error: "bad nonce" }, 400);
    if (doc.channel !== channel) return json({ error: "this order is for channel '" + doc.channel + "'" }, 400);
    if (doc.action === "remove" && !INSTALL_RE.test(String(doc.install_id || "")))
      return json({ error: "a removal must name exactly one install" }, 400);
    if (!(doc.install_id === "*" || INSTALL_RE.test(String(doc.install_id || ""))))
      return json({ error: "install_id looks wrong" }, 400);
    if (!Number.isInteger(doc.expires_at) || doc.expires_at <= nowS) return json({ error: "the order has already expired" }, 400);
    if (doc.expires_at - nowS > MAX_ORDER_DAYS * 86400 + 3600) return json({ error: "the order lasts too long" }, 400);
    if (doc.action !== "remove") {
      if (!VERSION_RE.test(String(doc.version || ""))) return json({ error: "no version" }, 400);
      const rel = await env.DB.prepare(
        "SELECT has_package FROM releases WHERE channel = ?1 AND version = ?2").bind(channel, doc.version).first();
      if (!rel || !rel.has_package)
        return json({ error: "release " + doc.version + " has not been uploaded to this Worker" }, 400);
    } else {
      const inst = await env.DB.prepare("SELECT firm FROM installs WHERE install_id = ?1").bind(doc.install_id).first();
      if (!inst) return json({ error: "no install '" + doc.install_id + "' is known to this Worker" }, 400);
    }
    const dup = await env.DB.prepare("SELECT 1 AS yes FROM update_orders WHERE nonce = ?1").bind(doc.nonce).first();
    if (dup) return json({ error: "that order was already sent" }, 409);
    await env.DB.prepare(
      `INSERT INTO update_orders (nonce, install_id, channel, action, version, order_b64, sig,
                                  issued_at, expires_at, note, created_at, created_by)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12)`
    ).bind(doc.nonce, doc.install_id, channel, doc.action, doc.action === "remove" ? "" : doc.version,
           String(b.order_b64), String(b.sig), num(doc.issued_at), doc.expires_at,
           str(doc.note, 120) || "", nowS, actor).run();
    return json({ ok: true, nonce: doc.nonce, action: doc.action, install_id: doc.install_id });
  }

  if (path === "/admin/orders/cancel" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const r = await env.DB.prepare(
      "UPDATE update_orders SET cancelled_at = ?1 WHERE nonce = ?2 AND cancelled_at IS NULL"
    ).bind(nowS, String(b.nonce || "")).run();
    const changed = r && r.meta ? r.meta.changes : 0;
    return json({ ok: changed > 0, cancelled: changed > 0,
                  note: "An install that already fetched the order may still act on it; the order's own expiry is the hard stop." });
  }

  if (path === "/admin/orders" && request.method === "GET") {
    const inst = q.get("install_id");
    const r = await env.DB.prepare(
      `SELECT o.nonce, o.install_id, o.action, o.version, o.note, o.created_at, o.expires_at,
              o.cancelled_at, o.created_by,
              (SELECT group_concat(r.install_id || ':' || r.outcome, ',')
                 FROM update_reports r WHERE r.nonce = o.nonce AND r.terminal = 1) AS outcomes
         FROM update_orders o
        WHERE o.channel = ?1 AND (?2 IS NULL OR o.install_id = ?2 OR o.install_id = '*')
        ORDER BY o.created_at DESC LIMIT 60`).bind(channel, inst || null).all();
    return json({ ok: true, rows: (r && r.results) || [] });
  }

  // ---- who is on what, what happened ----
  if (path === "/admin/updates" && request.method === "GET") {
    const [st, rep, rel] = await env.DB.batch([
      env.DB.prepare(
        `SELECT s.install_id, i.firm, s.updated_at, s.updater_version, s.version, s.build_seq,
                s.app_running, s.idle, s.last_outcome,
                (SELECT count(*) FROM update_orders o
                  WHERE o.channel = ?1 AND o.cancelled_at IS NULL AND o.expires_at > ?2
                    AND (o.install_id = s.install_id OR o.install_id = '*')
                    AND NOT EXISTS (SELECT 1 FROM update_reports r
                                     WHERE r.install_id = s.install_id AND r.nonce = o.nonce AND r.terminal = 1)) AS pending
           FROM update_status s LEFT JOIN installs i ON i.install_id = s.install_id
          ORDER BY s.updated_at DESC LIMIT 300`).bind(channel, nowS),
      env.DB.prepare(
        `SELECT r.install_id, i.firm, r.nonce, r.outcome, r.detail, r.from_version, r.to_version, r.at
           FROM update_reports r LEFT JOIN installs i ON i.install_id = r.install_id
          ORDER BY r.id DESC LIMIT 60`),
      env.DB.prepare(
        "SELECT version, build_seq FROM releases WHERE channel = ?1 AND has_package = 1 ORDER BY build_seq DESC LIMIT 1"
      ).bind(channel),
    ]);
    const latest = rel && rel.results && rel.results[0];
    const rows = ((st && st.results) || []).map((r) => ({
      ...r, behind: !!(latest && r.build_seq && r.build_seq < latest.build_seq) }));
    return json({ ok: true, channel: channel, latest: latest || null, rows: rows,
                  reports: (rep && rep.results) || [] });
  }

  // ---- one install's diagnostic mode: fuller telemetry, for a limited time ----
  if (path === "/admin/install-diag" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const id = String(b.install_id || "");
    if (!INSTALL_RE.test(id)) return json({ error: "install_id looks wrong" }, 400);
    const hours = Math.min(72, Math.max(0, Number(b.hours) || 0));
    if (hours === 0) {
      await env.DB.prepare("DELETE FROM install_diag WHERE install_id = ?1").bind(id).run();
      return json({ ok: true, install_id: id, until: null });
    }
    const until = nowS + Math.round(hours * 3600);
    await env.DB.prepare(
      `INSERT INTO install_diag (install_id, until, set_at, note) VALUES (?1, ?2, ?3, ?4)
       ON CONFLICT(install_id) DO UPDATE SET until = excluded.until, set_at = excluded.set_at, note = excluded.note`
    ).bind(id, until, nowS, str(b.note, 120) || "").run();
    return json({ ok: true, install_id: id, until: until });
  }
  if (path === "/admin/install-diag" && request.method === "GET") {
    const r = await env.DB.prepare(
      "SELECT install_id, until, set_at, note FROM install_diag WHERE until > ?1 ORDER BY until DESC LIMIT 100"
    ).bind(nowS).all();
    return json({ ok: true, rows: (r && r.results) || [] });
  }
  return json({ error: "method not allowed" }, 405);
}

async function sha256Bytes(buf) {
  const d = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(d)].map((x) => x.toString(16).padStart(2, "0")).join("");
}
