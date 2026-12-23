import { act, render, screen } from "@testing-library/react";

import {
  clearHandOff,
  handOff,
  nextStop,
  noteLive,
  peekHandOff,
  useTypewriter,
} from "@/features/chat/typewriter";

function Typed({ text, from }: { text: string; from?: number }) {
  return <p data-testid="out">{useTypewriter(text, from)}</p>;
}

describe("typewriter", () => {
  it("always stops on a whole word, and goes faster the further behind it is", () => {
    const text = "Kohda writes answers word by word";
    const first = nextStop(text, 0);
    expect(text.slice(0, first)).toBe("Kohda");
    expect(nextStop(text, text.length)).toBe(text.length);
    const long = "word ".repeat(400);
    expect(nextStop(long, 0)).toBeGreaterThan(150); // far behind: big steps
  });

  it("shows messages from before at once, and types new text out", async () => {
    vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame"] });
    try {
      const { rerender } = render(<Typed text="An old answer" />);
      expect(screen.getByTestId("out")).toHaveTextContent("An old answer");

      rerender(<Typed text="Hello there friend" from={0} key="live" />);
      expect(screen.getByTestId("out").textContent).toBe("");
      await act(async () => vi.advanceTimersToNextFrame());
      expect(screen.getByTestId("out").textContent).toBe("Hello");
      for (let i = 0; i < 20; i++) await act(async () => vi.advanceTimersToNextFrame()); // a frame per render
      expect(screen.getByTestId("out").textContent).toBe("Hello there friend");
    } finally {
      vi.useRealTimers();
    }
  });

  it("hands over where the live answer was to the saved one", () => {
    noteLive(42);
    handOff("thr_1");
    expect(peekHandOff("thr_1")).toBe(42);
    expect(peekHandOff("thr_2")).toBeUndefined();
    clearHandOff();
    expect(peekHandOff("thr_1")).toBeUndefined();
  });
});
