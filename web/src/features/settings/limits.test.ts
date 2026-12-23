import { parseLimit } from "@/features/settings/limits";

it("reads a limit box: empty means no limit", () => {
  expect(parseLimit("")).toBeNull();
  expect(parseLimit("  ")).toBeNull();
  expect(parseLimit(" 25 ")).toBe(25);
  expect(parseLimit("0")).toMatch(/1 to 10,000/);
  expect(parseLimit("10001")).toMatch(/1 to 10,000/);
  expect(parseLimit("2.5")).toMatch(/whole number/);
  expect(parseLimit("ten")).toMatch(/whole number/);
});
