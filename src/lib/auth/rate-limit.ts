import { queryClient } from "@/lib/db/client";

const windowSeconds = 60;
// Fixed advisory lock id that serializes limiter schema creation across application instances.
const schemaLockId = 0x666c7472;
let schemaReady: Promise<void> | undefined;

// Shared request limiter. Unlogged: counters are worthless after a crash and should not add write-ahead log traffic.
// Concurrent CREATE ... IF NOT EXISTS can still collide on the catalog, so creators take one transaction-scoped lock.
export async function createLimiterSchema(): Promise<void> {
  await queryClient.begin(async (sql) => {
    await sql`SELECT pg_advisory_xact_lock(${schemaLockId})`;
    await sql`
      CREATE UNLOGGED TABLE IF NOT EXISTS rate_limit_windows (
        key TEXT NOT NULL,
        window_start TIMESTAMPTZ NOT NULL,
        count INTEGER NOT NULL,
        PRIMARY KEY (key, window_start)
      )`;
    await sql`CREATE INDEX IF NOT EXISTS rate_limit_windows_start ON rate_limit_windows (window_start)`;
  });
}

// The web process may serve its first request before the worker or any route has bootstrapped the database.
// A failed attempt is forgotten so the next request retries; the error still propagates so callers deny the request.
export function ensureLimiterSchema(): Promise<void> {
  schemaReady ??= createLimiterSchema().catch((error: unknown) => {
    schemaReady = undefined;
    throw error;
  });
  return schemaReady;
}

export function resetLimiterSchemaForTests() {
  schemaReady = undefined;
}

// Atomic per-minute counter in FleetHub's own PostgreSQL, shared by every application instance. The upsert takes a row
// lock, so concurrent requests cannot both read a stale count; the database clock keeps instances on one window.
// Errors propagate so callers deny the request rather than allow it.
export async function consumeSharedLimit(identity: string, maximum: number): Promise<{ allowed: boolean }> {
  await ensureLimiterSchema();
  const [row] = await queryClient`
    INSERT INTO rate_limit_windows (key, window_start, count)
    VALUES (${identity}, to_timestamp(floor(extract(epoch FROM clock_timestamp()) / ${windowSeconds}) * ${windowSeconds}), 1)
    ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limit_windows.count + 1
    RETURNING count`.catch((error: unknown) => {
      // A restore or manual reset can drop the table after this process created it; recreate on the next request.
      if ((error as { code?: string }).code === "42P01") schemaReady = undefined;
      throw error;
    });
  if (Math.random() < 0.01) await queryClient`DELETE FROM rate_limit_windows WHERE window_start < clock_timestamp() - interval '5 minutes'`.catch(() => undefined);
  return { allowed: Number(row.count) <= maximum };
}
