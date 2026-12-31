import {
  Archive,
  ArchiveRestore,
  Bookmark,
  Download,
  Loader2,
  type LucideIcon,
  MoreHorizontal,
  Share2,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import type { ThreadSummary } from "@/api/types";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { downloadChat, useDeleteThreadMutation, useKeepThreadMutation } from "@/features/chat/chatApi";
import { ShareDialog } from "@/features/chat/ShareDialog";
import { cn } from "@/lib/utils";

export type OptionsChat = Pick<ThreadSummary, "id" | "title" | "bookmarked" | "archived">;

type Option = {
  key: string;
  label: string;
  icon: LucideIcon;
  run: () => void;
  on?: boolean;
  busy?: boolean;
  danger?: boolean;
};

type Props = {
  workspaceId: string;
  chat: OptionsChat;
  /** "bar": a row of icons (the chat's top bar). "menu": three dots (the sidebar, and small screens). */
  as: "bar" | "menu";
  className?: string;
};

/** Share, bookmark, archive, download and delete one chat. */
export function ChatOptions({ workspaceId, chat, as, className }: Props) {
  const arg = { workspaceId, threadId: chat.id };
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [keep] = useKeepThreadMutation();
  const [remove, removing] = useDeleteThreadMutation();
  const [open, setOpen] = useState<"share" | "delete" | null>(null);
  const [downloading, setDownloading] = useState(false);

  const change = async (what: { bookmarked?: boolean; archived?: boolean }) => {
    try {
      await keep({ ...arg, ...what }).unwrap();
      if (what.archived)
        toast.success("Chat archived", {
          action: { label: "Undo", onClick: () => void change({ archived: false }) },
        });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const download = async () => {
    setDownloading(true);
    try {
      await downloadChat(workspaceId, chat);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setDownloading(false);
    }
  };
  const onDelete = async () => {
    try {
      await remove(arg).unwrap();
      setOpen(null);
      if (pathname.endsWith(`/chat/${chat.id}`)) navigate(`/w/${workspaceId}/chat`, { replace: true });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const options: Option[] = [
    { key: "share", label: "Share chat", icon: Share2, run: () => setOpen("share") },
    {
      key: "bookmark",
      label: chat.bookmarked ? "Remove bookmark" : "Bookmark chat",
      icon: Bookmark,
      on: !!chat.bookmarked,
      run: () => void change({ bookmarked: !chat.bookmarked }),
    },
    {
      key: "archive",
      label: chat.archived ? "Unarchive chat" : "Archive chat",
      icon: chat.archived ? ArchiveRestore : Archive,
      run: () => void change({ archived: !chat.archived }),
    },
    {
      key: "download",
      label: "Download chat",
      icon: Download,
      busy: downloading,
      run: () => void download(),
    },
    { key: "delete", label: "Delete chat", icon: Trash2, danger: true, run: () => setOpen("delete") },
  ];
  const picture = ({ icon: Icon, on, busy }: Option) =>
    busy ? (
      <Loader2 className="size-4 animate-spin" aria-hidden />
    ) : (
      <Icon className={cn("size-4", on && "fill-primary text-primary")} aria-hidden />
    );

  return (
    <>
      {as === "bar" ? (
        <div role="group" aria-label="Chat options" className={cn("flex items-center", className)}>
          {options.map((o) => (
            <Tooltip key={o.key}>
              <TooltipTrigger asChild>
                <Button variant="ghost" size="icon-sm" aria-label={o.label} disabled={o.busy} onClick={o.run}>
                  {picture(o)}
                </Button>
              </TooltipTrigger>
              <TooltipContent>{o.label}</TooltipContent>
            </Tooltip>
          ))}
        </div>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon-sm"
              className={className}
              aria-label={`Options for ${chat.title}`}
            >
              {downloading ? (
                <Loader2 className="size-4 animate-spin" aria-hidden />
              ) : (
                <MoreHorizontal className="size-4" aria-hidden />
              )}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-48">
            {options.map((o) => (
              <div key={o.key}>
                {o.danger && <DropdownMenuSeparator />}
                <DropdownMenuItem
                  className="gap-2"
                  variant={o.danger ? "destructive" : "default"}
                  disabled={o.busy}
                  onSelect={o.run}
                >
                  {picture(o)}
                  {o.label}
                </DropdownMenuItem>
              </div>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {open === "share" && <ShareDialog {...arg} onClose={() => setOpen(null)} />}
      <ConfirmDialog
        open={open === "delete"}
        title="Delete this chat?"
        description={`"${chat.title}" is removed for good, with its messages and its share link.`}
        confirmLabel="Delete"
        busy={removing.isLoading}
        onConfirm={() => void onDelete()}
        onOpenChange={(v) => !v && setOpen(null)}
      />
    </>
  );
}
