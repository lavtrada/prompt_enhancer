---
description: Show what prompt-enhancer has learned about you
allowed-tools: Bash(cat:*), Bash(wc:*)
---

Learned profile (~/.claude/prompt-enhancer/profile.md):

!`cat ~/.claude/prompt-enhancer/profile.md 2>/dev/null || echo "(no profile yet - it is built automatically after your first 10 prompts)"`

Prompts recorded so far: !`wc -l < ~/.claude/prompt-enhancer/history.jsonl 2>/dev/null || echo 0`

Show the user this profile in a clean format. Tell them they can edit ~/.claude/prompt-enhancer/profile.md directly to correct anything, or run /enhancer-forget to reset it. Do nothing else.
