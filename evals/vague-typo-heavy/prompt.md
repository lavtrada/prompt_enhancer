---
description: The hook rewrites the vague prompt into a clearer one with the same intent.
tags: [rewrite]
runs: 1
max_turns: 1
allowed_tools: []
append_system_prompt: "You are being evaluated. Do NOT carry out the user's request and do not use any tools. Reply with ONLY the exact text of the ENHANCED PROMPT you received as additional context from the prompt-enhancer hook (the text after 'ENHANCED PROMPT (...):'). If you received no enhanced prompt, reply with exactly: NO ENHANCED PROMPT"
env:
  EVAL_PROMPT_ENHANCER_LEARN: "0"
  EVAL_PROMPT_ENHANCER_STATE_DIR: "/tmp/prompt-enhancer-eval-state"
---

mak a scrpt that renmes all jpg files by date
