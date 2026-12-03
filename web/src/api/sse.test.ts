import { expect, test } from "vitest";
import { SseParser } from "./sse";

test("an event split across chunks arrives whole", () => {
  const parser = new SseParser();

  expect(parser.push("id: 3\nevent: item\nda")).toEqual([]);
  expect(parser.push('ta: {"a":1}\n\n')).toEqual([
    { event: "item", id: "3", data: '{"a":1}' },
  ]);
});

test("comments are skipped and several events in a chunk all come out", () => {
  const parser = new SseParser();

  const events = parser.push(
    ": subscribed\n\nevent: delta\ndata: x\n\n: keepalive\n\nevent: item\r\nid: 2\r\ndata: y\r\n\r\n",
  );

  expect(events.map((e) => [e.event, e.id, e.data])).toEqual([
    ["delta", null, "x"],
    ["item", "2", "y"],
  ]);
});
