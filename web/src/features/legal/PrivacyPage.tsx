import { Contact, LegalPage, Out } from "@/features/legal/LegalPage";

/**
 * The Privacy Policy (/privacy, the address given to Google Cloud). It says what the code does: change it together with
 * what Kohda stores, a new provider, a new Google permission (cloud/connections.py APPS) or how long something is kept.
 */
export function PrivacyPage() {
  return (
    <LegalPage
      title="Privacy Policy"
      updated="January 1, 2027"
      intro={
        <>
          <p>
            This policy explains what Kohda collects, what it is used for, who it is shared with, and what you
            can do about it. It covers the Kohda web app, its chat inside other apps and websites, and Kohda
            in Slack. "We" and "us" mean the team that runs Kohda.
          </p>
          <p>
            In short: we use your data to make Kohda work for you. We don't sell it, we don't use it for ads,
            and we don't train AI models on it.
          </p>
        </>
      }
      sections={[
        {
          id: "collect",
          title: "What we collect",
          body: (
            <ul>
              <li>
                <strong>Your account:</strong> name, email address, profile picture, and a protected (hashed)
                form of your password if you set one. If you sign in with Google or GitHub, we get these from
                them, never your password there.
              </li>
              <li>
                <strong>What you tell us when you sign up:</strong> for example your work, team size and
                industry.
              </li>
              <li>
                <strong>What you put into Kohda:</strong> messages, voice recordings you send to be written
                out, files, notes, and the answers and files Kohda makes for you.
              </li>
              <li>
                <strong>Projects you add:</strong> the code and details of the repositories, apps, websites
                and databases you choose to connect.
              </li>
              <li>
                <strong>Apps you connect:</strong> the account's name, the access you gave, and what Kohda
                reads there to do what you ask.
              </li>
              <li>
                <strong>How Kohda is used:</strong> sign-in times, browser type, how much each person uses,
                the changes you approved or rejected, and technical logs.
              </li>
            </ul>
          ),
        },
        {
          id: "use",
          title: "What we use it for",
          body: (
            <ul>
              <li>To answer you and do the tasks you ask for.</li>
              <li>
                To run your account and workspaces, and to send codes, invites and notices about the service.
              </li>
              <li>To keep Kohda safe, fix problems, apply limits and work out costs.</li>
              <li>To follow the law.</li>
            </ul>
          ),
        },
        {
          id: "google",
          title: "Google user data",
          body: (
            <>
              <p>
                You choose which Google apps to connect, each on its own. Kohda reads from them only when that
                helps with something you asked.
              </p>
              <ul>
                <li>
                  <strong>Sign in with Google:</strong> your name, email address and profile picture, to
                  create and open your account.
                </li>
                <li>
                  <strong>Gmail:</strong> search and read your email, and write drafts or send an email from
                  your account. Each draft and each email waits until you have seen it and pressed Confirm.
                </li>
                <li>
                  <strong>Google Calendar:</strong> see your events, and add, change or delete one after you
                  confirm.
                </li>
                <li>
                  <strong>Google Drive:</strong> find and read your files, and create or change one after you
                  confirm. Kohda does not delete your files.
                </li>
                <li>
                  <strong>Firebase:</strong> for a project you connect, see your Firebase projects, read its
                  data, and change it after you confirm.
                </li>
              </ul>
              <p>
                What Kohda reads to answer you is sent to the AI provider that writes the answer, and is kept
                with that chat until you delete it. Google data is not sold, not used for ads, not used to
                judge credit, and not used to develop, improve or train general AI models. People on our team
                don't read it, unless you ask us to for support, it is needed for security, or the law
                requires it.
              </p>
              <p>
                Kohda's use and transfer to any other app of information received from Google APIs will adhere
                to the{" "}
                <Out href="https://developers.google.com/terms/api-services-user-data-policy">
                  Google API Services User Data Policy
                </Out>
                , including the Limited Use requirements.
              </p>
              <p>
                You can disconnect an app in Kohda's Settings, and Kohda deletes its copy of the access. To
                also remove Kohda at Google, open your{" "}
                <Out href="https://myaccount.google.com/connections">Google Account's connections</Out>.
              </p>
            </>
          ),
        },
        {
          id: "share",
          title: "Who we share it with",
          body: (
            <>
              <p>We don't sell your data. We share only what is needed, with the services Kohda runs on:</p>
              <ul>
                <li>
                  <strong>AI:</strong> Anthropic (answers and coding tasks), OpenAI and Google (making and
                  editing images), Google (writing out what you say), and ElevenLabs (reading answers aloud,
                  sound and music).
                </li>
                <li>
                  <strong>Hosting and storage:</strong> Render (servers) and Supabase (database).
                </li>
                <li>
                  <strong>Email:</strong> our email provider, for the messages Kohda sends you.
                </li>
              </ul>
              <p>We also share data:</p>
              <ul>
                <li>with apps you connect, when you ask Kohda to do something there;</li>
                <li>
                  with your workspace: its members see its projects and coding tasks. Your chats are your own,
                  unless you share one with a link or write in a Slack channel others can read;
                </li>
                <li>when the law requires it, or to protect people and Kohda;</li>
                <li>if Kohda moves to another company, which must then keep to this policy.</li>
              </ul>
            </>
          ),
        },
        {
          id: "other-apps",
          title: "Kohda inside other apps and websites",
          body: (
            <p>
              A business can add Kohda's chat to its own app, website or Slack. It then decides what Kohda may
              do there, and its own privacy policy applies too. On a public website, Kohda keeps the visitor's
              chat and the name, email and message they choose to send, and passes that message on to the
              business.
            </p>
          ),
        },
        {
          id: "cookies",
          title: "Cookies",
          body: (
            <p>
              Kohda uses only the cookies it needs: one that keeps you signed in, and a short one while you
              sign in or connect an app. Your browser also remembers choices such as the theme. We use no
              advertising or tracking cookies.
            </p>
          ),
        },
        {
          id: "keep",
          title: "How long we keep it",
          body: (
            <ul>
              <li>Your account, files and workspaces: until they are deleted.</li>
              <li>
                Chats: until you delete them. A record of the changes you approved or rejected, and of usage,
                stays so the history and costs are right.
              </li>
              <li>A connected app's access: until you disconnect it.</li>
              <li>A project: until an owner or admin deletes it, with everything Kohda kept of it.</li>
              <li>
                Chats of visitors on public websites: about 30 days after the last message. A message they
                send to the business stays until the business deletes it.
              </li>
              <li>Previews of coding work: until the work is decided, or about 14 days.</li>
            </ul>
          ),
        },
        {
          id: "security",
          title: "How we protect it",
          body: (
            <p>
              Data travels over encrypted connections. Access to your connected apps is encrypted before it is
              stored, and passwords are stored only as hashes. Kohda checks who you are on every request and
              asks before it changes something for you. No system is perfectly safe: if something happens to
              your data, we will tell you as the law requires.
            </p>
          ),
        },
        {
          id: "choices",
          title: "Your choices and rights",
          body: (
            <>
              <p>
                In Kohda you can delete chats, disconnect apps, switch a share link off and leave a workspace.
              </p>
              <p>
                You can also ask us for a copy of your data, to correct it, or to delete your account and its
                data. We may need to check that it's you. Depending on where you live, you may have more
                rights, such as objecting to a use or complaining to your data protection authority.
              </p>
            </>
          ),
        },
        {
          id: "countries",
          title: "Where data is processed",
          body: (
            <p>
              Kohda and its providers may process data in the United States and other countries, whose rules
              can differ from yours. Where the law asks for it, we use the safeguards it requires.
            </p>
          ),
        },
        {
          id: "children",
          title: "Children",
          body: (
            <p>
              Kohda is not for anyone under 16. If you think a child gave us data, tell us and we will delete
              it.
            </p>
          ),
        },
        {
          id: "changes",
          title: "Changes to this policy",
          body: (
            <p>
              When we change this policy, we update the date at the top. If a change matters to you, we tell
              you in Kohda or by email before it takes effect. See also our{" "}
              <Out href="/terms">Terms and Conditions</Out>.
            </p>
          ),
        },
        { id: "contact", title: "Contact", body: <Contact /> },
      ]}
    />
  );
}
