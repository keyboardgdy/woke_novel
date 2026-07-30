# -*- coding: utf-8 -*-
"""作者欲望契约与生成前单问题访谈。

这份契约不是模型生成的故事摘要，而是作者对作品阅读欲望的逐项裁决。
所有后续创作步骤都把它视为最高优先级输入。
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import ui
from path_resolver import RULES_ROOT


CONTRACT_FILENAME = "作者叙事契约.json"
INTERVIEW_TEMPLATE = RULES_ROOT / "00 读者欲望访谈.md"


# 顺序本身就是依赖树：后一个问题必须读取前面已经锁定的答案。
DESIRE_DIMENSIONS = (
    {
        "key": "primary_reader_desire",
        "label": "首要欲望",
        "purpose": "作者和读者为什么会点开并持续阅读这部作品；只能有一个第一优先级。",
    },
    {
        "key": "repeated_emotional_payoff",
        "label": "反复感受",
        "purpose": "正文需要反复让读者实际获得的情绪，而不是只在简介里提到的标签。",
    },
    {
        "key": "non_negotiable_payoffs",
        "label": "必看兑现",
        "purpose": "无论采用什么情节结构，都必须正面发生的关系、行动或场面。",
    },
    {
        "key": "forbidden_reframing",
        "label": "禁止背叛",
        "purpose": "作品绝不能把作者喜欢的东西重新解释成幼稚、危险、有病或必须被纠正的缺陷。",
    },
    {
        "key": "protagonist_dignity",
        "label": "人物尊严",
        "purpose": "主角最值得喜爱的核心特质，以及成长绝不能抹掉、羞辱或驯化的部分。",
    },
    {
        "key": "recurring_story_activity",
        "label": "故事活动",
        "purpose": "人物在大部分篇幅中反复做什么，确保正文持续产生作者真正想看的体验。",
    },
    {
        "key": "conflict_amplification",
        "label": "冲突方向",
        "purpose": "对立和代价怎样逼迫核心设定更强烈地发挥，而不是把核心设定封印、限制或取消。",
    },
    {
        "key": "climax_and_ending_payoff",
        "label": "终局兑现",
        "purpose": "高潮如何把首要欲望推到全书最大强度，结局给读者留下什么满足。",
    },
)


def _now() -> str:
    return datetime.now().isoformat()


def _sha256(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class NarrativeContract:
    """读写 ``00_baseline/作者叙事契约.json``。"""

    SCHEMA_VERSION = 1

    def __init__(self, project_root: Path):
        self.project_root = Path(project_root)
        self.baseline_dir = self.project_root / "00_baseline"
        self.path = self.baseline_dir / CONTRACT_FILENAME
        self.data: Dict[str, Any] = {}
        self.load()

    @property
    def exists(self) -> bool:
        return self.path.is_file()

    @property
    def is_locked(self) -> bool:
        return (
            self.data.get("status") == "locked"
            and not self.unresolved_dimensions()
        )

    @property
    def original_intent(self) -> str:
        return str(self.data.get("original_intent") or "").strip()

    @property
    def selected_seed(self) -> Optional[int]:
        value = self.data.get("selected_seed")
        return value if isinstance(value, int) and value > 0 else None

    @property
    def rewrite_from(self) -> Optional[str]:
        value = self.data.get("rewrite_from")
        return str(value) if value else None

    def load(self) -> bool:
        if not self.path.is_file():
            self.data = {}
            return False
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            self.data = {}
            return False
        if not isinstance(value, dict):
            self.data = {}
            return False
        self.data = value
        return True

    def save(self) -> bool:
        self.baseline_dir.mkdir(parents=True, exist_ok=True)
        self.data["updated_at"] = _now()
        try:
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return True
        except OSError:
            return False

    def initialize(
        self,
        original_intent: str,
        genre: str,
        novel_size: str,
        target_word_count: int,
        *,
        legacy_project: bool = False,
    ) -> bool:
        """首次建立契约；已有作者原话永不被空值覆盖。"""
        original_intent = (original_intent or "").strip()
        if not self.data:
            self.data = {
                "schema_version": self.SCHEMA_VERSION,
                "status": "collecting",
                "priority": "reader_desire_first",
                "project_name": self.project_root.name,
                "original_intent": original_intent,
                "original_intent_immutable": True,
                "genre": genre,
                "novel_size": novel_size,
                "target_word_count": target_word_count,
                "decision_order": [item["key"] for item in DESIRE_DIMENSIONS],
                "decisions": [],
                "locked_decisions": {},
                "selected_seed": None,
                "pending_question": None,
                "created_at": _now(),
                "updated_at": _now(),
            }
            if legacy_project:
                # 旧规划没有经过欲望契约，完成访谈后必须从创意方案重建。
                self.data["legacy_project"] = True
                self.data["rewrite_from"] = "01"
        else:
            if original_intent and not self.original_intent:
                self.data["original_intent"] = original_intent
            self.data.setdefault("priority", "reader_desire_first")
            self.data.setdefault("original_intent_immutable", True)
            self.data.setdefault("genre", genre)
            self.data.setdefault("novel_size", novel_size)
            self.data.setdefault("target_word_count", target_word_count)
            self.data.setdefault(
                "decision_order", [item["key"] for item in DESIRE_DIMENSIONS]
            )
            self.data.setdefault("decisions", [])
            self.data.setdefault(
                "locked_decisions",
                {
                    str(item["dimension"]): str(item.get("answer") or "").strip()
                    for item in self.data["decisions"]
                    if isinstance(item, dict)
                    and item.get("dimension")
                    and str(item.get("answer") or "").strip()
                },
            )
        return self.save()

    def decision_map(self) -> Dict[str, Dict[str, Any]]:
        result = {}
        for item in self.data.get("decisions", []):
            if isinstance(item, dict) and item.get("dimension"):
                result[str(item["dimension"])] = item
        return result

    def unresolved_dimensions(self) -> list[Dict[str, str]]:
        decisions = self.decision_map()
        return [
            item
            for item in DESIRE_DIMENSIONS
            if item["key"] not in decisions
            or not str(decisions[item["key"]].get("answer") or "").strip()
        ]

    def next_dimension(self) -> Optional[Dict[str, str]]:
        unresolved = self.unresolved_dimensions()
        return unresolved[0] if unresolved else None

    def record_decision(
        self,
        dimension: str,
        answer: str,
        *,
        question: str,
        source: str,
        proposal: Dict[str, Any],
    ) -> bool:
        answer = (answer or "").strip()
        if not answer:
            raise ValueError("作者裁决不能为空")

        decisions = [
            item
            for item in self.data.get("decisions", [])
            if not (isinstance(item, dict) and item.get("dimension") == dimension)
        ]
        decisions.append(
            {
                "dimension": dimension,
                "status": "locked",
                "question": question.strip(),
                "answer": answer,
                "source": source,
                "recommended_answer": str(
                    proposal.get("recommended_answer") or ""
                ).strip(),
                "strongest_alternative": str(
                    proposal.get("alternative_answer") or ""
                ).strip(),
                "locked_at": _now(),
            }
        )
        order = {
            key: index
            for index, key in enumerate(
                self.data.get(
                    "decision_order", [item["key"] for item in DESIRE_DIMENSIONS]
                )
            )
        }
        decisions.sort(key=lambda item: order.get(item.get("dimension"), 999))
        self.data["decisions"] = decisions
        self.data["locked_decisions"] = {
            str(item["dimension"]): str(item["answer"]).strip()
            for item in decisions
            if item.get("dimension") and str(item.get("answer") or "").strip()
        }
        self.data["pending_question"] = None
        self.data["status"] = (
            "locked" if not self.unresolved_dimensions() else "collecting"
        )
        self.data["revision"] = int(self.data.get("revision") or 0) + 1
        return self.save()

    def set_pending_question(self, question: Dict[str, Any]) -> bool:
        self.data["pending_question"] = question
        return self.save()

    def pending_question(self, dimension: str) -> Optional[Dict[str, Any]]:
        value = self.data.get("pending_question")
        if isinstance(value, dict) and value.get("dimension") == dimension:
            return value
        return None

    def set_selected_seed(self, option_num: int, seed_path: Path) -> bool:
        self.data["selected_seed"] = option_num
        self.data["selected_seed_path"] = str(seed_path.resolve())
        self.data["selected_seed_sha256"] = _sha256(seed_path)
        return self.save()

    def clear_rewrite_marker(self) -> bool:
        self.data.pop("rewrite_from", None)
        return self.save()

    def backup_legacy_planning(self) -> Optional[Path]:
        """非破坏性保存旧规划，防止重建时覆盖后无法复盘。"""
        if not self.data.get("legacy_project"):
            return None
        if self.data.get("legacy_backup"):
            return Path(self.data["legacy_backup"])

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.baseline_dir / ".history" / f"pre_reader_contract_{stamp}"
        target.mkdir(parents=True, exist_ok=True)
        names = (
            "创意开发案.md",
            "世界观.md",
            "核心故事模型.md",
            "故事主轴.md",
            "幕次框架.md",
        )
        for name in names:
            source = self.baseline_dir / name
            if source.is_file():
                shutil.copy2(source, target / name)
        for source in self.baseline_dir.glob("核心骨架_*.md"):
            if source.is_file():
                shutil.copy2(source, target / source.name)
        self.data["legacy_backup"] = str(target.resolve())
        self.save()
        return target


class ReaderDesireInterview:
    """用模型提供建议，由作者逐题锁定欲望契约。"""

    REQUIRED_FIELDS = (
        "dimension",
        "question",
        "why_now",
        "recommended_answer",
        "recommended_benefit",
        "recommended_cost",
        "alternative_answer",
        "alternative_benefit",
        "alternative_cost",
    )

    def __init__(self, runner, contract: NarrativeContract):
        self.runner = runner
        self.contract = contract

    def run(self) -> bool:
        if self.contract.is_locked:
            ui.success("作者叙事契约已锁定。")
            return True
        if self.runner.dry_run:
            ui.note("干运行：跳过作者欲望访谈，不写入契约裁决。")
            return True
        if not sys.stdin.isatty():
            ui.error(
                "作者欲望契约尚未完成，当前环境无法交互输入。"
                "请在终端运行 loop 或 continue 完成逐题裁决。"
            )
            return False

        ui.print_section("生成前 · 作者欲望契约", color=ui.C.ACCENT)
        ui.note("一次只处理一个决定；所有答案都会成为后续模板的最高约束。")

        while not self.contract.is_locked:
            dimension = self.contract.next_dimension()
            if dimension is None:
                self.contract.data["status"] = "locked"
                self.contract.save()
                break

            completed = len(DESIRE_DIMENSIONS) - len(
                self.contract.unresolved_dimensions()
            )
            ui.note(
                f"访谈进度：{completed}/{len(DESIRE_DIMENSIONS)} 已完成；"
                f"当前第 {completed + 1} 项「{dimension['label']}」。"
            )
            question = self.contract.pending_question(dimension["key"])
            if question is None:
                question = self._generate_question(dimension)
                if question is None:
                    return False
                self.contract.set_pending_question(question)

            answer = self._ask_author(question, dimension)
            if answer is None:
                ui.info("欲望访谈已暂停；下次 continue 将从当前问题继续。")
                return False
            text, source = answer
            self.contract.record_decision(
                dimension["key"],
                text,
                question=question["question"],
                source=source,
                proposal=question,
            )
            ui.success(f"已锁定：{dimension['label']}")

        ui.success(f"作者叙事契约已完成：{self.contract.path}")
        return True

    def _generate_question(
        self, dimension: Dict[str, str]
    ) -> Optional[Dict[str, Any]]:
        if not INTERVIEW_TEMPLATE.is_file():
            ui.error(f"缺少欲望访谈模板：{INTERVIEW_TEMPLATE}")
            return None

        question_dir = self.contract.project_root / ".narrative"
        question_dir.mkdir(parents=True, exist_ok=True)
        question_path = question_dir / "next_question.json"
        rendered = INTERVIEW_TEMPLATE.read_text(encoding="utf-8")
        replacements = {
            "{contract_path}": str(self.contract.path.resolve()).replace("\\", "/"),
            "{question_path}": str(question_path.resolve()).replace("\\", "/"),
            "{dimension_key}": dimension["key"],
            "{dimension_label}": dimension["label"],
            "{dimension_purpose}": dimension["purpose"],
            "{genre}": self.runner.genre,
            "{novel_size}": self.runner.novel_size,
            "{target_word_count}": str(self.runner.target_word_count),
        }
        for key, value in replacements.items():
            rendered = rendered.replace(key, str(value))

        prompt = self.runner.compose_execution_prompt(rendered)
        display_id = self.runner.make_display_id(
            f"reader_desire_{dimension['key']}"
        )
        result = self.runner.execute_step(
            "00g",
            prompt,
            display_id,
            session_uuid=str(uuid.uuid4()),
            resume=False,
        )
        if result is None or result.returncode != 0:
            ui.error(f"生成「{dimension['label']}」访谈问题失败。")
            return None

        question = self._load_question(question_path, dimension["key"])
        if question is None:
            # 模型偶尔只把 JSON 放在 stdout；只救援完整 JSON 对象。
            question = self._question_from_stdout(result.stdout, dimension["key"])
        if question is None:
            ui.error(
                f"「{dimension['label']}」问题缺少合法 JSON，"
                "已停止，避免用默认答案替作者裁决。"
            )
            return None
        return question

    def _load_question(
        self, path: Path, dimension: str
    ) -> Optional[Dict[str, Any]]:
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        return self._validate_question(value, dimension)

    def _question_from_stdout(
        self, stdout: str, dimension: str
    ) -> Optional[Dict[str, Any]]:
        if not stdout:
            return None
        candidates: Iterable[str] = re.findall(
            r"```(?:json)?\s*(\{.*?\})\s*```", stdout, flags=re.S
        )
        for raw in candidates:
            try:
                value = json.loads(raw)
            except json.JSONDecodeError:
                continue
            validated = self._validate_question(value, dimension)
            if validated:
                return validated
        return None

    def _validate_question(
        self, value: Any, dimension: str
    ) -> Optional[Dict[str, Any]]:
        if not isinstance(value, dict):
            return None
        if value.get("dimension") != dimension:
            return None
        for field in self.REQUIRED_FIELDS:
            if not str(value.get(field) or "").strip():
                return None
        return value

    def _ask_author(
        self, question: Dict[str, Any], dimension: Dict[str, str]
    ) -> Optional[tuple[str, str]]:
        body = (
            f"{question['question']}\n\n"
            f"为什么现在决定\n{question['why_now']}\n\n"
            f"推荐答案\n{question['recommended_answer']}\n"
            f"收益：{question['recommended_benefit']}\n"
            f"代价：{question['recommended_cost']}\n\n"
            f"最强对立答案\n{question['alternative_answer']}\n"
            f"收益：{question['alternative_benefit']}\n"
            f"代价：{question['alternative_cost']}"
        )
        ui.print_panel(
            f"{dimension['label']} · 只决定这一项",
            body,
            color=ui.C.PRIMARY,
            icon=ui.I.DIAMOND,
        )
        choice = ui.select(
            "你的裁决",
            ["自己回答", "采用推荐答案", "采用对立答案", "暂停访谈"],
            default=0,
        )
        if choice == 3:
            return None
        if choice == 1:
            return str(question["recommended_answer"]).strip(), "accepted_recommendation"
        if choice == 2:
            return str(question["alternative_answer"]).strip(), "accepted_alternative"

        answer = ui.prompt_multiline(
            "写下你的答案（它会被锁定为最高创作约束）",
            validator=lambda value: bool((value or "").strip()),
        )
        return answer.strip(), "author_custom"
