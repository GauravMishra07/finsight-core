/** Splits a server-sent-events buffer into the JSON `data:` payloads of its complete events and the unfinished rest.
 *  Comment lines (": ping") are keep-alives and are skipped. */
export function parseSSE(buf: string): { events: unknown[]; rest: string } {
  const parts = buf.replace(/\r\n/g, "\n").split("\n\n");
  const rest = parts.pop() ?? "";
  const events = parts
    .map((p) => p.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trimStart()).join("\n"))
    .filter(Boolean)
    .map((d) => JSON.parse(d));
  return { events, rest };
}
