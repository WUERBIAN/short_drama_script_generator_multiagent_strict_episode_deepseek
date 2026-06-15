"""生成结果和日志文件管理。"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, List, Optional

from app.config import settings


def safe_filename(name: str) -> str:
    name = name.strip() or "未命名短剧"
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]", "_", name)
    name = re.sub(r"\s+", "_", name)
    return name[:80] or "未命名短剧"


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def save_script(title: str, content: str) -> Path:
    filepath = settings.SCRIPTS_DIR / f"{safe_filename(title)}_剧本_{timestamp()}.txt"
    filepath.write_text(content, encoding="utf-8")
    return filepath


def save_initial_script(
    title: str,
    content: str,
    request: Optional[dict[str, Any]] = None,
) -> Path:
    chain_id = uuid.uuid4().hex
    filepath = _unique_path(
        settings.SCRIPTS_DIR / f"{safe_filename(title)}_剧本_v001_{timestamp()}.txt"
    )
    filepath.write_text(content, encoding="utf-8")
    _append_version_record(
        {
            "chain_id": chain_id,
            "version": 1,
            "path": filepath.name,
            "title": title,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "parent_path": None,
            "source": "generation",
            "feedback": "",
            "agent_name": "",
            "director_review": "",
            "request": request or {},
        }
    )
    return filepath


def save_revision_script(
    title: str,
    content: str,
    source_path: Path,
    feedback: str,
    agent_name: str,
    director_review: str,
    request: Optional[dict[str, Any]] = None,
) -> tuple[Path, dict[str, Any]]:
    parent = ensure_version_record(source_path, title=title, request=request)
    records = load_version_records()
    chain_versions = [
        int(record.get("version", 0))
        for record in records
        if record.get("chain_id") == parent["chain_id"]
    ]
    version = max(chain_versions, default=0) + 1
    filepath = _unique_path(
        settings.SCRIPTS_DIR
        / f"{safe_filename(title)}_剧本_v{version:03d}_{timestamp()}.txt"
    )
    filepath.write_text(content, encoding="utf-8")
    record = {
        "chain_id": parent["chain_id"],
        "version": version,
        "path": filepath.name,
        "title": title,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "parent_path": Path(source_path).name,
        "parent_version": int(parent.get("version", 1)),
        "source": "revision",
        "feedback": feedback,
        "agent_name": agent_name,
        "director_review": director_review,
        "request": request or parent.get("request", {}),
    }
    _append_version_record(record)
    return filepath, record


def save_log(title: str, content: str) -> Path:
    filepath = settings.LOGS_DIR / f"{safe_filename(title)}_日志_{timestamp()}.txt"
    filepath.write_text(content, encoding="utf-8")
    return filepath


def save_last_generation(payload: dict[str, Any]) -> None:
    filepath = settings.DATA_DIR / "last_generation.json"
    filepath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_last_generation() -> Optional[dict[str, Any]]:
    filepath = settings.DATA_DIR / "last_generation.json"
    if not filepath.exists():
        return None
    try:
        data = json.loads(filepath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def load_version_records() -> list[dict[str, Any]]:
    if not settings.VERSIONS_FILE.exists():
        return []
    try:
        data = json.loads(settings.VERSIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [record for record in data if isinstance(record, dict)]


def get_version_record(path: Path) -> Optional[dict[str, Any]]:
    filename = Path(path).name
    for record in load_version_records():
        if record.get("path") == filename:
            return record
    return None


def ensure_version_record(
    path: Path,
    title: str = "",
    request: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    path = Path(path)
    existing = get_version_record(path)
    if existing:
        return existing
    record = {
        "chain_id": uuid.uuid4().hex,
        "version": 1,
        "path": path.name,
        "title": title or _title_from_script_filename(path.name),
        "created_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
        "parent_path": None,
        "source": "legacy",
        "feedback": "",
        "agent_name": "",
        "director_review": "",
        "request": request or {},
    }
    _append_version_record(record)
    return record


def list_script_versions(path: Path) -> list[dict[str, Any]]:
    current = get_version_record(path)
    if not current:
        return []
    records = [
        record
        for record in load_version_records()
        if record.get("chain_id") == current.get("chain_id")
        and (settings.SCRIPTS_DIR / str(record.get("path", ""))).exists()
    ]
    return sorted(records, key=lambda record: int(record.get("version", 0)))


def remove_version_record(path: Path) -> None:
    filename = Path(path).name
    records = [record for record in load_version_records() if record.get("path") != filename]
    _write_version_records(records)


def clear_version_records() -> None:
    _write_version_records([])


def version_display_name(path: Path) -> str:
    record = get_version_record(path)
    if not record:
        return Path(path).name
    version = int(record.get("version", 1))
    source = "初始版" if record.get("source") in ("generation", "legacy") else "修改版"
    return f"[v{version:03d} {source}] {Path(path).name}"


def request_from_version(path: Path) -> Optional[dict[str, Any]]:
    record = get_version_record(path)
    if not record:
        return None
    request = record.get("request")
    return request if isinstance(request, dict) and request else None


def _append_version_record(record: dict[str, Any]) -> None:
    records = load_version_records()
    records = [item for item in records if item.get("path") != record.get("path")]
    records.append(record)
    _write_version_records(records)


def _write_version_records(records: list[dict[str, Any]]) -> None:
    settings.VERSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = settings.VERSIONS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(settings.VERSIONS_FILE)


def _title_from_script_filename(filename: str) -> str:
    stem = Path(filename).stem
    return re.split(r"_剧本(?:_v\d+)?_\d{8}_\d{6}$", stem, maxsplit=1)[0] or stem


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def list_files(directory: Path, suffixes: Iterable[str]) -> List[Path]:
    suffixes = tuple(s.lower() for s in suffixes)
    files = [p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in suffixes]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def list_scripts() -> List[Path]:
    return list_files(settings.SCRIPTS_DIR, settings.SCRIPT_SUFFIXES)


def list_logs() -> List[Path]:
    return list_files(settings.LOGS_DIR, settings.LOG_SUFFIXES)


def delete_file(path: Path) -> None:
    path = Path(path)
    if path.exists() and path.is_file():
        path.unlink()
    if path.parent.resolve() == settings.SCRIPTS_DIR.resolve():
        remove_version_record(path)


def clear_directory(directory: Path, suffixes: Iterable[str]) -> int:
    count = 0
    for path in list_files(directory, suffixes):
        path.unlink()
        count += 1
    if Path(directory).resolve() == settings.SCRIPTS_DIR.resolve():
        clear_version_records()
    return count


def export_file(source: Path, target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    shutil.copy2(source, target)
    return target


def open_directory(path: Path) -> None:
    path = Path(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


def open_file(path: Path) -> None:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)
