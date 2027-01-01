import type { ReactNode } from "react";
import { Link } from "react-router";

import { KohdaMark } from "@/components/common/KohdaMark";

/** Where people write about these pages. Empty until the address is chosen: the text then names Google's sign-in screen. */
const CONTACT_EMAIL = "";

const link = "font-medium text-foreground underline underline-offset-4";

/** The frame of /terms and /privacy: readable by anyone, signed in or not. Each Section in `children` is numbered. */
export function LegalPage({
  title,
  updated,
  intro,
  sections,
}: {
  title: string;
  updated: string;
  intro: ReactNode;
  sections: { id: string; title: string; body: ReactNode }[];
}) {
  return (
    <div className="min-h-svh bg-background">
      <title>{`${title} · Kohda`}</title>
      <header className="border-b">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-6 py-4">
          <Link to="/" className="flex items-center gap-2.5 font-semibold">
            <KohdaMark className="size-8 rounded-lg" /> Kohda
          </Link>
          <LegalLinks />
        </div>
      </header>
      <div className="mx-auto grid max-w-5xl gap-10 px-6 py-10 sm:py-14 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <nav aria-label="On this page" className="hidden lg:block">
          <ol className="sticky top-8 space-y-2 text-sm text-muted-foreground">
            {sections.map((s, i) => (
              <li key={s.id}>
                <a className="hover:text-foreground" href={`#${s.id}`}>
                  {i + 1}. {s.title}
                </a>
              </li>
            ))}
          </ol>
        </nav>
        <main className="max-w-2xl">
          <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
          <p className="mt-2 text-sm text-muted-foreground">Last updated {updated}</p>
          <div className="mt-6 space-y-3 text-[15px] leading-relaxed">{intro}</div>
          <div className="mt-10 space-y-9 text-[15px] leading-relaxed">
            {sections.map((s, i) => (
              <section
                key={s.id}
                id={s.id}
                className="scroll-mt-8 space-y-3 [&_ul]:list-disc [&_ul]:space-y-1.5 [&_ul]:pl-5"
              >
                <h2 className="text-lg font-semibold tracking-tight">
                  {i + 1}. {s.title}
                </h2>
                {s.body}
              </section>
            ))}
          </div>
        </main>
      </div>
    </div>
  );
}

/** Terms · Privacy, also under the sign-in and sign-up forms. */
export function LegalLinks() {
  return (
    <nav aria-label="Legal" className="flex gap-4 text-sm text-muted-foreground">
      <Link className="hover:text-foreground hover:underline" to="/terms">
        Terms
      </Link>
      <Link className="hover:text-foreground hover:underline" to="/privacy">
        Privacy
      </Link>
    </nav>
  );
}

export function Contact() {
  return CONTACT_EMAIL ? (
    <p>
      Write to{" "}
      <a className={link} href={`mailto:${CONTACT_EMAIL}`}>
        {CONTACT_EMAIL}
      </a>
      .
    </p>
  ) : (
    <p>
      Write to the support address shown on Google's sign-in screen for Kohda (press the app's name there), or
      ask the owner of your workspace to pass it on.
    </p>
  );
}

export function Out({ href, children }: { href: string; children: ReactNode }) {
  const inside = href.startsWith("/");
  return inside ? (
    <Link className={link} to={href}>
      {children}
    </Link>
  ) : (
    <a className={link} href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  );
}
