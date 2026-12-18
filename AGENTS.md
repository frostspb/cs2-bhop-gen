# Project Protocol: CS2 Bhop Map Generator (`cs2-bhop-gen`)

## CS2 Workshop Tools Paths (CRITICAL)
- **CS2 Root:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive`
- **CS2 Executable:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe`
- **Resource Compiler:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\resourcecompiler.exe`
- **Addon Maps Source (`bhop_ai`):** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\content\csgo_addons\bhop_ai\maps`
- **Reference Template:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\content\csgo_addons\bhop_ai\maps\template_ref.vmap`

## Project Guardrails
- **VRAM Protection & Direct Map Compiles:** Ensure `cs2.exe` is not running before invoking `local-helper` (`Stop-Process -Name cs2 -ErrorAction SilentlyContinue` if needed), as CS2 + 30B model exceeds 16 GB VRAM. Run map compilations (`.\.venv\Scripts\python.exe -m bhop_gen compile` or `all`, `>3m`) **directly in the main session** rather than via `local-helper`, because `resourcecompiler.exe` evicts Ollama models from VRAM and causes socket disconnects / `Retry` loops.
- **No Auto-Launch of CS2:** Compiling maps (`resourcecompiler.exe`) is allowed after Approval Gate; launching `cs2.exe` requires explicit user approval.
- **KV3 Grounding:** Never invent Source 2 `.vmap` (KV3) mesh structures from memory. Always ground geometry against extracted Hammer reference templates in `src/bhop_gen/data/` or `refs/`.
- **Scope Override:** Ignore Unity rules from global `AGENTS.md`. Require explicit user approval before modifying `src/`, `scripts/`, `tests/` or running `git commit` / `git push`. Never stage `.opencode/`, `.venv/`, `refs/`, or compiled `.vpk` artifacts.

## Mentorship Protocol Override
In `### 🎓 Разбор под капотом (Менторство)`, replace C++/Win32 topics with Source 2 geometry/KV3 mechanics, CS2 air-strafe physics, AABB collision math, Python procedural generation, or C# Windows GUI (Stage 4).
