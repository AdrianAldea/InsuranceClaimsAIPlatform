// Small functions that more than one component needs.

// "police_report" from the API becomes "police report" on the screen.
export const words = (code: string) => code.replaceAll("_", " ");

// A ticked box adds the item to the list; ticking it again takes it out.
export const toggled = <T>(list: T[], item: T): T[] =>
  list.includes(item) ? list.filter((other) => other !== item) : [...list, item];

// "661,16" is read as 661.16.
export const amount = (typed: string) => typed.trim().replace(",", ".");
export const isAmount = (typed: string) => /^\d+(\.\d{1,2})?$/.test(amount(typed));

// What the model calls cost, in dollars: "0.004500" becomes "$0.0045". Added in millionths.
export const millionths = (usd: string) => Math.round(Number(usd) * 1_000_000);
export const dollars = (value: number) => `$${(value / 1_000_000).toFixed(4)}`;

// Money is added in whole cents, so 0.1 + 0.2 never becomes 0.30000000000000004.
export function cents(value: string): number {
  const [whole, frac = ""] = value.split(".");
  return Number(whole) * 100 + Number(frac.padEnd(2, "0"));
}
export const euros = (value: number) =>
  `${Math.floor(value / 100)}.${String(value % 100).padStart(2, "0")}`;

// Where the "Report a claim" form leaves a message for the page of the draft it made: the
// browser's storage for this tab. Each claim has its own place.
export const draftProblem = (claimId: string) => `draftProblem:${claimId}`;
