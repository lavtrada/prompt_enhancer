#!/usr/bin/env python3
"""prompt-enhancer for Claude Code.

Entry points (all routed through hooks/run.sh):
  (no args)          UserPromptSubmit hook: rewrite the prompt and inject it
                     as additionalContext (hooks can't replace prompt text).
  --stop             Stop hook: remember Claude's last reply, so the next
                     prompt can be learned together with what it reacted to.
  --learn KEY        Background job: update the general profile and the notes
                     for project KEY from the recent history.
  --on / --off / --profile / --forget / --profile-context
                     Used by the /enhancer-* and /prompt-enhancer slash commands.

Fail-open by design: on ANY error, timeout or skip condition the hook exits 0
with no output, so the original prompt goes through unchanged.
"""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

IS_WINDOWS = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0) | NEW_GROUP

GUARD_VAR = "PROMPT_ENHANCER_ACTIVE"


# ---------------------------------------------------------------- settings
# Priority: PROMPT_ENHANCER_<NAME> env var > EVAL_PROMPT_ENHANCER_<NAME> (plugin
# eval cases may only set EVAL_* variables) > plugin option set through
# `/plugin configure` (CLAUDE_PLUGIN_OPTION_<NAME>) > default.

def setting(name, default):
    for var in ("PROMPT_ENHANCER_" + name, "EVAL_PROMPT_ENHANCER_" + name,
                "CLAUDE_PLUGIN_OPTION_" + name):
        value = os.environ.get(var)
        if value is not None and value.strip() != "":
            return value.strip()
    return default


def setting_bool(name, default):
    value = setting(name, None)
    if value is None:
        return default
    return value.lower() not in ("0", "false", "no", "off")


def setting_num(name, default, cast=float):
    try:
        return cast(setting(name, default))
    except (TypeError, ValueError):
        return default


MODEL = setting("MODEL", "haiku")
MIN_LENGTH = setting_num("MIN_LENGTH", 8, int)
TIMEOUT_SECONDS = setting_num("TIMEOUT", 20.0)
AUTO_ENHANCE = setting_bool("AUTO_ENHANCE", True)
LEARN_ENABLED = setting_bool("LEARN", True)
LEARN_EVERY = max(1, setting_num("LEARN_EVERY", 10, int))
CONTEXT_MESSAGES = max(0, setting_num("CONTEXT_MESSAGES", 4, int))

DEBUG_LOG = setting("DEBUG_LOG", "")

HISTORY_KEEP = 300
HISTORY_FOR_PROFILE = 80
HISTORY_FOR_PROJECT = 40
LEARN_TIMEOUT = 90
LOCK_STALE_SECONDS = 300
REPLY_MAX_AGE = 2 * 24 * 3600

STATE_DIR = os.path.expanduser(setting("STATE_DIR", "~/.claude/prompt-enhancer"))
DISABLED_FLAG = os.path.join(STATE_DIR, "disabled")
HISTORY_FILE = os.path.join(STATE_DIR, "history.jsonl")
PROFILE_FILE = os.path.join(STATE_DIR, "profile.md")
PROJECTS_DIR = os.path.join(STATE_DIR, "projects")
REPLIES_DIR = os.path.join(STATE_DIR, "replies")
COUNTER_FILE = os.path.join(STATE_DIR, "since_learn")
LOCK_FILE = os.path.join(STATE_DIR, "learn.lock")
PROJECT_DELIMITER = "=== PROJECT NOTES ==="


# ---------------------------------------------------------------- prompts

REWRITE_SYSTEM_PROMPT = """\
You rewrite prompts for an AI coding assistant. You are NOT that assistant: \
you cannot see the project and must never reply to the user, ask questions, \
or say what you can or cannot see. Treat the prompt only as text to rewrite.
Make the prompt clear, specific and complete: goal, scope, relevant context, \
constraints, expected result, and steps if useful. Keep the user's intent \
exactly and add no requirements they did not imply.
Do not fill gaps with your own design or implementation choices (fields, \
validation rules, formats, naming schemes, data sources, algorithms, HTTP \
methods, libraries, measurement methods): leave the "how" to the assistant. Where a detail is unspecified, \
tell the assistant to follow the project's existing conventions or to choose \
a sensible default and say which it chose. Do not add deliverables the user \
did not ask for (summaries, reports, file lists, test results, tests, docs).
Keep the rewrite concise: usually 2 to 5 sentences.
The assistant already sees the conversation and the project files. Keep \
references such as "this", "that bug" or file names as they are, and never \
invent file names, paths, frameworks or other details.
Use <recent_conversation>, if given, only to understand what the prompt \
refers to. Do not restate the conversation.
Write in the same language as the prompt.
If a capable engineer could act on the prompt as written without guessing the \
goal, scope or expected result, output the single word KEEP and nothing else. \
Vague prompts (e.g. "make login page", "make it faster", "tests failing pls \
fix") must be rewritten. Never return the prompt unchanged.
Otherwise output only the rewritten prompt: no preamble, labels, quotes, \
tags or commentary. Never answer or carry out the prompt."""

PROFILE_INSTRUCTIONS = """

What you know about this user (learned from their past prompts). Use it so the \
rewrite matches how they work and what they usually expect. Apply an item only \
when it is relevant to this prompt, and never let it override the prompt.
<user_profile>
{profile}
</user_profile>"""

PROJECT_INSTRUCTIONS = """
Notes for the current project ({name}); these take priority over the general \
profile when they conflict:
<project_notes>
{notes}
</project_notes>"""

LEARN_SYSTEM_PROMPT = f"""\
You maintain what a model knows about a software developer, built from the \
prompts they send to an AI coding assistant. It is used to rewrite their \
future prompts so they match what the developer expects.
Each recent prompt may come with the assistant's previous reply (shortened). \
When a prompt corrects or redirects that reply ("no, use X", "shorter", \
"don't do Y", "I meant..."), that is the strongest signal: record the \
expectation behind it.
Record only patterns supported by the evidence and drop items the new \
evidence contradicts. Do not speculate about personal traits. Never record \
secrets, keys, passwords or personal data.

Output two parts:
1. The updated GENERAL profile as Markdown, at most 20 bullets, under: \
## Goals & projects, ## Tech stack & tools, ## Expectations & preferences, \
## Communication style, ## Common corrections. Keep it about the person in \
general, not one project.
2. A line containing exactly: {PROJECT_DELIMITER}
   Then at most 10 bullets of notes specific to the CURRENT project (its \
stack, conventions, expectations). Write "- (nothing specific yet)" if there \
is nothing project-specific.
Output nothing else."""

# Replies that are never worth rewriting, whatever their length.
ACK_REPLY = re.compile(
    r"^(?:y|yes|yep|yeah|yup|no|nope|ok|okay|k|sure|fine|thanks|thank you|thx|ty|"
    r"continue|go on|go ahead|proceed|next|done|lgtm|looks good|sounds good|"
    r"perfect|great|nice|cool|agreed|correct|right|exactly|"
    r"(?:yes|ok|okay|sure)?,? ?(?:do it|go for it|please do|continue|go ahead|proceed)|"
    r"try again|retry|keep going|carry on|stop|wait|undo|revert it)"
    r"(?: please| pls| thanks)?[.!?\s]*$",
    re.I,
)

CONTEXT_HEADER = (
    "ENHANCED PROMPT (follow this as the user's actual request; "
    "the raw text above is the original):\n"
)


# ---------------------------------------------------------------- helpers

def debug(message):
    """Append a line to PROMPT_ENHANCER_DEBUG_LOG, if set (for troubleshooting)."""
    if not DEBUG_LOG:
        return
    path = os.path.expanduser(DEBUG_LOG)
    if not os.path.isabs(path):  # relative: inside the plugin's data folder
        path = os.path.join(os.environ.get("CLAUDE_PLUGIN_DATA") or STATE_DIR, path)
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except Exception:
        pass


def pass_through():
    """Let the original prompt through unchanged."""
    sys.exit(0)


def emit(obj):
    sys.stdout.write(json.dumps(obj))  # ASCII-only, safe on any console
    sys.exit(0)


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def is_disabled():
    return (not AUTO_ENHANCE) or os.path.exists(DISABLED_FLAG)


def project_key(cwd):
    if not cwd:
        return "", ""
    norm = os.path.normcase(os.path.realpath(cwd)).rstrip("\\/")
    name = os.path.basename(norm) or "root"
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")[:40] or "project"
    digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{digest}", name


def project_file(key):
    return os.path.join(PROJECTS_DIR, key + ".md")


def safe_id(value):
    return re.sub(r"[^A-Za-z0-9_-]", "", str(value or ""))[:80]


def shorten(text, limit, keep="start"):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    return ("..." + text[-limit:]) if keep == "end" else (text[:limit] + "...")


# ---------------------------------------------------------------- secrets

_REDACT = "[REDACTED]"
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{10,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}"),
    re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{16,}=*"),
]
_KEYWORDS = (r"[A-Za-z0-9_]*?(?:api[_-]?key|api[_-]?secret|access[_-]?token|access[_-]?key|"
             r"auth[_-]?token|client[_-]?secret|secret[_-]?key|private[_-]?key|"
             r"secret|token|password|passwd|pwd|key)\b")
# key = value / key: value  ->  keep the key, hide the value
_KEY_VALUE = re.compile(r"(?i)\b(" + _KEYWORDS + r"[\"']?\s*[:=]\s*[\"']?)([^\s\"',;]{4,})")
# "the token is abc123..." -> only when the value looks like a secret (has a
# digit), so "the password is required" is left alone
_KEY_IS_VALUE = re.compile(r"(?i)\b(" + _KEYWORDS + r"\s+is\s+[\"']?)((?=[^\s\"',;]*\d)[^\s\"',;]{6,})")
# scheme://user:password@host  ->  scheme://user:[REDACTED]@host
_URL_CREDS = re.compile(r"(\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/@]+:)[^\s@/]+@")


def redact(text):
    if not text:
        return text
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(_REDACT, text)
    text = _KEY_VALUE.sub(lambda m: m.group(1) + _REDACT, text)
    text = _KEY_IS_VALUE.sub(lambda m: m.group(1) + _REDACT, text)
    text = _URL_CREDS.sub(lambda m: m.group(1) + _REDACT + "@", text)
    return text


# ---------------------------------------------------------------- model

def run_model(system_prompt, user_message, timeout):
    """Call `claude -p` with the recursion guard set. Returns text or None."""
    claude_bin = shutil.which("claude")
    if not claude_bin:
        debug("rewrite skipped: `claude` not found on PATH")
        return None
    env = dict(os.environ)
    env[GUARD_VAR] = "1"
    args = [
        claude_bin, "-p",
        "--model", MODEL,
        "--tools", "",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--output-format", "text",
    ]
    # --bare starts faster but skips the keychain, so only use it when an API
    # key is available (subscription logins would show "Not logged in").
    if env.get("ANTHROPIC_API_KEY"):
        args.append("--bare")
    sp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".md", delete=False
        ) as f:
            f.write(system_prompt)
            sp_path = f.name
        args += ["--system-prompt-file", sp_path]
        # Popen + own process group, so a timeout can kill the whole tree:
        # on Windows `claude` is often a .cmd wrapper whose child would
        # otherwise keep running (and keep the hook waiting).
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            # Bytes, not text mode: exact UTF-8 and no \n -> \r\n on Windows.
            env=env,
            # Neutral folder: no project CLAUDE.md to load (faster) and no
            # project paths for the rewriter to copy into the prompt.
            cwd=tempfile.gettempdir(),
            creationflags=(NO_WINDOW | NEW_GROUP) if IS_WINDOWS else 0,
            start_new_session=not IS_WINDOWS,
        )
        try:
            out, err = proc.communicate(user_message.encode("utf-8"), timeout=timeout)
            stdout = out.decode("utf-8", "replace")
            stderr = err.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            debug(f"rewrite skipped: model call timed out after {timeout}s")
            return None
    except Exception as exc:
        debug(f"rewrite skipped: could not run claude: {exc!r}")
        return None
    finally:
        if sp_path:
            try:
                os.remove(sp_path)
            except OSError:
                pass
    if proc.returncode != 0:
        debug(f"rewrite skipped: claude exited {proc.returncode}: "
              + shorten((stderr or "") + " " + (stdout or ""), 300))
        return None
    if not stdout.strip():
        debug("rewrite skipped: model returned nothing")
    return stdout.strip() or None


def kill_tree(proc):
    """Kill a process and everything it started, then reap it."""
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, creationflags=NO_WINDOW, timeout=10)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.communicate(timeout=3)
    except Exception:
        pass


# ---------------------------------------------------------------- context

def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            b.get("text", "") for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


def _is_typed_user_prompt(entry, text):
    if entry.get("isMeta") or entry.get("isSidechain"):
        return False
    source = entry.get("promptSource")
    if source is not None:
        return source == "typed"
    # Older transcripts have no promptSource: skip obvious non-typed entries.
    t = text.lstrip()
    return bool(t) and not (
        t.startswith("<") or t.startswith("[Request interrupted")
        or t.startswith("This session is being continued")
    )


def read_conversation(transcript_path, current_prompt, limit):
    """Last `limit` user/assistant text messages from the transcript."""
    if not transcript_path or limit <= 0:
        return []
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 400_000))
            raw = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    messages = []
    for line in raw.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        kind = entry.get("type")
        if kind not in ("user", "assistant") or entry.get("isSidechain"):
            continue
        text = _text_of((entry.get("message") or {}).get("content")).strip()
        if not text:
            continue
        if kind == "user":
            if not _is_typed_user_prompt(entry, text):
                continue
            messages.append(("User", text))
        else:
            # One assistant turn can span several entries; merge them.
            if messages and messages[-1][0] == "Assistant":
                messages[-1] = ("Assistant", messages[-1][1] + "\n" + text)
            else:
                messages.append(("Assistant", text))
    if messages and messages[-1][0] == "User" and \
            messages[-1][1].strip() == current_prompt.strip():
        messages.pop()  # the prompt being rewritten may already be logged
    return messages[-limit:]


def format_conversation(messages):
    lines = []
    for role, text in messages:
        limit, keep = (600, "end") if role == "Assistant" else (400, "start")
        lines.append(f"{role}: {shorten(text, limit, keep)}")
    return "\n".join(lines)


# ---------------------------------------------------------------- replies (Stop hook)

def reply_file(session_id):
    sid = safe_id(session_id)
    return os.path.join(REPLIES_DIR, sid + ".txt") if sid else None


def save_reply(session_id, text):
    path = reply_file(session_id)
    if not path or not text:
        return
    write_atomic(path, redact(shorten(text, 1200, "end")))
    # Occasionally prune replies of old sessions.
    try:
        now = time.time()
        for name in os.listdir(REPLIES_DIR):
            full = os.path.join(REPLIES_DIR, name)
            if now - os.path.getmtime(full) > REPLY_MAX_AGE:
                os.remove(full)
    except OSError:
        pass


def stop_hook():
    if os.environ.get(GUARD_VAR) or not LEARN_ENABLED or is_disabled():
        return
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    if not isinstance(data, dict) or data.get("stop_hook_active"):
        return
    text = data.get("last_assistant_message")
    if isinstance(text, str):
        save_reply(data.get("session_id"), text)


# ---------------------------------------------------------------- learning

def record_prompt(prompt, cwd, session_id):
    """Append to history; return True when it's time to re-learn."""
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        key, name = project_key(cwd)
        entry = {
            "ts": int(time.time()),
            "project": name,
            "project_key": key,
            "prompt": redact(prompt[:2000]),
        }
        prev = read_text(reply_file(session_id)) if reply_file(session_id) else ""
        if prev:
            entry["prev_reply"] = shorten(prev, 300, "end")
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


def spawn_learner(key):
    """Start `enhance.py --learn KEY` detached so the hook returns at once."""
    try:
        env = dict(os.environ)
        env[GUARD_VAR] = "1"
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--learn", key],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=not IS_WINDOWS,
            creationflags=(DETACHED | NO_WINDOW) if IS_WINDOWS else 0,
            env=env,
            cwd=tempfile.gettempdir(),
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


def _format_entries(entries):
    out = []
    for e in entries:
        tag = f"[{e.get('project')}] " if e.get("project") else ""
        if e.get("prev_reply"):
            out.append(f"  (assistant had replied: {redact(e['prev_reply'])})")
        out.append(f"- {tag}{redact(e.get('prompt', ''))}")
    return "\n".join(out)


def learn(key):
    """Update profile.md and projects/<key>.md. Runs in the background."""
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
        entries = []
        for line in lines:
            try:
                entries.append(json.loads(line))
            except ValueError:
                pass
        if not entries:
            return
        project_entries = [e for e in entries if key and e.get("project_key") == key]
        project_name = project_entries[-1].get("project", key) if project_entries else key

        message = (
            "<current_general_profile>\n"
            + (read_text(PROFILE_FILE) or "(none yet)")
            + "\n</current_general_profile>\n\n"
            "<recent_prompts_all_projects oldest_first=\"true\">\n"
            + _format_entries(entries[-HISTORY_FOR_PROFILE:])
            + "\n</recent_prompts_all_projects>\n\n"
        )
        if key:
            message += (
                f"<current_project name=\"{project_name}\">\n"
                "<current_project_notes>\n"
                + (read_text(project_file(key)) or "(none yet)")
                + "\n</current_project_notes>\n"
                "<recent_prompts_this_project oldest_first=\"true\">\n"
                + _format_entries(project_entries[-HISTORY_FOR_PROJECT:])
                + "\n</recent_prompts_this_project>\n</current_project>\n\n"
            )
        message += "Output the updated general profile and project notes."

        result = run_model(LEARN_SYSTEM_PROMPT, message, LEARN_TIMEOUT)
        if not result:
            return
        general, _, notes = result.partition(PROJECT_DELIMITER)
        general, notes = redact(general.strip()), redact(notes.strip())
        if general:
            write_atomic(PROFILE_FILE, general + "\n")
        if key and notes and "nothing specific yet" not in notes.lower():
            write_atomic(project_file(key), f"<!-- project: {project_name} -->\n{notes}\n")
    finally:
        try:
            os.remove(LOCK_FILE)
        except OSError:
            pass


def profile_for(cwd):
    """(general profile, project notes, project name) for a working dir."""
    if not LEARN_ENABLED:
        return "", "", ""
    key, name = project_key(cwd)
    notes = read_text(project_file(key)) if key else ""
    notes = re.sub(r"^<!--.*?-->\s*", "", notes)
    return read_text(PROFILE_FILE), notes, name


def build_system_prompt(cwd):
    general, notes, name = profile_for(cwd)
    prompt = REWRITE_SYSTEM_PROMPT
    if general or notes:
        prompt += PROFILE_INSTRUCTIONS.format(profile=general or "(nothing yet)")
        if notes:
            prompt += PROJECT_INSTRUCTIONS.format(name=name, notes=notes)
    return prompt, bool(general or notes)


# ---------------------------------------------------------------- commands

def cli(cmd):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    os.makedirs(STATE_DIR, exist_ok=True)
    if cmd == "--on":
        if os.path.exists(DISABLED_FLAG):
            os.remove(DISABLED_FLAG)
        print("prompt-enhancer: ON (automatic enhancement)")
        if not AUTO_ENHANCE:
            print("Note: the 'auto_enhance' plugin option is false, so prompts "
                  "are still not enhanced automatically. Change it with "
                  "/plugin configure prompt-enhancer@prompt-enhancer.")
    elif cmd == "--off":
        open(DISABLED_FLAG, "w").close()
        print("prompt-enhancer: OFF (manual mode: use /prompt-enhancer <prompt> when you want a rewrite)")
    elif cmd == "--forget":
        for path in (HISTORY_FILE, PROFILE_FILE, COUNTER_FILE):
            if os.path.exists(path):
                os.remove(path)
        for folder in (PROJECTS_DIR, REPLIES_DIR):
            shutil.rmtree(folder, ignore_errors=True)
        print("prompt-enhancer: learned profile, project notes and prompt history erased")
    elif cmd == "--profile":
        try:
            with open(HISTORY_FILE, encoding="utf-8") as f:
                count = sum(1 for _ in f)
        except OSError:
            count = 0
        general, notes, name = profile_for(os.getcwd())
        print(f"Automatic enhancement: {'OFF' if is_disabled() else 'ON'}")
        print(f"Learning: {'ON' if LEARN_ENABLED else 'OFF'}")
        print(f"Prompts recorded: {count}")
        print(f"Profile file: {PROFILE_FILE}\n")
        print("## General profile")
        print(general or f"(none yet - built automatically every {LEARN_EVERY} prompts)")
        print(f"\n## Notes for this project ({name or 'unknown'})")
        print(notes or "(none yet)")
        if os.path.isdir(PROJECTS_DIR):
            print(f"\nProject notes folder: {PROJECTS_DIR}")
    elif cmd == "--profile-context":
        general, notes, name = profile_for(os.getcwd())
        if not (general or notes):
            print("(no learned profile yet)")
            return
        print("<user_profile>\n" + (general or "(nothing yet)") + "\n</user_profile>")
        if notes:
            print(f"<project_notes project=\"{name}\">\n{notes}\n</project_notes>")
    else:
        print("usage: enhance.py [--on|--off|--profile|--forget|--profile-context|--stop|--learn KEY]")


# ---------------------------------------------------------------- hook

def clean_output(text):
    text = re.sub(r"<(think|thinking)>.*?</\1>", "", text, flags=re.S | re.I)
    text = re.sub(r"^\s*<(think|thinking)>.*", "", text, flags=re.S | re.I)  # unclosed
    text = text.strip()
    for tag in ("prompt", "rewritten_prompt"):
        if text.startswith(f"<{tag}>") and text.endswith(f"</{tag}>"):
            text = text[len(tag) + 2: -(len(tag) + 3)].strip()
    return text


def is_keep(text):
    """True for "KEEP" and for short answers like "...so the output is KEEP."."""
    t = text.strip().strip("\"'`.*!:")
    if t.upper() == "KEEP":
        return True
    return len(t) < 200 and re.search(r"\bKEEP\W*$", t) is not None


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

    # Toggle (/enhancer-off or the auto_enhance option): no rewrite, no record.
    if is_disabled():
        pass_through()

    # Slash commands and the "!" bypass: not recorded, not rewritten.
    if stripped.startswith("/") or stripped.startswith("!"):
        pass_through()

    # Everything else (including short corrections like "no, use tailwind")
    # teaches the profile.
    if LEARN_ENABLED and stripped:
        if record_prompt(stripped, cwd, data.get("session_id")):
            spawn_learner(project_key(cwd)[0])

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

    # Very short prompts and acknowledgements ("yes", "ok", "go ahead").
    if len(stripped) < MIN_LENGTH or ACK_REPLY.match(stripped):
        pass_through()

    system_prompt, personalized = build_system_prompt(cwd)

    conversation = read_conversation(data.get("transcript_path"), prompt, CONTEXT_MESSAGES)
    # The Stop hook's copy of Claude's last reply is reliable even when the
    # transcript hasn't been flushed yet; add it unless it's already there.
    reply_path = reply_file(data.get("session_id"))
    last_reply = read_text(reply_path) if (CONTEXT_MESSAGES and reply_path) else ""
    if last_reply:
        tail = shorten(last_reply, 100000)[-50:]
        last_assistant = next(
            (t for r, t in reversed(conversation) if r == "Assistant"), "")
        if tail not in shorten(last_assistant, 100000):
            conversation = (conversation + [("Assistant", last_reply)])[-CONTEXT_MESSAGES:]

    user_message = ""
    if conversation:
        user_message += (
            "<recent_conversation>\n" + format_conversation(conversation)
            + "\n</recent_conversation>\n\n"
        )
    user_message += (
        "Rewrite the prompt inside <prompt> tags (or output KEEP). Do not "
        "answer it.\n\n"
        "<prompt>\n" + prompt + "\n</prompt>"
    )

    enhanced = run_model(system_prompt, user_message, TIMEOUT_SECONDS)
    if not enhanced:
        pass_through()
    enhanced = clean_output(enhanced)
    norm = lambda t: re.sub(r"\W+", " ", t).strip().lower()
    if not enhanced or is_keep(enhanced) or norm(enhanced) == norm(prompt):
        debug("prompt already clear (KEEP): sent unchanged")
        pass_through()  # already clear: send it as written

    label = "personalized" if personalized else "rewrote"
    emit({
        "systemMessage": f"\u2728 prompt-enhancer {label} your prompt:\n" + enhanced,
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": CONTEXT_HEADER + enhanced,
        },
    })


if __name__ == "__main__":
    try:
        arg = sys.argv[1] if len(sys.argv) > 1 else ""
        if arg == "--learn":
            learn(sys.argv[2] if len(sys.argv) > 2 else "")
        elif arg == "--stop":
            stop_hook()
        elif arg:
            cli(arg)
        else:
            main()
        sys.exit(0)
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # never block the prompt
