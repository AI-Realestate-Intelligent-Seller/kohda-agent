import { useCallback, useRef, useState } from "react";

import { useAppSelector } from "@/app/hooks";
import { errorMessage } from "@/api/errors";
import { selectMicLanguage } from "@/features/settings/uiSlice";
import { transcribeAudio, useVoiceStatusQuery, type VoiceService } from "@/features/voice/voiceApi";
import { recorderSupported, useRecorder } from "@/hooks/useRecorder";
import { speechRecognitionSupported, useSpeechRecognition } from "@/hooks/useSpeechRecognition";
import { browserLang } from "@/lib/languages";

export type VoiceInputState = "idle" | "recording" | "transcribing";

type Options = {
  /** Leave out with `service`. */
  workspaceId?: string;
  service?: VoiceService;
  /** One thing said, ending at a pause (voice chat); otherwise dictation until stop(). */
  utterance?: boolean;
  /** What was said. "" when nothing was (or it failed: see error). Dictation in the browser sends each phrase. */
  onText: (text: string) => void;
};

/**
 * The mic. Gemini writes out the recording when Kohda has its key (GET /voice); otherwise the browser's own speech
 * recognition, where there is one. mode null: neither, so the mic is hidden.
 */
export function useVoiceInput({ workspaceId = "", service, utterance = false, onText }: Options) {
  const asked = useVoiceStatusQuery({ workspaceId }, { skip: !!service });
  const status = service ? { data: service.status, isLoading: false } : asked;
  const language = useAppSelector(selectMicLanguage);
  const gemini = !!status.data?.transcribe && recorderSupported;
  const mode = gemini ? "gemini" : status.isLoading ? null : speechRecognitionSupported ? "browser" : null;
  const [transcribing, setTranscribing] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const heard = useRef("");
  const abort = useRef<AbortController | null>(null);

  const recorder = useRecorder((wav) => {
    if (!wav) {
      onText("");
      return;
    }
    const a = new AbortController();
    abort.current = a;
    setTranscribing(true);
    (service
      ? service.transcribe(wav, language, a.signal)
      : transcribeAudio(workspaceId, wav, language, a.signal)
    )
      .then((text) => onText(text.trim()))
      .catch((e: unknown) => {
        if (a.signal.aborted) return;
        setFailed(errorMessage(e));
        onText("");
      })
      .finally(() => {
        if (abort.current === a) abort.current = null;
        setTranscribing(false);
      });
  });

  const browser = useSpeechRecognition({
    continuous: !utterance,
    lang: browserLang(language),
    onFinal: (text) => {
      if (utterance) heard.current = `${heard.current} ${text}`.trim();
      else onText(text);
    },
    onEnd: () => {
      if (!utterance) return;
      const text = heard.current;
      heard.current = "";
      onText(text);
    },
  });

  const { start: record, stop: endRecording, cancel: dropRecording } = recorder;
  const { start: listen, stop: endListening } = browser;

  const start = useCallback(() => {
    setFailed(null);
    if (mode === "gemini") void record({ untilPause: utterance, maxSeconds: utterance ? 90 : 240 });
    else if (mode === "browser") {
      heard.current = "";
      listen();
    }
  }, [mode, utterance, record, listen]);

  const stop = useCallback(() => {
    if (mode === "gemini") endRecording();
    else endListening();
  }, [mode, endRecording, endListening]);

  /** Stops without sending anything (closing voice chat). */
  const cancel = useCallback(() => {
    abort.current?.abort();
    dropRecording();
    endListening();
  }, [dropRecording, endListening]);

  const state: VoiceInputState = transcribing
    ? "transcribing"
    : recorder.recording || browser.listening
      ? "recording"
      : "idle";

  return {
    mode,
    supported: !!mode,
    state,
    level: recorder.level,
    interim: mode === "browser" ? browser.interim : "",
    error: failed ?? recorder.error ?? browser.error,
    start,
    stop,
    cancel,
  };
}
