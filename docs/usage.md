# Guard configuration and Linux desktop reference

## Protection

| Environment | Intended protection | Qualification |
|---|---|---|
| Claude Code CLI | Launch check + hooks | Wrapper must precede original on PATH; compatible Code required |
| Claude Desktop Code, local | Desktop launch check + monitor + hooks | Shared settings documented; bundled engine/version and actual hooks require manual verification |
| Claude Desktop Chat | Desktop launch check + monitor | Chat does not run Code hooks |
| Desktop remote Code | Depends on remote hook execution environment | SSH/cloud/remote containers not configured or verified by this installer |
| Direct original executable | May be detected later by Desktop monitor | Launch interception is bypassed; original CLI has no wrapper check |

```mermaid
flowchart TD
    Menu[Applications / pinned desktop ID / URL] --> Desktop[User desktop override]
    Terminal[claude on PATH] --> CLI[CLI wrapper]
    Desktop --> Check[Family-specific HTTPS country verification]
    CLI --> Check
    Check -->|All families match configured country| App[Original application]
    Check -->|Country mismatch / unknown / failure| Deny[Deny checkpoint]
    Service[systemd user monitor] -->|While Desktop runs| Check
    Service -->|Violation| Pause[Pause Claude's network side; window stays usable]
    Pause -->|Check passes| Resume[Resume Claude]
    Pause -->|Still failing after 10 minutes| Stop[Freeze everything, then kill and confirm exit]
    Hooks[Submit / expansion / pre-tool hooks] --> Check
```

## Requirements

- Ubuntu 22.04 LTS+, Debian 12+, or Fedora 44+, Python 3.10+, and Linux pidfds (provided by supported distribution kernels).
- `curl`, CA certificates, and `ip` (`iproute2` on Ubuntu and Debian, `iproute` on Fedora). Desktop monitoring requires a working systemd **user** manager.
- Claude Code **2.1.295+**. Older/unrecognized versions are rejected because fail-closed hook errors need `onFailure: "block"`. The wrapper rechecks the version on launch.
- An installed Claude Desktop entry for Desktop protection. Native ELF executables are supported, with actions targeting the same application executable; indirect shell/script, generic Electron, Flatpak and Snap launchers are rejected for safe process identification. No app is downloaded or installed by this project.

The official Linux Desktop package is the primary target. Entries and executable paths are discovered rather than hardcoded. These desktop-entry and systemd instructions apply to Linux. For the macOS launcher, see the [installation guide](installation.md).

## Install

### Core prerequisites

Install any missing core prerequisites with your distribution's package manager.

**Ubuntu and Debian**

```sh
sudo apt install python3 curl ca-certificates iproute2
```

**Fedora**

```sh
sudo dnf install python3 /usr/bin/curl ca-certificates iproute
```

Install `tzdata` if you select an explicit timezone and the package is missing.

### Optional Desktop packages

Install packages for the Desktop features you use with `sudo apt install PACKAGE` or `sudo dnf install PACKAGE`.

| Feature | Ubuntu and Debian | Fedora |
|---|---|---|
| Desktop entry validation (`desktop-file-validate`) | `desktop-file-utils` | `desktop-file-utils` |
| Desktop notifications (`notify-send`) | `libnotify-bin` | `libnotify` |
| GNOME dialogs | `zenity` | `zenity` |
| KDE dialogs | `kdialog` | `kdialog` |

### Run the installer

Run the guard installer **as your regular user**. For CLI and hooks only, run `./install.sh --skip-desktop`.

```sh
./install.sh --dry-run
./install.sh
# Or accept the printed plan for unattended installation:
./install.sh --yes
# Or select another country (ISO alpha-2 code):
./install.sh --yes --country DE
# Optionally set the timezone for newly launched Claude processes:
./install.sh --yes --country GB --timezone Europe/London
```

The installer inspects distribution, shell/session, original CLI/version, existing settings, XDG application and autostart entries, and the user manager. It shows its plan, journals original bytes in timestamped backups, copies a private Python package, creates wrappers, merges hooks, overrides desktop entries, appends marked PATH blocks, enables the monitor, and verifies JSON, wrappers, and service activity. The installer itself does not query ifconfig.io; the enabled monitor immediately checks any matching running Desktop processes and may close them if verification fails. A successful installation is possible outside the configured country; launches remain denied until verification matches.

Open a **new Bash or Zsh terminal** after installation:

```sh
claude-geo-guard check
claude-geo-guard status
claude-geo-guard doctor
claude --version
```

`claude --version` is guarded too. Use the original executable's version only when diagnosing the installation. `check` returns `0` when allowed, `2` when denied or unverifiable. `status` and `doctor` perform a live check and return `2` for denied location or configuration issues. `./install.sh --status` and `./install.sh --check` work before PATH is refreshed.

All commands are also available through `python3 -I run.py COMMAND`. Installed commands are in `${XDG_DATA_HOME:-$HOME/.local/share}/claude-geo-guard/bin`, prepended by marked shell blocks (including existing Bash login profiles). The package has no Python runtime dependencies; curl is used for reliable TLS and IPv4/IPv6 selection. A wheel is available through normal Python build tooling, but `pip install` alone does **not** install integrations: run `claude-geo-guard install` afterward.

## Normal desktop usage

Search for **Claude** in Applications and click its existing entry. The user override retains its desktop-file ID, name, icon, categories, MIME types, arguments, and actions. Each `Exec` goes through the guard; `DBusActivatable=true` becomes `false` so conforming launchers use `Exec`. System package files and original binaries are never modified. Existing user entries are backed up and changed minimally.

When a guarded Desktop launch is denied, a native error window explains why with a short heading, emphasized country values, and a next step. Country mismatches, incomplete verification, monitor failures, and executable changes have distinct explanations. Country checks show the allowed country, each returned IPv4/IPv6 country and IP side by side, and the required providers. A failed request shows **Not verified / IP not returned**; a successful family’s returned values remain visible even if another family fails.

**Close** dismisses the window. **Show details** opens the technical reason and diagnostic command in Zenity; KDE provides an expandable Details area. No button bypasses the policy or automatically retries. After resolving the problem, open Claude again from Applications. The launcher exits with code 2 after dismissal. Dialogs inherit native themes, fonts, text scaling and keyboard controls; formatting uses escaped text without custom colors. On KDE, `kdialog` is preferred when installed; otherwise `zenity` is used. If no dialog helper or usable graphical session is available, the guard attempts a critical notification and keeps the error on stderr. CLI commands and hooks remain terminal-only. Runtime closures use the same dialog style, with a closure explanation and a journal command in Details.

XDG data/config locations, nested desktop IDs, multiple installations, and standard autostart entries are inspected. Existing pinned items that reference the desktop ID should resolve the override. Custom pinned executable commands, independent D-Bus calls, hotkeys, session restore, background services, and other app launchers may bypass it. The guard checks before reactivating an existing process through `Exec`, but cannot control an activation path that ignores `Exec`.

Unsupported entries abort installation before modifications, with a reason. A D-Bus-only entry without `Exec`, an unsafe executable, or a conflict is **not** reported as protected. Renamed entries with neither a Claude name nor a Claude executable reference cannot be discovered automatically. Use the standard package launcher. See [desktop details](architecture.md) and the manual checklist.

## CLI and hooks

The private `claude` wrapper preserves argument boundaries and uses `exec` to preserve exit status and signals. It finds the original executable on PATH while excluding itself and recognizable guard wrappers. It does not replace the vendor's binary. For a nonstandard installation:

```sh
./install.sh --yes --claude-binary '/absolute/path with spaces/claude'
```

Without this option the original is rediscovered on each launch, supporting normal updates. An explicit path is retained until changed by reinstalling. Aliases/functions and shell command caches can override PATH: inspect `type -a claude`, open a new terminal, and run `hash -r` (Bash) or `rehash` (Zsh) when necessary.

Three groups are appended to `~/.claude/settings.json`: `UserPromptSubmit`, `UserPromptExpansion`, and `PreToolUse` (matcher `*`). Each uses exec form with explicit arguments, a one-hour timeout and `onFailure: "block"`. Passing hooks exit 0 with empty stdout and stderr. An initially transient failure still allows the action. A confirmed country, IP or policy failure keeps the same synchronous hook pending. Further mismatches, unreachable networks, route changes and inconclusive checks keep it pending. Only a fresh passing check under the current policy, or an explicit disable, releases it. The guard never saves a prompt or replays a tool call. Canceling the action discards it.

This continuation guarantee applies only within the host deadline. At one hour, compatible Claude Code versions cancel the hook and block the action; they may display a host-generated timeout notice. The [official hook reference](https://code.claude.com/docs/en/hooks#timeouts) documents timeout handling and `onFailure: "block"` (Code 2.1.295+). Disposable-host tests cover all three registered events, including waits beyond the old 30-second limit. They do not certify every real host version or Desktop's bundled engine. Run `claude-geo-guard check` separately for diagnostics.

Hooks share a verdict in `$XDG_RUNTIME_DIR/claude-geo-guard/verdict`, or the state directory when runtime storage is unset. Passing monitor results last one interval plus a 20-second check allowance; hook results last 15 seconds. Parallel waiters share one recheck and release the file lock before sleeping. A separate hold marker preserves confirmed failure through transient results and monitor restarts. Policy and `/etc/hosts` edits invalidate cached results. A hook-local proxy always reaches its own checker, so a monitor pass cannot override it. An enabled healthy session still uses the shell fast path without starting Python.

A waiting hook sends a nonblocking wake byte to a private local FIFO. The message contains no prompt, tool arguments, addresses or process IDs. The monitor independently verifies Desktop's connection even when routes are unchanged. It does no Desktop probe if no protected process is open. A hint received during a check requests one coalesced follow-up; route and hint wakeups preserve the regular check deadline. Standalone hooks recover without a monitor.

Upgrades replace only the exact handlers recorded in the ownership manifest, at the same positions, including older 30-second handlers. Unrelated hooks retain their order, the original uninstall backup is retained, and edited guard handlers cause a conflict. Reinstall to apply the new timeout to an existing installation.

Anthropic documents that local Desktop Code sessions share these settings and hooks. This installer checks the **standalone CLI's** version, not Desktop's bundled engine. Verify all three events and failure handling in an actual local Desktop session before relying on them. Managed settings, project restrictions, disabled hooks, different config directories, or engine changes can prevent execution. `CLAUDE_CONFIG_DIR` overrides are rejected by installation. Remote sessions run on another execution host: even when hooks are installed there, they check **that host's** egress, not your laptop's. This version does not configure remote hosts.

## Runtime policy and configuration

Your editable settings live in **`~/.config/claude-geo-guard/config.json`**, or `$XDG_CONFIG_HOME/claude-geo-guard/config.json` when XDG_CONFIG_HOME is set to an absolute path. The installer creates this small file; you can edit it with any text editor:

```json
{
  "allowed_country": "GB",
  "timezone": "Europe/London",
  "interval": 15,
  "grace": 5,
  "enabled": true,
  "allowed_ips": [],
  "success_notifications": true,
  "offline_notifications": true
}
```

| Setting | Meaning |
|---|---|
| `allowed_country` | Allowed ISO country code; default `GB`. |
| `timezone` | IANA timezone for new Claude processes; `null` or `"inherit"` selects a timezone for the allowed country (the default). |
| `interval` | Seconds between completed monitor cycles; 5–300, default 15. |
| `grace` | Legacy config key, 0–30, default 5. Retained for compatibility; both platforms pause and, if unresolved for ten minutes, stop processes before killing them. Runtime enforcement ignores this value. |
| `enabled` | Defaults to `true`. Set to `false` to skip automatic launch checks, timezone overrides, hook checks and runtime monitoring. |
| `allowed_ips` | Optional array of exact IPv4/IPv6 addresses. Omitted or `[]` disables IP matching; country checking remains required. |
| `success_notifications` | Optional boolean; `true` (default) confirms guarded Desktop launches, `false` disables success confirmations. |
| `offline_notifications` | Optional boolean; `true` (default) notifies when the monitor enters offline mode and when the connection is verified again. Offline mode never blocks Claude, so `false` only silences these notices; the journal still records `offline_mode` and `connection_restored`. Pause notices are not affected. |
| `split_tunnel` | Optional boolean; `false` (default). `true` skips the ifconfig.io probe and checks only the Claude endpoints. |

Use `claude-geo-guard disable` and `claude-geo-guard enable` to change protection after installation. For an unattended install with protection off, use `./install.sh --yes --disabled`. The CLI wrapper and Desktop launcher show the enable command whenever they open Claude with protection disabled. Manual diagnostics still perform a live check.

The required keys are `allowed_country`, `timezone`, `interval` and `grace`. Use valid JSON with no comments or trailing commas; duplicate/unknown keys, wrong types and out-of-range values are rejected. Save the complete file atomically where your editor supports it: incomplete or invalid saves deny new checks and cause the running monitor to stop protected apps at its next cycle. It logs the configuration error and keeps running so it can recover after you fix the file. `claude-geo-guard doctor` reports validation errors, the config path and current settings, and also performs a live country check.

Country edits apply to subsequent checks. The service reloads the interval at each cycle, after any current wait; no restart is needed. Timezone edits apply only to newly launched processes—fully quit and reopen Desktop. Reinstallation retains saved values unless you supply explicit installer flags. The `set-country` and `set-timezone` commands edit this same file atomically.

When `allowed_ips` is nonempty, **every usable family must return both the allowed country and an address in the list**. For dual stack, include the permitted IPv4 and IPv6 addresses; listing only IPv4 will deny a usable IPv6 connection. Matching uses canonical exact addresses, not CIDR ranges, hostnames or wildcards. Use the addresses in `claude-geo-guard check`’s `ips` field when configuring the list; IPv6 spelling is normalized.

Successful Desktop launches show a short **Claude connection verified** popup with the country and returned IP, whether IP matching is enabled or not. Failure windows show the same returned values. On Linux the popup uses Zenity or KDialog, opens alongside Claude, and closes after five seconds or when you click OK. The monitor never shows success/recovery notifications and never opens or restarts Claude. Set `success_notifications` to `false` to disable launch confirmations. Failure windows always remain enabled. `check` and `doctor` print terminal reports by default. Pass `--json` to either command for the full machine-readable result; successful hooks remain silent.

See [network checks](network-checks.md) for the required providers, anonymous probes, and split-tunnel configuration.

Installer ownership records and Base64 restoration copies remain private internal state under `~/.local/state/claude-geo-guard/manifest.json` and `backups/`. They are not runtime settings and do not belong in config.json. There is no legacy-settings fallback or migration layer. If an installed guard has no config.json, create the complete file above with your desired values before reinstalling, or supply the country and timezone. If omitted during recovery, the interval defaults to 15 seconds and the termination grace period to 5 seconds:

```sh
./install.sh --yes --country GB --timezone Europe/London
```

Uninstall removes an untouched, installer-created config, but retains pre-existing or user-edited preferences, including edits made before a later reinstall. The [example config](../templates/config.json) shows first-install defaults.


Select one allowed country during installation with `--country CODE`. A first installation defaults to `GB`; reinstalling without `--country` retains your saved selection. Codes are case-insensitive ISO 3166-1 alpha-2 values, such as `GB`, `DE`, `FR` or `US`. The informal alias `UK`, country names and lists of countries are rejected.

Change it afterward without reinstalling:

```sh
claude-geo-guard set-country DE
claude-geo-guard status
```

The command atomically updates the saved policy, creates a backup journal, and leaves your hooks, launcher entries and other settings untouched. The new country applies at the next launch, hook or monitor check; no service restart is required. A running Desktop process may be closed on the next monitor check if its egress no longer matches. A country change during an in-flight verification denies that check and asks you to retry. Invalid or unreadable saved policy data denies verification.

`check`, `status`, `doctor`, and runtime logs show the configured `allowed_country`. The country lives in config.json; the installation manifest remains internal restoration state.

### Optional application timezone

Set a timezone at installation with `--timezone Europe/London`, or change it afterward:

```sh
claude-geo-guard set-timezone Europe/Berlin
claude-geo-guard check
claude-geo-guard doctor
# Remove the override and inherit a timezone from the allowed country:
claude-geo-guard set-timezone inherit
```

Use a case-sensitive IANA timezone name, such as `Europe/London`, `Asia/Tehran`, or `America/New_York`; `UTC` is also supported. Names are validated against the timezone database, and an explicit selection requires the OS `tzdata` package. The default, **inherit**, selects the first timezone listed for the allowed country in the system tzdata `zone.tab` file. For a different region within that country, set an explicit IANA timezone. Reinstallation without `--timezone` retains the saved choice; `--timezone inherit` clears it.

This setting passes `TZ` to newly launched Claude CLI and Desktop processes and their inheriting children. **Fully quit Desktop and relaunch it through Applications, and start new CLI sessions, after changing it.** Activating an already-running Desktop instance cannot change that process's environment. The monitor does not rewrite running process environments or restart Claude for this setting.

The system timezone, clock, shell environment, and systemd user-manager environment are unchanged. No root privileges are needed. Changing the allowed country updates the inherited timezone for new launches. An explicitly selected timezone stays fixed. It does not change the public IP or which country is allowed. The complete config is validated at checkpoints, so an invalid timezone value also denies checks until repaired. The override only reaches guarded launches; remote sessions and app components that ignore `TZ` require separate verification. Use `check` to see the timezone for new launches and its current UTC offset. The CLI launch message and Desktop success notification also show this setting. With `inherit`, the guard displays the timezone selected for the allowed country, for example `Asia/Tehran (UTC+03:30) (inherited from allowed country)`. With protection disabled, the override is inactive.

Run `doctor` to verify the local clock in a temporary child process using the guard's launch environment. Its report shows the child's `TZ` and local timestamp with UTC offset. `doctor --json` includes the saved `timezone` and observed `timezone_probe`.

```sh
./install.sh --yes --interval 15 --grace 5
systemctl --user status claude-geo-guard.service
journalctl --user -u claude-geo-guard.service
```

The user service starts with the user manager and does not require a terminal or root. Default interval: 15 seconds **after each completed cycle**, plus the check's duration, configurable from 5–300 seconds. The legacy `grace` value is retained in config but does not affect runtime enforcement. No requests are made while no protected Desktop processes are found. It never restarts Claude. Persistent journal logging is governed by your system's journald configuration.

On Linux, the Desktop launcher starts Claude in its own systemd user scope, so every helper it starts stays identifiable even after it detaches. On macOS, the monitor tracks observed process identities and descendants. On both platforms, when a check fails for a reason other than connectivity, such as a country or IP mismatch, the monitor **pauses** Claude instead of closing it:

- The network service, the embedded Claude Code and other helpers are stopped. The window keeps running, so you can scroll and read loaded chats; anything that needs the network waits.
- A notification names the detected country. Checks continue at the normal interval, and a routing change, such as disconnecting a VPN, triggers one immediately. Claude resumes as soon as a check passes; a routing change alone never resumes it.
- While paused, the monitor looks every two seconds for new helpers and for connections opened by the window's own processes. If the window connects directly, it is paused too.
- If no check passes within 10 minutes (`--pause-limit` on a manually started monitor), Claude is frozen completely, killed, and the monitor confirms that every process exited.

Disabling protection or stopping the monitor resumes a paused Claude. If the monitor crashes, its replacement takes over the pause. macOS uses the same pause/resume policy; there is no close-first option.

When the monitor starts closing Claude after a failed check, it requests an error window immediately. On Linux it also sends a critical desktop notification so you can see the reason if another window has focus. Its **Show details** view includes the failure reason and the command for reading the journal. The dialog runs in a separate worker: leaving it open does not pause checks or termination. Only one runtime window is shown at a time; additional incidents still appear in the journal. Closing the window never relaunches Claude. Stopping the monitor also closes its dialog helper. If the service cannot display the window, it records the failure in the journal.

To inspect closures or watch new checks:

```sh
journalctl --user -u claude-geo-guard.service -n 100 --no-pager -o short-iso
journalctl --user -u claude-geo-guard.service -f
```

`runtime_check` records the verdict, country codes, provider and process count. `runtime_paused`, `runtime_pause_escalated` and `runtime_resumed` record a pause. `runtime_stop_requested` records why termination began. On Linux, `runtime_stop_finished` reports `verified: true` only when every stopped process exited, and lists survivors otherwise. Provider failures identify the address family, a safe error category, curl exit code and HTTP status when available. For example, `IPv4: provider request timed out (curl exit 28)` distinguishes a timeout from a country mismatch. Raw provider bodies, headers and credentials are not logged; the monitor journal omits observed IP addresses. CLI check output, Desktop failure stderr and UI messages include returned IPs as requested. Old entries containing only `CalledProcessError` cannot reveal the original curl exit code retroactively.
Process selection uses exact executable paths, the current UID, `/proc` ancestry and process start times. Signals use pidfds, with identity revalidation, to avoid killing a reused PID. Previously observed children remain tracked after reparenting during the monitor's lifetime. Already detached children that have never been observed, and children surviving a monitor restart without a recognizable executable, may be missed.

Launches through the desktop override require an active monitor. The launcher starts an inactive monitor and denies launch if startup fails; an already running app is not automatically isolated if the monitor dies. Service restarts are rate-limited. Restart existing Claude sessions after installation so settings are loaded, and review the journal for running instances.

For a headless machine or an intentionally CLI-only install:

```sh
./install.sh --yes --skip-desktop
```

This explicitly leaves Desktop unprotected. Changing an existing Desktop installation to CLI-only requires uninstall first. The provider URL remains fixed; the saved country selection is shared by all protection layers and has no environment override. There is no allow cache, telemetry, automatic observed-IP history file, or firewall modification. Explicit allowed IPs are stored in your config and its backups; your desktop may retain notification history.

## Networking and VPNs

IPv4 and IPv6 are checked independently; **every usable family must return the configured country**. With the default GB policy, a GB IPv4 result plus non-GB or unverifiable IPv6 denies access. A genuinely single-stack connection matching the selected country is allowed; no usable routes denies access. Route, rule and interface snapshots before and after verification detect many network changes, but cannot eliminate time-of-check/time-of-use races or changes that revert between snapshots.

With the default GB policy, a routed UK VPN may satisfy the policy, including when the user is physically elsewhere. The provider observes public egress, not physical location. Geolocation can be wrong or delayed. Destination/UID/port-specific VPN routing can make Claude use a different egress from the provider or route probes. See [security model](security-model.md).

Nonempty HTTP(S)/ALL proxy variables cause denial because family-specific verification through a proxy would be ambiguous. Curl proxying and `.curlrc` are disabled for the request; normal certificate validation stays enabled. Application-internal proxies cannot be detected reliably. Requests require HTTP 200 and an ISO country code. Connection timeout is 3 seconds for Claude endpoints and 2 seconds for ifconfig.io, HTTPS total timeout 6 seconds per family, with an 8-second subprocess watchdog; families and endpoints are queried concurrently. A request that only timed out or failed to connect is retried once with a 6-second connection timeout and a 9-second total. If one endpoint then verifies the allowed country for every family and the others only timed out, the check passes. Each route command has a 1-second timeout. Each network check has a 20-second budget; the synchronous hook can wait up to its configured one-hour host deadline. Outages and provider rate limiting leave running Claude open (offline mode); only a confirmed mismatch or hard failure stops it.

## Updating and uninstalling

Run `./install.sh --dry-run` and `./install.sh --yes` from the new checkout to update. No duplicate hooks or PATH blocks are created. Rerun after Desktop package updates: a same-path binary replacement remains monitored, while changed launcher paths are refreshed by reinstallation. A stale/missing executable fails closed. `doctor` reports changed source entries. Review newly added Desktop launch methods after updates.

```sh
./uninstall.sh
# Or, while installed:
claude-geo-guard uninstall
```

Uninstall stops/disables the service, removes exact owned hooks, restores original desktop launch commands, removes managed PATH blocks and package files, and retains backups. It merges against **current** settings rather than restoring a stale backup. New preferences, hooks and unrelated shell/desktop edits survive. Edited/combined owned hooks, modified managed files or changed launch commands cause an explicit conflict: reconcile before retrying. Normal original Claude executables are left intact. Empty directories and retained journals may remain; user-created files are never recursively deleted.

See [installation and recovery](installation.md) and [troubleshooting](troubleshooting.md).

## Primary references

Documentation reviewed 2026-11-14:

- [Official Desktop installation and Linux requirements](https://support.claude.com/en/articles/10065433-install-claude-desktop)
- [Desktop Code and shared settings](https://code.claude.com/docs/en/desktop)
- [Hook configuration, events, exec form and failure behavior](https://code.claude.com/docs/en/hooks)
- [Claude Code changelog](https://code.claude.com/docs/en/changelog) — exec form introduced in 2.1.139; `onFailure` for command hooks in 2.1.295
- [FreeDesktop Desktop Entry Specification](https://specifications.freedesktop.org/desktop-entry/latest-single/)
