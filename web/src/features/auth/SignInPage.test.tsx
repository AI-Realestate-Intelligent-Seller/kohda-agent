import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { SignInPage } from "@/features/auth/SignInPage";
import { SignUpPage } from "@/features/auth/SignUpPage";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

const withEmail = () =>
  server.use(
    http.get(api("/auth/providers"), () => HttpResponse.json({ google: true, github: false, email: true })),
  );

describe("SignInPage", () => {
  it("offers the sign-ins this Kohda has set up, keeping where to go next", async () => {
    renderAt("/sign-in?next=%2Fw%2Fwsp_1", [{ path: "/sign-in", element: <SignInPage /> }]);
    const google = await screen.findByRole("link", { name: /continue with google/i });
    expect(google).toHaveAttribute("href", "http://localhost:3000/api/auth/google/start?next=%2Fw%2Fwsp_1");
    expect(screen.queryByText(/continue with github/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
  });

  it("shows why signing in failed", async () => {
    withEmail();
    server.use(
      http.post(api("/auth/sign-in"), () =>
        HttpResponse.json(
          { error: { code: "wrong_password", message: "Those don't match." } },
          { status: 401 },
        ),
      ),
    );
    renderAt("/sign-in?error=You%20cancelled%20signing%20in.", [
      { path: "/sign-in", element: <SignInPage /> },
    ]);
    expect(await screen.findByText("You cancelled signing in.")).toBeInTheDocument();
    await userEvent.type(await screen.findByLabelText("Email"), "zoe@example.test");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Those don't match.")).toBeInTheDocument();
  });
});

describe("SignUpPage", () => {
  it("needs a good password and the terms, then asks for the emailed code", async () => {
    withEmail();
    const sent: unknown[] = [];
    server.use(
      http.post(api("/auth/sign-up"), async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({ id: "cod_1" });
      }),
      http.post(api("/auth/verify"), async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({ error: { code: "wrong_code", message: "Not right." } }, { status: 400 });
      }),
    );
    renderAt("/sign-up?email=zoe%40example.test", [{ path: "/sign-up", element: <SignUpPage /> }]);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("First name"), "Zoe");
    await user.type(screen.getByLabelText("Last name"), "Khan");
    await user.type(screen.getByLabelText("Password"), "12345678");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByText(/add at least one number or symbol/i)).toBeInTheDocument();
    expect(screen.getByText(/accept the terms to create/i)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await user.type(screen.getByLabelText("Password"), "abc");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.type(await screen.findByLabelText("Code"), "123456");
    await user.click(screen.getByRole("button", { name: "Create my account" }));
    expect(await screen.findByText("Not right.")).toBeInTheDocument();
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[0]).toMatchObject({ firstName: "Zoe", email: "zoe@example.test", acceptTerms: true });
    expect(sent[1]).toEqual({ id: "cod_1", code: "123456" });
  });
});
