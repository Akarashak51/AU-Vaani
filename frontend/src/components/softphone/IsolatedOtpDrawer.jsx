import React, { useEffect, useState } from "react";
import { Lock, ShieldAlert, CheckCircle2 } from "lucide-react";

export default function IsolatedOtpDrawer({ otpChallenge, onVerify, busy, error }) {
  const [code, setCode] = useState("");
  const [secondsLeft, setSecondsLeft] = useState(otpChallenge?.expires_in_sec || 120);

  useEffect(() => {
    setCode("");
    setSecondsLeft(otpChallenge?.expires_in_sec || 120);
  }, [otpChallenge]);

  useEffect(() => {
    if (!otpChallenge || secondsLeft <= 0) return undefined;
    const id = setInterval(() => setSecondsLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(id);
  }, [otpChallenge, secondsLeft]);

  if (!otpChallenge) return null;

  const handleSubmit = (e) => {
    e.preventDefault();
    if (/^\d{6}$/.test(code)) {
      onVerify(code);
    }
  };

  return (
    <div className="mx-3 my-2 rounded-xl border-2 border-amberau-500 bg-amberau-50 p-3 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-amberau-600">
          <Lock className="h-3.5 w-3.5" />
          Isolated Simulated OTP Channel
        </span>
        <span className="rounded bg-amberau-500 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
          {secondsLeft}s TTL
        </span>
      </div>

      <p className="mt-1 text-[11px] text-slate-700">
        Sent to <span className="font-mono font-semibold">{otpChallenge.masked_mobile || "XXXXXX0000"}</span> — bypasses LLM context, TTS &amp; audit logs completely.
      </p>

      {otpChallenge.otp && (
        <div className="mt-2 flex items-center justify-between rounded-lg border border-amberau-500/40 bg-white px-3 py-1.5">
          <span className="text-[11px] text-slate-500">Mock SMS Code:</span>
          <span className="font-mono text-base font-bold tracking-[0.25em] text-plum-800">
            {otpChallenge.otp}
          </span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="mt-2.5 flex gap-2">
        <input
          type="password"
          inputMode="numeric"
          maxLength={6}
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
          placeholder="Enter 6-digit OTP"
          className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-mono text-sm tracking-widest focus:border-plum-700 focus:outline-none"
        />
        <button
          type="submit"
          disabled={busy || code.length !== 6}
          className="inline-flex items-center gap-1 rounded-lg bg-plum-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-plum-800 disabled:opacity-50"
        >
          <CheckCircle2 className="h-3.5 w-3.5" />
          Verify
        </button>
      </form>

      {error && (
        <p className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-medium text-rose-700">
          <ShieldAlert className="h-3.5 w-3.5" />
          {error}
        </p>
      )}
    </div>
  );
}
