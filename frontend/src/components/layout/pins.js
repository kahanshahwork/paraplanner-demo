// What can be pinned to the side bar, and what each pin lists.
// Only kinds and ids are remembered on this computer: names are read again from
// the app each time, so no client name is left in the browser's storage.
import { useCallback, useEffect, useState } from "react";
import { Briefcase, History, PenLine, ShieldCheck, User, UserRound, Users } from "lucide-react";
import { api } from "../../api/client";
import { KIND } from "../../features/draft/drafting";

export const LISTS = {
  clients: { label: "Clients", icon: User },
  advisors: { label: "Advisors", icon: Users },
  drafts: { label: "SoA and RoA", short: "Advice", icon: PenLine },
  compliance: { label: "Compliance", short: "Check", icon: ShieldCheck },
  recent: { label: "Recent cases", short: "Recent", icon: History },
};
export const SUB_ICON = { client: UserRound, advisor: Users, case: Briefcase };

const clientRow = (c, advisors) => ({
  key: c.client_id, title: c.display_name, sub: advisors?.find((a) => a.advisor_id === c.advisor_id)?.name || "",
  to: `/clients/${c.client_id}`, pin: `client:${c.client_id}`,
});
const caseRow = (clientId, c, sub) => ({
  key: c.case_id, title: c.name || c.case_name, sub, to: `/clients/${clientId}/cases/${c.case_id}`,
  pin: `case:${clientId}:${c.case_id}`,
});

/** The heading and rows behind one pin. */
export async function read(id, isOwner) {
  const [kind, a, b] = id.split(":");
  if (kind === "clients") {
    const [clients, advisors] = await Promise.all([api.listClients(undefined, isOwner), api.listAdvisors()]);
    return { title: "Clients", to: "/clients", rows: clients.map((c) => clientRow(c, advisors)) };
  }
  if (kind === "advisors") {
    const advisors = await api.listAdvisors();
    return { title: "Advisors", to: "/advisors", rows: advisors.map((x) => ({
      key: x.advisor_id, title: x.name, sub: x.email || "", to: `/clients?advisor=${x.advisor_id}`, pin: `advisor:${x.advisor_id}` })) };
  }
  if (kind === "drafts") {
    const { drafts } = await api.listDrafts();
    return { title: "SoA and RoA", to: "/drafts", rows: drafts.map((d) => ({
      key: d.draft_id, title: d.client_name, sub: `${KIND[d.kind]} · ${d.case_name}`, to: `/drafts/${d.draft_id}` })) };
  }
  if (kind === "compliance") {
    const { reviews } = await api.listComplianceReviews();
    return { title: "Compliance", to: "/compliance", rows: reviews.map((r) => ({
      key: r.review_id, title: r.client_name, sub: r.document, to: `/compliance/${r.review_id}` })) };
  }
  if (kind === "recent") {
    const { cases } = await api.recentCases(15, isOwner);
    return { title: "Recent cases", to: "/", rows: (cases || []).map((c) => caseRow(c.client_id, { case_id: c.case_id, name: c.client_name }, c.case_name)) };
  }
  if (kind === "advisor") {
    const [advisors, clients] = await Promise.all([api.listAdvisors(), api.listClients(a, isOwner)]);
    const who = advisors.find((x) => x.advisor_id === a);
    return { title: who?.name || "Advisor", to: `/clients?advisor=${a}`, gone: !who, rows: clients.map((c) => clientRow(c, advisors)) };
  }
  const [client, cases] = await Promise.all([api.getClient(a), api.listCases(a)]);
  if (kind === "client") {
    return { title: client.display_name, to: `/clients/${a}`, rows: cases.map((c) => caseRow(a, c, c.year || "")) };
  }
  const one = cases.find((c) => c.case_id === b);
  return { title: `${client.display_name}: ${one?.name || "case"}`, to: `/clients/${a}/cases/${b}`, gone: !one, rows: [] };
}

const STORE = (who) => `pp.pins.${who}`;

export function usePins(who) {
  const [pins, setPins] = useState(() => {
    try {
      const kept = JSON.parse(localStorage.getItem(STORE(who)));
      if (Array.isArray(kept)) return kept.filter((p) => typeof p === "string");
    } catch { /* nothing kept yet */ }
    return ["clients", "drafts", "recent"];
  });
  useEffect(() => {
    try { localStorage.setItem(STORE(who), JSON.stringify(pins)); } catch { /* a private window: not remembered */ }
  }, [who, pins]);
  const toggle = useCallback((id) => setPins((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id])), []);
  return [pins, toggle];
}
