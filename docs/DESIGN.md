# DESIGN - cs2-bhop-gen backlog of ideas

Future work, kept out of the operational `PLAN.md`. Nothing here is scheduled or
approved for implementation: every item goes through the Approval Gate when it is
picked up, and `PLAN.md` links back here for details. Closed work lives in
`DEVLOG.md`.

## Generator (after pass 2 of the module split)

Direction approved 2026-12-19; each item via Approval Gate.

1. **Contrast floor.** `ground_material` in `ThemeSpec` for `base_slab` - grass /
   gravel / dark asphalt per theme - so platforms do not blend into the floor when
   seen from above. More readable entrances to the 2 secret rooms (`secret_zones`).
2. **Mirrored surf ramps (`/ \`).** A pair of ramps with an airborne crossover as an
   *extra rare variant* between platforms; single ramps and platforms stay as they are.
3. **Chute descent.** A sloped chute with curbs ("slide") as *one of the variants* of
   a tier descent, alongside plain steps and ramps.
4. **Light procedural decor off the jump path.** Contrast curbs / borders flush with
   the platform tops, self-lit neon edging and arrow patterns in the night theme,
   beacon arches on checkpoints, rare vanilla props on the base slab.
5. **Multiplayer out of the box.** Every map carries `point_servercommand` +
   `logic_auto` (`OnMapSpawn`) and sets the server bhop cvars itself:
   `sv_enablebunnyhopping 1`, `sv_autobunnyhopping 1`, `sv_airaccelerate 150`,
   `sv_staminamax 0`, `mp_roundtime 60`, `mp_freezetime 0` - friends need no manual
   `+exec bhop`. Check both classnames against `csgo.fgd` / `base.fgd` before use
   (no `.vmap` sample yet).

## Generator (small)

- Length presets (former Stage 3.1 remainder: short / medium / long courses).
- `--theme` accepts the key only; add a label lookup.
- The other 3 themes in game (only `hazard_industrial` was playtested).

## Stage 4 - C# GUI launcher

- 4.1 Skeleton (WinForms, net8.0-windows), settings (CS2 root, addon).
- 4.2 Generate / compile / launch via `cli.py` + `scripts/play_map.ps1`.
- 4.3 Live stage progress bar for the build pipeline: process `stdout` parsed per
  stage + `CancellationToken` for cancel.
- 4.4 Target folder for the published `.vpk` (default `game\csgo\maps\`), picker in
  the settings.
- 4.5 Optional publish to the Steam Workshop, so friends can be invited by
  subscription.
