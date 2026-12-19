import React from "react";
import { Shield, Cpu, Clock, Power, AlertOctagon, ArrowRight } from "lucide-react";

const STEPS = [
  "UNVERIFIED",
  "OTP_PENDING",
  "AUTH_VERIFIED",
  "ACTION_STAGED",
  "CONFIRMED_EXECUTED",
];

export default function FsmInspectorTab({
  session,
  sessionDetail,
  fsmLog,
  lastMetrics,
  flags,
  onToggleFlag,
  flagStatus,
}) {
  const curState = session?.state || "UNVERIFIED";
  const activeIdx = STEPS.indexOf(curState);
  const isTerminalSpecial = curState === "AUTH_LOCKED" || curState === "ESCALATED" || curState === "CLOSED";

  const slots = sessionDetail?.active_slots || {};
  const slotEntries = Object.entries(slots);

  const latencyParts = lastMetrics
    ? [
        { label: "STT", ms: lastMetrics.stt_final_ms || 0, color: "bg-sky-500" },
        { label: "Tool/FSM", ms: lastMetrics.tool_exec_ms || 0, color: "bg-plum-700" },
        { label: "TTS TTFB", ms: lastMetrics.tts_ttfb_ms || 0, color: "bg-amberau-500" },
      ]
    : [];
  const totalBar = Math.max(1, latencyParts.reduce((s, p) => s + p.ms, 0));

  return (
    <div className="space-y-4">
      {/* Redis Auth & Action FSM Stepper */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between mb-3">
          <h3 className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-plum-800">
            <Shield className="h-4 w-4 text-amberau-500" />
            Non-Bypassable Redis Auth &amp; Action FSM
          </h3>
          <span
            className={`rounded-full px-2.5 py-0.5 font-mono text-[10px] font-bold ${
              curState === "AUTH_VERIFIED" || curState === "CONFIRMED_EXECUTED"
                ? "bg-emerald-100 text-emerald-800"
                : curState === "ACTION_STAGED"
                ? "bg-amber-100 text-amber-800"
                : curState === "AUTH_LOCKED"
                ? "bg-rose-100 text-rose-800"
                : curState === "ESCALATED"
                ? "bg-plum-100 text-plum-800"
                : "bg-slate-100 text-slate-700"
            }`}
          >
            {curState}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {STEPS.map((st, idx) => {
            const done = activeIdx > idx;
            const current = activeIdx === idx;
            return (
              <React.Fragment key={st}>
                <div
                  className={`rounded-lg border px-2.5 py-1.5 font-mono text-[10px] font-semibold ${
                    current
                      ? "border-plum-700 bg-plum-700 text-white shadow-sm"
                      : done
                      ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                      : "border-slate-200 bg-slate-50 text-slate-400"
                  }`}
                >
                  {st}
                </div>
                {idx < STEPS.length - 1 && <ArrowRight className="h-3.5 w-3.5 text-slate-300" />}
              </React.Fragment>
            );
          })}
        </div>

        {isTerminalSpecial && (
          <div className="mt-2.5 inline-flex items-center gap-1.5 rounded-lg bg-plum-50 border border-plum-200 px-2.5 py-1 text-[11px] font-semibold text-plum-800">
            <AlertOctagon className="h-3.5 w-3.5 text-amberau-500" />
            Current branch state: <span className="font-mono">{curState}</span>
          </div>
        )}

        <div className="mt-3 grid grid-cols-3 gap-2 text-[11px]">
          <div className="rounded-lg bg-slate-50 p-2 border border-slate-100">
            <span className="block text-[10px] text-slate-400 uppercase">Masked CIF</span>
            <span className="font-mono font-bold text-slate-800">{sessionDetail?.cif_masked || "—"}</span>
          </div>
          <div className="rounded-lg bg-slate-50 p-2 border border-slate-100">
            <span className="block text-[10px] text-slate-400 uppercase">Caller</span>
            <span className="font-semibold text-slate-800">{sessionDetail?.customer_display_name || "Unverified"}</span>
          </div>
          <div className="rounded-lg bg-slate-50 p-2 border border-slate-100">
            <span className="block text-[10px] text-slate-400 uppercase">Turn Count</span>
            <span className="font-mono font-bold text-slate-800">{sessionDetail?.current_turn ?? 0}</span>
          </div>
        </div>
      </div>

      {/* Active Redis Entity Slots */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-plum-800 mb-2">
          <Cpu className="h-4 w-4 text-sky-600" />
          Active Redis Entity Slots
        </h3>
        {slotEntries.length === 0 ? (
          <p className="text-[11px] text-slate-400">No active slots populated yet (populated during multi-account disambiguation or FD lookup).</p>
        ) : (
          <div className="grid grid-cols-2 gap-2">
            {slotEntries.map(([k, v]) => (
              <div key={k} className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5">
                <span className="block font-mono text-[10px] text-slate-500">{k}</span>
                <span className="font-mono text-[11px] font-semibold text-slate-800 break-all">{String(v)}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Per-Turn Latency Waterfall */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between mb-2">
          <h3 className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-plum-800">
            <Clock className="h-4 w-4 text-amberau-500" />
            Last Turn Latency Waterfall
          </h3>
          {lastMetrics && (
            <span className="font-mono text-[11px] font-bold text-emerald-700">
              TTFA: {lastMetrics.e2e_ttfa_ms} ms · Est. ₹{lastMetrics.est_cost_inr}
            </span>
          )}
        </div>
        {!lastMetrics ? (
          <p className="text-[11px] text-slate-400">Send a voice or text turn over WebSocket to inspect per-stage latency telemetry.</p>
        ) : (
          <>
            <div className="flex h-5 w-full overflow-hidden rounded-full bg-slate-100">
              {latencyParts.map((p) => (
                <div
                  key={p.label}
                  style={{ width: `${Math.max(8, (p.ms / totalBar) * 100)}%` }}
                  className={`${p.color} flex items-center justify-center text-[9px] font-bold text-white px-1 truncate`}
                  title={`${p.label}: ${p.ms} ms`}
                >
                  {p.ms > 0 ? `${p.label} ${p.ms}ms` : ""}
                </div>
              ))}
            </div>
            <div className="mt-2 flex flex-wrap gap-3 text-[10px] text-slate-600 font-mono">
              {latencyParts.map((p) => (
                <span key={p.label} className="inline-flex items-center gap-1">
                  <span className={`h-2 w-2 rounded-full ${p.color}`} />
                  {p.label}: {p.ms} ms
                </span>
              ))}
            </div>
          </>
        )}
      </div>

      {/* Runtime Kill-Switches */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between mb-2.5">
          <h3 className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-plum-800">
            <Power className="h-4 w-4 text-rose-600" />
            Runtime Kill-Switches (Admin)
          </h3>
          {flagStatus && <span className="text-[10px] font-mono text-slate-500">{flagStatus}</span>}
        </div>
        <div className="grid grid-cols-3 gap-2">
          {[
            { key: "voice_enabled", label: "Voice Stream" },
            { key: "card_writes_enabled", label: "Card Writes" },
            { key: "kb_strict_mode", label: "KB Strict Mode" },
          ].map((item) => {
            const on = flags[item.key];
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => onToggleFlag(item.key, !on)}
                className={`rounded-xl border px-3 py-2 text-left text-xs font-semibold transition ${
                  on
                    ? "border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100"
                    : "border-rose-300 bg-rose-50 text-rose-900 hover:bg-rose-100"
                }`}
              >
                <span className="block text-[10px] uppercase tracking-wider opacity-75">
                  {on ? "ENABLED" : "PAUSED"}
                </span>
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Recent FSM Transitions */}
      {fsmLog.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="text-xs font-bold uppercase tracking-wider text-plum-800 mb-2">
            Live State Transitions
          </h3>
          <div className="space-y-1 font-mono text-[10px] max-h-36 overflow-y-auto">
            {fsmLog.map((ev, i) => (
              <div key={i} className="flex items-center justify-between rounded bg-slate-50 px-2 py-1 text-slate-700">
                <span>
                  {ev.from_state} → <strong className="text-plum-800">{ev.to_state}</strong> ({ev.reason})
                </span>
                <span className="text-slate-400">{(ev.ts || "").slice(11, 19)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
