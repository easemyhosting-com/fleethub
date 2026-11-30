import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const root = join(__dirname, "../src/app/api");
// Mutating handlers that deliberately do not require an operator. Every entry needs a reason.
const exempt: Record<string, string> = {
  "auth POST": "public login and first-operator registration; rate-limited and self-authenticating",
  "devices/pair POST": "public pairing-code redemption; rate-limited and origin-checked",
  "hooks/gitops POST": "authenticated by a project hook key scoped to one project",
  "hooks/needs POST": "authenticated by a project hook key scoped to one project",
  "hooks/usage POST": "authenticated by a project hook key scoped to one project",
  "hooks/rescan POST": "authenticated by a per-connector rescan key",
  "observations POST": "accepts the reporter key by design; reports are unverified observations",
  "host-enrollment/plan POST": "read-only planning; requireWrite is false",
  "mcp POST": "read-only JSON-RPC tools; execution tools are rejected",
};

// Names of the functions a snippet calls, collected with one literal pattern instead of per-name expressions.
const calls = (code: string) => new Set([...code.matchAll(/\b(\w+)\(/g)].map(match => match[1]));

function routes(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry =>
    entry.isDirectory() ? routes(join(dir, entry.name)) : entry.name === "route.ts" ? [join(dir, entry.name)] : []);
}

function mutatingHandlers() {
  return routes(root).flatMap(file => {
    const source = readFileSync(file, "utf8");
    const route = relative(root, file).replace(/\/route\.ts$/, "");
    // Local helpers such as operatorWrite() count when their body checks isOperator, directly or via another helper.
    const bodies = [...source.matchAll(/(?:async )?function (\w+)\([^)]*\)[^{]*\{([\s\S]*?)\n\}/g)]
      .filter(match => !/^(GET|POST|PUT|PATCH|DELETE)$/.test(match[1]));
    const helpers: string[] = [];
    for (let grew = true; grew;) {
      grew = false;
      for (const [, name, body] of bodies) {
        if (helpers.includes(name)) continue;
        if (/isOperator\(|scope !== "operator"/.test(body) || helpers.some(helper => calls(body).has(helper))) { helpers.push(name); grew = true; }
      }
    }
    return source.split(/(?=export (?:async )?function (?:GET|POST|PUT|PATCH|DELETE)\b)/).flatMap(part => {
      const method = /^export (?:async )?function (POST|PUT|PATCH|DELETE)\b/.exec(part)?.[1];
      if (!method) return [];
      const checked = /isOperator\(|scope !== "operator"/.test(part) || helpers.some(name => calls(part).has(name));
      return [{ key: `${route} ${method}`, checked }];
    });
  });
}

describe("route authorization inventory", () => {
  const handlers = mutatingHandlers();

  it("finds the API's mutating handlers, including non-async exports", () => {
    expect(handlers.length).toBeGreaterThan(30);
    expect(handlers.map(handler => handler.key)).toEqual(expect.arrayContaining(["gitops/github POST", "gitops/github DELETE"]));
  });

  it("requires an operator on every mutating handler unless it is explicitly exempt", () => {
    const unchecked = handlers.filter(handler => !handler.checked && !(handler.key in exempt)).map(handler => handler.key);
    expect(unchecked).toEqual([]);
  });

  it("keeps the exemption list free of stale entries", () => {
    const present = new Set(handlers.map(handler => handler.key));
    expect(Object.keys(exempt).filter(key => !present.has(key))).toEqual([]);
  });
});
