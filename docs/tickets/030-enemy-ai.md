# 030: Enhance the enemy AI

Status (2026-12-11): open, not started. Requested by the maintainer (2026-12-11); which behaviour to improve first is still to be
decided.

Native build only: the 32-bit source must keep compiling to the original's code, so every change goes behind the
`#if !(defined(_MSC_VER) && !defined(__clang__))` fence (as in `Agent::move_step`).

## Where the battle AI lives (src/game/agent/agent_logic.cpp; state in src/game/agent/ai/agent_ai_game.h `AgentAi`)
| what | function |
|---|---|
| per-agent AI update and movement control | `Agent::update_ai`, `Agent::ai_update_control`, `Agent::ai_idle_tick` |
| what to do next | `Agent::choose_action` |
| whom to fight | `Agent::pick_target`, `Agent::can_target`, `Agent::pick_threat`, `Agent::collect_enemies`, `Agent::update_alarm` |
| where to go | `Agent::set_goal_agent`, `Agent::set_goal_near`, `Agent::goal_near_for_class`, `Agent::plan_path`, `Agent::advance_path` |
| how to attack | `Agent::pick_attack_dir`, `Agent::can_hit`, `Agent::start_attack` |
| ranged | `Agent::fire_check`, `Agent::line_of_sight`, `Agent::update_aim_error`, `Agent::start_shoot` |

## To do
1. Decide the goals with the maintainer.
2. Read the functions above and write down how the original AI decides.
3. Change one behaviour at a time, with a before/after measurement, then a maintainer play-through.

## Constraints
- Agent updates are the main CPU cost in big battles (2,718 agents run at about 10 fps), so measure fps with the Native2000
  module; ticket 012 (threading) covers the same passes.
- A setting for it, if any, goes on the in-game Options screens.

Effort: to be estimated once the goals are set.
