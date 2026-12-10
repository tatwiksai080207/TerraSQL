import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { UserProfile } from "@/types/api";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

function resetWorkspaceSession() {
  useWorkspaceStore.setState({
    activeProjectId: "proj_terrasql_demo",
    activeAoiId: "houston_tanks",
    pickedFeature: null,
    drawnGeometry: null,
    flyToTarget: null,
    lastQueryResponse: null,
    selectedFeatureIds: [],
  });
}

interface AuthState {
  token: string | null;
  user: UserProfile | null;
  setSession: (token: string, user: UserProfile) => void;
  updateUser: (user: UserProfile) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      user: null,
      setSession: (token, user) => {
        resetWorkspaceSession();
        set({ token, user });
      },
      updateUser: (user) => set({ user }),
      clearSession: () => {
        resetWorkspaceSession();
        set({ token: null, user: null });
      },
    }),
    {
      name: "terrasql-auth-storage",
    },
  ),
);
