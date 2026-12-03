# Changelog

## Unreleased

- `install.sh --branch NAME` installs the latest commit of a published branch, including branch names with slashes. Branch builds show the commit ID in their version. Source options are mutually exclusive, and malformed names fail before downloading.

- Confirmed hook failures silently hold the original prompt or tool call until a current check passes or protection is disabled. Actions are never saved or replayed. Installed synchronous hooks have a one-hour host timeout with fail-closed handling; rerun the installer to migrate exactly owned older handlers.
- Concurrent waiting hooks share checks and wake the Desktop monitor once per shared incident, including on unchanged routes. Transient results cannot release a confirmed hold, and healthy hooks retain their shell fast path.
- Pause recovery handles Darwin start-time tuples and preserves the unresolved-pause deadline across monitor restarts. macOS uses pause/resume as its only runtime policy, with final closure after ten unresolved minutes. The legacy `grace` setting is retained for config compatibility and ignored by runtime enforcement.

## 0.16.0

- The default timezone setting, `inherit`, now follows the guard’s allowed country for new Claude sessions. Existing installations with `timezone: null` also pick up this change. For countries with several timezones, the guard uses the first entry in system tzdata. Set an explicit IANA timezone to choose another region.
- `check`, the CLI launch message, and the Desktop success notification show the selected timezone and UTC offset. Country-derived selections have the label `(inherited from allowed country)`.
- Interactive setup immediately explains an invalid country or timezone and repeats that question. If tzdata has no timezone for the allowed country, select an explicit IANA timezone.
- `doctor` verifies the launch timezone in a temporary child process and reports its local time and UTC offset.

## 0.15.1

- The CLI help now explains that `install` can update Claude Geo Guard.

## 0.15.0

- In the terminal, `check` colors each destination row green when its country matches your configured country and red when it differs. Plain terminals, redirected output and `--json` keep their usual formatting.
- The installed `claude-geo-guard install` command shows the current and target versions before setup. Press Enter to accept an available update, or answer no to configure the installed version.
- Installs made with `--dev` show the release number and the first eight characters of the installed commit in `claude-geo-guard version` and `--version`.

## 0.14.0

- The installer supports Fedora 44 and newer. Use `--skip-desktop` for Claude Code alone. Desktop protection requires a compatible native Claude Desktop installation.
- On Linux, `doctor` identifies the package for each missing command and lists optional desktop tools separately. The installation guide separates core prerequisites from optional desktop packages for Ubuntu, Debian and Fedora.

## 0.13.0

- Claude Code hooks no longer block prompts or tools when the connection only could not be verified, for example on a slow network. They block only on a confirmed country, IP or policy failure, matching the monitor.
- A blocked tool call now ends Claude's turn and shows the reason to you only. Before, the reason was returned to Claude as a tool error and became part of the conversation. A blocked prompt is not sent, and its reason is also shown only to you.
- Hooks reuse the monitor's latest verdict instead of checking the network on every prompt and tool call. A fresh verdict is answered by the installed shell wrapper in a few milliseconds without starting Python. When it is stale, parallel tool calls wait for a single shared check. A routing change, policy edit or `/etc/hosts` change discards it at once. Rerun the installer to update the wrapper.
- A request that times out is retried once with more time to connect, so a slow but working network passes. When one Claude endpoint verifies the allowed country and the other only times out, the check passes.
- The offline notification no longer says that Claude will be closed. Set `offline_notifications` to `false` in config.json to turn off the offline and "verified again" notifications; Claude is never blocked in offline mode. Pause notifications are unaffected.
- The README lists every config.json setting and when a change takes effect.

## 0.12.0

- On Linux, a country or IP mismatch, or another hard failure, now pauses Claude Desktop instead of closing it. Its network service, embedded Claude Code and helpers stop at once, while the window stays usable for scrolling and reading. A notification explains the pause. Claude resumes after the next passing check, which a routing change such as disconnecting a VPN triggers immediately. If the window opens a connection itself, it is paused too.
- Claude closes only when a pause stays unresolved for 10 minutes. It is frozen first, so nothing more is sent and no new process can start during shutdown. The journal reports whether every process exited (`verified`) and lists survivors.
- The Desktop launcher starts Claude in its own systemd user scope, so pauses and closures reach helpers that detach from the process tree, such as the crash handler. Doctor reports a Desktop started outside a scope. Reopen Claude from the Applications menu after updating.
- Disabling protection or stopping the monitor resumes a paused Claude. A monitor restarted after a crash takes over an existing pause.

## 0.11.0

- Failed provider requests log numeric DNS, connection and TLS timings, and failure messages retain errors from both endpoints.
- Running Claude now stays open while the connection is offline or too slow to check. After a timeout the monitor checks again after 1 and then 3 seconds. After three failed checks in a row, or straight away when no network route exists, it enters offline mode and shows a notification. A country or IP mismatch still closes Claude immediately, including in offline mode. New launches and Claude Code prompts and tools stay blocked until the connection is verified.
- When the network changes, for example when a VPN or proxy connects or drops, the monitor pauses Claude Desktop until the new network is verified. Claude resumes if the network passes or cannot be reached, and is closed on a mismatch. Terminal Claude Code sessions are not paused; their hooks block prompts and tools instead. On Linux, routing changes wake the monitor immediately instead of waiting for the next periodic check.
- A VPN kill switch that blocks every route counts as offline. A switch that blocks only one IP family still blocks access, because the other family cannot be confirmed.
- Desktop launch messages and hook denials say when the connection could not be checked, rather than reporting a policy failure.
- `./install.sh` in a checkout now installs that checkout. It used to download the latest release, so local changes were never installed. Use `--release` to download the release instead.
- Reinstalling replaces guard package files that were edited or copied into the installation by hand, instead of failing. It lists them and keeps their previous contents in the backup journal. A failed installation now says that nothing was changed.

## 0.10.1

- Fix flaky installer animation tests on macOS by waiting for an observed animation cycle instead of a fixed sleep. Runtime behavior is unchanged.

## 0.10.0

- Add `last-stop` to summarize the latest recorded Linux monitor closure, including its time, reason, country evidence, and process count.
- Link runtime error dialogs to `last-stop` and `logs`.
- Remove the redundant `status` command; use `doctor --json` for machine-readable diagnostics. Legacy installer `--status` now opens doctor.
- End installation with a short guide to `check`, `last-stop`, and `logs -f`.

## 0.9.0

- Add `logs` for the Linux runtime monitor journal, with live following, time and line filters, and JSON output.
- Show a grouped command guide when invoked without arguments, and use `claude-geo-guard` in help and errors.
- Fix test isolation so reliability tests do not depend on a locally installed Claude executable.

## 0.8.1

- Desktop closure notifications now request a five-second timeout and no longer remain as critical, persistent notifications.

## 0.8.0

- Installed hooks, launchers and the monitor always use the configuration and state chosen at installation, even when Claude runs them with different XDG directories. A missing installed `config.json` denies access and names the expected path. Rerun the installer to update existing launchers.
- Shortcuts that open claude.ai in a browser, and launchers whose executable is not a dedicated Claude installation, are reported as unprotected instead of being registered for termination. Reinstalling removes such a registration left by an earlier release, and until then the monitor ignores it.
- When the native Claude Code updater switches `~/.local/bin/claude` to a new version, the URL handler and the monitor accept the new version from the same installation directory. Processes from the old version stay monitored. Doctor reports a launcher that points anywhere else.
- The CLI wrapper refuses to start a session that would skip the guard's hooks: `--bare`, `--safe-mode`, `--restricted`, `CLAUDE_CODE_SIMPLE`, `CLAUDE_CODE_SAFE_MODE`, `--setting-sources` without `user`, `disableAllHooks` in project, local, managed or `--settings` files, or missing hooks. The Claude Code version check now runs before the network check.
- The monitor keeps protecting running apps with its last valid manifest when the manifest becomes unreadable, and recovers on its own once it is repaired. Desktop launches wait for the monitor to report readiness and stay blocked while it is degraded. A monitor that hit systemd's restart limit is restarted on the next Desktop launch.
- Doctor reports Claude menu entries, actions and autostart entries added after installation that launch Claude without the guard.
- A single provider timeout or dropped connection is retried once within a 20-second deadline. A confirmed country or IP mismatch is never retried.

## 0.7.4

- Run `claude-geo-guard version` to print the installed version.
- The installer names the GitHub release or branch it downloads and shows cycling dots in interactive terminals. Redirected logs get short status messages.

## 0.7.3

- `check` and `doctor` now print human-readable terminal reports. Pass `--json` for the original structured output.

- Cursor Agent can import the guard hook and submit prompts or use tools without a geo-check. Claude Code still checks its own hooks when launched from Cursor’s terminal, and Claude Desktop retains its launch and runtime checks.

## 0.7.2

- When a runtime check fails, the monitor requests the error window as it starts closing Claude Desktop. The window explains the failure while shutdown proceeds.
- On Linux, the monitor uses the graphical session's current display settings and sends a critical desktop notification. On macOS, the runtime alert requests focus and stays open until dismissed.

## 0.7.1

- On Linux, the installer marks guarded Desktop menu entries as user-managed so Claude Desktop preserves the pre-launch check when it refreshes its shortcuts. Rerun the installer to repair an affected entry.
- Desktop shows a progress window during verification. The CLI shows animated dots in the terminal and writes a single status line when stderr is redirected. If verification fails or times out, Claude stays closed.

## 0.7.0

- Guided setup asks whether to enable protection immediately, defaulting to yes on first install. Use `--disabled` for an unattended installation with protection off.
- Switch protection on or off with `claude-geo-guard enable` and `claude-geo-guard disable`. While disabled, the CLI and Desktop launchers show the enable command, hooks allow actions, and the monitor skips enforcement.
- The project is now licensed under Apache 2.0.

## 0.6.2

- macOS alerts explain why the guard closed Claude, show the available country and IP details, and suggest how to recover.
- On Macs without an IPv6 route, the guard continues checking IPv4 even when the route command reports the missing route with a successful exit status.
- The installer waits for macOS to finish unloading the monitor’s LaunchAgent before starting it again, fixing a race during reinstall.

## 0.6.1

The guard now waits up to 30 seconds for Claude Code to report its version. If the check times out, the error includes the command to run for diagnosis.

On Linux, the guard continues checking IPv4 when a VPN reports an unreachable IPv6 default and only local IPv6 routes are available.

## 0.6.0

Installation checks how a fresh interactive Zsh or Bash resolves `claude` and warns when a function, alias or different executable may bypass the guard. Guarded terminal launches report success or the reason for blocking on stderr.

CLI version errors identify the executable and distinguish an older Claude Code release from unrecognized version output.

## 0.5.0

On Linux, the idle monitor uses a lightweight executable scan and skips network checks while Claude Desktop is closed. Opening Claude through the guarded launcher starts a stopped monitor. If startup fails, Claude stays closed.

After a successful guarded launch, a popup shows the verified country and public IP. Claude opens immediately. Click OK to dismiss the popup, or let it close after five seconds. The existing `success_notifications` setting controls it.

## 0.4.0

Run `./install.sh` without flags for guided setup. Press Enter to accept the displayed default or keep your saved value on reinstall. The installer explains which destinations see your public IP and previews the changes before applying them. Use `--yes` for unattended installation.

When recovering a missing config, the monitor interval defaults to 15 seconds and the termination grace period to 5 seconds. On Linux, reinstalling reapplies protection if a desktop launcher exactly matches its saved original. Unrecognized edits are preserved and the installer reports the conflicting file.

## 0.3.0

Verify anonymous destination traces from claude.ai and api.anthropic.com. General egress verification remains enabled by default. Add --split-tunnel for routed VPNs and reject local hosts-file overrides for protected domains.

## 0.2.0

Adds a macOS Finder launcher and a user LaunchAgent for best-effort runtime checks. Installers select the latest GitHub release by default and master with `--dev`.

- Check country and public IP together through ifconfig.io/all.json; add optional exact allowed_ips matching and show returned IPs beside countries on success and failure.
- Add optional success notifications for guarded Desktop launches only; runtime recovery remains silent and never restarts Claude.

- Separate user-editable XDG config.json from internal installation state; reload country, timezone and monitor timing settings, preserve manual edits, and fail closed on invalid configuration.

- Show runtime closures in a nonblocking native error window; keep one open at a time, continue monitoring, and close the helper with the service.
- Record termination events and safe per-family provider error categories, curl exit codes and HTTP statuses in the journal.

- Refine Desktop denial dialogs with native typography, emphasized country facts, specific recovery guidance, a Close action and optional technical details. Keep unknown locations distinct from country mismatches.

- Show Desktop launch failures in a Zenity/KDialog error window, including allowed and detected countries; retain fail-closed behavior if a dialog is unavailable.

- Add optional `install --timezone ZONE` and `set-timezone ZONE` for new guarded Claude processes; `inherit` clears the override without changing the system timezone.

- Rename the project, command, package, user service and installation paths to `claude-geo-guard`.

- Add `install --country CODE` (default GB on first install) and `set-country CODE` for later changes.
- Share the saved country across launchers, hooks and monitor checks; retain it on reinstall.
- Report the selected country and deny invalid policies or changes during verification.

## 0.1.0 — 2026-11-14

- Initial Linux implementation targeting Ubuntu 22.04+ and Debian 12+.
- Independent IPv4/IPv6 country verification, fail-closed launchers and Code hooks.
- Metadata-preserving desktop overrides and pidfd-based runtime process monitoring.
- User-local journaled installation, repeat installation and conflict-aware removal.
- Headless unit/integration coverage, CI, packaging and manual desktop acceptance procedure.
- Best-effort enforcement only; kernel network isolation and real GNOME/KDE/Claude acceptance remain outside automated validation.
