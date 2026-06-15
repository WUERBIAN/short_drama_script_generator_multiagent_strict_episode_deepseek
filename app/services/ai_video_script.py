"""Multi-agent conversion from a drama script to an AI-video shot plan."""
from __future__ import annotations

import ast
import json
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import settings
from app.services.deepseek_client import DeepSeekClient
from app.services.generation_control import raise_if_cancelled


ProgressCallback = Optional[Callable[[int, str], None]]


@dataclass
class ClipVariant:
    variant_id: str
    path: str
    prompt: str
    created_at: str
    task_id: str = ""


@dataclass
class VideoShot:
    shot_id: str
    order: int
    episode: int
    scene: str
    title: str
    duration_seconds: int
    shot_size: str
    camera_movement: str
    visual_description: str
    action: str
    dialogue: str
    audio: str
    continuity: str
    prompt: str
    negative_prompt: str
    variants: list[ClipVariant] = field(default_factory=list)
    selected_variant_id: str = ""


@dataclass
class AIVideoProject:
    project_id: str
    title: str
    source_script_path: str
    created_at: str
    aspect_ratio: str
    visual_style: str
    global_prompt: str
    character_bible: str
    location_bible: str
    director_review: str
    shots: list[VideoShot]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AIVideoProject":
        shots: list[VideoShot] = []
        for raw_shot in data.get("shots", []):
            variants = [
                ClipVariant(**variant)
                for variant in raw_shot.get("variants", [])
                if isinstance(variant, dict)
            ]
            payload = dict(raw_shot)
            payload["variants"] = variants
            shots.append(VideoShot(**payload))
        payload = dict(data)
        payload["shots"] = shots
        return cls(**payload)


class AIVideoScriptGenerator:
    """Run cinematography, storyboard, director, and finalization agents."""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def generate(
        self,
        *,
        title: str,
        script_text: str,
        source_script_path: Path,
        aspect_ratio: str,
        visual_style: str,
        target_clip_seconds: int,
        progress: ProgressCallback = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> AIVideoProject:
        script_units = _split_script_units(script_text)
        raise_if_cancelled(cancel_event)
        self._emit(progress, 3, "摄影指导智能体正在建立人物、场景和视觉连续性……")
        visual_plan = self.client.generate(
            system_prompt=(
                "你是影视摄影指导和美术指导智能体。分析短剧中的人物外形、服装、场景、"
                "道具、光线、色彩和镜头连续性，为AI视频生成建立稳定的视觉圣经。"
            ),
            prompt=self._visual_plan_prompt(title, script_text, aspect_ratio, visual_style),
            max_tokens=6000,
            cancel_event=cancel_event,
        )

        scene_batch_size = settings.AI_VIDEO_SCENE_BATCH_SIZE
        scene_batches = list(_batched(script_units, scene_batch_size))
        shot_outlines: list[dict[str, Any]] = []
        for batch_index, units in enumerate(scene_batches, 1):
            raise_if_cancelled(cancel_event)
            percent = 12 + int(34 * batch_index / max(1, len(scene_batches)))
            self._emit(
                progress,
                percent,
                f"分镜规划智能体正在处理场景批次 {batch_index}/{len(scene_batches)}……",
            )
            raw_outline = self.client.generate(
                system_prompt=(
                    "你是专业分镜师。只为当前场景批次规划精简镜头清单，每个镜头只承载一个动作重点。"
                    "必须输出单一合法JSON对象，不要输出Markdown或解释。"
                ),
                prompt=self._outline_batch_prompt(
                    title,
                    units,
                    visual_plan,
                    aspect_ratio,
                    visual_style,
                    target_clip_seconds,
                ),
                max_tokens=min(settings.MAX_TOKENS, settings.AI_VIDEO_BATCH_MAX_TOKENS),
                cancel_event=cancel_event,
            )
            planned = self._parse_outline_batch(raw_outline, units, target_clip_seconds)
            shot_outlines.extend(planned)

        for shot_number, outline in enumerate(shot_outlines, 1):
            outline["shot_no"] = shot_number

        raise_if_cancelled(cancel_event)
        self._emit(progress, 52, "导演智能体正在审核完整镜头清单和拍摄可执行性……")
        director_review = self.client.generate(
            system_prompt=(
                "你是短剧导演智能体。审核分镜是否忠于剧本、镜头是否连续、动作是否适合AI视频生成、"
                "人物和场景是否稳定，并给出必须修改清单。"
            ),
            prompt=self._director_outline_prompt(script_text, visual_plan, shot_outlines),
            max_tokens=min(5000, settings.MAX_TOKENS),
            cancel_event=cancel_event,
        )

        shot_batches = list(_batched(shot_outlines, settings.AI_VIDEO_SHOT_BATCH_SIZE))
        finalized_shots: list[dict[str, Any]] = []
        for batch_index, outlines in enumerate(shot_batches, 1):
            raise_if_cancelled(cancel_event)
            percent = 60 + int(35 * batch_index / max(1, len(shot_batches)))
            self._emit(
                progress,
                percent,
                f"镜头定稿智能体正在生成批次 {batch_index}/{len(shot_batches)}……",
            )
            finalized_shots.extend(
                self._generate_detail_batch(
                    outlines,
                    title=title,
                    visual_plan=visual_plan,
                    director_review=director_review,
                    aspect_ratio=aspect_ratio,
                    visual_style=visual_style,
                    target_clip_seconds=target_clip_seconds,
                    progress=progress,
                    progress_percent=percent,
                    cancel_event=cancel_event,
                )
            )

        raise_if_cancelled(cancel_event)
        self._emit(progress, 97, "正在按镜头顺序组装并校验AI适配版剧本……")
        assembled_output = json.dumps(
            {
                "global_prompt": (
                    f"{visual_style}，{aspect_ratio}画幅，人物、服装、场景、道具、"
                    "光线和色彩在全部镜头中保持统一。"
                ),
                "character_bible": visual_plan,
                "location_bible": visual_plan,
                "shots": finalized_shots,
            },
            ensure_ascii=False,
        )
        project = parse_ai_video_project(
            assembled_output,
            title=title,
            source_script_path=source_script_path,
            aspect_ratio=aspect_ratio,
            visual_style=visual_style,
            director_review=director_review,
            target_clip_seconds=target_clip_seconds,
        )
        self._emit(progress, 100, f"AI适配版剧本已生成，共 {len(project.shots)} 个视频镜头。")
        return project

    def _parse_outline_batch(
        self,
        raw_output: str,
        units: list[dict[str, Any]],
        target_clip_seconds: int,
    ) -> list[dict[str, Any]]:
        try:
            data = _extract_json_object(raw_output)
            raw_shots = data.get("shots")
            if not isinstance(raw_shots, list) or not raw_shots:
                raise RuntimeError("分镜规划没有返回镜头。")
        except RuntimeError:
            return [_fallback_outline(unit, target_clip_seconds) for unit in units]

        outlines: list[dict[str, Any]] = []
        units_by_id = {int(unit["unit_id"]): unit for unit in units}
        for index, raw_shot in enumerate(raw_shots):
            if not isinstance(raw_shot, dict):
                continue
            unit_id = _bounded_int(raw_shot.get("unit_id"), 0, 0, 999999)
            unit = units_by_id.get(unit_id, units[min(index, len(units) - 1)])
            outlines.append(_normalize_outline(raw_shot, unit, target_clip_seconds))
        return outlines or [_fallback_outline(unit, target_clip_seconds) for unit in units]

    def _generate_detail_batch(
        self,
        outlines: list[dict[str, Any]],
        *,
        title: str,
        visual_plan: str,
        director_review: str,
        aspect_ratio: str,
        visual_style: str,
        target_clip_seconds: int,
        progress: ProgressCallback,
        progress_percent: int,
        cancel_event: Optional[threading.Event],
        allow_retry: bool = True,
    ) -> list[dict[str, Any]]:
        raise_if_cancelled(cancel_event)
        raw_output = self.client.generate(
            system_prompt=(
                "你是AI视频制片与分镜定稿智能体。只完成当前这一小批镜头，落实导演意见。"
                "必须输出单一合法JSON对象，不要输出Markdown或解释。"
            ),
            prompt=self._detail_batch_prompt(
                title,
                outlines,
                visual_plan,
                director_review,
                aspect_ratio,
                visual_style,
                target_clip_seconds,
            ),
            max_tokens=min(settings.MAX_TOKENS, settings.AI_VIDEO_BATCH_MAX_TOKENS),
            cancel_event=cancel_event,
        )
        try:
            data = _extract_json_object(raw_output)
            raw_shots = data.get("shots")
            if not isinstance(raw_shots, list) or not raw_shots:
                raise RuntimeError("镜头定稿批次没有返回镜头。")
            return _merge_shot_details(outlines, raw_shots, visual_style)
        except RuntimeError:
            reason = "输出在末尾被截断" if _looks_truncated_json(raw_output) else "JSON格式异常"
            self._emit(
                progress,
                progress_percent,
                f"检测到当前镜头批次{reason}，正在缩小批次自动重试……",
            )
            if len(outlines) > 1:
                midpoint = len(outlines) // 2
                return self._generate_detail_batch(
                    outlines[:midpoint],
                    title=title,
                    visual_plan=visual_plan,
                    director_review=director_review,
                    aspect_ratio=aspect_ratio,
                    visual_style=visual_style,
                    target_clip_seconds=target_clip_seconds,
                    progress=progress,
                    progress_percent=progress_percent,
                    cancel_event=cancel_event,
                    allow_retry=allow_retry,
                ) + self._generate_detail_batch(
                    outlines[midpoint:],
                    title=title,
                    visual_plan=visual_plan,
                    director_review=director_review,
                    aspect_ratio=aspect_ratio,
                    visual_style=visual_style,
                    target_clip_seconds=target_clip_seconds,
                    progress=progress,
                    progress_percent=progress_percent,
                    cancel_event=cancel_event,
                    allow_retry=allow_retry,
                )
            if allow_retry:
                return self._generate_detail_batch(
                    outlines,
                    title=title,
                    visual_plan=visual_plan,
                    director_review=director_review,
                    aspect_ratio=aspect_ratio,
                    visual_style=visual_style,
                    target_clip_seconds=target_clip_seconds,
                    progress=progress,
                    progress_percent=progress_percent,
                    cancel_event=cancel_event,
                    allow_retry=False,
                )
            return [_fallback_shot_detail(outlines[0], visual_style)]

    def _outline_batch_prompt(
        self,
        title: str,
        units: list[dict[str, Any]],
        visual_plan: str,
        aspect_ratio: str,
        visual_style: str,
        target_clip_seconds: int,
    ) -> str:
        unit_payload = [
            {
                "unit_id": unit["unit_id"],
                "episode": unit["episode"],
                "scene": unit["scene"],
                "content": _limit_text(unit["content"], 6000),
            }
            for unit in units
        ]
        return f"""
项目：《{title}》
画幅：{aspect_ratio}
视觉风格：{visual_style}
每个镜头目标时长：约 {target_clip_seconds} 秒，最长15秒。

视觉连续性摘要：
{_limit_text(visual_plan, 6000)}

当前场景批次：
{json.dumps(unit_payload, ensure_ascii=False)}

把当前场景拆成精简镜头清单，只输出：
{{
  "shots": [
    {{
      "unit_id": 1,
      "episode": 1,
      "scene": "场景名称",
      "title": "镜头标题",
      "story_beat": "对应的剧情、动作和必要台词",
      "duration_seconds": {target_clip_seconds}
    }}
  ]
}}

每个镜头只包含一个动作重点；不得遗漏关键动作、台词、情绪变化和反转。
不要在此阶段扩写完整视频提示词，以免输出过长。
""".strip()

    def _director_outline_prompt(
        self,
        script_text: str,
        visual_plan: str,
        shot_outlines: list[dict[str, Any]],
    ) -> str:
        return f"""
原始剧本摘要：
{_limit_text(script_text, 12000)}

视觉圣经摘要：
{_limit_text(visual_plan, 6000)}

完整精简镜头清单：
{json.dumps({"shots": shot_outlines}, ensure_ascii=False)}

请审核是否遗漏关键剧情、镜头动作是否过载、镜头顺序是否连贯，以及人物、服装、场景、
道具、光线和轴线是否连续。给出定稿时必须落实的修改清单。只需输出审核意见，不要重写JSON。
""".strip()

    def _detail_batch_prompt(
        self,
        title: str,
        outlines: list[dict[str, Any]],
        visual_plan: str,
        director_review: str,
        aspect_ratio: str,
        visual_style: str,
        target_clip_seconds: int,
    ) -> str:
        return f"""
项目：《{title}》
画幅：{aspect_ratio}
视觉风格：{visual_style}
目标时长：每镜约 {target_clip_seconds} 秒，最长15秒。

视觉圣经摘要：
{_limit_text(visual_plan, 7000)}

导演审核：
{_limit_text(director_review, 5000)}

本批镜头清单：
{json.dumps(outlines, ensure_ascii=False)}

只为本批镜头输出严格JSON：
{{
  "shots": [
    {{
      "shot_no": 1,
      "episode": 1,
      "scene": "场景",
      "title": "标题",
      "duration_seconds": {target_clip_seconds},
      "shot_size": "景别",
      "camera_movement": "镜头运动",
      "visual_description": "画面构图和可见内容",
      "action": "单一明确动作",
      "dialogue": "台词，没有则为空",
      "audio": "环境声、对白和音乐",
      "continuity": "与前后镜头一致的要素",
      "prompt": "可直接发送给视频模型的完整提示词",
      "negative_prompt": "字幕，文字，logo，水印，变形手指，多余肢体，人物变脸，画面闪烁"
    }}
  ]
}}

必须保留 shot_no 和原顺序，返回数量必须与本批清单完全一致。
每个 prompt 都要独立写全人物外形、服装、场景、动作、景别、机位、运动、光线、风格和连续性，
不能使用“同上”或“继续上一镜”。只输出JSON，不要Markdown代码围栏。
""".strip()

    def _emit(self, progress: ProgressCallback, percent: int, text: str) -> None:
        if progress:
            progress(percent, text)

    def _visual_plan_prompt(
        self,
        title: str,
        script_text: str,
        aspect_ratio: str,
        visual_style: str,
    ) -> str:
        return f"""
项目：《{title}》
画幅：{aspect_ratio}
目标视觉风格：{visual_style}

原始剧本：
{script_text}

请输出：
1. 主要人物视觉圣经：年龄、面部特征、发型、服装、体态、情绪基线、不可变化的识别特征。
2. 场景圣经：空间布局、材质、色调、时间、固定道具和光线方向。
3. 全片摄影规则：镜头语言、景深、色彩、光比、手持或稳定器策略。
4. 连续性规则：人物站位、视线方向、服装道具、昼夜和动作衔接。
5. AI生成风险：容易变脸、穿帮、动作过载、文字水印等风险及规避方式。
""".strip()


def _split_script_units(script_text: str, max_chars: int = 6000) -> list[dict[str, Any]]:
    lines = script_text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    episode_pattern = re.compile(r"^\s*#{0,6}\s*第\s*(\d+)\s*集")
    scene_pattern = re.compile(
        r"^\s*#{0,6}\s*(?:场景\s*\d*|第\s*\d+\s*场)\s*[:：]?\s*(.*)$"
    )
    episode = 1
    current_episode = 1
    current_scene = ""
    current_lines: list[str] = []
    scene_blocks: list[tuple[int, str, str]] = []

    def flush_scene() -> None:
        if not current_lines:
            return
        content = "\n".join(current_lines).strip()
        if content:
            scene_blocks.append((current_episode, current_scene, content))

    for line in lines:
        episode_match = episode_pattern.match(line)
        if episode_match:
            flush_scene()
            current_lines = []
            current_scene = ""
            episode = max(1, int(episode_match.group(1)))
            current_episode = episode
            continue
        scene_match = scene_pattern.match(line)
        if scene_match:
            flush_scene()
            current_episode = episode
            current_scene = line.lstrip("# ").strip() or f"场景 {len(scene_blocks) + 1}"
            current_lines = [line]
            continue
        if current_lines:
            current_lines.append(line)
    flush_scene()

    units: list[dict[str, Any]] = []
    if scene_blocks:
        for block_episode, scene, content in scene_blocks:
            chunks = _chunk_text(content, max_chars)
            for chunk_index, chunk in enumerate(chunks, 1):
                suffix = f"（续{chunk_index}）" if len(chunks) > 1 else ""
                units.append(
                    {
                        "unit_id": len(units) + 1,
                        "episode": block_episode,
                        "scene": f"{scene}{suffix}",
                        "content": chunk,
                    }
                )
    else:
        chunks = _chunk_text(script_text.strip() or "未提供具体剧本内容。", max_chars)
        for chunk_index, chunk in enumerate(chunks, 1):
            units.append(
                {
                    "unit_id": len(units) + 1,
                    "episode": 1,
                    "scene": f"内容片段 {chunk_index}",
                    "content": chunk,
                }
            )
    return units


def _chunk_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_chars:
        split_at = remaining.rfind("\n", 0, max_chars)
        if split_at < max_chars // 2:
            split_at = max_chars
        chunks.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def _batched(items: list[dict[str, Any]], batch_size: int) -> list[list[dict[str, Any]]]:
    return [items[index : index + batch_size] for index in range(0, len(items), batch_size)]


def _normalize_outline(
    raw_shot: dict[str, Any],
    unit: dict[str, Any],
    target_clip_seconds: int,
) -> dict[str, Any]:
    return {
        "unit_id": unit["unit_id"],
        "episode": _bounded_int(raw_shot.get("episode"), unit["episode"], 1, 999),
        "scene": _clean_text(raw_shot.get("scene"), unit["scene"]),
        "title": _clean_text(raw_shot.get("title"), f"镜头 {unit['unit_id']}"),
        "story_beat": _clean_text(
            raw_shot.get("story_beat") or raw_shot.get("action"),
            _limit_text(unit["content"], 1200),
        ),
        "duration_seconds": _bounded_int(
            raw_shot.get("duration_seconds"),
            target_clip_seconds,
            1,
            15,
        ),
    }


def _fallback_outline(unit: dict[str, Any], target_clip_seconds: int) -> dict[str, Any]:
    return {
        "unit_id": unit["unit_id"],
        "episode": unit["episode"],
        "scene": unit["scene"],
        "title": f"{unit['scene']}核心剧情",
        "story_beat": _limit_text(unit["content"], 1200),
        "duration_seconds": _bounded_int(target_clip_seconds, 5, 1, 15),
    }


def _merge_shot_details(
    outlines: list[dict[str, Any]],
    raw_shots: list[Any],
    visual_style: str,
) -> list[dict[str, Any]]:
    valid_shots = [shot for shot in raw_shots if isinstance(shot, dict)]
    if len(valid_shots) != len(outlines):
        raise RuntimeError(
            f"镜头定稿批次返回 {len(valid_shots)} 项，预期 {len(outlines)} 项。"
        )
    shots_by_number = {
        _bounded_int(shot.get("shot_no"), 0, 0, 999999): shot
        for shot in valid_shots
        if _bounded_int(shot.get("shot_no"), 0, 0, 999999) > 0
    }
    merged: list[dict[str, Any]] = []
    for index, outline in enumerate(outlines):
        raw_shot = shots_by_number.get(outline["shot_no"], valid_shots[index])
        shot = _fallback_shot_detail(outline, visual_style)
        for field_name in (
            "episode",
            "scene",
            "title",
            "duration_seconds",
            "shot_size",
            "camera_movement",
            "visual_description",
            "action",
            "dialogue",
            "audio",
            "continuity",
            "prompt",
            "negative_prompt",
        ):
            if field_name in raw_shot:
                shot[field_name] = raw_shot[field_name]
        shot["shot_no"] = outline["shot_no"]
        shot["duration_seconds"] = _bounded_int(
            shot.get("duration_seconds"),
            outline["duration_seconds"],
            1,
            15,
        )
        merged.append(shot)
    return merged


def _fallback_shot_detail(outline: dict[str, Any], visual_style: str) -> dict[str, Any]:
    story_beat = _clean_text(outline.get("story_beat"), "人物完成当前剧情动作")
    scene = _clean_text(outline.get("scene"), "场景")
    return {
        "shot_no": outline["shot_no"],
        "episode": outline["episode"],
        "scene": scene,
        "title": _clean_text(outline.get("title"), f"镜头 {outline['shot_no']}"),
        "duration_seconds": _bounded_int(outline.get("duration_seconds"), 5, 1, 15),
        "shot_size": "中景",
        "camera_movement": "固定镜头",
        "visual_description": story_beat,
        "action": story_beat,
        "dialogue": "",
        "audio": "保留现场环境声，按剧情需要加入对白和克制的背景音乐",
        "continuity": "人物外形、服装、场景、道具、光线方向和动作衔接保持一致",
        "prompt": (
            f"{visual_style}，{scene}，{story_beat}，中景，固定机位，电影化光线，"
            "人物外形、服装、道具和空间关系保持稳定，无字幕无水印"
        ),
        "negative_prompt": "字幕，文字，logo，水印，变形手指，多余肢体，人物变脸，画面闪烁",
    }


def _limit_text(text: Any, max_chars: int) -> str:
    value = _clean_text(text)
    if len(value) <= max_chars:
        return value
    return value[:max_chars].rstrip() + "\n[内容已按批次截取]"


def parse_ai_video_project(
    raw_text: str,
    *,
    title: str,
    source_script_path: Path,
    aspect_ratio: str,
    visual_style: str,
    director_review: str,
    target_clip_seconds: int,
) -> AIVideoProject:
    data = _extract_json_object(raw_text)
    raw_shots = data.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise RuntimeError("AI适配版剧本没有有效的 shots 镜头列表，请重试。")

    shots: list[VideoShot] = []
    for index, raw_shot in enumerate(raw_shots, 1):
        if not isinstance(raw_shot, dict):
            continue
        duration = _bounded_int(raw_shot.get("duration_seconds"), target_clip_seconds, 1, 15)
        shots.append(
            VideoShot(
                shot_id=f"shot_{index:04d}_{uuid.uuid4().hex[:8]}",
                order=index,
                episode=_bounded_int(raw_shot.get("episode"), 1, 1, 999),
                scene=_clean_text(raw_shot.get("scene"), f"场景 {index}"),
                title=_clean_text(raw_shot.get("title"), f"镜头 {index}"),
                duration_seconds=duration,
                shot_size=_clean_text(raw_shot.get("shot_size"), "中景"),
                camera_movement=_clean_text(raw_shot.get("camera_movement"), "固定镜头"),
                visual_description=_clean_text(raw_shot.get("visual_description")),
                action=_clean_text(raw_shot.get("action")),
                dialogue=_clean_text(raw_shot.get("dialogue")),
                audio=_clean_text(raw_shot.get("audio")),
                continuity=_clean_text(raw_shot.get("continuity")),
                prompt=_clean_text(raw_shot.get("prompt")),
                negative_prompt=_clean_text(
                    raw_shot.get("negative_prompt"),
                    "字幕，文字，logo，水印，变形手指，多余肢体，人物变脸，画面闪烁",
                ),
            )
        )
    if not shots:
        raise RuntimeError("AI适配版剧本中的镜头结构无效，请重试。")

    return AIVideoProject(
        project_id=uuid.uuid4().hex,
        title=title,
        source_script_path=str(Path(source_script_path).resolve()),
        created_at=datetime.now().isoformat(timespec="seconds"),
        aspect_ratio=aspect_ratio,
        visual_style=visual_style,
        global_prompt=_clean_text(data.get("global_prompt"), visual_style),
        character_bible=_clean_text(data.get("character_bible")),
        location_bible=_clean_text(data.get("location_bible")),
        director_review=director_review,
        shots=shots,
    )


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = _strip_json_wrapping(raw_text)
    start = text.find("{")
    if start >= 0 and _looks_truncated_json(text[start:]):
        raise RuntimeError("AI适配版剧本JSON输出在末尾被截断，请缩小生成批次后重试。")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("AI适配版剧本未返回合法JSON对象。")
    source = text[start : end + 1]
    data, last_error = _decode_json_candidates(source)
    if data is None:
        context = _json_error_context(source, last_error)
        raise RuntimeError(
            f"AI适配版剧本JSON解析失败：{last_error}。错误附近：{context}"
        ) from last_error
    if not isinstance(data, dict):
        raise RuntimeError("AI适配版剧本JSON顶层必须是对象。")
    return data


def _strip_json_wrapping(raw_text: str) -> str:
    text = raw_text.strip().lstrip("\ufeff")
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _looks_truncated_json(raw_text: str) -> bool:
    text = _strip_json_wrapping(raw_text)
    start = text.find("{")
    if start < 0:
        return False
    depth = 0
    in_string = False
    escaped = False
    for char in text[start:]:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
    return in_string or depth > 0


def _decode_json_candidates(source: str) -> tuple[Optional[Any], Optional[Exception]]:
    candidates = [
        source,
        _normalize_json_punctuation(source),
        _repair_common_json(source),
        _repair_common_json(_normalize_json_punctuation(source)),
    ]
    seen: set[str] = set()
    last_error: Optional[Exception] = None
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            return json.loads(candidate, strict=False), None
        except json.JSONDecodeError as exc:
            last_error = exc
        try:
            literal = ast.literal_eval(candidate)
            if isinstance(literal, (dict, list)):
                return literal, None
        except (SyntaxError, ValueError) as exc:
            last_error = exc
    return None, last_error


def _normalize_json_punctuation(source: str) -> str:
    return (
        source.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\uff1a", ":")
        .replace("\uff0c", ",")
    )


def _repair_common_json(source: str) -> str:
    repaired = _remove_json_comments(source)
    repaired = re.sub(r",(\s*[}\]])", r"\1", repaired)
    repaired = _insert_missing_line_commas(repaired)
    repaired = re.sub(r"}\s*{", "},{", repaired)
    repaired = re.sub(r"]\s*\"", '],"', repaired)
    repaired = re.sub(r"\"\s*\"", '","', repaired)
    return repaired


def _remove_json_comments(source: str) -> str:
    output: list[str] = []
    in_string = False
    escaped = False
    index = 0
    while index < len(source):
        char = source[index]
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            output.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < len(source) and source[index + 1] == "/":
            index += 2
            while index < len(source) and source[index] not in "\r\n":
                index += 1
            continue
        output.append(char)
        index += 1
    return "".join(output)


def _insert_missing_line_commas(source: str) -> str:
    lines = source.splitlines()
    repaired: list[str] = []
    for line in lines:
        stripped = line.lstrip()
        if repaired and stripped and _starts_json_value(stripped):
            previous = repaired[-1].rstrip()
            if _needs_comma_before(previous, stripped):
                repaired[-1] = previous + ","
        repaired.append(line)
    return "\n".join(repaired)


def _starts_json_value(line: str) -> bool:
    return line.startswith(('"', "{", "[", "true", "false", "null", "-")) or line[:1].isdigit()


def _needs_comma_before(previous: str, current: str) -> bool:
    if not previous or previous.endswith((",", "{", "[", ":")):
        return False
    if current.startswith(("}", "]", ",")):
        return False
    previous_last = previous[-1]
    return previous_last in ('"', "}", "]") or previous_last.isdigit() or previous.endswith(
        ("true", "false", "null")
    )


def _json_error_context(source: str, error: Optional[Exception]) -> str:
    if isinstance(error, json.JSONDecodeError):
        start = max(0, error.pos - 100)
        end = min(len(source), error.pos + 100)
        return re.sub(r"\s+", " ", source[start:end]).strip()
    return "无法定位具体位置"


def _clean_text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(float(value))
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))
