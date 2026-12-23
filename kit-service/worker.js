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

const KNOWN_KITS = ["comprehension", "readiness", "soa", "roa", "compliance", "compliance_chat"];

// WHICH worker.js IS DEPLOYED HERE?
// The file is pasted into the Cloudflare editor by hand, once per Worker, so
// the demo Worker and the live Worker can silently run different code. This
// string is reported by /admin/status so promote.py can say "live is older than
// demo" instead of leaving it to memory. Change it whenever worker.js changes.
const WORKER_BUILD = "2026-12-23.3";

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

    const m = path.match(/^\/(?:kits|res)\/([a-z0-9_-]+)$/);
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
    "X-Res-Version": String(meta.version),
    "X-Res-SHA256": meta.sha256,
    "Cache-Control": "no-cache",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Expose-Headers": "ETag, X-Kit-Version, X-Kit-SHA256, X-Kit-Files, X-Res-Version, X-Res-SHA256",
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
  return adminInner(request, env, path);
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
  // Handed back to the admin only so a go-live can save what it is about to replace.
  if (pm && request.method === "GET") {
    const [text, meta] = await Promise.all([env.KITS.get("kit:" + pm[1], "text"), env.KITS.get("kitmeta:" + pm[1], "json")]);
    if (!KNOWN_KITS.includes(pm[1]) || !text || !meta) return json({ error: "no published kit of that name" }, 404);
    return json({ text, meta });
  }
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
    // drafting away. One set per task lets each be priced for what it actually is.
    const one = (x) => ({
      input: num((x || {}).input), output: num((x || {}).output),
      cached: num((x || {}).cached),
    });
    const rates = {
      extraction: one(r.extraction), review: one(r.review),
      soa: one(r.soa), roa: one(r.roa), chat: one(r.chat),
      strategy: one(r.strategy), fixes: one(r.fixes),
      compliance_comprehension: one(r.compliance_comprehension),
      compliance: one(r.compliance), compliance_chat: one(r.compliance_chat),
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
    return json({ ok: true, providers: await globalProviders(env),
                  host_limits: await globalHostLimits(env) });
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
    // Left alone when the caller does not send it; an empty table clears it.
    if (b.host_limits && typeof b.host_limits === "object") {
      await env.DB.prepare(
        `INSERT INTO config (key, value, updated_at) VALUES ('host_limits', ?1, ?2)
         ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                                        updated_at = excluded.updated_at`
      ).bind(JSON.stringify(cleanHostLimits(b.host_limits)), new Date().toISOString()).run();
    }
    return json({ ok: true, providers, host_limits: await globalHostLimits(env) });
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
    // The PC-state tables (health snapshot, password resets, terms counts).
    await ensureSchema(env);
    return json({ ok: true, applied: done.length, fleet_tables: true });
  }

  // ---- the PCs screen, password-reset approvals, the terms text ----
  const pcs = await pcAdmin(request, env, path);
  if (pcs) return pcs;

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
  "ms", "ok", "error", "kit_version", "res_version", "meta",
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
  if (licence.status !== "active" && path !== "/v1/lease" && path !== "/v1/removal" && path !== "/v1/removal/done") {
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
                  res_url: cfg.kit_url || null,
                  // Handed down on every heartbeat, so changing which model
                  // runs a task is one edit here rather than a release.
                  models: await globalModels(env),
                  // Endpoints per model, alongside the models themselves. Sent
                  // as its own field because it is keyed by MODEL where models
                  // are keyed by TASK, and merging the two shapes is how a
                  // lookup silently misses.
                  model_providers: await globalProviders(env),
                  // How many page pictures each host takes in one request.
                  host_limits: await globalHostLimits(env),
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
                  // The terms-of-use version, so a changed text is noticed.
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
        res_url: cfg.kit_url || "",
        control_url: cfg.control_url || "",
        // GLOBAL, NOT PER FIRM. Which model runs which task is a product
        // decision, the same for everybody — a per-firm table would mean four
        // fields to fill in every time a licence is issued and four places to
        // forget when a model is retired.
        models: await globalModels(env),
        model_providers: await globalProviders(env),
        host_limits: await globalHostLimits(env),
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

    // The PC's state and the two rare record kinds ride the same request, so
    // the PCs screen costs no extra Worker request, ever.
    try { await storeHealth(env, installId, body.health, now); } catch (e) { /* ignore */ }
    const extra = opsRows(env, installId, body.ops, now);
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
      if (f.meta && typeof f.meta === "object") meta = JSON.stringify(f.meta).slice(0, META_MAX);
      else if (typeof f.meta === "string") meta = f.meta.slice(0, META_MAX);
      rows.push(stmt.bind(
        installId, ts, ts.slice(0, 10),
        str(f.team_id, 64), str(f.user_id, 64), str(f.role, 20),
        str(f.event, 60), str(f.model, 120),
        num(f.tokens_in), num(f.tokens_out), num(f.reasoning_tokens),
        num(f.cached_tokens), num(f.ms),
        f.ok === false ? 0 : 1, str(f.error, ERROR_MAX), str(f.res_version || f.kit_version, 60), meta));
    }

    // ONE DAILY LIMIT PER INSTALL. A program stuck in a loop must not fill the
    // free plan's daily write allowance for every other firm. The limit is far
    // above any real day's work; hitting it is itself reported by the app.
    let dropped = 0;
    if (rows.length) {
      const today = now.slice(0, 10);
      const have = await env.DB.prepare(
        "SELECT COUNT(*) AS n FROM events WHERE install_id = ?1 AND day = ?2"
      ).bind(installId, today).first();
      const room = Math.max(0, DAILY_EVENT_CAP - ((have && have.n) || 0));
      if (rows.length > room) { dropped = rows.length - room; rows.length = room; }
    }
    if (rows.length) await env.DB.batch(rows);
    // THE VERSION RIDES BACK ON A REQUEST THAT ALREADY HAPPENS, so a changed
    // setting reaches a running install within about a minute at no extra cost.
    return json({ ok: true, stored: rows.length, dropped, commands: cmds,
                  config_version: await configVersion(env, licence) });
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

  // ---- removal orders. A PC asks every few minutes whether the supplier has signed
  // one for it; the answer is read-only unless there is one. Works for a paused or
  // revoked licence too, because a withdrawn licence is when an order is likeliest.
  if (path === "/v1/removal") {
    const fp = String(body.fingerprint || request.headers.get("x-machine") || "").slice(0, 64);
    if (!fp) return json({ ok: true, removal: null });
    const o = await env.DB.prepare(
      `SELECT id, payload, sig, seen_at FROM removals
        WHERE fingerprint = ?1 AND licence_hash = ?2 AND status = 'pending' AND expires_at > ?3
        ORDER BY created_at DESC LIMIT 1`
    ).bind(fp, licenceHash, now).first();
    if (!o) return json({ ok: true, removal: null });
    if (!o.seen_at)
      await env.DB.prepare("UPDATE removals SET seen_at = ?2 WHERE id = ?1").bind(o.id, now).run();
    return json({ ok: true, removal: { id: o.id, payload: o.payload, sig: o.sig } });
  }

  if (path === "/v1/removal/done") {
    const fp = String(body.fingerprint || request.headers.get("x-machine") || "").slice(0, 64);
    await env.DB.prepare(
      `UPDATE removals SET status = 'done', done_at = ?3
        WHERE id = ?1 AND fingerprint = ?2 AND licence_hash = ?4 AND status = 'pending'`
    ).bind(String(body.id || "").slice(0, 64), fp, now, licenceHash).run();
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
  const empty = { extraction: zero, review: zero, soa: zero, roa: zero, chat: zero,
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
        WHERE key IN ('models', 'model_providers', 'rates', 'host_limits')`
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

function cleanHostLimits(input) {
  const out = {};
  for (const key of Object.keys(input || {}).slice(0, 100)) {
    const host = String(key || "").trim().toLowerCase().slice(0, 80);
    const entry = input[key] || {};
    const kept = {};
    for (const f of ["images", "mb"]) {
      const n = Math.floor(Number(entry[f]));
      if (n > 0 && n <= 10000) kept[f] = n;
    }
    if (host && Object.keys(kept).length) out[host] = kept;
  }
  return out;
}

async function globalHostLimits(env) {
  if (!env.DB) return {};
  try {
    const row = await env.DB.prepare(
      "SELECT value FROM config WHERE key = 'host_limits'").first();
    return row && row.value ? cleanHostLimits(JSON.parse(row.value)) : {};
  } catch (e) {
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
const TASKS = ["extraction", "review", "soa", "roa", "strategy", "fixes", "chat", "compliance", "compliance_chat",
               "compliance_comprehension"];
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
 * WHAT THE WORKER KNOWS ABOUT EACH PC (0.7.18)
 *
 * ONE MISSION: show the state, behaviour and errors of every install so a
 * problem can be debugged without asking anybody to run anything. Three things
 * arrive, and nothing else:
 *   1. a HEALTH SNAPSHOT (one row per install, rewritten only when it changed
 *      or is six hours old): version, screen build, file check, network checks,
 *      who is signed in, Office, disk;
 *   2. EVENTS, one per model job or program problem, success or failure, with
 *      the exact message the person saw and the run's details in `meta`;
 *   3. two rare records (terms accepted, password reset) in ops_events.
 *
 * FREE-PLAN RULES (Workers 100,000 requests/day, 50 D1 queries per call; D1
 * 100,000 rows written/day; KV 1,000 writes/day): nothing here writes or lists
 * KV; the PCs screens read D1 only, batched; each install may store at most
 * DAILY_EVENT_CAP events a day, so a loop on one PC cannot use up the allowance
 * of the others; one bounded purge a day runs from whichever hello is first.
 * ------------------------------------------------------------------ */

// Only two kinds of record go to ops_events now: the count of who accepted the
// terms of use, and that a password was reset. Everything else about a PC is in
// its health snapshot or in the events table.
const OPS_KINDS = new Set(["terms.accepted", "password.reset"]);
const HEALTH_MAX = 6000;
const RETENTION_DAYS = { ops: 365, events: 400, resets: 60 };
const DAILY_EVENT_CAP = 1500;     // events one install may store per day
const ERROR_MAX = 600;            // the message a person saw, kept whole
const META_MAX = 1500;            // the run's details (provider, generation id, ...)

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
  `CREATE TABLE IF NOT EXISTS removals (
     id            TEXT PRIMARY KEY,
     fingerprint   TEXT NOT NULL,
     install_id    TEXT NOT NULL DEFAULT '',
     licence_hash  TEXT NOT NULL DEFAULT '',
     hostname      TEXT NOT NULL DEFAULT '',
     firm          TEXT NOT NULL DEFAULT '',
     kind          TEXT NOT NULL,
     payload       TEXT NOT NULL,
     sig           TEXT NOT NULL,
     status        TEXT NOT NULL DEFAULT 'pending',
     created_at    TEXT NOT NULL,
     created_by    TEXT NOT NULL DEFAULT '',
     expires_at    TEXT NOT NULL,
     seen_at       TEXT,
     done_at       TEXT
   )`,
  `CREATE INDEX IF NOT EXISTS idx_removals_fp ON removals(fingerprint, status)`,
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

/* What every reply to an install carries back: the terms-of-use version, so a
 * changed text is noticed. One cheap read. */
async function commandsFor(env, installId) {
  const out = { terms_version: "" };
  try {
    const r = await env.DB.prepare(
      "SELECT value FROM config WHERE key = 'terms_version'").first();
    if (r && r.value) out.terms_version = String(r.value);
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

function opsRows(env, installId, ops, now) {
  const stmts = [];
  if (!Array.isArray(ops)) return stmts;
  for (const o of ops.slice(0, 20)) {
    if (!o || !OPS_KINDS.has(o.kind)) continue;
    const ts = typeof o.ts === "number" ? new Date(o.ts * 1000).toISOString() : now;
    let detail = null;
    if (o.detail && typeof o.detail === "object") {
      detail = JSON.stringify(o.detail).slice(0, 300);
    }
    stmts.push(env.DB.prepare(
      `INSERT INTO ops_events (install_id, ts, day, kind, team_id, user_id, role, ok, detail)
       VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)`
    ).bind(installId, ts, ts.slice(0, 10), str(o.kind, 40), str(o.team_id, 64),
           str(o.user_id, 64), str(o.role, 20), o.ok === false ? 0 : 1, detail));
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
      "DELETE FROM events WHERE id IN (SELECT id FROM events WHERE day < ?1 LIMIT 3000)"
    ).bind(ago(RETENTION_DAYS.events).slice(0, 10)),
    env.DB.prepare("DELETE FROM reset_requests WHERE created_at < ?1")
      .bind(ago(RETENTION_DAYS.resets)),
  ]);
}

/* ---- what needs a person's attention, worked out from the rows ----
 *
 * Every alert is one plain sentence and says which FRONT it belongs to:
 *   [app] the program, the PC or its network
 *   [AI]  a model job that failed while the program itself was fine
 * The first error (or warning) is the one-line headline of a PC. */

function buildAlerts(m, h, agg, latest, nowMs) {
  const A = [];
  const add = (level, front, code, text) => A.push({ level, front, code, text });
  const seen = Date.parse(m.last_seen || "");
  if (m.status && m.status !== "active")
    add("warn", "app", "machine_" + m.status, "This machine is " + m.status + ".");
  if (!isNaN(seen) && nowMs - seen > 2 * 86400000)
    add("warn", "app", "quiet", "No contact for over two days.");
  if (latest && m.app_version && m.app_version !== latest)
    add("info", "app", "old_version", "Runs " + m.app_version + "; latest released is " + latest + ".");
  if (h) {
    if (h.integrity === "bad")
      add("error", "app", "integrity", (h.integrity_bad || "Some") +
          " installed file(s) differ from the shipped build" +
          (h.integrity_files && h.integrity_files.length
            ? ": " + h.integrity_files.slice(0, 3).join(", ") : "") + ".");
    if (h.ui_build && h.v && !String(h.ui_build).startsWith(h.v))
      add("error", "app", "ui_build", "The screen files on disk (" + h.ui_build +
          ") do not match the app version " + h.v + ".");
    const inst = h.install || {};
    if (inst.stale === true)
      add("error", "app", "stale_process", "The files on disk are newer than the running program: " +
          "the OLD version is still running. Restart the app.");
    if (Array.isArray(inst.others) && inst.others.length)
      add("info", "app", "other_installs", "Other ParaIQ folder(s) on this PC: " +
          inst.others.slice(0, 3).join(", ") + ". The shortcut may start one of those.");
    const us = h.ui_seen || {};
    if ((us.legacy || 0) + (us.other || 0) > 0)
      add("info", "app", "old_screen", "A browser showed an older screen recently (" +
          ((us.legacy || 0) + (us.other || 0)) + "). It refreshes by itself the next time it loads.");
    if (h.key && h.key !== "ok") add("error", "app", "key", "Model key: " + h.key + ".");
    if (h.res && h.res.ok === false) add("error", "app", "res", "The app cannot fetch its remote resources.");
    if (h.lease && h.lease !== "active") add("error", "app", "lease", "Licence lease: " + h.lease + ".");
    const net = h.net || {};
    if (net.ai_ok === false)
      add("error", "app", "net_ai", "This PC cannot reach the model service" +
          (net.ai_err ? " (" + net.ai_err + ")" : "") + ".");
    if (net.worker_ok === false)
      add("error", "app", "net_worker", "This PC cannot reach the control plane" +
          (net.worker_err ? " (" + net.worker_err + ")" : "") + ".");
    if (net.tls_inspected) add("info", "app", "tls", "HTTPS appears to be inspected by a network device" +
        (net.tls_issuer ? " (" + net.tls_issuer + ")" : "") + ".");
    if (Math.abs(h.clock_skew_s || 0) > 300)
      add("warn", "app", "clock", "PC clock is " + Math.round((h.clock_skew_s || 0) / 60) + " min off.");
    const o = h.office || {};
    if (o.word === false || o.excel === false || o.powerpoint === false)
      add("warn", "app", "office", "Office cannot be driven for: " +
          ["word", "excel", "powerpoint"].filter((k) => o[k] === false).join(", ") + ".");
    if (h.disk_free_gb !== undefined && h.disk_free_gb !== null && h.disk_free_gb < 5)
      add("warn", "app", "disk", "Only " + h.disk_free_gb + " GB free on the data drive.");
  }
  if (agg.app_problems_24h > 0)
    add("warn", "app", "app_problems", agg.app_problems_24h + " program problem(s) in 24 h" +
        (agg.last_app_problem ? ": " + agg.last_app_problem : "") + ".");
  if (agg.ai_failed_24h > 0)
    add("warn", "AI", "ai_failed", agg.ai_failed_24h + " failed model job(s) in 24 h" +
        (agg.last_ai_failure ? ": " + agg.last_ai_failure : "") + ".");
  if (agg.cutoff_7d > 0)
    add("warn", "AI", "cutoff", agg.cutoff_7d + " run(s) in 7 days stopped at the output limit.");
  if (agg.thin_7d > 0)
    add("info", "AI", "thin", agg.thin_7d + " run(s) in 7 days came back with almost no reasoning.");
  if (agg.reset_pending > 0)
    add("error", "app", "reset", "The firm owner is asking for a password reset. Open Resets.");
  return A;
}


/* One order as the panel shows it: a waiting order whose time has passed reads "expired". */
function removalView(x, nowIso) {
  let status = x.status;
  if (status === "pending" && x.expires_at && x.expires_at < nowIso) status = "expired";
  return { id: x.id, fingerprint: x.fingerprint, hostname: x.hostname, firm: x.firm, kind: x.kind,
           status, created_at: x.created_at, created_by: x.created_by, expires_at: x.expires_at,
           seen_at: x.seen_at || null, done_at: x.done_at || null };
}

/* ---- the admin side: all D1, no KV, few queries ---- */

async function pcAdmin(request, env, path) {
  const known = ["/admin/pcs", "/admin/pc", "/admin/resets", "/admin/resets/decide",
                 "/admin/terms", "/admin/removal", "/admin/removals", "/admin/removal/cancel"];
  if (!known.includes(path)) return null;
  if (!env.DB) return json({ error: "control plane not configured" }, 503);
  await ensureSchema(env);
  const q = new URL(request.url).searchParams;
  const now = new Date();
  const nowIso = now.toISOString();
  const day = (d) => new Date(now.getTime() - d * 86400000).toISOString().slice(0, 10);
  const ago = (d) => new Date(now.getTime() - d * 86400000).toISOString();
  const limit = (def, max) => Math.min(max, Math.max(1, Number(q.get("limit") || def)));
  const parse = (s) => { try { return s ? JSON.parse(s) : null; } catch (e) { return null; } };

  if (path === "/admin/pcs" && request.method === "GET") {
    const [mach, health, runs, cut, thin, lastRun, lastFail, lastApp, appn, rel, pend, roster, rems] =
      await env.DB.batch([
      env.DB.prepare(
        `SELECT m.fingerprint, m.licence_hash, m.install_id, m.hostname, m.os,
                m.app_version, m.status, m.reason, m.first_seen, m.last_seen,
                COALESCE(l.firm, m.firm, '') AS firm, COALESCE(l.status, '') AS licence_status
           FROM machines m LEFT JOIN licences l ON l.licence_hash = m.licence_hash
          ORDER BY m.last_seen DESC LIMIT 500`),
      env.DB.prepare("SELECT install_id, updated_at, data FROM install_health"),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS runs,
                SUM(CASE WHEN ok = 0 AND IFNULL(error,'') <> 'cancelled' THEN 1 ELSE 0 END) AS failed
           FROM events WHERE day >= ?1 AND event IN ('extraction.run','review.run','soa.chat','roa.chat','strategy.run','fixes.run','chat.message','compliance.review','compliance.chat','compliance.comprehension') GROUP BY install_id`
      ).bind(day(1)),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS n FROM events
          WHERE day >= ?1 AND meta LIKE '%"finish":"length"%' GROUP BY install_id`
      ).bind(day(7)),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS n FROM events
          WHERE day >= ?1 AND meta LIKE '%"thin":1%' GROUP BY install_id`
      ).bind(day(7)),
      env.DB.prepare(
        `SELECT e.install_id, e.ts, e.event, e.ok, e.ms, e.model, e.error, e.meta FROM events e
          WHERE e.id IN (SELECT MAX(id) FROM events WHERE day >= ?1
                           AND event IN ('extraction.run','review.run','soa.chat','roa.chat','strategy.run','fixes.run','chat.message','compliance.review','compliance.chat','compliance.comprehension') GROUP BY install_id)`
      ).bind(day(7)),
      env.DB.prepare(
        `SELECT e.install_id, e.ts, e.event, e.error, e.meta FROM events e
          WHERE e.id IN (SELECT MAX(id) FROM events WHERE day >= ?1 AND ok = 0 AND IFNULL(error,'') <> 'cancelled'
                           AND event IN ('extraction.run','review.run','soa.chat','roa.chat','strategy.run','fixes.run','chat.message','compliance.review','compliance.chat','compliance.comprehension') GROUP BY install_id)`
      ).bind(day(7)),
      env.DB.prepare(
        `SELECT e.install_id, e.ts, e.event, e.error, e.meta FROM events e
          WHERE e.id IN (SELECT MAX(id) FROM events WHERE day >= ?1 AND ok = 0 AND IFNULL(error,'') <> 'cancelled'
                           AND event NOT IN ('extraction.run','review.run','soa.chat','roa.chat','strategy.run','fixes.run','chat.message','compliance.review','compliance.chat','compliance.comprehension') GROUP BY install_id)`
      ).bind(day(7)),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS n FROM events
          WHERE day >= ?1 AND ok = 0 AND IFNULL(error,'') <> 'cancelled' AND event NOT IN ('extraction.run','review.run','soa.chat','roa.chat','strategy.run','fixes.run','chat.message','compliance.review','compliance.chat','compliance.comprehension') GROUP BY install_id`
      ).bind(day(1)),
      env.DB.prepare("SELECT app_version FROM release_channel WHERE id = 1"),
      env.DB.prepare(
        `SELECT install_id, COUNT(*) AS n FROM reset_requests
          WHERE status = 'pending' AND expires_at > ?1 GROUP BY install_id`).bind(nowIso),
      env.DB.prepare("SELECT install_id, user_id, name FROM roster_members"),
      env.DB.prepare(
        `SELECT fingerprint, id, kind, status, created_at, expires_at, seen_at, done_at
           FROM removals WHERE created_at >= ?1 ORDER BY created_at DESC LIMIT 300`
      ).bind(ago(60)),
    ]);
    const by = (r) => { const m = {}; for (const x of (r.results || [])) m[x.install_id] = x; return m; };
    const H = by(health), R = by(runs), C = by(cut), T = by(thin), LR = by(lastRun),
          LF = by(lastFail), LA = by(lastApp), AN = by(appn), P = by(pend);
    const names = {};
    for (const x of (roster.results || [])) names[x.install_id + "|" + x.user_id] = x.name;
    const latest = rel.results && rel.results[0] ? rel.results[0].app_version : null;
    const O = {};
    for (const x of (rems.results || [])) if (!O[x.fingerprint]) O[x.fingerprint] = removalView(x, nowIso);
    const rows = (mach.results || []).map((m) => {
      const hr = H[m.install_id];
      const h = hr ? parse(hr.data) : null;
      const r = R[m.install_id] || {};
      const lf = LF[m.install_id] || null, la = LA[m.install_id] || null;
      const lfMeta = lf ? parse(lf.meta) || {} : {};
      const laMeta = la ? parse(la.meta) || {} : {};
      const agg = {
        ai_failed_24h: r.failed || 0,
        last_ai_failure: lf ? (lfMeta.cat ? lfMeta.cat + ": " : "") + String(lf.error || "").slice(0, 140) : "",
        app_problems_24h: (AN[m.install_id] || {}).n || 0,
        last_app_problem: la ? (laMeta.cat ? laMeta.cat + ": " : "") + String(la.error || "").slice(0, 140) : "",
        cutoff_7d: (C[m.install_id] || {}).n || 0,
        thin_7d: (T[m.install_id] || {}).n || 0,
        reset_pending: (P[m.install_id] || {}).n || 0,
      };
      const alerts = buildAlerts(m, h, agg, latest, now.getTime());
      const worst = alerts.find((a) => a.level === "error") || alerts.find((a) => a.level === "warn");
      const signedIn = ((h && h.signed_in) || []).map((s) => ({
        name: names[m.install_id + "|" + s.u] || "(unnamed user)", last_active: s.t || null }));
      const lr = LR[m.install_id] || null;
      return {
        install_id: m.install_id, fingerprint: m.fingerprint, firm: m.firm,
        hostname: m.hostname, os: m.os, app_version: m.app_version, status: m.status,
        first_seen: m.first_seen, last_seen: m.last_seen, licence_status: m.licence_status,
        health_at: hr ? hr.updated_at : null,
        level: worst ? worst.level : "ok",
        headline: worst ? "[" + worst.front + "] " + worst.text : "Working normally.",
        alerts, signed_in: signedIn,
        runs_24h: r.runs || 0, ai_failed_24h: agg.ai_failed_24h,
        last_run: lr ? { at: lr.ts, event: lr.event, ok: !!lr.ok, ms: lr.ms, model: lr.model,
                         stopped: lr.error === "cancelled" || (parse(lr.meta) || {}).cat === "cancelled" } : null,
        removal: O[m.fingerprint] || null,
        last_failure: lf ? { at: lf.ts, event: lf.event, error: lf.error, meta: lfMeta } : null,
        last_problem: la ? { at: la.ts, event: la.event, error: la.error, meta: laMeta } : null,
        reset_pending: agg.reset_pending,
      };
    });
    return json({ ok: true, latest_version: latest, rows });
  }

  if (path === "/admin/pc" && request.method === "GET") {
    const id = String(q.get("install_id") || "").slice(0, 64);
    if (!id) return json({ error: "install_id is required" }, 400);
    const [mach, health, evs, names] = await env.DB.batch([
      env.DB.prepare(
        `SELECT m.fingerprint, m.install_id, m.hostname, m.os, m.app_version, m.status,
                m.reason, m.first_seen, m.last_seen,
                COALESCE(l.firm, m.firm, '') AS firm
           FROM machines m LEFT JOIN licences l ON l.licence_hash = m.licence_hash
          WHERE m.install_id = ?1 LIMIT 1`).bind(id),
      env.DB.prepare("SELECT updated_at, data FROM install_health WHERE install_id = ?1").bind(id),
      env.DB.prepare(
        `SELECT id, ts, event, user_id, role, model, tokens_in, tokens_out, reasoning_tokens,
                cached_tokens, ms, ok, error, kit_version, meta
           FROM events WHERE install_id = ?1 AND event != 'telemetry.test'
          ORDER BY id DESC LIMIT ?2`).bind(id, limit(60, 200)),
      env.DB.prepare("SELECT user_id, name FROM roster_members WHERE install_id = ?1").bind(id),
    ]);
    const nm = {};
    for (const x of (names.results || [])) nm[x.user_id] = x.name;
    const hr = health.results && health.results[0] ? health.results[0] : null;
    const rows = (evs.results || []).map((e) => ({
      ...e, user: nm[e.user_id] || "", meta: parse(e.meta) || {} }));
    return json({ ok: true, machine: (mach.results || [])[0] || null,
                  health: hr ? parse(hr.data) : null, health_at: hr ? hr.updated_at : null,
                  events: rows });
  }

  /* ---- removal orders: signed by the admin panel, carried out by the PC ----
   * The Worker only stores and hands over what the panel signed. It cannot make an
   * order (it never holds the signing key) and it does not check the signature: the PC
   * does, against the public key built into it. */
  if (path === "/admin/removal" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const fp = String(b.fingerprint || "").slice(0, 64);
    const payload = String(b.payload || "");
    const sig = String(b.sig || "");
    if (!fp || !payload || !sig) return json({ error: "fingerprint, payload and sig are required" }, 400);
    if (payload.length > 600 || sig.length > 200) return json({ error: "order too large" }, 400);
    let o; try { o = JSON.parse(payload); } catch (e) { return json({ error: "payload is not JSON" }, 400); }
    const nowS = Math.floor(now.getTime() / 1000);
    if (!o || o.kind !== "remove") return json({ error: "only a removal order is supported" }, 400);
    if (o.fp !== fp) return json({ error: "the order is for a different machine" }, 400);
    if (!/^[A-Za-z0-9_-]{8,64}$/.test(String(o.id || ""))) return json({ error: "bad order id" }, 400);
    if (!(Number(o.exp) > nowS) || Number(o.exp) > nowS + 8 * 86400)
      return json({ error: "the order must expire within the next 8 days" }, 400);
    const m = await env.DB.prepare(
      `SELECT m.fingerprint, m.licence_hash, m.install_id, m.hostname,
              COALESCE(l.firm, m.firm, '') AS firm
         FROM machines m LEFT JOIN licences l ON l.licence_hash = m.licence_hash
        WHERE m.fingerprint = ?1`).bind(fp).first();
    if (!m) return json({ error: "no such machine" }, 404);
    const by = String(request.headers.get("x-actor") || "admin").slice(0, 40);
    const expiresAt = new Date(Number(o.exp) * 1000).toISOString();
    await env.DB.batch([
      env.DB.prepare("UPDATE removals SET status = 'superseded' WHERE fingerprint = ?1 AND status = 'pending'").bind(fp),
      env.DB.prepare(
        `INSERT INTO removals (id, fingerprint, install_id, licence_hash, hostname, firm, kind, payload, sig,
                             status, created_at, created_by, expires_at)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, 'remove', ?7, ?8, 'pending', ?9, ?10, ?11)`
      ).bind(String(o.id), fp, m.install_id || "", m.licence_hash || "", m.hostname || "", m.firm || "",
             payload, sig, nowIso, by, expiresAt),
    ]);
    return json({ ok: true, id: String(o.id), expires_at: expiresAt });
  }

  if (path === "/admin/removals" && request.method === "GET") {
    const r = await env.DB.prepare(
      `SELECT id, fingerprint, install_id, hostname, firm, kind, status, created_at, created_by,
              expires_at, seen_at, done_at FROM removals ORDER BY created_at DESC LIMIT ?1`
    ).bind(limit(40, 200)).all();
    return json({ ok: true, rows: (r.results || []).map((x) => removalView(x, nowIso)) });
  }

  if (path === "/admin/removal/cancel" && request.method === "POST") {
    const b = await request.json().catch(() => ({}));
    const res = await env.DB.prepare(
      "UPDATE removals SET status = 'cancelled' WHERE id = ?1 AND status = 'pending'"
    ).bind(String(b.id || "").slice(0, 64)).run();
    const changed = res && res.meta ? res.meta.changes : 0;
    if (!changed) return json({ error: "that order is no longer waiting (done, expired or unknown)" }, 409);
    return json({ ok: true, status: "cancelled" });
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
  var order=["extraction","review","soa","roa","strategy","fixes","chat","compliance_comprehension","compliance","compliance_chat"];
  var names={extraction:"Extraction",review:"Initial review",
             soa:"SoA drafting",roa:"Record of advice drafting",strategy:"Strategy options",
             fixes:"Ready fixes and requests",chat:"Chat",compliance:"Compliance SoA review",
             compliance_comprehension:"Compliance comprehension",
             compliance_chat:"Compliance chat"};
  var uses={roa:"SoA drafting's",strategy:"the drafting model",fixes:"the drafting model",
            compliance_comprehension:"Extraction's"};
  var h="",any=false;
  order.forEach(function(k){
    var v=(m||{})[k];
    if(v&&v.model)any=true;
    h+='<div class="mrow"><b>'+esc(names[k])+'</b><span class="sp"></span>'
      +(v&&v.model
        ? '<span class="mono">'+esc(v.model)+'</span>'
          +'<span class="pill dim">'+esc(v.effort||"auto")+'</span>'
        : '<span class="pill warn">'+(uses[k]?"not set: uses "+uses[k]:"not set")+'</span>')+'</div>';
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
