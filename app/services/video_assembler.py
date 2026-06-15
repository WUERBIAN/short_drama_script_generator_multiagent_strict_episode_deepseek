"""FFmpeg-based assembly of selected AI-generated clips."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from app.config import settings
from app.services.generation_control import GenerationCancelled


def assemble_video(
    clip_paths: list[Path],
    output_path: Path,
    *,
    aspect_ratio: str,
    progress: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    if not clip_paths:
        raise RuntimeError("没有可合并的视频片段。")
    ffmpeg = shutil.which(settings.FFMPEG_PATH) or (
        settings.FFMPEG_PATH if Path(settings.FFMPEG_PATH).exists() else ""
    )
    if not ffmpeg:
        raise RuntimeError("未找到 ffmpeg，请安装后配置 FFMPEG_PATH。")
    for path in clip_paths:
        if not Path(path).exists():
            raise RuntimeError(f"视频片段不存在：{path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ai_video_merge_") as temp_dir:
        temp = Path(temp_dir)
        concat_file = temp / "clips.txt"
        concat_file.write_text(
            "\n".join(f"file '{_escape_concat_path(Path(path).resolve())}'" for path in clip_paths),
            encoding="utf-8",
        )
        if progress:
            progress("正在尝试无损快速合并视频片段……")
        fast_command = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        fast_code, _fast_stderr = _run_command(fast_command, cancel_event)
        if fast_code == 0 and output_path.exists() and output_path.stat().st_size > 0:
            return output_path

        if progress:
            progress("片段编码参数不一致，正在统一画幅和编码后合并……")
        width, height = _target_size(aspect_ratio)
        normalized_paths: list[Path] = []
        for index, clip in enumerate(clip_paths, 1):
            normalized = temp / f"normalized_{index:04d}.mp4"
            command = [
                ffmpeg,
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(clip),
                "-map",
                "0:v:0",
                "-vf",
                (
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30"
                ),
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                str(normalized),
            ]
            return_code, stderr = _run_command(command, cancel_event)
            if return_code != 0:
                raise RuntimeError(
                    f"统一第 {index} 个视频片段失败：{stderr[-1200:]}"
                )
            normalized_paths.append(normalized)

        concat_file.write_text(
            "\n".join(f"file '{_escape_concat_path(path)}'" for path in normalized_paths),
            encoding="utf-8",
        )
        final_command = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        return_code, stderr = _run_command(final_command, cancel_event)
        if return_code != 0:
            raise RuntimeError(f"合并视频失败：{stderr[-1600:]}")
    return output_path


def _target_size(aspect_ratio: str) -> tuple[int, int]:
    if aspect_ratio == "16:9":
        return 1920, 1080
    if aspect_ratio == "1:1":
        return 1080, 1080
    return 1080, 1920


def _escape_concat_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", "'\\''")


def _run_command(
    command: list[str],
    cancel_event: Optional[threading.Event],
) -> tuple[int, str]:
    process = subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    while True:
        if cancel_event and cancel_event.is_set():
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
            raise GenerationCancelled("视频合并已由用户结束。")
        try:
            _stdout, stderr = process.communicate(timeout=0.2)
            return process.returncode, stderr or ""
        except subprocess.TimeoutExpired:
            time.sleep(0.05)
