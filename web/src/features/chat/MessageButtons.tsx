import { Copy, ExternalLink, Eye, KeyRound, Mail, MessageSquareText, PenLine } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import type { ChatButton } from "@/api/types";
import { Button } from "@/components/ui/button";
import { type FileLinks, openInApp, pageHref } from "@/features/chat/links";
import { QuestionsForm } from "@/features/chat/QuestionsForm";
import { ChatKeyForm } from "@/features/connections/KeyForm";
import { inPanel } from "@/lib/panel";

type Props = {
  buttons: ChatButton[];
  onReply: (text: string) => void;
  disabled?: boolean;
  links?: FileLinks;
};

/** Long labels go on to a second line instead of out of a narrow chat. */
const WRAP = "h-auto min-h-8 max-w-full shrink py-1.5 text-left whitespace-normal";

/** The tappable buttons under an answer (show_buttons): reply, open, copy, text or email. */
export function MessageButtons({ buttons, onReply, disabled, links }: Props) {
  const [asking, setAsking] = useState<ChatButton | null>(null);
  const [keyFor, setKeyFor] = useState<{ workspaceId: string; provider: string } | null>(null);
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
              className={WRAP}
              disabled={disabled}
              onClick={() => onReply(b.value)}
            >
              {b.label}
            </Button>
          );
        }
        if (b.kind === "ask") {
          return (
            <Button
              key={key}
              variant="outline"
              size="sm"
              className={WRAP}
              disabled={disabled}
              aria-expanded={asking === b}
              onClick={() => setAsking(asking === b ? null : b)}
            >
              <PenLine className="size-3.5" aria-hidden />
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
              className={WRAP}
              onClick={() => navigator.clipboard.writeText(b.value).then(() => toast.success("Copied"))}
            >
              <Copy className="size-3.5" aria-hidden />
              {b.label}
            </Button>
          );
        }
        const file = b.kind === "open" && links?.find(b.value, b.label);
        if (file)
          return (
            <Button
              key={key}
              variant="outline"
              size="sm"
              className={WRAP}
              onClick={() => links?.open(file.id)}
            >
              <Eye className="size-3.5" aria-hidden />
              {b.label}
            </Button>
          );
        const needsKey = b.kind === "open" && inPanel() ? keyApp(b.value) : null;
        if (needsKey)
          return (
            <Button
              key={key}
              variant="outline"
              size="sm"
              className={WRAP}
              aria-expanded={!!keyFor}
              onClick={() => setKeyFor(keyFor ? null : needsKey)}
            >
              <KeyRound className="size-3.5" aria-hidden />
              {b.label}
            </Button>
          );
        const href =
          b.kind === "open"
            ? connecting(b.value)
              ? b.value
              : pageHref(b.value)
            : b.kind === "text"
              ? `sms:?&body=${encodeURIComponent(b.value)}`
              : `mailto:${encodeURIComponent(b.to ?? "")}?subject=${encodeURIComponent(b.subject ?? "")}&body=${encodeURIComponent(b.value)}`;
        const Icon = b.kind === "open" ? ExternalLink : b.kind === "text" ? MessageSquareText : Mail;
        return (
          <Button key={key} asChild variant="outline" size="sm" className={WRAP}>
            <a
              href={href}
              target={b.kind === "open" && !connecting(b.value) ? "_blank" : undefined}
              rel="noreferrer noopener"
              onClick={(e) => {
                // in an app's chat panel (an iframe), signing in to Google or GitHub happens in a popup
                if (b.kind === "open" && inPanel() && connecting(b.value)) {
                  e.preventDefault();
                  window.open(b.value, "kohda-connect", "popup,width=520,height=700");
                } else if (b.kind === "open") openInApp(e, href);
              }}
            >
              <Icon className="size-3.5" aria-hidden />
              {b.label}
            </a>
          </Button>
        );
      })}
      {asking && (
        <div className="w-full">
          <QuestionsForm
            key={asking.label}
            questions={[{ question: asking.value }]}
            busy={disabled}
            onSend={([said]) => {
              setAsking(null);
              onReply(`${asking.label}: ${said}`);
            }}
            skip={{ label: "Back", onSkip: () => setAsking(null) }}
          />
        </div>
      )}
      {keyFor && <ChatKeyForm {...keyFor} onDone={() => setKeyFor(null)} />}
    </div>
  );
}

/** Connect buttons (connect_account) stay in this tab: the app's sign-in brings the person straight back to the chat,
 * and a key app's button opens Settings with its key form. */
const connecting = (url: string) =>
  /\/connections\/[a-z_]+\/start\?/.test(url) || /^\/w\/[^/]+\/settings\?connect=/.test(url);

/** A Connect button of an app that takes an API key: whose form to open. */
const keyApp = (url: string) => {
  const found = /^\/w\/([^/]+)\/settings\?connect=([a-z_]+)$/.exec(url);
  return found ? { workspaceId: found[1]!, provider: found[2]! } : null;
};
