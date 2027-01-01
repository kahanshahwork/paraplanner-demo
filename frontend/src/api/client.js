import { tidy } from "../features/annotate/words.js";
// Single API client. Every call to the backend goes through here so the base
// URL, credentials, error handling, and JSON parsing live in one place.

// EMPTY BY DEFAULT — the page calls back to whatever host it was loaded from.
//
// This used to be "http://localhost:8000". That worked on the machine running
// the server and NOWHERE else: open the app from another PC or a phone and the
// browser dutifully calls localhost on ITS OWN machine, where nothing is
// listening, so every request fails. A relative base means the address is
// whatever the user typed — localhost here, 192.168.1.20 from the office, the
// hostname from a bookmark — with nothing to configure.
//
// VITE_API_BASE stays as an escape hatch for running the Vite dev server on a
// different port from the backend.
const BASE = import.meta.env.VITE_API_BASE || "";
export const API_BASE = BASE;

// Anything that wants to know a session just ended — the app shell subscribes
// so it can show the login screen instead of a page full of errors.
let onUnauthorized = null;
export function setUnauthorizedHandler(fn) { onUnauthorized = fn; }

// SEPARATE FROM onUnauthorized ON PURPOSE. Both end the session, but an expired
// session should offer the login box and a withdrawn licence must not — signing
// in again cannot possibly work, and offering it makes a billing problem look
// like a forgotten password.
let onLocked = null;
export function setLockedHandler(fn) { onLocked = fn; }

// The passphrase lock (423): the data itself is closed, so the lock screen takes over.
let onPassphrase = null;
export function setPassphraseHandler(fn) { onPassphrase = fn; }

/** The sentence a failed response carries: its JSON `detail`, else its text. */
async function errorText(res) {
  const text = await res.text();
  try {
    const d = JSON.parse(text).detail;
    if (typeof d === "string" && d) return d;
  } catch { /* not JSON */ }
  return text || `${res.status}`;
}

async function req(method, path, body) {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    // The session is an http-only cookie, which fetch does NOT send by default
    // on some setups. Without this every request is anonymous and the app looks
    // permanently logged out.
    credentials: "include",
  });
  if (res.status === 401) {
    // One place handles an expired session. Otherwise every screen invents its
    // own way of reporting "401: not signed in", and the user sees an error
    // where they should simply see the login box.
    if (onUnauthorized) onUnauthorized();
    throw new Error("Your session has ended. Please sign in again.");
  }
  if (res.status === 423 && onPassphrase) onPassphrase();
  if (!res.ok) {
    const text = await res.text();
    let detail = text;
    try { detail = JSON.parse(text).detail ?? text; } catch { /* not JSON */ }

    // THE LICENCE LOCK. Recognised by the header rather than the wording, so
    // the message can be rewritten without breaking this. It ends the session
    // the same way an expired one does — a locked installation that still
    // looked signed in would let someone click around a dead app wondering
    // which part had broken.
    if (res.status === 403 && res.headers.get("X-ParaIQ-Locked") === "1") {
      if (onLocked) onLocked(typeof detail === "string" ? detail : "");
      else if (onUnauthorized) onUnauthorized();
    }

    throw new Error(typeof detail === "string" ? detail : `${res.status}`);
  }
  if (res.status === 204) return null;
  const got = await res.json();
  // Queries and findings are shown in plain words, whatever the run wrote them in.
  return SPOKEN.test(path) ? tidy(got) : got;
}

const SPOKEN = /^\/api\/(drafting\/drafts\/[^/?]+(\/issues\/[^/]+)?$|clients\/[^/]+\/cases\/[^/]+\/review|compliance\/reviews\/[^/]+$)/;

export const api = {
  // auth
  authState: () => req("GET", "/api/auth/state"),
  // Licence activation. Reachable with no session, because it is what comes
  // before the first account exists.
  activate: (d) => req("POST", "/api/activation", d),
  activationState: () => req("GET", "/api/activation/state"),
  signup: (d) => req("POST", "/api/auth/signup", d),
  login: (d) => req("POST", "/api/auth/login", d),
  logout: () => req("POST", "/api/auth/logout"),
  lockStatus: () => req("GET", "/api/lock/status"),
  lockSetup: (passphrase) => req("POST", "/api/lock/setup", { passphrase }),
  lockUnlock: (passphrase) => req("POST", "/api/lock/unlock", { passphrase }),
  lockRecover: (recovery, passphrase) => req("POST", "/api/lock/recover", { recovery, passphrase }),
  lockNow: () => req("POST", "/api/lock/lock"),
  lockChange: (passphrase, next) => req("POST", "/api/lock/change", { passphrase, new: next }),
  lockNewRecovery: (passphrase) => req("POST", "/api/lock/new-recovery", { passphrase }),
  lockOldCopy: () => req("GET", "/api/lock/old-copy"),
  lockDeleteOldCopy: () => req("DELETE", "/api/lock/old-copy"),
  me: () => req("GET", "/api/auth/me"),
  setActiveTeam: (teamId) => req("POST", "/api/auth/active-team", { team_id: teamId }),
  listTeams: () => req("GET", "/api/auth/teams"),
  // The whole tree in one call: firm, teams, who is in each, what each spent.
  // The screen that shows it is a tree, so it asks for one.
  structure: (days = 30) => req("GET", `/api/auth/structure?days=${days}`),
  createTeam: (name) => req("POST", "/api/auth/teams", { name }),
  listUsers: () => req("GET", "/api/auth/users"),
  createUser: (d) => req("POST", "/api/auth/users", d),
  setUserStatus: (id, status) =>
    req("POST", `/api/auth/users/${id}/status?status=${status}`),
  setPassword: (id, password) =>
    req("POST", `/api/auth/users/${id}/password`, { password }),
  // Choose your own password. Needs the one you have now (the temporary one an
  // owner gave you, if that is what you are replacing).
  changeOwnPassword: (current_password, new_password) =>
    req("POST", "/api/auth/password/change", { current_password, new_password }),

  // The copyright notice and the terms of use. The notice is public: it is shown
  // before anybody signs in. Acceptance belongs to the signed-in person.
  legalNotice: () => req("GET", "/api/legal/notice"),
  acceptTerms: (version) => req("POST", "/api/legal/accept", { version }),

  // A firm owner's forgotten password. Public, because the owner cannot sign in.
  // The supplier approves the request; see services/recovery.py for the rules.
  forgotRequest: () => req("POST", "/api/auth/forgot/request"),
  forgotStatus: (d) => req("POST", "/api/auth/forgot/status", d),
  forgotComplete: (d) => req("POST", "/api/auth/forgot/complete", d),

  // settings (owner only). Secrets are never returned by getSettings — the
  // server sends a fingerprint, so there is nothing here to leak into the page.
  getSettings: () => req("GET", "/api/settings"),
  saveSettings: (d) => req("POST", "/api/settings", d),
  // refresh=true forces live provider calls instead of using the cached answer.
  settingsStatus: (refresh) =>
    req("GET", `/api/settings/status${refresh ? "?refresh=true" : ""}`),
  testReporting: () => req("POST", "/api/settings/test-reporting"),
  // Pull the task models, provider pins and rates from the control plane now,
  // rather than waiting for the next heartbeat.
  refreshSettings: () => req("POST", "/api/settings/refresh"),
  // Extra names this PC answers to (Settings > Network names). Owner only.
  getNetworkNames: () => req("GET", "/api/settings/network"),
  saveNetworkNames: (names) => req("POST", "/api/settings/network", { names }),
  installInfo: () => req("GET", "/api/settings/install"),

  // backups. Anyone may take one for their own team; only the owner may
  // restore or remove one. The team segment comes from the session server-side,
  // so nothing here needs to pass it.
  // usage. Scope is decided server-side from the session: a member always gets
  // their own team whatever is passed here.
  getUsage: (days, teamId) =>
    req("GET", `/api/usage?days=${days || 30}${teamId ? `&team=${encodeURIComponent(teamId)}` : ""}`),

  listBackups: () => req("GET", "/api/backups"),
  backupCase: (clientId, caseId) =>
    req("POST", `/api/backups/case/${clientId}/${caseId}`),
  backupClient: (clientId) => req("POST", `/api/backups/client/${clientId}`),
  backupTeam: () => req("POST", "/api/backups/team"),
  restoreBackup: (id) => req("POST", `/api/backups/${id}/restore`),
  deleteBackup: (id) => req("DELETE", `/api/backups/${id}`),
  // A plain link, not fetch: the browser handles the download and the session
  // cookie rides along with it.
  backupDownloadUrl: (id) => `/api/backups/${id}/download`,

  // deletes. `confirm` is the typed name — the server refuses without an exact
  // match, so it is a required argument here rather than an optional extra.
  deleteClient: (id, confirm) =>
    req("DELETE", `/api/clients/${id}?confirm=${encodeURIComponent(confirm)}`),
  deleteCase: (clientId, caseId, confirm) =>
    req("DELETE", `/api/clients/${clientId}/cases/${caseId}` +
                  `?confirm=${encodeURIComponent(confirm)}`),
  deleteTeam: (teamId, confirm) =>
    req("DELETE", `/api/teams/${teamId}?confirm=${encodeURIComponent(confirm)}`),
  deleteUser: (userId, confirm) =>
    req("DELETE", `/api/users/${userId}?confirm=${encodeURIComponent(confirm)}`),

  // advisors
  listAdvisors: () => req("GET", "/api/advisors"),
  createAdvisor: (d) => req("POST", "/api/advisors", d),
  deleteAdvisor: (id) => req("DELETE", `/api/advisors/${id}`),

  // clients
  // allTeams is honoured for an OWNER only — the server decides that, not this
  // call. Built with URLSearchParams because an advisor id with a & in it once
  // truncated the query and silently listed every client.
  listClients: (advisorId, allTeams) => {
    const q = new URLSearchParams();
    if (advisorId) q.set("advisor_id", advisorId);
    if (allTeams) q.set("all_teams", "true");
    const qs = q.toString();
    return req("GET", `/api/clients${qs ? `?${qs}` : ""}`);
  },
  getClient: (id) => req("GET", `/api/clients/${id}`),
  createClient: (d) => req("POST", "/api/clients", d),
  updateClient: (id, d) => req("PATCH", `/api/clients/${id}`, d),
  // deleteClient is defined above, with the confirmation argument.

  // cases
  listCases: (clientId) => req("GET", `/api/clients/${clientId}/cases`),
  getCase: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}`),
  createCase: (clientId, d) =>
    req("POST", `/api/clients/${clientId}/cases`, d),
  // deleteCase is defined above, with the confirmation argument. Two keys
  // with the same name is silent in an object literal — the last one wins,
  // so leaving these here would have sent every delete WITHOUT a
  // confirmation and the server would have refused all of them.

  // ccm
  getCCM: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/ccm`),
  saveCCM: (clientId, caseId, ccm) =>
    req("PUT", `/api/clients/${clientId}/cases/${caseId}/ccm`, { ccm }),

  // readiness review (comprehension pass B). The run itself is reviewStreamUrl
  // below — there is no second, blocking way to start one.
  getReview: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/review`),
  patchFinding: (clientId, caseId, findingId, patch) =>
    req("PATCH", `/api/clients/${clientId}/cases/${caseId}/review/findings/${findingId}`, patch),
  addFinding: (clientId, caseId, d) =>
    req("POST", `/api/clients/${clientId}/cases/${caseId}/review/findings`, d),
  // every review of a case, newest first, and one earlier review for reading
  listReviewRuns: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/review/runs`),
  getReviewRun: (clientId, caseId, runId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/review/runs/${encodeURIComponent(runId)}`),
  // The adviser's answers, returned in the Word file the queries were sent in.
  // Preview reads and matches without writing anything; apply records the answers
  // the person ticked.
  previewAnswers: async (clientId, caseId, file) => {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch(`${BASE}/api/clients/${clientId}/cases/${caseId}/review/answers/preview`, {
      method: "POST", body: fd, credentials: "include",
    });
    if (!res.ok) {
      const t = await res.text();
      let d = t; try { d = JSON.parse(t).detail ?? t; } catch { /* not JSON */ }
      throw new Error(typeof d === "string" ? d : `${res.status}`);
    }
    return res.json();
  },
  // Every open question of the case as one Word file, saved by the browser.
  downloadQuestions: async (clientId, caseId, only) => {
    const res = await fetch(`${BASE}/api/clients/${clientId}/cases/${caseId}/questions.docx${only ? `?only=${only}` : ""}`, { credentials: "include" });
    if (!res.ok) {
      const t = await res.text();
      let d = t; try { d = JSON.parse(t).detail ?? t; } catch { /* not JSON */ }
      throw new Error(typeof d === "string" ? d : `${res.status}`);
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await res.blob());
    a.download = "Questions for you.docx";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  },
  applyAnswers: (clientId, caseId, body) =>
    req("POST", `/api/clients/${clientId}/cases/${caseId}/review/answers/apply`, body),

  // the shared case space with an adviser (ParaIQ Advisor)
  getShare: (clientId, caseId, only) => req("GET", `/api/clients/${clientId}/cases/${caseId}/share` +
    (only === undefined ? "" : `?only=${encodeURIComponent(only)}`)),
  sendShare: (clientId, caseId, body) => req("POST", `/api/clients/${clientId}/cases/${caseId}/share/send`, body),
  autoShare: (clientId, caseId, body) => req("PUT", `/api/clients/${clientId}/cases/${caseId}/share/auto`, body),
  stopShare: (clientId, caseId) => req("DELETE", `/api/clients/${clientId}/cases/${caseId}/share`),
  syncShare: (clientId, caseId) => req("POST", `/api/clients/${clientId}/cases/${caseId}/share/sync`),
  addShared: (clientId, caseId, fileId) =>
    req("POST", `/api/clients/${clientId}/cases/${caseId}/share/received/${fileId}/add`),
  inviteAdviser: (body) => req("POST", "/api/adviser-share/invite", body),
  getSharing: () => req("GET", "/api/adviser-share"),
  syncSharing: () => req("POST", "/api/adviser-share/sync"),
  confirmAdviser: (peer) => req("POST", "/api/adviser-share/confirm", { peer }),
  removeAdviser: (peer) => req("POST", "/api/adviser-share/remove", { peer }),

  // what a record of advice stands on
  roaInputs: (caseId) => req("GET", `/api/roa/cases/${caseId}`),
  addRoaDocument: async (caseId, { document, kind, dated }) => {
    const fd = new FormData();
    Object.entries({ document, kind, dated }).forEach(([k, v]) => fd.append(k, v));
    const res = await fetch(`${BASE}/api/roa/cases/${caseId}/documents`, { method: "POST", body: fd, credentials: "include" });
    if (!res.ok) throw new Error(await errorText(res));
    return res.json();
  },
  enterRoaAdvice: (caseId, body) => req("POST", `/api/roa/cases/${caseId}/entered`, body),
  removeRoaDocument: (caseId, docId) => req("DELETE", `/api/roa/cases/${caseId}/documents/${docId}`),
  setRoaCheck: (caseId, body) => req("PUT", `/api/roa/cases/${caseId}/check`, body),

  // a record of advice case made from the case the advice was written on
  makeRoaCase: (caseId, body) => req("POST", `/api/roa/cases/${caseId}/record-of-advice-case`, body),
  issued: (caseId) => req("GET", `/api/roa/cases/${caseId}/issued`),
  addIssued: async (caseId, { document, kind, dated }) => {
    const fd = new FormData();
    Object.entries({ document, kind, dated }).forEach(([k, v]) => fd.append(k, v));
    const res = await fetch(`${BASE}/api/roa/cases/${caseId}/issued`, { method: "POST", body: fd, credentials: "include" });
    if (!res.ok) throw new Error(await errorText(res));
    return res.json();
  },
  removeIssued: (caseId, issueId) => req("DELETE", `/api/roa/cases/${caseId}/issued/${issueId}`),
  roaChanges: (caseId) => req("GET", `/api/roa/cases/${caseId}/changes`),
  markIssued: (draftId, dated) => req("POST", `/api/drafting/drafts/${draftId}/issued`, { dated }),
  getReasons: (caseId) => req("GET", `/api/drafting/cases/${caseId}/reasons`),
  runReasons: (caseId, body) => req("POST", `/api/drafting/cases/${caseId}/reasons`, body),
  acceptReason: (caseId, id, text) => req("PUT", `/api/drafting/cases/${caseId}/reasons/${id}`, { text }),

  // chat area
  listChats: () => req("GET", "/api/chat/sessions"),
  createChat: (d) => req("POST", "/api/chat/sessions", d),
  getChat: (chatId) => req("GET", `/api/chat/sessions/${chatId}`),
  patchChat: (chatId, d) => req("PATCH", `/api/chat/sessions/${chatId}`, d),
  deleteChat: (chatId) => req("DELETE", `/api/chat/sessions/${chatId}`),
  listChatCases: () => req("GET", "/api/chat/cases"),
  chatContext: (chatId) => req("GET", `/api/chat/sessions/${chatId}/context`),
  truncateChat: (chatId, keep) =>
    req("POST", `/api/chat/sessions/${chatId}/truncate`, { keep }),
  diagnoseChat: (chatId) => req("POST", `/api/chat/sessions/${chatId}/diagnose`),
  // a diagram/chart the model wrote badly: one syntax-only repair from the chat's own model
  // (a candidate only -- the screen checks it), and storing what the screen accepted
  repairFigure: (chatId, d) => req("POST", `/api/chat/sessions/${chatId}/figure/repair`, d),
  commitFigure: (chatId, d) => req("POST", `/api/chat/sessions/${chatId}/figure/commit`, d),
  // streaming send — returns the fetch Response; caller reads the SSE body
  sendChat: (chatId, message, modelId) =>
    fetch(`${BASE}/api/chat/sessions/${chatId}/send`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, model_id: modelId || null }),
    }),

  // extraction
  listUploads: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/uploads`),
  // An upload the server refuses (a program, a file over the size limit) says why
  // in a sentence; show that sentence rather than the raw JSON around it.
  uploadFiles: async (clientId, caseId, fileList) => {
    const fd = new FormData();
    for (const f of fileList) fd.append("files", f);
    const res = await fetch(`${BASE}/api/clients/${clientId}/cases/${caseId}/upload`, {
      method: "POST", body: fd,
    });
    if (!res.ok) throw new Error(await errorText(res));
    return res.json();
  },
  // One file per request, so a long upload can be stopped between files and the
  // request in flight can be aborted. `signal` is an AbortController's.
  uploadOne: async (clientId, caseId, file, signal) => {
    const fd = new FormData();
    fd.append("files", file);
    const res = await fetch(`${BASE}/api/clients/${clientId}/cases/${caseId}/upload`, {
      method: "POST", body: fd, credentials: "include", signal,
    });
    if (!res.ok) throw new Error(await errorText(res));
    return res.json();
  },
  runExtraction: async (clientId, caseId, modelId) => {
    const fd = new FormData();
    fd.append("model_id", modelId);
    const res = await fetch(`${BASE}/api/clients/${clientId}/cases/${caseId}/extract`, {
      method: "POST", body: fd,
    });
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  },
  getExtraction: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/extraction`),


  // prefer "draft" loads the newer extraction instead of the saved picture
  getVerifySource: (clientId, caseId, prefer) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/verify-source${prefer ? `?prefer=${prefer}` : ""}`),

  deleteUpload: (clientId, caseId, filename) =>
    req("DELETE", `/api/clients/${clientId}/cases/${caseId}/uploads/${encodeURIComponent(filename)}`),
  clearUploads: (clientId, caseId) =>
    req("DELETE", `/api/clients/${clientId}/cases/${caseId}/uploads`),
  prepareDocs: (clientId, caseId) =>
    req("POST", `/api/clients/${clientId}/cases/${caseId}/prepare`),
  // Streaming prepare — the GET IS the conversion, so it is opened exactly
  // once per press and closed on the terminator. See Extraction.jsx.
  // mode "add" (the default) converts only what is new, changed or failed and
  // carries the rest over; "redo" converts everything again. runId lets the
  // run be cancelled — see cancelRun.
  prepareStreamUrl: (clientId, caseId, opts = {}) => {
    const q = new URLSearchParams();
    if (opts.mode) q.set("mode", opts.mode);
    if (opts.runId) q.set("run_id", opts.runId);
    const qs = q.toString();
    return `${BASE}/api/clients/${clientId}/cases/${caseId}/prepare/stream${qs ? `?${qs}` : ""}`;
  },
  // Removes ONE prepared document from the app (and the app's stored copy of
  // it). The adviser's own original is never touched.
  deletePrepared: (clientId, caseId, id) =>
    req("DELETE", `/api/clients/${clientId}/cases/${caseId}/prepared?id=${encodeURIComponent(id)}`),
  // The cases worked on most recently, newest first.
  recentCases: (limit = 5, allTeams = false) =>
    req("GET", `/api/recent-cases?limit=${limit}${allTeams ? "&all_teams=true" : ""}`),
  // Same relative BASE as every other call. Extraction.jsx used to build this
  // URL itself with a hardcoded "http://localhost:8000" fallback, which only
  // worked when the app happened to be served on port 8000 (live) and failed
  // with "Stream connection lost" anywhere else (demo on 8001, another PC).
  // mode: "fresh" builds a new picture from the selected documents (as always);
  // "add" reads the selected documents together with the existing picture and
  // returns one complete picture.
  // instruction: the adviser's own note for this run, optional (at most
  // RUN_MESSAGE_MAX characters — the server checks again).
  extractStreamUrl: (clientId, caseId, runId, mode, instruction) =>
    `${BASE}/api/clients/${clientId}/cases/${caseId}/extract-stream`
    + `?run_id=${encodeURIComponent(runId)}`
    + (mode === "add" ? "&mode=add" : "")
    + (instruction && instruction.trim() ? `&instruction=${encodeURIComponent(instruction.trim())}` : ""),
  listExtractionRuns: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/extraction/runs`),
  getExtractionRun: (clientId, caseId, runId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/extraction/runs/${encodeURIComponent(runId)}`),
  getPrepared: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/prepare`),

  // which prepared documents this case will send to the model. The server is
  // the authority — extraction filters against what is stored here, not against
  // anything the browser holds.
  // A run id names the job so it can actually be stopped. Aborting a fetch or
  // closing an EventSource only stops the browser listening — the server keeps
  // generating and the firm keeps paying. crypto.randomUUID is available in
  // every browser this app supports.
  // compliance reviews
  listComplianceReviews: (q = {}) => req("GET", `/api/compliance/reviews?${new URLSearchParams(q)}`),
  complianceMaterial: (client, kase) => req("GET", `/api/compliance/material?${new URLSearchParams({ client, case: kase })}`),
  createComplianceReview: async ({ client, kase, document, files, mode, supplied, caseDocuments, usePicture }) => {
    const fd = new FormData();
    Object.entries({ client, case: kase, document, mode, supplied, use_picture: usePicture }).forEach(([k, v]) => fd.append(k, v));
    files.forEach((f) => fd.append("files", f));
    caseDocuments.forEach((id) => fd.append("case_documents", id));
    const res = await fetch(`${BASE}/api/compliance/reviews`, { method: "POST", body: fd, credentials: "include" });
    if (!res.ok) throw new Error(await errorText(res));
    return res.json();
  },
  getComplianceReview: (id) => req("GET", `/api/compliance/reviews/${id}`),
  runComplianceReview: (id) => req("POST", `/api/compliance/reviews/${id}/run`),
  stopComplianceReview: (id) => req("POST", `/api/compliance/reviews/${id}/stop`),
  deleteComplianceReview: (id) => req("DELETE", `/api/compliance/reviews/${id}`),
  complianceFileUrl: (id, doc) => `${BASE}/api/compliance/reviews/${id}/files/${doc}`,
  acknowledgeFinding: (id, body) => req("POST", `/api/compliance/reviews/${id}/acknowledgements`, body),
  chooseSuggestion: (id, body) => req("POST", `/api/compliance/reviews/${id}/suggestions`, body),
  answerCompliance: (id, key, parts) => req("POST", `/api/compliance/reviews/${id}/answers`, { key, parts }),
  practiceAnswers: (cid) => req("GET", `/api/compliance/practice-answers?client_id=${encodeURIComponent(cid)}`),
  removePracticeAnswer: (cid, key) => req("DELETE", `/api/compliance/practice-answers/${encodeURIComponent(key)}?client_id=${encodeURIComponent(cid)}`),
  withdrawAcknowledgement: (id, ack) => req("DELETE", `/api/compliance/reviews/${id}/acknowledgements/${ack}`),

  // the SoA and RoA section
  listDrafts: (q = {}) => req("GET", `/api/drafting/drafts?${new URLSearchParams(q)}`),
  draftSetup: (caseId) => req("GET", `/api/drafting/cases/${caseId}`),
  savePlan: (caseId, plan) => req("PUT", `/api/drafting/cases/${caseId}/plan`, plan),
  getStrategy: (caseId) => req("GET", `/api/drafting/cases/${caseId}/strategy`),
  runStrategy: (caseId, chatIds, kind) => req("POST", `/api/drafting/cases/${caseId}/strategy`, { chat_ids: chatIds, kind }),
  stopStrategy: (caseId) => req("POST", `/api/drafting/cases/${caseId}/strategy/stop`),
  createDraft: (body) => req("POST", "/api/drafting/drafts", body),
  getDraft: (id) => req("GET", `/api/drafting/drafts/${id}`),
  rewriteDraft: (id) => req("POST", `/api/drafting/drafts/${id}/run`),
  stopDraft: (id) => req("POST", `/api/drafting/drafts/${id}/stop`),
  deleteDraft: (id) => req("DELETE", `/api/drafting/drafts/${id}`),
  restoreSetAside: (caseId, title) => req("POST", `/api/drafting/cases/${caseId}/set-aside/restore`, { title }),
  patchDraftIssue: (id, issue, body) => req("PATCH", `/api/drafting/drafts/${id}/issues/${issue}`, body),
  prepareDraftFixes: (id, matters, apply = false) => req("POST", `/api/drafting/drafts/${id}/prepare`, { matters, apply }),
  getStrategyCheck: (caseId) => req("GET", `/api/drafting/cases/${caseId}/strategy/check`),
  runStrategyCheck: (caseId) => req("POST", `/api/drafting/cases/${caseId}/strategy/check`, {}),
  answerStrategyCheck: (caseId, q, answer) => req("PUT", `/api/drafting/cases/${caseId}/strategy/check/${q}`, { answer }),
  applyDraftFixes: (id, ids) => req("POST", `/api/drafting/drafts/${id}/apply`, { ids }),
  addDraftComment: (id, body) => req("POST", `/api/drafting/drafts/${id}/comments`, body),
  changeDraftComment: (id, comment, text) => req("PUT", `/api/drafting/drafts/${id}/comments/${comment}`, { text }),
  editDraft: (id, text) => req("PUT", `/api/drafting/drafts/${id}/document`, { text }),
  undoDraft: (id) => req("POST", `/api/drafting/drafts/${id}/undo`),
  checkDraftCompliance: (id, instructions = "") => req("POST", `/api/drafting/drafts/${id}/compliance`, { instructions }),
  getComplianceDocument: (id) => req("GET", `/api/compliance/reviews/${id}/document`),

  newRunId: () => (crypto.randomUUID ? crypto.randomUUID()
                                     : String(Date.now()) + Math.random()),
  cancelRun: (runId) => req("POST", `/api/chat/runs/${runId}/cancel`),
  // The desktop pets (0.7.17): the settings and what is running now. Changing the settings
  // is allowed only from the PC the app is installed on (the server says 403 otherwise).
  petsState: () => req("GET", "/api/pets/state"),
  petsClick: (since) => req("GET", `/api/pets/click?since=${since}`),
  petsSetPrefs: (patch) => req("PUT", "/api/pets/prefs", patch),

  reviewStreamUrl: (clientId, caseId, modelId, effort, runId, instruction) => {
    const q = new URLSearchParams({ model_id: modelId || "" });
    if (effort) q.set("reasoning_effort", effort);
    if (runId) q.set("run_id", runId);
    if (instruction && instruction.trim()) q.set("instruction", instruction.trim());
    return `${BASE}/api/clients/${clientId}/cases/${caseId}/review/stream?${q}`;
  },

  getSelection: (clientId, caseId) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/selection`),
  saveSelection: (clientId, caseId, selected) =>
    req("PUT", `/api/clients/${clientId}/cases/${caseId}/selection`, { selected }),

  // URL of one prepared document, in the rendered form the model receives.
  // A plain URL rather than a fetch: the browser streams it straight into an
  // <iframe>/<img>, so a large PDF never passes through JS memory.
  previewUrl: (clientId, caseId, id) =>
    `${BASE}/api/clients/${clientId}/cases/${caseId}/preview?id=${encodeURIComponent(id)}`,

  // The structural preview for a spreadsheet prepared as a Markdown grid
  // (kind "sheet"): the same grid data, read back from what prepare already
  // wrote — never re-read from the original Excel file. See Extraction.jsx.
  previewGrid: (clientId, caseId, id) =>
    req("GET", `/api/clients/${clientId}/cases/${caseId}/preview-grid?id=${encodeURIComponent(id)}`),

  // models — availability is verified against each provider's live catalog
  listModels: (visionOnly, includeUnavailable, refresh) => {
    const q = new URLSearchParams();
    if (visionOnly) q.set("vision_only", "true");
    if (includeUnavailable) q.set("include_unavailable", "true");
    if (refresh) q.set("refresh", "true");
    const qs = q.toString();
    return req("GET", `/api/models${qs ? `?${qs}` : ""}`);
  },
};
