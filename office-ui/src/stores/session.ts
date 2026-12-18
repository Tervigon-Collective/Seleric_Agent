import { create } from "zustand";
import { ApiError, api } from "../api/http";

export interface SessionUser {
  full_name: string;
  email: string;
  company_name: string;
  is_admin: boolean;
  /** Dashboard modules this role may see: commerce, finance, attribution, … */
  modules?: string[];
}

const SCREEN = ["commerce", "webanalytics", "product", "attribution", "paidmedia"];

/** Marketing screens follow the role's pages, and user-management still sees them. */
export function canSeeMarketing(user: SessionUser | null | undefined): boolean {
  if (!user) return false;
  if (user.is_admin) return true;
  return (user.modules ?? []).some((module) => SCREEN.includes(module));
}

/** Approving an ad change needs the ads permission, or user-management. */
export function canApproveChanges(user: SessionUser | null | undefined): boolean {
  if (!user) return false;
  if (user.is_admin) return true;
  const modules = user.modules ?? [];
  return modules.includes("attribution") || modules.includes("paidmedia");
}

type SessionStatus = "loading" | "anonymous" | "ready";

interface SessionState {
  status: SessionStatus;
  user: SessionUser | null;
  load: () => Promise<void>;
  logout: () => Promise<void>;
}

export const useSessionStore = create<SessionState>((set) => ({
  status: "loading",
  user: null,
  load: async () => {
    try {
      const user = await api.request<SessionUser>("/v1/auth/me");
      set({ status: "ready", user });
    } catch (reason) {
      if (!(reason instanceof ApiError) && reason instanceof Error && reason.name === "AbortError") return;
      set({ status: "anonymous", user: null });
    }
  },
  logout: async () => {
    try {
      await api.request("/v1/auth/logout", { method: "POST" });
    } catch {
      /* The cookie clear is what signs the browser out. */
    }
    set({ status: "anonymous", user: null });
  },
}));
