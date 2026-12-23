import { initials } from "@/lib/format";

it("makes initials for avatars", () => {
  expect(initials("Ann Lee")).toBe("AL");
  expect(initials("  ann ")).toBe("A");
  expect(initials("Mary Jo Ray")).toBe("MR");
  expect(initials("")).toBe("?");
});
