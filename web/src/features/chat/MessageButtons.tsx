import { Copy, ExternalLink, Mail, MessageSquareText } from "lucide-react";
import { toast } from "sonner";

import type { ChatButton } from "@/api/types";
import { Button } from "@/components/ui/button";
import { inPanel } from "@/lib/panel";

type Props = { buttons: ChatButton[]; onReply: (text: string) => void; disabled?: boolean };

/** The tappable buttons under an answer (show_buttons): reply, open, copy, text or email. */
export function MessageButtons({ buttons, onReply, disabled }: Props) {
  return (
    <div className="mt-3 flex flex-wrap gap-2">
      {buttons.map((b, i) => {
        const key = `${b.kind}-${i}`;
        if (b.kind === "reply") {
          return (
            <Button
              key={key}
              variant="outline"
              size="sm"
              disabled={disabled}
              onClick={() => onReply(b.value)}
            >
              {b.label}
            </Button>
          );
        }
        if (b.kind === "copy") {
          return (
            <Button
              key={key}
              variant="outline"
              size="sm"
              onClick={() => navigator.clipboard.writeText(b.value).then(() => toast.success("Copied"))}
            >
              <Copy className="size-3.5" aria-hidden />
              {b.label}
            </Button>
          );
        }
        const href =
          b.kind === "open"
            ? b.value
            : b.kind === "text"
              ? `sms:?&body=${encodeURIComponent(b.value)}`
              : `mailto:?${new URLSearchParams({ subject: b.subject ?? "", body: b.value })}`;
        const Icon = b.kind === "open" ? ExternalLink : b.kind === "text" ? MessageSquareText : Mail;
        return (
          <Button key={key} asChild variant="outline" size="sm">
            <a
              href={href}
              target={b.kind === "open" && !connecting(b.value) ? "_blank" : undefined}
              rel="noreferrer noopener"
              onClick={(e) => {
                // in an app's chat panel (an iframe), signing in to Google or GitHub happens in a popup
                if (b.kind === "open" && inPanel() && connecting(b.value)) {
                  e.preventDefault();
                  window.open(b.value, "kohda-connect", "popup,width=520,height=700");
                }
              }}
            >
              <Icon className="size-3.5" aria-hidden />
              {b.label}
            </a>
          </Button>
        );
      })}
    </div>
  );
}

/** Connect buttons (connect_account) stay in this tab: the app's sign-in brings the person straight back to the chat,
 * and a key app's button opens Settings with its key form. */
const connecting = (url: string) =>
  /\/connections\/[a-z_]+\/start\?/.test(url) || /^\/w\/[^/]+\/settings\?connect=/.test(url);
