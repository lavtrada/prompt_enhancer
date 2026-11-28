# prompt-enhancer

A Claude Code plugin that rewrites every prompt you submit into a clear, specific, well-structured prompt, then has Claude act on the improved version.

## How it works

1. A `UserPromptSubmit` hook (`hooks/enhance.py`) runs each time you press Enter.
2. It sends your raw prompt to Claude Haiku: `claude -p --model haiku`, with no tools, no MCP servers and no saved session.
3. The rewritten prompt goes into Claude's context as `additionalContext`:
   `ENHANCED PROMPT (follow this as the user's actual request; the raw text above is the original): ...`
4. A `systemMessage` shows you the rewritten prompt in the transcript.

> Claude Code hooks **cannot replace** the prompt text. They can only add context next to it, so Claude sees both your original prompt and the enhanced one, and is told to follow the enhanced one.

The rewrite usually takes 2–5 seconds.

## Install

From GitHub:

```
/plugin marketplace add <github-user>/prompt-enhancer
/plugin install prompt-enhancer@prompt-enhancer
```

From a local clone:

```
/plugin marketplace add /path/to/prompt-enhancer
/plugin install prompt-enhancer@prompt-enhancer
```

Requirements: `python3` and the `claude` CLI on your `PATH`, logged in.

## Bypass enhancement

| Prompt | Behavior |
|---|---|
| Starts with `/` | Slash command, passed through unchanged |
| Starts with `!` | Passed through unchanged (in Claude Code, `!` also runs bash mode) |
| Starts with `raw:` | Not rewritten; Claude is told to ignore the `raw:` prefix |
| Shorter than 15 characters (`yes`, `ok`, `continue`) | Passed through unchanged |

## Toggle

- `/enhancer-off` (or `/prompt-enhancer:enhancer-off`) creates `~/.claude/prompt-enhancer/disabled`.
- `/enhancer-on` (or `/prompt-enhancer:enhancer-on`) removes that file.

## Safety

- **Recursion guard:** the inner `claude -p` call runs with `PROMPT_ENHANCER_ACTIVE=1`, and the hook exits at once when that variable is set.
- **Fails open:** if the rewrite times out (20 s), errors or returns nothing, the hook exits 0 with no output, so your original prompt goes through unchanged. Your prompt is never blocked.

## Configuration (environment variables)

| Variable | Default |
|---|---|
| `PROMPT_ENHANCER_MODEL` | `haiku` |
| `PROMPT_ENHANCER_TIMEOUT` | `20` (seconds) |
| `PROMPT_ENHANCER_STATE_DIR` | `~/.claude/prompt-enhancer` |

## Test the hook directly

```
echo '{"prompt":"make login page"}' | ./hooks/enhance.py
echo '{"prompt":"make login page"}' | PROMPT_ENHANCER_ACTIVE=1 ./hooks/enhance.py   # guard: no output
```
