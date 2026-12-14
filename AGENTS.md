# Project Protocol: CS2 Bhop Map Generator (`cs2-bhop-gen`)

## Project Subagent Cascade (Overrides Global Tier Order)
Use this exact 3-tier cascade for all codebase inspection, log parsing, builds, and git tasks:
1. **Tier 1 (Free Cloud Buffer):** `explore` / `general` (`deepseek-v4.1-flash-free`). If a Tier 1 agent returns `429` twice in the current session, skip Tier 1 for the rest of the day and start directly at Tier 2.
2. **Tier 2 (Local GPU — RX 6900 XT 16GB):** `cs2-scout` (14B, read-only) / `cs2-builder` (30B, code & terminal).
3. **Tier 3 (Paid Cloud Fallback):** `explore-reserv` / `general-reserv` (`AITUNNEL`) — use only if local models fail or exceed context limits.

## GPU, Python & CS2 Execution Rules (CRITICAL)
- **Python Environment:** Always execute Python commands and tests using `.\.venv\Scripts\python.exe` directly instead of global `python`.
- **Sequential Local Calls Only:** NEVER invoke `cs2-scout` and `cs2-builder` in parallel (prevents model swapping/VRAM thrashing on 16 GB GPU).
- **VRAM Protection Before Local Calls:** Ensure `cs2.exe` is not running before invoking `cs2-builder` (`Stop-Process -Name cs2 -ErrorAction SilentlyContinue` if needed), as CS2 + 30B model exceeds 16 GB VRAM.
- **No Auto-Launch of CS2:** `cs2-builder` may compile maps (`resourcecompiler.exe`) automatically, but launching `cs2.exe` is allowed ONLY after explicit user request/approval.
- **KV3 Grounding:** Never invent Source 2 `.vmap` (KV3) mesh structures from memory. Always extract a reference template from Hammer first via `cs2-scout`.

## Mentorship Protocol Override
In `### 🎓 Разбор под капотом (Менторство)`, replace C++/Win32 topics with Source 2 geometry/KV3 mechanics, CS2 air-strafe physics, AABB collision math, Python procedural generation, or C# Windows GUI (Stage 4).
