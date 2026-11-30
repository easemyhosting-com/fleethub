# FleetHub roadmap

This page summarizes the product state and direction. Feature-specific behavior
and setup instructions remain in the linked documentation.

## Implemented today

FleetHub is a local-first inventory and capacity tracker. Its Next.js application
stores accounts, resources, usage observations, project needs and resource links
in PostgreSQL. A separate worker collects read-only provider metadata. Manual
inventory remains available when no provider connection is configured.

The application includes an encrypted PostgreSQL credential store, optional
external secret-store references, session and API-key authentication, provider
connectors, expiry tracking, usage reporting, and read-only agent access through
MCP. Project hooks accept scoped need and usage reports. The dashboard compares
registered resources and reports uncertainty when a value has not been
measured.

Safety invariants:

- Inventory collection is read-only. The worker does not provision, modify or
  delete provider resources.
- Recommendations return plans and comparisons. FleetHub does not dispatch or
  execute workloads.
- Unknown usage stays unknown; catalog limits are not measured usage.
- Credentials are not returned to agent context or browser code. Stored
  credentials use the configured backend and server-side access controls.
- Provider quotas remain separate. FleetHub does not create accounts or evade
  provider limits.
- External reports are unverified observations and do not change inventory or
  permissions.
- OCI targets are excluded from workload placement.

See [scope and guardrails](01-scope-and-guardrails.md),
[resource coverage](65-resource-coverage-matrix.md), and the
[agent context contract](26-agent-context-contract.md) for detail.

## Near term

- Fix first-operator setup in non-local mode (fix in review). On fresh
  PostgreSQL the auth route returned HTTP 503 until the worker created the
  shared rate-limit table. The web process now creates the table before its
  first limiter call. Verified on disposable PostgreSQL 18.7 with the worker
  stopped, two replicas initializing concurrently, a worker-initialized
  database, and HTTP 503 while the database is down.
- Complete synthetic release acceptance on the fixed revision. Cover
  authenticated browser setup, optional integration skips, manual inventory,
  agent access and revocation over HTTP and MCP, project needs, storage
  comparison, restart, and backup/restore. Record the exact revision and run
  the repository checks with the Node version pinned in `.nvmrc`.
- Finish repository privacy hardening. The `pre-push` hook now scans every
  unpublished commit for secrets, sensitive paths and private identifiers, so a
  later deletion cannot hide an earlier addition, and it fails closed when
  gitleaks is missing. Remaining: run the same range checks in pull request CI,
  have the repository owner make the history `policy` job required on `main`
  and confirm remote push protection, and settle how to handle commits on
  `main` that were published before the noreply identity rule.
- Close the open items from the external threat model. Operator checks on the
  remaining guard-only mutations and an explicit Google email-conflict error
  are in review. Still open: unauthenticated callers share one login
  rate-limit bucket unless `FLEETHUB_TRUSTED_IP_HEADER` is set, so one client
  can block sign-in for others; add a per-account login limit and warn at
  startup in non-local mode. Cap YAML documents per file and workloads per
  GitOps report.
- Complete the resource-advisor boundaries and improve fit explanations using
  measured capacity, billing evidence and explicit unknown states.
- Finish the documented credential-backend selection and migration workflow
  with validation, rollback and clear operator status.
- Improve setup guidance for connecting existing services and recovering from
  incomplete or expired integrations.

## Medium term

- Review the observation and recovery contracts after core acceptance. Build
  one fixture-backed CIPOOL reporter with a resource-scoped credential and an
  operator-only host memory card. Keep unverified estimates out of capacity
  advice. Exercise legacy writer fencing, revocation, expiry and restore before
  enrollment. A staging cutover needs a jointly reviewed migration contract,
  a tested release pair, and a rollback drill.
- Extend resource coverage only when an integration can report trustworthy
  account, capacity and usage evidence.
- Improve project footprint and GitOps inference while keeping inferred links
  distinct from declared usage.
- Add connector health and rescan controls with bounded schedules and explicit
  operator control.
- Improve agent interoperability while preserving read-only defaults and
  scoped credentials.

## Later

- Consider optional, owner-approved assistance for host enrollment after the
  proposal and permission model is independently reviewed.
- Consider a project decision webhook or reservation model only with explicit
  ownership, expiry, idempotency and provider-limit rules.
- Revisit broader transport and identity support for agents when client
  requirements are known.

These items are proposals, not commitments. A feature moves into implementation
only after its scope, owner and safety checks are documented.

## Non-goals

- Creating provider accounts, combining quotas or evading usage limits.
- Provisioning, changing or deleting cloud resources.
- Running arbitrary shell commands, SSH sessions or workloads on registered
  hosts.
- Treating catalog limits or third-party reports as measured facts.
- Giving agents write access to inventory, credentials or provider accounts by
  default.
- Requiring optional AI, external vaults or private-network integrations for
  manual inventory use.
