"""Persistence helpers for AI-adapted scripts and generated clip variants."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.config import settings
from app.services.ai_video_script import AIVideoProject, ClipVariant, VideoShot
from app.services.file_manager import safe_filename


def save_project(project: AIVideoProject) -> Path:
    path = project_path(project.project_id, project.title)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(project.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)
    markdown_path(project).write_text(project_to_markdown(project), encoding="utf-8")
    return path


def load_project(path: Path) -> AIVideoProject:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("AI适配版剧本文件格式错误。")
    return AIVideoProject.from_dict(data)


def list_projects() -> list[Path]:
    paths = [path for path in settings.AI_SCRIPTS_DIR.glob("*.json") if path.is_file()]
    return sorted(paths, key=lambda path: path.stat().st_mtime, reverse=True)


def project_path(project_id: str, title: str) -> Path:
    matches = list(settings.AI_SCRIPTS_DIR.glob(f"*_{project_id}.json"))
    if matches:
        return matches[0]
    return settings.AI_SCRIPTS_DIR / f"{safe_filename(title)}_AI适配版_{project_id}.json"


def markdown_path(project: AIVideoProject) -> Path:
    return project_path(project.project_id, project.title).with_suffix(".md")


def project_workspace(project: AIVideoProject) -> Path:
    path = settings.VIDEO_PROJECTS_DIR / project.project_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def shot_clip_directory(project: AIVideoProject, shot: VideoShot) -> Path:
    path = project_workspace(project) / "clips" / shot.shot_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def create_variant_path(project: AIVideoProject, shot: VideoShot, suffix: str = ".mp4") -> tuple[str, Path]:
    variant_id = f"variant_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    return variant_id, shot_clip_directory(project, shot) / f"{variant_id}{suffix}"


def add_variant(
    project: AIVideoProject,
    shot_id: str,
    *,
    variant_id: str,
    path: Path,
    prompt: str,
    task_id: str = "",
    select: bool = False,
) -> ClipVariant:
    shot = find_shot(project, shot_id)
    variant = ClipVariant(
        variant_id=variant_id,
        path=str(Path(path).resolve()),
        prompt=prompt,
        created_at=datetime.now().isoformat(timespec="seconds"),
        task_id=task_id,
    )
    shot.variants.append(variant)
    if select or not shot.selected_variant_id:
        shot.selected_variant_id = variant.variant_id
    save_project(project)
    return variant


def select_variant(project: AIVideoProject, shot_id: str, variant_id: str) -> None:
    shot = find_shot(project, shot_id)
    if not any(variant.variant_id == variant_id for variant in shot.variants):
        raise ValueError("所选视频片段版本不存在。")
    shot.selected_variant_id = variant_id
    save_project(project)


def update_shot_prompt(
    project: AIVideoProject,
    shot_id: str,
    prompt: str,
    negative_prompt: str,
) -> None:
    shot = find_shot(project, shot_id)
    shot.prompt = prompt.strip()
    shot.negative_prompt = negative_prompt.strip()
    save_project(project)


def move_shot(project: AIVideoProject, shot_id: str, offset: int) -> bool:
    ordered = sorted(project.shots, key=lambda shot: shot.order)
    current_index = next((index for index, shot in enumerate(ordered) if shot.shot_id == shot_id), -1)
    target_index = current_index + offset
    if current_index < 0 or target_index < 0 or target_index >= len(ordered):
        return False
    ordered[current_index], ordered[target_index] = ordered[target_index], ordered[current_index]
    for index, shot in enumerate(ordered, 1):
        shot.order = index
    project.shots = ordered
    save_project(project)
    return True


def selected_clip_paths(project: AIVideoProject) -> list[Path]:
    paths: list[Path] = []
    for shot in sorted(project.shots, key=lambda item: item.order):
        variant = selected_variant(shot)
        if not variant:
            raise RuntimeError(f"镜头 {shot.order}《{shot.title}》还没有选定视频片段。")
        path = Path(variant.path)
        if not path.exists():
            raise RuntimeError(f"镜头 {shot.order} 的选定视频文件不存在：{path}")
        paths.append(path)
    return paths


def selected_variant(shot: VideoShot) -> Optional[ClipVariant]:
    for variant in shot.variants:
        if variant.variant_id == shot.selected_variant_id:
            return variant
    return None


def find_shot(project: AIVideoProject, shot_id: str) -> VideoShot:
    for shot in project.shots:
        if shot.shot_id == shot_id:
            return shot
    raise ValueError(f"找不到镜头：{shot_id}")


def project_display_name(path: Path) -> str:
    try:
        project = load_project(path)
    except Exception:
        return Path(path).name
    ready = sum(1 for shot in project.shots if selected_variant(shot))
    return f"{project.title}｜{len(project.shots)}镜头｜已选 {ready}/{len(project.shots)}"


def project_to_markdown(project: AIVideoProject) -> str:
    lines = [
        f"# 《{project.title}》AI视频适配版剧本",
        "",
        f"- 项目ID：{project.project_id}",
        f"- 原始剧本：{project.source_script_path}",
        f"- 画幅：{project.aspect_ratio}",
        f"- 视觉风格：{project.visual_style}",
        "",
        "## 全片统一提示词",
        project.global_prompt,
        "",
        "## 人物视觉圣经",
        project.character_bible,
        "",
        "## 场景视觉圣经",
        project.location_bible,
        "",
        "## AI视频分镜",
    ]
    for shot in sorted(project.shots, key=lambda item: item.order):
        lines.extend(
            [
                "",
                f"### 镜头 {shot.order}｜第{shot.episode}集｜{shot.title}",
                f"- 场景：{shot.scene}",
                f"- 时长：{shot.duration_seconds}秒",
                f"- 景别：{shot.shot_size}",
                f"- 镜头运动：{shot.camera_movement}",
                f"- 画面：{shot.visual_description}",
                f"- 动作：{shot.action}",
                f"- 台词：{shot.dialogue or '无'}",
                f"- 声音：{shot.audio or '无'}",
                f"- 连续性：{shot.continuity}",
                "",
                "**视频生成提示词**",
                "",
                shot.prompt,
                "",
                "**负面提示词**",
                "",
                shot.negative_prompt,
            ]
        )
    return "\n".join(lines)


def delete_project(path: Path) -> None:
    project = load_project(path)
    for candidate in (Path(path), markdown_path(project)):
        if candidate.exists():
            candidate.unlink()


def safe_video_filename(name: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\r\n\t]", "_", name.strip())
    return cleaned[:80] or "AI视频"
