import React, { useEffect, useState } from "react";
import ReactiveBackground from "./components/ReactiveBackground.jsx";

const API_BASE = "http://localhost:8080";

const GLASS_CARD =
  "rounded-xl border border-white/10 bg-[#111722]/68 shadow-2xl backdrop-blur-md";

const STATUS_BADGE = {
  healthy: "border-emerald-500/30 bg-emerald-500/15 text-emerald-400",
  degraded: "border-amber-500/30 bg-amber-500/15 text-amber-400",
  down: "border-rose-500/30 bg-rose-500/15 text-rose-400",
  resolved: "border-emerald-500/30 bg-emerald-500/15 text-emerald-400",
  awaiting_approval: "border-amber-500/30 bg-amber-500/15 text-amber-400",
  escalated: "border-rose-500/30 bg-rose-500/15 text-rose-400",
  remediating: "border-sky-500/30 bg-sky-500/15 text-sky-400",
  verifying: "border-slate-500/30 bg-slate-500/15 text-slate-300",
  open: "border-slate-500/30 bg-slate-500/15 text-slate-300",
};

const CHAOS_SCENARIOS = [
  {
    id: "cpu_burn",
    label: "CPU Burn",
    style: "border border-amber-500/30 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25",
  },
  {
    id: "memory_leak",
    label: "Memory Leak",
    style: "border border-amber-500/30 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25",
  },
  {
    id: "latency",
    label: "Latency (2.5s)",
    style: "border border-amber-500/30 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25",
  },
  {
    id: "crash",
    label: "Crash Orders API",
    style: "border border-rose-500/30 bg-rose-500/15 text-rose-300 hover:bg-rose-500/25",
  },
  {
    id: "bad_deploy",
    label: "Bad Deploy v2",
    style: "border border-rose-500/30 bg-rose-500/15 text-rose-300 hover:bg-rose-500/25",
  },
  {
    id: "reset",
    label: "Reset Stack",
    style: "border border-white/15 bg-slate-800/80 text-slate-200 hover:bg-slate-700/80",
  },
];

function ServiceCard({ name, metric }) {
  const status = metric?.status || "unknown";
  const badgeClass =
    STATUS_BADGE[status] || "border-white/10 bg-slate-800/70 text-slate-400";
  const cpu = metric?.cpu_percent ?? 0;
  const mem = metric?.memory_mb ?? 0;
  const memLimit = metric?.memory_limit_mb ?? 0;
  const memPct = memLimit > 0 ? Math.min(100, (mem / memLimit) * 100) : 0;
  const latency = metric?.latency_ms ?? 0;

  return (
    <div className={`${GLASS_CARD} p-4`}>
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-100">{name}</h3>
        <span
          className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${badgeClass}`}
        >
          {status}
        </span>
      </div>

      <div className="mt-3 space-y-2.5 text-xs text-slate-400">
        <div>
          <div className="flex justify-between">
            <span>CPU</span>
            <span className="font-mono tabular-nums font-medium text-white">
              {cpu.toFixed(1)}%
            </span>
          </div>
          <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-800/90">
            <div
              className={`h-full transition-all duration-300 ${
                cpu > 80 ? "bg-rose-400" : "bg-emerald-400"
              }`}
              style={{ width: `${Math.min(100, cpu)}%` }}
            />
          </div>
        </div>

        <div>
          <div className="flex justify-between">
            <span>Memory</span>
            <span className="font-mono tabular-nums font-medium text-white">
              {mem.toFixed(1)} / {memLimit.toFixed(0)} MB
            </span>
          </div>
          <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-800/90">
            <div
              className={`h-full transition-all duration-300 ${
                memPct > 80 ? "bg-amber-400" : "bg-emerald-400"
              }`}
              style={{ width: `${memPct}%` }}
            />
          </div>
        </div>

        <div className="flex justify-between pt-0.5">
          <span>Latency</span>
          <span className="font-mono tabular-nums font-medium text-white">
            {latency.toFixed(1)} ms
          </span>
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [statusData, setStatusData] = useState({
    services: {},
    active_incident_count: 0,
  });
  const [incidents, setIncidents] = useState([]);
  const [selectedIncidentId, setSelectedIncidentId] = useState(null);
  const [reportModal, setReportModal] = useState(null);
  const [copied, setCopied] = useState(false);
  const [chaosBanner, setChaosBanner] = useState("");
  const [busyAction, setBusyAction] = useState(false);

  const fetchAll = async () => {
    try {
      const [statusRes, incRes] = await Promise.all([
        fetch(`${API_BASE}/api/status`),
        fetch(`${API_BASE}/api/incidents`),
      ]);
      if (statusRes.ok) {
        setStatusData(await statusRes.json());
      }
      if (incRes.ok) {
        const incJson = await incRes.json();
        const list = incJson.incidents || [];
        setIncidents(list);
        if (!selectedIncidentId && list.length > 0) {
          setSelectedIncidentId(list[0].incident_id);
        }
      }
    } catch {
      // Control plane may be starting up
    }
  };

  useEffect(() => {
    fetchAll();
    const timer = setInterval(fetchAll, 2000);
    return () => clearInterval(timer);
  }, []);

  const triggerChaos = async (scenario) => {
    setBusyAction(true);
    setChaosBanner(`Triggering ${scenario}...`);
    try {
      const res = await fetch(`${API_BASE}/api/chaos/${scenario}`, {
        method: "POST",
      });
      const data = await res.json();
      setChaosBanner(
        res.ok
          ? `Chaos '${scenario}' triggered successfully.`
          : `Chaos failed: ${data.detail || "unknown error"}`
      );
      await fetchAll();
    } catch (err) {
      setChaosBanner(`Chaos request error: ${err.message}`);
    } finally {
      setBusyAction(false);
    }
  };

  const handleDecision = async (incidentId, decision) => {
    setBusyAction(true);
    try {
      await fetch(`${API_BASE}/api/incidents/${incidentId}/${decision}`, {
        method: "POST",
      });
      await fetchAll();
    } finally {
      setBusyAction(false);
    }
  };

  const openReport = async (incidentId) => {
    const res = await fetch(`${API_BASE}/api/incidents/${incidentId}/report`);
    if (res.ok) {
      setReportModal(await res.json());
      setCopied(false);
    }
  };

  const copyMarkdown = async () => {
    if (!reportModal?.markdown) return;
    await navigator.clipboard.writeText(reportModal.markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const services = statusData.services || {};
  const serviceValues = Object.values(services).filter(Boolean);
  const systemState = serviceValues.some((s) => s.status === "down")
    ? "critical"
    : serviceValues.some((s) => s.status === "degraded") ||
      (statusData.active_incident_count ?? 0) > 0
    ? "degraded"
    : "healthy";

  const activeIncident =
    incidents.find((i) => i.incident_id === selectedIncidentId) || incidents[0] || null;
  const rca = activeIncident?.rca || null;
  const policyEntry = (activeIncident?.audit_trail || []).find(
    (e) => e.step === "policy_check"
  );
  const needsApproval =
    activeIncident &&
    (activeIncident.status === "awaiting_approval" ||
      activeIncident.status === "escalated");

  return (
    <div className="relative min-h-screen text-slate-100 p-6">
      <ReactiveBackground systemState={systemState} />
      <div className="mx-auto max-w-7xl space-y-6">
        {/* Header */}
        <header className={`${GLASS_CARD} flex flex-wrap items-center justify-between gap-4 px-5 py-4`}>
          <div>
            <div className="flex items-center gap-2.5">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  systemState === "critical"
                    ? "bg-rose-400"
                    : systemState === "degraded"
                    ? "bg-amber-400"
                    : "bg-emerald-400"
                }`}
              />
              <h1 className="text-lg font-semibold tracking-tight text-slate-100">
                Project Sentinel — Autonomous Operations Command Center
              </h1>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Live telemetry polling (2s) • Z-score / EWMA detection • Gemini 2.5 Flash RCA • Safeguard-gated remediation
            </p>
          </div>
          <div className="flex items-center gap-3">
            <span className="rounded-lg border border-emerald-500/30 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-400">
              Adaption AI Ready
            </span>
            <span className="rounded-lg border border-white/10 bg-slate-900/70 px-3 py-1.5 font-mono tabular-nums text-xs font-semibold text-white">
              Active Incidents: {statusData.active_incident_count ?? 0}
            </span>
          </div>
        </header>

        {/* Panel B: Demo Chaos Trigger Bar */}
        <section className={`${GLASS_CARD} p-4`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                Demo Chaos Trigger Bar
              </h2>
              <p className="text-xs text-slate-400">
                Inject controlled faults into target-stack to observe autonomous detection and recovery.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {CHAOS_SCENARIOS.map((sc) => (
                <button
                  key={sc.id}
                  disabled={busyAction}
                  onClick={() => triggerChaos(sc.id)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:opacity-50 ${sc.style}`}
                >
                  {sc.label}
                </button>
              ))}
            </div>
          </div>
          {chaosBanner && (
            <p className="mt-2 rounded-md border border-white/10 bg-slate-950/60 px-3 py-1.5 font-mono text-xs text-slate-300">
              {chaosBanner}
            </p>
          )}
        </section>

        {/* Panel A: Service Dependency & Health Map */}
        <section className={`${GLASS_CARD} p-5`}>
          <h2 className="text-sm font-semibold text-slate-100">
            Service Dependency & Health Map
          </h2>
          <div className="mt-4 grid grid-cols-1 items-center gap-4 md:grid-cols-7">
            <div className="md:col-span-2">
              <ServiceCard name="web-api (8001)" metric={services["web-api"]} />
            </div>

            <div className="flex flex-col items-center justify-center font-mono text-xs text-slate-400">
              <span>HTTP / TCP →</span>
            </div>

            <div className="space-y-3 md:col-span-2">
              <ServiceCard name="orders-api (8002)" metric={services["orders-api"]} />
              <ServiceCard name="redis (6379)" metric={services["redis"]} />
            </div>

            <div className="flex flex-col items-center justify-center font-mono text-xs text-slate-400">
              <span>SQL →</span>
            </div>

            <div className="md:col-span-1">
              <ServiceCard name="postgres (5432)" metric={services["postgres"]} />
            </div>
          </div>
        </section>

        {/* Panels C, D & E */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Incident List + Panel C & D */}
          <section className="space-y-4 lg:col-span-7">
            <div className={`${GLASS_CARD} p-5`}>
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-100">
                  Active Incident & AI Root Cause Panel
                </h2>
                {incidents.length > 0 && (
                  <select
                    value={activeIncident?.incident_id || ""}
                    onChange={(e) => setSelectedIncidentId(e.target.value)}
                    className="rounded-md border border-white/15 bg-slate-900/90 px-2.5 py-1 font-mono text-xs text-slate-200 focus:outline-none"
                  >
                    {incidents.map((inc) => (
                      <option key={inc.incident_id} value={inc.incident_id}>
                        {inc.incident_id} ({inc.status})
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {!activeIncident ? (
                <p className="mt-4 text-xs text-slate-400">
                  No incidents recorded yet. System operating normally.
                </p>
              ) : (
                <div className="mt-4 space-y-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold uppercase ${
                        STATUS_BADGE[activeIncident.status] || STATUS_BADGE.open
                      }`}
                    >
                      {activeIncident.status}
                    </span>
                    <span className="rounded-full border border-emerald-500/30 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-400">
                      Whitelist Verified
                    </span>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                        policyEntry?.evidence_grounded
                          ? "border-emerald-500/30 bg-emerald-500/15 text-emerald-400"
                          : "border-amber-500/30 bg-amber-500/15 text-amber-400"
                      }`}
                    >
                      {policyEntry?.evidence_grounded
                        ? "Evidence Grounded"
                        : "Unverified Evidence"}
                    </span>
                    {rca?.adaption_ai_opinion && (
                      <span className="rounded-full border border-emerald-500/30 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-400">
                        Adaption AI Verified
                      </span>
                    )}
                  </div>

                  {rca && (
                    <div className="space-y-3 rounded-lg border border-white/10 bg-[#0b1019]/75 p-4 text-xs">
                      <div className="flex flex-wrap justify-between gap-2">
                        <div>
                          <span className="text-slate-400">Root Cause Service: </span>
                          <span className="font-mono font-semibold text-white">
                            {rca.root_cause_service}
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400">Action: </span>
                          <span className="font-mono font-semibold text-white">
                            {rca.recommended_action}
                          </span>{" "}
                          <span
                            className={`rounded border px-1.5 py-0.5 text-[11px] font-semibold uppercase ${
                              rca.risk_level === "high"
                                ? "border-rose-500/30 bg-rose-500/15 text-rose-400"
                                : "border-emerald-500/30 bg-emerald-500/15 text-emerald-400"
                            }`}
                          >
                            {rca.risk_level} risk
                          </span>
                        </div>
                      </div>

                      <div>
                        <div className="flex justify-between text-slate-400">
                          <span>Confidence</span>
                          <span className="font-mono tabular-nums font-semibold text-white">
                            {(rca.confidence * 100).toFixed(0)}%
                          </span>
                        </div>
                        <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-slate-800">
                          <div
                            className="h-full bg-emerald-400"
                            style={{ width: `${rca.confidence * 100}%` }}
                          />
                        </div>
                      </div>

                      <div>
                        <p className="font-semibold text-slate-100">{rca.summary}</p>
                        <p className="mt-1 text-slate-400">{rca.reasoning}</p>
                      </div>

                      <div>
                        <p className="font-semibold text-slate-300">Cited Evidence:</p>
                        <ul className="mt-1 list-disc space-y-1 pl-5 font-mono text-[11px] text-slate-400">
                          {rca.cited_evidence.map((ev, idx) => (
                            <li key={idx}>{ev}</li>
                          ))}
                        </ul>
                      </div>

                      {rca.adaption_ai_opinion && (
                        <div className="rounded-md border border-emerald-500/25 bg-emerald-500/10 p-3">
                          <p className="font-semibold text-emerald-300">
                            Adaption AI Second-Opinion ({(rca.ai_providers_used || []).join(" + ")})
                          </p>
                          <p className="mt-1 text-slate-200">{rca.adaption_ai_opinion}</p>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Panel D: Human-in-the-Loop Approval Controls */}
                  {needsApproval && (
                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/30 bg-amber-500/15 p-3">
                      <span className="text-xs font-medium text-amber-200">
                        Human approval required before executing{" "}
                        <code className="font-mono font-bold text-white">
                          {rca?.recommended_action}
                        </code>{" "}
                        on{" "}
                        <code className="font-mono font-bold text-white">
                          {rca?.action_target}
                        </code>
                        .
                      </span>
                      <div className="flex gap-2">
                        <button
                          disabled={busyAction}
                          onClick={() =>
                            handleDecision(activeIncident.incident_id, "approve")
                          }
                          className="rounded-lg border border-emerald-500/40 bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
                        >
                          Approve & Execute
                        </button>
                        <button
                          disabled={busyAction}
                          onClick={() =>
                            handleDecision(activeIncident.incident_id, "reject")
                          }
                          className="rounded-lg border border-rose-500/40 bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
                        >
                          Reject
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>

          {/* Panel E: Incident Timeline & Post-Incident Report */}
          <section className={`${GLASS_CARD} p-5 lg:col-span-5`}>
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-100">
                Incident Audit Timeline
              </h2>
              {activeIncident && (
                <button
                  onClick={() => openReport(activeIncident.incident_id)}
                  className="rounded-lg border border-white/15 bg-slate-800/80 px-3 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700/80"
                >
                  View Recovery Report
                </button>
              )}
            </div>

            {!activeIncident ? (
              <p className="mt-4 text-xs text-slate-400">No audit entries yet.</p>
            ) : (
              <ol className="mt-4 space-y-3 border-l border-white/15 pl-4">
                {(activeIncident.audit_trail || []).map((entry, idx) => (
                  <li key={idx} className="text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-200">
                        {entry.agent} • {entry.step}
                      </span>
                      <span className="font-mono tabular-nums text-[11px] text-slate-400">
                        {entry.timestamp?.slice(11, 19)}
                      </span>
                    </div>
                    <p className="mt-0.5 text-slate-400">{entry.detail}</p>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      </div>

      {/* Post-Incident Recovery Report Modal */}
      {reportModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-white/10 bg-[#111722]/95 p-6 shadow-2xl backdrop-blur-md">
            <div className="flex items-center justify-between gap-3 border-b border-white/10 pb-3">
              <h3 className="text-sm font-bold text-slate-100">
                Post-Incident Recovery Report — {reportModal.incident_id}
              </h3>
              <div className="flex gap-2">
                <button
                  onClick={copyMarkdown}
                  className="rounded-md border border-emerald-500/40 bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                >
                  {copied ? "Copied!" : "Copy Markdown"}
                </button>
                <button
                  onClick={() => setReportModal(null)}
                  className="rounded-md border border-white/15 bg-slate-800 px-3 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700"
                >
                  Close
                </button>
              </div>
            </div>
            <pre className="mt-4 whitespace-pre-wrap rounded-lg border border-white/10 bg-[#090d14]/90 p-4 font-mono text-xs text-slate-200">
              {reportModal.markdown}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
