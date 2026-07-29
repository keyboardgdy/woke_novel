import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import run_workflow
import workflow_runner
from path_resolver import PathResolver, RULES_ROOT, STEP_FILE_MAP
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
        macro = (RULES_ROOT / "05a 幕次框架.md").read_text(encoding="utf-8")
        skeleton = (RULES_ROOT / "05b 幕次核心骨架.md").read_text(encoding="utf-8")
        self.assertIn("# 创意方案：[书名]", creative)
        self.assertIn("## 开篇设想", creative)
        self.assertIn("## 参考作品", creative)
        self.assertIn("幕次总数：N幕", macro)
        self.assertIn("章节数：N章", skeleton)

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

    def test_step_prompts_avoid_repeated_negative_instruction_language(self):
        negative_terms = re.compile(
            r"禁止|不得|不要|严禁|避免|不允许|绝不|不能|切勿|"
            r"不强制|无需|不必|不可|不再"
        )
        for step in STEP_FILES:
            content = (RULES_ROOT / STEP_FILES[step]).read_text(encoding="utf-8")
            with self.subTest(step=step):
                self.assertEqual([], negative_terms.findall(content))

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

    def test_creative_world_and_people_templates_center_lived_experience(self):
        creative = (RULES_ROOT / "01 创意方案生成.md").read_text(encoding="utf-8")
        world = (RULES_ROOT / "03 世界观与设定生成.md").read_text(encoding="utf-8")
        people = (RULES_ROOT / "04 人物档案与人物关系.md").read_text(encoding="utf-8")
        self.assertIn("关系阶段、生活变化、配角网络和多样场景", creative)
        self.assertIn("人物每天如何生活", world)
        self.assertIn("现实身份权限", world)
        self.assertIn("核心人物写得完整，配角按实际作用精简", people)
        self.assertIn("短篇：6人、8组关系以内", people)
        self.assertIn("ease_and_interest", people)
        self.assertNotIn("ease_and_attraction", people)
        self.assertIn("UTF-8 无 BOM", people)

    def test_planning_has_an_independent_review_step(self):
        review = (RULES_ROOT / "05c 全书规划审校.md").read_text(encoding="utf-8")
        self.assertIn("独立于前序规划会话", review)
        self.assertIn("可整体更新", review)
        self.assertIn("自动批准", review)
        self.assertIn("05c", STEP_FILES)

    def test_chapter_generation_reads_prose_and_original_promise(self):
        direction = (RULES_ROOT / "11 剧情生成方向指导.md").read_text(encoding="utf-8")
        prose = (RULES_ROOT / "14 正文创作.md").read_text(encoding="utf-8")
        for content in (direction, prose):
            self.assertIn("正文v{round-1}.md", content)
            self.assertIn("创意方案_{option_index}.md", content)
        self.assertIn("状态v{round-1}.md", prose)
        self.assertNotIn("读取：{baseline}/幕次框架.md", prose)
        self.assertNotIn("读取：{baseline}/核心骨架_{act_num}.md", prose)

    def test_chapter_planning_receives_only_the_current_narrative_unit(self):
        for filename in (
            "06 开篇剧情提取.md",
            "07 开篇剧情梗概.md",
            "11 剧情生成方向指导.md",
            "12 剧情梗概设计.md",
        ):
            content = (RULES_ROOT / filename).read_text(encoding="utf-8")
            with self.subTest(filename=filename):
                self.assertIn("## 当前叙事单元", content)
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

    def test_plot_step_is_an_independent_quality_gate(self):
        plot = (RULES_ROOT / "12 剧情梗概设计.md").read_text(encoding="utf-8")
        self.assertIn("作为独立的单章编辑", plot)
        self.assertIn("同步校正", plot)
        self.assertIn("自动批准", plot)
        self.assertIn("可想象的空间和活动", plot)

    def test_generation_review_and_writing_use_separate_sessions(self):
        source = Path(run_workflow.__file__).read_text(encoding="utf-8")
        for marker in (
            "creative_review",
            "plan_review",
            "opening_extract",
            "opening_review",
            "opening_write",
            "opening_body",
            "opening_state",
            'round_{round_num}_direction',
            'round_{round_num}_review',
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

    def test_resume_after_last_act_skeleton_runs_plan_review(self):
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

    def test_resume_after_plan_review_extracts_chapter_counts(self):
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
        (work_dir / "diagnose_001.md").write_text(
            "# 终稿批次诊断\n\n诊断完成：是\n", encoding="utf-8"
        )
        (work_dir / "structure_001.md").write_text(
            "# 结构重构批次报告\n\n结构重构完成：是\n\n"
            f"处理章节数：{chapter_count}\n",
            encoding="utf-8",
        )
        (work_dir / "style_001.md").write_text(
            "# 文风精修批次报告\n\n文风精修完成：是\n\n"
            f"处理章节数：{chapter_count}\n",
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
            (state_dir / "终稿重构报告.md").write_text(
                "# 全书终稿重构报告\n\n终稿重构完成：是\n\n处理章节数：2\n",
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
            (state_dir / "终稿重构报告.md").write_text(
                "# 全书终稿重构报告\n\n终稿重构完成：是\n\n处理章节数：1\n",
                encoding="utf-8",
            )
            ok, reason = runner._validate_final_revision()
            self.assertFalse(ok)
            self.assertIn("未修改任何正文", reason)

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
                    (work_dir / f"{phase}.md").write_text(
                        "# 终稿批次诊断\n\n诊断完成：是\n",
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
                    (work_dir / f"{phase}.md").write_text(
                        f"# 批次报告\n\n{marker}\n\n处理章节数：{count}\n",
                        encoding="utf-8",
                    )
                    if step == "19c":
                        target_block = brief.split(
                            "目标章节（本轮完成诊断或修改）：", 1
                        )[1].split("相邻上下文", 1)[0]
                        for line in target_block.splitlines():
                            if line.startswith("- "):
                                path = Path(line[2:])
                                path.write_text(
                                    path.read_text(encoding="utf-8")
                                    + "\n\n重构新增的具体人物反应。",
                                    encoding="utf-8",
                                )
                elif step == "19e":
                    (state_dir / "终稿重构报告.md").write_text(
                        "# 全书终稿重构报告\n\n终稿重构完成：是\n\n"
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
                "# 终稿批次诊断\n\n诊断完成：是\n",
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
                    },
                }
            )
            runner.make_display_id = lambda name: name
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
