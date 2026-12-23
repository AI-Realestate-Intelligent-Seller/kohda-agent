import { useCallback, useEffect, useRef, useState } from "react";

import { downsample, encodeWav, rms } from "@/lib/wav";

/** Hands each block of microphone samples to the page. Loaded from a blob, so there's no extra file to serve. */
const TAP = `class KohdaTap extends AudioWorkletProcessor {
  process(inputs) { const ch = inputs[0] && inputs[0][0]; if (ch) this.port.postMessage(ch.slice(0)); return true; }
}
registerProcessor("kohda-tap", KohdaTap);`;

export const recorderSupported =
  typeof window !== "undefined" &&
  !!navigator.mediaDevices?.getUserMedia &&
  typeof AudioWorkletNode !== "undefined";

const LOUD = 0.02; // above this a chunk counts as speech
const SPEECH_MS = 250; // this much speech before a pause can end the recording

export type RecordOptions = {
  /** End by itself after a pause once something was said (voice chat). Off for dictation: you press stop. */
  untilPause?: boolean;
  pauseMs?: number;
  /** untilPause only: give up when nothing is said for this long. */
  waitMs?: number;
  maxSeconds?: number;
};

type Session = {
  stream: MediaStream;
  ctx: AudioContext;
  chunks: Float32Array[];
  heard: boolean;
  speech: number;
  lastLoud: number;
  started: number;
  opts: Required<RecordOptions>;
};

function micError(e: unknown): string {
  const name = e instanceof DOMException ? e.name : "";
  if (name === "NotAllowedError" || name === "SecurityError")
    return "Microphone access is blocked. Allow it in your browser's site settings.";
  if (name === "NotFoundError") return "No microphone was found.";
  return "Couldn't start the microphone. Try again.";
}

/**
 * Records the microphone as 16 kHz WAV. onDone gets the recording, or null when nothing was said (untilPause) or it
 * was cancelled; it runs on stop(), on a pause (untilPause), and at maxSeconds.
 */
export function useRecorder(onDone: (wav: Blob | null) => void) {
  const [recording, setRecording] = useState(false);
  const [level, setLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const session = useRef<Session | null>(null);
  const done = useRef(onDone);
  useEffect(() => {
    done.current = onDone;
  });

  const finish = useCallback((keep: boolean) => {
    const s = session.current;
    if (!s) return;
    session.current = null;
    s.stream.getTracks().forEach((t) => t.stop());
    const rate = s.ctx.sampleRate;
    void s.ctx.close();
    setRecording(false);
    setLevel(0);
    if (!keep || (s.opts.untilPause && !s.heard)) {
      done.current(null);
      return;
    }
    const all = new Float32Array(s.chunks.reduce((n, c) => n + c.length, 0));
    let at = 0;
    for (const c of s.chunks) {
      all.set(c, at);
      at += c.length;
    }
    done.current(all.length ? encodeWav(downsample(all, rate)) : null);
  }, []);

  const start = useCallback(
    async (options: RecordOptions = {}) => {
      if (session.current || !recorderSupported) return;
      setError(null);
      const opts = { untilPause: false, pauseMs: 1300, waitMs: 8000, maxSeconds: 240, ...options };
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
      } catch (e) {
        setError(micError(e));
        done.current(null);
        return;
      }
      const ctx = new AudioContext();
      const url = URL.createObjectURL(new Blob([TAP], { type: "application/javascript" }));
      try {
        await ctx.audioWorklet.addModule(url);
      } finally {
        URL.revokeObjectURL(url);
      }
      const node = new AudioWorkletNode(ctx, "kohda-tap");
      const mute = ctx.createGain();
      mute.gain.value = 0;
      ctx.createMediaStreamSource(stream).connect(node).connect(mute).connect(ctx.destination);
      const now = performance.now();
      const s: Session = {
        stream,
        ctx,
        chunks: [],
        heard: false,
        speech: 0,
        lastLoud: now,
        started: now,
        opts,
      };
      session.current = s;
      let shown = 0;
      node.port.onmessage = (e: MessageEvent<Float32Array>) => {
        if (session.current !== s) return;
        const chunk = e.data;
        s.chunks.push(chunk);
        const t = performance.now();
        const loud = rms(chunk);
        if (loud > LOUD) {
          s.speech += (chunk.length / ctx.sampleRate) * 1000;
          s.lastLoud = t;
          if (s.speech > SPEECH_MS) s.heard = true;
        }
        if (t - shown > 80) {
          shown = t;
          setLevel(Math.min(1, loud * 8));
        }
        if (t - s.started > opts.maxSeconds * 1000) finish(true);
        else if (opts.untilPause && s.heard && t - s.lastLoud > opts.pauseMs) finish(true);
        else if (opts.untilPause && !s.heard && t - s.started > opts.waitMs) finish(false);
      };
      setRecording(true);
    },
    [finish],
  );

  const stop = useCallback(() => finish(true), [finish]);
  const cancel = useCallback(() => finish(false), [finish]);

  useEffect(
    () => () => {
      const s = session.current;
      session.current = null;
      s?.stream.getTracks().forEach((t) => t.stop());
      void s?.ctx.close();
    },
    [],
  );

  return { supported: recorderSupported, recording, level, error, start, stop, cancel };
}
