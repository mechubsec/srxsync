# Changelog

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

Known limitations: SSH host keys are not verified; NETCONF port 830 is fixed.
