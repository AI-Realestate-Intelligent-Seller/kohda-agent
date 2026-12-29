import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { QuestionsForm } from "@/features/chat/QuestionsForm";

it("sends one answer per question, typed or tapped, and can be skipped", async () => {
  const onSend = vi.fn();
  const onSkip = vi.fn();
  const user = userEvent.setup();
  render(
    <QuestionsForm
      questions={[
        { question: "Email or text?", options: ["Email", "Text"] },
        { question: "What time?" },
        { question: "Who?" },
      ]}
      onSend={onSend}
      skip={{ label: "Use your assumptions", onSkip }}
    />,
  );
  expect(screen.getByRole("button", { name: "Send answers" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Text" }));
  await user.type(screen.getByLabelText(/What time/), " 9am ");
  await user.click(screen.getByRole("button", { name: "Send answers" }));
  expect(onSend).toHaveBeenCalledWith(["Text", "9am", ""]);
  await user.click(screen.getByRole("button", { name: "Use your assumptions" }));
  expect(onSkip).toHaveBeenCalled();
});
