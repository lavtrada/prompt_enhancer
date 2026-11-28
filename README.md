# prompt-enhancer

A Claude Code plugin that rewrites every prompt you send into a clear, detailed, well-structured one before Claude acts on it. It uses a UserPromptSubmit hook and Claude Haiku, and learns your stack, style and preferences over time to personalize each rewrite. Never blocks a prompt, with raw: bypass, on/off toggle and local-only history.

## How it works

1. A `UserPromptSubmit` hook (`hooks/enhance.py`) runs each time you press Enter.
2. It sends your raw prompt to Claude Haiku: `claude -p --model haiku`, with no tools, no MCP servers and no saved session.
3. The rewritten prompt goes into Claude's context as `additionalContext`:
   `ENHANCED PROMPT (follow this as the user's actual request; the raw text above is the original): ...`
4. A `systemMessage` shows you the rewritten prompt in the transcript.

> Claude Code hooks **cannot replace** the prompt text. They can only add context next to it, so Claude sees both your original prompt and the enhanced one, and is told to follow the enhanced one.

The rewrite usually takes 2–5 seconds.

## It learns how you work

prompt-enhancer builds a profile of you over time and uses it in every rewrite:

1. Every prompt you send is saved to `~/.claude/prompt-enhancer/history.jsonl` (the last 300 are kept). Slash commands and `!` prompts are not saved, and nothing is saved while the enhancer is off. Short replies such as "no, use TypeScript" *are* saved, because corrections show what you expect.
2. Every 10 prompts, a detached background job asks Haiku to update `~/.claude/prompt-enhancer/profile.md` from your recent prompts. The profile covers your goals and projects, tech stack, preferences, communication style and common corrections. The job doesn't slow your prompt down.
3. Every rewrite is given that profile, so "make login page" becomes, for example, a TypeScript + Next.js + Tailwind + Zod login page with no code comments, if that's how you work.

| Command | What it does |
|---|---|
| `/enhancer-profile` | Show what it has learned about you |
| `/enhancer-forget` | Erase the profile and the prompt history |

You can also edit `profile.md` by hand to correct or add preferences. Set `PROMPT_ENHANCER_LEARN=0` to turn learning off completely.

**Privacy:** your history and profile stay on your machine. Building the profile sends recent prompts to Claude Haiku through your own `claude` CLI login, the same way the rewrites do.

## Install

From GitHub:

```
/plugin marketplace add lavtrada/prompt_enhancer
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
| `PROMPT_ENHANCER_LEARN` | `1` (`0` turns learning off) |
| `PROMPT_ENHANCER_LEARN_EVERY` | `10` (prompts between profile updates) |

## Test the hook directly

```
echo '{"prompt":"make login page"}' | ./hooks/enhance.py
echo '{"prompt":"make login page"}' | PROMPT_ENHANCER_ACTIVE=1 ./hooks/enhance.py   # guard: no output
```
