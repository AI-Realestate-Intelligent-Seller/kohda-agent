import type { ReactNode } from "react";
import { Link } from "react-router";

import { KohdaMark } from "@/components/common/KohdaMark";

/** The Terms and Conditions. When they change in a way people must accept, change TERMS_VERSION (cloud/models.py). */
export function TermsPage() {
  return (
    <main className="mx-auto max-w-2xl px-6 py-12 sm:py-16">
      <Link to="/" aria-label="Kohda">
        <KohdaMark className="mb-8 size-10 rounded-xl" />
      </Link>
      <h1 className="text-3xl font-semibold tracking-tight">Terms and Conditions</h1>
      <p className="mt-2 text-sm text-muted-foreground">Last updated December 28, 2026</p>
      <div className="mt-8 space-y-8 text-[15px] leading-relaxed">
        <Part title="1. What these terms cover">
          <p>
            These terms are an agreement between you and the team that runs Kohda ("we", "us"). They cover the
            Kohda web app, its chat panel inside other apps, and Kohda in Slack. By creating an account you
            accept them. If you use Kohda for a company, you confirm that you may accept them for it.
          </p>
        </Part>
        <Part title="2. Your account">
          <ul>
            <li>Give your real name and an email address you can read.</li>
            <li>Keep your password to yourself. You are responsible for what happens in your account.</li>
            <li>You must be at least 16, or the age your country requires to agree to these terms.</li>
            <li>Tell us right away if you think someone else has used your account.</li>
          </ul>
        </Part>
        <Part title="3. Workspaces">
          <p>
            A workspace belongs to its owner. Owners and admins choose who joins, which projects are added and
            what Kohda may do there. If you join someone else's workspace, its owner can remove you from it.
          </p>
        </Part>
        <Part title="4. Apps and code you connect">
          <p>
            You choose which accounts, repositories and databases to connect. Connect only what you have the
            right to use. Kohda uses them to do what you ask. You can disconnect an app at any time in
            Settings, and Kohda then deletes its copy of that access.
          </p>
        </Part>
        <Part title="5. Changes Kohda makes for you">
          <p>
            Kohda asks you to confirm before it changes something in a connected app. Read what it shows you
            first. Once you confirm or approve a change, including a code change, it is your decision and your
            responsibility.
          </p>
        </Part>
        <Part title="6. AI can be wrong">
          <p>
            Kohda uses AI. Its answers, code and summaries can be wrong or out of date. Check anything
            important before you rely on it. Kohda does not give legal, medical, tax or financial advice.
          </p>
        </Part>
        <Part title="7. Your content and data">
          <ul>
            <li>
              What you put into Kohda stays yours. So does what Kohda makes for you, as far as the law allows.
            </li>
            <li>
              You let us store and process it so that Kohda can work. This includes sending what is needed to
              the services Kohda runs on, such as AI, hosting, database and email providers.
            </li>
            <li>The answers you give when you sign up are used to set up Kohda for you.</li>
            <li>
              Don't add patient health records or other data that the law says needs a special agreement.
            </li>
          </ul>
        </Part>
        <Part title="8. Fair use">
          <p>Don't use Kohda to:</p>
          <ul>
            <li>break the law or someone else's rights;</li>
            <li>harm, harass, mislead or impersonate people;</li>
            <li>send spam, or create malware;</li>
            <li>get into accounts or systems that aren't yours;</li>
            <li>overload Kohda, or get around its limits and security.</li>
          </ul>
        </Part>
        <Part title="9. Changes, pauses and closing accounts">
          <p>
            Kohda is still growing, so features can change, pause or end. You can stop using it at any time.
            We may suspend or close an account that breaks these terms or puts others at risk.
          </p>
        </Part>
        <Part title="10. Our responsibility">
          <p>
            Kohda is provided as it is, without a promise that it will always be available or free of
            mistakes. As far as the law allows, we are not responsible for indirect losses, such as lost
            profit or lost data. Nothing here limits rights that the law says can't be limited.
          </p>
        </Part>
        <Part title="11. Changes to these terms">
          <p>
            We may update these terms. If a change matters to you, we will tell you in Kohda or by email
            before it takes effect.
          </p>
        </Part>
        <Part title="12. Contact">
          <p>Questions? Reply to any email you get from Kohda.</p>
        </Part>
      </div>
    </main>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3 [&_ul]:list-disc [&_ul]:space-y-1.5 [&_ul]:pl-5">
      <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}
