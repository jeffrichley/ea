/** One server-sent event: its name, its id if it had one, its data lines joined. */
export interface SseEvent {
  event: string;
  id: string | null;
  data: string;
}

/**
 * Reads a server-sent-event stream as it arrives in chunks. A hand-rolled parser over
 * `fetch` rather than `EventSource`, because `EventSource` can't carry the session
 * token's header (#65).
 */
export class SseParser {
  private buffer = "";

  /** Feed the next chunk of text; get back each event it completed. */
  push(chunk: string): SseEvent[] {
    this.buffer += chunk.replaceAll("\r\n", "\n");
    const events: SseEvent[] = [];
    let end = this.buffer.indexOf("\n\n");
    while (end !== -1) {
      const event = parseBlock(this.buffer.slice(0, end));
      if (event !== null) events.push(event);
      this.buffer = this.buffer.slice(end + 2);
      end = this.buffer.indexOf("\n\n");
    }
    return events;
  }
}

function parseBlock(block: string): SseEvent | null {
  let event = "message";
  let id: string | null = null;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue; // a comment: the daemon's keepalive
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") event = value;
    else if (field === "id") id = value;
    else if (field === "data") data.push(value);
  }
  return data.length === 0 ? null : { event, id, data: data.join("\n") };
}
