import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

/** Kohda's answers are Markdown. Links open in a new tab; nothing raw (HTML) is rendered. */
const components: Components = {
  p: (props) => <p className="leading-relaxed [&:not(:first-child)]:mt-3" {...props} />,
  a: ({ href, ...props }) => (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="font-medium text-primary underline underline-offset-2"
      {...props}
    />
  ),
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

export function Markdown({ text }: { text: string }) {
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
      {text}
    </ReactMarkdown>
  );
}
