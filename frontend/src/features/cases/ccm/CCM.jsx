import { useEffect, useMemo, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import { api } from "../../../api/client";
import { money } from "../format";
import TablesPanel from "../TablesPanel";
import { tablesOf, tableByDoc } from "../tables";
import SupportingPanel from "../SupportingPanel";
import { supplementsOf } from "../supplements";
import "./ccm.css";
import { docName, narrativeKind, narrativeText } from "../record";
import { Cites, DocFilter } from "../SourceList";
import { groupValues, inDoc, paramCites, sourcesOf } from "../cites";

/* The saved, versioned client record — read-only by design. Editing happens at
   the Verify gate; this page is what the SoA is written FROM, shown as it is
   actually stored, including the v2.0 fields (canonical_ref, derived values,
   structured goal reading) so nothing the comprehension pass produced is
   invisible here. */

const STATUS = {
  established: { label: "Established", cls: "badge-green" },
  not_disclosed: { label: "Not disclosed", cls: "badge-amber" },
  not_held: { label: "Not held", cls: "badge-gray" },
  conflicted: { label: "Conflicted", cls: "badge-red" },
  derived: { label: "Derived", cls: "badge-blue" },
  unknown: { label: "Unknown", cls: "badge-amber" },
};

function fmt(p) {
  if (p.value === null || p.value === undefined || p.value === "") return "—";
  if (p.unit === "AUD") return money(p.value);
  if (p.unit === "percent") return `${p.value}%`;
  return String(p.value);
}

export default function CCM() {
  const { clientId, caseId } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState(null);
  const [focusTable, setFocusTable] = useState(null);
  const [doc, setDoc] = useState("");
  const nav = useNavigate();

  useEffect(() => {
    api.getCCM(clientId, caseId)
      .then((d) => { setData(d); setTab(d.ccm?.areas?.[0]?.area_id || "subjects"); })
      .catch((e) => setError(String(e.message || e)));
  }, [clientId, caseId]);

  const ccm = data?.ccm;

  const stats = useMemo(() => {
    if (!ccm) return null;
    let total = 0, established = 0, open = 0;
    for (const a of ccm.areas || []) {
      for (const p of a.parameters || []) {
        total++;
        if (p.status === "established") established++;
        else open++;
      }
    }
    return { total, established, open };
  }, [ccm]);

  if (error) return <div className="empty">{error}</div>;
  if (!data) return <div className="empty">Loading the saved record…</div>;
  if (!ccm)
    return (
      <div className="empty">
        No approved CCM for this case yet.{" "}
        <Link to={`/clients/${clientId}/cases/${caseId}/verify`}>Go to Verify →</Link>
      </div>
    );

  const from = inDoc(ccm, doc);
  const narratives = (ccm.narratives || []).filter(from.narrative);
  const observations = (ccm.observations || []).filter(from.observation);

  const tabs = [
    ...(ccm.areas || []).map((a) => ({ key: a.area_id, label: a.label || a.area_id, count: (a.parameters || []).filter(from.param).length })),
    { key: "subjects", label: "Subjects", count: (ccm.subjects || []).length },
    { key: "narratives", label: "Goals & narratives", count: narratives.length },
    { key: "observations", label: "Observations", count: observations.length },
    { key: "documents", label: "Documents", count: (ccm.documents || []).length },
    ...(tablesOf(ccm).length ? [{ key: "tables", label: "Tables", count: tablesOf(ccm).length }] : []),
    ...(supplementsOf(ccm).length ? [{ key: "supporting", label: "Supporting material",
      count: supplementsOf(ccm).filter((e) => e.included && (!doc || e.doc_id === doc)).length }] : []),
  ];
  const tablesByDoc = tableByDoc(ccm);

  const area = (ccm.areas || []).find((a) => a.area_id === tab);

  return (
    <>
      <div className="crumb">
        <Link to={`/clients/${clientId}/cases/${caseId}`}>← Back to case pipeline</Link>
      </div>

      <div className="page-head">
        <div>
          <h2 className="page-title">Client information</h2>
          <p className="page-sub">
            CCM v{data.version} · the saved record · read-only — edits happen at Verify
          </p>
        </div>
        <div className="spacer" />
        <button className="btn" onClick={() => nav(`/clients/${clientId}/cases/${caseId}/verify`)}>
          Edit at Verify
        </button>
        <button className="btn btn-primary" onClick={() => nav(`/chat?case=${caseId}`)}>
          Open in chat →
        </button>
      </div>

      {stats && (
        <div className="ccm-stats">
          <div className="card stat"><span className="stat-label">PARAMETERS</span><span className="stat-value">{stats.total}</span></div>
          <div className="card stat"><span className="stat-label">ESTABLISHED</span><span className="stat-value tone-green">{stats.established}</span></div>
          <div className="card stat"><span className="stat-label">OPEN</span><span className="stat-value tone-amber">{stats.open}</span></div>
          <div className="card stat"><span className="stat-label">DOCUMENTS</span><span className="stat-value">{(ccm.documents || []).length}</span></div>
        </div>
      )}

      <DocFilter ccm={ccm} value={doc} onChange={setDoc} />

      <div className="ccm-tabs">
        {tabs.map((t) => (
          <button key={t.key}
            className={"ccm-tab" + (tab === t.key ? " active" : "")}
            onClick={() => setTab(t.key)}>
            {t.label}<span className="ccm-tabcount">{t.count}</span>
          </button>
        ))}
      </div>

      <div className="card ccm-panel">
        {area && (
          <div className="ccm-params">
            {(area.parameters || []).filter(from.param).map((p) => {
              const st = STATUS[p.status] || STATUS.unknown;
              return (
                <div key={p.param_id} className="ccm-param">
                  <div className="ccm-param-main">
                    <div className="ccm-param-label">
                      {p.label}
                      {p.canonical_ref && <span className="ccm-canon">{p.canonical_ref}</span>}
                      {p.derived && <span className="ccm-derived">derived</span>}
                    </div>
                    {p.derived_from && (
                      <div className="ccm-param-sub">from: {p.derived_from}</div>
                    )}
                    {p.as_at && <div className="ccm-param-sub">as at: {p.as_at}</div>}
                    <Cites ccm={ccm} cites={paramCites(p)} />
                    {(() => {
                      const seen = new Set();
                      const ids = [...(p.provenance || []).map((pr) => pr.doc_id),
                                   ...((p.conflict?.values || []).map((v) => v.doc_id))];
                      const ts = ids.map((d) => tablesByDoc[d]).filter((t) => t && !seen.has(t.table_id) && seen.add(t.table_id));
                      return ts.map((t) => (
                        <button key={t.table_id} className="prow-tablelink"
                          onClick={() => { setTab("tables"); setFocusTable(t.table_id); }}>
                          ▦ Full table: {t.name}
                        </button>
                      ));
                    })()}
                    {p.conflict && (
                      <div className="ccm-conflict">
                        {groupValues(p.conflict.values).map((v, i) => (
                          <span key={i} className={p.conflict.resolution === v.value ? "chosen" : ""}>
                            {String(v.value)} <em>({v.docs.map((d) => docName(ccm, d)).join(", ")})</em>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="ccm-param-value">{fmt(p)}</div>
                  <span className={`badge ${st.cls}`}>{st.label}</span>
                </div>
              );
            })}
            {(area.parameters || []).filter(from.param).length === 0 && (
              <div className="muted">{doc ? "Nothing in this area comes from that document." : "No parameters recorded in this area."}</div>
            )}
          </div>
        )}

        {tab === "subjects" && (
          <div className="ccm-list">
            {(ccm.subjects || []).map((s) => (
              <div key={s.subject_id} className="ccm-listitem">
                <strong>{s.name}</strong>
                <span className="muted"> · {s.role || "subject"}{s.date_of_birth ? ` · DOB ${s.date_of_birth}` : ""}</span>
              </div>
            ))}
          </div>
        )}

        {tab === "narratives" && (
          <div className="ccm-list">
            {narratives.map((n) => (
              <div key={n.narrative_id} className="ccm-listitem">
                <div className="ccm-narrtype">{narrativeKind(n)}</div>
                <div className="ccm-narrtext">{narrativeText(n)}</div>
                {n.structured && (
                  <div className="ccm-structured">
                    {Object.entries(n.structured).map(([k, v]) => (
                      v != null && v !== "" && typeof v !== "object" ? (
                        <span key={k}><em>{k.replace(/_/g, " ")}:</em> {String(v)}</span>
                      ) : null
                    ))}
                  </div>
                )}
                <Cites ccm={ccm} cites={sourcesOf(n)} />
              </div>
            ))}
            {narratives.length === 0 && <div className="muted">{doc ? "None of the goals or notes come from that document." : "No goals or notes recorded."}</div>}
          </div>
        )}

        {tab === "observations" && (
          <div className="ccm-list">
            {observations.map((o) => (
              <div key={o.observation_id} className="ccm-listitem">
                <div className="ccm-narrtext">{o.text || o.note}</div>
                {o.kind && <span className="badge badge-gray">{o.kind}</span>}
              </div>
            ))}
            {observations.length === 0 && <div className="muted">{doc ? "No observation is about that document." : "No observations recorded."}</div>}
          </div>
        )}

        {tab === "supporting" && (
          <SupportingPanel ccm={ccm} meta={data.tables_meta} doc={doc} clientId={clientId} caseId={caseId} />
        )}

        {tab === "tables" && (
          <TablesPanel ccm={ccm} meta={data.tables_meta} focusId={focusTable}
            onOpenParam={(p) => setTab(p.area_id)} />
        )}

        {tab === "documents" && (
          <div className="ccm-list">
            {(ccm.documents || []).map((d) => (
              <div key={d.doc_id} className="ccm-listitem">
                <strong>{d.doc_id}</strong>
                <span className="muted"> · {d.filename || d.title || "—"}{d.doc_type ? ` · ${d.doc_type}` : ""}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
