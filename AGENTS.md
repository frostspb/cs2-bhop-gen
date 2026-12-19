# Project Protocol: CS2 Bhop Map Generator (`cs2-bhop-gen`)

## CS2 Workshop Tools Paths (CRITICAL)
- **CS2 Root:** `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive`
- **CS2 Executable:** `<CS2 Root>\game\bin\win64\cs2.exe`
- **Resource Compiler:** `<CS2 Root>\game\bin\win64\resourcecompiler.exe`
- **Addon Maps Source (`bhop_ai`):** `<CS2 Root>\content\csgo_addons\bhop_ai\maps`
- **Reference Template:** `<CS2 Root>\content\csgo_addons\bhop_ai\maps\template_ref.vmap`

## Project Guardrails
- **Map Compiles:** Map compilations (`.\.venv\Scripts\python.exe -m bhop_gen compile` or `all`, >3 min) run **directly in the main session**, never via `local-helper` (its shell allowlist excludes them). Compiling (`resourcecompiler.exe`) is allowed after Approval Gate; launching `cs2.exe` requires explicit user approval.
- **KV3 Grounding:** Never invent Source 2 `.vmap` (KV3) mesh structures from memory. Always ground geometry against extracted Hammer reference templates in `src/bhop_gen/data/` or `refs/`.
- **Scope:** Require explicit user approval before modifying `src/`, `scripts/`, `tests/` or running `git commit` / `git push`. Never stage `.opencode/`, `.venv/`, `refs/`, or compiled `.vpk` artifacts.
- **Refactors:** behaviour-preserving refactors are accepted only by an unchanged output-hash snapshot (`scripts/snapshot_hashes.py`); map compiles are not part of the acceptance.
- **Token-lean work:** follow the "Token-lean routing" rules of the global AGENTS.md; `PLAN.md` holds the current sprint only, future ideas live in `docs/DESIGN.md`.

## Mentorship Protocol Override
In `### 🎓 Разбор под капотом (Менторство)`, focus on Source 2 geometry/KV3 mechanics, CS2 air-strafe physics, AABB collision math, Python procedural generation, or C# Windows GUI (Stage 4).
