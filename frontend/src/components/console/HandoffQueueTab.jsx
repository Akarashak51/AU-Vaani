import React, { useEffect, useState } from "react";
import { RefreshCw, CheckCircle2, AlertTriangle, Radio } from "lucide-react";
import { api } from "../../utils/api.js";

const DEPTS = ["", "CARDS_AND_FRAUD", "LOANS_AND_EMI", "CASA_OPS", "WEALTH_INSURANCE_MF"];

export default function HandoffQueueTab({ supervisorToken, liveEscalations, supWsConnected }) {
  const [dept, setDept] = useState("");
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.listEscalations(supervisorToken, dept);
      setItems(data.items || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [dept, supervisorToken, liveEscalations.length]);

  const handleAck = async (interactionId, status) => {
    try {
      await api.ackEscalation(supervisorToken, interactionId, status);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1">
          {DEPTS.map((d) => (
            <button
              key={d || "ALL"}
              type="button"
              onClick={() => setDept(d)}
              className={`rounded-full px-2.5 py-1 text-[10px] font-bold border ${
                dept === d
                  ? "border-plum-700 bg-plum-700 text-white"
                  : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              {d || "ALL QUEUES"}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <span className={`inline-flex items-center gap-1 text-[10px] font-mono ${supWsConnected ? "text-emerald-700" : "text-slate-400"}`}>
            <Radio className="h-3 w-3" />
            {supWsConnected ? "WS LIVE" : "POLL"}
          </span>
          <button
            type="button"
            onClick={load}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium hover:bg-slate-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      {items.length === 0 && !loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400">
          No warm-handoff escalations in this queue yet. Trigger a fraud/dispute call on the left pane to see a live handoff packet arrive here.
        </div>
      ) : (
        items.map((esc) => (
          <div key={esc.escalation_id || esc.interaction_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs font-bold text-plum-900">{esc.interaction_id}</span>
                <span className="rounded bg-plum-100 px-2 py-0.5 font-mono text-[10px] font-bold text-plum-800">
                  {esc.department}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] font-bold ${
                    esc.priority === "HIGH" ? "bg-rose-100 text-rose-800" : "bg-amber-100 text-amber-800"
                  }`}
                >
                  {esc.priority === "HIGH" && <AlertTriangle className="h-2.5 w-2.5" />}
                  {esc.priority}
                </span>
              </div>
              <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700">
                {esc.status}
              </span>
            </div>

            <ul className="mt-2.5 space-y-1 text-xs text-slate-700 list-disc pl-5">
              {(esc.summary_bullets || []).map((b, i) => (
                <li key={i}>{b}</li>
              ))}
            </ul>

            {esc.recommended_next_step && (
              <p className="mt-2 rounded-lg bg-emerald-50 border border-emerald-200 px-2.5 py-1.5 text-[11px] text-emerald-900">
                <strong>Next step:</strong> {esc.recommended_next_step}
              </p>
            )}

            {esc.status !== "RESOLVED" && (
              <div className="mt-3 flex gap-2">
                {esc.status === "OPEN" && (
                  <button
                    type="button"
                    onClick={() => handleAck(esc.interaction_id, "ACKNOWLEDGED")}
                    className="inline-flex items-center gap-1 rounded-lg bg-plum-700 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-plum-800"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Acknowledge
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => handleAck(esc.interaction_id, "RESOLVED")}
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-600 px-3 py-1.5 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-50"
                >
                  Mark Resolved
                </button>
              </div>
            )}
          </div>
        ))
      )}
    </div>
  );
}
