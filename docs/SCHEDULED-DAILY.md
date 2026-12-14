# Scheduled four-game daily batch

This is the supervised entry point for the **05:00 Asia/Shanghai** recurring job:
**明日方舟 MuMu #0 → 少女前线2 MuMu #1 → 终末地 CloudWeb 和蓝色星原 CloudShell 并行**.
It does not replace the per-game MAA adapters or send chat messages. Use the same
explicit existing `MAA_RUNTIME_ROOT` and reviewed local `MAA_CONFIG_DIR` throughout.
The ordered route and maximum three attempts are in `config.example/scheduled-daily.json`.

## Route selection and cloud supervision

1. Start with `python -X utf8 scripts/scheduled_daily.py next`. For `ready`,
   supervise the returned game. Once both MuMu results have been delivered, new
   batches select both ready cloud games together. On `parallel_ready`, the
   caller owns both plans in `games`. Run their authorized stages in separate
   processes concurrently. Keep one input controller per game and review each
   game's fresh frame and ledger before its next stage. Use the verified
   CloudWeb and AZP windows, including for background input. A stage requiring
   an exclusive desktop (such as the Valley overflow checkout) can finish after
   the other client exits. If just one cloud route is ready, run it normally.
   `preflight` previews this selection. Only `next` or `wait` reserves it.
2. MuMu checks its configured instance and serial, using ADB for a running
   Android guest. Each cloud game checks its own CloudShell and needs a readable
   client frame to reuse it. Both cloud routes accept a verified original desktop. With the local
   `cloud_desktop` profile set to `verified-rdp`, a locked console, a locked
   RDP session or a disconnected original session can launch under the same
   user after the shell and session checks. Do not start a second shell when
   an existing window cannot produce a frame. A cloud game that cannot proceed is listed in `waiting` while the
   batch checks the other games. Reconcile existing game receipts before acting
   on a reselected game. STOP and active automation workers still take precedence.
3. If `next` returns `waiting` with no eligible game, run
   `python -X utf8 scripts/scheduled_daily.py wait` in the same runtime. It polls
   for a ready route, releases the batch lock between checks, and stops on STOP
   or at the game-day boundary. Desktop readiness checks do not consume gameplay
   attempts. A repeat call during a reserved cloud pair returns
   `parallel_in_progress`. Check the original workers and each remaining
   game's receipts before resuming interrupted supervision. Keep an explicit
   exploration pause in place when using Blue's scoped daily option.
   Pass the same profile to the AZP runner. For a cold daily start, include
   `--start` on the first authorized stage. Wait for a readable window and
   actual game recognition before continuing. A lock alone does not require
   reconnecting. If the waiting process itself is in a different user session,
   rerun `next` from the restored desktop with the same runtime and config.
4. Capture progress, remaining resource and reward dispositions before exiting.
   Use the selected game's verified cleanup. To close a reviewed idle client,
   use its own receipt and call
   `python -X utf8 scripts/scheduled_daily.py close-idle --game GAME --receipt REVIEW --reviewed-idle --execute`.
   For MuMu use the sealed `mumu_guest.py` probe from the same focused game and VM.
   For a cloud adapter use its current idle screenshot PNG. Endfield uses the
   existing CloudWeb close. After egg hunting, Blue's reviewed close returns to
   the 森彩灵蝶 boss teleport in 新芽山谷, applies the highest unlocked difficulty for
   that map, verifies the landing and difficulty, then closes the bound CloudShell.
   For a scheduled run authorized only to close the idle Blue window, add
   `--window-only` to `close-idle --game azur`. This checks the same PID, current
   frame and pending journal, then closes the window without navigating in game.
   The supervised daily CLI can perform the return and handoff with
   `daily --stage return-morphole --execute --close-on-finish`. An active
   battle, user interaction, pending transaction or rare sighting must be
   reconciled under the target adapter's own rules before cleanup.
5. When the selected client exit is verified, use
   `python -X utf8 scripts/scheduled_daily.py record --game GAME --receipt REPORT --execute`
   with the local review JSON below. Deliver the report, then acknowledge it
   with `python -X utf8 scripts/scheduled_daily.py reported --game GAME --execute`.
   `next` and `wait` return a pending report before selecting another game.
   For a cloud pair, wait for running input workers to yield before coordinator
   cleanup or recording. Each game requires its own exit and evidence. Either
   game can be recorded and acknowledged first. A blocked or partial result
   belongs only to that game. A batch already underway at upgrade keeps its
   original route for that day. Each recorded game is excluded from further selection that game day, even
   when an earlier game was deferred. `status` reads the current journal.

Apply existing resource limits and the three-attempt limit to gameplay. Resolve
ambiguous results before retrying. The Blue manual checklist includes overworld
egg hunting. Record coverage, gaps and confirmed pickups, and report unchecked
areas as pending. See [the offline egg route checklist](AZUR-EGG-ROUTE.md).

## Result table

Use the [five-column checklist](RUNBOOK.md#游戏任务的最终汇报) for every game, including a single request, a blocked start or an interrupted run. Send the table in `report` after recording. If exit is pending, report the actual state directly and leave the journal open. Preserve the original delivery acknowledgement rules.

Include one `checklist` item per reviewed task. Use an empty string for an unused cell. Give each unfinished item a reason. Any outstanding item downgrades a complete review. Older receipts without this array still render from `actions` and `progress`. Preserve all original proof fields. The standalone offline renderer accepts just this array. [Blue's weapon rotation](AZUR.md#武备轮换) and post-claim mutation check use the same daily journal for scheduled and manual runs.

## Review example

Use real in-game evidence: native MAA business-state receipts and current
screenshots. A successful process exit or generic callback is not an in-game
reward receipt. The coordinator validates freshness, shared runtime containment,
proof hashes, and the report contract; it does not OCR or certify the
supervisor's interpretation of arbitrary review artifacts. Never report an
unmeasured value as 0. Use `null` for unknown remaining stamina and
`unknown` for unobserved reward status, omitting that field's evidence.
For a verified X/Y reading, supply both remaining and max; omit max if the current capacity was not readable.
An incomplete reward tier, an unknown result, or unverified stamina cannot be
recorded as a complete daily. Run receipts stay local.

```json
{
  "schema": 1,
  "game": "gf2",
  "game_day": "2026-12-05",
  "reviewed_at": "2026-12-05T05:56:00+08:00",
  "attempts": 1,
  "status": "partial",
  "actions": ["领取邮件", "自主循环结算"],
  "progress": "意趣事件下一档未解锁；日常活跃已领齐",
  "checklist": [
    {"item": "邮件", "detail": "领取免费附件", "completed": "已领取", "unfinished": "", "reason": ""},
    {"item": "自主循环", "detail": "检查意趣事件", "completed": "本轮已结算", "unfinished": "下一档", "reason": "尚未解锁"}
  ],
  "progress_evidence": "evidence/gf2-cycle.json",
  "stamina": {"remaining": 18, "max": 240, "unit": "情报值", "evidence": "evidence/gf2-stamina.png"},
  "activity_rewards": {
    "status": "claimed_all",
    "detail": "80/80，奖励已逐档核实",
    "evidence": "evidence/gf2-daily-active.png"
  }
}
```

Offline tests: `python -m unittest discover -s tests -p test_scheduled_daily.py -v`.
