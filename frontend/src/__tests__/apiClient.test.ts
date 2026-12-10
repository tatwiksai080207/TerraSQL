import { afterEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/services/apiClient";

describe("API error responses", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("preserves a non-JSON proxy error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("Bad gateway", { status: 502 })));
    await expect(apiClient.listAois()).rejects.toMatchObject({ status: 502, message: "Bad gateway" });
  });

  it("surfaces chat errors after a stream has already started", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      'data: {"type":"status","stage":"Planning"}\n\ndata: {"type":"error","message":"Access denied"}\n\n',
    )));
    await expect(apiClient.streamChatTurn({ aoi_id: "houston_tanks", message: "List layers" }, {}))
      .rejects.toThrow("Access denied");
  });
});
