"""Stand-in for the `claude` CLI used by the tests (no login, no API cost).

Behaviour is picked with FAKE_CLAUDE_MODE:
  rewrite  (default) print "REWRITTEN: <prompt>"
  keep     print "KEEP"
  keep_sentence  KEEP inside a sentence
  think    rewrite preceded by a <think> block
  wrapped  print the rewrite wrapped in <prompt> tags
  fail     exit 1
  slow     sleep 30 s (tests the timeout)
  learn    print a general profile + project notes
Every call is appended as JSON to FAKE_CLAUDE_LOG (args, stdin, system prompt).
"""

import json
import os
import re
import sys
import time

args = sys.argv[1:]
stdin = sys.stdin.buffer.read().decode("utf-8").replace("\r\n", "\n")  # not the Windows ANSI code page
system_prompt = ""
if "--system-prompt-file" in args:
    with open(args[args.index("--system-prompt-file") + 1], encoding="utf-8") as f:
        system_prompt = f.read()

log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "args": args, "stdin": stdin, "system_prompt": system_prompt,
            "guard": os.environ.get("PROMPT_ENHANCER_ACTIVE"), "cwd": os.getcwd(),
        }) + "\n")

mode = os.environ.get("FAKE_CLAUDE_MODE", "rewrite")
match = re.search(r"<prompt>\n(.*)\n</prompt>", stdin, re.S)
prompt = match.group(1) if match else ""

if mode == "fail":
    sys.exit(1)
if mode == "slow":
    time.sleep(30)
if mode == "keep":
    print("KEEP")
elif mode == "keep_sentence":
    print("The prompt is already clear and specific, so the output is KEEP.")
elif mode == "think":
    print("<think>The user wants a login page. I should not add things.</think>REWRITTEN: " + prompt)
elif mode == "wrapped":
    print("<prompt>\nREWRITTEN: " + prompt + "\n</prompt>")
elif mode == "learn":
    print("## Tech stack & tools\n- Uses TypeScript\n\n=== PROJECT NOTES ===\n- Next.js app with Tailwind")
else:
    sys.stdout.buffer.write(("REWRITTEN: " + prompt + "\n").encode("utf-8"))
