# 项目信息管理
# 保存项目的元数据：题材、创意方案、参考作品、执行进度等

import json
from pathlib import Path
from typing import Optional, Dict, Any, List
from datetime import datetime

from path_resolver import PROJECTS_ROOT


class ProjectInfo:
    """项目信息管理器"""

    INFO_FILENAME = ".project_info.json"

    def __init__(self, project_name: str):
        self.project_name = project_name
        self.project_path = PROJECTS_ROOT / project_name
        self.info_file = self.project_path / self.INFO_FILENAME
        self._data: Dict[str, Any] = {}
        self.load()

    def load(self) -> bool:
        """从文件加载项目信息"""
        if not self.info_file.exists():
            return False
        try:
            self._data = json.loads(self.info_file.read_text(encoding='utf-8'))
            return True
        except Exception:
            return False

    def save(self) -> bool:
        """保存项目信息到文件"""
        try:
            self.info_file.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding='utf-8'
            )
            return True
        except Exception:
            return False

    def get(self, key: str, default=None):
        """获取项目信息"""
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> bool:
        """设置项目信息"""
        self._data[key] = value
        return self.save()

    def update(self, **kwargs) -> bool:
        """批量更新项目信息"""
        self._data.update(kwargs)
        return self.save()

    @property
    def genre(self) -> Optional[str]:
        """获取题材"""
        return self._data.get("genre")

    @property
    def selected_option(self) -> Optional[int]:
        """获取选中的创意方案编号"""
        return self._data.get("selected_option")

    @property
    def ref_works(self) -> Optional[str]:
        """获取参考作品"""
        return self._data.get("ref_works")

    @property
    def current_round(self) -> int:
        """获取当前轮次"""
        return self._data.get("current_round", 1)

    @property
    def last_step(self) -> Optional[str]:
        """获取最后执行的步骤"""
        return self._data.get("last_step")

    @property
    def novel_name(self) -> Optional[str]:
        """获取小说名称"""
        return self._data.get("novel_name")

    @property
    def act_count(self) -> Optional[int]:
        """获取幕次总数"""
        return self._data.get("act_count")

    @property
    def chapter_counts(self) -> Optional[List[int]]:
        """获取各幕章节数列表"""
        return self._data.get("chapter_counts")

    @property
    def total_chapters(self) -> Optional[int]:
        """获取总章节数"""
        return self._data.get("total_chapters")

    @property
    def last_step_at(self) -> Optional[str]:
        """获取最后执行步骤的时间戳(ISO 字符串)"""
        return self._data.get("last_step_at")

    @property
    def last_step_phase(self) -> Optional[str]:
        """获取最后执行步骤的 phase（"post_05b" / "post_17" / None）。

        主要用于 18 这种有多个调用 phase 的步骤，让 continue 能区分
        规划层后的 18（应续跑开篇 06-10）和每幕末的 18（应续跑循环段）。
        旧版 json 没有此字段，默认返回 None，continue 按 post_05b 兜底。
        """
        return self._data.get("last_step_phase")

    @property
    def last_step_act(self) -> Optional[int]:
        """获取最后完成步骤所属幕次。"""
        return self._data.get("last_step_act")

    @property
    def last_step_round(self) -> Optional[int]:
        """获取最后完成步骤所属轮次。"""
        return self._data.get("last_step_round")

    @property
    def last_step_option_index(self) -> Optional[int]:
        """获取最后完成步骤所属创意方案序号。"""
        return self._data.get("last_step_option_index")

    @property
    def created_at(self) -> Optional[str]:
        """获取创建时间"""
        return self._data.get("created_at")

    @property
    def novel_size(self) -> Optional[str]:
        """获取小说规模档名（短篇/中篇/长篇/超长篇）。"""
        return self._data.get("novel_size")

    @property
    def target_word_count(self) -> Optional[int]:
        """获取目标字数（来自规模档位）。"""
        return self._data.get("target_word_count")

    @property
    def user_description(self) -> Optional[str]:
        """获取作者最初输入的原话；后续规划不得用模型摘要替代它。"""
        return self._data.get("user_description")

    def mark_step_completed(self, step: str, round_num: int = 1, phase: str = None,
                            act_num: int = None, option_index: int = None) -> bool:
        """标记步骤已完成。

        phase: 步骤 18 等多 phase 步骤用，区分 "post_05b" / "post_17"。
        phase / act_num / option_index 传 None 时不更新对应字段（兼容旧调用）；
        显式传字符串（即使是 "post_05b" / ""）会覆盖 phase。
        """
        self._data["last_step"] = step
        self._data["last_step_at"] = datetime.now().isoformat()
        self._data["last_step_round"] = round_num
        self._data["workflow_version"] = 2
        if round_num > self.current_round:
            self._data["current_round"] = round_num
        if phase is not None:
            self._data["last_step_phase"] = phase
        elif step != "18":
            self._data.pop("last_step_phase", None)
        if act_num is not None:
            self._data["last_step_act"] = act_num
        elif step not in {"05b", "06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17", "18"}:
            self._data.pop("last_step_act", None)
        if option_index is not None:
            self._data["last_step_option_index"] = option_index
        return self.save()

    def select_option(self, option_num: int, novel_name: str = None, ref_works: str = None) -> bool:
        """选择创意方案"""
        self._data["selected_option"] = option_num
        if novel_name:
            self._data["novel_name"] = novel_name
        if ref_works:
            self._data["ref_works"] = ref_works
        return self.save()

    def initialize(self, genre: str, novel_size: str = "中篇",
                   target_word_count: int = 300_000,
                   user_description: str = "") -> bool:
        """初始化项目信息"""
        self._data = {
            "project_name": self.project_name,
            "genre": genre,
            "novel_size": novel_size,
            "target_word_count": target_word_count,
            "user_description": (user_description or "").strip(),
            "created_at": datetime.now().isoformat(),
            "current_round": 1,
            "selected_option": None,
            "ref_works": None,
            "novel_name": None,
            "last_step": None,
            "last_step_at": None,
            "last_step_act": None,
            "last_step_round": None,
            "last_step_option_index": None,
            "last_step_phase": None,
            "workflow_version": 2,
        }
        return self.save()

    def to_dict(self) -> Dict[str, Any]:
        """返回完整数据字典"""
        return self._data.copy()


def create_project_info(project_name: str, genre: str = "都市",
                       novel_size: str = "中篇",
                       target_word_count: int = 300_000,
                       user_description: str = "") -> ProjectInfo:
    """创建新项目信息文件"""
    info = ProjectInfo(project_name)
    info.initialize(
        genre,
        novel_size=novel_size,
        target_word_count=target_word_count,
        user_description=user_description,
    )
    return info


def get_project_info(project_name: str) -> Optional[ProjectInfo]:
    """获取已有项目信息，如果不存在返回None"""
    info = ProjectInfo(project_name)
    if not info.info_file.exists():
        return None
    return info
