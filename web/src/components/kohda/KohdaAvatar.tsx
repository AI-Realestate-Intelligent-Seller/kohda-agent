import "@/components/kohda/kohda.css";

export type KohdaAvatarState = "idle" | "listening" | "thinking" | "speaking";

/** Voice mode's assistant: a person with a headset who leans in and reacts to your voice level while listening
 *  (--kohda-voice-level on a parent), looks up while thinking, and talks while the answer is read aloud. */
export function KohdaAvatar({ state }: { state: KohdaAvatarState }) {
  return (
    <svg className="kohda-avatar" data-state={state} viewBox="0 0 200 220" aria-hidden="true">
      <circle className="kohda-avatar-ring kohda-avatar-ring-outer" cx="100" cy="108" r="96" />
      <circle className="kohda-avatar-ring" cx="100" cy="108" r="84" />
      <g className="kohda-avatar-waves">
        <path d="M156 92 q10 14 0 28" />
        <path d="M166 82 q18 24 0 48" />
        <path d="M44 92 q-10 14 0 28" />
        <path d="M34 82 q-18 24 0 48" />
      </g>
      <g className="kohda-avatar-body">
        <path className="kohda-avatar-jacket" d="M28 220 C32 174 62 152 100 152 C138 152 168 174 172 220 Z" />
        <path className="kohda-avatar-shirt" d="M82 153 L100 186 L118 153 Z" />
        <path className="kohda-avatar-lapel" d="M82 153 L94 196 M118 153 L106 196" />
        <rect className="kohda-avatar-skin-shade" x="88" y="126" width="24" height="32" rx="9" />
        <g className="kohda-avatar-head">
          <ellipse className="kohda-avatar-skin" cx="62" cy="100" rx="7" ry="10" />
          <ellipse className="kohda-avatar-skin" cx="138" cy="100" rx="7" ry="10" />
          <ellipse className="kohda-avatar-skin" cx="100" cy="96" rx="38" ry="44" />
          <path
            className="kohda-avatar-hair"
            d="M60 96 C56 60 76 44 102 44 C128 44 146 62 140 96 C136 78 124 68 112 66 C98 74 78 74 66 72 C62 80 60 88 60 96 Z"
          />
          <path className="kohda-avatar-brow" d="M78 86 q8 -5 16 0" />
          <path className="kohda-avatar-brow" d="M106 86 q8 -5 16 0" />
          <g className="kohda-avatar-eyes">
            <ellipse cx="86" cy="98" rx="3.6" ry="4.4" />
            <ellipse cx="114" cy="98" rx="3.6" ry="4.4" />
          </g>
          <path className="kohda-avatar-smile" d="M91 118 q9 7 18 0" />
          <ellipse className="kohda-avatar-mouth" cx="100" cy="120" rx="7.5" ry="5" />
          <path className="kohda-avatar-headset" d="M58 100 C56 48 144 48 142 100" />
          <rect className="kohda-avatar-earpiece" x="53" y="90" width="10" height="20" rx="4" />
          <rect className="kohda-avatar-earpiece" x="137" y="90" width="10" height="20" rx="4" />
          <path className="kohda-avatar-headset kohda-avatar-boom" d="M142 108 C141 124 130 130 116 130" />
          <circle className="kohda-avatar-mic" cx="114" cy="130" r="3.5" />
        </g>
      </g>
      <g className="kohda-avatar-dots">
        <circle cx="146" cy="40" r="4" />
        <circle cx="158" cy="40" r="4" />
        <circle cx="170" cy="40" r="4" />
      </g>
    </svg>
  );
}
