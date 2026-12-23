import { screen } from "@testing-library/react";

import { SignInPage } from "@/features/auth/SignInPage";
import { renderAt } from "@/test/render";

describe("SignInPage", () => {
  it("offers the sign-ins this Kohda has set up, keeping where to go next", async () => {
    renderAt("/sign-in?next=%2Fw%2Fwsp_1", [{ path: "/sign-in", element: <SignInPage /> }]);
    const google = await screen.findByRole("link", { name: /continue with google/i });
    await screen.findByText(/continue with github/i);
    expect(google).toHaveAttribute("href", "http://localhost:3000/api/auth/google/start?next=%2Fw%2Fwsp_1");
    expect(screen.getByText(/continue with github/i).closest("a")).not.toHaveAttribute("href");
  });

  it("shows why signing in failed", async () => {
    renderAt("/sign-in?error=You%20cancelled%20signing%20in.", [
      { path: "/sign-in", element: <SignInPage /> },
    ]);
    expect(await screen.findByText("You cancelled signing in.")).toBeInTheDocument();
  });
});
