import { Contact, LegalPage, Out } from "@/features/legal/LegalPage";

/** The Terms and Conditions (/terms). When they change in a way people must accept, change TERMS_VERSION (cloud/models.py). */
export function TermsPage() {
  return (
    <LegalPage
      title="Terms and Conditions"
      updated="January 1, 2027"
      intro={
        <p>
          Please read these terms before you use Kohda. They say what you can expect from us and what we
          expect from you.
        </p>
      }
      sections={[
        {
          id: "cover",
          title: "What these terms cover",
          body: (
            <p>
              These terms are an agreement between you and the team that runs Kohda ("we", "us"). They cover
              the Kohda web app, its chat panel inside other apps, and Kohda in Slack. By creating an account
              you accept them. If you use Kohda for a company, you confirm that you may accept them for it.
            </p>
          ),
        },
        {
          id: "account",
          title: "Your account",
          body: (
            <ul>
              <li>Give your real name and an email address you can read.</li>
              <li>Keep your password to yourself. You are responsible for what happens in your account.</li>
              <li>You must be at least 16, or the age your country requires to agree to these terms.</li>
              <li>Tell us right away if you think someone else has used your account.</li>
            </ul>
          ),
        },
        {
          id: "workspaces",
          title: "Workspaces",
          body: (
            <p>
              A workspace belongs to its owner. Owners and admins choose who joins, which projects are added
              and what Kohda may do there. If you join someone else's workspace, its owner can remove you from
              it.
            </p>
          ),
        },
        {
          id: "connect",
          title: "Apps and code you connect",
          body: (
            <p>
              You choose which accounts, repositories and databases to connect. Connect only what you have the
              right to use. Kohda uses them to do what you ask. You can disconnect an app at any time in
              Settings, and Kohda then deletes its copy of that access.
            </p>
          ),
        },
        {
          id: "other-services",
          title: "Other services",
          body: (
            <p>
              Apps such as Google, Slack or GitHub belong to others and have their own terms and prices. Keep
              to them when you use them through Kohda. We are not responsible for those services, or for what
              they charge you.
            </p>
          ),
        },
        {
          id: "changes-made",
          title: "Changes Kohda makes for you",
          body: (
            <p>
              Kohda asks you to confirm before it changes something in a connected app. Read what it shows you
              first. Once you confirm or approve a change, including a code change, it is your decision and
              your responsibility.
            </p>
          ),
        },
        {
          id: "ai",
          title: "AI can be wrong",
          body: (
            <p>
              Kohda uses AI. Its answers, code and summaries can be wrong or out of date. Check anything
              important before you rely on it. Kohda does not give legal, medical, tax or financial advice.
            </p>
          ),
        },
        {
          id: "content",
          title: "Your content and data",
          body: (
            <>
              <ul>
                <li>
                  What you put into Kohda stays yours. So does what Kohda makes for you, as far as the law
                  allows.
                </li>
                <li>
                  You let us store and process it so that Kohda can work. This includes sending what is needed
                  to the services Kohda runs on, such as AI, hosting, database and email providers.
                </li>
                <li>The answers you give when you sign up are used to set up Kohda for you.</li>
                <li>
                  Don't add patient health records or other data that the law says needs a special agreement.
                </li>
              </ul>
              <p>
                Our <Out href="/privacy">Privacy Policy</Out> explains what we collect, who we share it with
                and how to have it deleted.
              </p>
            </>
          ),
        },
        {
          id: "fair-use",
          title: "Fair use",
          body: (
            <>
              <p>Don't use Kohda to:</p>
              <ul>
                <li>break the law or someone else's rights;</li>
                <li>harm, harass, mislead or impersonate people;</li>
                <li>send spam, or create malware;</li>
                <li>get into accounts or systems that aren't yours;</li>
                <li>overload Kohda, or get around its limits and security.</li>
              </ul>
            </>
          ),
        },
        {
          id: "kohda-itself",
          title: "Kohda itself",
          body: (
            <p>
              Kohda, its name, design and software belong to us or our licensors. You may use them as these
              terms allow, but not copy, resell or take them apart, unless the law lets you. If you send us an
              idea, we may use it without owing you anything.
            </p>
          ),
        },
        {
          id: "pauses",
          title: "Changes, pauses and closing accounts",
          body: (
            <p>
              Kohda is still growing, so features can change, pause or end. You can stop using it at any time.
              We may suspend or close an account that breaks these terms or puts others at risk.
            </p>
          ),
        },
        {
          id: "responsibility",
          title: "Our responsibility",
          body: (
            <p>
              Kohda is provided as it is, without a promise that it will always be available or free of
              mistakes. As far as the law allows, we are not responsible for indirect losses, such as lost
              profit or lost data. Nothing here limits rights that the law says can't be limited.
            </p>
          ),
        },
        {
          id: "updates",
          title: "Changes to these terms",
          body: (
            <p>
              We may update these terms. If a change matters to you, we will tell you in Kohda or by email
              before it takes effect.
            </p>
          ),
        },
        {
          id: "contact",
          title: "Contact",
          body: <Contact />,
        },
      ]}
    />
  );
}
