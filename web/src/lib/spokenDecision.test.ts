import { spokenDecision } from "@/lib/spokenDecision";

describe("spokenDecision", () => {
  it("hears yes and cancel in English, Roman Urdu, Urdu and Hindi", () => {
    for (const yes of ["Yes, do it.", "haan kar do", "ہاں کر دو", "हाँ कर दो", "OK"])
      expect(spokenDecision(yes)).toBe("confirm");
    for (const no of ["Cancel", "nahi", "نہیں", "मत करो"]) expect(spokenDecision(no)).toBe("cancel");
  });

  it("leaves anything longer to Kohda", () => {
    expect(spokenDecision("yes but change the date to Friday")).toBeNull();
  });
});
