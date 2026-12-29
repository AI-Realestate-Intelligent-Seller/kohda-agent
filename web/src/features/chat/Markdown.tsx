import { type ReactNode, useMemo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { type FileLinks, openInApp, pageHref } from "@/features/chat/links";

const LINK = "font-medium text-primary underline underline-offset-2";

function Anchor({ href, children }: { href?: string; children?: ReactNode }) {
  if (!href) return <span>{children}</span>; // an address that can't be opened: only its words
  return (
    <a
      href={pageHref(href)}
      target="_blank"
      rel="noreferrer noopener"
      className={LINK}
      onClick={(e) => openInApp(e, href)}
    >
      {children}
    </a>
  );
}

const wordsOf = (node: ReactNode): string =>
  Array.isArray(node) ? node.map(wordsOf).join("") : typeof node === "string" ? node : "";

/** The same, with links to the chat's own files opening them. */
function withFiles(links: FileLinks): Components {
  const open = (id: string, label: ReactNode) => (
    <button type="button" className={`${LINK} text-left`} onClick={() => links.open(id)}>
      {label}
    </button>
  );
  return {
    ...components,
    a: ({ href, children }) => {
      const file = links.find(href ?? "", wordsOf(children));
      return file ? open(file.id, children) : <Anchor href={href}>{children}</Anchor>;
    },
    img: ({ src, alt }) => {
      const file = links.find(typeof src === "string" ? src : "", alt ?? "");
      if (file) return open(file.id, alt || file.name); // the picture itself is under the answer
      return src ? <img src={src} alt={alt} className="mt-3 max-w-full rounded-lg" /> : <span>{alt}</span>;
    },
  };
}

/** Kohda's answers are Markdown. Links open in a new tab; nothing raw (HTML) is rendered. */
const components: Components = {
  p: (props) => <p className="leading-relaxed [&:not(:first-child)]:mt-3" {...props} />,
  a: ({ href, children }) => <Anchor href={href}>{children}</Anchor>,
  ul: (props) => <ul className="mt-3 list-disc space-y-1 pl-5" {...props} />,
  ol: (props) => <ol className="mt-3 list-decimal space-y-1 pl-5" {...props} />,
  h1: (props) => <h3 className="mt-4 text-base font-semibold" {...props} />,
  h2: (props) => <h3 className="mt-4 text-base font-semibold" {...props} />,
  h3: (props) => <h4 className="mt-4 text-sm font-semibold" {...props} />,
  blockquote: (props) => <blockquote className="mt-3 border-l-2 pl-3 text-muted-foreground" {...props} />,
  code: ({ className, children, ...props }) =>
    className ? (
      <code className={`${className} font-mono text-[0.85em]`} {...props}>
        {children}
      </code>
    ) : (
      <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]" {...props}>
        {children}
      </code>
    ),
  pre: (props) => <pre className="mt-3 overflow-x-auto rounded-lg bg-muted p-3 text-sm" {...props} />,
  table: (props) => (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full border-collapse text-sm" {...props} />
    </div>
  ),
  th: (props) => <th className="border-b px-2 py-1.5 text-left font-medium" {...props} />,
  td: (props) => <td className="border-b px-2 py-1.5" {...props} />,
};

export function Markdown({ text, links }: { text: string; links?: FileLinks }) {
  const parts = useMemo(() => (links ? withFiles(links) : components), [links]);
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={parts}>
      {text}
    </ReactMarkdown>
  );
}
