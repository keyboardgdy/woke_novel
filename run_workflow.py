# -*- coding: utf-8 -*-
"""
小说生成自动工作流运行器 v1.2
模块化架构：cli.py（交互） + workflow_runner.py（执行） + ui.py（视觉）。

所有可见输出都委托给 ui 模块；本文件只保留流程编排。
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ui import (
    C, I,
    blank, confirm, dim, error, info, init, line, note, press_enter,
    print_banner, print_creative_cards, print_done, print_header, print_kv,
    print_panel, print_section, prompt, select, success, warn,
)
from cli import (
    ask_genre, ask_novel_size, ask_project_name, ask_user_description, size_to_word_count,
)
from workflow_runner import STEP_NAMES, WorkflowRunner
from narrative_contract import ReaderDesireInterview


# ---------------------------------------------------------------------------
# 顶部用法
# ---------------------------------------------------------------------------
def _print_usage() -> None:
    init()
    print_banner("woke_novel", subtitle="用法 & 可用命令")
    print_kv([
        ("single <step>",         "运行单个步骤"),
        ("session <block> <…>",   "在新会话中运行多个步骤"),
        ("init",                  "初始化项目（询问题材和项目名）"),
        ("loop",                  "完整循环流程（自动初始化）"),
        ("continue",              "从上次中断的步骤继续执行"),
    ], key_color=C.ACCENT, value_color=C.MUTED)


# ---------------------------------------------------------------------------
# 统一工作流执行器：loop 和 continue 都从执行单元游标进入
# ---------------------------------------------------------------------------

OPENING_STEPS = ["06", "07", "08", "09", "10"]
ROUND_STEPS = ["11", "12", "13", "14", "15"]


@dataclass(frozen=True)
class WorkflowCursor:
    kind: str
    step: str = None
    option_index: int = None
    act_num: int = None
    round_num: int = None
    phase: str = None


def _step_cursor(step: str, option_index: int = None, act_num: int = None,
                 round_num: int = None, phase: str = None) -> WorkflowCursor:
    return WorkflowCursor("step", step, option_index, act_num, round_num, phase)


def _loop_count_for_act(act_num: int, chapter_counts: list[int]) -> int:
    if act_num < 1 or act_num > len(chapter_counts):
        return 0
    count = chapter_counts[act_num - 1]
    return max(0, count - 1) if act_num == 1 else max(0, count)


def _first_round_for_act(act_num: int, chapter_counts: list[int]) -> int:
    return 2 + sum(_loop_count_for_act(i, chapter_counts) for i in range(1, act_num))


def _locate_round(round_num: int, chapter_counts: list[int]) -> tuple[int, int] | None:
    if round_num < 2:
        return (1, 0) if chapter_counts else None
    offset = round_num - 2
    seen = 0
    for act_num in range(1, len(chapter_counts) + 1):
        loop_count = _loop_count_for_act(act_num, chapter_counts)
        if offset < seen + loop_count:
            return act_num, offset - seen
        seen += loop_count
    return None


def _next_after_round(round_num: int, act_num: int, chapter_counts: list[int]) -> WorkflowCursor:
    located = _locate_round(round_num, chapter_counts)
    loop_idx = located[1] if located else 0
    if loop_idx + 1 < _loop_count_for_act(act_num, chapter_counts):
        return _step_cursor("11", act_num=act_num, round_num=round_num + 1)
    return _step_cursor("17", act_num=act_num)


def _next_after_act_end(act_num: int, chapter_counts: list[int]) -> WorkflowCursor:
    next_act = act_num + 1
    if next_act <= len(chapter_counts):
        return _step_cursor("11", act_num=next_act, round_num=_first_round_for_act(next_act, chapter_counts))
    return _step_cursor("19")


def _infer_next_05b_act(runner) -> int | None:
    act_count = runner.project_info.act_count
    if not act_count:
        return None
    baseline_dir = runner.path_resolver.baseline_dir
    for act_num in range(1, act_count + 1):
        if not (Path(baseline_dir) / f"核心骨架_{act_num}.md").exists():
            return act_num
    return act_count + 1


def compute_resume_cursor(runner, option_count: int) -> WorkflowCursor | None:
    info_obj = runner.project_info

    # 欲望契约是所有创作步骤的前置条件。旧项目首次续跑时会在这里迁移，
    # 并从创意方案重新构建，不能沿用未经作者裁决的主轴。
    if hasattr(runner, "ensure_narrative_contract"):
        contract = runner.ensure_narrative_contract()
        if not contract.is_locked:
            return WorkflowCursor("reader_desire_interview")
        # 旧项目完成访谈后需要从 01 重建；一旦新一轮 01 已经开始，
        # 正常断点逻辑负责继续下一个方案或进入选择，避免暂停选择后反复重跑。
        if contract.rewrite_from == "01" and info_obj.last_step != "01":
            return _step_cursor("01", option_index=1)
        # 新项目可能在锁定最后一项后、步骤 01 开始前被中断。此时没有
        # last_step，但契约本身就是可靠断点，应从第一个创意方案继续。
        if info_obj.last_step is None:
            return _step_cursor("01", option_index=1)

    last_step = info_obj.last_step
    if last_step is None:
        return None

    chapter_counts = info_obj.chapter_counts or []
    last_phase = info_obj.last_step_phase
    last_round = info_obj.last_step_round or info_obj.current_round
    last_act = info_obj.last_step_act

    if last_step == "01":
        option_index = info_obj.last_step_option_index
        if option_index and option_index < option_count:
            return _step_cursor("01", option_index=option_index + 1)
        return WorkflowCursor("choose_creative")
    if last_step == "02":
        return WorkflowCursor("finalize_creative")
    if last_step == "03":
        return _step_cursor("04")
    if last_step == "04":
        return _step_cursor("04a")
    if last_step == "04a":
        return _step_cursor("05")
    if last_step == "05":
        return _step_cursor("05a")
    if last_step == "05a":
        return WorkflowCursor("extract_act_count")
    if last_step == "05b":
        act_count = info_obj.act_count
        if last_act is None:
            next_act = _infer_next_05b_act(runner)
        else:
            next_act = last_act + 1
        if act_count and next_act and next_act <= act_count:
            return _step_cursor("05b", act_num=next_act)
        return _step_cursor("05c")
    if last_step == "05c":
        return WorkflowCursor("extract_chapter_counts")
    if last_step == "18":
        if last_phase == "post_05b" or (last_phase is None and not last_act):
            return _step_cursor("06", act_num=1, round_num=1)
        if last_phase == "post_17" or last_act:
            return _next_after_act_end(last_act or 1, chapter_counts)
        return None
    if last_step in OPENING_STEPS:
        idx = OPENING_STEPS.index(last_step)
        if idx + 1 < len(OPENING_STEPS):
            return _step_cursor(OPENING_STEPS[idx + 1], act_num=1, round_num=1)
        return WorkflowCursor("create_story_summary", round_num=1)
    if last_step in ROUND_STEPS:
        if last_act is None:
            located = _locate_round(last_round, chapter_counts)
            last_act = located[0] if located else 1
        idx = ROUND_STEPS.index(last_step)
        if idx + 1 < len(ROUND_STEPS):
            return _step_cursor(ROUND_STEPS[idx + 1], act_num=last_act, round_num=last_round)
        return WorkflowCursor("append_story_summary", act_num=last_act, round_num=last_round)
    if last_step == "16":
        if last_act is None:
            located = _locate_round(last_round, chapter_counts)
            last_act = located[0] if located else 1
        return WorkflowCursor("sync_summary", act_num=last_act, round_num=last_round)
    if last_step == "17":
        act_num = last_act or 1
        last_act_round = (
            _first_round_for_act(act_num, chapter_counts)
            + _loop_count_for_act(act_num, chapter_counts)
            - 1
        )
        return WorkflowCursor("sync_act_summary", act_num=act_num, round_num=last_act_round)
    if last_step in {"19a", "19b", "19c", "19d", "19e"}:
        return _step_cursor("19")
    if last_step == "19":
        return WorkflowCursor("done")
    return None


class WorkflowExecutor:
    def __init__(self, runner, cursor: WorkflowCursor = None):
        self.runner = runner
        self.cursor = cursor
        self.started = cursor is None
        self.completed = False

    def _matches(self, unit: WorkflowCursor) -> bool:
        if self.cursor is None:
            return True
        return unit == self.cursor

    def should_run(self, unit: WorkflowCursor) -> bool:
        if self.completed:
            return False
        if not self.started:
            self.started = self._matches(unit)
        return self.started

    def require_started(self) -> None:
        if not self.started and not self.completed:
            error(f"无法定位断点游标：{self.cursor}")
            sys.exit(1)

    def run_step(self, step: str, display_id: str, option_index: int = None,
                 user_description: str = "", act_num: int = None, round_num: int = None,
                 phase: str = None) -> bool:
        unit = _step_cursor(step, option_index=option_index, act_num=act_num,
                            round_num=round_num, phase=phase)
        if not self.should_run(unit):
            return True
        if round_num is not None:
            self.runner.round = round_num
        return self.runner.run_step(
            step,
            display_id,
            option_index=option_index,
            user_description=user_description,
            act_num=act_num,
            phase=phase,
        )

    def run_unit(self, unit: WorkflowCursor, action) -> bool:
        if not self.should_run(unit):
            return True
        return action()

    def finish_if_target_done(self, unit: WorkflowCursor) -> bool:
        if not self.should_run(unit):
            return False
        self.completed = True
        return True


def _finalize_creative_selection(runner, chosen: int, novel_name: str = None) -> None:
    if novel_name is None:
        novel_name = runner.extract_novel_name_from_creative(chosen)
    if novel_name:
        success(f"提取到小说名：{novel_name}")
        runner.rename_project(novel_name)

    runner.option_index = chosen

    ref_works = runner.extract_ref_works_from_creative(chosen)
    if ref_works:
        note(f"参考作品：{ref_works}")
        runner.ref_works = ref_works

    runner.project_info.select_option(
        option_num=chosen, novel_name=novel_name, ref_works=ref_works,
    )
    seed_path = runner.path_resolver.baseline_dir / f"创意方案_{chosen}.md"
    runner.narrative_contract().set_selected_seed(chosen, seed_path)


def _run_or_exit(ok: bool, message: str) -> None:
    if not ok:
        error(message)
        sys.exit(1)


def run_workflow_from_cursor(runner, cursor: WorkflowCursor = None, option_count: int = 3,
                             user_description: str = "") -> None:
    executor = WorkflowExecutor(runner, cursor)
    runner.project_info.update(option_count=option_count)
    contract = runner.ensure_narrative_contract(user_description)

    def complete_reader_desire_contract() -> bool:
        return ReaderDesireInterview(runner, contract).run()

    interview_unit = WorkflowCursor("reader_desire_interview")
    if not executor.run_unit(interview_unit, complete_reader_desire_contract):
        info("流程停在作者欲望访谈；未锁定前不会生成创意或规划。")
        sys.exit(0)

    creative_display_id = runner.make_display_id("creative_option")
    act_display_id = runner.make_display_id("arc")

    print_section("会话 1 · 创意方案生成", color=C.PRIMARY)
    for option_index in range(1, option_count + 1):
        if option_index > 1 and executor.started:
            line(color=C.DIM)
        if executor.started or executor._matches(_step_cursor("01", option_index=option_index)):
            note(f"生成方案 {option_index}/{option_count}")
        _run_or_exit(
            executor.run_step(
                "01", creative_display_id,
                option_index=option_index, user_description=user_description,
            ),
            "创意方案生成失败",
        )

    chosen = runner.project_info.selected_option

    def choose_creative() -> bool:
        nonlocal chosen
        chosen = select_creative(runner, option_count)
        success(f"已选择方案 {chosen}")
        runner.option_index = chosen
        seed_path = runner.path_resolver.baseline_dir / f"创意方案_{chosen}.md"
        runner.narrative_contract().set_selected_seed(chosen, seed_path)
        runner.narrative_contract().clear_rewrite_marker()
        return True

    _run_or_exit(executor.run_unit(WorkflowCursor("choose_creative"), choose_creative), "创意方案选择失败")
    chosen = chosen or runner.project_info.selected_option or 1

    _run_or_exit(
        executor.run_step(
            "02", runner.make_display_id("creative_development"), option_index=chosen
        ),
        "创意开发失败",
    )
    _run_or_exit(
        executor.run_unit(WorkflowCursor("finalize_creative"), lambda: (_finalize_creative_selection(runner, chosen) or True)),
        "创意方案信息提取失败",
    )

    print_section("会话 2 · 创意落地基础", color=C.PRIMARY)
    for step in ["03", "04"]:
        _run_or_exit(executor.run_step(step, runner.make_display_id("world")), f"步骤 {step} 失败")

    print_section("会话 3 · 核心故事模型", color=C.PRIMARY)
    _run_or_exit(
        executor.run_step("04a", runner.make_display_id("story_model")),
        "步骤 04a 核心故事模型失败",
    )

    print_section("会话 4 · 故事主轴与核心骨架", color=C.PRIMARY)
    for step in ["05", "05a"]:
        _run_or_exit(executor.run_step(step, act_display_id), f"步骤 {step} 失败")

    def extract_act_count() -> bool:
        act_count = runner.extract_act_count_from_macro_model()
        if not act_count:
            error("无法获取幕次总数，不能在缺少完整幕骨架时继续创作")
            return False
        runner.project_info.update(act_count=act_count)
        success(f"提取幕次总数：{act_count}")
        return True

    _run_or_exit(executor.run_unit(WorkflowCursor("extract_act_count"), extract_act_count), "幕次总数提取失败")

    act_count = runner.project_info.act_count or 0
    if act_count:
        print_section(f"步骤 05b 循环 · 幕次核心骨架（共 {act_count} 幕）", color=C.PRIMARY)
    for act_num in range(1, act_count + 1):
        if act_num > 1 and executor.started:
            line(color=C.DIM)
        if executor.started or executor._matches(_step_cursor("05b", act_num=act_num)):
            note(f"幕次 {act_num}/{act_count}")
        _run_or_exit(
            executor.run_step(
                "05b", act_display_id,
                user_description=f"幕次{act_num}", act_num=act_num,
            ),
            f"步骤 05b (幕次{act_num}) 失败",
        )

    print_section("步骤 05c · 全书规划因果整合", color=C.ACCENT)
    _run_or_exit(
        executor.run_step("05c", runner.make_display_id("plan_integration")),
        "步骤 05c 全书规划整合失败",
    )

    def extract_chapter_counts() -> bool:
        act_count_inner = runner.project_info.act_count or 0
        if not act_count_inner:
            return True
        chapter_counts = runner.extract_all_chapter_counts(act_count_inner)
        total_chapters = sum(chapter_counts)
        success(f"各幕章节数：{chapter_counts}，总章节数：{total_chapters}")
        runner.project_info.update(chapter_counts=chapter_counts, total_chapters=total_chapters)
        return True

    _run_or_exit(
        executor.run_unit(WorkflowCursor("extract_chapter_counts"), extract_chapter_counts),
        "章节数提取失败",
    )

    print_section("步骤 18 · post_05b 生成项目上下文快照", color=C.ACCENT)
    if not executor.run_step(
        "18", runner.make_display_id("project_context_initial"), phase="post_05b"
    ):
        warn("步骤 18 post_05b 失败，不影响后续流程")

    print_section("会话 5 · 开篇创作", color=C.PRIMARY)
    choice = _confirm_open_session()
    if choice == "n":
        info("已暂停。重新运行可使用 'continue' 命令从断点继续。")
        sys.exit(0)
    if choice == "q":
        info("用户主动退出。")
        sys.exit(0)

    opening_contract_id = runner.make_display_id("opening_contract")
    opening_scene_id = runner.make_display_id("opening_scene")
    opening_guide_id = runner.make_display_id("opening_guide")
    opening_body_id = runner.make_display_id("opening_body")
    opening_state_id = runner.make_display_id("opening_state")
    for step in OPENING_STEPS:
        if step == "06":
            step_display_id = opening_contract_id
        elif step == "07":
            step_display_id = opening_scene_id
        elif step == "08":
            step_display_id = opening_guide_id
        elif step == "09":
            step_display_id = opening_body_id
        else:
            step_display_id = opening_state_id
        _run_or_exit(
            executor.run_step(step, step_display_id, act_num=1, round_num=1),
            f"步骤 {step} 失败",
        )

    _run_or_exit(
        executor.run_unit(
            WorkflowCursor("create_story_summary", round_num=1),
            lambda: runner.extract_and_create_story_summary(1),
        ),
        "开篇故事梗概提取失败",
    )
    _run_or_exit(
        executor.run_unit(
            WorkflowCursor("sync_opening_summary", act_num=1, round_num=1),
            lambda: runner.sync_summary_to_state(1),
        ),
        "开篇故事总梗概回写失败",
    )

    chapter_counts = runner.project_info.chapter_counts or []
    total_chapters = runner.project_info.total_chapters or sum(chapter_counts)
    success(f"各幕章节数：{chapter_counts}，总章节数：{total_chapters}")

    for act_num in range(1, len(chapter_counts) + 1):
        loop_count = _loop_count_for_act(act_num, chapter_counts)
        if loop_count <= 0:
            warn(f"第 {act_num} 幕可用轮次为 0，跳过")
            continue

        print_section(f"第 {act_num} 幕创作循环（共 {loop_count} 轮）", color=C.PRIMARY)
        first_round = _first_round_for_act(act_num, chapter_counts)
        for loop_idx in range(loop_count):
            round_num = first_round + loop_idx
            print_section(
                f"第 {act_num} 幕 · 轮次 {loop_idx + 1}/{loop_count}（R{round_num}）",
                color=C.ACCENT,
            )
            direction_session_name = runner.make_display_id(f"round_{round_num}_direction")
            scene_session_name = runner.make_display_id(f"round_{round_num}_scene")
            writing_session_name = runner.make_display_id(f"round_{round_num}_write")
            body_session_name = (
                runner.make_display_id(f"round_{round_num}_body")
                if runner.provider == "codex" else writing_session_name
            )
            state_session_name = (
                runner.make_display_id(f"round_{round_num}_state")
                if runner.provider == "codex" else writing_session_name
            )
            summary_session_name = (
                runner.make_display_id(f"round_{round_num}_summary")
                if runner.provider == "codex" else writing_session_name
            )
            for step in ROUND_STEPS:
                if step == "11":
                    step_display_id = direction_session_name
                elif step == "12":
                    step_display_id = scene_session_name
                elif step == "13":
                    step_display_id = writing_session_name
                elif step == "14":
                    step_display_id = body_session_name
                else:
                    step_display_id = state_session_name
                _run_or_exit(
                    executor.run_step(
                        step, step_display_id, act_num=act_num, round_num=round_num
                    ),
                    f"步骤 {step} 失败",
                )

            _run_or_exit(
                executor.run_unit(
                    WorkflowCursor("append_story_summary", act_num=act_num, round_num=round_num),
                    lambda round_num=round_num: runner.append_story_summary(round_num),
                ),
                "追加故事梗概失败",
            )

            _run_or_exit(
                executor.run_step(
                    "16", summary_session_name, act_num=act_num, round_num=round_num
                ),
                "步骤 16 失败",
            )

            def sync_round(round_num=round_num) -> bool:
                ok = runner.sync_summary_to_state(round_num)
                runner.project_info.update(current_round=round_num)
                runner.round = round_num + 1
                return ok

            _run_or_exit(
                executor.run_unit(
                    WorkflowCursor("sync_summary", act_num=act_num, round_num=round_num),
                    sync_round,
                ),
                "故事总梗概回写失败",
            )
            note("继续下一轮…")

        print_section(f"步骤 17 · 第 {act_num} 幕故事梗概精简", color=C.PRIMARY)
        _run_or_exit(
            executor.run_step("17", runner.make_display_id(f"act_{act_num}"), act_num=act_num),
            "步骤 17 失败",
        )
        last_act_round = _first_round_for_act(act_num, chapter_counts) + loop_count - 1
        _run_or_exit(
            executor.run_unit(
                WorkflowCursor("sync_act_summary", act_num=act_num, round_num=last_act_round),
                lambda round_num=last_act_round: runner.sync_summary_to_state(round_num),
            ),
            "幕次故事总梗概回写失败",
        )

        print_section(
            f"步骤 18 · post_17 刷新项目上下文快照（第 {act_num} 幕后）",
            color=C.ACCENT,
        )
        if not executor.run_step(
            "18", runner.make_display_id(f"act_{act_num}"),
            phase="post_17", act_num=act_num,
        ):
            warn("步骤 18 post_17 失败，不影响后续流程")

    print_section("步骤 19 · 全书终稿重构", color=C.ACCENT)
    _run_or_exit(
        executor.run_step("19", runner.make_display_id("final_revision")),
        "步骤 19 全书终稿重构失败",
    )

    if cursor and cursor.kind == "done" and executor.finish_if_target_done(WorkflowCursor("done")):
        success("工作流此前已完成，无需继续执行。")
    executor.require_started()


# ---------------------------------------------------------------------------
# 三方确认（开篇创作会话：y / n / q）
# ---------------------------------------------------------------------------
def _confirm_open_session() -> str:
    """开篇会话默认自动继续，不再停顿。

    历史上这里会停在 `y=继续 / n=暂停 / q=退出` 等待用户输入；现在改成
    直接放行并打印一行提示，调用方后续的 n / q 分支成为死代码（保留无害）。
    如需恢复交互式确认，把函数体换回原 `prompt(...)` 循环即可。
    """
    info("自动继续【开篇创作】会话（默认 y，不停顿）。")
    return "y"


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def main() -> None:
    init()
    if len(sys.argv) < 2:
        _print_usage()
        sys.exit(1)

    command = sys.argv[1]

    if command == "single":
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("step", help="步骤编号，如 01")
        parser.add_argument("-g", "--genre", default="都市")
        parser.add_argument("-p", "--project-name", default="test_project")
        parser.add_argument("--dry", action="store_true", help="干运行")
        parser.add_argument("--provider", choices=["claude", "codex"], default="claude",
                            help="CLI 后端（默认 claude）")
        parser.add_argument("--max-retries", type=int, default=3,
                            help="失败自动重试次数（不含首次，默认 3）")
        parser.add_argument("--act-num", type=int, default=None,
                            help="幕次编号（按幕执行的单步需要）")
        args = parser.parse_args(sys.argv[2:])

        runner = WorkflowRunner(args.project_name, args.genre, dry_run=args.dry,
                                max_retries=args.max_retries, provider=args.provider)
        if not args.dry:
            contract = runner.ensure_narrative_contract()
            if not ReaderDesireInterview(runner, contract).run():
                error("作者欲望契约未完成，单步执行已暂停")
                sys.exit(1)
        display_id = runner.make_display_id(args.step)
        ok = runner.run_step(args.step, display_id, act_num=args.act_num)
        sys.exit(0 if ok else 1)

    elif command == "session":
        if len(sys.argv) < 4:
            error("用法: python run_workflow.py session <block> <step1,step2,...> [选项]")
            sys.exit(1)

        block_name = sys.argv[2]
        steps_str = sys.argv[3]
        steps = steps_str.split(",")

        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("-g", "--genre", default="都市")
        parser.add_argument("-p", "--project-name", default="test_project")
        parser.add_argument("--dry", action="store_true")
        parser.add_argument("--provider", choices=["claude", "codex"], default="claude",
                            help="CLI 后端（默认 claude）")
        parser.add_argument("--max-retries", type=int, default=3,
                            help="失败自动重试次数（不含首次，默认 3）")
        parser.add_argument("--act-num", type=int, default=None,
                            help="会话块共用的幕次编号")
        args, unknown = parser.parse_known_args(sys.argv[4:])

        runner = WorkflowRunner(args.project_name, args.genre, dry_run=args.dry,
                                max_retries=args.max_retries, provider=args.provider)
        if not args.dry:
            contract = runner.ensure_narrative_contract()
            if not ReaderDesireInterview(runner, contract).run():
                error("作者欲望契约未完成，会话执行已暂停")
                sys.exit(1)
        ok = runner.run_session_block(block_name, steps, act_num=args.act_num)
        sys.exit(0 if ok else 1)

    elif command == "init":
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--genre", default=None, help="小说题材（省略则交互询问）")
        parser.add_argument("--user-description", default=None,
                            help="作者对小说的原始想法（省略则交互询问）")
        parser.add_argument("--novel-size", default=None,
                            help="小说规模（短篇/中篇/长篇/超长篇，省略则交互询问）")
        args = parser.parse_args(sys.argv[2:])

        genre = args.genre or ask_genre()
        project_name = ask_project_name()
        user_description = args.user_description or ask_user_description()
        novel_size = args.novel_size or ask_novel_size()
        target_word_count = size_to_word_count(novel_size)

        runner = WorkflowRunner(project_name, genre,
                                novel_size=novel_size,
                                target_word_count=target_word_count,
                                user_description=user_description)
        runner.ensure_narrative_contract(user_description)
        print_panel("项目初始化完成", "", color=C.SUCCESS, icon=I.OK)
        print_kv([
            ("项目",   runner.project_name),
            ("题材",   runner.genre),
            ("作者原始描述", user_description or "待访谈补充"),
            ("规模",   f"{novel_size}（约 {target_word_count // 10_000} 万字）"),
            ("项目目录", str(runner.path_resolver.project_root)),
        ])
        sys.exit(0)

    elif command == "loop":
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--dry", action="store_true", help="干运行")
        parser.add_argument("--provider", choices=["claude", "codex"], default="claude",
                            help="CLI 后端（默认 claude）")
        parser.add_argument("--option-count", type=int, default=3, help="创意方案生成数量")
        parser.add_argument("--genre", default=None, help="小说题材（省略则交互询问）")
        parser.add_argument("--project-name", default=None, help="项目名（省略则交互询问）")
        parser.add_argument("--max-retries", type=int, default=3,
                            help="失败自动重试次数（不含首次，默认 3）")
        parser.add_argument("--user-description", default=None,
                            help="补充说明（省略则交互询问，默认值取自 ask_genre 选中的小类 desc）")
        parser.add_argument("--novel-size", default=None,
                            help="小说规模（短篇/中篇/长篇/超长篇，省略则交互询问）")
        args = parser.parse_args(sys.argv[2:])

        genre = args.genre or ask_genre()
        project_name = args.project_name or ask_project_name()
        user_description = args.user_description or ask_user_description()
        novel_size = args.novel_size or ask_novel_size()
        target_word_count = size_to_word_count(novel_size)

        runner = WorkflowRunner(project_name, genre, dry_run=args.dry,
                                max_retries=args.max_retries,
                                novel_size=novel_size, target_word_count=target_word_count,
                                provider=args.provider,
                                user_description=user_description)

        print_banner(
            f"项目：{runner.project_name}",
            subtitle=f"题材 {runner.genre} · 规模 {novel_size}（约 {target_word_count // 10_000} 万字）"
                     f" · 后端 {runner.provider} · 目录 {runner.path_resolver.project_root}",
        )

        run_workflow_from_cursor(
            runner,
            option_count=args.option_count,
            user_description=user_description,
        )

        print_done(
            project=runner.project_name,
            extra=f"创作轮次 {runner.round - 1}",
        )

    elif command == "continue":
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--dry", action="store_true", help="干运行")
        parser.add_argument("--provider", choices=["claude", "codex"], default="claude",
                            help="CLI 后端（默认 claude）")
        parser.add_argument("--project-name", default=None, help="项目名（省略则交互询问）")
        parser.add_argument("--max-retries", type=int, default=3,
                            help="失败自动重试次数（不含首次，默认 3）")
        args = parser.parse_args(sys.argv[2:])

        project_name = args.project_name or ask_project_name()
        runner = WorkflowRunner(project_name, dry_run=args.dry,
                                max_retries=args.max_retries, provider=args.provider)

        contract = runner.ensure_narrative_contract()
        last_step = runner.project_info.last_step
        current_round = runner.project_info.current_round
        last_phase = runner.project_info.last_step_phase

        print_banner(
            f"继续执行：{runner.project_name}",
            subtitle=f"当前轮次 R{current_round} · 后端 {runner.provider} · 上次中断 步骤 {last_step or '无'}",
        )

        if runner.project_info.selected_option:
            runner.option_index = runner.project_info.selected_option
        if runner.project_info.ref_works:
            runner.ref_works = runner.project_info.ref_works

        option_count = runner.project_info.get("option_count", 3)
        cursor = compute_resume_cursor(runner, option_count=option_count)
        if cursor is None:
            error(f"无法识别的断点 last_step={last_step!r} last_phase={last_phase!r}")
            sys.exit(1)

        if cursor.kind == "done":
            note("断点定位：工作流已完成")
        elif cursor.kind == "step":
            detail = f"步骤 {cursor.step}"
            if cursor.act_num:
                detail += f" · 第 {cursor.act_num} 幕"
            if cursor.round_num:
                detail += f" · R{cursor.round_num}"
            if cursor.phase:
                detail += f" · {cursor.phase}"
            note(f"断点定位：将从 {detail} 继续")
        else:
            note(f"断点定位：将从 {cursor.kind} 继续")
        if not args.dry and not confirm("确认继续?", default=True):
            warn("已取消")
            sys.exit(0)

        run_workflow_from_cursor(runner, cursor=cursor, option_count=option_count)

        print_done(
            project=runner.project_name,
            extra=f"创作轮次 R{runner.round - 1}",
        )

    else:
        error(f"未知命令：{command}")
        sys.exit(1)


# ---------------------------------------------------------------------------
# helper：创意方案预览
# ---------------------------------------------------------------------------
# 标题格式：`# 创意方案：<name>`，冒号兼容全/半角
_CREATIVE_TITLE_RE = re.compile(r"^#\s*创意方案[：:]\s*(.+?)\s*$", re.MULTILINE)
def _extract_creative_meta(text: str) -> tuple[str, str]:
    """抽出方案名与真正影响选择的完整预览。

    旧版只展示开篇，用户看不到隐藏在后文的主轴、结局和价值取舍，容易把
    “喜欢这个开场”误记成“批准整套故事”。新版同时展示欲望映射、核心
    钩子、反复活动、终局兑现与反背叛边界。
    """
    title_match = _CREATIVE_TITLE_RE.search(text)
    title = title_match.group(1).strip() if title_match else ""

    def section(name: str) -> str:
        match = re.search(
            rf"(?ms)^##\s*{re.escape(name)}\s*$\s*(.*?)(?=^##\s|\Z)",
            text,
        )
        return match.group(1).strip() if match else ""

    fields = (
        ("作者欲望映射", section("作者欲望映射")),
        ("核心钩子", section("核心钩子")),
        ("反复故事活动", section("反复故事活动")),
        ("终局兑现", section("终局兑现")),
        ("反背叛边界", section("反背叛边界")),
        ("开篇设想", section("开篇设想")),
    )
    preview = "\n\n".join(
        f"【{label}】\n{value}" for label, value in fields if value
    )
    return title, preview


def _read_creative_card(path: Path) -> tuple[str, str]:
    """读单个 `创意方案_{n}.md`，返回 (方案名, 决策预览)。

    缺失 / 编码异常时返回空串，让 UI 显示占位而不是抛错。
    """
    if not path.exists():
        return "", ""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "", ""
    return _extract_creative_meta(text)


def select_creative(runner, n: int) -> int:
    """创意方案选择。

    先展示足以判断故事方向的完整卡片，再要求主动选择。默认项是暂停，
    防止一次回车被误记为作者批准方案一。
    """
    baseline_dir = runner.path_resolver.baseline_dir
    items = []
    for i in range(1, n + 1):
        path = Path(baseline_dir) / f"创意方案_{i}.md"
        title, preview = _read_creative_card(path)
        items.append((i, title, preview))
    print_creative_cards(items)
    options = [f"方案 {i+1}" for i in range(n)]
    options.append("暂不选择，暂停流程")
    selected = select("选择一个创意方案", options, default=n)
    if selected == n:
        info("未选择创意方案；下次 continue 将重新显示全部方案。")
        sys.exit(0)
    return selected + 1


if __name__ == "__main__":
    main()
