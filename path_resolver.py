# 路径解析器 - 将模板变量转换为绝对路径
# 支持格式: {project}/01_plots/方向_轮{round}.md

from pathlib import Path
from typing import Dict, Optional
import re

# 项目根目录
PROJECTS_ROOT = Path(__file__).resolve().parent / "projects"

# 日志根目录（与 projects/ 平级，每个小说一个子目录）
LOGS_ROOT = Path(__file__).resolve().parent / "logs"

# 规则文件根目录（相对于当前脚本目录）
RULES_ROOT = Path(__file__).parent / "steps"


# 步骤到文件的映射
STEP_FILE_MAP = {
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


class PathResolver:
    """路径解析器 - 将项目级变量转换为绝对路径"""

    def __init__(self, project_name: str, genre: str = "都市",
                 novel_size: str = "中篇", target_word_count: int = 300_000):
        self.project_name = project_name
        self.genre = genre
        self.novel_size = novel_size
        self.target_word_count = target_word_count
        self.project_root = PROJECTS_ROOT / project_name

        # 子目录（日志目录 logs/<name>/ 在仓库根，由 LOGS_ROOT 单独管理，不在这里建）
        self.baseline_dir = self.project_root / "00_baseline"
        self.plots_dir = self.project_root / "01_plots"
        self.guides_dir = self.project_root / "02_guides"
        self.output_dir = self.project_root / "02_output"
        self.state_dir = self.project_root / "03_state"
        self.characters_dir = self.project_root / "04_characters"

        # 确保目录存在
        for d in [self.baseline_dir, self.plots_dir, self.guides_dir, self.output_dir,
                 self.state_dir, self.characters_dir]:
            d.mkdir(parents=True, exist_ok=True)

    def _extract_current_narrative_unit(self, act_num: int, round_num: int) -> str:
        """从当前幕骨架中只提取覆盖当前章节的叙事单元。

        逐章创作不再把整份幕骨架暴露给模型，避免后续叙事单元中的
        高价值节点被当前章节提前消费。单元出口仅在区间最后一章作为
        章末接口提供。
        """
        skeleton_file = (
            self.project_root / "00_baseline" / f"核心骨架_{act_num}.md"
        )
        if not skeleton_file.is_file():
            return (
                f"当前章：第{round_num}章\n"
                f"规划边界状态：缺少 {skeleton_file.as_posix()}\n"
                "执行要求：报告规划边界缺失，并保持当前章节产物原状。"
            )

        content = skeleton_file.read_text(encoding="utf-8")
        unit_matches = list(re.finditer(r"(?m)^## 叙事单元[^\r\n]*", content))
        for index, match in enumerate(unit_matches):
            end_offset = (
                unit_matches[index + 1].start()
                if index + 1 < len(unit_matches)
                else len(content)
            )
            section = content[match.start():end_offset].strip()
            range_match = re.search(
                r"预计章节[：:]\s*第\s*(\d+)\s*"
                r"(?:[—–-]\s*(\d+)\s*)?章",
                section,
            )
            if not range_match:
                continue
            start_chapter = int(range_match.group(1))
            end_chapter = int(range_match.group(2) or start_chapter)
            if not (start_chapter <= round_num <= end_chapter):
                continue

            transition_heading = re.search(
                r"(?m)^### 通往下一单元的原因\s*$", section
            )
            transition = ""
            if transition_heading:
                section = section[:transition_heading.start()].rstrip()
                if round_num == end_chapter:
                    transition = (
                        "\n\n### 单元出口（仅用于本区间最后一章的章末接口）\n"
                        "收束当前单元已经发生的行动与关系变化，形成征兆、决定"
                        "或自然转场。下一单元事件从下一章开始正面发生。"
                    )

            chapter_heading = re.search(
                r"(?m)^### 章位分工\s*$", section
            )
            chapter_rows = list(re.finditer(
                r"(?m)^-\s*第\s*(\d+)\s*章\s*[｜|:：].*$",
                section,
            ))
            current_row = next(
                (
                    row.group(0).strip()
                    for row in chapter_rows
                    if int(row.group(1)) == round_num
                ),
                "",
            )
            if chapter_heading and current_row:
                unit_context = section[:chapter_heading.start()].rstrip()
                unit_context = re.sub(
                    r"(?ms)^### 具体事件链\s*$.*?(?=^### |\Z)",
                    (
                        "### 单元因果范围\n"
                        "[单元完整事件顺序保留在核心骨架中；"
                        "当前章只执行下方当前章位。]"
                    ),
                    unit_context,
                ).rstrip()
                section = (
                    unit_context
                    + "\n\n### 当前章位\n"
                    + current_row
                )
                if round_num < end_chapter:
                    section += (
                        "\n\n### 后续章位边界\n"
                        f"第{round_num + 1}—{end_chapter}章的中心事件、"
                        "首次发现、关键选择、关系转折和单元收束保持未来状态。"
                    )

            return (
                f"当前章：第{round_num}章\n"
                f"当前单元章节区间：第{start_chapter}—{end_chapter}章\n"
                f"当前单元进度：第{round_num - start_chapter + 1}/"
                f"{end_chapter - start_chapter + 1}章\n\n"
                "执行边界：\n"
                "- 当前章的主事件、首次揭示和关键兑现严格取自下列当前章位。\n"
                "- 后续叙事单元的关键事件保持未来状态，只承担远期因果约束。\n"
                "- 同一单元的后续章位只作为保留边界，不向当前章提供具体事件。\n"
                "- 正文已经完成的事件保持完成态，本章承接其后果、关系余波、"
                "新增阻力或自然下一步。\n"
                "- 单元出口只在本区间最后一章形成征兆、决定或转场接口。\n\n"
                + section
                + transition
            )

        return (
            f"当前章：第{round_num}章\n"
            f"规划边界状态：核心骨架_{act_num}.md 中没有覆盖本章的"
            "“预计章节”区间。\n"
            "执行要求：报告章节规划区间缺失，并保持当前章节产物原状。"
        )

    def resolve(self, template: str, round_num: int = 1, option_index: int = None,
                user_description: str = "", ref_works: str = "",
                novel_size: str = None, target_word_count: int = None, **kwargs) -> str:
        """将模板中的路径变量替换为绝对路径

        支持格式：
        - {project} -> 项目根目录绝对路径
        - {round} -> 当前轮次数字
        - {option_index} -> 当前方案索引（1-based）
        """
        result = template
        p = str(self.project_root).replace("\\", "/")
        opt_idx = str(option_index) if option_index else ""
        r = str(round_num)
        prev_r = str(round_num - 1)

        # ========== 基础变量 ==========
        result = result.replace("{project}", p)
        result = result.replace("{genre}", self.genre)
        result = result.replace("{project_name}", self.project_name)
        result = result.replace("{round}", r)
        result = result.replace("{round-1}", prev_r)
        result = result.replace("{option_index}", opt_idx)
        result = result.replace("{user_description}", user_description)
        result = result.replace("{novel_size}", novel_size or self.novel_size or "中篇")
        # 渲染成中文「X万字」，方便人读；底层整数还是 target_word_count
        _wc = target_word_count or self.target_word_count or 300_000
        result = result.replace("{target_word_count}", f"{_wc // 10_000}万字")
        result = result.replace("{act_num}", str(kwargs.get("act_num") or ""))
        act_num = kwargs.get("act_num")
        if "{current_unit}" in result:
            current_act_num = act_num or 1
            result = result.replace(
                "{current_unit}",
                self._extract_current_narrative_unit(
                    current_act_num, round_num
                ),
            )
        if act_num is not None and act_num > 1:
            result = result.replace("{prev_act_skeleton}", f"读取：{p}/00_baseline/核心骨架_{act_num - 1}.md（上一幕核心骨架,仅作为连贯性参考）")
            result = result.replace("{act_skeleton}", f"读取：{p}/00_baseline/核心骨架_{act_num}.md")
        else:
            result = result.replace("{prev_act_skeleton}", "")
            result = result.replace("{act_skeleton}", f"读取：{p}/00_baseline/核心骨架_1.md")
        if ref_works is not None:
            result = result.replace("{ref_works}", ref_works)
        # 步骤 18 阶段标识：post_05b（开篇前）或 post_17（每幕末）
        result = result.replace("{phase}", str(kwargs.get("phase") or "post_05b"))

        # ========== 00_baseline 目录 ==========
        result = result.replace("{baseline}", p + "/00_baseline")
        result = result.replace("{world}", p + "/00_baseline/世界观.md")
        result = result.replace("{skeleton}", p + "/00_baseline/故事主轴.md")
        result = result.replace("{axis}", p + "/00_baseline/故事主轴.md")
        result = result.replace("{macro}", p + "/00_baseline/幕次框架.md")
        # 兼容旧模板变量；内容规则已合并为单一真相源，避免多份规则叠加。
        creative_core = str(RULES_ROOT / "00 小说性与题材校准.md").replace("\\", "/")
        result = result.replace("{constitution}", creative_core)
        result = result.replace("{evolution}", creative_core)
        result = result.replace("{craft_errors}", str(RULES_ROOT / "00 AI通用文字技法错误清单.md").replace("\\", "/"))
        result = result.replace("{steps}", str(RULES_ROOT).replace("\\", "/"))

        # ========== 04_characters 目录 ==========
        result = result.replace("{chars}", p + "/04_characters")

        # ========== 01_plots 目录 ==========
        result = result.replace("{plots}", p + "/01_plots")

        # ========== 02_guides 目录 ==========
        result = result.replace("{guides}", p + "/02_guides")

        # ========== 02_output 目录 ==========
        result = result.replace("{output}", p + f"/02_output")

        # ========== 03_state 目录 ==========
        result = result.replace("{state}", p + "/03_state")

        return result

    def get_step_file_path(self, step_name: str) -> Path:
        """获取步骤模板文件路径"""
        if step_name in STEP_FILE_MAP:
            return RULES_ROOT / STEP_FILE_MAP[step_name]
        return RULES_ROOT / f"{step_name}.md"

    def load_step_template(self, step_name: str) -> str:
        """加载步骤模板"""
        step_file = self.get_step_file_path(step_name)
        if not step_file.exists():
            simplified = re.sub(r'^\d+\s*', '', step_name).strip()
            step_file = RULES_ROOT / (simplified + ".md")

        with open(step_file, 'r', encoding='utf-8') as f:
            return f.read()


if __name__ == "__main__":
    resolver = PathResolver("test_project")
    print(f"项目: {resolver.project_name}")
    print(f"根目录: {resolver.project_root}")
