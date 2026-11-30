import { beforeEach, describe, expect, it, vi } from "vitest";

const touched = vi.hoisted(() => ({ count: 0 }));

// An authorized but non-operator principal: the guard's anonymous development write or a future credential type.
vi.mock("@/lib/auth/guard", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/lib/auth/guard")>();
  return { ...original, verifyApiAccess: vi.fn(async () => ({ authorized: true, status: 200 })) };
});
vi.mock("@/lib/db/client", () => ({
  queryClient: Object.assign(async () => { touched.count += 1; return []; }, { begin: async () => { touched.count += 1; } }),
  db: {},
}));
vi.mock("@/lib/db/bootstrap", () => ({ bootstrapDatabase: async () => { touched.count += 1; return { success: true }; } }));

const body = (method: string) => new Request("https://fleet.example/api/x", { method, headers: { "content-type": "application/json" }, body: method === "DELETE" ? undefined : "{}" });

describe("mutating routes require an operator, not just a write-capable principal", () => {
  beforeEach(() => { touched.count = 0; });

  it.each([
    ["resources POST", async () => (await import("../src/app/api/resources/route")).POST(body("POST"))],
    ["inventory refresh POST", async () => (await import("../src/app/api/inventory/refresh/route")).POST(body("POST"))],
    ["identities POST", async () => (await import("../src/app/api/identities/route")).POST(body("POST"))],
    ["infisical POST", async () => (await import("../src/app/api/infisical/route")).POST(body("POST"))],
    ["providers POST", async () => (await import("../src/app/api/providers/route")).POST(body("POST"))],
    ["providers DELETE", async () => (await import("../src/app/api/providers/route")).DELETE(new Request("https://fleet.example/api/providers?id=acc-1", { method: "DELETE" }))],
  ])("%s returns 403 before reading the body or touching storage", async (_name, call) => {
    const response = await call();
    expect(response.status).toBe(403);
    expect(touched.count).toBe(0);
  });
});
