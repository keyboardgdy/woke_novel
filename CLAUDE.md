# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目定位

`woke_novel` 是一个作者掌舵、驱动 **Claude CLI / Codex CLI** 写中文网文的工作流工具。运行器先用单问题访谈把作者欲望锁进 `00_baseline/作者叙事契约.json`，再按流水线顺序调用模型，让后续产物服从这份契约。

内容原则集中在 `steps/00 小说性与题材校准.md`，执行契约集中在 `steps/00 系统提示词.md`；修改模板前再结合 `steps/00 流程编排.md`。创作步骤只加载这一份内容原则，避免多份负面规则叠加。

## 三层架构

文件分工：

- `workflow_runner.py` — `WorkflowRunner`（`workflow_runner.py:62`）+ `STEP_FILES`/`STEP_NAMES`（`workflow_runner.py:17,39`）+ 日志/session 调度。
- `path_resolver.py` — `PathResolver.resolve()`（`path_resolver.py:61`）做模板变量替换，`STEP_FILE_MAP`（`path_resolver.py:16`）必须与 `STEP_FILES` 同步维护。
- `project_info.py` — `ProjectInfo` 读 / 写 `projects/<name>/.project_info.json`，是断点依据。
- `narrative_contract.py` — 持久化作者原话和八项逐题裁决；契约未锁定时所有创作步骤 fail-closed。
- `project_structure.py` — 项目首次构造时自动建出 `00_baseline/` ~ `04_characters/` 6 个子目录（`project_structure.py:13`）。
- `run_workflow.py` — 顶层 CLI（`init` / `loop` / `continue` / `single` / `session`）。
- `cli.py` — `run_workflow.py init` 用的交互式提示模块（`ask_genre` / `ask_project_name` / `ask_user_description` / `print_banner`），所有 `loop` / `continue` 跑前都会先调它。
- `menu.py`（+ `menu.bat`）— 交互式菜单，封装 `single` / `full_loop` / `continue` 三种入口。

每个步骤都走同一条三段管线：

1. **模板加载** — `path_resolver.PathResolver.load_step_template()`（`path_resolver.py:128`）读 `steps/<编号 名称>.md`。
2. **变量替换** — `WorkflowRunner.resolve_prompt()`（`workflow_runner.py:114`）→ `PathResolver.resolve()`（`path_resolver.py:61`）把 `{project}`、`{round}`、`{option_index}`、`{act_num}`、`{ref_works}`、`{prev_act_skeleton}` 等替换为绝对路径或值。**任何新步骤模板如果要写入文件，路径必须用这些变量，禁止硬编码绝对路径。**
3. **CLI 执行** — `WorkflowRunner.execute_step()`（`workflow_runner.py:125`）把渲染好的 prompt 写入临时文件，用 `claude "@<temp>" --session-id/--resume <uuid>` 子进程跑（Windows 上 `shutil.which` 也会找 `claude.cmd`/`claude.bat`），超时 1800s（30 分钟）。每一步日志写到 `logs/<name>/<seq>_step_<step>[_A<act>]_R<round>_C<session>.log`（`logs/` 与 `projects/` 平级，不再放在项目目录里；老项目里的 `projects/<name>/logs/` 保持原样不动）。

### 关键不变量

- **同一 `display_id` 永远落到同一个 Claude session**：`WorkflowRunner._session_uuids` 首次分配 UUID 并 `--session-id` 起新会话；后续命中即 `--resume` 续聊。`run_step()` 末尾才把 `display_id` 写进 map，因此**单次 `run_step()` 调用内复用同一 `display_id` 才会续 session**，跨调用才算"新"步骤。
- **`--dry` 模式**下完全不调外部 CLI；步骤验证模板加载、变量解析与输出声明后返回成功，不创建创作产物或写入步骤断点。幕数、章节数等编排计算使用 `_dry_default_*`。
- **`ProjectInfo`**（`project_info.py:12`）持久化在 `projects/<name>/.project_info.json`，是 `continue` 续跑的断点依据：`last_step`、`current_round`、`selected_option`、`ref_works`、`act_count`、`chapter_counts`、`total_chapters`、`novel_name`。`continue` 模式只覆盖循环段（`11-17`）和非循环段的单步重跑，不重做已完成的世界观/主轴。
- **作者叙事契约先于断点**：`compute_resume_cursor()` 先调用 `ensure_narrative_contract()`。未锁定就返回 `reader_desire_interview`；旧项目先备份旧规划，访谈后从 01 重建。任何非 dry 的注册创作步骤都在 `run_step()` 入口检查契约。
- **状态摘要保持双栏目语义**：`# 故事梗概` 只保存该轮内容，供 `extract_summary_from_state()` 提取并追加；独立的 `03_state/故事总梗概.md` 经步骤 16/17 精简后，由 `sync_summary_to_state()` 回写状态文档的 `# 故事总梗概` 专用栏目，二者不得互相覆盖。后端严格匹配这两个标题，不兼容旧标题。

## 流水线与会话分组

完整流水线（`run_workflow.py loop`）按 Claude session 切片：

| 会话 | 步骤 | display_id 模式 | 备注 |
| --- | --- | --- | --- |
| 生成前 | 八项单问题作者访谈 | 每项独立会话 | 模型只提推荐与对立方案，作者逐项裁决；默认是自己回答 |
| 1 创意 | 01（×option_count 循环）→ 作者主动选择 → 02开发 | `novel_<proj>_creative_option` / `_creative_development` | 01只改变实现路径；选择卡显示结局与反背叛边界且默认暂停；02只开发选中版本 |
| 2 世界/人物 | 03 → 04 | `novel_<proj>_world` | |
| 3 故事模型 | 04a | `novel_<proj>_story_model` | 把创意开发案、世界和人物连接为目标—对立—筹码—发动机—因果节点—终局 |
| 4 主轴 | 05 → 05a → 05b（每幕一次）→ 05c因果整合 → 18（`post_05b`） | `novel_<proj>_arc` / `novel_<proj>_plan_integration` | 05展开重大事件因果链，05a映射到幕，05b落实具体章位，05c正反向对齐 |
| 5 开篇 | 06章节定锚 → 07场景因果设计 → 08表达实施 → 09正文 → 10状态 | `_opening_contract` / `_opening_scene` / `_opening_guide` / `_opening_body` / `_opening_state` | 每层使用文件化唯一合同与独立会话；10之后初始化累计梗概 |
| 创作循环 | 11章位对齐 → 12场景因果设计 → 13表达实施 → 14正文 → 15状态 → 16梗概 | `_round_<n>_direction` / `_scene` / `_write` | 11只决定章节合同，12拥有场景设计职责，13只读剧情并设计表达，14执行唯一剧情合同 |
| 幕末 | 17，随后 18（`post_17`） | `novel_<proj>_act_<n>` | act 循环结束后跑一次；17 后把精简结果回写末轮状态的专用栏目，再刷新 `03_state/项目上下文.md` |
| 全书终稿 | 19 编排 19a—19e（仅最后一幕后） | `_final_diagnose_*` / `_final_structure_*` / `_final_style_*` / `_final_acceptance` | 每8章一批：诊断→全书计划→结构重构→文风精修→验收；每批独立会话并可续跑 |

> `steps/18 项目上下文.md` 由 `run_workflow.py` 在 05c / 17 后自动调用，失败仅打印警告；逻辑步骤 19 是全书完成条件，任一内部批次失败都会保留阶段与批次断点供 `continue` 重试。

当前完整流程会自动进入开篇会话；中断或失败会留下 `last_step` 断点供 `continue` 拾起。

## 运行命令

工具集入口是两个：

- `python menu.py`（Windows 还可以 `menu.bat`）— 交互式菜单：单步 / 完整 / 继续 / 步骤列表。所有路径都从脚本所在目录推。
- `python run_workflow.py <command> [args]` — CLI 入口：
  - `init` — 交互式建项目（询问题材、项目名）。
  - `loop --project-name <name> --genre <g> [--option-count 3] [--dry]` — 跑完整流水线。
  - `continue --project-name <name> [--dry]` — 从 `.project_info.json` 的 `last_step` 续跑。
  - `single <step> -p <name> -g <g> [--act-num N] [--dry]` — 跑单个步骤；按幕步骤可传 `--act-num`。
  - `session <block> <step1,step2,...> -p <name> -g <g> [--act-num N] [--dry]` — 在一个 Claude session 里顺序跑一组步骤。
- 单步模式下若 `step == "01" 且 option_count > 1`，菜单会自动循环 01 然后再调 02，无需手动 `session` 编排。

执行前置：系统 PATH 上需要 `claude`（或 `claude.cmd`/`claude.bat`）。`--dry` 下可以省略。

## 项目目录结构

每个项目落在 `projects/<小说名>/` 下（`project_structure.py:13` 定义、首次 `WorkflowRunner` 构造时自动创建）：

```
projects/<name>/
├── .project_info.json   # 进度断点 + 元数据（ProjectInfo 读写）
├── 00_baseline/         # 作者叙事契约、创意方案、开发案、世界、故事模型、主轴、幕次与骨架
│   └── .history/        # 旧项目按新契约重建前的规划备份
├── 01_plots/            # 剧情v{n}.md（开篇的 06/07 也写这里，文件叫 剧情方向v{round}.md）
├── 02_guides/           # 写作指南v{n}.md
├── 02_output/           # 正文v{n}.md、.pre_step19_backup/ 原稿备份
├── 03_state/            # 状态v{n}.md、故事总梗概.md、项目上下文.md、终稿重构报告.md
├── 04_characters/       # 人物档案.json、关系矩阵.json（步骤04 写、06+ 读）
```

仓库根另起一个 `logs/<小说名>/` 目录存放工作流运行日志（与 `projects/` 平级，结构镜像项目目录）。

## 命名 / 模板约定

- 步骤模板文件 = `steps/<两位编号（可选后缀）空格<中文名>.md`，由 `path_resolver.STEP_FILE_MAP` 维护，加新步骤时**同时**改 `STEP_FILES` / `STEP_NAMES`（`workflow_runner.py:17,40`）和 `STEP_FILE_MAP`（`path_resolver.py:16`）。映射、显示名与实际文件名必须保持一致。
- 01—19 的直接执行模板必须读取 `{baseline}/作者叙事契约.json`；19 本身只编排 19a—19e。规划模板的欲望兑现、不可替代性和反背叛标记由 `_validate_reader_contract_outputs()` fail-closed 校验，不做事后自动改写。
- 步骤变量（`PathResolver.resolve`）：
  - 目录简写：`{project}`、`{baseline}`、`{plots}`、`{guides}`、`{output}`、`{state}`、`{chars}`、`{steps}`
  - 文件简写：`{world}`、`{skeleton}`/`{axis}`（=故事主轴）、`{macro}`（=幕次框架）；兼容别名 `{constitution}`、`{evolution}` 均指向唯一内容原则
  - 上下文变量：`{genre}`、`{project_name}`、`{round}`、`{round-1}`、`{option_index}`、`{user_description}`、`{ref_works}`、`{act_num}`、`{act_skeleton}`、`{prev_act_skeleton}`、`{current_unit}`（`current_unit` 由后端按“预计章节”提取当前单元）
- Claude 输出写入路径**禁止改动**：`run_step()` 会在 prompt 头部注入「路径规则：写入路径禁止任何修改。输出中提到路径时必须与指定路径完全一致。」——修改路径时把 `path_resolver` 的简写一起改，否则后续步骤会找不到文件。
- 数字提取：`extract_act_count_from_macro_model` 兼中英文数字（一/二/…/十 和 0-9），从 `幕次框架.md` 抓 `幕次总数：N幕`；`extract_chapter_count_from_skeleton(act)` 抓 `章节数：N章`。改这两份文件格式时同步改提取正则。
- `extract_ref_works_from_creative` 解析 `## 参考作品` 段落，保留 `《…》` 标题并用顿号拼接，用于后续 prompt 渲染。
- 干运行默认值（`_dry_default_chapter_counts = [12,10,8]`、`_dry_default_act_count = 3`、`_dry_default_total_chapters = 30`）只在 `--dry` 下生效。

## 调试 / 续跑小贴士

- 改完某个步骤模板后想重测单步：`python run_workflow.py single <step> -p <name> -g <genre> --dry`（先 dry 验证流程，再去掉 `--dry` 让 Claude 真跑）。
- 想从开篇开始重做：删 `projects/<name>/.project_info.json` 与 `00_baseline/` 下的产物，或 `python run_workflow.py init` 重建项目。
- 想换题材复用项目：`.project_info.json` 里的 `genre` 会被 `WorkflowRunner.__init__` 优先于参数 `genre` 加载（`workflow_runner.py:97`），改完需要同步清理依赖题材名的旧产物（如 `世界观.md`）。
- `continue` 依据 `last_step`、幕次和轮次计算下一个执行单元；最后一幕的步骤 18 之后会定位逻辑步骤 19。19a—19e 的细分进度保存在 `final_revision_progress`，步骤 19 完成后才进入 `done`。
- 步骤18生成 `projects/<name>/03_state/项目上下文.md`。它是普通工作流产物，仅在模板明确点名时读取；小说项目不生成自动加载的 `CLAUDE.md`。
