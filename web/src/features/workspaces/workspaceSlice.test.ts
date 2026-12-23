import { workspaceForgotten, workspaceOpened, workspaceSlice } from "@/features/workspaces/workspaceSlice";

describe("workspaceSlice", () => {
  it("remembers the last workspace across visits", () => {
    const s = workspaceSlice.reducer(undefined, workspaceOpened("wsp_1"));
    expect(s.lastId).toBe("wsp_1");
    expect(localStorage.getItem("kohda.lastWorkspace")).toBe("wsp_1");
    expect(workspaceSlice.reducer(s, workspaceForgotten()).lastId).toBeNull();
    expect(localStorage.getItem("kohda.lastWorkspace")).toBeNull();
  });
});
