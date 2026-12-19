import React, { useCallback, useEffect, useRef, useState } from "react";
import ComplianceBanner from "./components/common/ComplianceBanner.jsx";
import SoftphonePane from "./components/softphone/SoftphonePane.jsx";
import ConsolePane from "./components/console/ConsolePane.jsx";
import { api, wsBaseUrl } from "./utils/api.js";
import { VoiceAudioEngine } from "./utils/audioEngine.js";

let msgCounter = 1;
const nextId = () => `m_${msgCounter++}`;

export default function App() {
  const [readiness, setReadiness] = useState(null);
  const [mockVoice, setMockVoice] = useState(false);
  const mockVoiceRef = useRef(false);
  const lastReplyRef = useRef({ text: "", language: "" });
  useEffect(() => {
    mockVoiceRef.current = mockVoice;
  }, [mockVoice]);

  // ---- Free browser voice (no AWS): Web Speech API for STT + speechSynthesis for TTS ----
  const recogRef = useRef(null);
  const recogWantedRef = useRef(false);
  const speakingRef = useRef(false);
  const mutedRef = useRef(false);
  const languageRef = useRef("auto");
  const listenAnnouncedRef = useRef(false);

  const startBrowserSTT = useCallback(() => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR || recogRef.current || speakingRef.current || mutedRef.current) return;
    const r = new SR();
    r.continuous = true;
    r.interimResults = false;
    r.lang = languageRef.current === "hi" || languageRef.current === "hi-IN" ? "hi-IN" : "en-IN";
    r.onstart = () => {
      if (!listenAnnouncedRef.current) {
        listenAnnouncedRef.current = true;
        pushMsg({ role: "system", text: `🎤 Browser listening (${r.lang}) — speak now` });
      }
    };
    r.onresult = (ev) => {
      for (let i = ev.resultIndex; i < ev.results.length; i += 1) {
        const text = ev.results[i][0].transcript.trim();
        if (!ev.results[i].isFinal) {
          setCallError(`Hearing: ${text}`);
          continue;
        }
        setCallError("");
        if (text && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({ type: "text.fallback", text }));
        }
      }
    };
    r.onerror = (e) => {
      if (e.error === "no-speech" || e.error === "aborted") return;
      const hints = {
        "not-allowed": "Microphone permission blocked. Click the lock icon in the address bar and allow Microphone, then reload.",
        "service-not-allowed": "Speech service blocked by the browser. Use Microsoft Edge or Google Chrome (not Brave/Firefox).",
        "audio-capture": "No microphone found. Check Windows Settings > Sound > Input.",
        network: "Speech recognition needs internet and a browser that allows its speech service (use Edge or Chrome).",
        "language-not-supported": "This language is not supported by your browser's speech service.",
      };
      setCallError(`Voice error (${e.error}): ${hints[e.error] || "see browser console"}`);
      if (e.error === "not-allowed" || e.error === "service-not-allowed" || e.error === "audio-capture") {
        recogWantedRef.current = false;
      }
    };
    r.onend = () => {
      recogRef.current = null;
      if (recogWantedRef.current && !speakingRef.current && !mutedRef.current) {
        setTimeout(() => startBrowserSTT(), 400);
      }
    };
    recogRef.current = r;
    try {
      r.start();
    } catch {
      recogRef.current = null;
    }
  }, []);

  const stopBrowserSTT = useCallback(() => {
    try {
      recogRef.current?.stop();
    } catch {
      /* ignore */
    }
  }, []);

  // Browser text-to-speech (used when AWS Polly is unavailable / free browser-voice mode).
  const speakInBrowser = useCallback((text, language) => {
    try {
      if (!text || !("speechSynthesis" in window)) return;
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = language === "hi" || language === "hi-IN" ? "hi-IN" : "en-IN";
      speakingRef.current = true;
      stopBrowserSTT(); // do not listen to ourselves
      const done = () => {
        speakingRef.current = false;
        if (recogWantedRef.current) setTimeout(() => startBrowserSTT(), 300);
      };
      u.onend = done;
      u.onerror = done;
      window.speechSynthesis.speak(u);
    } catch {
      speakingRef.current = false;
    }
  }, [startBrowserSTT, stopBrowserSTT]);
  const [supervisorToken, setSupervisorToken] = useState("change-me-supervisor-token");
  const [adminToken, setAdminToken] = useState("change-me-admin-token");

  const [session, setSession] = useState(null);
  const [sessionDetail, setSessionDetail] = useState(null);
  const [callActive, setCallActive] = useState(false);
  const [callSeconds, setCallSeconds] = useState(0);
  const [wsConnected, setWsConnected] = useState(false);
  const [language, setLanguage] = useState("auto");
  const [consent, setConsent] = useState(true);

  const [micActive, setMicActive] = useState(false);
  const [muted, setMuted] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const [assistantSpeaking, setAssistantSpeaking] = useState(false);

  const [messages, setMessages] = useState([]);
  const [otpChallenge, setOtpChallenge] = useState(null);
  const [otpBusy, setOtpBusy] = useState(false);
  const [otpError, setOtpError] = useState("");
  const [sampleBusy, setSampleBusy] = useState(false);
  const [callError, setCallError] = useState("");

  const [fsmLog, setFsmLog] = useState([]);
  const [lastMetrics, setLastMetrics] = useState(null);
  const [flags, setFlags] = useState({
    voice_enabled: true,
    card_writes_enabled: true,
    kb_strict_mode: true,
  });
  const [flagStatus, setFlagStatus] = useState("");
  const [liveEscalations, setLiveEscalations] = useState([]);
  const [supWsConnected, setSupWsConnected] = useState(false);

  const wsRef = useRef(null);
  const audioRef = useRef(null);
  const sessionRef = useRef(null);
  sessionRef.current = session;

  const pushMsg = useCallback((msg) => {
    setMessages((prev) => [...prev, { id: nextId(), ...msg }]);
  }, []);

  const refreshSessionDetail = useCallback(async (sessObj) => {
    const s = sessObj || sessionRef.current;
    if (!s) return;
    try {
      const detail = await api.getSession(s.session_id, s.ws_token);
      setSessionDetail(detail);
      setSession((prev) => (prev ? { ...prev, state: detail.state } : prev));
    } catch {
      // ignore transient poll failures
    }
  }, []);

  // Poll /api/v1/ready
  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const data = await api.ready();
        if (active) setReadiness(data);
      } catch (err) {
        if (active) setReadiness(err.payload || { status: "degraded" });
      }
    };
    poll();
    const id = setInterval(poll, 15000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, []);

  // Live Supervisor WebSocket
  useEffect(() => {
    if (!supervisorToken) return undefined;
    const ws = new WebSocket(`${wsBaseUrl()}/ws/supervisor?token=${encodeURIComponent(supervisorToken)}`);
    ws.onopen = () => setSupWsConnected(true);
    ws.onclose = () => setSupWsConnected(false);
    ws.onerror = () => setSupWsConnected(false);
    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data);
        if (data.type === "escalation.new" && data.payload) {
          setLiveEscalations((prev) => [data.payload, ...prev]);
        }
      } catch {
        // ignore non-JSON
      }
    };
    return () => ws.close();
  }, [supervisorToken]);

  // Call duration timer
  useEffect(() => {
    if (!callActive) return undefined;
    const id = setInterval(() => setCallSeconds((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [callActive]);

  const handleStartCall = async () => {
    setCallError("");
    setMessages([]);
    setFsmLog([]);
    setLastMetrics(null);
    setOtpChallenge(null);
    setOtpError("");
    setCallSeconds(0);

    try {
      const created = await api.createSession({
        preferred_language: language,
        provider_stack: "aws",
        consent_acknowledged: consent,
        channel: "WEB_SOFTPHONE",
      });
      setSession(created);
      setCallActive(true);
      pushMsg({ role: "system", text: `Call connected · ${created.interaction_id}` });
      pushMsg({
        role: "assistant",
        text: "Namaste! Main AU Vaani hoon — ek AI voice assistant prototype, jo simulated bank data use karta hai. Kripya apna PIN, password, ya CVV mat batayiye. Aap Hindi, English, ya Hinglish mein baat kar sakte hain — main aapki kya madad kar sakti hoon?",
        language: "hinglish",
      });

      const mockQs = mockVoice ? "&mock=1" : "";
      const ws = new WebSocket(
        `${wsBaseUrl()}/ws/call/${encodeURIComponent(created.session_id)}?token=${encodeURIComponent(created.ws_token)}${mockQs}`
      );
      ws.binaryType = "arraybuffer";
      wsRef.current = ws;

      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => {
        setWsConnected(false);
        setAssistantSpeaking(false);
      };
      ws.onerror = () => setCallError("WebSocket connection error. Verify backend is running on port 8000.");

      ws.onmessage = (ev) => {
        if (ev.data instanceof ArrayBuffer) {
          audioRef.current?.enqueuePcm16k(ev.data);
          return;
        }
        let data;
        try {
          data = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (data.type === "transcript.final") {
          pushMsg({ role: "caller", text: data.text, language: data.detected_language });
        } else if (data.type === "assistant.text") {
          pushMsg({
            role: "assistant",
            text: data.text,
            language: data.language,
            citations: data.citations || [],
            disclaimer_applied: Boolean(data.disclaimer_applied),
            nlu_engine: data.nlu_engine || null,
          });
          lastReplyRef.current = { text: data.text, language: data.language };
          if (mockVoiceRef.current) speakInBrowser(data.text, data.language);
          refreshSessionDetail(created);
        } else if (data.type === "fsm.transition") {
          setSession((prev) => (prev ? { ...prev, state: data.to_state } : prev));
          setFsmLog((prev) => [data, ...prev]);
        } else if (data.type === "sim_sms.otp") {
          setOtpChallenge(data);
          setOtpError("");
        } else if (data.type === "tts.start") {
          setAssistantSpeaking(true);
        } else if (data.type === "tts.error") {
          setAssistantSpeaking(false);
          speakInBrowser(lastReplyRef.current.text, lastReplyRef.current.language);
        } else if (data.type === "tts.end") {
          setAssistantSpeaking(false);
        } else if (data.type === "barge_in") {
          audioRef.current?.flushPlayback();
          setAssistantSpeaking(false);
          pushMsg({ role: "system", text: "Caller interrupted (barge-in) — TTS flushed" });
        } else if (data.type === "handoff.triggered") {
          pushMsg({ role: "system", text: `Warm handoff dispatched → ${data.department}` });
        } else if (data.type === "metrics.turn") {
          setLastMetrics(data);
        } else if (data.type === "error") {
          setCallError(`${data.code}: ${data.message}`);
        }
      };

      const engine = new VoiceAudioEngine({
        onFrame: (buf) => {
          if (wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(buf);
          }
        },
        onLevel: (lvl) => setAudioLevel(lvl),
      });
      audioRef.current = engine;
      try {
        if (mockVoiceRef.current) {
          // Free mode: browser speech recognition instead of AWS Transcribe.
          const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
          if (!SR) throw new Error("no SpeechRecognition");
          recogWantedRef.current = true;
          mutedRef.current = false;
          listenAnnouncedRef.current = false;
          pushMsg({ role: "system", text: "Free voice mode ON (browser mic + browser voice). You should hear: 'Voice check'." });
          speakInBrowser("Voice check. A U Vaani is ready.", "en");
          startBrowserSTT();
        } else {
          await engine.startMic();
        }
        setMicActive(true);
        setMuted(false);
      } catch {
        setMicActive(false);
        pushMsg({ role: "system", text: "Microphone unavailable — continuing in text.fallback mode" });
      }
      await refreshSessionDetail(created);
    } catch (err) {
      setCallError(err.message);
      setCallActive(false);
    }
  };

  const handleEndCall = async () => {
    recogWantedRef.current = false;
    stopBrowserSTT();
    try {
      window.speechSynthesis?.cancel();
    } catch {
      /* ignore */
    }
    audioRef.current?.stopAll();
    wsRef.current?.close();
    wsRef.current = null;
    if (session) {
      try {
        await api.endSession(session.session_id, session.ws_token);
      } catch {
        // ignore if already expired
      }
      setSession((prev) => (prev ? { ...prev, state: "CLOSED" } : prev));
    }
    setCallActive(false);
    setWsConnected(false);
    setMicActive(false);
    setAssistantSpeaking(false);
    setOtpChallenge(null);
    pushMsg({ role: "system", text: "Call ended · ephemeral tokens purged" });
  };

  const handleToggleMute = () => {
    const next = !muted;
    setMuted(next);
    mutedRef.current = next;
    if (recogWantedRef.current) {
      if (next) stopBrowserSTT();
      else startBrowserSTT();
    }
    audioRef.current?.setMuted(next);
  };

  const handleLanguageChange = (nextLang) => {
    setLanguage(nextLang);
    languageRef.current = nextLang;
    if (recogRef.current) stopBrowserSTT(); // restarts with the new language
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "language.override", language: nextLang }));
    }
  };

  const handleSendText = (text) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "text.fallback", text }));
    } else {
      setCallError("WebSocket is not connected. Restart the call to send messages.");
    }
  };

  const handleVerifyOtp = async (code) => {
    if (!session) return;
    setOtpBusy(true);
    setOtpError("");
    try {
      const res = await api.verifyOtp(session.session_id, session.ws_token, code);
      setOtpChallenge(null);
      setSession((prev) => (prev ? { ...prev, state: res.state } : prev));
      setFsmLog((prev) => [
        { from_state: "OTP_PENDING", to_state: res.state, reason: "ISOLATED_OTP_VERIFIED", ts: res.verified_at },
        ...prev,
      ]);
      pushMsg({
        role: "system",
        text: `Authenticated via isolated OTP channel · ${res.customer_display_name} (${res.cif_masked})`,
      });
      await refreshSessionDetail(session);
    } catch (err) {
      setOtpError(err.message);
      await refreshSessionDetail(session);
    } finally {
      setOtpBusy(false);
    }
  };

  const handleReplaySample = async (recId) => {
    if (!session) return;
    setSampleBusy(true);
    setCallError("");
    try {
      const res = await api.replaySampleAudio(session.session_id, session.ws_token, recId, mockVoice);
      pushMsg({ role: "caller", text: `[${recId}] ${res.transcript}`, language: res.language });
      pushMsg({
        role: "assistant",
        text: res.reply_text,
        language: res.language,
        citations: res.citations || [],
        disclaimer_applied: Boolean(res.disclaimer_applied),
      });
      speakInBrowser(res.reply_text, res.language);
      await refreshSessionDetail(session);
    } catch (err) {
      setCallError(err.message);
    } finally {
      setSampleBusy(false);
    }
  };

  const handleToggleFlag = async (key, nextVal) => {
    setFlagStatus("Updating...");
    try {
      const res = await api.updateFlags(adminToken, { [key]: nextVal });
      const f = res.flags || {};
      setFlags({
        voice_enabled: f.voice_enabled === "1",
        card_writes_enabled: f.card_writes_enabled === "1",
        kb_strict_mode: f.kb_strict_mode === "1",
      });
      setFlagStatus("Saved");
      setTimeout(() => setFlagStatus(""), 2000);
    } catch (err) {
      setFlagStatus(`Error: ${err.message}`);
    }
  };

  return (
    <div className="flex h-screen flex-col bg-slate-100">
      <ComplianceBanner
        readiness={readiness}
        mockVoice={mockVoice}
        onToggleMockVoice={setMockVoice}
        supervisorToken={supervisorToken}
        adminToken={adminToken}
        onSaveTokens={(sup, adm) => {
          setSupervisorToken(sup);
          setAdminToken(adm);
        }}
      />

      <main className="grid flex-1 grid-cols-1 lg:grid-cols-12 gap-4 p-4 overflow-hidden">
        <div className="lg:col-span-5 h-full min-h-0">
          <SoftphonePane
            session={session}
            callActive={callActive}
            callSeconds={callSeconds}
            wsConnected={wsConnected}
            language={language}
            onLanguageChange={handleLanguageChange}
            consent={consent}
            onConsentChange={setConsent}
            micActive={micActive}
            muted={muted}
            audioLevel={audioLevel}
            assistantSpeaking={assistantSpeaking}
            messages={messages}
            otpChallenge={otpChallenge}
            otpBusy={otpBusy}
            otpError={otpError}
            onStartCall={handleStartCall}
            onEndCall={handleEndCall}
            onToggleMute={handleToggleMute}
            onSendText={handleSendText}
            onVerifyOtp={handleVerifyOtp}
            onReplaySample={handleReplaySample}
            sampleBusy={sampleBusy}
            callError={callError}
          />
        </div>

        <div className="lg:col-span-7 h-full min-h-0">
          <ConsolePane
            session={session}
            sessionDetail={sessionDetail}
            fsmLog={fsmLog}
            lastMetrics={lastMetrics}
            flags={flags}
            onToggleFlag={handleToggleFlag}
            flagStatus={flagStatus}
            supervisorToken={supervisorToken}
            liveEscalations={liveEscalations}
            supWsConnected={supWsConnected}
          />
        </div>
      </main>
    </div>
  );
}
