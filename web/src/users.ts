import type { Role, User } from "./types";

export const isStaff = (user: User) => user.role !== "customer";

export const ROLE_NAMES: Record<Role, string> = {
  customer: "customer",
  handler: "claims handler",
  team_lead: "team lead",
  specialist: "fraud specialist",
};
