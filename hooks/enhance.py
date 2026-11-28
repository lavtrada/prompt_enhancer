#!/usr/bin/env python3
"""prompt-enhancer: UserPromptSubmit hook.

Reads the hook JSON from stdin, rewrites the user's prompt with a fast model
(`claude -p --model haiku`) and returns it as additionalContext so Claude acts
on the improved version. Claude Code's UserPromptSubmit hook cannot replace the
prompt text itself, so injecting context is the supported mechanism.

Personalization: every prompt is appended to a local history file. Every
LEARN_EVERY prompts, a detached background process (`enhance.py --learn`)
asks the model to update a user profile (profile.md) from the recent history.
That profile is fed into every rewrite, so the enhancer adapts over time.

Fail-open by design: on ANY error, timeout or skip condition the script exits 0
with no output, so the original prompt goes through unchanged.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

IS_WINDOWS = os.name == "nt"
# Windows: no console window for child processes; detach the learner.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED = (getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))

GUARD_VAR = "PROMPT_ENHANCER_ACTIVE"
MIN_LENGTH = 15
TIMEOUT_SECONDS = float(os.environ.get("PROMPT_ENHANCER_TIMEOUT", "20"))
MODEL = os.environ.get("PROMPT_ENHANCER_MODEL", "haiku")
LEARN_EVERY = int(os.environ.get("PROMPT_ENHANCER_LEARN_EVERY", "10"))
LEARN_ENABLED = os.environ.get("PROMPT_ENHANCER_LEARN", "1") != "0"
HISTORY_KEEP = 300      # prompts kept on disk
HISTORY_FOR_LEARN = 80  # most recent prompts the learner reads
LEARN_TIMEOUT = 90
LOCK_STALE_SECONDS = 300

STATE_DIR = os.path.expanduser(
    os.environ.get("PROMPT_ENHANCER_STATE_DIR", "~/.claude/prompt-enhancer")
)
DISABLED_FLAG = os.path.join(STATE_DIR, "disabled")
HISTORY_FILE = os.path.join(STATE_DIR, "history.jsonl")
PROFILE_FILE = os.path.join(STATE_DIR, "profile.md")
COUNTER_FILE = os.path.join(STATE_DIR, "since_learn")
LOCK_FILE = os.path.join(STATE_DIR, "learn.lock")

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

PROFILE_INSTRUCTIONS = (
    "\n\nYou also have a profile of this user, learned from their past prompts. "
    "Use it to make the rewrite match how they work and what they usually "
    "expect (preferred stack, level of detail, output style, recurring "
    "constraints). Apply a preference only when it is relevant to this prompt. "
    "Never let the profile override what this prompt actually asks for.\n\n"
    "<user_profile>\n{profile}\n</user_profile>"
)

LEARN_SYSTEM_PROMPT = (
    "You maintain a concise profile of a software developer, built from the "
    "prompts they send to an AI coding assistant. The profile helps another "
    "model rewrite their future prompts to match what they expect. Update the "
    "existing profile using the recent prompts. Pay special attention to "
    "corrections and follow-ups (e.g. 'no, use X', 'shorter', 'don't do Y'), "
    "since they reveal expectations that were not met. Record only patterns "
    "supported by the prompts; drop items the new evidence contradicts; do not "
    "speculate about personal traits. Never record secrets, keys, passwords or "
    "personal data. Output only the profile as Markdown, at most 25 bullet "
    "points, under these headings: ## Goals & projects, ## Tech stack & tools, "
    "## Expectations & preferences, ## Communication style, ## Common "
    "corrections."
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


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def run_model(system_prompt, user_message, timeout, cwd=None):
    """Call `claude -p` with the recursion guard set. Returns text or None."""
    claude_bin = shutil.which("claude")
    if not claude_bin:
        return None
    env = dict(os.environ)
    env[GUARD_VAR] = "1"
    sp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".md", delete=False
        ) as f:
            f.write(system_prompt)
            sp_path = f.name
        result = subprocess.run(
            [
                claude_bin, "-p",
                "--model", MODEL,
                "--system-prompt-file", sp_path,
                "--tools", "",
                "--strict-mcp-config",
                "--no-session-persistence",
                "--output-format", "text",
            ],
            input=user_message,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            cwd=cwd if cwd and os.path.isdir(cwd) else None,
            creationflags=NO_WINDOW,
        )
    except Exception:
        return None
    finally:
        if sp_path:
            try:
                os.remove(sp_path)
            except OSError:
                pass
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


# ---------------------------------------------------------------- learning

def record_prompt(prompt, cwd):
    """Append to history; return True when it's time to re-learn the profile."""
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        entry = {
            "ts": int(time.time()),
            "project": os.path.basename(cwd.rstrip("/")) if cwd else "",
            "prompt": prompt[:2000],
        }
        with open(HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        try:
            count = int(read_text(COUNTER_FILE) or "0") + 1
        except ValueError:
            count = 1
        if count >= LEARN_EVERY:
            write_atomic(COUNTER_FILE, "0")
            return True
        write_atomic(COUNTER_FILE, str(count))
    except Exception:
        pass
    return False


def spawn_learner():
    """Start `enhance.py --learn` fully detached so the hook returns at once."""
    try:
        env = dict(os.environ)
        env[GUARD_VAR] = "1"
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--learn"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=not IS_WINDOWS,
            creationflags=(DETACHED | NO_WINDOW) if IS_WINDOWS else 0,
            env=env,
        )
    except Exception:
        pass


def acquire_lock():
    try:
        if time.time() - os.path.getmtime(LOCK_FILE) > LOCK_STALE_SECONDS:
            os.remove(LOCK_FILE)
    except OSError:
        pass
    try:
        os.close(os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except OSError:
        return False


def learn():
    """Update profile.md from recent history. Runs in the background."""
    if not acquire_lock():
        return
    try:
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                lines = f.readlines()
        except OSError:
            return
        if len(lines) > HISTORY_KEEP:
            lines = lines[-HISTORY_KEEP:]
            write_atomic(HISTORY_FILE, "".join(lines))

        recent = []
        for line in lines[-HISTORY_FOR_LEARN:]:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            tag = f"[{e.get('project')}] " if e.get("project") else ""
            recent.append(f"- {tag}{e.get('prompt', '')}")
        if not recent:
            return

        current = read_text(PROFILE_FILE) or "(no profile yet)"
        message = (
            "<current_profile>\n" + current + "\n</current_profile>\n\n"
            "<recent_prompts oldest_first=\"true\">\n" + "\n".join(recent)
            + "\n</recent_prompts>\n\nOutput the updated profile."
        )
        profile = run_model(LEARN_SYSTEM_PROMPT, message, LEARN_TIMEOUT)
        if profile:
            write_atomic(PROFILE_FILE, profile + "\n")
    finally:
        try:
            os.remove(LOCK_FILE)
        except OSError:
            pass


# ---------------------------------------------------------------- commands
# Used by the /enhancer-* slash commands, so they need no Unix tools.

def cli(cmd):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    os.makedirs(STATE_DIR, exist_ok=True)
    if cmd == "--on":
        if os.path.exists(DISABLED_FLAG):
            os.remove(DISABLED_FLAG)
        print("prompt-enhancer: ON")
    elif cmd == "--off":
        open(DISABLED_FLAG, "w").close()
        print("prompt-enhancer: OFF")
    elif cmd == "--forget":
        for path in (HISTORY_FILE, PROFILE_FILE, COUNTER_FILE):
            if os.path.exists(path):
                os.remove(path)
        print("prompt-enhancer: learned profile and prompt history erased")
    elif cmd == "--profile":
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                count = sum(1 for _ in f)
        except OSError:
            count = 0
        state = "OFF" if os.path.exists(DISABLED_FLAG) else "ON"
        print(f"Status: {state}")
        print(f"Profile file: {PROFILE_FILE}")
        print(f"Prompts recorded: {count}\n")
        print(read_text(PROFILE_FILE) or
              f"(no profile yet - it is built automatically every "
              f"{LEARN_EVERY} prompts)")
    else:
        print("usage: enhance.py [--on|--off|--profile|--forget|--learn]")


# ---------------------------------------------------------------- hook

def main():
    # Recursion guard: our own `claude -p` call would fire this hook again.
    if os.environ.get(GUARD_VAR):
        pass_through()

    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        pass_through()

    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str):
        pass_through()

    stripped = prompt.strip()
    cwd = data.get("cwd") or ""

    # Toggle (set by /enhancer-off): no rewriting, no recording.
    if os.path.exists(DISABLED_FLAG):
        pass_through()

    # Slash commands and the "!" bypass: not recorded, not rewritten.
    if stripped.startswith("/") or stripped.startswith("!"):
        pass_through()

    # Everything else (including short replies like "no, use tailwind")
    # teaches the profile.
    if LEARN_ENABLED and stripped:
        if record_prompt(stripped, cwd):
            spawn_learner()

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

    system_prompt = SYSTEM_PROMPT
    profile = read_text(PROFILE_FILE) if LEARN_ENABLED else ""
    if profile:
        system_prompt += PROFILE_INSTRUCTIONS.format(profile=profile)

    user_message = (
        "Rewrite the prompt inside <prompt> tags. Output only the rewritten "
        "prompt.\n\n<prompt>\n" + prompt + "\n</prompt>"
    )
    enhanced = run_model(system_prompt, user_message, TIMEOUT_SECONDS, cwd)
    if enhanced:
        # The model sometimes echoes the <prompt> wrapper back; strip it.
        if enhanced.startswith("<prompt>"):
            enhanced = enhanced[len("<prompt>"):]
        if enhanced.endswith("</prompt>"):
            enhanced = enhanced[: -len("</prompt>")]
        enhanced = enhanced.strip()
    if not enhanced:
        pass_through()

    label = "personalized" if profile else "rewrote"
    emit({
        "systemMessage": f"✨ prompt-enhancer {label} your prompt:\n" + enhanced,
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": CONTEXT_HEADER + enhanced,
        },
    })


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--learn":
            learn()
            sys.exit(0)
        if len(sys.argv) > 1:
            cli(sys.argv[1])
            sys.exit(0)
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # never block the prompt
