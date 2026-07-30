# -*- coding: utf-8 -*-
"""
工作流运行器核心类 —— 三层架构：模板 + 变量替换 + CLI 执行。

所有显示都委托给 ui 模块（步骤卡片、耗时、错误/警告/成功提示）。
"""

import os
import subprocess
import sys
import time
import uuid
import re
import json
import glob
import shutil
import hashlib
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import ui
from ui import C, I, error, info, line, note, print_section, prompt as ui_prompt, step_header, \
    step_result, spinner, success, warn
from path_resolver import PathResolver, PROJECTS_ROOT, LOGS_ROOT, RULES_ROOT
from project_structure import ProjectStructure
from project_info import ProjectInfo, create_project_info
from narrative_contract import NarrativeContract

# 步骤定义（序号 -> 名称）
STEP_FILES = {
    "01": "01 创意方案生成.md",
    "02": "02 创意开发.md",
    "03": "03 世界观与设定生成.md",
    "04": "04 人物档案与人物关系.md",
    "04a": "04a 核心故事模型.md",
    "05": "05 故事主轴.md",
    "05a": "05a 幕次框架.md",
    "05b": "05b 幕次核心骨架.md",
    "05c": "05c 全书规划整合.md",
    "06": "06 开篇章节定锚.md",
    "07": "07 开篇场景因果设计.md",
    "08": "08 开篇正文实施指南.md",
    "09": "09 开篇正文创作.md",
    "10": "10 状态文档.md",
    "11": "11 章节状态对齐.md",
    "12": "12 场景因果设计.md",
    "13": "13 正文实施指南.md",
    "14": "14 正文创作.md",
    "15": "15 状态文档.md",
    "16": "16 故事梗概精简.md",
    "17": "17 幕次故事梗概精简.md",
    "18": "18 项目上下文.md",
    "19": "19 全书终稿重构.md",
    "19a": "19a 分批诊断.md",
    "19b": "19b 全书重构计划.md",
    "19c": "19c 分批结构重构.md",
    "19d": "19d 分批文风精修.md",
    "19e": "19e 全书终稿验收.md",
}

STEP_NAMES = {
    "01": "创意方案生成",
    "02": "创意开发",
    "03": "世界观与设定生成",
    "04": "人物档案与人物关系",
    "04a": "核心故事模型",
    "05": "故事主轴",
    "05a": "幕次框架",
    "05b": "幕次核心骨架",
    "05c": "全书规划整合",
    "06": "开篇章节定锚",
    "07": "开篇场景因果设计",
    "08": "开篇正文实施指南",
    "09": "开篇正文创作",
    "10": "状态文档",
    "11": "章节状态对齐",
    "12": "场景因果设计",
    "13": "正文实施指南",
    "14": "正文创作",
    "15": "状态文档",
    "16": "故事梗概精简",
    "17": "幕次故事梗概精简",
    "18": "项目上下文快照",
    "19": "全书终稿重构",
    "19a": "终稿分批诊断",
    "19b": "全书重构计划",
    "19c": "分批结构重构",
    "19d": "分批文风精修",
    "19e": "全书终稿验收",
}


# 所有步骤默认使用的系统提示词。执行时读取文件，避免代码与提示词出现两份真相源。
DEFAULT_SYSTEM_PROMPT_FILE = RULES_ROOT / "00 系统提示词.md"
FINAL_REVISION_REPORT = "终稿重构报告.md"
FINAL_REVISION_MARKER = "终稿重构完成：是"
FINAL_REVISION_BATCH_SIZE = 8
FINAL_REVISION_CONTRACT_VERSION = 2

# 这些标记不是格式装饰，而是让模型在落盘前显式证明：当前层仍由作者欲望
# 驱动，没有把核心设定降成偶尔出现的标签。
READER_CONTRACT_MARKERS = {
    "01": ("## 作者欲望映射", "## 核心设定不可替代性", "## 反背叛边界", "## 终局兑现"),
    "02": ("## 作者契约复述", "## 核心欲望发动机", "## 反背叛设计", "## 终局最大兑现"),
    "03": ("## 核心设定的行动特权", "## 规则必要性审计"),
    "04a": ("## 核心欲望发动机", "## 核心设定不可替代性", "## 主角尊严与成长边界"),
    "05": ("## 欲望兑现分布", "本节点兑现的核心体验：", "核心设定的不可替代作用："),
    "05a": ("## 各幕欲望兑现职责",),
    "05b": ("本章核心体验兑现：", "核心设定作用："),
}


# 中文数字解析（支持 0-99，兼容 "三"/"十"/"十二"/"二十"/"二十六" 等写法）
_CN_DIGITS = {'零': 0, '一': 1, '二': 2, '三': 3, '四': 4,
              '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}


def _parse_int_token(token: str) -> Optional[int]:
    """把阿拉伯数字或中文数字 token 解析成 int，失败返回 None（不抛异常）。"""
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token == '十':
        return 10
    if token.startswith('十'):
        rest = token[1:]
        if not rest:
            return 10
        d = _CN_DIGITS.get(rest)
        return 10 + d if d is not None else None
    if '十' in token:
        a, b = token.split('十', 1)
        tens = _CN_DIGITS.get(a)
        if tens is None:
            return None
        if not b:
            return tens * 10
        ones = _CN_DIGITS.get(b)
        return tens * 10 + ones if ones is not None else None
    return _CN_DIGITS.get(token)


def _prompt_int_fallback(label: str, hint: str = "") -> Optional[int]:
    """提取失败时让用户手动输入正整数。

    - 交互式 TTY：循环直到用户输入合法正整数；空回车 / `q` 视为主动跳过，返回 None。
    - 非交互环境（管道、CI）：直接 warn + 返回 None，不阻塞。
    - 任何异常（EOFError / KeyboardInterrupt）也视为跳过。

    返回的整数保证 > 0；跳过时返回 None，由调用方决定降级策略。
    """
    if not sys.stdin.isatty():
        warn(f"非交互环境，无法手动兜底输入「{label}」")
        return None

    line(color=C.DIM)
    warn(f"「{label}」自动提取失败，进入手动兜底输入")
    if hint:
        note(hint)
    note("提示：输入正整数确认；直接回车或输入 q 跳过（流程将降级处理）")

    def _valid(s: str) -> bool:
        s = s.strip()
        if s == "" or s.lower() == "q":
            return True  # 允许跳过
        return s.isdigit() and int(s) > 0

    try:
        raw = ui_prompt(f"请手动输入「{label}」", default="", validator=_valid)
    except (EOFError, KeyboardInterrupt):
        print()
        warn(f"已取消「{label}」的手动输入")
        return None

    raw = (raw or "").strip()
    if not raw or raw.lower() == "q":
        warn(f"用户跳过「{label}」的手动输入")
        return None

    n = int(raw)
    success(f"已手动设置「{label}」= {n}")
    return n


# ---------------------------------------------------------------------------
# 兜底抽取：多策略正则常量
# ---------------------------------------------------------------------------
# 围栏代码块：行首 3+ 个 ` 或 ~ 围起的内容；body 通过命名组提取。
_FENCE_RE = re.compile(
    r"(?ms)"
    r"(?:^|\n)"              # 围栏前必须是行首
    r"(?P<fence>`{3,}|~{3,})"  # 围栏字符（3+ 个 ` 或 ~）
    r"[^\n]*\n"               # 围栏行（语言标签可选）
    r"(?P<body>.*?)"          # body（非贪婪）
    r"(?<=\n)"                # body 末尾需有换行
    r"(?P=fence)"             # 同字符围栏关闭
    r"[ \t]*(?=\n|$)"         # 关闭符必须在行末
)

# 产物结束锚点：写入/输出行（模型常以这行表示已落盘）
_TAIL_LINE_RE = re.compile(
    r"(?m)^[ \t>]*[\*`]?\s*"
    r"(?:"
    r"写入[：:]|"
    r"输出(?:路径|文件|到)?[：:]|"
    r"已(?:写入|生成|落盘|完成)[：:]?|"
    r"(?:已)?保存(?:到|至)[：:]?|"
    r"File\s+written\s+(?:to|at)\s*:|"
    r"Wrote\s+.*?\s+to\s*:"
    r")"
    r"[^\n]*$",
    re.IGNORECASE,
)

# 收尾"成功"行：模型常用表情/中文短句表示完成
_DONE_LINE_RE = re.compile(
    r"(?m)^\s*(?:"
    r"✅|✓|"
    r"成功(?:完成|写入|生成|保存|落盘)?|"
    r"完成(?:任务|写入|生成|保存)?|"
    r"Done|Finished"
    r")[^\n]{0,40}$",
    re.IGNORECASE,
)

# 通用 H1（行首 `# ` 开头）
_H1_RE = re.compile(r"(?m)^#[ \t]+\S[^\n]*$")

# 产品标题锚点：模板里典型的 `# 第N章XXX` 模式
_PRODUCT_H1_RE = re.compile(
    r"(?m)^#[ \t]+第[一二三四五六七八九十百零\d]{1,4}\s*"
    r"(?:章|回|节|幕|卷|部|集)"
    r"[^\n]*$"
)

# 产物最小字节数（去除前后空白后），低于此值视为非真产物
_MIN_PRODUCT_BYTES = 200


class WorkflowRunner:
    """工作流运行器 - 三层架构"""

    def __init__(self, project_name: str, genre: str = "都市", dry_run: bool = False,
                 auto_create: bool = True, max_retries: int = 3,
                 novel_size: str = "中篇", target_word_count: int = 300_000,
                 provider: str = "claude", user_description: str = ""):
        self.project_name = project_name
        self.genre = genre
        self.dry_run = dry_run
        self.provider = self._normalize_provider(provider)
        self.user_description = (user_description or "").strip()
        self.novel_size = novel_size
        self.target_word_count = target_word_count
        self.round = 1
        self.option_index = None  # 当前选中的创意方案编号
        self.ref_works = ""  # 从创意方案提取的参考作品，用于提示词渲染
        self._step_sequence = 0  # 全局步骤序号
        self._current_act_num = None  # 当前幕次
        self._session_counter = 0  # 会话序号
        self._session_number_map = {}  # display_id → 会话编号

        # 失败重试配置：步骤失败时自动重试次数（不含首次），指数退避 2s/4s/8s
        self.max_retries = max_retries
        self._retry_backoff_base = 2.0

        # 干运行默认章节数配置
        self._dry_default_chapter_counts = [12, 10, 8]  # 各幕章节数默认值
        self._dry_default_act_count = 3  # 幕次总数默认值
        self._dry_default_total_chapters = 30  # 总章节数默认值

        # 自动创建项目结构
        if auto_create:
            self.project_structure = ProjectStructure(project_name, PROJECTS_ROOT)
            self.project_structure.create()

        # 创建路径解析器
        self.path_resolver = PathResolver(project_name, genre,
                                          novel_size=novel_size,
                                          target_word_count=target_word_count)

        # 项目信息管理
        self.project_info = ProjectInfo(project_name)
        if not self.project_info.info_file.exists():
            self.project_info.initialize(genre, novel_size=novel_size,
                                         target_word_count=target_word_count,
                                         user_description=self.user_description)
            self.genre = genre
        else:
            # 从项目信息文件读取已保存的数据
            self.genre = self.project_info.genre or genre
            self.novel_size = self.project_info.novel_size or novel_size
            self.target_word_count = self.project_info.target_word_count or target_word_count
            self.option_index = self.project_info.selected_option
            self.ref_works = self.project_info.ref_works or ""
            self.round = self.project_info.current_round
            saved_description = self.project_info.user_description or ""
            if self.user_description and not saved_description:
                self.project_info.update(user_description=self.user_description)
                saved_description = self.user_description
            self.user_description = saved_description or self.user_description
            # 同步到 path_resolver（构造时已用入参建过，这里覆盖成项目档案里的值）
            self.path_resolver.novel_size = self.novel_size
            self.path_resolver.target_word_count = self.target_word_count

        # 续跑续编号：扫日志目录恢复 _step_sequence，让 continue / 多次
        # single 之间的日志序号连续，不重置为 0。
        self._restore_step_sequence()

        # 会话管理
        self._session_uuids: Dict[str, str] = {}

    def make_display_id(self, session_name: str) -> str:
        """生成会话ID"""
        return f"novel_{self.project_name}_{session_name}"

    def narrative_contract(self) -> NarrativeContract:
        """返回绑定当前项目路径的作者叙事契约。项目改名后也能自动重绑。"""
        return NarrativeContract(self.path_resolver.project_root)

    def recover_user_description_from_logs(self) -> str:
        """为旧项目从最早的步骤01日志恢复作者原话。

        旧版没有把 ``user_description`` 写入项目档案，但完整渲染 Prompt
        保存在日志中。只读最早一次创意日志，避免把后续模型摘要误当作者输入。
        """
        log_dir = LOGS_ROOT / self.project_name
        if not log_dir.is_dir():
            return ""
        candidates = sorted(
            log_dir.glob("*_step_01_*.log"),
            key=lambda path: (
                int(path.name.split("_", 1)[0])
                if path.name.split("_", 1)[0].isdigit()
                else 10**9
            ),
        )
        pattern = re.compile(r"(?m)^用户描述[：:]\s*(.*?)\s*$")
        for path in candidates:
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            match = pattern.search(text)
            if match:
                value = match.group(1).strip()
                if value and value != "无":
                    return value
        return ""

    def ensure_narrative_contract(
        self, user_description: str = ""
    ) -> NarrativeContract:
        """建立或加载生成前欲望契约，并迁移旧项目。"""
        contract = self.narrative_contract()
        supplied = (user_description or "").strip()
        persisted = self.project_info.user_description or self.user_description
        # 契约一旦存在，其中的 original_intent 就是唯一不可变原话。
        # 后来的 CLI 参数只能补空白，不能制造 `.project_info.json` 与契约
        # 各持一套“作者原意”的双重真相。
        recovered = (
            contract.original_intent
            or supplied
            or persisted
            or self.recover_user_description_from_logs()
        )
        if recovered and recovered != self.project_info.user_description:
            self.project_info.update(user_description=recovered)
        self.user_description = recovered

        legacy_project = not contract.exists and bool(self.project_info.last_step)
        contract.initialize(
            recovered,
            self.genre,
            self.novel_size,
            self.target_word_count,
            legacy_project=legacy_project,
        )
        if legacy_project:
            backup = contract.backup_legacy_planning()
            if backup:
                warn(f"旧版未审批规划已备份：{backup}")
        return contract

    def _restore_step_sequence(self) -> None:
        """从 ``logs/<project>/`` 扫描已有日志，恢复 ``_step_sequence``。

        ``_step_sequence`` 用于给日志文件编号（如 ``77_step_13_...``），
        之前在 ``__init__`` 固定置 0 会导致每次 ``continue`` / 每次
        ``single`` 启动新 ``WorkflowRunner`` 后日志都从 ``1_`` 重新开始。
        改成本方法后，新 runner 会在已有日志中找最大 seq 并从下一个
        开始，确保全局连续。

        - 扫不到匹配文件时保持默认 0（首次跑、或者日志被清空）；
        - 非法前缀（如手动改名的文件）会被忽略；
        - 不会动 ``_session_uuids``，因此续接 session 的行为不变。
        """
        log_dir = LOGS_ROOT / self.project_name
        if not log_dir.is_dir():
            return
        max_seq = 0
        pattern = re.compile(r"^(\d+)_step_")
        for log_file in log_dir.glob("*_step_*.log"):
            m = pattern.match(log_file.name)
            if not m:
                continue
            try:
                n = int(m.group(1))
            except ValueError:
                continue
            if n > max_seq:
                max_seq = n
        if max_seq and max_seq > self._step_sequence:
            self._step_sequence = max_seq

    def load_step_template(self, step: str) -> str:
        """第一层：加载 .md 模板"""
        return self.path_resolver.load_step_template(step)

    @staticmethod
    def load_system_prompt() -> str:
        """加载默认系统提示词；缺失或为空时拒绝执行步骤。"""
        if not DEFAULT_SYSTEM_PROMPT_FILE.is_file():
            raise FileNotFoundError(f"系统提示词不存在: {DEFAULT_SYSTEM_PROMPT_FILE}")

        system_prompt = DEFAULT_SYSTEM_PROMPT_FILE.read_text(encoding="utf-8").strip()
        if not system_prompt:
            raise ValueError(f"系统提示词为空: {DEFAULT_SYSTEM_PROMPT_FILE}")
        return system_prompt

    def compose_execution_prompt(self, step_prompt: str) -> str:
        """将文件化系统提示词置于已解析的当前步骤模板之前。"""
        if not step_prompt.strip():
            raise ValueError("当前步骤模板为空")

        contract = self.narrative_contract()
        contract_directive = ""
        if contract.exists:
            contract_path = str(contract.path.resolve()).replace("\\", "/")
            contract_directive = (
                "\n\n# 作者欲望最高优先级\n\n"
                f"首先读取：{contract_path}\n\n"
                "其中 original_intent 是不可改写的作者原话，locked_decisions "
                "是作者逐题裁决后的最高创作约束。后续规划、结构完整性、题材惯例、参考作品和"
                "模型自认为更成熟的主题都必须为它服务。若当前任务会把作者"
                "想看的体验改写成需要被纠正的缺陷，停止写入并报告冲突。"
            )

        return (
            self.load_system_prompt()
            + contract_directive
            + "\n\n---\n\n"
            + "# 当前步骤模板\n\n"
            + step_prompt.lstrip()
        )

    def resolve_prompt(self, template: str, option_index: int = None, user_description: str = "",
                       ref_works: str = None, act_num: int = None, phase: Optional[str] = None,
                       novel_size: str = None, target_word_count: int = None) -> str:
        """第二层：替换 {变量} 为实际路径"""
        if option_index is None:
            option_index = self.option_index
        if ref_works is None:
            ref_works = self.ref_works
        return self.path_resolver.resolve(template, round_num=self.round, option_index=option_index,
                                          user_description=user_description, ref_works=ref_works,
                                          act_num=act_num, phase=phase,
                                          novel_size=novel_size or self.novel_size,
                                          target_word_count=target_word_count or self.target_word_count)

    @staticmethod
    def _extract_expected_output_patterns(rendered_step_prompt: str) -> List[str]:
        """从已渲染模板的“输出路径”行提取绝对路径或 glob。"""
        patterns = []
        for raw in re.findall(r"(?m)^输出路径[：:]\s*(.+?)\s*$", rendered_step_prompt):
            value = raw.strip().strip("`").strip()
            if value:
                patterns.append(value)
        return patterns

    @staticmethod
    def _validate_step_outputs(patterns: List[str]) -> tuple[bool, str]:
        """验证声明产物是否已落到声明路径。"""
        if not patterns:
            return False, "模板没有声明任何“输出路径”"

        for pattern in patterns:
            matches = [Path(match) for match in glob.glob(pattern) if Path(match).is_file()]
            if not matches:
                return False, f"未生成声明产物: {pattern}"

        return True, ""

    @staticmethod
    def _ordered_chapter_files(output_dir: Path) -> List[Path]:
        """按正文版本号返回直接位于输出目录的章节文件。"""
        chapters = []
        for path in Path(output_dir).glob("正文v*.md"):
            match = re.fullmatch(r"正文v(\d+)\.md", path.name)
            if path.is_file() and match:
                chapters.append((int(match.group(1)), path))
        return [path for _, path in sorted(chapters)]

    def _prepare_final_revision(self) -> tuple[bool, str]:
        """为步骤 19 保存一次性原稿备份，并准备批处理工作目录。"""
        output_dir = Path(self.path_resolver.output_dir)
        state_dir = Path(self.path_resolver.state_dir)
        chapters = self._ordered_chapter_files(output_dir)
        if not chapters:
            return False, f"未找到待重构正文: {output_dir}/正文v*.md"

        backup_dir = output_dir / ".pre_step19_backup"
        chapter_names = [path.name for path in chapters]
        if backup_dir.exists():
            backup_names = [
                path.name for path in self._ordered_chapter_files(backup_dir)
            ]
            if backup_names != chapter_names:
                return False, (
                    "终稿备份与当前章节集合不一致；"
                    f"备份={backup_names}，当前={chapter_names}"
                )
        else:
            temp_backup = output_dir / f".pre_step19_backup-{uuid.uuid4().hex}"
            try:
                temp_backup.mkdir(parents=False, exist_ok=False)
                for chapter in chapters:
                    shutil.copy2(chapter, temp_backup / chapter.name)
                (temp_backup / "manifest.json").write_text(
                    json.dumps(
                        {
                            "created_at": datetime.now().isoformat(),
                            "chapters": chapter_names,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                temp_backup.replace(backup_dir)
                self.project_info.update(final_revision_backup=str(backup_dir))
            except OSError as exc:
                return False, f"创建终稿重构备份失败: {exc}"

        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "终稿重构").mkdir(parents=True, exist_ok=True)
        return True, ""

    @staticmethod
    def _validate_revision_report(
        report_path: Path, marker: str, expected_count: int = None,
        expected_names: List[str] = None,
    ) -> tuple[bool, str]:
        if not report_path.is_file():
            return False, f"缺少批次报告: {report_path}"
        content = report_path.read_text(encoding="utf-8")
        if not re.search(rf"(?m)^{re.escape(marker)}\s*$", content):
            return False, f"报告缺少完成标记: {marker}"
        if expected_count is not None:
            count_match = re.search(
                r"(?m)^处理章节数[：:]\s*(\d+)\s*$", content
            )
            if not count_match or int(count_match.group(1)) != expected_count:
                return False, (
                    f"报告处理章节数与批次不一致: {report_path.name}"
                )
        if expected_names is not None:
            names_match = re.search(
                r"(?m)^处理章节[：:]\s*(.+?)\s*$", content
            )
            actual_names = (
                re.findall(r"正文v\d+\.md", names_match.group(1))
                if names_match else []
            )
            if actual_names != expected_names:
                return False, (
                    f"报告处理章节列表与批次不一致: {report_path.name}"
                )
        return True, ""

    @staticmethod
    def _chapter_hashes(chapters: List[Path]) -> Dict[str, str]:
        """返回章节集合的稳定哈希，用于约束步骤 19 的读写边界。"""
        return {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in chapters
        }

    def _write_revision_snapshot(
        self, phase: str, chapters: List[Path]
    ) -> Path:
        """在内部阶段第一次执行前保存哈希；重试时保留最初快照。"""
        work_dir = Path(self.path_resolver.state_dir) / "终稿重构"
        snapshot_dir = work_dir / ".snapshots"
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        path = snapshot_dir / f"{phase}.json"
        if not path.exists():
            path.write_text(
                json.dumps(
                    {
                        "phase": phase,
                        "chapters": self._chapter_hashes(chapters),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        return path

    def _validate_revision_scope(
        self, phase: str, chapters: List[Path],
        target_names: List[str] = None, read_only: bool = False,
    ) -> tuple[bool, str]:
        """验证阶段没有越界改写，并确认写入阶段覆盖全部目标章节。"""
        snapshot_path = (
            Path(self.path_resolver.state_dir)
            / "终稿重构" / ".snapshots" / f"{phase}.json"
        )
        if not snapshot_path.is_file():
            return False, f"缺少步骤 19 阶段快照: {snapshot_path}"
        try:
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            before = snapshot["chapters"]
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            return False, f"步骤 19 阶段快照无效: {snapshot_path}: {exc}"

        after = self._chapter_hashes(chapters)
        if list(before) != list(after):
            return False, f"{phase} 改变了章节文件集合"

        changed = {
            name for name, digest in after.items()
            if before.get(name) != digest
        }
        if read_only:
            if changed:
                return False, (
                    f"{phase} 是只读阶段，却修改了正文: "
                    + "、".join(sorted(changed))
                )
            return True, ""

        expected = set(target_names or [])
        unexpected = changed - expected
        if unexpected:
            return False, (
                f"{phase} 修改了批次外正文: "
                + "、".join(sorted(unexpected))
            )
        missing = expected - changed
        if missing:
            return False, (
                f"{phase} 未实际更新全部目标正文: "
                + "、".join(sorted(missing))
            )
        return True, ""

    @staticmethod
    def _final_revision_batches(
        chapters: List[Path], batch_size: int = FINAL_REVISION_BATCH_SIZE
    ) -> List[List[Path]]:
        return [
            chapters[index:index + batch_size]
            for index in range(0, len(chapters), batch_size)
        ]

    @staticmethod
    def _final_revision_batch_brief(
        chapters: List[Path], batch_index: int,
        batch_size: int = FINAL_REVISION_BATCH_SIZE,
    ) -> str:
        batches = WorkflowRunner._final_revision_batches(chapters, batch_size)
        targets = batches[batch_index]
        start = batch_index * batch_size
        end = start + len(targets)
        context = []
        if start > 0:
            context.append(chapters[start - 1])
        if end < len(chapters):
            context.append(chapters[end])

        target_lines = "\n".join(f"- {path.as_posix()}" for path in targets)
        context_lines = (
            "\n".join(f"- {path.as_posix()}" for path in context)
            if context else "- 无"
        )
        return (
            f"批次：{batch_index + 1} / {len(batches)}\n"
            f"目标章节数：{len(targets)}\n\n"
            "目标章节（本轮完成诊断或修改）：\n"
            f"{target_lines}\n\n"
            "相邻上下文（用于接口参照，文件内容保持原样）：\n"
            f"{context_lines}"
        )

    def _write_final_revision_inventory(self, chapters: List[Path]) -> Path:
        """写出供 19e 使用的机械章节清单。"""
        output_dir = Path(self.path_resolver.output_dir)
        backup_dir = output_dir / ".pre_step19_backup"
        work_dir = Path(self.path_resolver.state_dir) / "终稿重构"
        inventory = []
        for index, current in enumerate(chapters, start=1):
            original = backup_dir / current.name
            current_bytes = current.read_bytes()
            original_bytes = original.read_bytes()
            current_text = current_bytes.decode("utf-8")
            inventory.append(
                {
                    "index": index,
                    "file": current.name,
                    "original_sha256": hashlib.sha256(original_bytes).hexdigest(),
                    "current_sha256": hashlib.sha256(current_bytes).hexdigest(),
                    "changed": current_bytes != original_bytes,
                    "characters": len(current_text),
                    "h1_count": len(re.findall(r"(?m)^#\s+\S", current_text)),
                }
            )
        path = work_dir / "章节清单.json"
        path.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now().isoformat(),
                    "chapter_count": len(chapters),
                    "chapters": inventory,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return path

    def _validate_final_revision_inventory(
        self, chapters: List[Path]
    ) -> tuple[bool, str]:
        """确认 19e 验收期间正文和章节集合保持不变。"""
        inventory_path = (
            Path(self.path_resolver.state_dir) / "终稿重构" / "章节清单.json"
        )
        if not inventory_path.is_file():
            return False, f"缺少终稿章节清单: {inventory_path}"
        try:
            inventory = json.loads(
                inventory_path.read_text(encoding="utf-8")
            )
            records = inventory["chapters"]
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            return False, f"终稿章节清单无效: {inventory_path}: {exc}"

        expected = {
            item.get("file"): item.get("current_sha256")
            for item in records
            if isinstance(item, dict)
        }
        current = self._chapter_hashes(chapters)
        if (
            inventory.get("chapter_count") != len(chapters)
            or list(expected) != list(current)
        ):
            return False, "19e 验收期间章节文件集合发生变化"
        changed = [
            name for name, digest in current.items()
            if expected.get(name) != digest
        ]
        if changed:
            return False, (
                "19e 是只读验收阶段，却修改了正文: "
                + "、".join(changed)
            )
        return True, ""

    def run_final_revision_phase(self) -> bool:
        """把逻辑步骤 19 编排为可续跑的诊断、计划、重构、精修和验收。"""
        if self.dry_run:
            note("干运行：跳过步骤 19 的正文批处理调用")
            self.project_info.mark_step_completed("19", round_num=self.round)
            return True

        if self.project_info.get("final_revision_complete", False):
            valid, reason = self._validate_final_revision()
            if valid:
                note("步骤 19 已完成且终稿验收仍有效")
                return True
            warn(f"既有终稿完成状态失效，将重新进入验收：{reason}")
            progress = self.project_info.get("final_revision_progress", {})
            progress.update(stage="final", index=0)
            self.project_info.update(
                final_revision_complete=False,
                final_revision_progress=progress,
            )

        existing_progress = self.project_info.get("final_revision_progress")
        expected_backup = (
            Path(self.path_resolver.output_dir) / ".pre_step19_backup"
        )
        if existing_progress and not expected_backup.is_dir():
            error("步骤 19 已有批次断点，但原稿备份目录缺失")
            return False

        prepared, prepare_error = self._prepare_final_revision()
        if not prepared:
            error(f"步骤 19 准备失败：{prepare_error}")
            return False

        output_dir = Path(self.path_resolver.output_dir)
        state_dir = Path(self.path_resolver.state_dir)
        work_dir = state_dir / "终稿重构"
        chapters = self._ordered_chapter_files(output_dir)
        chapter_names = [path.name for path in chapters]
        batch_size = FINAL_REVISION_BATCH_SIZE
        batches = self._final_revision_batches(chapters, batch_size)

        progress = self.project_info.get("final_revision_progress")
        if (
            progress
            and progress.get("contract_version")
            != FINAL_REVISION_CONTRACT_VERSION
        ):
            warn("检测到旧版步骤 19 断点，将按新版校验契约重新诊断")
            progress = None
            self.project_info.update(
                final_revision_complete=False,
                final_revision_progress=None,
            )
        if progress:
            if (
                progress.get("chapter_names") != chapter_names
                or progress.get("batch_size") != batch_size
            ):
                error("步骤 19 断点与当前章节集合或批次大小不一致")
                return False
        else:
            progress = {
                "stage": "diagnose",
                "index": 0,
                "chapter_names": chapter_names,
                "batch_size": batch_size,
                "batch_count": len(batches),
                "contract_version": FINAL_REVISION_CONTRACT_VERSION,
            }
            self.project_info.update(final_revision_progress=progress)

        # run_step 会先标记内部步骤完成，再由编排器推进 progress。若进程恰好
        # 在两次写入之间中断，用已验证的报告对账，避免无谓重写同一批。
        last_internal_step = self.project_info.get("last_step")
        last_internal_phase = self.project_info.get("last_step_phase")
        reconciled = False
        if (
            last_internal_step == "19a"
            and progress.get("stage") == "diagnose"
            and isinstance(last_internal_phase, str)
        ):
            match = re.fullmatch(r"diagnose_(\d{3})", last_internal_phase)
            if match:
                completed_index = int(match.group(1))
                report_path = work_dir / f"{last_internal_phase}.md"
                valid = False
                if 1 <= completed_index <= len(batches):
                    target_names = [
                        path.name for path in batches[completed_index - 1]
                    ]
                    valid, _ = self._validate_revision_report(
                        report_path,
                        "诊断完成：是",
                        expected_count=len(target_names),
                        expected_names=target_names,
                    )
                    if valid:
                        valid, _ = self._validate_revision_scope(
                            last_internal_phase, chapters, read_only=True
                        )
                if valid and completed_index > int(progress.get("index", 0)):
                    progress.update(stage="diagnose", index=completed_index)
                    reconciled = True
        elif (
            last_internal_step == "19b"
            and progress.get("stage") == "plan"
        ):
            valid, _ = self._validate_revision_report(
                work_dir / "全书重构计划.md", "重构计划完成：是"
            )
            if valid:
                valid, _ = self._validate_revision_scope(
                    "plan", chapters, read_only=True
                )
            if valid:
                progress.update(stage="structure", index=0)
                reconciled = True
        elif (
            last_internal_step in {"19c", "19d"}
            and isinstance(last_internal_phase, str)
        ):
            stage_name = "structure" if last_internal_step == "19c" else "style"
            marker = (
                "结构重构完成：是"
                if last_internal_step == "19c" else "文风精修完成：是"
            )
            match = re.fullmatch(fr"{stage_name}_(\d{{3}})", last_internal_phase)
            if match and progress.get("stage") == stage_name:
                completed_index = int(match.group(1))
                if 1 <= completed_index <= len(batches):
                    valid, _ = self._validate_revision_report(
                        work_dir / f"{last_internal_phase}.md",
                        marker,
                        expected_count=len(batches[completed_index - 1]),
                        expected_names=[
                            path.name for path in batches[completed_index - 1]
                        ],
                    )
                    if valid:
                        valid, _ = self._validate_revision_scope(
                            last_internal_phase,
                            chapters,
                            target_names=[
                                path.name
                                for path in batches[completed_index - 1]
                            ],
                        )
                    if valid and completed_index > int(progress.get("index", 0)):
                        progress.update(stage=stage_name, index=completed_index)
                        reconciled = True
        elif (
            last_internal_step == "19e"
            and progress.get("stage") == "final"
        ):
            valid, _ = self._validate_final_revision()
            if valid:
                progress.update(stage="complete", index=0)
                reconciled = True
        if reconciled:
            self.project_info.update(final_revision_progress=progress)

        def save_progress(stage: str, index: int) -> None:
            progress.update(stage=stage, index=index)
            self.project_info.update(final_revision_progress=progress)

        def clear_report(path: Path) -> bool:
            try:
                if path.exists():
                    path.unlink()
                return True
            except OSError as exc:
                error(f"无法清理旧终稿批次报告 {path}: {exc}")
                return False

        stage = progress.get("stage", "diagnose")
        index = int(progress.get("index", 0))
        valid_stages = {"diagnose", "plan", "structure", "style", "final", "complete"}
        if stage not in valid_stages:
            error(f"无法识别的步骤 19 断点阶段: {stage}")
            return False

        if stage == "complete":
            valid, reason = self._validate_final_revision()
            if not valid:
                error(f"步骤 19 完成状态校验失败：{reason}")
                return False
            self.project_info.mark_step_completed("19", round_num=self.round)
            self.project_info.update(final_revision_complete=True)
            return True

        if stage == "diagnose":
            for batch_index in range(index, len(batches)):
                phase = f"diagnose_{batch_index + 1:03d}"
                report_path = work_dir / f"{phase}.md"
                if not clear_report(report_path):
                    return False
                self._write_revision_snapshot(phase, chapters)
                note(f"步骤 19a · 诊断批次 {batch_index + 1}/{len(batches)}")
                if not self.run_step(
                    "19a",
                    self.make_display_id(f"final_{phase}"),
                    user_description=self._final_revision_batch_brief(
                        chapters, batch_index, batch_size
                    ),
                    phase=phase,
                ):
                    return False
                valid, reason = self._validate_revision_report(
                    report_path,
                    "诊断完成：是",
                    expected_count=len(batches[batch_index]),
                    expected_names=[
                        path.name for path in batches[batch_index]
                    ],
                )
                if not valid:
                    error(reason)
                    return False
                valid, reason = self._validate_revision_scope(
                    phase, chapters, read_only=True
                )
                if not valid:
                    error(reason)
                    return False
                save_progress("diagnose", batch_index + 1)
            save_progress("plan", 0)
            stage, index = "plan", 0

        if stage == "plan":
            plan_path = work_dir / "全书重构计划.md"
            if not clear_report(plan_path):
                return False
            self._write_revision_snapshot("plan", chapters)
            note("步骤 19b · 汇总全书重构计划")
            if not self.run_step(
                "19b", self.make_display_id("final_plan"), phase="plan"
            ):
                return False
            valid, reason = self._validate_revision_report(
                plan_path, "重构计划完成：是"
            )
            if not valid:
                error(reason)
                return False
            valid, reason = self._validate_revision_scope(
                "plan", chapters, read_only=True
            )
            if not valid:
                error(reason)
                return False
            save_progress("structure", 0)
            stage, index = "structure", 0

        if stage == "structure":
            for batch_index in range(index, len(batches)):
                phase = f"structure_{batch_index + 1:03d}"
                report_path = work_dir / f"{phase}.md"
                if not clear_report(report_path):
                    return False
                self._write_revision_snapshot(phase, chapters)
                note(f"步骤 19c · 结构重构批次 {batch_index + 1}/{len(batches)}")
                if not self.run_step(
                    "19c",
                    self.make_display_id(f"final_{phase}"),
                    user_description=self._final_revision_batch_brief(
                        chapters, batch_index, batch_size
                    ),
                    phase=phase,
                ):
                    return False
                valid, reason = self._validate_revision_report(
                    report_path,
                    "结构重构完成：是",
                    expected_count=len(batches[batch_index]),
                    expected_names=[
                        path.name for path in batches[batch_index]
                    ],
                )
                if not valid:
                    error(reason)
                    return False
                valid, reason = self._validate_revision_scope(
                    phase,
                    chapters,
                    target_names=[
                        path.name for path in batches[batch_index]
                    ],
                )
                if not valid:
                    error(reason)
                    return False
                save_progress("structure", batch_index + 1)
            save_progress("style", 0)
            stage, index = "style", 0

        if stage == "style":
            for batch_index in range(index, len(batches)):
                phase = f"style_{batch_index + 1:03d}"
                report_path = work_dir / f"{phase}.md"
                if not clear_report(report_path):
                    return False
                self._write_revision_snapshot(phase, chapters)
                note(f"步骤 19d · 文风精修批次 {batch_index + 1}/{len(batches)}")
                if not self.run_step(
                    "19d",
                    self.make_display_id(f"final_{phase}"),
                    user_description=self._final_revision_batch_brief(
                        chapters, batch_index, batch_size
                    ),
                    phase=phase,
                ):
                    return False
                valid, reason = self._validate_revision_report(
                    report_path,
                    "文风精修完成：是",
                    expected_count=len(batches[batch_index]),
                    expected_names=[
                        path.name for path in batches[batch_index]
                    ],
                )
                if not valid:
                    error(reason)
                    return False
                valid, reason = self._validate_revision_scope(
                    phase,
                    chapters,
                    target_names=[
                        path.name for path in batches[batch_index]
                    ],
                )
                if not valid:
                    error(reason)
                    return False
                save_progress("style", batch_index + 1)
            save_progress("final", 0)
            stage, index = "final", 0

        if stage == "final":
            self._write_revision_snapshot("final", chapters)
            self._write_final_revision_inventory(chapters)
            final_report = state_dir / FINAL_REVISION_REPORT
            if not clear_report(final_report):
                return False
            note("步骤 19e · 全书终稿验收")
            if not self.run_step(
                "19e", self.make_display_id("final_acceptance"), phase="final"
            ):
                return False
            valid, reason = self._validate_final_revision()
            if not valid:
                error(f"步骤 19e 机械验收失败：{reason}")
                return False
            save_progress("complete", 0)

        self.project_info.mark_step_completed("19", round_num=self.round)
        self.project_info.update(final_revision_complete=True)
        success(
            f"步骤 19 完成：{len(chapters)} 章，"
            f"{len(batches)} 个批次，已通过终稿验收"
        )
        return True

    def _validate_final_revision(self) -> tuple[bool, str]:
        """验证步骤 19 的完成标记、章节集合、非空正文与实际改写。"""
        output_dir = Path(self.path_resolver.output_dir)
        state_dir = Path(self.path_resolver.state_dir)
        backup_dir = output_dir / ".pre_step19_backup"
        report_path = state_dir / FINAL_REVISION_REPORT

        if not report_path.is_file():
            return False, f"缺少终稿重构报告: {report_path}"
        report = report_path.read_text(encoding="utf-8")
        conclusion_match = re.search(
            r"(?m)^验收结论[：:]\s*(通过|待修复)\s*$", report
        )
        if not conclusion_match or conclusion_match.group(1) != "通过":
            return False, "终稿报告的验收结论不是“通过”"
        unresolved = {}
        for label in ("未解决结构性问题数", "未解决机械性问题数"):
            match = re.search(
                rf"(?m)^{label}[：:]\s*(\d+)\s*$", report
            )
            if not match:
                return False, f"终稿报告缺少机器可读字段: {label}"
            unresolved[label] = int(match.group(1))
        if any(unresolved.values()):
            return False, (
                "终稿报告仍有未解决问题: "
                + "，".join(f"{key}={value}" for key, value in unresolved.items())
            )
        if not re.search(
            rf"(?m)^{re.escape(FINAL_REVISION_MARKER)}\s*$", report
        ):
            return False, f"终稿报告缺少完成标记: {FINAL_REVISION_MARKER}"

        current = self._ordered_chapter_files(output_dir)
        backup = self._ordered_chapter_files(backup_dir)
        if [path.name for path in current] != [path.name for path in backup]:
            return False, "终稿重构改变了章节文件集合"

        inventory_valid, inventory_reason = (
            self._validate_final_revision_inventory(current)
        )
        if not inventory_valid:
            return False, inventory_reason
        final_snapshot = (
            state_dir / "终稿重构" / ".snapshots" / "final.json"
        )
        if final_snapshot.is_file():
            scope_valid, scope_reason = self._validate_revision_scope(
                "final", current, read_only=True
            )
            if not scope_valid:
                return False, scope_reason

        count_match = re.search(r"(?m)^处理章节数[：:]\s*(\d+)\s*$", report)
        if not count_match or int(count_match.group(1)) != len(current):
            return False, "终稿报告中的处理章节数与实际章节集合不一致"

        for chapter in current:
            content = chapter.read_text(encoding="utf-8")
            if len(content.strip()) < 100:
                return False, f"重构后章节内容过短: {chapter.name}"
            if len(re.findall(r"(?m)^#\s+\S", content)) != 1:
                return False, f"重构后章节一级标题数量异常: {chapter.name}"

        unchanged = [
            current_path.name
            for current_path, backup_path in zip(current, backup)
            if current_path.read_bytes() == backup_path.read_bytes()
        ]
        if unchanged:
            return False, (
                "终稿重构未实际改写全部正文: "
                + "、".join(unchanged)
            )

        work_dir = state_dir / "终稿重构"
        batch_count = len(
            self._final_revision_batches(current, FINAL_REVISION_BATCH_SIZE)
        )
        required_reports = [
            (
                work_dir / f"diagnose_{index:03d}.md",
                "诊断完成：是",
                len(self._final_revision_batches(
                    current, FINAL_REVISION_BATCH_SIZE
                )[index - 1]),
                [
                    path.name for path in self._final_revision_batches(
                        current, FINAL_REVISION_BATCH_SIZE
                    )[index - 1]
                ],
            )
            for index in range(1, batch_count + 1)
        ]
        required_reports.extend(
            (
                work_dir / f"structure_{index:03d}.md",
                "结构重构完成：是",
                len(self._final_revision_batches(
                    current, FINAL_REVISION_BATCH_SIZE
                )[index - 1]),
                [
                    path.name for path in self._final_revision_batches(
                        current, FINAL_REVISION_BATCH_SIZE
                    )[index - 1]
                ],
            )
            for index in range(1, batch_count + 1)
        )
        required_reports.extend(
            (
                work_dir / f"style_{index:03d}.md",
                "文风精修完成：是",
                len(self._final_revision_batches(
                    current, FINAL_REVISION_BATCH_SIZE
                )[index - 1]),
                [
                    path.name for path in self._final_revision_batches(
                        current, FINAL_REVISION_BATCH_SIZE
                    )[index - 1]
                ],
            )
            for index in range(1, batch_count + 1)
        )
        for path, marker, expected_count, expected_names in required_reports:
            valid, reason = self._validate_revision_report(
                path, marker, expected_count, expected_names
            )
            if not valid:
                return False, reason
        plan_path = work_dir / "全书重构计划.md"
        valid, reason = self._validate_revision_report(
            plan_path, "重构计划完成：是"
        )
        if not valid:
            return False, reason

        return True, ""

    @staticmethod
    def _strip_thinking_blocks(stdout: str) -> str:
        """剥离 Codex 等后端输出的 ``<thinking>...</thinking>`` 思考块。

        - 完整块（带 ``</thinking>`` 结束标签）整体移除；
        - 半截块（只有 ``<thinking>`` 开标签）仅移除开标签，保留后续
          内容，避免把真正写在思考块外的产物一起吞掉。
        """
        # 完整块
        stdout = re.sub(r"(?s)<thinking\b[^>]*>.*?</thinking>", "", stdout)
        # 半截块：仅去掉开标签
        stdout = re.sub(r"<thinking\b[^>]*>", "", stdout)
        return stdout

    @staticmethod
    def _extract_fenced_blocks(stdout: str) -> List[str]:
        """抽所有围栏代码块（```` ``` ```` 或 ```` ~~~ ````）的 body。

        围栏必须出现在行首；3+ 个字符的 `` ` `` 或 `` ~ `` 都算。关闭围栏
        须与开始同字符且行末无其他内容。返回的 body 列表保留原始空白。
        """
        cleaned = WorkflowRunner._strip_thinking_blocks(stdout)
        return [
            m.group("body")
            for m in _FENCE_RE.finditer(cleaned)
            if m.group("body") and m.group("body").strip()
        ]

    @staticmethod
    def _extract_h1_anchored(stdout: str) -> Optional[str]:
        """H1 锚点抽取：定位产物标题并截到"写入/输出"行或 EOF 之前。

        1. 优先匹配产品标题锚点（``# 第N章XXX`` 这类模板契约），更精确；
        2. 没匹配到再退到任意 ``# `` 一级标题；
        3. 取**最后一个** H1（模型惯例：分析在前，产物在后）；
        4. 产物在首个"写入/输出"行、"成功/完成"行或 EOF 处结束。
        """
        cleaned = WorkflowRunner._strip_thinking_blocks(stdout)
        matches = list(_PRODUCT_H1_RE.finditer(cleaned))
        if not matches:
            matches = list(_H1_RE.finditer(cleaned))
        if not matches:
            return None

        h1 = matches[-1]
        start = h1.start()
        end_candidates = []
        for rx in (_TAIL_LINE_RE, _DONE_LINE_RE):
            m = rx.search(cleaned, pos=start)
            if m:
                end_candidates.append(m.start())
        end = min(end_candidates) if end_candidates else len(cleaned)
        block = cleaned[start:end].rstrip()
        return block or None

    @staticmethod
    def _extract_largest_markdown_block(stdout: str) -> Optional[Tuple[str, str]]:
        """多策略降级抽取产物 markdown。

        Returns:
            ``(body, strategy)`` 二元组；``strategy`` 取值：
              - ``"fenced"``：从围栏代码块抽出（`` ``` ```` / `` ~~~ ````）
              - ``"h1"``：从 H1 锚点 + 写入行收尾抽出
              - ``"full"``：整段含 H1 + 至少 2 个 H2 时兜底
            都不满足时返回 ``None``。
        """
        if not stdout or len(stdout.strip()) < _MIN_PRODUCT_BYTES:
            return None

        # A. 围栏代码块
        fenced = [
            b for b in WorkflowRunner._extract_fenced_blocks(stdout)
            if len(b.strip()) >= _MIN_PRODUCT_BYTES
        ]
        if fenced:
            return max(fenced, key=len), "fenced"

        # B. H1 锚点
        anchored = WorkflowRunner._extract_h1_anchored(stdout)
        if anchored and len(anchored.strip()) >= _MIN_PRODUCT_BYTES:
            return anchored, "h1"

        # C. 整段兜底：必须含 H1 + 至少 2 个 H2，避免误吞分析前言
        cleaned = WorkflowRunner._strip_thinking_blocks(stdout)
        h1 = _H1_RE.search(cleaned)
        h2_count = len(re.findall(r"(?m)^##[ \t]+\S", cleaned))
        if h1 and h2_count >= 2:
            block = cleaned
            tail = _TAIL_LINE_RE.search(cleaned)
            if tail:
                block = cleaned[:tail.start()]
            block = block.rstrip()
            if len(block.strip()) >= _MIN_PRODUCT_BYTES:
                return block, "full"

        return None

    @staticmethod
    def _fallback_write_outputs(patterns: List[str], stdout: str) -> Optional[Tuple[str, str]]:
        """兜底写入：把 stdout 的产物写到第一个声明路径，仅写入一次。

        Returns:
            ``(写入路径, 抽取策略)`` 或 ``None``。重试在调用方再做一次
            validate，这次产物会变就能通过。
        """
        if not patterns:
            return None
        extracted = WorkflowRunner._extract_largest_markdown_block(stdout)
        if extracted is None:
            return None
        body, strategy = extracted
        target = Path(patterns[0])
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # 统一无 BOM UTF-8；与系统提示词要求一致。
            target.write_bytes(body.encode("utf-8"))
            return str(target), strategy
        except OSError:
            return None

    @staticmethod
    def _build_resume_hint_for_missing_outputs(stdout: str, missing: str) -> str:
        """构造重试 prompt 的提示：当模型上一次在 stdout 里写出了产物但
        忘了真正写文件，把这条明确指令追加进重试 prompt，提醒它这次
        必须调用 Write/Edit 工具。"""
        return (
            "\n\n---\n\n# 上一轮覆写提醒\n\n"
            "上一轮你回复里出现了完整产物内容（已从 stdout 抽取并由运行器"
            "兜底落盘，本轮会重新校验）。本轮请**直接调用 Write 工具**把"
            "产物落到模板声明的输出路径，不再以代码块 / 文本方式替代；"
            f"上一次的失败原因：{missing}"
        )

    def _retry_backoff(self, retry_num: int) -> float:
        """第 N 次重试前的等待秒数（指数退避 2s, 4s, 8s ...）"""
        return self._retry_backoff_base * (2 ** (retry_num - 1))

    @staticmethod
    def _normalize_provider(provider: str) -> str:
        """规范化 CLI 后端名称。"""
        normalized = (provider or "claude").strip().lower()
        if normalized not in {"claude", "codex"}:
            raise ValueError(f"不支持的 CLI 后端: {provider}（可选: claude / codex）")
        return normalized

    def execute_step(self, step: str, prompt: str, display_id: str,
                     session_uuid: str = None, resume: bool = False) -> Optional[subprocess.CompletedProcess]:
        """第三层：调用外部 CLI 后端执行

        resume: 是否使用 --resume 继续已有会话

        失败自动重试：超时或 returncode != 0 时按 self.max_retries 次数重试。
        重试复用同一 session_uuid（从第二次起切换为 --resume 续接上下文），
        退避策略指数递增 2s/4s/8s。
        """
        if session_uuid is None:
            session_uuid = str(uuid.uuid4())

        mode = "dry" if self.dry_run else "run"
        step_header(step, STEP_NAMES.get(step, step), display_id, mode=mode)

        if self.dry_run:
            note(f"干运行 · 模板 {STEP_FILES.get(step, 'unknown')}")
            dry_result = self._dry_result()
            self._log_step(step, prompt, [(dry_result, 1)], display_id, session_uuid)
            step_result(True, message=f"(干运行) 已跳过 {self.provider} 调用")
            return dry_result

        # 检查外部 CLI 命令
        cli_cmd = self._find_cli_command(self.provider)
        if not cli_cmd:
            error(self._missing_cli_message(self.provider))
            return None

        # 临时文件传递 prompt
        import tempfile
        temp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.md', encoding='utf-8', delete=False)
        try:
            temp_file.write(prompt)
            temp_file.flush()
            temp_path = temp_file.name
            temp_file.close()

            class _AttemptResult:
                def __init__(self, returncode, stdout, stderr, elapsed, timed_out, session_id=None):
                    self.returncode = returncode
                    self.stdout = stdout
                    self.stderr = stderr
                    self.elapsed = elapsed
                    self.timed_out = timed_out
                    self.session_id = session_id

            max_attempts = self.max_retries + 1  # 首次 + N 次重试
            attempts: List[tuple] = []
            result: Optional[_AttemptResult] = None
            effective_session_uuid = session_uuid if self.provider == "claude" or resume else None

            for attempt in range(1, max_attempts + 1):
                is_retry = attempt > 1
                if is_retry:
                    backoff = self._retry_backoff(attempt - 1)
                    warn(
                        f"↻ 步骤 {step} 重试 {attempt - 1}/{self.max_retries}"
                        f"（{backoff:.0f}s 后开始 · 续接会话 {session_uuid[:8]}）"
                    )
                    time.sleep(backoff)

                # 重试时强制续接上下文；Codex 首次执行后会尽量从 JSONL 输出解析真实 session id。
                effective_resume = resume or is_retry
                if self.provider == "codex" and not effective_session_uuid:
                    effective_resume = False
                cmd, stdin_payload = self._build_cli_command(
                    cli_cmd, temp_path, prompt, effective_session_uuid, effective_resume
                )

                spinner_label = (
                    f"调用 {self.provider}（{I.STEP} {step}"
                    + (f" · 重试 {attempt - 1}" if is_retry else "")
                    + "）"
                )

                # 调用外部 CLI，期间显示 spinner + elapsed
                start = time.monotonic()
                timed_out = False
                try:
                    with spinner(spinner_label, color=C.PRIMARY):
                        process = subprocess.Popen(
                            cmd,
                            shell=False,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            stdin=subprocess.PIPE if stdin_payload is not None else None,
                            cwd=self.path_resolver.project_root,
                        )
                        try:
                            input_bytes = stdin_payload.encode("utf-8") if stdin_payload is not None else None
                            timeout_seconds = (
                                3600 if step in {"19c", "19d", "19e"} else 1800
                            )
                            stdout, stderr = process.communicate(
                                input=input_bytes, timeout=timeout_seconds
                            )
                        except subprocess.TimeoutExpired:
                            process.kill()
                            stdout, stderr = process.communicate()
                            timed_out = True
                            warn(f"命令执行超时（>{timeout_seconds}s）")
                except FileNotFoundError as e:
                    error(f"启动子进程失败：{e}")
                    return None

                elapsed = time.monotonic() - start
                result = _AttemptResult(
                    returncode=process.returncode,
                    stdout=stdout.decode('utf-8', errors='ignore') if stdout else "",
                    stderr=stderr.decode('utf-8', errors='ignore') if stderr else "",
                    elapsed=elapsed,
                    timed_out=timed_out,
                )
                if self.provider == "codex":
                    parsed_session_id = self._extract_codex_session_id(result.stdout)
                    if parsed_session_id:
                        result.session_id = parsed_session_id
                        effective_session_uuid = parsed_session_id
                        self._session_uuids[display_id] = parsed_session_id
                attempts.append((result, attempt))

                if result.returncode == 0:
                    if is_retry:
                        success(f"步骤 {step} 在第 {attempt}/{max_attempts} 次尝试时成功")
                    step_result(True, elapsed=elapsed)
                    break

                err = (
                    f"超时（>{timeout_seconds}s）" if timed_out
                    else (result.stderr[:200] if result.stderr else "unknown error")
                )
                if attempt < max_attempts:
                    warn(f"步骤 {step} 第 {attempt}/{max_attempts} 次尝试失败：{err}")
                else:
                    step_result(False, message=err, elapsed=elapsed)

            # 一次性记录所有尝试的日志（含重试）
            self._log_step(step, prompt, attempts, display_id, session_uuid)
            return result
        finally:
            if os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    def _dry_result(self):
        """干运行假结果"""
        class DryResult:
            returncode = 0
            stdout = "[干运行] 模拟成功"
            stderr = ""
            elapsed = 0.0
            timed_out = False
            session_id = None
        return DryResult()

    def _log_step(self, step: str, prompt: str, attempts: List[tuple], display_id: str, session_uuid: str):
        """记录步骤日志

        attempts: [(result, attempt_num), ...]  本次步骤的每次调用结果与序号
        （失败重试场景下长度 = 实际尝试次数）
        """
        log_dir = LOGS_ROOT / self.project_name
        log_dir.mkdir(parents=True, exist_ok=True)

        self._step_sequence += 1
        seq_str = f"{self._step_sequence}"
        act_str = f"_A{self._current_act_num}" if self._current_act_num else ""
        session_num = self._session_number_map.get(display_id, 0)
        session_str = f"C{session_num}" if session_num else ""
        log_file = log_dir / f"{seq_str}_step_{step}{act_str}_R{self.round}_{session_str}.log"

        with open(log_file, 'w', encoding='utf-8') as f:
            f.write(f"步骤: {step}\n")
            f.write(f"轮次: {self.round}\n")
            f.write(f"幕次: {self._current_act_num or 'N/A'}\n")
            f.write(f"显示ID: {display_id}\n")
            f.write(f"CLI后端: {self.provider}\n")
            f.write(f"会话UUID: {session_uuid}\n")
            f.write(f"时间: {datetime.now().isoformat()}\n")
            f.write(f"尝试次数: {len(attempts)}\n")
            f.write(f"\n--- Prompt ({len(prompt)} chars) ---\n")
            f.write(prompt)
            f.write("\n")
            for result, attempt in attempts:
                f.write(f"\n{'='*60}\n")
                f.write(f"--- 尝试 {attempt} ---\n")
                f.write(f"{'='*60}\n")
                f.write(f"返回码: {result.returncode}\n")
                f.write(f"耗时: {result.elapsed:.2f}s\n")
                if getattr(result, 'timed_out', False):
                    f.write(f"超时: 是\n")
                if getattr(result, 'session_id', None):
                    f.write(f"CLI会话ID: {result.session_id}\n")
                if result.stdout:
                    f.write(f"\n--- Stdout ({len(result.stdout)} chars) ---\n")
                    f.write(result.stdout)
                if result.stderr:
                    f.write(f"\n--- Stderr ---\n")
                    f.write(result.stderr)

    def _build_cli_command(self, cli_cmd: str, temp_path: str, prompt: str,
                           session_uuid: str, resume: bool) -> tuple[List[str], Optional[str]]:
        """构造指定后端的命令行。"""
        if self.provider == "claude":
            # list 形式 + shell=False：避免 shell 引号在带空格/中文路径时翻车。
            session_flag = ["--session-id", session_uuid] if not resume else ["--resume", session_uuid]
            cmd = [cli_cmd, f"@{temp_path}", *session_flag]
            # 整条流水线无 TTY，必须显式跳过权限确认，否则子进程会卡在 confirm 框直到 1800s 超时。
            cmd += ["--permission-mode", "bypassPermissions"]
            return cmd, None

        cmd = [
            cli_cmd, "exec",
            "--json",
            "--skip-git-repo-check",
            "--dangerously-bypass-approvals-and-sandbox",
        ]
        if resume and session_uuid:
            cmd = [
                cli_cmd, "exec", "resume",
                "--json",
                "--skip-git-repo-check",
                "--dangerously-bypass-approvals-and-sandbox",
                session_uuid,
            ]
        cmd.append("-")
        return cmd, prompt

    def _find_cli_command(self, provider: str) -> Optional[str]:
        """查找外部 CLI 命令"""
        import shutil
        cmd = shutil.which(provider)
        if cmd:
            return cmd
        if os.name == 'nt':
            for name in [f"{provider}.cmd", f"{provider}.bat"]:
                cmd = shutil.which(name)
                if cmd:
                    return cmd
        return None

    def _missing_cli_message(self, provider: str) -> str:
        if provider == "codex":
            return "找不到 'codex' 命令（请确认 PATH 上有 codex / codex.cmd / codex.bat）"
        return "找不到 'claude' 命令（请确认 PATH 上有 claude / claude.cmd / claude.bat）"

    def _extract_codex_session_id(self, stdout: str) -> Optional[str]:
        """从 Codex `--json` JSONL 输出中尽量解析 session id。"""
        if not stdout:
            return None

        def walk(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in {
                        "thread_id", "threadId",
                        "session_id", "sessionId",
                        "conversation_id", "conversationId",
                    } and isinstance(item, str):
                        return item
                    found = walk(item)
                    if found:
                        return found
            elif isinstance(value, list):
                for item in value:
                    found = walk(item)
                    if found:
                        return found
            return None

        for line_text in stdout.splitlines():
            line_text = line_text.strip()
            if not line_text:
                continue
            try:
                payload = json.loads(line_text)
            except json.JSONDecodeError:
                continue
            found = walk(payload)
            if found:
                return found
        return None

    def _rename_logs(self, old_name: str, new_name: str) -> None:
        """同步迁移日志目录（如果存在）"""
        old_logs = LOGS_ROOT / old_name
        new_logs = LOGS_ROOT / new_name
        if not old_logs.exists():
            return
        if new_logs.exists():
            warn(f"日志目标目录已存在，跳过迁移: {new_logs}")
            return
        try:
            old_logs.rename(new_logs)
            success(f"日志目录已重命名: {old_logs.name} → {new_logs.name}")
        except Exception as e:
            warn(f"日志目录迁移失败（项目目录已重命名）: {e}")

    def rename_project(self, new_name: str) -> bool:
        """重命名项目文件夹"""
        old_name = self.project_name
        old_path = PROJECTS_ROOT / old_name
        new_path = PROJECTS_ROOT / new_name
        if not old_path.exists():
            error(f"项目路径不存在: {old_path}")
            return False
        if new_path.exists():
            warn(f"目标路径已存在: {new_path}")
            return False

        def bind_renamed_project() -> None:
            self.project_name = new_name
            self.path_resolver = PathResolver(
                new_name,
                self.genre,
                novel_size=self.novel_size,
                target_word_count=self.target_word_count,
            )
            self.project_info = ProjectInfo(new_name)
            self.project_info.update(project_name=new_name)

        try:
            old_path.rename(new_path)
            success(f"项目已重命名: {old_name} → {new_name}")
            bind_renamed_project()
            self._rename_logs(old_name, new_name)
            return True
        except Exception as e:
            info(f"直接重命名失败，尝试复制+删除策略…")
            import shutil
            try:
                shutil.copytree(old_path, new_path)
                shutil.rmtree(old_path)
                success(f"项目已重命名: {old_name} → {new_name}")
                bind_renamed_project()
                self._rename_logs(old_name, new_name)
                return True
            except Exception as e2:
                error(f"重命名失败: {e2}")
                return False

    def extract_novel_name_from_creative(self, option_num: int) -> Optional[str]:
        """从创意方案文件中提取小说名"""
        if self.dry_run:
            return "干运行小说"
        creative_file = PROJECTS_ROOT / self.project_name / "00_baseline" / f"创意方案_{option_num}.md"
        if not creative_file.exists():
            warn(f"创意方案文件不存在: {creative_file}")
            return None
        try:
            content = creative_file.read_text(encoding='utf-8')
            match = re.search(r'^#\s*创意方案[：:]\s*(.+)', content, re.MULTILINE)
            if match:
                novel_name = match.group(1).strip()
                # 移除文件名中的非法字符
                novel_name = re.sub(r'[<>:"/\\|?*《》]', '', novel_name)
                return novel_name
            else:
                warn("无法从创意方案中提取小说名")
                return None
        except Exception as e:
            warn(f"读取创意方案文件失败: {e}")
            return None

    def extract_ref_works_from_creative(self, option_num: int) -> Optional[str]:
        """从创意方案文件中提取参考作品，用于提示词渲染"""
        if self.dry_run:
            return "《干运行参考作品》"
        creative_file = PROJECTS_ROOT / self.project_name / "00_baseline" / f"创意方案_{option_num}.md"
        if not creative_file.exists():
            return None
        try:
            content = creative_file.read_text(encoding='utf-8')
            # 提取 ## 参考作品 部分
            match = re.search(
                r'^##\s*参考作品.*?\n(.*?)(?=^##|\Z)',
                content,
                re.MULTILINE | re.DOTALL,
            )
            if not match:
                return None
            ref_section = match.group(1).strip()
            # 首选严格格式「- 《作品名》：描述」，同时兼容旧产物中的
            # 「- 作品名：描述」和有序列表，避免模板升级后旧项目无法续跑。
            works = []
            for line in ref_section.split('\n'):
                line = line.strip()
                bullet = re.match(r'^(?:[-*+]\s+|\d+[.、)]\s*)(.+)$', line)
                if not bullet:
                    continue
                rest = bullet.group(1).strip()
                # Codex 常把书名号整体加粗，如 **《作品名》**。先去掉开头的
                # Markdown 强调符，再按严格书名号格式提取，避免二次包裹成
                # 《《作品名》》。
                rest = re.sub(r'^(?:\*\*|__|\*|_)\s*', '', rest)
                bracketed = re.match(r'^《\s*([^》]+?)\s*》', rest)
                if bracketed:
                    title = bracketed.group(1).strip()
                else:
                    title = re.split(r'[：:]', rest, maxsplit=1)[0]
                    title = title.strip(' `*_"“”\'‘’《》')
                if not title or title in {"作品名", "书名/作品名"}:
                    continue
                formatted = f"《{title}》"
                if formatted not in works:
                    works.append(formatted)
            return '、'.join(works) if works else None
        except Exception as e:
            warn(f"提取参考作品失败: {e}")
            return None

    def extract_summary_from_state(self, round_num: int) -> Optional[str]:
        """从状态文档的「# 故事梗概」栏目提取本轮内容。"""
        if self.dry_run:
            return f"[干运行] 第{round_num}轮故事梗概占位内容"
        state_file = PROJECTS_ROOT / self.project_name / "03_state" / f"状态v{round_num}.md"
        if not state_file.exists():
            warn(f"状态文档不存在: {state_file}")
            return None
        try:
            content = state_file.read_text(encoding='utf-8')
            content = content.replace('\ufeff', '').replace('\r\n', '\n').replace('\r', '\n')
            content = re.sub(r'^\s*```(?:markdown|md)?\s*\n', '', content, flags=re.IGNORECASE)
            content = re.sub(r'\n\s*```\s*$', '\n', content)

            def _clean_summary(text: str) -> Optional[str]:
                text = re.sub(r'^\s*[-*]\s*', '', text.strip())
                text = re.sub(r'\n{3,}', '\n\n', text).strip()
                return text or None

            # 严格读取「# 故事梗概」，不兼容旧标题或其他变体。
            # 状态文档同时包含「# 故事总梗概」，精确匹配可避免累计内容
            # 被当成本轮内容再次追加。
            match = re.search(
                r'^# 故事梗概\s*$\n(.*?)(?=\n# |\n---+\s*$|\Z)',
                content,
                re.MULTILINE | re.DOTALL,
            )
            if match:
                return _clean_summary(match.group(1))

            return None
        except Exception as e:
            warn(f"提取故事梗概失败: {e}")
            return None

    def extract_and_create_story_summary(self, round_num: int) -> bool:
        """从状态文档提取梗概并创建故事总梗概.md"""
        summary = self.extract_summary_from_state(round_num)
        if not summary:
            warn(f"无法从状态v{round_num}提取故事梗概")
            return False
        summary_file = PROJECTS_ROOT / self.project_name / "03_state" / "故事总梗概.md"
        content = f"# 故事总梗概\n\n{summary}\n"
        summary_file.write_text(content, encoding='utf-8')
        success(f"已创建故事总梗概.md（来自状态v{round_num}）")
        return True

    def append_story_summary(self, round_num: int) -> bool:
        """从状态文档提取梗概并追加到故事总梗概.md"""
        summary = self.extract_summary_from_state(round_num)
        if not summary:
            warn(f"无法从状态v{round_num}提取故事梗概")
            return False
        summary_file = PROJECTS_ROOT / self.project_name / "03_state" / "故事总梗概.md"
        existing = summary_file.read_text(encoding='utf-8') if summary_file.exists() else ""
        updated = existing + f"{summary}\n"
        summary_file.write_text(updated, encoding='utf-8')
        success(f"已追加故事梗概到故事总梗概.md（来自状态v{round_num}）")
        return True

    def sync_summary_to_state(self, round_num: int) -> bool:
        """把独立的累计总梗概回写到状态文档的专用栏目。

        「# 故事梗概」始终保持本轮内容；本方法只替换
        「# 故事总梗概」。缺少任一契约栏目时视为状态文档格式错误。
        """
        if self.dry_run:
            note(f"干运行：跳过同步故事总梗概到状态v{round_num}.md")
            return True

        summary_file = PROJECTS_ROOT / self.project_name / "03_state" / "故事总梗概.md"
        if not summary_file.exists():
            warn("故事总梗概.md 不存在")
            return False
        summary_content = summary_file.read_text(encoding='utf-8')
        summary_content = summary_content.replace('\ufeff', '').replace('\r\n', '\n').replace('\r', '\n')
        summary_text = re.sub(
            r'^\s{0,3}#\s*故事总梗概\s*\n*',
            '',
            summary_content,
            count=1,
            flags=re.MULTILINE,
        ).strip()
        if not summary_text:
            warn("故事总梗概.md 内容为空")
            return False

        state_file = PROJECTS_ROOT / self.project_name / "03_state" / f"状态v{round_num}.md"
        if not state_file.exists():
            warn(f"状态文档不存在: {state_file}")
            return False
        state_content = state_file.read_text(encoding='utf-8')
        state_content = state_content.replace('\ufeff', '').replace('\r\n', '\n').replace('\r', '\n')

        section_re = re.compile(
            r'^\s{0,3}#\s*故事总梗概\s*$\n.*?(?=\n\s{0,3}#\s+|\n---+\s*$|\Z)',
            re.MULTILINE | re.DOTALL,
        )
        replacement = f"# 故事总梗概\n\n{summary_text}"
        if not re.search(r'^# 故事梗概\s*$', state_content, re.MULTILINE):
            warn(f"状态v{round_num}.md 缺少 '# 故事梗概' 栏目")
            return False
        if not section_re.search(state_content):
            warn(f"状态v{round_num}.md 缺少 '# 故事总梗概' 栏目")
            return False

        # 使用函数替换，避免梗概文本中的反斜杠被 re.sub 当作组引用。
        new_state_content = section_re.sub(lambda _: replacement, state_content, count=1)

        # 确保「# 故事总梗概」上方留有空行：捕获「非换行字符 + 单个换行 + 标题」，
        # 在中间再补一个换行。如果原本已有空行（两个换行）则不会匹配，避免叠加。
        new_state_content = re.sub(
            r'([^\n])\n(#[^\S\n]*故事总梗概)',
            r'\1\n\2',
            new_state_content,
            count=1,
            flags=re.MULTILINE,
        )

        state_file.write_text(new_state_content, encoding='utf-8')
        success(f"已将故事总梗概同步到状态v{round_num}.md")
        return True

    def extract_act_count_from_macro_model(self) -> Optional[int]:
        """从幕次框架.md中提取幕次总数"""
        if self.dry_run:
            note(f"干运行：幕次总数 = {self._dry_default_act_count}")
            return self._dry_default_act_count
        macro_file = PROJECTS_ROOT / self.project_name / "00_baseline" / "幕次框架.md"
        if not macro_file.exists():
            warn(f"幕次框架.md 不存在: {macro_file}")
            return _prompt_int_fallback("幕次总数", hint=f"未找到文件: {macro_file}")
        try:
            content = macro_file.read_text(encoding='utf-8')
            # 容忍 Markdown 加粗（**3** / **3幕**）以及数字与"幕"之间的空格。
            match = re.search(r'幕次总数[：:\s]*\*{0,2}\s*(\d+|[零一二三四五六七八九十]{1,3})\s*\*{0,2}\s*幕', content)
            if match:
                num_str = match.group(1)
                act_count = _parse_int_token(num_str)
                if act_count is None:
                    warn(f"无法解析幕次数字: {num_str}")
                    return _prompt_int_fallback(
                        "幕次总数",
                        hint=f"正则捕获到 {num_str!r} 但无法转 int",
                    )
                note(f"提取幕次总数：{act_count}")
                return act_count
            warn("无法从幕次框架.md 中提取幕次总数")
            return _prompt_int_fallback(
                "幕次总数",
                hint=f"在 {macro_file.name} 中未匹配到 '幕次总数：N 幕' 模式",
            )
        except Exception as e:
            warn(f"提取幕次总数失败: {e}")
            return _prompt_int_fallback(
                "幕次总数",
                hint=f"读取/解析 {macro_file.name} 时异常: {e}",
            )

    def extract_chapter_count_from_skeleton(self, act_num: int) -> Optional[int]:
        """从核心骨架_{act_num}.md中提取章节数"""
        if self.dry_run:
            chapter_count = self._dry_default_chapter_counts[act_num - 1] if act_num <= len(self._dry_default_chapter_counts) else 12
            note(f"干运行：第 {act_num} 幕章节数 = {chapter_count}")
            return chapter_count
        label = f"第 {act_num} 幕章节数"
        skeleton_file = PROJECTS_ROOT / self.project_name / "00_baseline" / f"核心骨架_{act_num}.md"
        if not skeleton_file.exists():
            warn(f"核心骨架_{act_num}.md 不存在: {skeleton_file}")
            return _prompt_int_fallback(label, hint=f"未找到文件: {skeleton_file}")
        try:
            content = skeleton_file.read_text(encoding='utf-8')
            match = re.search(r'章节数[：:\s]*(\d+|[零一二三四五六七八九十]{1,3})\s*章', content)
            if match:
                num_str = match.group(1)
                chapter_count = _parse_int_token(num_str)
                if chapter_count is None:
                    warn(f"无法解析章节数字: {num_str}")
                    return _prompt_int_fallback(
                        label,
                        hint=f"正则捕获到 {num_str!r} 但无法转 int",
                    )
                note(f"提取{label}：{chapter_count}")
                return chapter_count
            warn(f"无法从核心骨架_{act_num}.md 中提取章节数")
            return _prompt_int_fallback(
                label,
                hint=f"在 {skeleton_file.name} 中未匹配到 '章节数：N 章' 模式",
            )
        except Exception as e:
            warn(f"提取章节数失败: {e}")
            return _prompt_int_fallback(
                label,
                hint=f"读取/解析 {skeleton_file.name} 时异常: {e}",
            )

    def extract_all_chapter_counts(self, act_count: int) -> List[int]:
        """从所有核心骨架中提取章节数"""
        if self.dry_run:
            chapter_counts = self._dry_default_chapter_counts[:act_count] if act_count <= len(self._dry_default_chapter_counts) else self._dry_default_chapter_counts * ((act_count // len(self._dry_default_chapter_counts)) + 1)
            chapter_counts = chapter_counts[:act_count]
            note(f"干运行：各幕章节数 = {chapter_counts}，总章节数 = {sum(chapter_counts)}")
            return chapter_counts
        chapter_counts = []
        for act_num in range(1, act_count + 1):
            count = self.extract_chapter_count_from_skeleton(act_num)
            if count is None or count <= 0:
                warn(f"第 {act_num} 幕章节数最终未确定（提取失败且未手动输入），记 0；该幕创作循环将被跳过")
                count = 0
            chapter_counts.append(count)
        return chapter_counts

    def _validate_reader_contract_outputs(
        self, step: str, output_patterns: List[str]
    ) -> Tuple[bool, str]:
        """检查规划产物是否保留了防止欲望漂移的结构标记。

        这是 fail-closed 的合同检查，只阻断缺少关键思考层的产物，不尝试
        自动替模型改写内容。真正的生成方向由模板与作者契约在写入前决定。
        """
        if step == "05c":
            checks = [
                (
                    self.path_resolver.baseline_dir / "故事主轴.md",
                    READER_CONTRACT_MARKERS["05"],
                ),
                (
                    self.path_resolver.baseline_dir / "幕次框架.md",
                    READER_CONTRACT_MARKERS["05a"],
                ),
            ]
            skeletons = sorted(
                self.path_resolver.baseline_dir.glob("核心骨架_*.md")
            )
            checks.extend(
                (path, READER_CONTRACT_MARKERS["05b"]) for path in skeletons
            )
            for path, markers in checks:
                if not path.is_file():
                    return False, f"契约校验缺少规划文件：{path}"
                try:
                    text = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError) as exc:
                    return False, f"契约校验无法读取 {path}: {exc}"
                missing = [marker for marker in markers if marker not in text]
                if missing:
                    return (
                        False,
                        f"{path.name} 缺少作者欲望标记：{', '.join(missing)}",
                    )
            return True, ""

        markers = READER_CONTRACT_MARKERS.get(step)
        if not markers:
            return True, ""

        paths: List[Path] = []
        for pattern in output_patterns:
            matches = [Path(value) for value in glob.glob(pattern)]
            if matches:
                paths.extend(matches)
            else:
                candidate = Path(pattern)
                if candidate.is_file():
                    paths.append(candidate)
        if not paths:
            return False, f"步骤 {step} 没有可执行作者欲望校验的产物"

        combined = ""
        for path in paths:
            try:
                combined += "\n" + path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                return False, f"契约校验无法读取 {path}: {exc}"
        missing = [marker for marker in markers if marker not in combined]
        if missing:
            return (
                False,
                f"步骤 {step} 缺少作者欲望标记：{', '.join(missing)}",
            )
        return True, ""

    def run_step(self, step: str, display_id: str = None,
                 session_uuid: str = None, option_index: int = None,
                 user_description: str = "", ref_works: str = None,
                 act_num: int = None, phase: Optional[str] = None,
                 novel_size: str = None, target_word_count: int = None) -> bool:
        """运行单个步骤（三层流程）"""
        if not self.dry_run and step in STEP_FILES:
            contract = self.narrative_contract()
            if not contract.is_locked:
                error(
                    "作者叙事契约尚未锁定，拒绝生成。"
                    "请先通过 loop 或 continue 完成生成前欲望访谈。"
                )
                return False

        if step == "19":
            return self.run_final_revision_phase()

        if display_id is None:
            display_id = self.make_display_id(step)

        # 同一 display_id 应该在同一个 session 中
        # 首次使用该 display_id -> 创建新会话
        # 后续使用同一 display_id -> --resume 恢复会话
        if display_id in self._session_uuids:
            session_uuid = self._session_uuids[display_id]
            is_resume = True
        else:
            session_uuid = str(uuid.uuid4()) if self.provider == "claude" else None
            if self.provider == "claude":
                self._session_uuids[display_id] = session_uuid
            self._session_counter += 1
            self._session_number_map[display_id] = self._session_counter
            is_resume = False

        try:
            # 第一层：加载模板
            template = self.load_step_template(step)

            # 第二层：替换变量
            self._current_act_num = act_num
            effective_user_description = (
                user_description
                if (user_description or "").strip()
                else getattr(self, "user_description", "")
            )
            prompt = self.resolve_prompt(template, option_index=option_index,
                                        user_description=effective_user_description,
                                        ref_works=ref_works,
                                        act_num=act_num, phase=phase,
                                        novel_size=novel_size, target_word_count=target_word_count)
            output_patterns = self._extract_expected_output_patterns(prompt)

            # 系统提示词是统一执行指令，当前步骤模板置于其后。
            prompt = self.compose_execution_prompt(prompt)

            # 第三层：CLI 执行
            result = self.execute_step(step, prompt, display_id, session_uuid, resume=is_resume)

            cli_ok = result is not None and result.returncode == 0
            if self.dry_run:
                if not output_patterns:
                    error(f"步骤 {step} 干运行失败：模板没有声明任何“输出路径”")
                    return False
                note(
                    f"干运行 · 已解析 {len(output_patterns)} 个输出声明，"
                    "未创建产物或写入步骤断点"
                )
                return cli_ok

            outputs_ok = False
            if cli_ok:
                outputs_ok, validation_error = self._validate_step_outputs(
                    output_patterns
                )
                if not outputs_ok:
                    # 兜底：模型可能只把产物写在 stdout 里、忘了调 Write 工具。
                    # 抽最大的 markdown 块写到第一个声明路径后再校验一次。
                    warn(f"步骤 {step} 产物验证失败：{validation_error}")
                    rescued = self._fallback_write_outputs(output_patterns, result.stdout)
                    if rescued:
                        rescued_path, strategy = rescued
                        warn(
                            f"⚠ stdout 兜底（{strategy} 策略）：检测到完整产物在 stdout 中，"
                            f"救活到 {rescued_path}"
                        )
                        outputs_ok, validation_error = self._validate_step_outputs(
                            output_patterns
                        )
                        if outputs_ok:
                            success(
                                f"✓ 兜底救活成功；后续步骤会基于该产物继续。"
                                f"建议检查步骤 {step} 模板 / 模型设置，避免再次只输出文本。"
                            )
                        else:
                            warn(
                                f"兜底写入了 {rescued_path}，但二次验证仍失败：{validation_error}"
                            )
                    else:
                        warn("stdout 内未抽到可兜底的 markdown 块，将按失败处理")
                        error(f"步骤 {step} 产物验证失败：{validation_error}")

            if cli_ok and outputs_ok:
                contract_ok, contract_error = self._validate_reader_contract_outputs(
                    step, output_patterns
                )
                if not contract_ok:
                    outputs_ok = False
                    error(f"步骤 {step} 作者欲望契约校验失败：{contract_error}")

            # 只有 CLI 与产物契约都通过，才标记步骤完成。
            if cli_ok and outputs_ok:
                effective_option_index = option_index if option_index is not None else self.option_index
                self.project_info.mark_step_completed(
                    step,
                    round_num=self.round,
                    phase=phase,
                    act_num=act_num,
                    option_index=effective_option_index,
                )
                # 如果选择了方案，同步到项目信息
                if self.option_index:
                    self.project_info.update(
                        selected_option=self.option_index,
                        ref_works=self.ref_works
                    )

            return cli_ok and outputs_ok
        except Exception as e:
            error(f"步骤 {step} 执行异常: {e}")
            return False

    def run_session_block(self, block_name: str, steps: List[str], act_num: int = None) -> bool:
        """在一个会话中顺序执行一组步骤"""
        display_id = self.make_display_id(block_name)

        print_section(f"会话块 · {block_name}  ({len(steps)} 步)", color=C.PRIMARY)

        ok = True
        for idx, step in enumerate(steps):
            step_name = STEP_NAMES.get(step, step)
            if idx > 0:
                # 步骤间分隔线：上一次 step_result → 下一次 step 起始之间画细分隔
                line(color=C.DIM)
            note(f"{I.ARROW_R}  {step}  {step_name}")

            if not self.run_step(step, display_id, act_num=act_num):
                error(f"步骤 {step} 失败，停止当前会话块")
                ok = False
                break

        return ok
