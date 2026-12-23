import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { PromptIdeas } from "@/features/home/PromptIdeas";
import { STARTER_IDEAS } from "@/features/home/promptIdeas";

describe("PromptIdeas", () => {
  it("asks the idea's prompt when picked", async () => {
    const onPick = vi.fn();
    render(<PromptIdeas onPick={onPick} />);
    await userEvent.click(screen.getByRole("button", { name: /review some code/i }));
    expect(onPick).toHaveBeenCalledWith(STARTER_IDEAS.find((i) => i.title === "Review some code")!.prompt);
  });
});
