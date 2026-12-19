import React, { useEffect, useState } from "react";
import { RefreshCw, ShieldCheck, ShieldAlert, Download, ChevronRight } from "lucide-react";
import { api } from "../../utils/api.js";

export default function AuditExplorerTab({ supervisorToken }) {
  const [items, setItems] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [timeline, setTimeline] = useState([]);
  const [verifyRes, setVerifyRes] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.listAudits(supervisorToken);
      setItems(data.items || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [supervisorToken]);

  const openInteraction = async (iid) => {
    setSelectedId(iid);
    setVerifyRes(null);
    setError("");
    try {
      const data = await api.getAuditTimeline(supervisorToken, iid);
      setTimeline(data.events || []);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleVerify = async (iid) => {
    setError("");
    try {
      const res = await api.verifyAuditChain(supervisorToken, iid);
      setVerifyRes(res);
    } catch (err) {
      setError(err.message);
    }
  };

  const handleExport = async (fmt) => {
    try {
      const blob = await api.exportAuditsBlob(supervisorToken, fmt);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `au-vaani-audits.${fmt}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-bold uppercase tracking-wider text-plum-800">
          PostgreSQL Hash-Chained Audit Explorer
        </span>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => handleExport("json")}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium hover:bg-slate-50"
          >
            <Download className="h-3 w-3" /> JSON
          </button>
          <button
            type="button"
            onClick={() => handleExport("csv")}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium hover:bg-slate-50"
          >
            <Download className="h-3 w-3" /> CSV
          </button>
          <button
            type="button"
            onClick={load}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium hover:bg-slate-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <table className="w-full text-left text-[11px]">
          <thead className="bg-plum-800 text-white text-[10px] uppercase">
            <tr>
              <th className="px-3 py-2">Interaction ID</th>
              <th className="px-3 py-2">Lang</th>
              <th className="px-3 py-2">CIF</th>
              <th className="px-3 py-2">Outcome</th>
              <th className="px-3 py-2 text-right">Inspect</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {items.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-3 py-6 text-center text-slate-400">
                  No recorded interactions yet.
                </td>
              </tr>
            ) : (
              items.map((row) => (
                <tr
                  key={row.interaction_id}
                  onClick={() => openInteraction(row.interaction_id)}
                  className={`cursor-pointer hover:bg-plum-50/60 ${selectedId === row.interaction_id ? "bg-plum-50" : ""}`}
                >
                  <td className="px-3 py-2 font-mono font-semibold text-plum-900">{row.interaction_id}</td>
                  <td className="px-3 py-2 font-mono text-slate-600">{row.language_primary || "—"}</td>
                  <td className="px-3 py-2 font-mono text-slate-600">{row.cif_masked || "—"}</td>
                  <td className="px-3 py-2 font-semibold">{row.outcome || "ACTIVE"}</td>
                  <td className="px-3 py-2 text-right">
                    <ChevronRight className="inline h-3.5 w-3.5 text-slate-400" />
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {selectedId && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="font-mono text-xs font-bold text-plum-900">Timeline: {selectedId}</h4>
            <button
              type="button"
              onClick={() => handleVerify(selectedId)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-emerald-700"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Verify SHA-256 Integrity
            </button>
          </div>

          {verifyRes && (
            <div
              className={`rounded-lg border px-3 py-2 text-[11px] font-mono ${
                verifyRes.chain_valid
                  ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                  : "border-rose-300 bg-rose-50 text-rose-900"
              }`}
            >
              <div className="flex items-center gap-1.5 font-bold">
                {verifyRes.chain_valid ? <ShieldCheck className="h-4 w-4" /> : <ShieldAlert className="h-4 w-4" />}
                {verifyRes.chain_valid ? "CHAIN VALID" : `CHAIN BROKEN AT SEQ ${verifyRes.broken_at_seq}`} · {verifyRes.events_checked} event(s) · PII Redacted: {String(verifyRes.pii_redaction_verified)}
              </div>
              {verifyRes.tail_hash && (
                <div className="mt-1 truncate text-[10px] opacity-80">tail_hash: {verifyRes.tail_hash}</div>
              )}
            </div>
          )}

          <div className="space-y-1.5 max-h-56 overflow-y-auto font-mono text-[10px]">
            {timeline.length === 0 ? (
              <p className="text-slate-400">No audit events recorded for this interaction yet.</p>
            ) : (
              timeline.map((ev) => (
                <div key={ev.seq} className="rounded-lg border border-slate-200 bg-slate-50 p-2">
                  <div className="flex justify-between font-bold text-plum-900">
                    <span>#{ev.seq} · {ev.event_type} ({ev.actor})</span>
                    <span className="text-slate-400">{ev.ts}</span>
                  </div>
                  <div className="mt-0.5 text-slate-600 break-all">{JSON.stringify(ev.payload_masked)}</div>
                  <div className="mt-0.5 text-[9px] text-slate-400 truncate">sha256: {ev.event_hash}</div>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
