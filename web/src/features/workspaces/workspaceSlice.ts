import { createSlice, type PayloadAction } from "@reduxjs/toolkit";

import { storage } from "@/lib/storage";

const LAST_KEY = "kohda.lastWorkspace";

/**
 * The workspace in the URL (/w/:workspaceId) is the source of truth; this slice remembers the last one so "/" can
 * send people back to where they were.
 */
type WorkspaceState = { lastId: string | null };

const initialState: WorkspaceState = { lastId: storage.get(LAST_KEY) };

export const workspaceSlice = createSlice({
  name: "workspace",
  initialState,
  reducers: {
    workspaceOpened(state, action: PayloadAction<string>) {
      state.lastId = action.payload;
      storage.set(LAST_KEY, action.payload);
    },
    workspaceForgotten(state) {
      state.lastId = null;
      storage.set(LAST_KEY, null);
    },
  },
  selectors: { selectLastWorkspaceId: (s) => s.lastId },
});

export const { workspaceOpened, workspaceForgotten } = workspaceSlice.actions;
export const { selectLastWorkspaceId } = workspaceSlice.selectors;
