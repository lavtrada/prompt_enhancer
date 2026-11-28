"""End-to-end tests for prompt-enhancer. Run: python -m unittest discover -s tests -v

The hook runs exactly as Claude Code runs it (`sh hooks/run.sh`), with a fake
`claude` on PATH, so the tests need no login and cost nothing. They run on
macOS, Linux and Windows (Git Bash provides `sh`).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_SH = os.path.join(ROOT, "hooks", "run.sh")
FAKE = os.path.join(ROOT, "tests", "fake_claude.py")
SH = shutil.which("sh") or shutil.which("bash")
LONG = "make a login page with email and password fields"

sys.path.insert(0, os.path.join(ROOT, "hooks"))
import enhance  # noqa: E402  (for unit tests of pure helpers)


class HookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pe-test-")
        self.state = os.path.join(self.tmp, "state")
        self.bin = os.path.join(self.tmp, "bin")
        self.log = os.path.join(self.tmp, "claude-log.jsonl")
        os.makedirs(self.bin)
        if os.name == "nt":
            with open(os.path.join(self.bin, "claude.cmd"), "w") as f:
                f.write(f'@"{sys.executable}" "{FAKE}" %*\r\n')
        else:
            path = os.path.join(self.bin, "claude")
            with open(path, "w") as f:
                f.write(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
            os.chmod(path, 0o755)
        self.project = os.path.join(self.tmp, "shop-app")
        os.makedirs(self.project)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers
    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("PROMPT_ENHANCER_", "CLAUDE_PLUGIN_OPTION_"))}
        env["PATH"] = self.bin + os.pathsep + env.get("PATH", "")
        env["PROMPT_ENHANCER_STATE_DIR"] = self.state
        env["PROMPT_ENHANCER_LEARN_EVERY"] = "1000"
        env["FAKE_CLAUDE_LOG"] = self.log
        env.pop("ANTHROPIC_API_KEY", None)
        env.update(extra)
        return env

    def run_hook(self, payload, *args, **extra):
        if isinstance(payload, dict):
            payload.setdefault("cwd", self.project)
            payload.setdefault("session_id", "sess-1")
            payload = json.dumps(payload)
        start = time.time()
        proc = subprocess.run(
            [SH, RUN_SH, *args], input=payload.encode("utf-8"),
            capture_output=True, env=self.env(**extra), timeout=60)
        self.elapsed = time.time() - start
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout.decode("utf-8").strip()
        return json.loads(out) if out.startswith("{") else out

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def history(self):
        path = os.path.join(self.state, "history.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    # -- rewriting
    def test_rewrite(self):
        out = self.run_hook({"prompt": LONG})
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(ctx.startswith("ENHANCED PROMPT"))
        self.assertIn("REWRITTEN: " + LONG, ctx)
        self.assertIn("rewrote your prompt", out["systemMessage"])
        call = self.calls()[0]
        self.assertEqual(call["guard"], "1")             # recursion guard passed on
        self.assertIn("haiku", call["args"])
        self.assertIn("single word KEEP", call["system_prompt"])
        self.assertIn("same language", call["system_prompt"])
        self.assertNotEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.project))

    def test_keep_passes_through(self):
        self.assertEqual(self.run_hook({"prompt": LONG}, FAKE_CLAUDE_MODE="keep"), "")

    def test_keep_in_a_sentence(self):
        self.assertEqual(self.run_hook({"prompt": LONG}, FAKE_CLAUDE_MODE="keep_sentence"), "")

    def test_strips_thinking(self):
        out = self.run_hook({"prompt": LONG}, FAKE_CLAUDE_MODE="think")
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("think", ctx.lower())
        self.assertIn("REWRITTEN: " + LONG, ctx)

    def test_strips_wrapper_tags(self):
        out = self.run_hook({"prompt": LONG}, FAKE_CLAUDE_MODE="wrapped")
        self.assertNotIn("<prompt>", out["hookSpecificOutput"]["additionalContext"])

    def test_unicode(self):
        prompt = "लॉगिन पेज बनाओ email और password के साथ ✨"
        out = self.run_hook({"prompt": prompt})
        self.assertIn(prompt, out["hookSpecificOutput"]["additionalContext"])

    def test_failure_and_timeout_fail_open(self):
        self.assertEqual(self.run_hook({"prompt": LONG}, FAKE_CLAUDE_MODE="fail"), "")
        self.assertEqual(self.run_hook({"prompt": LONG}, FAKE_CLAUDE_MODE="slow",
                                       PROMPT_ENHANCER_TIMEOUT="2"), "")
        self.assertLess(self.elapsed, 15)

    def test_no_claude_binary(self):
        env_path = os.pathsep.join(
            p for p in os.environ.get("PATH", "").split(os.pathsep)
            if not os.path.exists(os.path.join(p, "claude"))
            and not os.path.exists(os.path.join(p, "claude.cmd"))
            and not os.path.exists(os.path.join(p, "claude.exe")))
        proc = subprocess.run(
            [SH, RUN_SH], input=json.dumps({"prompt": LONG}).encode(),
            capture_output=True, timeout=60,
            env={**self.env(), "PATH": env_path})
        self.assertEqual((proc.returncode, proc.stdout), (0, b""))

    # -- skips
    def test_skips(self):
        for prompt in ["/help me with this thing", "!ls -la some/folder", "ok", "continue", "yes, do it", "go ahead please"]:
            self.assertEqual(self.run_hook({"prompt": prompt}), "", prompt)
        self.assertEqual(self.run_hook({"prompt": LONG}, PROMPT_ENHANCER_ACTIVE="1"), "")
        self.assertEqual(self.run_hook("not json"), "")
        self.assertEqual(self.calls(), [])

    def test_raw_prefix(self):
        out = self.run_hook({"prompt": "raw: " + LONG})
        self.assertIn("raw:", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.calls(), [])

    # -- settings (/plugin configure values arrive as CLAUDE_PLUGIN_OPTION_*)
    def test_plugin_options(self):
        self.assertEqual(self.run_hook({"prompt": LONG}, CLAUDE_PLUGIN_OPTION_MIN_LENGTH="200"), "")
        self.assertEqual(self.run_hook({"prompt": LONG}, CLAUDE_PLUGIN_OPTION_AUTO_ENHANCE="false"), "")
        self.run_hook({"prompt": LONG}, CLAUDE_PLUGIN_OPTION_MODEL="sonnet")
        self.assertIn("sonnet", self.calls()[-1]["args"])
        # env var beats plugin option
        self.run_hook({"prompt": LONG}, CLAUDE_PLUGIN_OPTION_MODEL="sonnet", PROMPT_ENHANCER_MODEL="opus")
        self.assertIn("opus", self.calls()[-1]["args"])

    def test_toggle_commands(self):
        self.assertIn("OFF", self.run_hook("", "--off"))
        self.assertEqual(self.run_hook({"prompt": LONG}), "")
        self.assertEqual(self.history(), [])             # nothing recorded while off
        self.assertIn("ON", self.run_hook("", "--on"))
        self.assertIn("ENHANCED", json.dumps(self.run_hook({"prompt": LONG})))

    # -- conversation context
    def write_transcript(self, entries):
        path = os.path.join(self.tmp, "transcript.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
        return path

    def test_conversation_context(self):
        transcript = self.write_transcript([
            {"type": "user", "promptSource": "typed", "message": {"role": "user", "content": "add a signup form"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "SECRET THOUGHTS"}]}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "I added SignupForm.tsx with zod validation."}]}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "TOOL OUTPUT"}]}},
            {"type": "user", "isMeta": True, "message": {"role": "user", "content": "META NOISE"}},
            {"type": "user", "promptSource": "typed", "message": {"role": "user", "content": "now do the same for the login page"}},
        ])
        self.run_hook({"prompt": "now do the same for the login page", "transcript_path": transcript})
        stdin = self.calls()[0]["stdin"]
        self.assertIn("<recent_conversation>", stdin)
        self.assertIn("User: add a signup form", stdin)
        self.assertIn("Assistant: I added SignupForm.tsx", stdin)
        for noise in ("SECRET THOUGHTS", "TOOL OUTPUT", "META NOISE"):
            self.assertNotIn(noise, stdin)
        convo = stdin.split("</recent_conversation>")[0]
        self.assertNotIn("now do the same", convo)        # current prompt not duplicated

    def test_context_off(self):
        transcript = self.write_transcript([
            {"type": "user", "promptSource": "typed", "message": {"role": "user", "content": "earlier prompt here"}}])
        self.run_hook({"prompt": LONG, "transcript_path": transcript}, PROMPT_ENHANCER_CONTEXT_MESSAGES="0")
        self.assertNotIn("<recent_conversation>", self.calls()[0]["stdin"])

    # -- learning
    def test_stop_hook_links_reply_to_next_prompt(self):
        self.run_hook({"last_assistant_message": "Done. I used JavaScript. key=supersecretvalue1"}, "--stop")
        self.run_hook({"prompt": "no, use typescript not javascript"})
        entry = self.history()[-1]
        self.assertIn("I used JavaScript", entry["prev_reply"])
        self.assertNotIn("supersecretvalue1", entry["prev_reply"])
        # and the reply is used as context for the rewrite
        self.assertIn("Assistant: Done. I used JavaScript", self.calls()[-1]["stdin"])

    def test_history_is_redacted(self):
        self.run_hook({"prompt": "deploy with GITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123 now"})
        self.assertNotIn("ghp_", json.dumps(self.history()))
        # ...but the rewrite request itself keeps the user's text intact
        self.assertIn("ghp_abcdefghijklmnopqrstuvwxyz0123", self.calls()[0]["stdin"])

    def test_learner_writes_general_and_project_profile(self):
        self.run_hook({"prompt": "use typescript please, password=hunter2abc"})
        key = self.history()[-1]["project_key"]
        self.assertTrue(key.startswith("shop-app-"))
        self.run_hook("", "--learn", key, FAKE_CLAUDE_MODE="learn")
        self.assertNotIn("hunter2abc", self.calls()[-1]["stdin"])
        with open(os.path.join(self.state, "profile.md"), encoding="utf-8") as f:
            self.assertIn("Uses TypeScript", f.read())
        with open(os.path.join(self.state, "projects", key + ".md"), encoding="utf-8") as f:
            self.assertIn("Next.js app with Tailwind", f.read())
        # the profile and project notes now shape the rewrite
        out = self.run_hook({"prompt": LONG})
        self.assertIn("personalized", out["systemMessage"])
        sp = self.calls()[-1]["system_prompt"]
        self.assertIn("Uses TypeScript", sp)
        self.assertIn("Next.js app with Tailwind", sp)
        # another project gets the general profile but not these notes
        other = os.path.join(self.tmp, "python-tool")
        os.makedirs(other)
        self.run_hook({"prompt": LONG, "cwd": other})
        sp = self.calls()[-1]["system_prompt"]
        self.assertIn("Uses TypeScript", sp)
        self.assertNotIn("Next.js app with Tailwind", sp)
        # /enhance gets the same profile
        ctx = subprocess.run([SH, RUN_SH, "--profile-context"], capture_output=True,
                             env=self.env(), cwd=self.project).stdout.decode()
        self.assertIn("<project_notes", ctx)
        # /enhancer-forget erases everything
        self.assertIn("erased", self.run_hook("", "--forget"))
        self.assertFalse(os.path.exists(os.path.join(self.state, "profile.md")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "projects")))

    def test_background_learner_is_spawned(self):
        for i in range(2):
            self.run_hook({"prompt": f"{LONG} {i}"}, PROMPT_ENHANCER_LEARN_EVERY="2",
                          FAKE_CLAUDE_MODE="learn")
        profile = os.path.join(self.state, "profile.md")
        for _ in range(60):
            if os.path.exists(profile):
                break
            time.sleep(0.5)
        self.assertTrue(os.path.exists(profile), "background learner did not run")

    def test_learning_off(self):
        self.run_hook({"prompt": LONG}, PROMPT_ENHANCER_LEARN="0")
        self.run_hook({"last_assistant_message": "hello"}, "--stop", PROMPT_ENHANCER_LEARN="0")
        self.assertEqual(self.history(), [])
        self.assertFalse(os.path.exists(os.path.join(self.state, "replies")))


class RedactTest(unittest.TestCase):
    def test_redacts_secrets(self):
        for text in ["sk-ant-api03-abcdefghijklmnop123", "ghp_abcdefghijklmnopqrstuvwxyz0123",
                     "AKIAIOSFODNN7EXAMPLE", "password: hunter2pass", "MY_SECRET_KEY=abcd1234",
                     "Authorization: Bearer abcdefghijklmnopqrstuvwxyz",
                     "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"]:
            self.assertIn("[REDACTED]", enhance.redact(text), text)
        self.assertEqual(enhance.redact("postgres://admin:s3cret@db:5432/app"),
                         "postgres://admin:[REDACTED]@db:5432/app")

    def test_keeps_normal_text(self):
        for text in ["make the password field required", "add a token counter to the UI",
                     "refactor the api key settings page"]:
            self.assertEqual(enhance.redact(text), text)


if __name__ == "__main__":
    unittest.main()
