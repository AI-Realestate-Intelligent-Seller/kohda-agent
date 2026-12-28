import { fileOf } from "@/features/chat/links";

const cat = { id: "up:abc123", name: "cat.png" };
const dog = { id: "up:def456", name: "dog.png" };

describe("fileOf", () => {
  it("finds the file a link means: by id, by name, or the only one there", () => {
    expect(fileOf("/uploads/up%3Aabc123/content", "here", [], [cat, dog])).toBe(cat);
    expect(fileOf("", "Dog.png", [], [cat, dog])).toBe(dog);
    expect(fileOf("/files/dog.png", "Open it", [], [cat, dog])).toBe(dog);
    expect(fileOf("", "Download the picture", [cat], [cat, dog])).toBe(cat);
  });

  it("leaves real addresses and unclear links alone", () => {
    expect(fileOf("https://example.com/cat.png", "cat.png", [cat])).toBeUndefined();
    expect(fileOf("", "Download", [cat, dog])).toBeUndefined();
    expect(fileOf("/orders", "Your orders", [cat])).toBeUndefined();
    expect(fileOf("/100%", "odd", [cat])).toBeUndefined();
  });
});
