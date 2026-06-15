"""Detailed, deterministic quality analysis for generated short-drama scripts."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from app.services.script_generator import ScriptRequest


@dataclass
class DimensionAnalysis:
    name: str
    score: int
    maximum: int
    conclusion: str
    evidence: str
    impact: str
    recommendation: str


@dataclass
class QualityReport:
    overall_score: int
    grade: str
    dimension_scores: dict[str, tuple[int, int]]
    summary: str
    statistics: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    dimension_analysis: list[DimensionAnalysis] = field(default_factory=list)
    episode_analysis: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)

    def to_text(self) -> str:
        lines = [
            "剧本质量详细分析报告",
            "=" * 56,
            f"综合参考分：{self.overall_score}/100（{self.grade}）",
            f"总体判断：{self.summary}",
            "",
            "一、检测概况",
        ]
        lines.extend(f"- {item}" for item in self.statistics)

        lines.extend(["", "二、剧本优点"])
        lines.extend(f"{index}. {item}" for index, item in enumerate(self.strengths, 1))

        lines.extend(["", "三、不足与潜在风险"])
        lines.extend(f"{index}. {item}" for index, item in enumerate(self.weaknesses, 1))

        lines.extend(["", "四、分项详细分析"])
        for index, item in enumerate(self.dimension_analysis, 1):
            lines.extend(
                [
                    "",
                    f"{index}. {item.name}：{item.score}/{item.maximum}",
                    f"   结论：{item.conclusion}",
                    f"   检测依据：{item.evidence}",
                    f"   影响说明：{item.impact}",
                    f"   修改方向：{item.recommendation}",
                ]
            )

        lines.extend(["", "五、逐集诊断"])
        lines.extend(f"- {item}" for item in self.episode_analysis)

        lines.extend(["", "六、优先修改建议"])
        lines.extend(f"{index}. {item}" for index, item in enumerate(self.suggestions, 1))
        lines.extend(
            [
                "",
                "说明：本报告会分析结构、格式、内容密度、台词、场景和钩子等可检测指标；",
                "人物动机是否可信、情感是否动人等主观创作质量，仍建议结合导演审核和人工阅读判断。",
            ]
        )
        return "\n".join(lines)


def evaluate_script(script: str, request: Optional[ScriptRequest] = None) -> QualityReport:
    text = script.strip()
    expected_episodes = max(1, request.episode_count if request else _infer_episode_count(text))
    expected_scenes = max(2, request.scene_count_per_episode if request else 4)
    expected_words = max(500, request.min_words_per_episode if request else 1200)

    episode_sections = _episode_sections(text)
    episode_numbers = {number for number, _heading, _body in episode_sections if number > 0}
    episode_count = len(episode_numbers)
    scene_headings = re.findall(r"(?m)^##\s*场景\s*\d+[^\n]*", text)
    scene_count = len(scene_headings)
    episode_info_count = len(re.findall(r"(?m)^##\s*本集信息", text))
    action_count = len(re.findall(r"(?m)^【动作】", text))
    transition_count = len(re.findall(r"(?m)^【转场】", text))
    dialogue_lines = _dialogue_lines(text)
    dialogue_count = len(dialogue_lines)
    speakers = {_speaker_name(line) for line in dialogue_lines if _speaker_name(line)}
    metadata_hits = sum(text.count(marker) for marker in ("出场人物", "场景目标", "画面说明"))
    hook_lines = _matching_lines(text, (r"开场.{0,8}钩子", r"结尾钩子", r"悬念", r"反转"))
    hook_hits = len(hook_lines)
    compact_length = len(re.sub(r"\s+", "", text))
    vague_hits = _matching_lines(
        text,
        (
            r"此处省略",
            r"后续可扩展",
            r"二人争吵",
            r"众人议论",
            r"他们解释",
            r"略写",
        ),
    )
    inner_monologue_hits = _matching_lines(text, (r"心想", r"内心独白", r"他觉得", r"她觉得"))
    long_dialogues = [line for line in dialogue_lines if len(_dialogue_content(line)) > 55]
    locations = _scene_locations(scene_headings)

    episode_ratio = min(1.0, episode_count / expected_episodes)
    scene_target = expected_episodes * expected_scenes
    scene_ratio = min(1.0, scene_count / max(scene_target, 1))
    length_target = expected_episodes * expected_words
    length_ratio = min(1.0, compact_length / max(length_target, 1))
    action_ratio = min(1.0, action_count / max(scene_count, 1))
    transition_ratio = min(1.0, transition_count / max(scene_count, 1))
    metadata_ratio = min(1.0, metadata_hits / max(scene_count * 3, 1))
    dialogue_target = expected_episodes * 12
    dialogue_ratio = min(1.0, dialogue_count / max(dialogue_target, 1))
    hook_target = expected_episodes * 2
    hook_ratio = min(1.0, hook_hits / max(hook_target, 1))

    episode_score = round(18 * episode_ratio)
    if episode_count == expected_episodes:
        episode_score += 4
    if episode_info_count >= expected_episodes:
        episode_score += 3
    episode_score = min(25, episode_score)

    format_score = round(8 * scene_ratio)
    format_score += round(4 * action_ratio)
    format_score += round(4 * transition_ratio)
    format_score += round(4 * metadata_ratio)
    format_score = min(20, format_score)

    content_score = min(20, round(20 * length_ratio))
    production_score = round(12 * scene_ratio)
    production_score += round(8 * dialogue_ratio)
    production_score = min(20, production_score)

    hook_score = round(9 * hook_ratio)
    hook_score += round(6 * min(1.0, dialogue_count / max(expected_episodes * 8, 1)))
    hook_score = min(15, hook_score)

    dimensions = {
        "分集完整性": (episode_score, 25),
        "格式规范": (format_score, 20),
        "内容充实度": (content_score, 20),
        "场景与台词可拍性": (production_score, 20),
        "钩子与短剧节奏": (hook_score, 15),
    }
    overall = sum(score for score, _maximum in dimensions.values())
    grade = _grade(overall)

    strengths = _build_strengths(
        episode_count=episode_count,
        expected_episodes=expected_episodes,
        scene_count=scene_count,
        scene_target=scene_target,
        action_count=action_count,
        transition_count=transition_count,
        dialogue_count=dialogue_count,
        speaker_count=len(speakers),
        hook_hits=hook_hits,
        expected_hooks=hook_target,
        compact_length=compact_length,
        expected_length=length_target,
        vague_hits=vague_hits,
    )
    weaknesses = _build_weaknesses(
        episode_count=episode_count,
        expected_episodes=expected_episodes,
        scene_count=scene_count,
        scene_target=scene_target,
        action_count=action_count,
        transition_count=transition_count,
        dialogue_count=dialogue_count,
        dialogue_target=dialogue_target,
        hook_hits=hook_hits,
        hook_target=hook_target,
        compact_length=compact_length,
        length_target=length_target,
        long_dialogues=long_dialogues,
        vague_hits=vague_hits,
        inner_monologue_hits=inner_monologue_hits,
        location_count=len(locations),
    )
    detailed_dimensions = _build_dimension_analysis(
        dimensions=dimensions,
        episode_count=episode_count,
        expected_episodes=expected_episodes,
        episode_info_count=episode_info_count,
        scene_count=scene_count,
        scene_target=scene_target,
        action_count=action_count,
        transition_count=transition_count,
        metadata_hits=metadata_hits,
        compact_length=compact_length,
        length_target=length_target,
        dialogue_count=dialogue_count,
        dialogue_target=dialogue_target,
        speaker_count=len(speakers),
        location_count=len(locations),
        hook_hits=hook_hits,
        hook_target=hook_target,
        hook_lines=hook_lines,
    )
    episode_analysis = _build_episode_analysis(
        episode_sections=episode_sections,
        expected_scenes=expected_scenes,
        expected_words=expected_words,
    )
    suggestions = _prioritized_suggestions(
        episode_count=episode_count,
        expected_episodes=expected_episodes,
        scene_ratio=scene_ratio,
        expected_scenes=expected_scenes,
        length_ratio=length_ratio,
        action_count=action_count,
        transition_count=transition_count,
        scene_count=scene_count,
        dialogue_count=dialogue_count,
        dialogue_target=dialogue_target,
        hook_hits=hook_hits,
        hook_target=hook_target,
        long_dialogues=long_dialogues,
        vague_hits=vague_hits,
    )

    statistics = [
        f"分集：识别到 {episode_count} 集，目标 {expected_episodes} 集。",
        f"场景：识别到 {scene_count} 个，目标不少于 {scene_target} 个。",
        f"正文有效长度：约 {compact_length} 字符，目标不少于 {length_target} 字。",
        f"表演元素：动作段 {action_count} 个、转场 {transition_count} 个、逐句台词 {dialogue_count} 句。",
        f"人物与制作：识别到约 {len(speakers)} 个台词角色、{len(locations)} 个不同场景地点。",
        f"节奏信号：识别到 {hook_hits} 处开场钩子、悬念或反转表达。",
    ]
    summary = {
        "S": "结构和执行指标优秀，剧本已经具备较成熟的交付基础；建议集中做人物语言差异化和拍摄细节复核。",
        "A": "整体完成度良好，主要结构可直接使用，但仍有少量内容密度、台词或节奏问题值得精修。",
        "B": "核心框架可用，优点和问题都较明显；完成重点修改后，成片效果会有显著提升。",
        "C": "基本框架已经建立，但完整性、可拍摄性或节奏存在较明显短板，需要系统修改。",
        "D": "当前文本更接近素材或梗概，距离完整可拍摄剧本仍有较大差距，建议重写关键部分。",
    }[grade]
    return QualityReport(
        overall_score=overall,
        grade=grade,
        dimension_scores=dimensions,
        summary=summary,
        statistics=statistics,
        strengths=strengths,
        weaknesses=weaknesses,
        dimension_analysis=detailed_dimensions,
        episode_analysis=episode_analysis,
        suggestions=suggestions,
    )


def _build_strengths(
    *,
    episode_count: int,
    expected_episodes: int,
    scene_count: int,
    scene_target: int,
    action_count: int,
    transition_count: int,
    dialogue_count: int,
    speaker_count: int,
    hook_hits: int,
    expected_hooks: int,
    compact_length: int,
    expected_length: int,
    vague_hits: list[str],
) -> list[str]:
    strengths: list[str] = []
    if episode_count == expected_episodes:
        strengths.append(f"分集结构完整，已识别到全部 {expected_episodes} 集，便于按集拍摄和发布。")
    elif episode_count:
        strengths.append(f"已经建立明确的分集结构，目前可识别 {episode_count} 集。")
    if scene_count >= scene_target:
        strengths.append(f"场景展开充分，共 {scene_count} 场，达到不少于 {scene_target} 场的目标。")
    if action_count >= scene_count and scene_count:
        strengths.append("每个场景基本都有动作描述，演员走位和镜头画面具有较好的执行基础。")
    if transition_count >= scene_count and scene_count:
        strengths.append("转场标记覆盖充分，分镜和后期剪辑衔接较清楚。")
    if dialogue_count >= max(expected_episodes * 8, 1):
        strengths.append(f"逐句台词较充足，共识别 {dialogue_count} 句，剧本不是单纯用梗概代替表演。")
    if speaker_count >= 2:
        strengths.append(f"识别到约 {speaker_count} 个台词角色，具备人物互动和冲突展开的基础。")
    if hook_hits >= expected_hooks:
        strengths.append(f"钩子、悬念或反转信号较充足，共识别 {hook_hits} 处，符合短视频留存需求。")
    if compact_length >= expected_length:
        strengths.append("正文内容量达到目标，场景、动作和台词具备进一步精修的空间。")
    if not vague_hits:
        strengths.append("未发现“此处省略”“二人争吵”等明显用概述代替正式剧本的表达。")
    if not strengths:
        strengths.append("文本已经提供了可继续修改的故事素材和基础方向。")
    return strengths


def _build_weaknesses(
    *,
    episode_count: int,
    expected_episodes: int,
    scene_count: int,
    scene_target: int,
    action_count: int,
    transition_count: int,
    dialogue_count: int,
    dialogue_target: int,
    hook_hits: int,
    hook_target: int,
    compact_length: int,
    length_target: int,
    long_dialogues: list[str],
    vague_hits: list[str],
    inner_monologue_hits: list[str],
    location_count: int,
) -> list[str]:
    weaknesses: list[str] = []
    if episode_count < expected_episodes:
        weaknesses.append(
            f"分集不完整或标题格式不统一：只识别到 {episode_count}/{expected_episodes} 集，可能导致内容遗漏。"
        )
    if scene_count < scene_target:
        weaknesses.append(
            f"场景展开不足：当前 {scene_count} 场，低于目标 {scene_target} 场，冲突可能停留在梗概层面。"
        )
    if action_count < scene_count:
        weaknesses.append(
            f"有约 {scene_count - action_count} 个场景缺少明确【动作】段，演员和摄影难以判断具体表演与画面。"
        )
    if transition_count < scene_count:
        weaknesses.append(
            f"有约 {scene_count - transition_count} 个场景缺少【转场】，会增加分镜和剪辑阶段的补充工作。"
        )
    if compact_length < length_target:
        weaknesses.append(
            f"内容量仅约达到目标的 {round(compact_length / max(length_target, 1) * 100)}%，部分情节可能推进过快。"
        )
    if dialogue_count < dialogue_target:
        weaknesses.append(
            f"逐句台词偏少：识别到 {dialogue_count} 句，建议目标约 {dialogue_target} 句以上，人物冲突可能不够具体。"
        )
    if hook_hits < hook_target:
        weaknesses.append(
            f"开场钩子和结尾悬念不足：识别到 {hook_hits}/{hook_target} 处，可能影响前几秒留存和追更欲望。"
        )
    if long_dialogues:
        weaknesses.append(
            f"有 {len(long_dialogues)} 句台词超过 55 字，口播感可能偏重，演员表演和短视频节奏容易变慢。"
        )
    if vague_hits:
        weaknesses.append(
            f"发现 {len(vague_hits)} 处概括或省略式表达，例如“{_excerpt(vague_hits[0])}”，需要改成可拍动作和逐句台词。"
        )
    if inner_monologue_hits:
        weaknesses.append(
            f"发现 {len(inner_monologue_hits)} 处偏小说化心理表达，例如“{_excerpt(inner_monologue_hits[0])}”，应转化为可见行为。"
        )
    if location_count > max(expected_episodes * 3, 4):
        weaknesses.append(
            f"识别到 {location_count} 个不同地点，场景切换较多，可能增加置景、转场和拍摄成本。"
        )
    if not weaknesses:
        weaknesses.append(
            "未发现明显结构性缺口；当前主要风险是自动规则无法判断人物动机是否可信、台词是否有独特个性，仍需人工细读。"
        )
    return weaknesses


def _build_dimension_analysis(
    *,
    dimensions: dict[str, tuple[int, int]],
    episode_count: int,
    expected_episodes: int,
    episode_info_count: int,
    scene_count: int,
    scene_target: int,
    action_count: int,
    transition_count: int,
    metadata_hits: int,
    compact_length: int,
    length_target: int,
    dialogue_count: int,
    dialogue_target: int,
    speaker_count: int,
    location_count: int,
    hook_hits: int,
    hook_target: int,
    hook_lines: list[str],
) -> list[DimensionAnalysis]:
    episode_score, episode_max = dimensions["分集完整性"]
    format_score, format_max = dimensions["格式规范"]
    content_score, content_max = dimensions["内容充实度"]
    production_score, production_max = dimensions["场景与台词可拍性"]
    hook_score, hook_max = dimensions["钩子与短剧节奏"]
    hook_evidence = f"代表性表达：“{_excerpt(hook_lines[0])}”" if hook_lines else "未识别到明确钩子文本。"
    return [
        DimensionAnalysis(
            "分集完整性",
            episode_score,
            episode_max,
            _level_conclusion(episode_score, episode_max, "分集组织"),
            f"识别到 {episode_count}/{expected_episodes} 集，其中 {episode_info_count} 集含“本集信息”。",
            "分集缺失或标题不统一会让后续生成、修改、拍摄排期和平台连载出现断层。",
            "补齐缺失分集，并统一使用“# 第X集《标题》”和“## 本集信息”结构。",
        ),
        DimensionAnalysis(
            "格式规范",
            format_score,
            format_max,
            _level_conclusion(format_score, format_max, "剧本格式"),
            (
                f"共 {scene_count} 场；动作段 {action_count} 个，转场 {transition_count} 个；"
                f"场景元数据命中 {metadata_hits} 项。"
            ),
            "格式越完整，导演、演员、摄影和剪辑越容易直接理解并执行，减少二次拆稿成本。",
            "逐场补齐出场人物、场景目标、画面说明、动作、逐句台词和转场。",
        ),
        DimensionAnalysis(
            "内容充实度",
            content_score,
            content_max,
            _level_conclusion(content_score, content_max, "内容展开"),
            f"有效长度约 {compact_length} 字符，目标不少于 {length_target} 字符。",
            "内容量不足通常意味着冲突被概述、人物反应缺失或关键转折缺少铺垫；过度填充则会拖慢节奏。",
            "优先补充能改变人物选择或推动冲突的动作与台词，避免只增加无效描述。",
        ),
        DimensionAnalysis(
            "场景与台词可拍性",
            production_score,
            production_max,
            _level_conclusion(production_score, production_max, "拍摄执行"),
            (
                f"场景 {scene_count}/{scene_target}，逐句台词 {dialogue_count}/{dialogue_target}；"
                f"约 {speaker_count} 个台词角色、{location_count} 个地点。"
            ),
            "场景和台词不足会让演员没有具体行为，地点过多则会提高制作成本和现场调度压力。",
            "让每场戏具备明确目标、动作对抗和台词结果，同时合并功能重复的地点。",
        ),
        DimensionAnalysis(
            "钩子与短剧节奏",
            hook_score,
            hook_max,
            _level_conclusion(hook_score, hook_max, "短剧节奏"),
            f"识别到 {hook_hits}/{hook_target} 处钩子、悬念或反转。{hook_evidence}",
            "短剧前几秒缺少异常画面或强问题会降低停留，集尾没有未解决冲突会削弱追更动力。",
            "每集开场立即给出危机、秘密或反常动作，结尾让新信息改变人物处境，而不是只写情绪收束。",
        ),
    ]


def _build_episode_analysis(
    *,
    episode_sections: list[tuple[int, str, str]],
    expected_scenes: int,
    expected_words: int,
) -> list[str]:
    results: list[str] = []
    for number, heading, body in episode_sections:
        if number <= 0:
            continue
        length = len(re.sub(r"\s+", "", body))
        scenes = len(re.findall(r"(?m)^##\s*场景\s*\d+", body))
        dialogues = len(_dialogue_lines(body))
        actions = len(re.findall(r"(?m)^【动作】", body))
        transitions = len(re.findall(r"(?m)^【转场】", body))
        hooks = len(_matching_lines(body, (r"开场.{0,8}钩子", r"结尾钩子", r"悬念", r"反转")))
        positives: list[str] = []
        concerns: list[str] = []
        if scenes >= expected_scenes:
            positives.append("场景数量达标")
        else:
            concerns.append(f"仅 {scenes}/{expected_scenes} 场")
        if length >= expected_words:
            positives.append("内容量达标")
        else:
            concerns.append(f"内容量约 {length}/{expected_words} 字")
        if actions >= scenes and transitions >= scenes and scenes:
            positives.append("动作与转场完整")
        else:
            concerns.append("动作或转场覆盖不足")
        if dialogues >= 8:
            positives.append(f"有 {dialogues} 句逐句台词")
        else:
            concerns.append(f"逐句台词仅 {dialogues} 句")
        if hooks >= 2:
            positives.append("开场和结尾节奏信号较完整")
        else:
            concerns.append("钩子或反转信号不足")
        positive_text = "、".join(positives) if positives else "暂未发现突出的结构优势"
        concern_text = "、".join(concerns) if concerns else "未发现明显结构缺口"
        results.append(f"第 {number} 集（{_excerpt(heading, 36)}）：优点为{positive_text}；需关注{concern_text}。")
    if not results:
        results.append("未能按“# 第X集《标题》”识别分集，因此无法进行逐集比较；请先统一分集标题。")
    return results


def _prioritized_suggestions(
    *,
    episode_count: int,
    expected_episodes: int,
    scene_ratio: float,
    expected_scenes: int,
    length_ratio: float,
    action_count: int,
    transition_count: int,
    scene_count: int,
    dialogue_count: int,
    dialogue_target: int,
    hook_hits: int,
    hook_target: int,
    long_dialogues: list[str],
    vague_hits: list[str],
) -> list[str]:
    suggestions: list[str] = []
    if episode_count < expected_episodes:
        suggestions.append("最高优先级：补齐缺失分集并统一标题，先解决全剧结构断层。")
    if scene_ratio < 1:
        suggestions.append(f"高优先级：把每集扩展到至少 {expected_scenes} 个有明确目标和结果的完整场景。")
    if action_count < scene_count or transition_count < scene_count:
        suggestions.append("高优先级：逐场补齐可见动作和转场，使剧本可以直接交给导演拆分镜。")
    if dialogue_count < dialogue_target:
        suggestions.append("高优先级：增加推动冲突的逐句台词，并让每句台词都产生信息、选择或关系变化。")
    if hook_hits < hook_target:
        suggestions.append("中优先级：逐集重写开场5秒和结尾钩子，使用具体危机、秘密或反常画面。")
    if length_ratio < 1:
        suggestions.append("中优先级：补充关键反应、动作对抗和转折铺垫，不要用重复说明机械凑字数。")
    if long_dialogues:
        suggestions.append("中优先级：拆分超过55字的长台词，用停顿、反应镜头和对手回应提高节奏。")
    if vague_hits:
        suggestions.append("中优先级：把省略式或概括式表达改写为演员可执行的动作与逐句对白。")
    if not suggestions:
        suggestions.extend(
            [
                "精修人物语言：让不同角色在句式、语气、攻击方式和回避方式上具有明显差异。",
                "人工复核动机：检查每次反转前是否有足够铺垫，人物选择是否符合其目标和处境。",
                "进行拍摄复核：由导演确认场地、道具、群演和镜头设计是否符合实际预算。",
            ]
        )
    return suggestions


def _episode_sections(text: str) -> list[tuple[int, str, str]]:
    pattern = re.compile(r"(?m)^#\s*第\s*(\d+)\s*集[^\n]*")
    matches = list(pattern.finditer(text))
    if not matches:
        return [(0, "未识别分集标题", text)]
    sections: list[tuple[int, str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections.append((int(match.group(1)), match.group(0).strip(), text[match.start():end]))
    return sections


def _dialogue_lines(text: str) -> list[str]:
    return re.findall(r"(?m)^[^\s#\-【】][^：:\n]{0,18}[：:](?:（[^）]*）)?\s*\S+[^\n]*", text)


def _speaker_name(line: str) -> str:
    parts = re.split(r"[：:]", line, maxsplit=1)
    return parts[0].strip() if len(parts) == 2 else ""


def _dialogue_content(line: str) -> str:
    parts = re.split(r"[：:]", line, maxsplit=1)
    return parts[1].strip() if len(parts) == 2 else line


def _matching_lines(text: str, patterns: tuple[str, ...]) -> list[str]:
    results: list[str] = []
    for line in text.splitlines():
        if any(re.search(pattern, line, re.IGNORECASE) for pattern in patterns):
            stripped = line.strip()
            if stripped and stripped not in results:
                results.append(stripped)
    return results


def _scene_locations(scene_headings: list[str]) -> set[str]:
    locations: set[str] = set()
    for heading in scene_headings:
        content = re.sub(r"^##\s*场景\s*\d+\s*[：:]?\s*", "", heading).strip()
        content = re.sub(r"^(内|外|内/外|外/内)[.．、\s-]*", "", content)
        location = re.split(r"\s*[-—]\s*", content, maxsplit=1)[0].strip()
        if location:
            locations.add(location)
    return locations


def _excerpt(text: str, limit: int = 60) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    return compact if len(compact) <= limit else compact[:limit] + "…"


def _level_conclusion(score: int, maximum: int, subject: str) -> str:
    ratio = score / max(maximum, 1)
    if ratio >= 0.9:
        return f"{subject}表现优秀，已达到较成熟的交付标准。"
    if ratio >= 0.75:
        return f"{subject}整体良好，存在少量可以精修的问题。"
    if ratio >= 0.55:
        return f"{subject}基本可用，但短板会明显影响最终成片。"
    return f"{subject}存在较大缺口，需要优先修改。"


def _infer_episode_count(text: str) -> int:
    values = [int(value) for value in re.findall(r"(?m)^#\s*第\s*(\d+)\s*集", text)]
    return max(values, default=1)


def _grade(score: int) -> str:
    if score >= 90:
        return "S"
    if score >= 80:
        return "A"
    if score >= 70:
        return "B"
    if score >= 60:
        return "C"
    return "D"
