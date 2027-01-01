# Agent-guided install

[Back to the README](../README.md)

These are instructions for an AI agent installing srxsync from
https://github.com/mechubsec/srxsync on a user's behalf. Follow them in order
and stop for the user's answer where a step says so. Commands are for bash or
zsh on Linux or macOS; translate them if the user's shell differs.

**srxsync pushes configuration to live Juniper SRX firewalls.** Installing it
does not authorize you to contact a device or change one.

## Rules for the whole session

- Never run `srxsync push` without `--dry-run`. A real push is the user's own
  action, after they have reviewed the `check` and dry-run output.
- Never schedule srxsync (cron, systemd timer, CI, agent loop).
- Never run `pytest tests/integration` or plain `pytest`: with a
  `tests/lab.yaml` present it changes real devices.
- Never print, log, or paste passwords, tokens, or private keys. Refer to files
  by path. Do not ask the user to type a secret into the chat.
- Credential, token, and key files must be mode `0600` (or `0400`). Check with
  `stat -c %a <file>` (macOS: `stat -f %Lp <file>`) and refuse to continue if
  one is wider.
- Put no secrets in your MCP or agent config.
- Never add, change, or remove `known_hosts` entries, run `ssh-keyscan` into it,
  or answer an SSH fingerprint prompt. Accepting a host key is the user's
  decision.
- Do not pipe anything from curl into a shell, and never `pip install srxsync`
  by name: install only from the clone below.

## 1. Detect the environment

Report to the user: which agent you are, the OS, `python3 --version`, and
whether `systemctl --user show-environment` works. srxsync is a command-line
tool: it installs no service or timer, so systemd is not needed. It needs
Python 3.11 or newer. If you cannot run shell commands, say so and give the
user the exact commands instead.

## 2. Pin a release

Resolve the newest release tag and clone only that tag, never `master`:

```bash
git ls-remote --tags --refs --sort=-v:refname https://github.com/mechubsec/srxsync.git \
  | grep -E 'refs/tags/v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1
SRC="$(mktemp -d)/srxsync"
git clone --branch <tag> --depth 1 https://github.com/mechubsec/srxsync.git "$SRC"
git -C "$SRC" rev-parse HEAD
```

If there is no tag, stop and tell the user. Report the tag and commit. From here
on, follow the copy of this guide inside the clone.

## 3. Review before installing

Read `pyproject.toml`, `README.md` (especially [Safety](../README.md#safety)),
`srxsync/cli.py`, and `srxsync/orchestrator.py` in the clone, then tell the
user:

- **Writes:** a virtualenv at `~/.local/share/srxsync/venv`, an inventory and
  optionally an env file in `~/.config/srxsync/`. No services.
- **Network at install:** GitHub for the clone, PyPI for dependencies
  (`junos-eznc`, `lxml`, `PyYAML`, the chosen extras and their dependencies,
  and the `setuptools` build tools).
- **Network at run time:** NETCONF over SSH, TCP port 830 (fixed), to the
  source and every target; plus Vault if they choose it.
- **Safety:** `push` loads config, runs `commit confirmed` (default 5 minutes)
  and then confirms it itself. The timer covers a crash or lost connection in
  between, **not** a bad config. There is no approval step. `--replace` also
  removes siblings inside synced subtrees (zones are always merged), with
  [limits](../README.md#what---replace-may-leave-behind).
- **Device locks:** `check` and `--dry-run` change nothing, but they take an
  exclusive configuration lock on each device while reading.
- **SSH host keys** are verified against `~/.ssh/known_hosts`; unknown or
  changed keys are refused (see [SSH host keys](../README.md#ssh-host-keys)).
  If `srxsync/transport/pyez.py` in the clone does not set
  `hostkey_verify=True`, stop.

Stop if anything in the clone differs from this or looks unexpected.

## 4. Ask the user

Wait for answers to all of these:

1. Which machine should srxsync run on?
2. The source (master) device, and **one lab target** for the first run. Add
   other targets only after that run has been reviewed.
3. Which device account to use. It needs NETCONF over SSH enabled on the device
   (`set system services netconf ssh`) and permission to lock the
   configuration, so a read-only login class is not enough.
4. Credential backend:

   | Backend | Extra | Where the credential lives |
   |---|---|---|
   | `env` with an SSH key file (preferred) | none | key file on disk; `SRX_USER_<HOST>`, `SRX_SSH_KEY_<HOST>` |
   | `keyring` | `[keyring]` | OS keyring entry `srxsync/<auth.key>` as `username:password` (a headless host may have no keyring service) |
   | `vault` | `[vault]` | KV v2 secret under the `secret/` mount with `username` and `password`; `VAULT_ADDR` (https) and `VAULT_TOKEN` |
   | `netrc` | none | `~/.netrc`, mode 0600 |
   | `env` with a password | none | `SRX_PASSWORD_<HOST>` (least preferred) |

5. Which categories each target receives: `objects`, `policies`, `nat`, `qos`,
   `zones`, `name-servers`, `ntp`, `syslog`, `domain-name`, `time-zone`
   (see [Categories](../README.md#categories)). Also any `zone_map`.
6. Whether they need the `rustez` transport (extra `[rust]`, Python 3.12
   exactly, x86_64 Linux). The default `pyez` needs no extra and is the one to
   use for the first run: rustez 0.20.2 is not yet verified on hardware.

## 5. Confirm

Show every command you will run and every file you will write, with secrets as
placeholders, and wait for approval. The files:

`~/.config/srxsync/inv.yaml` (no credentials in it):

```yaml
source:
  host: <master>
  auth: { provider: env }

targets:
  - host: <lab-target>
    auth: { provider: env }
    include: [<categories>]
```

For `keyring`, use `auth: { provider: keyring, key: <name> }`; for `vault`,
`auth: { provider: vault, path: <path> }`.

For `env` only, `~/.config/srxsync/srxsync.env` (mode 0600). `<HOST>` is the
inventory host in upper case with dots and dashes turned into underscores:

```bash
export SRX_USER_<HOST>=<user>
export SRX_SSH_KEY_<HOST>=<path-to-private-key>
```

If a password or token is needed, the user enters it themselves, outside the
chat: by editing the env file or `~/.netrc`, by running
`~/.local/share/srxsync/venv/bin/keyring set srxsync <name>`, or by exporting
`VAULT_TOKEN` in the shell that runs srxsync.

## 6. Install and verify

Install into the virtualenv, not editable, never with system `pip`. Add only
the extras chosen in step 4, for example `"${SRC}[keyring,vault]"`:

```bash
python3 -m venv ~/.local/share/srxsync/venv
~/.local/share/srxsync/venv/bin/pip install "${SRC}"
~/.local/share/srxsync/venv/bin/srxsync --help
```

**With `[rust]`, create the virtualenv with Python 3.12 instead**, replacing the
first command with `python3.12 -m venv ~/.local/share/srxsync/venv`. On any
other version pip skips `rustez` without an error. If `python3.12` is absent,
tell the user and let them choose: install it themselves, have you run
`uv venv --python 3.12 --seed ~/.local/share/srxsync/venv` (if `uv` is already
installed; it may download a Python), or use `pyez` without the extra. After
installing, confirm the extra is there, and stop if this fails:

```bash
~/.local/share/srxsync/venv/bin/python -c "import rustez"
```

Write the approved files and check their modes. Then ask the user to add the
host key of the source and of the lab target themselves, using each host name
exactly as in the inventory, and to compare each fingerprint with the device's
own over a trusted channel:

```bash
ssh -p 830 <user>@<host> -s netconf
```

After the user approves
contacting the lab devices, run the drift check (`env` users: `source
~/.config/srxsync/srxsync.env &&` first, in the same shell):

```bash
~/.local/share/srxsync/venv/bin/srxsync check --inventory ~/.config/srxsync/inv.yaml --verbose
```

It exits 1 on drift (`DRIFT`) as well as on errors (`ERROR`); drift is an
expected result, not a failed install. The output can include names from the
device configuration. Optionally, also:

```bash
~/.local/share/srxsync/venv/bin/srxsync push --inventory ~/.config/srxsync/inv.yaml --merge --dry-run
```

Stop there. Report the tag, what was installed, and the results.

## Uninstall

```bash
rm -r ~/.local/share/srxsync ~/.config/srxsync
```

Keyring entries (`keyring del srxsync <name>`, before removing the virtualenv),
`~/.netrc` lines, Vault secrets, SSH keys, and the device account are the
user's to remove.
