# Changelog

## Unreleased

- Stricter input validation. `--commit-confirmed` and `--max-parallel` must be
  1 or greater. The inventory must list at least one target, and unknown keys,
  duplicate keys, repeated target hosts and a target that is also the source
  are now reported as errors.
- Documentation and help text now describe what `--replace` may leave on a
  target, and what `check --verbose` and `push --dry-run` print.

## 0.1.0

First tagged release.

- `srxsync check` reports drift between a master SRX and each target.
- `srxsync push` with `--merge` or `--replace`, `--dry-run`, and
  `commit confirmed` (confirmed automatically after load).
- Per-target category include lists: `objects`, `policies`, `nat`, `qos`,
  `zones`, `name-servers`, `ntp`, `syslog`, `domain-name`, `time-zone`.
- Per-target zone translation (`zone_map`) with zone warnings.
- Credential providers: `env`, `netrc`, `keyring`, `vault`.
- Transports: `pyez` (default) and `rustez` (`[rust]` extra, Python 3.12).
- Agent-guided install: [guides/agent-install.md](guides/agent-install.md).

- SSH host keys are verified against `known_hosts` by both transports; unknown
  or changed keys are refused.

Known limitations: NETCONF port 830 is fixed. The `rustez` transport (0.20.2)
has not been verified on hardware.
