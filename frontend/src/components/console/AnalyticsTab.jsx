import React, { useEffect, useState } from "react";
import { RefreshCw, BarChart3, Search } from "lucide-react";
import { api } from "../../utils/api.js";

const RATE_PRODUCTS = [
  "FIXED_DEPOSIT",
  "SAVINGS",
  "CREDIT_CARD",
  "CREDIT_CARD_CHARGE",
  "DEBIT_CARD_FEE",
  "REMITTANCE_FEE",
  "HOME_LOAN",
  "PERSONAL_LOAN",
  "VEHICLE_LOAN",
  "GOLD_LOAN",
  "LOCKER",
];

export default function AnalyticsTab({ supervisorToken }) {
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState("");
  const [rateType, setRateType] = useState("FIXED_DEPOSIT");
  const [segment, setSegment] = useState("SENIOR_CITIZEN");
  const [rates, setRates] = useState([]);
  const [rateEff, setRateEff] = useState("2026-04-23");

  const loadSummary = async () => {
    setError("");
    try {
      setSummary(await api.analyticsSummary(supervisorToken));
    } catch (err) {
      setError(err.message);
    }
  };

  const loadRates = async (pt = rateType, seg = segment) => {
    try {
      const res = await api.getRates(pt, seg);
      setRates((res.rates || []).slice(0, 8));
      if (res.effective_date) setRateEff(res.effective_date);
    } catch {
      setRates([]);
    }
  };

  useEffect(() => {
    loadSummary();
  }, [supervisorToken]);

  useEffect(() => {
    loadRates(rateType, segment);
  }, [rateType, segment]);

  const deptEntries = Object.entries(summary?.escalations_by_department || {});
  const maxDept = Math.max(1, ...deptEntries.map(([, c]) => c));

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-plum-800">
          <BarChart3 className="h-4 w-4 text-amberau-500" />
          Friction &amp; Operational Analytics
        </span>
        <button
          type="button"
          onClick={loadSummary}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium hover:bg-slate-50"
        >
          <RefreshCw className="h-3 w-3" /> Refresh
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        {[
          { label: "Total Calls", value: summary?.total_calls ?? 0, tone: "text-plum-900" },
          { label: "Containment", value: `${summary?.containment_rate_pct ?? 0}%`, tone: "text-emerald-700" },
          { label: "Security Blocks", value: summary?.security_events_blocked ?? 0, tone: "text-rose-700" },
          { label: "Avg TTFA / Cost", value: `${summary?.avg_ttfa_ms ?? 0}ms · ₹${summary?.avg_est_cost_inr ?? 0}`, tone: "text-amberau-600" },
        ].map((kpi) => (
          <div key={kpi.label} className="rounded-xl border border-slate-200 bg-white p-3">
            <span className="block text-[10px] font-semibold uppercase text-slate-400">{kpi.label}</span>
            <span className={`mt-1 block font-mono text-base font-bold ${kpi.tone}`}>{kpi.value}</span>
          </div>
        ))}
      </div>

      {/* Escalations by Department */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <h4 className="text-[11px] font-bold uppercase tracking-wider text-plum-800 mb-2.5">
          Escalations by Department
        </h4>
        {deptEntries.length === 0 ? (
          <p className="text-[11px] text-slate-400">No escalations recorded yet.</p>
        ) : (
          <div className="space-y-2">
            {deptEntries.map(([d, count]) => (
              <div key={d} className="space-y-0.5">
                <div className="flex justify-between text-[11px] font-mono">
                  <span className="text-slate-700">{d}</span>
                  <span className="font-bold text-plum-900">{count}</span>
                </div>
                <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                  <div style={{ width: `${(count / maxDept) * 100}%` }} className="h-full bg-plum-700 rounded-full" />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Live Deterministic Rates at a Glance (23 Apr 2026) Explorer */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
          <h4 className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-plum-800">
            <Search className="h-3.5 w-3.5 text-amberau-500" />
            Official Rates SQL Lookup (eff. {rateEff})
          </h4>
          <div className="flex gap-1.5">
            <select
              value={rateType}
              onChange={(e) => setRateType(e.target.value)}
              className="rounded-lg border border-slate-300 px-2 py-1 text-[11px] font-mono"
            >
              {RATE_PRODUCTS.map((p) => (
                <option key={p} value={p}>{p}</option>
              ))}
            </select>
            <select
              value={segment}
              onChange={(e) => setSegment(e.target.value)}
              className="rounded-lg border border-slate-300 px-2 py-1 text-[11px] font-mono"
            >
              <option value="GENERAL">GENERAL</option>
              <option value="SENIOR_CITIZEN">SENIOR_CITIZEN</option>
            </select>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-[11px]">
            <thead className="bg-slate-100 text-slate-600 text-[10px] uppercase">
              <tr>
                <th className="px-2 py-1.5">Subtype</th>
                <th className="px-2 py-1.5">Rate</th>
                <th className="px-2 py-1.5">Fee (₹)</th>
                <th className="px-2 py-1.5">Pg</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rates.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-2 py-4 text-center text-slate-400">
                    No rows for this filter (try GENERAL segment).
                  </td>
                </tr>
              ) : (
                rates.map((r, i) => (
                  <tr key={i}>
                    <td className="px-2 py-1.5 font-medium text-slate-800">{r.product_subtype}</td>
                    <td className="px-2 py-1.5 font-mono font-bold text-plum-800">{r.rate_pct ? `${r.rate_pct}%` : "—"}</td>
                    <td className="px-2 py-1.5 font-mono text-slate-700">{r.fee_inr !== null ? `₹${r.fee_inr}` : "—"}</td>
                    <td className="px-2 py-1.5 font-mono text-slate-400">p.{r.source_page}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
