import { KohdaFace } from "@/components/kohda/KohdaFace";
import { cn } from "@/lib/utils";

/** Kohda's mark: the bot from the chat, blinking now and then, on a rounded square. It fits any size. */
export function KohdaMark({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "kohda-alive @container-size inline-flex size-8 items-center justify-center rounded-lg bg-primary/10",
        className,
      )}
      aria-hidden
    >
      <span className="text-[40cqw] leading-none">
        <KohdaFace />
      </span>
    </span>
  );
}
