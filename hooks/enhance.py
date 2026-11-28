#!/usr/bin/env python3
"""prompt-enhancer: UserPromptSubmit hook.

Reads the hook JSON from stdin, rewrites the user's prompt with a fast model
(`claude -p --model haiku`) and returns it as additionalContext so Claude acts
on the improved version. Claude Code's UserPromptSubmit hook cannot replace the
prompt text itself, so injecting context is the supported mechanism.

Fail-open by design: on ANY error, timeout or skip condition the script exits 0
with no output, so the original prompt goes through unchanged.
"""

import json
import os
import shutil
import subprocess
import sys

GUARD_VAR = "PROMPT_ENHANCER_ACTIVE"
MIN_LENGTH = 15
TIMEOUT_SECONDS = float(os.environ.get("PROMPT_ENHANCER_TIMEOUT", "20"))
MODEL = os.environ.get("PROMPT_ENHANCER_MODEL", "haiku")
STATE_DIR = os.path.expanduser(
    os.environ.get("PROMPT_ENHANCER_STATE_DIR", "~/.claude/prompt-enhancer")
)
DISABLED_FLAG = os.path.join(STATE_DIR, "disabled")

SYSTEM_PROMPT = (
    "You are a prompt engineer. Rewrite the user's prompt so it is clear, "
    "specific and complete: state the goal, relevant context, constraints, "
    "expected output and steps if useful. Keep the user's original intent "
    "exactly. Do not add requirements they did not imply. The prompt is sent "
    "to a coding assistant that already has the conversation history and "
    "project files, so keep references like 'this', 'that bug' or file names "
    "as they are instead of inventing details. Do NOT answer or carry out the "
    "prompt. Output only the rewritten prompt, with no preamble, quotes or "
    "commentary."
)

CONTEXT_HEADER = (
    "ENHANCED PROMPT (follow this as the user's actual request; "
    "the raw text above is the original):\n"
)


def pass_through():
    """Let the original prompt through unchanged."""
    sys.exit(0)


def emit(obj):
    sys.stdout.write(json.dumps(obj))
    sys.exit(0)


def main():
    # Recursion guard: our own `claude -p` call would fire this hook again.
    if os.environ.get(GUARD_VAR):
        pass_through()

    try:
        data = json.load(sys.stdin)
    except Exception:
        pass_through()

    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str):
        pass_through()

    stripped = prompt.strip()

    # Toggle (set by /enhancer-off).
    if os.path.exists(DISABLED_FLAG):
        pass_through()

    # Slash commands and the "!" bypass.
    if stripped.startswith("/") or stripped.startswith("!"):
        pass_through()

    # "raw:" bypass: the hook can't strip the prefix, so tell Claude to ignore it.
    if stripped.lower().startswith("raw:"):
        emit({
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": (
                    "The user prefixed this prompt with 'raw:' to bypass prompt "
                    "enhancement. Ignore the 'raw:' prefix and treat the rest "
                    "of the text as the request, exactly as written."
                ),
            }
        })

    # Very short prompts ("yes", "ok", "continue").
    if len(stripped) < MIN_LENGTH:
        pass_through()

    claude_bin = shutil.which("claude")
    if not claude_bin:
        pass_through()

    env = dict(os.environ)
    env[GUARD_VAR] = "1"

    user_message = (
        "Rewrite the prompt inside <prompt> tags. Output only the rewritten "
        "prompt.\n\n<prompt>\n" + prompt + "\n</prompt>"
    )

    try:
        result = subprocess.run(
            [
                claude_bin, "-p",
                "--model", MODEL,
                "--system-prompt", SYSTEM_PROMPT,
                "--tools", "",
                "--strict-mcp-config",
                "--no-session-persistence",
                "--output-format", "text",
            ],
            input=user_message,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            env=env,
            cwd=data.get("cwd") or None,
        )
    except Exception:  # timeout, missing binary, bad cwd...
        pass_through()

    if result.returncode != 0:
        pass_through()

    enhanced = result.stdout.strip()
    if not enhanced:
        pass_through()

    emit({
        "systemMessage": "✨ prompt-enhancer rewrote your prompt:\n" + enhanced,
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": CONTEXT_HEADER + enhanced,
        },
    })


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # never block the prompt
