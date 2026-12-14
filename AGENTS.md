# Project Protocol: CS2 Bhop Map Generator (`cs2-bhop-gen`)

## Project Subagent Cascade (Overrides Global Tier Order)
Use this exact 3-tier cascade for all codebase inspection, log parsing, builds, tests, and git tasks (prioritizing local RX 6900 XT over paid cloud):
1. **Tier 1 (Free Cloud Buffer):** `explore` / `general` (`deepseek-v4.1-flash-free`). If a Tier 1 agent returns `429` twice in the current session, skip Tier 1 for the rest of the day and start directly at Tier 2.
2. **Tier 2 (Local GPU — RX 6900 XT 16GB):** `cs2-scout` (14B, read-only) / `cs2-builder` (30B, code, builds & git).
3. **Tier 3 (Paid Cloud Fallback):** `explore-reserv` / `general-reserv` (`AITUNNEL`) — use only if local models fail or exceed context limits.

## CS2 Workshop Tools Paths (CRITICAL)
- **CS2 Root:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive`
- **CS2 Executable:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe`
- **Resource Compiler:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\resourcecompiler.exe`
- **Addon Maps Source (hop_ai):** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\content\csgo_addons\bhop_ai\maps`
- **Reference Template:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\content\csgo_addons\bhop_ai\maps\template_ref.vmap`

## GPU, Python & CS2 Execution Rules (CRITICAL)
- **Delegated Python & Test Execution:** Never run Python scripts, `pytest`, or `resourcecompiler.exe` directly in the main session. Always delegate them via the project cascade (`general` -> `cs2-builder` -> `general-reserv`) and instruct the subagent to invoke `.\.venv\Scripts\python.exe` (or `.\.venv\Scripts\pytest.exe`) explicitly.
- **Telegraphic Reasoning:** Keep internal reasoning telegraphic, concise, and free of conversational filler to save Credits Pack tokens.
- **Local Subagent Prompt Cap (CRITICAL):** Keep prompts to cs2-scout and cs2-builder strictly under 10 lines with ONE concrete goal; forbid complex PowerShell one-liners or full-file dumps (use Read/Grep/Glob or save command output to a file).
- **Atomic Subagent Prompts:** Keep `cs2-builder` tasks scoped to 1 module or 1 build/test command per call (do not ask it to generate 3+ large files in a single turn).
- **Sequential Local Calls Only:** NEVER invoke `cs2-scout` and `cs2-builder` in parallel (prevents model swapping/VRAM thrashing on 16 GB GPU).
- **VRAM Protection Before Local Calls:** Ensure `cs2.exe` is not running before invoking `cs2-builder` (`Stop-Process -Name cs2 -ErrorAction SilentlyContinue` if needed), as CS2 + 30B model exceeds 16 GB VRAM.
- **No Auto-Launch of CS2:** `cs2-builder` may compile maps (`resourcecompiler.exe`) automatically after Approval Gate, but launching `cs2.exe` is allowed ONLY after explicit user request/approval.
- **KV3 Grounding:** Never invent Source 2 `.vmap` (KV3) mesh structures from memory. Always extract a reference template from Hammer first via `cs2-scout`.

## Git & Approval Gate Alignment
- **Scope Override:** Ignore Unity MCP references from global `AGENTS.md`. Require explicit user approval before modifying files in `src/`, `scripts/`, `tests/` or running `git commit` / `git push`.
- **Clean Repo:** Never stage `.opencode/`, `.venv/`, or compiled `.vpk` artifacts.

## Mentorship Protocol Override
In `### 🎓 Разбор под капотом (Менторство)`, replace C++/Win32 topics with Source 2 geometry/KV3 mechanics, CS2 air-strafe physics, AABB collision math, Python procedural generation, or C# Windows GUI (Stage 4).