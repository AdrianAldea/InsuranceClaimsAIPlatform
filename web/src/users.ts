// Test users for the first release (the plan: "Test users with customer, handler and
// team-lead roles"). Real sign-in with Microsoft Entra ID replaces this later.
import type { User } from "./types";

export const USERS: User[] = [
  { name: "ana", role: "customer", label: "Ana Marin (customer)", policies: ["POL-2026-0042"] },
  { name: "mihai", role: "customer", label: "Mihai Dobre (customer)", policies: ["POL-2025-0117"] },
  { name: "elena", role: "customer", label: "Elena Stan (customer)", policies: ["POL-2026-0203"] },
  { name: "adrian", role: "handler", label: "Adrian (claims handler)" },
  { name: "ioana", role: "team_lead", label: "Ioana (team lead)" },
  { name: "radu", role: "specialist", label: "Radu (fraud specialist)" },
];

export const isStaff = (user: User) => user.role !== "customer";
