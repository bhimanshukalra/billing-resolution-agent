// Money arrives as whole cents.
export const money = (cents: number) => (cents / 100).toFixed(2);

export const date = (value: string | null) =>
  value ? value.slice(0, 16).replace("T", " ") : "—";

export const cost = (usd: number | null) =>
  usd === null ? "cost unknown" : `$${usd.toFixed(6)}`;
