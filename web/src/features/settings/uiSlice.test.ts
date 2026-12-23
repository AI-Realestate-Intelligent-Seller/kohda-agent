import {
  fileOpened,
  filesPanelToggled,
  filesTabChosen,
  micLanguageChosen,
  readAloudToggled,
  uiSlice,
  voiceClosed,
  voiceOpened,
} from "@/features/settings/uiSlice";

const reduce = uiSlice.reducer;

describe("uiSlice", () => {
  it("opens the files panel on a file and goes back to the list", () => {
    let s = reduce(undefined, fileOpened("up:1"));
    expect(s.files).toEqual({ open: true, tab: "chat", fileId: "up:1" });
    s = reduce(s, filesTabChosen("all"));
    expect(s.files).toEqual({ open: true, tab: "all", fileId: null });
    s = reduce(reduce(s, fileOpened("up:2")), filesPanelToggled(false));
    expect(s.files).toEqual({ open: false, tab: "all", fileId: null });
  });

  it("remembers which chat voice chat continues", () => {
    const s = reduce(undefined, voiceOpened("t1"));
    expect(s.voice).toEqual({ open: true, threadId: "t1" });
    expect(reduce(s, voiceClosed()).voice).toEqual({ open: false, threadId: null });
  });

  it("remembers the mic's language and read-aloud on this device", () => {
    let s = reduce(undefined, micLanguageChosen("ur"));
    expect(s.micLanguage).toBe("ur");
    expect(localStorage.getItem("kohda.mic-language")).toBe("ur");
    expect(s.readAloud).toBe(true); // on by default, like the Hub
    s = reduce(s, readAloudToggled());
    expect(s.readAloud).toBe(false);
    expect(localStorage.getItem("kohda.read-aloud")).toBe("0");
  });
});
