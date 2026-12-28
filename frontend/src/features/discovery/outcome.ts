/** "3 new, 1 changed, 12 as before" */
export function outcome(result: Record<string, number>): string {
  const parts = (
    [
      ["created", "new"],
      ["updated", "changed"],
      ["unchanged", "as before"],
      ["missing", "no longer seen"],
      ["conflicts", "in conflict with the record"],
    ] as const
  ).flatMap(([key, label]) => (result[key] ? [`${result[key]} ${label}`] : []));
  return parts.join(", ") || "nothing recorded";
}
