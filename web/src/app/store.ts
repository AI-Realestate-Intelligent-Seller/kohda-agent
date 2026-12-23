import { combineSlices, configureStore } from "@reduxjs/toolkit";
import { setupListeners } from "@reduxjs/toolkit/query";

import { baseApi } from "@/api/baseApi";
import { chatSlice } from "@/features/chat/chatSlice";
import { uiSlice } from "@/features/settings/uiSlice";
import { workspaceSlice } from "@/features/workspaces/workspaceSlice";

const rootReducer = combineSlices(baseApi, workspaceSlice, chatSlice, uiSlice);

export type RootState = ReturnType<typeof rootReducer>;

export function makeStore(preloadedState?: Partial<RootState>) {
  const store = configureStore({
    reducer: rootReducer,
    preloadedState,
    middleware: (getDefault) => getDefault().concat(baseApi.middleware),
  });
  setupListeners(store.dispatch); // refetch on focus / reconnect
  return store;
}

export type AppStore = ReturnType<typeof makeStore>;
export type AppDispatch = AppStore["dispatch"];
