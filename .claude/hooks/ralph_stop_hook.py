#!/usr/bin/env python
"""jq-free replacement for the ralph-wiggum Stop hook.

The upstream `stop-hook.sh` requires `jq` (and `perl`), which are not installed on this machine, so
it died at line 58 (`jq: command not found`) under `set -euo pipefail` — the loop never continued.
This does exactly the same job with the stdlib.

Contract (Claude Code Stop hook):
  stdin  : JSON with `transcript_path`
  stdout : {"decision":"block","reason":<mission prompt>,"systemMessage":...}  -> re-feeds the prompt
           (print nothing / exit 0 to ALLOW the stop)
  cwd    : project root (state file is read relative, same as upstream)
"""
import json
import os
import re
import sys

STATE = os.path.join(".claude", "ralph-loop.local.md")


def _allow(msg=None):
    if msg:
        print(msg)
    sys.exit(0)


def _stop_loop(msg):
    try:
        os.remove(STATE)
    except OSError:
        pass
    _allow(msg)


def main():
    try:
        hook_input = json.load(sys.stdin)
    except Exception:
        hook_input = {}

    if not os.path.isfile(STATE):
        _allow()  # no active loop

    raw = open(STATE, encoding="utf-8").read()
    parts = raw.split("---")
    if len(parts) < 3:
        _stop_loop("Ralph loop: state file malformed (no frontmatter). Stopping.")
    front, prompt = parts[1], "---".join(parts[2:]).lstrip("\n")

    def _field(name, default=""):
        m = re.search(rf"^{name}:\s*(.*)$", front, re.M)
        return m.group(1).strip().strip('"') if m else default

    try:
        iteration = int(_field("iteration"))
        max_iterations = int(_field("max_iterations", "0"))
    except ValueError:
        _stop_loop("Ralph loop: state file corrupted (non-numeric iteration). Stopping.")
    promise = _field("completion_promise")

    if max_iterations > 0 and iteration >= max_iterations:
        _stop_loop(f"Ralph loop: max iterations ({max_iterations}) reached.")

    if not prompt.strip():
        _stop_loop("Ralph loop: no prompt text in state file. Stopping.")

    # --- did the last assistant message emit the completion promise? ---
    tpath = hook_input.get("transcript_path") or ""
    last_text = ""
    if tpath and os.path.isfile(tpath):
        last = None
        with open(tpath, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"role":"assistant"' in line or '"role": "assistant"' in line:
                    last = line
        if last:
            try:
                obj = json.loads(last)
                content = (obj.get("message") or obj).get("content") or []
                if isinstance(content, str):
                    last_text = content
                else:
                    last_text = "\n".join(b.get("text", "") for b in content
                                          if isinstance(b, dict) and b.get("type") == "text")
            except Exception:
                last_text = ""

    # Completion promise. HARDENED: the tag must be the LAST thing in the message (trailing whitespace
    # allowed). Otherwise merely *discussing* the promise string in prose ends the loop — which is exactly
    # what happened once: an explanatory sentence containing the literal tags matched, and the loop died.
    # A genuine completion emits the tag as its final content, so this is both safe and sufficient.
    if promise and promise.lower() != "null" and last_text:
        tail = last_text.rstrip()
        if tail.endswith("</promise>"):
            m = re.search(r"<promise>(.*?)</promise>\s*$", tail, re.S)
            if m and " ".join(m.group(1).split()) == promise:
                _stop_loop(f"Ralph loop: completion promise detected as final output. Complete.")

    # --- not complete: bump iteration and re-feed the same prompt ---
    nxt = iteration + 1
    new_raw = re.sub(r"^iteration:.*$", f"iteration: {nxt}", raw, count=1, flags=re.M)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(new_raw)
    os.replace(tmp, STATE)

    if promise and promise.lower() != "null":
        smsg = (f"Ralph iteration {nxt} | To stop: output <promise>{promise}</promise> "
                f"(ONLY when genuinely TRUE - do not lie to exit)")
    else:
        smsg = f"Ralph iteration {nxt} | No completion promise - loop runs until max_iterations"

    json.dump({"decision": "block", "reason": prompt, "systemMessage": smsg}, sys.stdout)
    sys.exit(0)


if __name__ == "__main__":
    main()
