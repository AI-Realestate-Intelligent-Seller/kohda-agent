import { ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, NavLink } from "react-router";

import type { ThreadSummary } from "@/api/types";
import { Skeleton } from "@/components/ui/skeleton";
import { useBookmarkedAnswersQuery, useThreadsQuery } from "@/features/chat/chatApi";
import { ChatOptions } from "@/features/chat/ChatOptions";
import { useCurrentWorkspace } from "@/features/workspaces/useWorkspace";
import { cn } from "@/lib/utils";

const TITLE = "mb-1 px-2.5 text-xs font-medium text-muted-foreground";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mb-4">
      <h2 className={TITLE}>{title}</h2>
      {children}
    </section>
  );
}

function Chats({ label, chats }: { label: string; chats: ThreadSummary[] }) {
  const workspace = useCurrentWorkspace();
  return (
    <nav aria-label={label} className="space-y-0.5">
      {chats.map((t) => (
        <div key={t.id} className="group relative">
          <NavLink
            to={`/w/${workspace.id}/chat/${t.id}`}
            className={({ isActive }) =>
              cn(
                "block truncate rounded-md py-1.5 pr-9 pl-2.5 text-sm transition-colors",
                isActive
                  ? "bg-accent text-accent-foreground"
                  : "text-sidebar-foreground/80 group-hover:bg-accent/60",
              )
            }
            title={t.title}
          >
            {t.title}
          </NavLink>
          <ChatOptions
            as="menu"
            workspaceId={workspace.id}
            chat={t}
            className="absolute top-0.5 right-0.5 size-7 text-muted-foreground"
          />
        </div>
      ))}
    </nav>
  );
}

/** Put away, not deleted: loaded only when opened. */
function Archived() {
  const workspace = useCurrentWorkspace();
  const [open, setOpen] = useState(false);
  const { data } = useThreadsQuery({ workspaceId: workspace.id, archived: true }, { skip: !open });
  return (
    <section className="mb-4">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className={cn(TITLE, "flex items-center gap-1 hover:text-foreground")}
      >
        Archived chats
        <ChevronRight className={cn("size-3 transition-transform", open && "rotate-90")} aria-hidden />
      </button>
      {open && data && !data.length && (
        <p className="px-2.5 py-1 text-xs text-muted-foreground">No archived chats.</p>
      )}
      {open && !!data?.length && <Chats label="Archived chats" chats={data} />}
    </section>
  );
}

/** The person's chats in the sidebar: bookmarked ones, bookmarked answers, recent ones, and the archive. */
export function ThreadList() {
  const workspace = useCurrentWorkspace();
  const { data = [], isLoading } = useThreadsQuery({ workspaceId: workspace.id });
  const { data: answers = [] } = useBookmarkedAnswersQuery({ workspaceId: workspace.id });
  const bookmarked = data.filter((t) => t.bookmarked);
  const recent = data.filter((t) => !t.bookmarked);
  return (
    <div className="pb-3">
      {!!bookmarked.length && (
        <Section title="Bookmarked chats">
          <Chats label="Bookmarked chats" chats={bookmarked} />
        </Section>
      )}
      {!!answers.length && (
        <Section title="Bookmarked responses">
          <nav aria-label="Bookmarked responses" className="space-y-0.5">
            {answers.map((a) => (
              <Link
                key={`${a.threadId}-${a.id}`}
                to={`/w/${workspace.id}/chat/${a.threadId}#${a.id}`}
                className="block truncate rounded-md px-2.5 py-1.5 text-sm text-sidebar-foreground/80 transition-colors hover:bg-accent/60"
                title={`${a.text} (${a.title})`}
              >
                {a.text}
              </Link>
            ))}
          </nav>
        </Section>
      )}
      <Section title="Recent chats">
        {isLoading ? (
          <div className="space-y-2 px-2 py-1">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-5 w-full" />
            ))}
          </div>
        ) : recent.length ? (
          <Chats label="Recent chats" chats={recent} />
        ) : (
          <p className="px-2.5 py-1 text-xs text-muted-foreground">
            {bookmarked.length ? "No other chats." : "No chats yet."}
          </p>
        )}
      </Section>
      <Archived />
    </div>
  );
}
