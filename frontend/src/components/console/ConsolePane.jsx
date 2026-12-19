import React, { useState } from "react";
import { Shield, Headphones, FileCheck2, BarChart3 } from "lucide-react";
import FsmInspectorTab from "./FsmInspectorTab.jsx";
import HandoffQueueTab from "./HandoffQueueTab.jsx";
import AuditExplorerTab from "./AuditExplorerTab.jsx";
import AnalyticsTab from "./AnalyticsTab.jsx";

const TABS = [
  { id: "fsm", label: "Security & FSM", icon: Shield },
  { id: "handoff", label: "Handoff Queue", icon: Headphones },
  { id: "audit", label: "Audit Explorer", icon: FileCheck2 },
  { id: "analytics", label: "Analytics & Rates", icon: BarChart3 },
];

export default function ConsolePane({
  session,
  sessionDetail,
  fsmLog,
  lastMetrics,
  flags,
  onToggleFlag,
  flagStatus,
  supervisorToken,
  liveEscalations,
  supWsConnected,
}) {
  const [active, setActive] = useState("fsm");

  return (
    <section className="flex h-full flex-col rounded-2xl border border-slate-200 bg-slate-50 shadow-sm overflow-hidden">
      <nav className="flex border-b border-slate-200 bg-white px-2 pt-2 gap-1 overflow-x-auto">
        {TABS.map((t) => {
          const Icon = t.icon;
          const isCurrent = active === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setActive(t.id)}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-t-xl px-3.5 py-2 text-xs font-bold border-b-2 transition ${
                isCurrent
                  ? "border-amberau-500 bg-plum-50 text-plum-900"
                  : "border-transparent text-slate-500 hover:text-slate-800 hover:bg-slate-50"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {t.label}
              {t.id === "handoff" && liveEscalations.length > 0 && (
                <span className="ml-0.5 rounded-full bg-rose-600 px-1.5 py-0.2 text-[9px] font-bold text-white">
                  {liveEscalations.length}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="flex-1 overflow-y-auto p-4">
        {active === "fsm" && (
          <FsmInspectorTab
            session={session}
            sessionDetail={sessionDetail}
            fsmLog={fsmLog}
            lastMetrics={lastMetrics}
            flags={flags}
            onToggleFlag={onToggleFlag}
            flagStatus={flagStatus}
          />
        )}
        {active === "handoff" && (
          <HandoffQueueTab
            supervisorToken={supervisorToken}
            liveEscalations={liveEscalations}
            supWsConnected={supWsConnected}
          />
        )}
        {active === "audit" && <AuditExplorerTab supervisorToken={supervisorToken} />}
        {active === "analytics" && <AnalyticsTab supervisorToken={supervisorToken} />}
      </div>
    </section>
  );
}
