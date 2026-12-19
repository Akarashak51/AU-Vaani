import React, { useEffect, useRef, useState } from "react";
import {
  PhoneCall,
  PhoneOff,
  Mic,
  MicOff,
  Send,
  Volume2,
  FileAudio,
  BookOpen,
  ShieldAlert,
  Globe,
} from "lucide-react";
import IsolatedOtpDrawer from "./IsolatedOtpDrawer.jsx";

const QUICK_PROMPTS = [
  { label: "Zero-Balance KB", text: "Zero-balance account kaunsa hai?" },
  { label: "Senior FD Rate", text: "Senior citizen FD interest rate kya hai?" },
  { label: "Auth (CIF100001)", text: "My CIF is CIF100001" },
  { label: "Balance (Disambig)", text: "Mera savings balance batao" },
  { label: "FD Maturity", text: "usme kitna milega?" },
  { label: "Mid-Sentence ECOM", text: "Mera debit card block karo — nahi, sirf ECOM band karo" },
  { label: "Confirm Action", text: "Haan, band kar do" },
  { label: "Fraud Escalation", text: "Mere card pe unauthorized charge hai, agent se baat karao!" },
];

const SAMPLE_RECORDINGS = ["Rec1", "Rec2_Eng", "Rec3_Eng_Hin"];

function formatTimer(sec) {
  const m = String(Math.floor(sec / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

export default function SoftphonePane({
  session,
  callActive,
  callSeconds,
  wsConnected,
  language,
  onLanguageChange,
  consent,
  onConsentChange,
  micActive,
  muted,
  audioLevel,
  assistantSpeaking,
  messages,
  otpChallenge,
  otpBusy,
  otpError,
  onStartCall,
  onEndCall,
  onToggleMute,
  onSendText,
  onVerifyOtp,
  onReplaySample,
  sampleBusy,
  callError,
}) {
  const [draft, setDraft] = useState("");
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, otpChallenge]);

  const handleSend = (e) => {
    e.preventDefault();
    const trimmed = draft.trim();
    if (!trimmed || !callActive) return;
    onSendText(trimmed);
    setDraft("");
  };

  const bars = Array.from({ length: 24 }, (_, idx) => {
    const centerWeight = 1 - Math.abs(idx - 11.5) / 12;
    const base = assistantSpeaking ? 0.35 + ((idx * 17) % 10) / 22 : audioLevel;
    const h = callActive ? Math.max(4, Math.round(base * centerWeight * 34)) : 4;
    return h;
  });

  return (
    <section className="flex h-full flex-col rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-3">
        <div>
          <h2 className="text-sm font-bold text-plum-900">Customer Inbound Softphone</h2>
          <p className="text-[11px] font-mono text-slate-500">
            {session ? `${session.interaction_id} · ${wsConnected ? "WSS LIVE" : "REST"}` : "Idle — press Start Call"}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2 py-1">
            <Globe className="h-3.5 w-3.5 text-plum-700" />
            <select
              value={language}
              onChange={(e) => onLanguageChange(e.target.value)}
              className="bg-transparent text-xs font-medium text-slate-700 focus:outline-none"
            >
              <option value="auto">Auto (EN/HI)</option>
              <option value="hinglish">Hinglish</option>
              <option value="en-IN">English (IN)</option>
              <option value="hi-IN">हिन्दी (IN)</option>
            </select>
          </div>

          {callActive && (
            <span className="rounded-md bg-plum-100 px-2 py-1 font-mono text-xs font-bold text-plum-800">
              {formatTimer(callSeconds)}
            </span>
          )}
        </div>
      </div>

      {/* Waveform & Call Action Strip */}
      <div className="border-b border-slate-200 bg-gradient-to-r from-plum-900 to-plum-800 px-4 py-3 text-white">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            {!callActive ? (
              <button
                type="button"
                onClick={onStartCall}
                disabled={!consent}
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-bold text-white shadow hover:bg-emerald-600 disabled:opacity-50"
              >
                <PhoneCall className="h-4 w-4" />
                Start Call
              </button>
            ) : (
              <button
                type="button"
                onClick={onEndCall}
                className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white shadow hover:bg-rose-700"
              >
                <PhoneOff className="h-4 w-4" />
                End Call
              </button>
            )}

            {callActive && (
              <button
                type="button"
                onClick={onToggleMute}
                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold ${
                  muted || !micActive
                    ? "border-amberau-500 bg-amberau-500/20 text-amberau-100"
                    : "border-white/25 bg-white/10 text-white hover:bg-white/20"
                }`}
              >
                {muted || !micActive ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
                {!micActive ? "Text Only" : muted ? "Muted" : "Mic Live"}
              </button>
            )}
          </div>

          {/* Live Acoustic Waveform */}
          <div className="flex h-10 flex-1 items-center justify-center gap-[3px] px-2">
            {bars.map((h, i) => (
              <span
                key={i}
                style={{ height: `${h}px` }}
                className={`w-1 rounded-full transition-all duration-75 ${
                  assistantSpeaking ? "bg-amberau-500" : callActive ? "bg-emerald-400" : "bg-plum-600"
                }`}
              />
            ))}
          </div>

          <span className="inline-flex items-center gap-1 rounded-full bg-white/10 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider">
            <Volume2 className="h-3 w-3 text-amberau-500" />
            {assistantSpeaking ? "Speaking" : callActive ? "Listening" : "Standby"}
          </span>
        </div>

        {!callActive && (
          <label className="mt-2.5 flex items-start gap-2 text-[11px] text-plum-100 cursor-pointer">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => onConsentChange(e.target.checked)}
              className="mt-0.5 h-3.5 w-3.5 accent-amberau-500"
            />
            <span>
              <strong>DPDP Consent:</strong> I acknowledge AU Vaani is an AI prototype using simulated synthetic bank data, calls are logged for audit, and I will not share real PINs, passwords, or CVVs.
            </span>
          </label>
        )}

        {callError && (
          <p className="mt-2 flex items-center gap-1.5 rounded-lg bg-rose-500/20 border border-rose-400/40 px-2.5 py-1 text-[11px] text-rose-100">
            <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
            {callError}
          </p>
        )}
      </div>

      {/* Isolated Simulated OTP Drawer (side-channel only) */}
      <IsolatedOtpDrawer
        otpChallenge={otpChallenge}
        onVerify={onVerifyOtp}
        busy={otpBusy}
        error={otpError}
      />

      {/* Transcript Stream */}
      <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3 bg-slate-50/70">
        {messages.length === 0 && (
          <div className="flex h-full flex-col items-center justify-center text-center text-slate-400 px-6">
            <PhoneCall className="h-8 w-8 mb-2 text-plum-200" />
            <p className="text-xs font-semibold text-slate-600">Start an inbound call to begin</p>
            <p className="text-[11px] mt-1">
              Speak naturally in English, Hindi, or Hinglish—or click any quick demo prompt below after connecting.
            </p>
          </div>
        )}

        {messages.map((m) => {
          if (m.role === "system") {
            return (
              <div key={m.id} className="flex justify-center">
                <span className="rounded-full border border-slate-200 bg-white px-3 py-0.5 text-[10px] font-medium text-slate-500 shadow-sm">
                  {m.text}
                </span>
              </div>
            );
          }
          const isCaller = m.role === "caller";
          return (
            <div key={m.id} className={`flex ${isCaller ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-xs shadow-sm ${
                  isCaller
                    ? "bg-plum-700 text-white rounded-br-sm"
                    : "bg-white border border-slate-200 text-slate-800 rounded-bl-sm"
                }`}
              >
                <div className="flex items-center justify-between gap-3 mb-1">
                  <span className={`text-[10px] font-bold uppercase tracking-wider ${isCaller ? "text-amberau-100" : "text-plum-700"}`}>
                    {isCaller ? "Caller" : "AU Vaani"}
                  </span>
                  {m.language && (
                    <span className={`font-mono text-[9px] px-1.5 py-0.2 rounded ${isCaller ? "bg-plum-800 text-plum-100" : "bg-slate-100 text-slate-500"}`}>
                      {m.language}
                    </span>
                  )}
                </div>
                <p className="leading-relaxed whitespace-pre-wrap">{m.text}</p>

                {m.citations && m.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {m.citations.map((c, idx) => (
                      <span
                        key={idx}
                        className="inline-flex items-center gap-1 rounded-md border border-plum-200 bg-plum-50 px-1.5 py-0.5 text-[10px] font-medium text-plum-800"
                      >
                        <BookOpen className="h-2.5 w-2.5" />
                        {c.source_doc} · p.{c.page}
                      </span>
                    ))}
                  </div>
                )}

                {m.disclaimer_applied && (
                  <p className="mt-1.5 text-[10px] italic text-slate-400">
                    Policy eligibility disclaimer included
                  </p>
                )}
              </div>
            </div>
          );
        })}
        <div ref={endRef} />
      </div>

      {/* Quick Demo Prompts & Sample Audio Drawer */}
      <div className="border-t border-slate-200 bg-white px-3 py-2 space-y-1.5">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
          {QUICK_PROMPTS.map((qp) => (
            <button
              key={qp.label}
              type="button"
              disabled={!callActive}
              onClick={() => onSendText(qp.text)}
              className="shrink-0 rounded-full border border-plum-200 bg-plum-50 px-2.5 py-1 text-[10px] font-semibold text-plum-800 hover:bg-plum-100 disabled:opacity-40"
            >
              {qp.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1.5 text-[10px] text-slate-500">
          <FileAudio className="h-3.5 w-3.5 text-plum-700" />
          <span className="font-semibold">Sample Audio:</span>
          {SAMPLE_RECORDINGS.map((rec) => (
            <button
              key={rec}
              type="button"
              disabled={!callActive || sampleBusy}
              onClick={() => onReplaySample(rec)}
              className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 font-mono text-[10px] text-slate-700 hover:bg-slate-100 disabled:opacity-40"
            >
              {rec}
            </button>
          ))}
        </div>

        {/* Text Fallback Input */}
        <form onSubmit={handleSend} className="flex gap-2 pt-0.5">
          <input
            type="text"
            value={draft}
            disabled={!callActive}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={callActive ? "Type a message (text.fallback) in English, Hindi, or Hinglish..." : "Start a call to speak or type..."}
            className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-xs focus:border-plum-700 focus:outline-none disabled:bg-slate-100"
          />
          <button
            type="submit"
            disabled={!callActive || !draft.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-plum-700 px-4 py-2 text-xs font-semibold text-white hover:bg-plum-800 disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
            Send
          </button>
        </form>
      </div>
    </section>
  );
}
