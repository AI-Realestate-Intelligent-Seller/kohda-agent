import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";

import { PrivacyPage } from "./PrivacyPage";
import { TermsPage } from "./TermsPage";

it("shows the privacy policy with Google's Limited Use statement and a link to the terms", () => {
  render(<PrivacyPage />, { wrapper: MemoryRouter });
  expect(screen.getByRole("heading", { level: 1, name: "Privacy Policy" })).toBeInTheDocument();
  expect(screen.getByText(/including the Limited Use requirements/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Terms" })).toHaveAttribute("href", "/terms");
});

it("shows the terms with a link to the privacy policy", () => {
  render(<TermsPage />, { wrapper: MemoryRouter });
  expect(screen.getByRole("heading", { level: 1, name: "Terms and Conditions" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Privacy Policy" })).toHaveAttribute("href", "/privacy");
});
