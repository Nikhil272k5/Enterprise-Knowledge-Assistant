import { describe, expect, it } from "vitest";
import { parseSse } from "./api";

describe("parseSse", () => {
  it("parses complete frames and keeps the partial remainder", () => {
    const buf =
      'event: token\ndata: {"text":"Hello "}\n\nevent: token\ndata: {"text":"world"}\n\nevent: completed\ndata: {"ans';
    const { events, rest } = parseSse(buf);
    expect(events.map((e) => e.event)).toEqual(["token", "token"]);
    expect(rest.startsWith("event: completed")).toBe(true);
  });

  it("ignores malformed frames without throwing", () => {
    const { events } = parseSse("event: token\ndata: {not json}\n\nevent: token\ndata: {\"text\":\"ok\"}\n\n");
    expect(events).toHaveLength(1);
  });
});