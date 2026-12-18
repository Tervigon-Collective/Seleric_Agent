import { useEffect } from "react";
import { useApproverStore } from "../hooks/useBotProposals";
import { canApproveChanges, useSessionStore } from "../stores/session";

/** The signed-in person approves when their role allows ads changes. A name picked from a list is not used. */
export function useSignedApprover(): void {
  const user = useSessionStore((s) => s.user);
  const setApprover = useApproverStore((s) => s.setApprover);
  useEffect(() => {
    if (canApproveChanges(user) && user?.email) setApprover(user.email);
  }, [user, setApprover]);
}

export function ApproverIdentity() {
  useSignedApprover();
  const user = useSessionStore((s) => s.user);
  if (canApproveChanges(user) && user) {
    const name = user.full_name || user.email;
    return (
      <span className="text-[12.5px] text-muted-foreground">
        Approving as <span className="font-medium text-foreground">{name}</span>
      </span>
    );
  }
  if (user) return <span className="text-xs text-muted-foreground">You don't have permission to approve</span>;
  return null;
}
