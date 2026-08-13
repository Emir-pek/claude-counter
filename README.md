# Claude Counter

A small always-on-top desktop widget for Windows that shows how much of your
Claude subscription you have used: the 5-hour window and the weekly window,
each with a colored bar, a live countdown, and the local clock time when it
resets.

*Türkçe: [README.tr.md](README.tr.md)*

> ## ⚠️ This branch is a work in progress
>
> You are on the **`qt`** branch: a rewrite of the widget's interface in
> **PySide6 (Qt)**. It runs, but it is not finished and it is not the stable
> release. For the stable version, switch to
> [`main`](https://github.com/Emir-pek/claude-counter/tree/main).
>
> **Right now the widget can only sign in through Claude Code.** It reads the
> session file that Claude Code writes, and Claude Code is also the thing that
> keeps that session fresh. In practice this means: if you have not used Claude
> Code for several hours, the session goes stale and the widget stops updating
> until you open Claude Code again.
>
> **This is a limitation of how it signs in, not of what it measures.** The
> 5-hour and weekly limits belong to your subscription, so the numbers already
> cover everything — Claude Code, claude.ai in the browser, the desktop app,
> Cowork, and the IDE extensions.
>
> **Planned:** signing in without depending on Claude Code, so the widget keeps
> working for people who use the desktop app or the web only. Work on this has
> started (see [`auth.py`](auth.py)) but is **paused and unverified** — see
> [Experimental: standalone authentication](#experimental-standalone-authentication).

![Claude Counter](docs/screenshot.png)

> **Note:** the row labels read `5h` (5-hour) and `7d` (weekly). A status
> line only appears — and only while the card is expanded — when there's
> something to report: a network error or a rate-limit backoff. Otherwise
> it stays hidden.

## Requirements

- Windows
- [Python 3.10+](https://www.python.org/downloads/) (tested on 3.11.9) — during
  setup, tick **"Add python.exe to PATH"**
- [Claude Code](https://claude.com/claude-code) installed and logged in — the
  widget reads its session

> **What it needs is not the same as what it shows.**
>
> It *signs in* through Claude Code's session file, so Claude Code has to be
> installed and logged in. If you only ever use Claude on the web, there is no
> session file to read and the widget has nothing to start from.
>
> What it *reports* is your whole account. The 5-hour and weekly limits belong
> to your subscription, not to any single app, so everything you do counts
> toward the same bars: Claude Code in the terminal, the VS Code and JetBrains
> extensions, claude.ai in the browser, the desktop app, and Cowork. Usage from
> any of them moves the percentages — including while Claude Code itself is
> closed.

## Two versions live in this branch

| | Stable (Tk) | New (Qt) |
| --- | --- | --- |
| Launcher | `baslat.bat` | `qt_baslat.bat` |
| Entry point | `main.py` | `qt_main.py` |
| Toolkit | CustomTkinter | PySide6 |
| Status | Works, unchanged | **In development** |

The Tk version is untouched, so you can run either one and compare. The Qt
rewrite exists because the hover animation stuttered badly in Tk: every frame
resized a real Win32 window, which meant a full layout pass and a
`SetWindowRgn` call per frame (~15 ms of fixed cost each). The Qt version keeps
the window at a fixed size and animates only what it paints, so a frame costs
one `QPainter` redraw.

## Install and run

**Qt version (in development):** double-click **`qt_baslat.bat`**. The first
run creates a local `.venv-qt` and downloads PySide6, which is a large package
— expect a few minutes. Later runs open instantly.

**Stable Tk version:**

1. Download the code: **Code → Download ZIP**, then extract it (or
   `git clone` the repository).
2. Double-click **`baslat.bat`** (Turkish for "start").
3. The first run creates a local `.venv` and installs customtkinter. It takes a
   few seconds and happens only once — later runs open instantly.

Instead of a regular window, the widget is a small borderless card docked to
a corner of the screen (bottom-right by default, sitting just clear of the
taskbar). Idle, it shrinks to a small translucent pill showing only the two
bars and their percentages, so it stays out of the way. Hover over it and it
expands to show the labels, the refresh and close buttons, and a per-window
countdown to the next reset; move the mouse off and it shrinks back down.

The widget refreshes every 5 minutes; the **↻** button (visible while
expanded) refreshes it manually. The countdowns tick every second on their
own, so only the percentages wait for the next poll.

The card has no titlebar, no taskbar entry, and no Alt-F4 — clicking **✕**
does **not** quit the app, it only hides the card into a small reopen tab
that stays in the same corner. Left-click that tab to bring the card back.
**To actually quit**, right-click the reopen tab and choose **Çıkış** ("exit")
from the menu that appears.

To start it automatically with Windows, press `Win+R`, run `shell:startup`, and
put a shortcut to `baslat.bat` in the folder that opens.

## What it does with your data

This program reads your Claude session token, so you should know exactly what
it does before you run it:

- It reads the token from `claudeAiOauth.accessToken` in
  `~/.claude/.credentials.json` **fresh on every request**. It never copies,
  stores, or logs it.
- The only network call it makes is
  `GET https://api.anthropic.com/api/oauth/usage`. It connects to no other
  server and sends no telemetry. See [`usage_client.py`](usage_client.py) — it
  is under 100 lines.
- **That endpoint is undocumented.** It is a private endpoint that Claude Code
  uses for itself. Anthropic may change or remove it without notice, and the
  widget would then stop showing data.
- **It is not the paid API.** The request runs no model and consumes no tokens,
  so it costs nothing and does not appear on any bill. It does not consume your
  5-hour or weekly limit either — it only reports it.
- It polls once every 5 minutes — 12 requests an hour. If the endpoint still
  answers with HTTP 429 (too many requests), the widget backs off exponentially
  up to 30 minutes, honours a `Retry-After` header when the server sends one,
  and returns to its normal interval on the next success. The rows keep showing
  the last good data meanwhile, and the status line turns amber rather than red
  because the condition clears itself.

## Experimental: standalone authentication

`auth.py` and `usage_cache.py` are an unfinished attempt to remove the Claude
Code dependency described at the top of this file. **Do not rely on them yet.**

The idea: `~/.claude/.credentials.json` holds a refresh token as well as an
access token, so the widget could renew its own session instead of waiting for
Claude Code to do it. `auth.py` implements that — it refreshes only when the
token is actually about to expire, re-reads the file first in case Claude Code
got there first, holds a lock, writes back atomically, remembers which endpoint
worked, and backs off after failures.

**What is unverified:** the OAuth token endpoint answers every refresh attempt
from this client with HTTP 429, and it keeps doing so after hours of waiting
while the usage endpoint on the same machine works fine. So the refresh path
has never once succeeded end to end. It may be endpoint-level bot protection
rather than an actual rate limit; that is untested.

**What was ruled out:** a long-lived token from `claude setup-token` returns
HTTP 403 on the usage endpoint. Anthropic's documentation says such a token
"can only make model requests", and reading usage is not a model request.

Two safety notes, since this code touches your Claude Code session:

- Refresh tokens rotate on use, so a successful refresh **must** be written
  back or Claude Code's own session breaks. `auth.py` does write back.
- If Claude Code is running at the same time, both processes can try to refresh
  at once. This is narrowed but not eliminated; worst case you sign in again.

`tools/auth_probe.py` reports on all of this without touching anything
(`--offline` makes no network requests at all).

## Development

```
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest
```

Run from source without the launcher: `pythonw main.py` (Tk) or
`pythonw qt_main.py` (Qt, needs `pip install -r requirements-qt.txt`).

Qt-specific files: `qt_main.py` wires the poller and the fetch thread to the
card, `qt_app.py` is the whole interface — one translucent fixed-size window
painted entirely with `QPainter`, no child widgets — and `qt_geometry.py` holds
its pure layout math (window rect, the card's rect inside it, the easing and
pulse curves), testable without opening a window. Set
`CLAUDE_COUNTER_DEBUG=1` to have each animation print how many frames it
produced and how many of them actually reached the screen.

Layout: `main.py` wires everything together, `scheduling.py` decides when the
next poll happens (interval, backoff, one-request-at-a-time), `app.py` is the
CustomTkinter card (window construction, corner docking, hover expand/collapse,
status dot/ring), `usage_client.py` the fetch and parse layer, `formatting.py`
the countdown and color rules, `win_theme.py` the Windows-specific helpers
(rounded window regions, work-area rect, DWM titlebar tinting — unused now
that the card has no native titlebar, kept because it's still generically
useful and covered by its own tests), `card_geometry.py` the pure corner/tween
math behind the docking and hover animations. `crab_overlay.py` is a
decorative pixel-art crab mascot that shipped in an earlier version of the
widget; it still works and is still tested, but `main.py` no longer installs
it, so it is not part of the running app today.

The window icon is generated, not hand-drawn: `python -m tools.gen_icon`
rewrites `assets/claude_counter.ico` using nothing but the standard library.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "Python was not found" | Install Python 3.10+ and tick "Add python.exe to PATH" |
| Widget says `Claude oturumu bulunamadı` | Log in with Claude Code first |
| Widget says `Oturum doldu` | Your session expired — log in with Claude Code again |
| Widget says `Bağlantı yok` | No internet connection |
| Something broke after an update | Delete the `.venv` folder, then double-click `baslat.bat` again |

## License

MIT — see [LICENSE](LICENSE).
