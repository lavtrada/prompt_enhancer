---
description: Show what prompt-enhancer has learned about you
allowed-tools: Bash(sh:*)
---

!`sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" --profile`

Show the user this profile in a clean format. Tell them they can edit the profile file directly to correct anything, or run /enhancer-forget to reset it. Do nothing else.
