import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import run_workflow
import workflow_runner
import project_info as project_info_module
import path_resolver as path_resolver_module
from narrative_contract import (
    DESIRE_DIMENSIONS,
    NarrativeContract,
    ReaderDesireInterview,
)
from path_resolver import PathResolver, RULES_ROOT, STEP_FILE_MAP
from project_info import ProjectInfo
from workflow_runner import STEP_FILES, STEP_NAMES, WorkflowRunner


class TemplateContractTests(unittest.TestCase):
    def setUp(self):
        self.resolver = object.__new__(PathResolver)
        self.resolver.project_name = "compat_check"
        self.resolver.genre = "都市"
        self.resolver.novel_size = "中篇"
        self.resolver.target_word_count = 300_000
        self.resolver.project_root = RULES_ROOT.parent / "projects" / "compat_check"

    def test_step_maps_names_and_files_are_in_sync(self):
        self.assertEqual(STEP_FILE_MAP, STEP_FILES)
        self.assertEqual(set(STEP_FILES), set(STEP_NAMES))
        for filename in STEP_FILES.values():
            self.assertTrue((RULES_ROOT / filename).is_file(), filename)

    def test_registered_templates_have_no_unresolved_variables(self):
        for step in STEP_FILES:
            with self.subTest(step=step):
                template = self.resolver.load_step_template(step)
                rendered = self.resolver.resolve(
                    template,
                    round_num=2,
                    option_index=1,
                    user_description="测试",
                    ref_works="《测试作品》",
                    act_num=2,
                    phase="post_17",
                )
                leftovers = sorted(set(re.findall(r"\{([^{}\r\n]+)\}", rendered)))
                self.assertEqual([], leftovers)

    def test_state_templates_have_separate_round_and_total_summaries(self):
        for filename in ("10 状态文档.md", "15 状态文档.md"):
            content = (RULES_ROOT / filename).read_text(encoding="utf-8")
            self.assertIn("# 故事梗概", content)
            self.assertIn("# 故事总梗概", content)
            self.assertIn("# 事件进度账本", content)
            self.assertNotIn("# 本轮故事梗概", content)

    def test_machine_readable_markers_survive_narrative_templates(self):
        creative = (RULES_ROOT / "01 创意方案生成.md").read_text(encoding="utf-8")
        axis = (RULES_ROOT / "05 故事主轴.md").read_text(encoding="utf-8")
        macro = (RULES_ROOT / "05a 幕次框架.md").read_text(encoding="utf-8")
        skeleton = (RULES_ROOT / "05b 幕次核心骨架.md").read_text(encoding="utf-8")
        self.assertIn("# 创意方案：《书名》", creative)
        self.assertIn("## 开篇设想", creative)
        self.assertIn("## 作者欲望映射", creative)
        self.assertIn("## 反背叛边界", creative)
        self.assertIn("## 欲望兑现分布", axis)
        self.assertIn("本节点兑现的核心体验：", axis)
        self.assertIn("幕次总数：N幕", macro)
        self.assertIn("## 各幕欲望兑现职责", macro)
        self.assertIn("章节数：N章", skeleton)
        self.assertIn("本章核心体验兑现：", skeleton)
        self.assertIn("核心设定作用：", skeleton)

    def test_summary_writeback_method_exists(self):
        self.assertTrue(hasattr(WorkflowRunner, "sync_summary_to_state"))

    def test_novel_quality_rule_is_loaded_by_all_creation_steps(self):
        for step in STEP_FILES:
            with self.subTest(step=step):
                content = (RULES_ROOT / STEP_FILES[step]).read_text(encoding="utf-8")
                self.assertIn("00 小说性与题材校准.md", content)
                self.assertEqual(1, content.count("00 小说性与题材校准.md"))

    def test_creation_steps_do_not_stack_legacy_rule_files(self):
        legacy_rules = (
            "00 阶段职责边界与叙事落地规则.md",
            "00 故事品味宪法.md",
            "00 故事演化核心原则.md",
            "00 创作宪法.md",
            "00 读者体验引擎.md",
            "00 人类写作的12个核心特征.md",
            "00 亲密与吸引力写作规范.md",
        )
        for step in STEP_FILES:
            content = (RULES_ROOT / STEP_FILES[step]).read_text(encoding="utf-8")
            for legacy_rule in legacy_rules:
                with self.subTest(step=step, legacy_rule=legacy_rule):
                    self.assertNotIn(legacy_rule, content)

    def test_creation_outputs_use_narrative_blocks_instead_of_tables(self):
        table_line = re.compile(r"(?m)^\s*\|")
        for step in STEP_FILES:
            content = (RULES_ROOT / STEP_FILES[step]).read_text(encoding="utf-8")
            with self.subTest(step=step):
                self.assertIsNone(table_line.search(content))

    def test_executable_templates_inherit_author_contract(self):
        # 19 是只负责编排 19a—19e 的说明文件，不会直接交给模型。
        for step in set(STEP_FILES) - {"19"}:
            content = (RULES_ROOT / STEP_FILES[step]).read_text(encoding="utf-8")
            with self.subTest(step=step):
                self.assertIn("作者叙事契约.json", content)

    def test_planning_templates_define_preventive_anti_betrayal_rules(self):
        system = (RULES_ROOT / "00 系统提示词.md").read_text(encoding="utf-8")
        calibration = (RULES_ROOT / "00 小说性与题材校准.md").read_text(
            encoding="utf-8"
        )
        development = (RULES_ROOT / "02 创意开发.md").read_text(encoding="utf-8")
        creative = (RULES_ROOT / "01 创意方案生成.md").read_text(encoding="utf-8")
        world = (RULES_ROOT / "03 世界观与设定生成.md").read_text(encoding="utf-8")
        model = (RULES_ROOT / "04a 核心故事模型.md").read_text(encoding="utf-8")
        self.assertIn("作者锁定的读者欲望及其实际兑现", system)
        self.assertIn("欲望兑现先于结构正确", calibration)
        self.assertNotIn("## 参考作品", creative)
        self.assertIn("不要再生成备选方向", development)
        self.assertNotIn("## 开发方向比较", development)
        self.assertIn("核心设定的行动特权", world)
        self.assertIn("规则必要性审计", world)
        self.assertIn("主角尊严与成长边界", model)
        self.assertIn("终局最大兑现", model)

    def test_legacy_forced_conflict_phrases_are_removed(self):
        forbidden = (
            "至少设计三轮交锋",
            "本章主场戏必须完整写出至少三轮",
            "对抗力量必须根据自身目标、已知信息和可用资源，采取当前最有效的合理反制",
            "选择不能是毫无损失的最优解",
            "每个核心场景至少出现一个完整的“行动→反制→策略变化”回合",
        )
        for step in STEP_FILES:
            content = (RULES_ROOT / STEP_FILES[step]).read_text(encoding="utf-8")
            for phrase in forbidden:
                with self.subTest(step=step, phrase=phrase):
                    self.assertNotIn(phrase, content)

    def test_creative_development_world_and_people_form_story_foundation(self):
        creative = (RULES_ROOT / "01 创意方案生成.md").read_text(encoding="utf-8")
        development = (RULES_ROOT / "02 创意开发.md").read_text(encoding="utf-8")
        world = (RULES_ROOT / "03 世界观与设定生成.md").read_text(encoding="utf-8")
        people = (RULES_ROOT / "04 人物档案与人物关系.md").read_text(encoding="utf-8")
        self.assertIn("供作者选择的创意方案", creative)
        self.assertIn("## 反复故事活动", creative)
        self.assertIn("## 作者契约复述", development)
        self.assertIn("## 核心欲望发动机", development)
        self.assertIn("## 因果种子链", development)
        self.assertIn("创意开发案.md", world)
        self.assertIn("怎样生活", world)
        self.assertIn("现实身份权限", world)
        self.assertIn("功能单一的配角按实际作用精简", people)
        self.assertIn("reader_payoff_role", people)
        self.assertIn("dignity_boundary", people)
        self.assertIn("external_goal", people)
        self.assertIn("resources_and_access", people)
        self.assertIn("goal_alignment_and_conflict", people)
        self.assertIn("短篇：6人、8组关系以内", people)
        self.assertIn("ease_and_interest", people)
        self.assertNotIn("ease_and_attraction", people)
        self.assertIn("UTF-8 无 BOM", people)

    def test_planning_has_a_causal_integration_step(self):
        integration = (RULES_ROOT / "05c 全书规划整合.md").read_text(encoding="utf-8")
        self.assertIn("欲望链", integration)
        self.assertIn("不可替代链", integration)
        self.assertIn("因果链", integration)
        self.assertIn("可整体更新", integration)
        self.assertIn("不得修改 `{baseline}/作者叙事契约.json`", integration)
        self.assertIn("核心故事模型.md", integration)
        self.assertIn("05c", STEP_FILES)

    def test_creative_to_skeleton_has_explicit_derivation_layers(self):
        development = (RULES_ROOT / "02 创意开发.md").read_text(encoding="utf-8")
        model = (RULES_ROOT / "04a 核心故事模型.md").read_text(encoding="utf-8")
        axis = (RULES_ROOT / "05 故事主轴.md").read_text(encoding="utf-8")
        macro = (RULES_ROOT / "05a 幕次框架.md").read_text(encoding="utf-8")
        skeleton = (RULES_ROOT / "05b 幕次核心骨架.md").read_text(encoding="utf-8")

        self.assertIn("输出路径：{baseline}/创意开发案.md", development)
        self.assertIn("读取：{baseline}/创意开发案.md", model)
        self.assertIn("输出路径：{baseline}/核心故事模型.md", model)
        self.assertIn("## 核心欲望发动机", model)
        self.assertIn("## 核心设定不可替代性", model)
        self.assertIn("## 主轴因果节点", model)
        self.assertIn("读取：{baseline}/核心故事模型.md", axis)
        self.assertIn("## 主轴事件因果链", axis)
        self.assertIn("人物采取的行动", axis)
        self.assertIn("对立力量的回应", axis)
        self.assertIn("## 主轴节点分配", macro)
        self.assertIn("## 本幕事件与体验链总览", skeleton)
        self.assertIn("### 具体事件链", skeleton)
        self.assertIn("中心事件", skeleton)
        self.assertIn("下一章原因", skeleton)

    def test_chapter_generation_reads_prose_and_developed_promise(self):
        direction = (RULES_ROOT / "11 章节状态对齐.md").read_text(encoding="utf-8")
        prose = (RULES_ROOT / "14 正文创作.md").read_text(encoding="utf-8")
        for content in (direction, prose):
            self.assertIn("正文v{round-1}.md", content)
            self.assertIn("创意开发案.md", content)
            self.assertNotIn("创意方案_{option_index}.md", content)
        self.assertIn("状态v{round-1}.md", prose)
        self.assertNotIn("读取：{baseline}/幕次框架.md", prose)
        self.assertNotIn("读取：{baseline}/核心骨架_{act_num}.md", prose)

    def test_chapter_planning_receives_only_the_current_narrative_unit(self):
        for filename in (
            "06 开篇章节定锚.md",
            "07 开篇场景因果设计.md",
            "11 章节状态对齐.md",
            "12 场景因果设计.md",
        ):
            content = (RULES_ROOT / filename).read_text(encoding="utf-8")
            with self.subTest(filename=filename):
                self.assertIn("## 当前章节规划包", content)
                self.assertIn("{current_unit}", content)
                self.assertNotIn(
                    "读取：{baseline}/核心骨架_{act_num}.md", content
                )
                self.assertNotIn("读取：{baseline}/故事主轴.md", content)
                self.assertNotIn("读取：{baseline}/幕次框架.md", content)

    def test_current_unit_extraction_hides_future_units_and_transition_events(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            baseline = project_root / "00_baseline"
            baseline.mkdir()
            (baseline / "核心骨架_1.md").write_text(
                "# 第1幕核心骨架\n\n"
                "## 叙事单元一：日常\n\n"
                "预计章节：第1—3章\n\n"
                "当前单元事件：完成日常任务。\n\n"
                "### 通往下一单元的原因\n\n"
                "未来事件：秘密力量首次觉醒。\n\n"
                "## 叙事单元二：觉醒\n\n"
                "预计章节：第4—6章\n\n"
                "未来单元正文：秘密力量首次觉醒。\n",
                encoding="utf-8",
            )
            resolver = object.__new__(PathResolver)
            resolver.project_root = project_root

            first = resolver._extract_current_narrative_unit(1, 1)
            self.assertIn("当前单元事件：完成日常任务。", first)
            self.assertNotIn("秘密力量首次觉醒", first)
            self.assertNotIn("叙事单元二", first)

            boundary = resolver._extract_current_narrative_unit(1, 3)
            self.assertIn("单元出口", boundary)
            self.assertNotIn("秘密力量首次觉醒", boundary)

            future = resolver._extract_current_narrative_unit(1, 4)
            self.assertIn("叙事单元二：觉醒", future)
            self.assertIn("秘密力量首次觉醒", future)

    def test_current_unit_extraction_exposes_only_current_chapter_slot(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)
            baseline = project_root / "00_baseline"
            baseline.mkdir()
            (baseline / "核心骨架_1.md").write_text(
                "# 第1幕核心骨架\n\n"
                "## 叙事单元一：第一次行动\n\n"
                "预计章节：第2—3章\n\n"
                "### 单元起点与目标\n"
                "主角需要拿到账本。\n\n"
                "### 具体事件链\n"
                "第2章调查仓库，第3章潜入办公室取得账本。\n\n"
                "### 人物与对立行动\n"
                "守卫会根据异常调整巡逻。\n\n"
                "### 章位分工\n"
                "- 第2章｜中心事件：调查仓库；人物目标与方案：确认入口；"
                "阻力或对立行动：守卫临时换岗；关键选择或转折：改走货梯；"
                "持续性变化：得到门禁规律；下一章原因：决定夜间潜入；"
                "正文预算：约3000字\n"
                "- 第3章｜中心事件：潜入办公室；人物目标与方案：取得账本；"
                "阻力或对立行动：主管提前返回；关键选择或转折：留下身份线索；"
                "持续性变化：取得账本并暴露；下一章原因：对手开始追查；"
                "正文预算：约3500字\n\n"
                "### 通往下一单元的原因\n"
                "对手根据身份线索开始追查。\n",
                encoding="utf-8",
            )
            resolver = object.__new__(PathResolver)
            resolver.project_root = project_root

            current = resolver._extract_current_narrative_unit(1, 2)
            self.assertIn("### 当前章位", current)
            self.assertIn("中心事件：调查仓库", current)
            self.assertIn("### 后续章位边界", current)
            self.assertNotIn("中心事件：潜入办公室", current)
            self.assertNotIn("第3章潜入办公室取得账本", current)
            self.assertNotIn("对手根据身份线索开始追查", current)

    def test_step_18_uses_a_normal_state_artifact_instead_of_claude_autoload(self):
        context = (RULES_ROOT / "18 项目上下文.md").read_text(
            encoding="utf-8"
        )
        acceptance = (RULES_ROOT / "19e 全书终稿验收.md").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("CLAUDE.md", context)
        self.assertIn("{state}/项目上下文.md", context)
        self.assertNotIn("{project}/CLAUDE.md", acceptance)
        self.assertIn("{state}/项目上下文.md", acceptance)

    def test_prose_keeps_relationship_and_ending_inside_the_scene(self):
        for filename in ("09 开篇正文创作.md", "14 正文创作.md"):
            prose = (RULES_ROOT / filename).read_text(encoding="utf-8")
            self.assertIn("人物已有关系通过", prose)
            self.assertIn("动作、回答、期待或余味", prose)

    def test_chapter_pipeline_has_single_owners(self):
        direction = (RULES_ROOT / "11 章节状态对齐.md").read_text(
            encoding="utf-8"
        )
        plot = (RULES_ROOT / "12 场景因果设计.md").read_text(encoding="utf-8")
        guide = (RULES_ROOT / "13 正文实施指南.md").read_text(encoding="utf-8")
        prose = (RULES_ROOT / "14 正文创作.md").read_text(encoding="utf-8")

        self.assertIn("章节执行合同", direction)
        self.assertIn("计划章位", direction)
        self.assertIn("实际进入状态", direction)
        self.assertIn("对齐决策", direction)
        self.assertIn("人物档案.json", direction)
        self.assertIn("世界观.md", direction)

        self.assertIn("场景因果设计", plot)
        self.assertIn("不重新选择本章中心事件", plot)
        self.assertIn("## 本章执行边界", plot)
        self.assertIn("通往下一场的原因", plot)
        self.assertNotIn("同步校正", plot)
        self.assertNotIn("自动批准", plot)

        self.assertIn("只提供表达实施方案，不承担剧情修订", guide)
        self.assertNotIn("同步校正", guide)
        self.assertNotIn("如修正了剧情", guide)
        self.assertEqual(
            1,
            guide.count("输出路径："),
        )

        self.assertIn("剧情梗概是本章唯一事件合同", prose)
        self.assertIn("世界观.md", prose)
        self.assertIn("人物档案.json", prose)
        self.assertIn("关系矩阵.json", prose)

    def test_opening_pipeline_has_single_owners(self):
        contract = (RULES_ROOT / "06 开篇章节定锚.md").read_text(
            encoding="utf-8"
        )
        plot = (RULES_ROOT / "07 开篇场景因果设计.md").read_text(
            encoding="utf-8"
        )
        guide = (RULES_ROOT / "08 开篇正文实施指南.md").read_text(
            encoding="utf-8"
        )
        prose = (RULES_ROOT / "09 开篇正文创作.md").read_text(
            encoding="utf-8"
        )

        self.assertIn("开篇执行合同", contract)
        self.assertIn("核心故事模型.md", contract)
        self.assertIn("## 计划章位", contract)
        self.assertIn("## 读者进入时刻", contract)
        self.assertIn("## 强制章末增量", contract)

        self.assertIn("场景因果设计", plot)
        self.assertIn("## 开篇执行边界", plot)
        self.assertIn("## 第一段进入方式", plot)
        self.assertIn("通往下一场的原因", plot)
        self.assertNotIn("同步校正", plot)
        self.assertNotIn("自动批准", plot)

        self.assertIn("只提供表达实施方案，不承担剧情修订", guide)
        self.assertNotIn("同步校正", guide)
        self.assertNotIn("如修正了剧情", guide)
        self.assertEqual(1, guide.count("输出路径："))

        self.assertIn("第一章唯一事件合同", prose)
        self.assertIn("世界观.md", prose)
        self.assertIn("人物档案.json", prose)
        self.assertIn("关系矩阵.json", prose)
        self.assertNotIn("{current_unit}", prose)

    def test_generation_scene_design_and_writing_use_separate_sessions(self):
        source = Path(run_workflow.__file__).read_text(encoding="utf-8")
        for marker in (
            "creative_development",
            "story_model",
            "plan_integration",
            "opening_contract",
            "opening_scene",
            "opening_guide",
            "opening_body",
            "opening_state",
            'round_{round_num}_direction',
            'round_{round_num}_scene',
            'round_{round_num}_write',
            'round_{round_num}_body',
            'round_{round_num}_state',
            'round_{round_num}_summary',
            'make_display_id("final_revision")',
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, source)

    def test_state_and_summary_templates_are_bounded_and_narrative(self):
        for filename in ("10 状态文档.md", "15 状态文档.md"):
            content = (RULES_ROOT / filename).read_text(encoding="utf-8")
            self.assertIn("2500—4000", content)
            self.assertIn("连续性", content)
            self.assertIn("仍影响互动的顾虑", content)
            self.assertIn("I01｜内容；知情范围；当前作用", content)
            self.assertIsNone(re.search(r"(?m)^\s*\|", content))
        act_summary = (RULES_ROOT / "17 幕次故事梗概精简.md").read_text(encoding="utf-8")
        self.assertIn("400—700", act_summary)
        self.assertIn("人物经历与关系变化", act_summary)

    def test_resume_after_step_16_syncs_summary(self):
        project_info = SimpleNamespace(
            last_step="16",
            chapter_counts=[3],
            last_step_phase=None,
            last_step_round=2,
            current_round=2,
            last_step_act=1,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("sync_summary", cursor.kind)
        self.assertEqual(1, cursor.act_num)
        self.assertEqual(2, cursor.round_num)

    def test_resume_after_step_17_syncs_act_summary(self):
        project_info = SimpleNamespace(
            last_step="17",
            chapter_counts=[3, 2],
            last_step_phase=None,
            last_step_round=5,
            current_round=5,
            last_step_act=2,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("sync_act_summary", cursor.kind)
        self.assertEqual(2, cursor.act_num)
        self.assertEqual(5, cursor.round_num)

    def test_resume_after_final_act_context_runs_final_revision(self):
        project_info = SimpleNamespace(
            last_step="18",
            chapter_counts=[3, 2],
            last_step_phase="post_17",
            last_step_round=5,
            current_round=5,
            last_step_act=2,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("step", cursor.kind)
        self.assertEqual("19", cursor.step)

    def test_resume_after_final_revision_is_done(self):
        project_info = SimpleNamespace(
            last_step="19",
            chapter_counts=[3, 2],
            last_step_phase=None,
            last_step_round=5,
            current_round=5,
            last_step_act=None,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("done", cursor.kind)

    def test_resume_inside_final_revision_reenters_orchestrator(self):
        project_info = SimpleNamespace(
            last_step="19c",
            chapter_counts=[12],
            last_step_phase="structure_001",
            last_step_round=12,
            current_round=12,
            last_step_act=None,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("step", cursor.kind)
        self.assertEqual("19", cursor.step)

    def test_resume_after_last_act_skeleton_runs_plan_integration(self):
        project_info = SimpleNamespace(
            last_step="05b",
            act_count=2,
            chapter_counts=[],
            last_step_phase=None,
            last_step_round=1,
            current_round=1,
            last_step_act=2,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("step", cursor.kind)
        self.assertEqual("05c", cursor.step)

    def test_resume_after_characters_builds_core_story_model(self):
        project_info = SimpleNamespace(
            last_step="04",
            chapter_counts=[],
            last_step_phase=None,
            last_step_round=1,
            current_round=1,
            last_step_act=None,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("step", cursor.kind)
        self.assertEqual("04a", cursor.step)

    def test_resume_after_core_story_model_builds_story_axis(self):
        project_info = SimpleNamespace(
            last_step="04a",
            chapter_counts=[],
            last_step_phase=None,
            last_step_round=1,
            current_round=1,
            last_step_act=None,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("step", cursor.kind)
        self.assertEqual("05", cursor.step)

    def test_resume_after_plan_integration_extracts_chapter_counts(self):
        project_info = SimpleNamespace(
            last_step="05c",
            chapter_counts=[],
            last_step_phase=None,
            last_step_round=1,
            current_round=1,
            last_step_act=None,
        )
        runner = SimpleNamespace(project_info=project_info)
        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)
        self.assertEqual("extract_chapter_counts", cursor.kind)


class NarrativeContractTests(unittest.TestCase):
    @staticmethod
    def _lock_all(contract: NarrativeContract) -> None:
        for dimension in DESIRE_DIMENSIONS:
            contract.record_decision(
                dimension["key"],
                f"{dimension['label']}的作者答案",
                question=f"怎样确定{dimension['label']}？",
                source="author_custom",
                proposal={
                    "recommended_answer": "推荐",
                    "alternative_answer": "对立",
                },
            )

    def test_original_intent_is_persisted_and_never_replaced_by_later_input(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            contract = NarrativeContract(Path(temp_dir) / "novel")
            self.assertTrue(
                contract.initialize(
                    "悟空别怕，唐僧是无敌道祖",
                    "西游同人",
                    "长篇",
                    500_000,
                )
            )
            contract.initialize("模型后来生成的故事摘要", "其他", "短篇", 30_000)
            reloaded = NarrativeContract(Path(temp_dir) / "novel")
            self.assertEqual("悟空别怕，唐僧是无敌道祖", reloaded.original_intent)
            self.assertEqual(
                [item["key"] for item in DESIRE_DIMENSIONS],
                reloaded.data["decision_order"],
            )

    def test_contract_locks_only_after_every_single_dimension_has_author_answer(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            contract = NarrativeContract(Path(temp_dir) / "novel")
            contract.initialize("原始意图", "玄幻", "中篇", 300_000)
            self.assertEqual(DESIRE_DIMENSIONS[0], contract.next_dimension())
            self.assertFalse(contract.is_locked)

            self._lock_all(contract)

            self.assertTrue(contract.is_locked)
            self.assertEqual([], contract.unresolved_dimensions())
            self.assertEqual(
                [item["key"] for item in DESIRE_DIMENSIONS],
                [item["dimension"] for item in contract.data["decisions"]],
            )
            self.assertEqual(
                {
                    item["key"]: f"{item['label']}的作者答案"
                    for item in DESIRE_DIMENSIONS
                },
                contract.data["locked_decisions"],
            )

    def test_selected_creative_seed_is_fingerprinted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "novel"
            contract = NarrativeContract(root)
            contract.initialize("原始意图", "玄幻", "中篇", 300_000)
            seed = root / "00_baseline" / "创意方案_2.md"
            seed.write_text("# 创意方案：《护住悟空》\n", encoding="utf-8")

            self.assertTrue(contract.set_selected_seed(2, seed))

            self.assertEqual(2, contract.selected_seed)
            self.assertEqual(64, len(contract.data["selected_seed_sha256"]))

    def test_interview_defaults_to_author_answer_not_model_recommendation(self):
        question = {
            "dimension": "primary_reader_desire",
            "question": "这本书最先满足什么？",
            "why_now": "它决定全书方向",
            "recommended_answer": "无敌师父一路护住悟空",
            "recommended_benefit": "持续安全感与护短爽感",
            "recommended_cost": "减少弱者成长叙事",
            "alternative_answer": "悟空独立解决一切",
            "alternative_benefit": "强调个人主动性",
            "alternative_cost": "削弱师徒保护愿望",
        }
        interview = ReaderDesireInterview(
            SimpleNamespace(),
            SimpleNamespace(),
        )
        with (
            patch("narrative_contract.ui.print_panel"),
            patch(
                "narrative_contract.ui.select",
                return_value=0,
            ) as choose,
            patch(
                "narrative_contract.ui.prompt_multiline",
                return_value="作者亲自写下的答案",
            ),
        ):
            answer = interview._ask_author(question, DESIRE_DIMENSIONS[0])

        self.assertEqual(("作者亲自写下的答案", "author_custom"), answer)
        self.assertEqual(0, choose.call_args.kwargs["default"])
        self.assertEqual("自己回答", choose.call_args.args[1][0])

    def test_interview_resume_reuses_saved_pending_question(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "novel"
            contract = NarrativeContract(root)
            contract.initialize("原始意图", "玄幻", "短篇", 100_000)
            question = {
                "dimension": "primary_reader_desire",
                "question": "这本书最先满足什么？",
                "why_now": "它决定全书方向",
                "recommended_answer": "持续反击",
                "recommended_benefit": "稳定爽感",
                "recommended_cost": "减少压抑篇幅",
                "alternative_answer": "长期蓄势",
                "alternative_benefit": "爆发更集中",
                "alternative_cost": "前期回报较少",
            }
            contract.set_pending_question(question)

            # 重新加载契约，模拟问题生成后进程中断，再执行 continue。
            resumed = NarrativeContract(root)
            interview = ReaderDesireInterview(
                SimpleNamespace(dry_run=False),
                resumed,
            )
            with (
                patch("narrative_contract.sys.stdin.isatty", return_value=True),
                patch("narrative_contract.ui.print_section"),
                patch("narrative_contract.ui.note"),
                patch("narrative_contract.ui.info"),
                patch.object(interview, "_generate_question") as generate,
                patch.object(interview, "_ask_author", return_value=None) as ask,
            ):
                result = interview.run()

            self.assertFalse(result)
            generate.assert_not_called()
            ask.assert_called_once_with(question, DESIRE_DIMENSIONS[0])

    def test_legacy_planning_is_backed_up_before_forced_rebuild(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "novel"
            baseline = root / "00_baseline"
            baseline.mkdir(parents=True)
            (baseline / "故事主轴.md").write_text("旧主轴", encoding="utf-8")
            contract = NarrativeContract(root)
            contract.initialize(
                "恢复的作者原话",
                "西游同人",
                "长篇",
                500_000,
                legacy_project=True,
            )

            backup = contract.backup_legacy_planning()

            self.assertEqual("01", contract.rewrite_from)
            self.assertIsNotNone(backup)
            self.assertEqual(
                "旧主轴",
                (backup / "故事主轴.md").read_text(encoding="utf-8"),
            )
            self.assertEqual("旧主轴", (baseline / "故事主轴.md").read_text(encoding="utf-8"))

    def test_incomplete_contract_routes_to_interview_before_any_generation(self):
        project_info = SimpleNamespace(last_step="05", chapter_counts=[])
        contract = SimpleNamespace(is_locked=False, rewrite_from=None)
        runner = SimpleNamespace(project_info=project_info)
        runner.ensure_narrative_contract = lambda: contract

        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)

        self.assertEqual("reader_desire_interview", cursor.kind)

    def test_locked_contract_without_last_step_resumes_at_first_creative_option(self):
        project_info = SimpleNamespace(last_step=None, chapter_counts=[])
        contract = SimpleNamespace(is_locked=True, rewrite_from=None)
        runner = SimpleNamespace(project_info=project_info)
        runner.ensure_narrative_contract = lambda: contract

        cursor = run_workflow.compute_resume_cursor(runner, option_count=3)

        self.assertEqual(
            ("step", "01", 1),
            (cursor.kind, cursor.step, cursor.option_index),
        )

    def test_legacy_contract_rebuild_resumes_without_regenerating_finished_options(self):
        contract = SimpleNamespace(is_locked=True, rewrite_from="01")

        old_info = SimpleNamespace(last_step="05", chapter_counts=[])
        old_runner = SimpleNamespace(project_info=old_info)
        old_runner.ensure_narrative_contract = lambda: contract
        cursor = run_workflow.compute_resume_cursor(old_runner, option_count=3)
        self.assertEqual(("step", "01", 1), (cursor.kind, cursor.step, cursor.option_index))

        resumed_info = SimpleNamespace(
            last_step="01",
            last_step_option_index=3,
            chapter_counts=[],
            last_step_phase=None,
            last_step_round=1,
            current_round=1,
            last_step_act=None,
        )
        resumed_runner = SimpleNamespace(project_info=resumed_info)
        resumed_runner.ensure_narrative_contract = lambda: contract
        cursor = run_workflow.compute_resume_cursor(resumed_runner, option_count=3)
        self.assertEqual("choose_creative", cursor.kind)

    def test_creative_preview_exposes_ending_and_betrayal_boundary(self):
        title, preview = run_workflow._extract_creative_meta(
            "# 创意方案：《护住悟空》\n\n"
            "## 作者欲望映射\n保护与偏爱\n\n"
            "## 核心钩子\n师父当场出手\n\n"
            "## 反复故事活动\n一路护短\n\n"
            "## 终局兑现\n打上灵山\n\n"
            "## 反背叛边界\n不把保护写成控制\n\n"
            "## 开篇设想\n五指山揭帖\n"
        )
        self.assertEqual("《护住悟空》", title)
        self.assertIn("【终局兑现】\n打上灵山", preview)
        self.assertIn("【反背叛边界】\n不把保护写成控制", preview)

    def test_marker_validation_blocks_planning_output_that_skips_desire_work(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "创意开发案.md"
            output.write_text("# 创意开发案\n\n## 核心故事前提\n普通故事", encoding="utf-8")
            runner = object.__new__(WorkflowRunner)
            runner.path_resolver = SimpleNamespace(baseline_dir=Path(temp_dir))

            ok, reason = runner._validate_reader_contract_outputs("02", [str(output)])

            self.assertFalse(ok)
            self.assertIn("## 作者契约复述", reason)

    def test_project_info_persists_raw_user_description(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir)
            (projects_root / "novel").mkdir()
            with patch.object(project_info_module, "PROJECTS_ROOT", projects_root):
                info = ProjectInfo("novel")
                self.assertTrue(
                    info.initialize(
                        "西游同人",
                        user_description="悟空别怕，唐僧是无敌道祖",
                    )
                )
                reloaded = ProjectInfo("novel")
            self.assertEqual(
                "悟空别怕，唐僧是无敌道祖",
                reloaded.user_description,
            )

    def test_existing_contract_is_the_only_source_of_original_intent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir) / "projects"
            projects_root.mkdir()
            with (
                patch.object(workflow_runner, "PROJECTS_ROOT", projects_root),
                patch.object(project_info_module, "PROJECTS_ROOT", projects_root),
                patch.object(path_resolver_module, "PROJECTS_ROOT", projects_root),
            ):
                runner = WorkflowRunner(
                    "novel",
                    user_description="最初作者原话",
                )
                runner.ensure_narrative_contract("最初作者原话")
                resumed = WorkflowRunner(
                    "novel",
                    user_description="后来传入的冲突描述",
                )
                contract = resumed.ensure_narrative_contract(
                    "又一条冲突描述"
                )

            self.assertEqual("最初作者原话", contract.original_intent)
            self.assertEqual("最初作者原话", resumed.project_info.user_description)


class ReferenceWorkCompatibilityTests(unittest.TestCase):
    def _extract(self, content):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir)
            creative_dir = projects_root / "novel" / "00_baseline"
            creative_dir.mkdir(parents=True)
            (creative_dir / "创意方案_1.md").write_text(content, encoding="utf-8")

            runner = object.__new__(WorkflowRunner)
            runner.dry_run = False
            runner.project_name = "novel"
            with patch.object(workflow_runner, "PROJECTS_ROOT", projects_root):
                return runner.extract_ref_works_from_creative(1)

    def test_extracts_strict_book_title_format(self):
        content = """## 参考作品
- 《作品甲》：节奏参考
- 《作品乙》：结构参考

## 爽点优先级
"""
        self.assertEqual("《作品甲》、《作品乙》", self._extract(content))

    def test_extracts_legacy_plain_title_format_at_eof(self):
        content = """## 参考作品
- 作品甲：节奏参考
2. 作品乙: 结构参考
"""
        self.assertEqual("《作品甲》、《作品乙》", self._extract(content))

    def test_extracts_markdown_bold_book_titles_without_double_brackets(self):
        content = """## 参考作品及使用边界
- **《作品甲》**：节奏参考
- __《作品乙》__：结构参考
"""
        self.assertEqual("《作品甲》、《作品乙》", self._extract(content))


class CodexSessionCompatibilityTests(unittest.TestCase):
    def test_extracts_thread_id_from_codex_jsonl(self):
        stdout = (
            '{"type":"thread.started",'
            '"thread_id":"019f87e1-ed7a-7a03-8102-d6d48d13398b"}\n'
            '{"type":"turn.started"}\n'
        )
        runner = object.__new__(WorkflowRunner)
        self.assertEqual(
            "019f87e1-ed7a-7a03-8102-d6d48d13398b",
            runner._extract_codex_session_id(stdout),
        )


class OutputArtifactValidationTests(unittest.TestCase):
    @staticmethod
    def _write_final_revision_batch_reports(state_dir, chapter_count):
        work_dir = state_dir / "终稿重构"
        work_dir.mkdir(exist_ok=True)
        names = "、".join(
            f"正文v{index}.md" for index in range(1, chapter_count + 1)
        )
        (work_dir / "diagnose_001.md").write_text(
            "# 终稿批次诊断\n\n诊断完成：是\n\n"
            f"处理章节数：{chapter_count}\n\n处理章节：{names}\n",
            encoding="utf-8",
        )
        (work_dir / "structure_001.md").write_text(
            "# 结构重构批次报告\n\n结构重构完成：是\n\n"
            f"处理章节数：{chapter_count}\n\n处理章节：{names}\n",
            encoding="utf-8",
        )
        (work_dir / "style_001.md").write_text(
            "# 文风精修批次报告\n\n文风精修完成：是\n\n"
            f"处理章节数：{chapter_count}\n\n处理章节：{names}\n",
            encoding="utf-8",
        )
        (work_dir / "全书重构计划.md").write_text(
            "# 全书终稿重构计划\n\n重构计划完成：是\n",
            encoding="utf-8",
        )

    def test_extracts_all_rendered_output_paths(self):
        prompt = "输出路径：D:/tmp/a.md\n输出路径：`D:/tmp/b.json`\n"
        self.assertEqual(
            ["D:/tmp/a.md", "D:/tmp/b.json"],
            WorkflowRunner._extract_expected_output_patterns(prompt),
        )

    def test_rejects_success_without_declared_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp) / "missing.md")
            ok, reason = WorkflowRunner._validate_step_outputs([missing])
            self.assertFalse(ok)
            self.assertIn("未生成声明产物", reason)

    def test_accepts_any_existing_declared_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            markdown = Path(tmp) / "out.md"
            markdown.write_bytes(b"")
            ok, reason = WorkflowRunner._validate_step_outputs([str(markdown)])
            self.assertTrue(ok, reason)

            invalid_json = Path(tmp) / "out.json"
            invalid_json.write_bytes(b"not json")
            ok, reason = WorkflowRunner._validate_step_outputs([str(invalid_json)])
            self.assertTrue(ok, reason)

    def test_dry_run_validates_output_declaration_without_creating_artifact(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "核心故事模型.md"
            runner = object.__new__(WorkflowRunner)
            runner.dry_run = True
            runner.provider = "claude"
            runner.round = 1
            runner.option_index = 1
            runner.ref_works = ""
            runner.novel_size = "中篇"
            runner.target_word_count = 300_000
            runner._session_uuids = {}
            runner._session_counter = 0
            runner._session_number_map = {}
            runner._current_act_num = None
            runner.load_step_template = lambda step: "template"
            runner.resolve_prompt = lambda *args, **kwargs: (
                f"输出路径：{target.as_posix()}"
            )
            runner.compose_execution_prompt = lambda prompt: prompt
            runner.execute_step = lambda *args, **kwargs: SimpleNamespace(
                returncode=0
            )
            runner.project_info = SimpleNamespace(
                mark_step_completed=lambda *args, **kwargs: self.fail(
                    "dry run must not write a completion checkpoint"
                )
            )

            self.assertTrue(runner.run_step("04a", "dry_story_model"))
            self.assertFalse(target.exists())

    def test_final_revision_backup_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            output_dir.mkdir()
            state_dir.mkdir()
            original_one = "# 第一章\n\n" + "原始正文一。" * 30
            original_two = "# 第二章\n\n" + "原始正文二。" * 30
            (output_dir / "正文v1.md").write_text(original_one, encoding="utf-8")
            (output_dir / "正文v2.md").write_text(original_two, encoding="utf-8")
            (state_dir / "终稿重构报告.md").write_text("旧报告", encoding="utf-8")

            runner = object.__new__(WorkflowRunner)
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            runner.project_info = SimpleNamespace(update=lambda **kwargs: True)

            ok, reason = runner._prepare_final_revision()
            self.assertTrue(ok, reason)
            backup_dir = output_dir / ".pre_step19_backup"
            self.assertEqual(
                original_one,
                (backup_dir / "正文v1.md").read_text(encoding="utf-8"),
            )
            self.assertTrue((state_dir / "终稿重构报告.md").exists())

            (output_dir / "正文v1.md").write_text(
                "# 第一章\n\n" + "重构后的正文。" * 30,
                encoding="utf-8",
            )
            (output_dir / "正文v2.md").write_text(
                "# 第二章\n\n" + "重构后的第二章正文。" * 30,
                encoding="utf-8",
            )
            runner._write_final_revision_inventory(
                runner._ordered_chapter_files(output_dir)
            )
            (state_dir / "终稿重构报告.md").write_text(
                "# 全书终稿重构报告\n\n验收结论：通过\n\n"
                "未解决结构性问题数：0\n\n未解决机械性问题数：0\n\n"
                "终稿重构完成：是\n\n处理章节数：2\n",
                encoding="utf-8",
            )
            self._write_final_revision_batch_reports(state_dir, 2)
            ok, reason = runner._validate_final_revision()
            self.assertTrue(ok, reason)

    def test_final_revision_rejects_unchanged_chapters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            output_dir.mkdir()
            state_dir.mkdir()
            content = "# 第一章\n\n" + "保持不变的正文。" * 30
            (output_dir / "正文v1.md").write_text(content, encoding="utf-8")

            runner = object.__new__(WorkflowRunner)
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            runner.project_info = SimpleNamespace(update=lambda **kwargs: True)
            ok, reason = runner._prepare_final_revision()
            self.assertTrue(ok, reason)
            runner._write_final_revision_inventory(
                runner._ordered_chapter_files(output_dir)
            )
            (state_dir / "终稿重构报告.md").write_text(
                "# 全书终稿重构报告\n\n验收结论：通过\n\n"
                "未解决结构性问题数：0\n\n未解决机械性问题数：0\n\n"
                "终稿重构完成：是\n\n处理章节数：1\n",
                encoding="utf-8",
            )
            ok, reason = runner._validate_final_revision()
            self.assertFalse(ok)
            self.assertIn("未实际改写全部正文", reason)

    def test_final_revision_batches_use_neighbor_context(self):
        chapters = [Path(f"C:/novel/正文v{index}.md") for index in range(1, 18)]
        batches = WorkflowRunner._final_revision_batches(chapters)
        self.assertEqual([8, 8, 1], [len(batch) for batch in batches])
        brief = WorkflowRunner._final_revision_batch_brief(chapters, 1)
        self.assertIn("批次：2 / 3", brief)
        self.assertIn("正文v9.md", brief)
        self.assertIn("正文v16.md", brief)
        self.assertIn("正文v8.md", brief)
        self.assertIn("正文v17.md", brief)

    def test_final_revision_read_only_scope_rejects_prose_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            output_dir.mkdir()
            (state_dir / "终稿重构").mkdir(parents=True)
            chapter = output_dir / "正文v1.md"
            chapter.write_text("# 第一章\n\n原文。", encoding="utf-8")

            runner = object.__new__(WorkflowRunner)
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            chapters = runner._ordered_chapter_files(output_dir)
            runner._write_revision_snapshot("diagnose_001", chapters)
            chapter.write_text("# 第一章\n\n被诊断阶段改写。", encoding="utf-8")

            ok, reason = runner._validate_revision_scope(
                "diagnose_001",
                runner._ordered_chapter_files(output_dir),
                read_only=True,
            )
            self.assertFalse(ok)
            self.assertIn("只读阶段", reason)

    def test_final_revision_write_scope_requires_all_and_only_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            output_dir.mkdir()
            (state_dir / "终稿重构").mkdir(parents=True)
            for index in range(1, 4):
                (output_dir / f"正文v{index}.md").write_text(
                    f"# 第{index}章\n\n原文。",
                    encoding="utf-8",
                )

            runner = object.__new__(WorkflowRunner)
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            chapters = runner._ordered_chapter_files(output_dir)
            runner._write_revision_snapshot("structure_001", chapters)
            (output_dir / "正文v1.md").write_text(
                "# 第一章\n\n已修改。",
                encoding="utf-8",
            )
            (output_dir / "正文v3.md").write_text(
                "# 第三章\n\n越界修改。",
                encoding="utf-8",
            )

            ok, reason = runner._validate_revision_scope(
                "structure_001",
                runner._ordered_chapter_files(output_dir),
                target_names=["正文v1.md", "正文v2.md"],
            )
            self.assertFalse(ok)
            self.assertIn("批次外正文", reason)

            (output_dir / "正文v3.md").write_text(
                "# 第3章\n\n原文。",
                encoding="utf-8",
            )
            ok, reason = runner._validate_revision_scope(
                "structure_001",
                runner._ordered_chapter_files(output_dir),
                target_names=["正文v1.md", "正文v2.md"],
            )
            self.assertFalse(ok)
            self.assertIn("未实际更新全部目标正文", reason)

    def test_final_revision_rejects_unresolved_acceptance_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            output_dir.mkdir()
            state_dir.mkdir()
            chapter = output_dir / "正文v1.md"
            chapter.write_text(
                "# 第一章\n\n" + "原始正文。" * 30,
                encoding="utf-8",
            )

            runner = object.__new__(WorkflowRunner)
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            runner.project_info = SimpleNamespace(update=lambda **kwargs: True)
            ok, reason = runner._prepare_final_revision()
            self.assertTrue(ok, reason)
            chapter.write_text(
                "# 第一章\n\n" + "重构正文。" * 30,
                encoding="utf-8",
            )
            runner._write_final_revision_inventory([chapter])
            (state_dir / "终稿重构报告.md").write_text(
                "# 全书终稿重构报告\n\n验收结论：待修复\n\n"
                "未解决结构性问题数：1\n\n未解决机械性问题数：0\n\n"
                "终稿重构完成：是\n\n处理章节数：1\n",
                encoding="utf-8",
            )

            ok, reason = runner._validate_final_revision()
            self.assertFalse(ok)
            self.assertIn("验收结论", reason)

    def test_final_revision_inventory_detects_acceptance_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            backup_dir = output_dir / ".pre_step19_backup"
            output_dir.mkdir()
            backup_dir.mkdir()
            (state_dir / "终稿重构").mkdir(parents=True)
            chapter = output_dir / "正文v1.md"
            chapter.write_text("# 第一章\n\n终稿。", encoding="utf-8")
            (backup_dir / chapter.name).write_text(
                "# 第一章\n\n原稿。",
                encoding="utf-8",
            )

            runner = object.__new__(WorkflowRunner)
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            runner._write_final_revision_inventory([chapter])
            chapter.write_text(
                "# 第一章\n\n验收阶段改写。",
                encoding="utf-8",
            )

            ok, reason = runner._validate_final_revision_inventory([chapter])
            self.assertFalse(ok)
            self.assertIn("只读验收阶段", reason)

    def test_final_revision_orchestrator_runs_all_batches(self):
        class FakeProjectInfo:
            def __init__(self):
                self.data = {}

            def get(self, key, default=None):
                return self.data.get(key, default)

            def update(self, **kwargs):
                self.data.update(kwargs)
                return True

            def mark_step_completed(self, step, **kwargs):
                self.data["last_step"] = step
                return True

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            output_dir.mkdir()
            state_dir.mkdir()
            for index in range(1, 10):
                (output_dir / f"正文v{index}.md").write_text(
                    f"# 第{index}章\n\n" + f"第{index}章原始正文。" * 30,
                    encoding="utf-8",
                )

            runner = object.__new__(WorkflowRunner)
            runner.dry_run = False
            runner.round = 9
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            runner.project_info = FakeProjectInfo()
            runner.make_display_id = lambda name: name
            calls = []

            def fake_run_step(step, display_id=None, **kwargs):
                calls.append(step)
                phase = kwargs.get("phase")
                work_dir = state_dir / "终稿重构"
                if step == "19a":
                    brief = kwargs["user_description"]
                    target_block = brief.split(
                        "目标章节（本轮完成诊断或修改）：", 1
                    )[1].split("相邻上下文", 1)[0]
                    names = [
                        Path(line[2:]).name
                        for line in target_block.splitlines()
                        if line.startswith("- ")
                    ]
                    (work_dir / f"{phase}.md").write_text(
                        "# 终稿批次诊断\n\n诊断完成：是\n\n"
                        f"处理章节数：{len(names)}\n\n"
                        f"处理章节：{'、'.join(names)}\n",
                        encoding="utf-8",
                    )
                elif step == "19b":
                    (work_dir / "全书重构计划.md").write_text(
                        "# 全书终稿重构计划\n\n重构计划完成：是\n",
                        encoding="utf-8",
                    )
                elif step in {"19c", "19d"}:
                    brief = kwargs["user_description"]
                    count = int(re.search(r"目标章节数：(\d+)", brief).group(1))
                    marker = (
                        "结构重构完成：是"
                        if step == "19c" else "文风精修完成：是"
                    )
                    target_block = brief.split(
                        "目标章节（本轮完成诊断或修改）：", 1
                    )[1].split("相邻上下文", 1)[0]
                    targets = [
                        Path(line[2:])
                        for line in target_block.splitlines()
                        if line.startswith("- ")
                    ]
                    (work_dir / f"{phase}.md").write_text(
                        f"# 批次报告\n\n{marker}\n\n处理章节数：{count}\n\n"
                        f"处理章节：{'、'.join(path.name for path in targets)}\n",
                        encoding="utf-8",
                    )
                    suffix = (
                        "\n\n重构新增的具体人物反应。"
                        if step == "19c"
                        else "\n\n文风精修后的具体现场表达。"
                    )
                    for path in targets:
                        path.write_text(
                            path.read_text(encoding="utf-8") + suffix,
                            encoding="utf-8",
                        )
                elif step == "19e":
                    (state_dir / "终稿重构报告.md").write_text(
                        "# 全书终稿重构报告\n\n验收结论：通过\n\n"
                        "未解决结构性问题数：0\n\n"
                        "未解决机械性问题数：0\n\n"
                        "终稿重构完成：是\n\n"
                        "处理章节数：9\n",
                        encoding="utf-8",
                    )
                return True

            runner.run_step = fake_run_step
            self.assertTrue(runner.run_final_revision_phase())
            self.assertEqual(
                ["19a", "19a", "19b", "19c", "19c", "19d", "19d", "19e"],
                calls,
            )
            self.assertEqual("19", runner.project_info.get("last_step"))
            self.assertTrue(runner.project_info.get("final_revision_complete"))

    def test_final_revision_reconciles_completed_batch_before_resume(self):
        class FakeProjectInfo:
            def __init__(self, data):
                self.data = data

            def get(self, key, default=None):
                return self.data.get(key, default)

            def update(self, **kwargs):
                self.data.update(kwargs)
                return True

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output_dir = root / "02_output"
            state_dir = root / "03_state"
            backup_dir = output_dir / ".pre_step19_backup"
            work_dir = state_dir / "终稿重构"
            output_dir.mkdir()
            state_dir.mkdir()
            backup_dir.mkdir()
            work_dir.mkdir()
            chapter_names = []
            for index in range(1, 10):
                name = f"正文v{index}.md"
                chapter_names.append(name)
                content = f"# 第{index}章\n\n" + f"第{index}章正文。" * 30
                (output_dir / name).write_text(content, encoding="utf-8")
                (backup_dir / name).write_text(content, encoding="utf-8")
            (work_dir / "diagnose_001.md").write_text(
                "# 终稿批次诊断\n\n诊断完成：是\n\n"
                "处理章节数：8\n\n"
                "处理章节："
                + "、".join(f"正文v{index}.md" for index in range(1, 9))
                + "\n",
                encoding="utf-8",
            )

            runner = object.__new__(WorkflowRunner)
            runner.dry_run = False
            runner.round = 9
            runner.path_resolver = SimpleNamespace(
                output_dir=output_dir,
                state_dir=state_dir,
            )
            runner.project_info = FakeProjectInfo(
                {
                    "last_step": "19a",
                    "last_step_phase": "diagnose_001",
                    "final_revision_progress": {
                        "stage": "diagnose",
                        "index": 0,
                        "chapter_names": chapter_names,
                        "batch_size": 8,
                        "batch_count": 2,
                        "contract_version": (
                            workflow_runner.FINAL_REVISION_CONTRACT_VERSION
                        ),
                    },
                }
            )
            runner.make_display_id = lambda name: name
            runner._write_revision_snapshot(
                "diagnose_001",
                runner._ordered_chapter_files(output_dir),
            )
            calls = []

            def stop_on_next_batch(step, display_id=None, **kwargs):
                calls.append((step, kwargs.get("phase")))
                return False

            runner.run_step = stop_on_next_batch
            self.assertFalse(runner.run_final_revision_phase())
            self.assertEqual([("19a", "diagnose_002")], calls)
            self.assertEqual(
                1,
                runner.project_info.get("final_revision_progress")["index"],
            )


class SummaryContractTests(unittest.TestCase):
    def _runner(self, projects_root):
        runner = object.__new__(WorkflowRunner)
        runner.dry_run = False
        runner.project_name = "novel"
        return runner

    def test_extracts_story_summary_without_total_summary(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir)
            state_dir = projects_root / "novel" / "03_state"
            state_dir.mkdir(parents=True)
            (state_dir / "状态v2.md").write_text(
                "# 故事状态 v2\n\n"
                "# 故事梗概\n\n本轮新增内容。\n\n"
                "# 故事总梗概\n\n历史累计内容。\n\n"
                "# 正文接续点\n\n无\n",
                encoding="utf-8",
            )
            runner = self._runner(projects_root)
            with patch.object(workflow_runner, "PROJECTS_ROOT", projects_root):
                self.assertEqual("本轮新增内容。", runner.extract_summary_from_state(2))

    def test_sync_replaces_only_total_summary_section(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir)
            state_dir = projects_root / "novel" / "03_state"
            state_dir.mkdir(parents=True)
            (state_dir / "故事总梗概.md").write_text(
                "# 故事总梗概\n\n新的累计内容。\n", encoding="utf-8"
            )
            state_file = state_dir / "状态v2.md"
            state_file.write_text(
                "# 故事状态 v2\n\n"
                "# 故事梗概\n\n本轮新增内容。\n\n"
                "# 故事总梗概\n\n旧的累计内容。\n\n"
                "# 正文接续点\n\n无\n",
                encoding="utf-8",
            )
            runner = self._runner(projects_root)
            with patch.object(workflow_runner, "PROJECTS_ROOT", projects_root):
                self.assertTrue(runner.sync_summary_to_state(2))
            updated = state_file.read_text(encoding="utf-8")
            self.assertIn("# 故事梗概\n\n本轮新增内容。", updated)
            self.assertIn("# 故事总梗概\n\n新的累计内容。", updated)
            self.assertNotIn("旧的累计内容。", updated)

    def test_sync_preserves_backslashes_in_summary(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir)
            state_dir = projects_root / "novel" / "03_state"
            state_dir.mkdir(parents=True)
            (state_dir / "故事总梗概.md").write_text(
                "# 故事总梗概\n\n路径 C:\\story\\chapter，标记 \\1。\n",
                encoding="utf-8",
            )
            state_file = state_dir / "状态v2.md"
            state_file.write_text(
                "# 故事梗概\n\n本轮内容。\n\n# 故事总梗概\n\n旧内容。\n",
                encoding="utf-8",
            )
            runner = self._runner(projects_root)
            with patch.object(workflow_runner, "PROJECTS_ROOT", projects_root):
                self.assertTrue(runner.sync_summary_to_state(2))
            updated = state_file.read_text(encoding="utf-8")
            self.assertIn(r"路径 C:\story\chapter，标记 \1。", updated)

    def test_old_story_summary_heading_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir)
            state_dir = projects_root / "novel" / "03_state"
            state_dir.mkdir(parents=True)
            (state_dir / "状态v2.md").write_text(
                "# 故事状态 v2\n\n# 本轮故事梗概\n\n旧标题内容。\n",
                encoding="utf-8",
            )
            runner = self._runner(projects_root)
            with patch.object(workflow_runner, "PROJECTS_ROOT", projects_root):
                self.assertIsNone(runner.extract_summary_from_state(2))

    def test_sync_rejects_missing_total_summary_section(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            projects_root = Path(temp_dir)
            state_dir = projects_root / "novel" / "03_state"
            state_dir.mkdir(parents=True)
            (state_dir / "故事总梗概.md").write_text(
                "# 故事总梗概\n\n累计内容。\n", encoding="utf-8"
            )
            state_file = state_dir / "状态v2.md"
            state_file.write_text(
                "# 故事状态 v2\n\n# 故事梗概\n\n本轮内容。\n",
                encoding="utf-8",
            )
            runner = self._runner(projects_root)
            with patch.object(workflow_runner, "PROJECTS_ROOT", projects_root):
                self.assertFalse(runner.sync_summary_to_state(2))

if __name__ == "__main__":
    unittest.main()
