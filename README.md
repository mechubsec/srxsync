<p align="center"><img src="docs/assets/mechub-mark.svg" width="64" alt="mechub mark"></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/core-axiom.svg">
    <img src="docs/assets/core-axiom-light.svg" width="604" alt="Core axiom: Deterministic decides. The model explains. A human approves.">
  </picture>
</p>

<h1 align="center">srxsync</h1>

<p align="center">a mechub project — fleet sync for Juniper SRX firewalls</p>

> **Unofficial / community project.** This repository is an independent, community-driven project. It is not affiliated with, endorsed by, sponsored by, or supported by Hewlett Packard Enterprise or Juniper Networks. "HPE", "Juniper", "SRX", "JUNOS", "Security Director" and "Juniper Mist" are trademarks of their respective owners and are used here only to describe what this software interoperates with. Please direct support and licensing questions about those products to the respective vendors.

Keep a fleet of Juniper SRX firewalls in sync with a designated master SRX.
Reads selected configuration sections from the master and pushes them to a
list of target devices, with safety rails (`commit confirmed`), drift
detection, and per-target include lists.

An optional Rust-backed NETCONF transport (`--transport rustez`, Python 3.12
only) is available alongside the default PyEZ backend; see [Transports](#transports).

## How to sync configurations across multiple Juniper SRX firewalls automatically

srxsync copies chosen config sections from one master SRX to a list of separate
SRX firewalls over NETCONF. That is a different job from `commit synchronize`
(two routing engines in one chassis), chassis cluster (two nodes acting as one
firewall) or MNHA config sync (two peers).

```
srxsync check --inventory inv.yaml --verbose
srxsync push --inventory inv.yaml --merge --dry-run
srxsync push --inventory inv.yaml --merge --commit-confirmed 5
```

Steps (the inventory format and credentials are in [Quickstart](#quickstart) and
[Secrets](#secrets)):

1. Install ([Install](#install)) and write `inv.yaml` with one `source` (the
   master) and a `targets` list. Each target names the categories it receives in
   its own `include:`.
2. Export credentials for each host, outside the inventory file.
3. `check` compares the master with every target inside the included scope and
   reports `IN SYNC` or `DRIFT`; `--verbose` lists the differing paths. It exits
   non-zero if any target drifts.
4. `push --dry-run` connects to each target, builds the payload and reports a
   per-host status and any zone warnings. It performs no `load` or `commit`.
5. `push` loads the payload, runs `commit confirmed` with an N-minute timer
   (default 5) and then confirms. `--merge` adds and updates; `--replace` also
   removes siblings inside the synced subtrees, except zones, which are always
   merged. One of the two is required. `--replace` has
   [limits](#what---replace-may-leave-behind).

Scope and limits:

- Categories live in `srxsync/data/categories.yaml`; see [Categories](#categories).
  They cover address books, applications, policies, NAT, class of service and
  zones, plus the `system` subtrees name-server, ntp, syslog, domain-name and
  time-zone. Interfaces, routing-options, protocols, chassis and zone-to-interface
  bindings are never synced.
- There is no approval step. Review the `check` and `--dry-run` output before a
  real push.
- srxsync confirms the commit itself right after loading it, so the rollback timer
  protects against a crash or lost connection in between, not against a bad config.
  See [Safety](#safety).
- Each target is handled independently; a failure on one is reported and, with the
  default `--on-error continue`, does not stop the others.

## Install

```
python -m venv .venv
source .venv/bin/activate
pip install -e .[dev]
```

Optional extras:

```
pip install -e .[keyring]   # OS keyring secret provider
pip install -e .[vault]     # HashiCorp Vault secret provider
pip install -e .[rust]      # rustez NETCONF backend (Python 3.12 only; --transport rustez)
```

Python 3.11+ required. The `[rust]` extra needs Python 3.12 exactly on x86_64
Linux: rustez ships only those wheels. Create the virtualenv with
`python3.12 -m venv .venv` for it; on another Python version pip skips `rustez`
without an error.

### Install with your agent

Paste this into your coding agent:

```text
Install srxsync from https://github.com/mechubsec/srxsync by following guides/agent-install.md in its latest release tag. Check what it needs and what it will change before installing, ask me where to run it and what it can access, and show me every command before you run it.
```

The agent follows [Agent-guided install](guides/agent-install.md).

## Quickstart

1. Write an inventory file (`inv.yaml`):

    ```yaml
    source:
      host: srx-master.example.net
      auth: { provider: env }

    targets:
      - host: srx-site-a.example.net
        auth: { provider: env }
        include: [objects, policies, nat, qos, zones]
      - host: srx-site-b.example.net
        auth: { provider: env }
        include: [policies, nat, zones]
        zone_map:            # optional: master zone → slave zone
          DMZ: EDGE
    ```

    Each target's `include:` explicitly lists the categories it will receive —
    no top-level default, no implicit inheritance. Read the inventory and you
    know exactly what every device gets. `zone_map` is optional; see
    [Zone translation](#zone-translation).

2. Provide credentials out-of-band (see [Secrets](#secrets)):

    ```
    export SRX_USER_SRX_MASTER_EXAMPLE_NET=srxsync
    export SRX_SSH_KEY_SRX_MASTER_EXAMPLE_NET=~/.ssh/id_ed25519
    # repeat per target host
    ```

3. Add each device's [SSH host key](#ssh-host-keys) to `~/.ssh/known_hosts`.

4. Check first:

    ```
    srxsync check --inventory inv.yaml --verbose
    ```

5. Push (always commit-confirmed by default):

    ```
    srxsync push --inventory inv.yaml --merge --commit-confirmed 5
    ```

## CLI

```
srxsync push  --inventory inv.yaml (--replace | --merge)
              [--commit-confirmed N] [--max-parallel N]
              [--on-error continue|abort] [--dry-run]
              [--transport {pyez,rustez}]

srxsync check --inventory inv.yaml [--verbose] [--transport {pyez,rustez}]
```

| Flag | Meaning |
|---|---|
| `--replace` / `--merge` | Mutually exclusive. `--replace` annotates each category root with `replace="replace"` so Junos wipes slave-specific siblings within synced subtrees, with [limits](#what---replace-may-leave-behind). `--merge` only adds/updates. Security zones are always merged, never replaced. |
| `--commit-confirmed N` | Commit with an N-minute auto-rollback timer; srxsync calls `commit` again to seal. Default: 5. |
| `--max-parallel N` | Concurrent target workers. Default: 5. |
| `--on-error continue\|abort` | On a per-target failure, continue (exit non-zero at end) or cancel remaining work. Default: continue. |
| `--dry-run` | Fetch source, compute each target's payload and do not load or commit. Prints per-host status and warnings, not the payload or what would change. |
| `--verbose` (check only) | Also list each differing config path of a drifted target on its own line. No XML diff is shown. |
| `--transport {pyez,rustez}` | NETCONF backend. `pyez` (default) is junos-eznc; `rustez` is the Rust-backed client (install with `pip install -e .[rust]`). `rustez` 0.20.2 is [not yet verified on hardware](#transports). |

Exit 0 only when every target succeeded (push) or is in sync (check).

### What `--replace` may leave behind

This comes from reading the code and has **not yet been verified on a device**.

- If the master has nothing at a synced path (for example no `security nat` at
  all), nothing is sent for it, so the target keeps what it has there.
- `system name-server` and `security address-book` are lists, and only the
  master's entries are marked for replacement. A name server or a named address
  book that exists only on the target may stay.

Run `check` after a push to see what still differs.

## Categories

Synced scope is defined in [`srxsync/data/categories.yaml`](srxsync/data/categories.yaml):

| Category | Junos paths |
|---|---|
| `objects` | `security address-book`, `applications` |
| `policies` | `security policies` |
| `nat` | `security nat` |
| `qos` | `class-of-service` |
| `zones` | `security zones` (interfaces pruned — device-specific) |
| `name-servers` | `system name-server` |
| `ntp` | `system ntp` |
| `syslog` | `system syslog` |
| `domain-name` | `system domain-name` |
| `time-zone` | `system time-zone` |

**Excluded from sync:** `interfaces`, `routing-options`, `protocols`, `chassis`,
the rest of `system`, and zone-to-interface bindings. These are device-specific and
never cross-synced.

### Adding a new category

Adding SNMP or anything else is a YAML edit, not a code change. Append
to `srxsync/data/categories.yaml`:

```yaml
snmp:
  paths:
    - /configuration/snmp
```

Then add `snmp` to the `include:` list of whichever targets should receive it.

## Zone translation

A target can use different zone names than the master. Add a `zone_map`
(master zone → slave zone) to the target; unlisted zones keep their name.

```yaml
targets:
  - host: srx-site-a.example.net
    auth: { provider: env }
    include: [objects, policies, nat, zones]
    zone_map:
      APP1: APPS
      APP2: APPS
      APP3: APPS
```

- Zone names are rewritten in policies, global policies, NAT rule-sets and
  address-book `attach`.
- Policy contexts that collapse into one (`APP1→UNTRUST`, `APP2→UNTRUST` →
  `APPS→UNTRUST`) are concatenated in master order. A duplicate policy name in
  a merged context fails that target. `APP1→APP2` becomes `APPS→APPS`.
- **Zones are never deleted.** `security zones` is always merged, even with
  `--replace`. A zone fed by several master zones (`APPS`) is pushed as an
  empty zone: created if missing, otherwise left exactly as the slave has it.
- srxsync warns (stderr, never fails) when it creates a zone, or a zone exists,
  with no interfaces — bind one on the slave.
- Translation is single-pass: `{A: B, B: C}` maps A to B and B to C (no chaining).
- A warning is also printed when a translated policy references a zone that is
  missing on the slave and `zones` is not in `include` (the slave commit will fail).
- A `zone_map` key that isn't a zone on the master prints a warning (likely a
  typo) and is ignored.
- `check` only reports zones srxsync manages: zones that exist only on the slave
  are not drift, and N:1 zones are checked for existence only.
- Entries in a master zone's *own* address-book are not carried to a merged
  zone; keep shared objects in a global address-book.

## Secrets

Credentials never live in the inventory file. `auth.provider` selects a
`SecretProvider`:

| Provider | Reads |
|---|---|
| `env` | `SRX_USER_<HOST>`, `SRX_PASSWORD_<HOST>` or `SRX_SSH_KEY_<HOST>` (tilde-expanded path). Host dots and dashes become underscores. |
| `netrc` | `~/.netrc` entry matching `machine <host>` |
| `keyring` | OS keyring slot `srxsync/<auth.key>`, stored as `username:password` |
| `vault` | HashiCorp Vault path `auth.path`, `VAULT_ADDR` + `VAULT_TOKEN` env |

Example env-var wiring for `srx-a.example.net`:

```
export SRX_USER_SRX_A_EXAMPLE_NET=srxsync
export SRX_SSH_KEY_SRX_A_EXAMPLE_NET=~/.ssh/id_ed25519
```

## SSH host keys

srxsync verifies every device's SSH host key, source and targets alike, with
both transports, and refuses a device whose key is unknown or has changed.
There is no opt-out. Keys are read from `~/.ssh/known_hosts`;
`/etc/ssh/ssh_known_hosts` is not read.

To add a device, connect once, using the host name exactly as it appears in the
inventory:

```
ssh -p 830 <user>@<host> -s netconf
```

Compare the fingerprint shown with the device's own, over a trusted channel such
as its console, before answering `yes`. If a key changed and you expected it,
remove the old one first with `ssh-keygen -R '[<host>]:830'`.

Differences between the transports:

- `pyez` also honours a `UserKnownHostsFile` set for the host in
  `~/.ssh/config`. It cannot parse `@revoked` or `@cert-authority` lines: if the
  file has one, every connection is refused.
- `rustez` reads only `~/.ssh/known_hosts`. It refuses `@revoked` keys and does
  not support `@cert-authority`.

## Safety

1. **No partial commits.** Every `load` is paired with `commit confirmed` +
   `confirm`. Script crash or network drop between them → the SRX
   auto-rolls back after the timer expires.
2. **Per-target isolation.** One target's failure never affects another
   (separate `Transport` instances per worker).
3. **Best-effort cleanup.** On exception, `rollback()` + `close()` run;
   cleanup errors are swallowed so the original error is preserved.
4. **Honest exit code.** Exit 0 only if every target reported success;
   `--on-error continue` does not mask failures.

## Testing

Two layers, no device mocks.

```
pytest tests/unit/            # pure logic against XML fixtures
pytest tests/integration/     # real vSRX lab (skipped if tests/lab.yaml missing)
```

### Lab setup

Copy `tests/lab.yaml.example` to `tests/lab.yaml` (gitignored) and fill in
three vSRX hosts (one master + two slaves). Export credentials per host, or
set the defaults once:

```
export SRXSYNC_LAB_USER=srxsync
export SRXSYNC_LAB_SSH_KEY=~/.ssh/id_ed25519
```

The lab tests exercise the full pipeline — drift detection, merge sync,
`--replace` wipe, and commit-confirmed auto-rollback. Every test is
parametrized over both transports (`pyez` and `rustez`) when the `[rust]`
extra is installed; rustez cases are skipped cleanly otherwise. The
commit-confirmed test waits 75 seconds for the Junos rollback timer, so
expect ~3–4 minutes for a full integration run across both backends.

## Architecture

```
CLI → Orchestrator → (CategoryModel, DiffBuilder, DriftDetector, Transport)
                      │                                            │
                      └──── SecretProvider (env/netrc/keyring/vault)
```

- **CategoryModel** (`categories.py`) — loads `data/categories.yaml`,
  resolves category names → paths + prune rules.
- **DiffBuilder** (`diff.py`) — extracts source subtrees, applies prune
  rules, annotates replace-mode category roots.
- **ZoneMap** (`zonemap.py`) — applies a target's `zone_map`: rewrites
  zone references, merges collapsed policy contexts, pushes N:1 zones as
  empty shells.
- **ZoneWarn** (`zonewarn.py`) — per-target warnings for payload zones
  that are new, empty, or missing on the slave.
- **DriftDetector** (`drift.py`) — canonical XML compare of source vs
  target within the synced scope.
- **Transport** (`transport/base.py`) — abstract; two concrete backends
  selected at runtime via `--transport`:
  - `PyEZTransport` (`transport/pyez.py`) — junos-eznc, default.
  - `RustezTransport` (`transport/rustez.py`) — Rust-backed via
    [rustez](https://github.com/mechubsec/rustez) + rustnetconf,
    gated by the `[rust]` extra. Integration tests parametrize both
    backends so parity is enforced.
- **Orchestrator** (`orchestrator.py`) — async semaphore-capped fanout,
  per-target category resolution and lifecycle (`connect → load → commit
  confirmed → confirm → close`), `--on-error` handling, aggregate exit code.
  Master is fetched once with the union of all target includes.

## Benchmarking

A lightweight wall-time comparator lives at
[`tests/bench/bench_transports.py`](tests/bench/bench_transports.py):

    source .venv/bin/activate
    source ~/.srxsync.env
    python tests/bench/bench_transports.py

It measures 20 fetches and 3 merge-pushes per backend against the
inventory in `inv.yaml` and prints a markdown table. See
[`docs/superpowers/specs/2026-04-23-transport-benchmark-design.md`](docs/superpowers/specs/2026-04-23-transport-benchmark-design.md)
for the exact measurement contract.

## Transports

`master` is the single branch. It ships two NETCONF backends behind the
same `Transport` interface, selected with `--transport {pyez,rustez}`:

- **`pyez`** (default) — [PyEZ](https://github.com/Juniper/py-junos-eznc)
  (`jnpr.junos`). Pure Python; `pip install -e .[dev]` and go.
- **`rustez`** (optional) — built on [rustEZ](https://crates.io/crates/rustez) /
  [rustnetconf](https://crates.io/crates/rustnetconf). Requires Python 3.12
  exactly (rustez ships cp312 wheels only; the `[rust]` extra's marker is
  `python_version == "3.12"`, not `>=`, so it stays a no-op resolver skip on
  newer interpreters instead of a failed source build); install with
  `pip install -e .[rust,dev]`.
  The extra pins `rustez==0.20.2`. Its fetch parity and push path have **not**
  been run against hardware: the earlier lab verification was of the 0.8 line.
  Unit tests check the RPCs it sends against a fake NETCONF server.

**Locking is aligned across backends.** Both PyEZ and rustez take an
exclusive config lock at `connect()` and hold it until `close()`, so `check`
and the source fetch lock each device while reading, on either backend. This
closes the window rustez previously left open between `connect()` and the
first `load()`, where another session could mutate the candidate
config underneath an in-flight push. See [#8](https://github.com/mechubsec/srxsync/issues/8).

## License

Licensed under [MIT](LICENSE).

## Contributing

Unless explicitly stated otherwise, contributions submitted for inclusion in this project are licensed under the [MIT License](LICENSE).

---

<p align="center">
  <img src="docs/assets/mechub-mark.svg" width="28" alt=""><br>
  <sub><code>a mechub project</code><br>
  <a href="https://github.com/mechubsec">github.com/mechubsec</a></sub>
</p>
