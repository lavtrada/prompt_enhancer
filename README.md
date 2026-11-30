<p align="center">
  <img src="assets/icon.png" alt="prompt-enhancer icon" width="120">
</p>

<h1 align="center">prompt-enhancer</h1>

<p align="center">
  <a href="https://github.com/lavtrada/prompt_enhancer/actions/workflows/test.yml"><img src="https://github.com/lavtrada/prompt_enhancer/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-blue" alt="platforms">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license"></a>
</p>

A Claude Code plugin that rewrites every prompt you send into a clear, detailed, well-structured one before Claude acts on it. It uses a UserPromptSubmit hook and Claude Haiku, and learns your stack, style and preferences over time to personalize each rewrite. Never blocks a prompt, with raw: bypass, on/off toggle and local-only history.

<p align="center">
  <img src="assets/demo.gif" alt="prompt-enhancer rewriting 'make login page for the app' into a detailed prompt" width="720">
</p>

## Two ways to use it

- **Automatic (default):** every prompt you send is enhanced before Claude sees it.
- **On demand:** run `/enhancer-off` once, then type `/prompt-enhancer <your prompt>` only when you want a rewrite. See [Commands](#commands).

## How it works

1. You type a prompt and press Enter.
2. A `UserPromptSubmit` hook sends it to Claude Haiku, together with the last few messages of the conversation and what the plugin has learned about you.
3. Haiku returns a clearer version, or `KEEP` if your prompt is already precise.
4. The improved prompt goes into Claude's context and appears in your transcript as `✨ prompt-enhancer rewrote your prompt: …`. Claude acts on it.

> Claude Code hooks **cannot replace** the prompt text, only add context next to it. Claude sees your original prompt plus the enhanced one, and is told to follow the enhanced one.

**What makes the rewrites good**

- **It understands follow-ups.** "now do the same for the login page" is rewritten using what Claude just did.
- **It leaves clear prompts alone.** A precise prompt is sent unchanged, with no wait and no cost.
- **It doesn't invent things.** Where you didn't specify a detail, it tells Claude to follow your project's conventions instead of making up fields, formats or libraries.
- **It keeps your language.** Hindi in, Hindi out.
- **It's measured.** 17 eval cases scored **86%** (averaged over 3 runs with an LLM judge). See [Development](#development).

## It learns how you work

- Every prompt you send is saved **on your machine**, together with a short note of what Claude had just replied (captured by a `Stop` hook). Corrections like "no, use TypeScript" or "shorter please" teach it the most.
- Every 10 prompts, a background job asks Haiku to update:
  - a **general profile**: your stack, preferences, communication style and common corrections;
  - **notes for the current project**, so your Next.js app and your Python scripts are treated differently.
- API keys, tokens, passwords, private keys and credentials in URLs are **redacted before anything is saved**.
- `/enhancer-profile` shows what it has learned, and `/enhancer-forget` erases it. You can also edit the files in `~/.claude/prompt-enhancer/` directly.

## Install

### macOS / Linux

Requirements: Claude Code (logged in) and Python 3.8+ (already on macOS and most Linux).

```
/plugin marketplace add lavtrada/prompt_enhancer
/plugin install prompt-enhancer@prompt-enhancer
```

Or in a terminal:

```bash
claude plugin marketplace add lavtrada/prompt_enhancer
claude plugin install prompt-enhancer@prompt-enhancer
```

### Windows

Requirements:

1. **Git for Windows**: https://git-scm.com/downloads/win. Claude Code runs plugin hooks with the Git Bash it provides.
2. **Python 3.8+**: https://www.python.org/downloads/. In the installer, tick **"Add python.exe to PATH"**.
3. **Claude Code**, installed and logged in.

Check them in PowerShell or Command Prompt, then install:

```powershell
git --version
python --version
claude --version

claude plugin marketplace add lavtrada/prompt_enhancer
claude plugin install prompt-enhancer@prompt-enhancer
```

The plugin finds Python as `python3`, `python` or `py -3`, and skips the fake Microsoft Store alias. If Claude Code can't find Git Bash, add this to `%USERPROFILE%\.claude\settings.json`:

```json
{ "env": { "CLAUDE_CODE_GIT_BASH_PATH": "C:\\Program Files\\Git\\bin\\bash.exe" } }
```

### Check that it works

Open a **new** Claude Code session and type something vague, such as `make a login page for my app`. Within a few seconds you should see `✨ prompt-enhancer rewrote your prompt: …`.

## Commands

| Command | What it does |
|---|---|
| `/enhancer-off` | Stop enhancing prompts automatically (manual mode) |
| `/enhancer-on` | Turn automatic enhancement back on |
| `/prompt-enhancer <prompt>` | Enhance one prompt on demand, show it, then do it |
| `/enhancer-profile` | Show what it has learned about you and this project |
| `/enhancer-forget` | Erase the learned profile, project notes and prompt history |

Each command can also be typed with the plugin prefix, e.g. `/prompt-enhancer:enhancer-off`.

**On-demand only (manual mode):** run `/enhancer-off` once. From then on nothing is rewritten automatically, and you type `/prompt-enhancer <your prompt>` whenever you want a rewrite. For example:

```
/prompt-enhancer make login page for the app
```

Claude shows the enhanced prompt (using your learned profile and the conversation so far), then does it. Run `/enhancer-on` to go back to automatic mode.

## When prompts are not rewritten

| Prompt | Behaviour |
|---|---|
| Starts with `/` | Slash command, passed through |
| Starts with `!` | Passed through (in Claude Code, `!` also runs bash mode) |
| Starts with `raw:` | Not rewritten; Claude is told to ignore the `raw:` prefix |
| Acknowledgements: `yes`, `ok`, `go ahead`, `lgtm`, `continue`, … | Passed through |
| Shorter than 8 characters | Passed through |
| Already clear and specific | Haiku answers `KEEP`, so it's sent as written |
| Rewrite fails or takes longer than 20 s | Your original prompt is sent. A prompt is **never blocked**. |

## Settings

Change settings with `/plugin configure prompt-enhancer@prompt-enhancer`, or override any of them with an environment variable:

| Setting | Environment variable | Default | Meaning |
|---|---|---|---|
| Enhance automatically | `PROMPT_ENHANCER_AUTO_ENHANCE` | `true` | `false` = manual mode (`/prompt-enhancer` only) |
| Rewrite model | `PROMPT_ENHANCER_MODEL` | `haiku` | Model for rewrites and profile updates |
| Minimum length | `PROMPT_ENHANCER_MIN_LENGTH` | `8` | Shorter prompts are sent unchanged |
| Learn my preferences | `PROMPT_ENHANCER_LEARN` | `true` | `false` = no history, no profile |
| Conversation messages | `PROMPT_ENHANCER_CONTEXT_MESSAGES` | `4` | Recent messages the rewriter sees (`0` = off) |
| Timeout | `PROMPT_ENHANCER_TIMEOUT` | `20` | Seconds before giving up on a rewrite |
| – | `PROMPT_ENHANCER_LEARN_EVERY` | `10` | Prompts between profile updates |
| – | `PROMPT_ENHANCER_STATE_DIR` | `~/.claude/prompt-enhancer` | Where history and profiles are stored |
| – | `PROMPT_ENHANCER_DEBUG_LOG` | (off) | File that records why a prompt wasn't rewritten |

## Privacy and cost

- History and profiles stay in `~/.claude/prompt-enhancer/` on your machine. Secrets are redacted before saving.
- Rewrites and profile updates use **your own** `claude` login and are billed to your account. Each rewrite is one small Haiku call (about 2–5 s). Clear prompts and short replies are skipped.
- Nothing is sent anywhere else, and there is no telemetry.

## Troubleshooting

- **No "✨ rewrote" line?** Run `/hooks` in a new session and check that `UserPromptSubmit` lists prompt-enhancer. Remember that clear prompts are deliberately left unchanged.
- **Want to see why?** Set `PROMPT_ENHANCER_DEBUG_LOG=~/prompt-enhancer-debug.log` and try again.
- **Windows:** make sure `python --version` works and Git for Windows is installed.

## Update / uninstall

```
/plugin marketplace update prompt-enhancer
/plugin uninstall prompt-enhancer@prompt-enhancer
```

To also delete what it learned, remove `~/.claude/prompt-enhancer` (on Windows: `%USERPROFILE%\.claude\prompt-enhancer`).

## Development

```bash
# Unit + end-to-end tests (fake claude CLI: free, no login). Also run by GitHub Actions
# on macOS, Linux and Windows.
python3 -m unittest discover -s tests -v

# Rewrite-quality evals against the real model (uses your claude login, costs a few cents)
python3 evals/run_evals.py --runs 3
python3 evals/run_evals.py --case 'vague-*' -v     # show each rewrite and verdict

# Try the hook by hand
echo '{"prompt":"make login page for my app"}' | sh hooks/run.sh
sh hooks/run.sh --profile
```

Eval cases live in `evals/<case>/prompt.md` + `graders/*.md`, the same layout `claude plugin eval` uses. `claude plugin eval` itself can't score this plugin: its sandbox gives hooks no login, so the hook's own Haiku call can't run there. That's why `evals/run_evals.py` exists.

See [CHANGELOG.md](CHANGELOG.md) for release notes.

## License

[MIT](LICENSE)
