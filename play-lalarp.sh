#!/bin/bash
# 2026-12-10 build 2: local/perf-all2 (perf-all + newer larpcity fixes). Back: maintenance/RESTORE-perf-all2.md
# 2026-12-10: runs local/perf-all (lalarp-perf, PR 18 + larpcity perf ports). Back: maintenance/RESTORE-perf-all.md
# PR 18 build (2026-12-10 ~20:10 UTC): lalarp-pr18 @ 0c250d26 (LaLarp PR 18, branch claude/project-thread-1qg9jn) = build B (PR 16b)
#   + PR 17 (blob name index, LARP_BLOB_INDEX) + 6 larpcity picks, each off with =0: LARP_GEOMETRY_WHOLE, LARP_HOST_FLOAT,
#   LARP_AMD_WAVE32_CS, LARP_FMULZ_FORM, LARP_HEAP_COALESCE, LARP_KEEP_SR_LAYOUT. larp.exe = larp.exe.pr18. Settings unchanged.
#   Shader translator changed: the shader cache rebuilds on first start. Back to build B: see maintenance/RESTORE-pr18.md (script: .bak18).
# PR 16 build B (2026-12-10 ~06:40 UTC): lalarp-pr16b @ b116e0dc (LaLarp PR 16 head, branch claude/project-thread-8l0ahf)
#   = build A + 14 larpcity fixes (cube-map LOD, idle LDS guards, descriptor run search, sampler heap fallbacks, texture-read
#   upload, pipeline wait budget, mip lock, sampler secondary LOD bias, pipeline-wait release). larp.exe = larp.exe.pr16b.
#   Settings unchanged; no new switches added. Back to build A: see maintenance/RESTORE-pr16b.md (script: .bak16).
# PR 16 build A (2026-12-10 ~03:35 UTC): lalarp-pr16a @ 9eb42491 (LaLarp PR 16 branch claude/project-thread-8l0ahf, before the
#   larpcity commits) = PR 15 + PR 11 + xmem picks (mips lazy trim, texture copy coalescing, D3D12MA fast-reject, BCPack SIMD,
#   striped XMA decoder threads, XAPU Opus offload). larp.exe = larp.exe.pr16a. Settings unchanged; the new switches stay at their
#   defaults (on). Off switches if audio crackles: LARP_OPUS_OFFLOAD=0 LARP_XMA_THREADS=1; texture decoder: LARP_BCPACK_SIMD=0.
#   Decoded-texture store rebuilds once on first start. Back to PR 15: see maintenance/RESTORE-pr16a.md (script: .bak15).
# PR 15 test build (2026-12-10 ~02:55 UTC): lalarp-pr15 @ 401f0218 (local branch local/pr15-with-pr11, not pushed) = LaLarp PR 15
#   (4d5fd34c: PR 14 + MVFG frame generator back, even pacing; off unless chosen in the layer's menu) merged with PR 11.
#   larp.exe = larp.exe.pr15. Settings unchanged from the PR 14 run (reverb fix off, async submit off so the split runs).
#   Back to PR 14: see backups/pre-pr15-2026-12-10/RESTORE.txt (script: .bak14).
# PR 14 test build (2026-12-10 ~02:25 UTC): lalarp-pr14 @ 7785a687 (local branch local/pr14-with-pr11, not pushed) = LaLarp PR 14
#   (1c3f641e: PR 13 + denormal flush LARP_DENORMALS + send-as-prepared LARP_SEND_AS_PREPARED) merged with PR 11. larp.exe = larp.exe.pr14.
#   LARP_DSP_OVERLAP_SAVE=0 (2026-12-10): PR 13's reverb fix #5131 off, suspected of new crackling in dialogue.
#   LARP_ASYNC_SUBMIT=0 (2026-12-10 ~02:20 UTC) so PR 14's send-as-prepared split runs; with async submit on it does not.
#   Back to async submit: cp play-lalarp.sh.bak13 play-lalarp.sh
#   Back to PR 13: see backups/pre-pr14-2026-12-10/RESTORE.txt (script: .bak12).
# PR 13 test build (2026-12-10 ~00:45 UTC): lalarp-pr13 @ 3d3e8373 (local branch local/pr13-with-pr11, not pushed) = LaLarp PR 13
#   (5621247f, holds PRs 8, 9, 10, 12) merged with PR 11 (7499c628: FSR frame-gen Windows 11 fix + #4434 shader dedup), clean merge.
#   larp.exe = larp.exe.pr13. Launch uses lalarp-pr13's larp.sh (PR 11's plus PR 12's keep-screen-awake). Shader cache rebuilds once
#   (translator changed in PR 12). Back to PR 11: see backups/pre-pr13-2026-12-10/RESTORE.txt (script: .bak11).
# PR 11 test build (2026-12-10 ~00:10 UTC): lalarp-pr11 @ 7499c628 = LaLarp PR 11 head (already holds PRs 8, 9, 10) + FSR frame-gen
#   Windows 11 fix (e34fe0c) and pipeline-worker shader dedup (larpcity #4434). larp.exe = larp.exe.pr11. Launch now uses PR 11's larp.sh,
#   which tells larp.exe (only) it runs on Windows 11 the first time (WIN11=0 in the conf skips that).
#   Back to PR 10: see backups/pre-pr11-2026-12-10/RESTORE.txt. Previous script: play-lalarp.sh.bak10.
# PR 10 test build (2026-12-09 ~05:00 UTC): lalarp-pr10 @ 5ff7c4b = PR 10 (shader translator speedup, larpcity #1769 + #2233) on PR 9 + PR 8, larp.exe = larp.exe.pr10.
#   Offline translate of shaders.rpf (wave64): all 25,692 emitted shaders byte-identical to PR 9's. Shader cache rebuilds once on first start.
#   Back to PR 9: cp larp.exe.pr9 larp.exe (see backups/pre-pr10-2026-12-09/RESTORE.txt). Previous script: play-lalarp.sh.bak9.
# PR 9 test build (2026-12-09 ~04:30 UTC): lalarp-pr9 @ f670b83 = PR 9 (mimalloc, descriptor sweep, per-draw trims) + PR 8, larp.exe = larp.exe.pr9.
# Kill switch: add LARP_OPT_SKIP_UNTOUCHED_LISTS=0 to the exec line. Back to PR 8: cp larp.exe.pr8 larp.exe (see backups/pre-pr9-2026-12-09/RESTORE.txt).
# PR 8 test build (2026-12-08 ~21:15 UTC): lalarp-pr8 @ 6a7f1b8 (paint/glass SSR 4x4 fix), larp.exe = larp.exe.pr8. Back to PR 7: cp larp.exe.pr7 larp.exe.
# PR 7 test build (2026-12-08 ~15:50 UTC): lalarp-pr7 @ 8cb7002 (SSR 4x4 fix + water shader 5e7cd6d3557a6c35), installed as larp.exe (= larp.exe.pr7)
# plus shader-replace/5e7cd6d3557a6c35.compute.dxil. Back to step 3b: see backups/pre-pr7-2026-12-08/RESTORE.txt. Scripts/conf unchanged.
# Play LaLarp main (PR 6, 1231251) since 2026-12-08: PRs 4-6 merged into LaLarp main (merge 1231251); the installed exe is
# the step 3b build of e77a9af (local branch step3b in worktree lalarp-4.6), the same tree as 1231251.
# Tested as "step 3b" (2026-12-08 01:05 UTC): the full PR 6 branch at e77a9af = all of 4.6 plus the fix that leaves out 4.6's two new no-live-quads programs under Wine.
# Installed in runtime Larp-amd-pr4 as larp.exe (= larp.exe.step3b); back to step 2: cp larp.exe.step2 larp.exe.
# Conf back on play-amd-pr4.conf (no LARP_NO_LIVE_QUADS override). Step 3a flickered.
# Step 3a (2026-12-08 00:05 UTC): the step 2 exe unchanged, with conf play-step3a.conf, which
# adds 4.6's AMD LARP_NO_LIVE_QUADS list (5 programs) to SWITCHES. Back to step 2: use the play-amd-pr4.conf line below.
# Step 2 (since 2026-12-07 23:37 UTC): step 1 plus the lower-risk half of the 4.6 translator changes
# (decoder fixes, lane-pair group memory, single return block), local branch step2 @ c47bc1e in worktree lalarp-4.6
# (not pushed). Installed in runtime Larp-amd-pr4 as larp.exe (= larp.exe.step2). PR 4, PR 5 and step 1 tested clean.
# Back to step 1: cp larp.exe.step1 larp.exe (shader-replace and larp_pages.so are the same for step 1 and step 2).
# Scripts from worktree lalarp-pr5 @ c354dd4 (adds MESA_SHADER_CACHE_MAX_SIZE=32G over PR 4's larp.sh).
# Back to PR 5: cp larp.exe.pr5 larp.exe and copy shader-replace.pr5/e4a9f58e3acfcf7b.compute.dxil into shader-replace.
# Back to PR 4: cp larp.exe.pr4 larp.exe, restore that same shader-replace.pr5 file (PR 4 = PR 5 set), and use the lalarp-pr4 exec line below.
# The 4.6 build (lalarp-4.6 @ c641928, runtime Larp-amd-4.6, conf play-lalarp-4.6.conf) is left in place, commented below.
# Backup of the previous setup and how to go back: backups/pre-4.6-2026-12-07/RESTORE.txt
# Current best settings from testing (2026-12-07), to be updated after the remaining runs:
#   TRANSFER_QUEUE=1           RADV transfer queue (fewer big stutters, run 011)
#   LARP_RESOLUTION=2560x1440  output at the monitor's size instead of 4K (run 013)
#   LARP_FRAME_RATE=60         cap 60 (only 30, 40 or 60 are accepted)
#   LARP_UPSCALER=fsr LARP_UPSCALER_SCALE=1.0  native 1440p render, FSR only as anti-aliasing (2026-12-09; was 0.667 FSR Quality, see .bak6). "off" is NOT native: it uses the title's own 2/3-size upscaler.
#   LARP_ASYNC_SUBMIT=1        background submission (new in 7f3d7ee, opt-in)
# MangoHud on screen (top right, compact, no logging); larp's own panel stays off (F9 shows it).
export MANGOHUD=1
export MANGOHUD_CONFIG="position=top-right,hud_compact,font_size=20,background_alpha=0.4,fps,frametime,frame_timing,gpu_stats,gpu_temp,vram,cpu_stats,cpu_temp,ram,toggle_hud=Shift_R+F12"
export LARP_CONF="$HOME/.local/share/larp-proton/play-amd-pr4.conf"
# Discord Rich Presence mod (2026-12-09): discord_rpc.dll in the prefix's %LOCALAPPDATA%\larp\mods, built from
# mods/discord_rpc (build-linux.sh). Reaches Linux Discord through rpc-bridge, installed as a Wine service in the prefix.
# Off: comment this line out (the mod does nothing without it) or delete the DLL. Previous script: play-lalarp.sh.bak7.
#export RPC_APP_ID=<your Discord application id>
#export LARP_CONF="$HOME/.local/share/larp-proton/play-step3a.conf"
# 4.6 build: swap the LARP_CONF and exec lines with these commented ones.
#export LARP_CONF="$HOME/.local/share/larp-proton/play-lalarp-4.6.conf"
#exec "$HOME/Projects/LarpPatched/lalarp-4.6/scripts/linux/larp.sh" play \
#exec "$HOME/Projects/LarpPatched/lalarp-pr4/scripts/linux/larp.sh" play \
#exec "$HOME/Projects/LarpPatched/lalarp-pr5/scripts/linux/larp.sh" play \
#exec "$HOME/Projects/LarpPatched/lalarp-pr11/scripts/linux/larp.sh" play \
#exec "$HOME/Projects/LarpPatched/lalarp-pr13/scripts/linux/larp.sh" play \
#exec "$HOME/Projects/LarpPatched/lalarp-pr14/scripts/linux/larp.sh" play \
#exec "$HOME/Projects/LarpPatched/lalarp-pr15/scripts/linux/larp.sh" play \
#exec "$HOME/Projects/LarpPatched/lalarp-pr16a/scripts/linux/larp.sh" play \
# LARP_COALESCE_TEXTURES=0 (2026-12-10 ~07:00 UTC): one-run test of PR 16's texture-copy batching (hitch suspect); remove after.
#exec "$HOME/Projects/LarpPatched/lalarp-pr16b/scripts/linux/larp.sh" play \
# 2026-12-11: FSR Quality (LARP_UPSCALER_SCALE=0.667). Back to native 1440p: set it to 1.0 (previous script: play-lalarp.sh.bak-native).
# 2026-12-11: local/scan-1211 (face-fix + merged larpcity picks + vodka alias-pool fix; LARP_ALIAS_OVERLAP_LIMIT=0 turns that off).
# Back: maintenance/RESTORE-scan-1211.md
exec "$HOME/Projects/LarpPatched/lalarp-scan/scripts/linux/larp.sh" play \
    TRANSFER_QUEUE=1 LARP_RESOLUTION=2560x1440 LARP_FRAME_RATE=60 \
    LARP_UPSCALER=fsr LARP_UPSCALER_SCALE=1.0 LARP_ASYNC_SUBMIT=0 \
    LARP_DSP_OVERLAP_SAVE=0
