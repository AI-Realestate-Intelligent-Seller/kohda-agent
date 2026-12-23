import "@/components/kohda/kohda.css";

export type KohdaExpression = "idle" | "listening" | "working" | "ready" | "speaking";

export function KohdaFace({
  showMessage = false,
  expression = "idle",
}: {
  showMessage?: boolean;
  expression?: KohdaExpression;
}) {
  return (
    <span className="kohda-face" data-expression={expression} aria-hidden="true">
      <span className="kohda-face-head">
        <span className="kohda-face-visor" />
      </span>
      {showMessage && <span className="kohda-face-message" />}
    </span>
  );
}
