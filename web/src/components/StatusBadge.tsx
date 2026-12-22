import type { ClaimStatus } from "../types";

const LABEL: Record<ClaimStatus, string> = {
  draft: "Draft",
  submitted: "Submitted",
  in_progress: "In progress",
  waiting_for_customer: "Waiting for customer",
  ready_for_decision: "Ready for decision",
  with_specialist: "With specialist",
  needs_attention: "Needs attention",
  approved: "Approved",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
  closed: "Closed",
};

export function StatusBadge({ status }: { status: ClaimStatus }) {
  return <span className={`badge badge-${status}`}>{LABEL[status]}</span>;
}
