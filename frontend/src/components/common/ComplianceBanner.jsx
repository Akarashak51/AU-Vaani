import React, { useState } from "react";
import { ShieldCheck, Radio, Settings, X, CheckCircle2, AlertTriangle } from "lucide-react";

export default function ComplianceBanner({
  readiness,
  mockVoice,
  onToggleMockVoice,
  supervisorToken,
  adminToken,
  onSaveTokens,
}) {
  const [open, setOpen] = useState(false);
  const [supDraft, setSupDraft] = useState(supervisorToken);
  const [admDraft, setAdmDraft] = useState(adminToken);

  const isReady = readiness?.status === "ready";
  const dataMode = readiness?.data_mode || "UNKNOWN";
  const residency = readiness?.inference_residency || "INDIA_ONLY";
  const region = readiness?.aws_region || "ap-south-1";

  const dataBadgeClass =
    dataMode === "OFFICIAL"
      ? "bg-emerald-500/20 text-emerald-200 border-emerald-400/40"
      : dataMode === "DEV_SEED"
      ? "bg-amber-500/20 text-amber-200 border-amber-400/40"
      : "bg-rose-500/20 text-rose-200 border-rose-400/40";

  return (
    <header className="relative bg-plum-900 text-white border-b-2 border-amberau-500 px-4 py-2.5 shadow-md">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amberau-500 text-plum-900 font-bold text-sm shadow">
            AU
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-bold tracking-tight text-base leading-none">AU Vaani</span>
              <span className="rounded bg-plum-700 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-amberau-100">
                Track 3 · UC3
              </span>
            </div>
            <p className="text-[11px] text-plum-200 mt-0.5">
              Zero-Bypass Multilingual Inbound Voice Banking Console
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="inline-flex items-center gap-1 rounded-full border border-amberau-500/60 bg-amberau-500/15 px-2.5 py-0.5 font-semibold text-amberau-100">
            <ShieldCheck className="h-3.5 w-3.5 text-amberau-500" />
            SIMULATED CORE BANKING · SYNTHETIC DATA ONLY
          </span>

          <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] ${dataBadgeClass}`}>
            DATA: {dataMode}
          </span>

          <span className="inline-flex items-center gap-1 rounded-full border border-sky-400/40 bg-sky-500/15 px-2 py-0.5 font-mono text-[10px] text-sky-200">
            {region} · {residency}
          </span>

          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] ${
              isReady
                ? "border-emerald-400/40 bg-emerald-500/15 text-emerald-200"
                : "border-rose-400/40 bg-rose-500/15 text-rose-200"
            }`}
            title={`Postgres: ${readiness?.dependencies?.postgres || "?"} | Redis: ${readiness?.dependencies?.redis || "?"}`}
          >
            {isReady ? <CheckCircle2 className="h-3 w-3" /> : <AlertTriangle className="h-3 w-3" />}
            {isReady ? "API READY" : "DEGRADED"}
          </span>

          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-plum-600 bg-plum-800 px-2.5 py-0.5 text-[10px] text-plum-100 hover:bg-plum-700">
            <input
              type="checkbox"
              checked={mockVoice}
              onChange={(e) => onToggleMockVoice(e.target.checked)}
              className="h-3 w-3 accent-amberau-500"
            />
            <Radio className="h-3 w-3 text-amberau-500" />
            Offline Mock Audio (dev)
          </label>

          <button
            type="button"
            onClick={() => {
              setSupDraft(supervisorToken);
              setAdmDraft(adminToken);
              setOpen((v) => !v);
            }}
            className="inline-flex items-center gap-1 rounded-lg border border-plum-600 bg-plum-800 px-2 py-1 text-[11px] hover:bg-plum-700"
            title="Demo Console Tokens"
          >
            <Settings className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {open && (
        <div className="absolute right-4 top-14 z-50 w-80 rounded-xl border border-slate-200 bg-white p-4 text-slate-900 shadow-xl">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-plum-800">
              Demo Console Tokens
            </h3>
            <button type="button" onClick={() => setOpen(false)} className="text-slate-400 hover:text-slate-700">
              <X className="h-4 w-4" />
            </button>
          </div>
          <p className="text-[11px] text-slate-500 mb-3">
            Matches <code className="bg-slate-100 px-1 rounded">.env</code> values for Supervisor queue, Audit explorer, and Admin kill-switches.
          </p>
          <div className="space-y-2.5">
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Supervisor Bearer Token</label>
              <input
                type="password"
                value={supDraft}
                onChange={(e) => setSupDraft(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono focus:border-plum-600 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Admin Bearer Token</label>
              <input
                type="password"
                value={admDraft}
                onChange={(e) => setAdmDraft(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono focus:border-plum-600 focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={() => {
                onSaveTokens(supDraft.trim(), admDraft.trim());
                setOpen(false);
              }}
              className="w-full rounded-lg bg-plum-700 py-1.5 text-xs font-semibold text-white hover:bg-plum-800"
            >
              Apply Tokens
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
