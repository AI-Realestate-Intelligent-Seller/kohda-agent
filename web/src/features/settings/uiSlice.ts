import { createSlice, type PayloadAction } from "@reduxjs/toolkit";

import { storage } from "@/lib/storage";

export type ThemeChoice = "light" | "dark" | "system";

const THEME_KEY = "kohda.theme";
const LANGUAGE_KEY = "kohda.mic-language";
const SPEAK_KEY = "kohda.read-aloud";

/** The files side panel: open or not, which tab, the file being previewed (null = the list), and
 * whether that file was opened straight from the chat (then Back goes to the chat, not the list). */
export type FilesTab = "chat" | "all";
type FilesPanel = { open: boolean; tab: FilesTab; fileId: string | null; direct: boolean };

/** Hands-free voice chat: open or not, and the chat it continues (null = a new chat). */
type Voice = { open: boolean; threadId: string | null };

type UiState = {
  theme: ThemeChoice;
  sidebarOpen: boolean;
  files: FilesPanel;
  voice: Voice;
  /** The language the mic expects (lib/languages.ts); "auto" = any. Remembered on this device. */
  micLanguage: string;
  /** Read every answer aloud (the speaker in the chat header), like the Hub. On unless turned off here. */
  readAloud: boolean;
};

const saved = storage.get(THEME_KEY);
const initialState: UiState = {
  theme: saved === "light" || saved === "dark" ? saved : "system",
  sidebarOpen: false, // the mobile sidebar sheet
  files: { open: false, tab: "chat", fileId: null, direct: false },
  voice: { open: false, threadId: null },
  micLanguage: storage.get(LANGUAGE_KEY) ?? "auto",
  readAloud: storage.get(SPEAK_KEY) !== "0",
};

export const uiSlice = createSlice({
  name: "ui",
  initialState,
  reducers: {
    themeChosen(state, action: PayloadAction<ThemeChoice>) {
      state.theme = action.payload;
      storage.set(THEME_KEY, action.payload);
    },
    /** An app's chat panel is light or dark like the app: never saved as this device's choice. */
    themeFollowed(state, action: PayloadAction<"light" | "dark">) {
      state.theme = action.payload;
    },
    sidebarToggled(state, action: PayloadAction<boolean | undefined>) {
      state.sidebarOpen = action.payload ?? !state.sidebarOpen;
    },
    filesPanelToggled(state, action: PayloadAction<boolean | undefined>) {
      state.files.open = action.payload ?? !state.files.open;
      if (!state.files.open) state.files.fileId = null;
    },
    filesTabChosen(state, action: PayloadAction<FilesTab>) {
      state.files.tab = action.payload;
      state.files.fileId = null;
    },
    /** Opens the panel on one file's preview; null goes back to where it was opened from. */
    fileOpened(state, action: PayloadAction<string | null>) {
      state.files.fileId = action.payload;
      if (action.payload) {
        state.files.direct = !state.files.open;
        state.files.open = true;
      } else if (state.files.direct) state.files.open = false;
    },
    voiceOpened(state, action: PayloadAction<string | null>) {
      state.voice = { open: true, threadId: action.payload };
    },
    voiceClosed(state) {
      state.voice = { open: false, threadId: null };
    },
    micLanguageChosen(state, action: PayloadAction<string>) {
      state.micLanguage = action.payload;
      storage.set(LANGUAGE_KEY, action.payload);
    },
    readAloudToggled(state, action: PayloadAction<boolean | undefined>) {
      state.readAloud = action.payload ?? !state.readAloud;
      storage.set(SPEAK_KEY, state.readAloud ? "1" : "0");
    },
  },
  selectors: {
    selectTheme: (s) => s.theme,
    selectSidebarOpen: (s) => s.sidebarOpen,
    selectFilesPanel: (s) => s.files,
    selectVoice: (s) => s.voice,
    selectMicLanguage: (s) => s.micLanguage,
    selectReadAloud: (s) => s.readAloud,
  },
});

export const {
  themeChosen,
  themeFollowed,
  sidebarToggled,
  filesPanelToggled,
  filesTabChosen,
  fileOpened,
  voiceOpened,
  voiceClosed,
  micLanguageChosen,
  readAloudToggled,
} = uiSlice.actions;
export const {
  selectTheme,
  selectSidebarOpen,
  selectFilesPanel,
  selectVoice,
  selectMicLanguage,
  selectReadAloud,
} = uiSlice.selectors;
