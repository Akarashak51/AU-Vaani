/**
 * Full-duplex browser 16 kHz mono int16 PCM capture & playback engine.
 * - Captures microphone in exact 512-sample (1,024-byte / 32.0 ms) frames for VAD.
 * - Plays streamed 16 kHz int16 PCM TTS frames and flushes instantly on barge_in.
 */
const TARGET_RATE = 16000;
const FRAME_SAMPLES = 512;

function downsampleTo16k(float32, inputRate) {
  if (inputRate === TARGET_RATE) return float32;
  const ratio = inputRate / TARGET_RATE;
  const outLen = Math.max(1, Math.round(float32.length / ratio));
  const result = new Float32Array(outLen);
  for (let i = 0; i < outLen; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(float32.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j += 1) {
      sum += float32[j];
      count += 1;
    }
    result[i] = count > 0 ? sum / count : float32[Math.min(start, float32.length - 1)];
  }
  return result;
}

function floatToInt16Bytes(float32) {
  const buf = new ArrayBuffer(float32.length * 2);
  const view = new DataView(buf);
  for (let i = 0; i < float32.length; i += 1) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buf;
}

export class VoiceAudioEngine {
  constructor({ onFrame, onLevel }) {
    this.onFrame = onFrame;
    this.onLevel = onLevel;
    this.captureCtx = null;
    this.playCtx = null;
    this.stream = null;
    this.processor = null;
    this.source = null;
    this.residual = new Float32Array(0);
    this.muted = false;
    this.nextPlayTime = 0;
    this.activeSources = new Set();
  }

  async startMic() {
    if (this.stream) return;
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    this.captureCtx = new AudioCtx();
    this.source = this.captureCtx.createMediaStreamSource(this.stream);
    this.processor = this.captureCtx.createScriptProcessor(2048, 1, 1);

    this.processor.onaudioprocess = (ev) => {
      if (this.muted) {
        if (this.onLevel) this.onLevel(0);
        return;
      }
      const input = ev.inputBuffer.getChannelData(0);
      let sq = 0;
      for (let i = 0; i < input.length; i += 1) sq += input[i] * input[i];
      const rms = Math.min(1, Math.sqrt(sq / input.length) * 4.5);
      if (this.onLevel) this.onLevel(rms);

      const resampled = downsampleTo16k(input, this.captureCtx.sampleRate);
      const merged = new Float32Array(this.residual.length + resampled.length);
      merged.set(this.residual, 0);
      merged.set(resampled, this.residual.length);

      let offset = 0;
      while (offset + FRAME_SAMPLES <= merged.length) {
        const slice = merged.subarray(offset, offset + FRAME_SAMPLES);
        if (this.onFrame) this.onFrame(floatToInt16Bytes(slice));
        offset += FRAME_SAMPLES;
      }
      this.residual = merged.subarray(offset);
    };

    this.source.connect(this.processor);
    this.processor.connect(this.captureCtx.destination);
  }

  setMuted(flag) {
    this.muted = Boolean(flag);
  }

  enqueuePcm16k(arrayBuffer) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!this.playCtx) {
      this.playCtx = new AudioCtx({ sampleRate: TARGET_RATE });
    }
    if (this.playCtx.state === "suspended") {
      this.playCtx.resume().catch(() => {});
    }
    const view = new DataView(arrayBuffer);
    const n = Math.floor(arrayBuffer.byteLength / 2);
    if (n === 0) return;
    const floats = new Float32Array(n);
    for (let i = 0; i < n; i += 1) {
      floats[i] = view.getInt16(i * 2, true) / 32768;
    }
    const audioBuf = this.playCtx.createBuffer(1, n, TARGET_RATE);
    audioBuf.copyToChannel(floats, 0);

    const node = this.playCtx.createBufferSource();
    node.buffer = audioBuf;
    node.connect(this.playCtx.destination);
    const now = this.playCtx.currentTime;
    const startAt = Math.max(now + 0.015, this.nextPlayTime);
    node.start(startAt);
    this.nextPlayTime = startAt + audioBuf.duration;
    this.activeSources.add(node);
    node.onended = () => this.activeSources.delete(node);
  }

  flushPlayback() {
    for (const node of this.activeSources) {
      try {
        node.stop();
      } catch {
        // already stopped
      }
    }
    this.activeSources.clear();
    if (this.playCtx) {
      this.nextPlayTime = this.playCtx.currentTime;
    }
  }

  stopAll() {
    this.flushPlayback();
    if (this.processor) {
      this.processor.disconnect();
      this.processor = null;
    }
    if (this.source) {
      this.source.disconnect();
      this.source = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.captureCtx) {
      this.captureCtx.close().catch(() => {});
      this.captureCtx = null;
    }
    if (this.playCtx) {
      this.playCtx.close().catch(() => {});
      this.playCtx = null;
    }
    this.residual = new Float32Array(0);
    if (this.onLevel) this.onLevel(0);
  }
}
