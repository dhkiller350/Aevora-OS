# Aevora OS

A real Debian-based Linux operating system project with Python system services, C#/.NET backend and native-app components, SQLite persistence, and HTML/CSS/JavaScript prototypes.

## Run & Operate

- `pnpm --filter @workspace/api-server run dev` — run the API server (port 5000)
- `pnpm run typecheck` — full typecheck across all packages
- `pnpm run build` — typecheck + build all packages
- `pnpm --filter @workspace/api-spec run codegen` — regenerate API hooks and Zod schemas from the OpenAPI spec
- `pnpm --filter @workspace/db run push` — push DB schema changes (dev only)
- Required env: `DATABASE_URL` — Postgres connection string

## Existing workspace stack

- pnpm workspaces, Node.js 24, TypeScript 5.9
- API: Express 5
- Existing API workspace DB: PostgreSQL + Drizzle ORM
- Validation: Zod (`zod/v4`), `drizzle-zod`
- API codegen: Orval (from OpenAPI spec)
- Build: esbuild (CJS bundle)

## Aevora OS layout

- `apps/` — user-facing applications and UI prototypes
- `services/` — Python system services and automation
- `server/` — C#/.NET backend and future native-app components
- `database/` — SQLite schemas, migrations, and data utilities
- `iso/` — Debian image and installer configuration
- `scripts/` — build and maintenance scripts
- `branding/` — visual identity assets
- `docs/` — architecture and project documentation
- `tests/` — cross-project and integration tests

See `README.md` for the project overview and technology decisions.

## Current prototypes

- `apps/registry.json` is the central application registry.
- `apps/ui/` contains shared theme tokens, CSS primitives, and UI helpers.
- `apps/desktop/` contains the Aevora desktop and window manager prototype.
- `apps/search/` contains the local search client.
- `services/search-indexer/` contains the SQLite FTS5 search service.

## Architecture decisions

- Aevora OS is a real Linux-based OS project targeting Debian; it is not a Windows simulator.
- HTML/CSS/JavaScript are used for fast UI prototyping.
- Python is used for system services; C#/.NET is used for backend and future native applications.
- SQLite is the default embedded database for local persistent state.
- Existing workspace files and services are preserved while the OS project is scaffolded alongside them.

## Product

The product target is Aevora OS 1.0: a native Debian 13 (Trixie) amd64 live
and installable system, built with Debian live-build, XFCE, Calamares, and GRUB
for BIOS and UEFI. The default image is the minimal profile; the full profile
also stages the Aevora prototype desktop and local services. The source ISO has
not yet been built or boot-tested in this workspace.

ISO build and test entry points are Linux shell scripts under `scripts/`.
Build on a privileged Debian 13 amd64 host (physical machine or VM); this
project does not provide a native Windows build wrapper.
The full ISO points to the signed Aevora Release Hub APT repository. The
uploaded update-center `.deb` is being hardened separately and is not included
in the ISO. A self-hosted Pi publisher remains an optional alternative.
Release Hub publishing and installed-client update behavior still need
real-device verification.

## User preferences

- Do not delete existing files when adding Aevora OS structure or components.

## Gotchas

- The repository already contains an existing pnpm workspace and API/design artifacts. Keep those intact unless a future request explicitly changes them.
- The final OS target is Debian/Linux; avoid introducing Windows-only assumptions into services, packaging, or architecture.

## Pointers

- See the `pnpm-workspace` skill for workspace structure, TypeScript setup, and package details
