from __future__ import annotations

import base64
import io
import json
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from app.config import settings
from app.services import video_project_manager
from app.services.ai_video_script import (
    AIVideoProject,
    AIVideoScriptGenerator,
    VideoShot,
    parse_ai_video_project,
)
from app.services.video_api_client import (
    VideoAPIClient,
    VideoAPIConfig,
    _normalize_jimeng_credentials,
    _volcengine_sign_headers,
)
from app.services.video_assembler import assemble_video


def sample_project() -> AIVideoProject:
    return AIVideoProject(
        project_id="project-test",
        title="AI视频测试",
        source_script_path="source.txt",
        created_at="2026-06-14T12:00:00",
        aspect_ratio="9:16",
        visual_style="写实",
        global_prompt="统一写实电影风格",
        character_bible="女主黑色短发，白衬衫",
        location_bible="夜晚办公室，冷色灯光",
        director_review="审核通过",
        shots=[
            VideoShot(
                shot_id="shot-1",
                order=1,
                episode=1,
                scene="办公室 夜",
                title="推门",
                duration_seconds=3,
                shot_size="中景",
                camera_movement="缓慢推进",
                visual_description="女主推门进入办公室",
                action="推开门并停住",
                dialogue="谁在里面？",
                audio="门轴声",
                continuity="白衬衫，右手持手机",
                prompt="写实电影镜头，黑色短发女主穿白衬衫推开办公室门",
                negative_prompt="字幕，水印，变脸",
            ),
            VideoShot(
                shot_id="shot-2",
                order=2,
                episode=1,
                scene="办公室 夜",
                title="发现戒指",
                duration_seconds=4,
                shot_size="特写",
                camera_movement="固定",
                visual_description="桌面戒指反射冷光",
                action="女主拿起戒指",
                dialogue="这是谁的？",
                audio="低沉音乐",
                continuity="同一办公室，同一服装",
                prompt="戒指特写，女主右手拿起戒指，冷色电影灯光",
                negative_prompt="字幕，水印，手指变形",
            ),
        ],
    )


class FakeLLMClient:
    model = "fake"
    base_url = "https://example.invalid"

    def __init__(self, outputs: list[str]) -> None:
        self.outputs = iter(outputs)
        self.calls = 0

    def generate(self, **_kwargs: object) -> str:
        self.calls += 1
        return next(self.outputs)


class FakeResponse:
    def __init__(self, payload: dict[str, object], content_type: str = "application/json") -> None:
        self.payload = json.dumps(payload).encode("utf-8")
        self.headers = {"Content-Type": content_type}

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


class BinaryResponse:
    def __init__(self, payload: bytes, content_type: str = "video/mp4") -> None:
        self.payload = payload
        self.headers = {"Content-Type": content_type}

    def __enter__(self) -> "BinaryResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


class VideoWorkflowTests(unittest.TestCase):
    def test_parse_ai_project_and_multi_agent_generation(self) -> None:
        final_json = json.dumps(
            {
                "global_prompt": "写实统一风格",
                "character_bible": "女主黑色短发",
                "location_bible": "办公室冷光",
                "shots": [
                    {
                        "episode": 1,
                        "scene": "办公室 夜",
                        "title": "推门",
                        "duration_seconds": 5,
                        "shot_size": "中景",
                        "camera_movement": "推进",
                        "visual_description": "女主推门",
                        "action": "推门并停住",
                        "dialogue": "谁在里面？",
                        "audio": "门声",
                        "continuity": "白衬衫",
                        "prompt": "写实中景，女主推门进入办公室",
                        "negative_prompt": "字幕，水印",
                    }
                ],
            },
            ensure_ascii=False,
        )
        client = FakeLLMClient(["视觉圣经", '{"shots":[]}', "导演审核", final_json])
        generator = AIVideoScriptGenerator(client)  # type: ignore[arg-type]
        project = generator.generate(
            title="测试",
            script_text="原剧本",
            source_script_path=Path("source.txt"),
            aspect_ratio="9:16",
            visual_style="写实",
            target_clip_seconds=5,
        )

        self.assertEqual(client.calls, 4)
        self.assertEqual(len(project.shots), 1)
        self.assertEqual(project.shots[0].duration_seconds, 5)
        self.assertTrue(project.shots[0].shot_id)

    def test_local_json_repair_fixes_missing_comma(self) -> None:
        malformed = """{
          "global_prompt": "写实"
          "character_bible": "女主黑色短发",
          "location_bible": "办公室",
          "shots": [
            {
              "episode": 1,
              "scene": "办公室 夜"
              "title": "推门",
              "duration_seconds": 5,
              "shot_size": "中景",
              "camera_movement": "推进",
              "visual_description": "女主推门",
              "action": "推门",
              "dialogue": "",
              "audio": "",
              "continuity": "白衬衫",
              "prompt": "女主推门进入办公室",
              "negative_prompt": "字幕，水印",
            }
          ],
        }"""
        project = parse_ai_video_project(
            malformed,
            title="测试",
            source_script_path=Path("source.txt"),
            aspect_ratio="9:16",
            visual_style="写实",
            director_review="通过",
            target_clip_seconds=5,
        )
        self.assertEqual(len(project.shots), 1)
        self.assertEqual(project.character_bible, "女主黑色短发")

    def test_generator_retries_single_truncated_shot_batch(self) -> None:
        repaired_json = json.dumps(
            {
                "global_prompt": "写实",
                "character_bible": "女主黑色短发",
                "location_bible": "办公室",
                "shots": [
                    {
                        "episode": 1,
                        "scene": "办公室",
                        "title": "推门",
                        "duration_seconds": 5,
                        "shot_size": "中景",
                        "camera_movement": "固定",
                        "visual_description": "女主推门",
                        "action": "推门",
                        "dialogue": "",
                        "audio": "",
                        "continuity": "白衬衫",
                        "prompt": "女主推门",
                        "negative_prompt": "水印",
                    }
                ],
            },
            ensure_ascii=False,
        )
        client = FakeLLMClient(
            [
                "视觉圣经",
                '{"shots":[]}',
                "导演审核",
                '{"shots":[{"episode":1,"scene":"办公室","title":"无法闭合"',
                repaired_json,
            ]
        )
        generator = AIVideoScriptGenerator(client)  # type: ignore[arg-type]
        project = generator.generate(
            title="测试",
            script_text="原剧本",
            source_script_path=Path("source.txt"),
            aspect_ratio="9:16",
            visual_style="写实",
            target_clip_seconds=5,
        )
        self.assertEqual(client.calls, 5)
        self.assertEqual(len(project.shots), 1)

    def test_long_script_is_planned_and_finalized_in_batches(self) -> None:
        first_outline = json.dumps(
            {
                "shots": [
                    {
                        "unit_id": 1,
                        "episode": 1,
                        "scene": "场景1 客厅 日",
                        "title": "开门",
                        "story_beat": "女主推门进入客厅",
                        "duration_seconds": 4,
                    },
                    {
                        "unit_id": 1,
                        "episode": 1,
                        "scene": "场景1 客厅 日",
                        "title": "发现信封",
                        "story_beat": "女主发现桌上的信封",
                        "duration_seconds": 4,
                    },
                ]
            },
            ensure_ascii=False,
        )
        second_outline = json.dumps(
            {
                "shots": [
                    {
                        "unit_id": 2,
                        "episode": 1,
                        "scene": "场景2 走廊 夜",
                        "title": "追出门",
                        "story_beat": "女主追到走廊",
                        "duration_seconds": 5,
                    }
                ]
            },
            ensure_ascii=False,
        )

        def detail_output(numbers: list[int]) -> str:
            return json.dumps(
                {
                    "shots": [
                        {
                            "shot_no": number,
                            "episode": 1,
                            "scene": f"场景{number}",
                            "title": f"镜头{number}",
                            "duration_seconds": 5,
                            "shot_size": "中景",
                            "camera_movement": "固定",
                            "visual_description": f"画面{number}",
                            "action": f"动作{number}",
                            "dialogue": "",
                            "audio": "环境声",
                            "continuity": "服装一致",
                            "prompt": f"完整提示词{number}",
                            "negative_prompt": "水印",
                        }
                        for number in numbers
                    ]
                },
                ensure_ascii=False,
            )

        client = FakeLLMClient(
            [
                "视觉圣经",
                first_outline,
                second_outline,
                "导演审核",
                detail_output([1, 2]),
                detail_output([3]),
            ]
        )
        generator = AIVideoScriptGenerator(client)  # type: ignore[arg-type]
        script_text = """# 第1集
## 场景1：客厅 日
女主推门进入客厅，发现桌上的信封。
## 场景2：走廊 夜
女主追出门来到走廊。
"""
        with (
            patch.object(settings, "AI_VIDEO_SCENE_BATCH_SIZE", 1),
            patch.object(settings, "AI_VIDEO_SHOT_BATCH_SIZE", 2),
        ):
            project = generator.generate(
                title="长剧本测试",
                script_text=script_text,
                source_script_path=Path("source.txt"),
                aspect_ratio="9:16",
                visual_style="写实",
                target_clip_seconds=5,
            )

        self.assertEqual(client.calls, 6)
        self.assertEqual([shot.title for shot in project.shots], ["镜头1", "镜头2", "镜头3"])

    def test_truncated_json_reports_output_cutoff(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "末尾被截断"):
            parse_ai_video_project(
                '{"shots":[{"episode":1,"scene":"客厅","title":"未结束"',
                title="测试",
                source_script_path=Path("source.txt"),
                aspect_ratio="9:16",
                visual_style="写实",
                director_review="通过",
                target_clip_seconds=5,
            )

    def test_project_persistence_variants_and_order(self) -> None:
        project = sample_project()
        with tempfile.TemporaryDirectory() as temp_dir:
            ai_dir = Path(temp_dir) / "ai"
            video_dir = Path(temp_dir) / "video"
            ai_dir.mkdir()
            video_dir.mkdir()
            with (
                patch.object(settings, "AI_SCRIPTS_DIR", ai_dir),
                patch.object(settings, "VIDEO_PROJECTS_DIR", video_dir),
            ):
                project_path = video_project_manager.save_project(project)
                clip = video_dir / "clip.mp4"
                clip.write_bytes(b"video")
                video_project_manager.add_variant(
                    project,
                    "shot-1",
                    variant_id="variant-1",
                    path=clip,
                    prompt="第一次提示词",
                    select=True,
                )
                video_project_manager.move_shot(project, "shot-2", -1)
                loaded = video_project_manager.load_project(project_path)

                self.assertEqual(loaded.shots[0].shot_id, "shot-2")
                shot_one = video_project_manager.find_shot(loaded, "shot-1")
                self.assertEqual(shot_one.selected_variant_id, "variant-1")
                self.assertEqual(len(shot_one.variants), 1)

    def test_generic_video_api_async_polling_and_base64_result(self) -> None:
        video_bytes = b"fake-mp4-content"
        responses = iter(
            [
                FakeResponse({"task_id": "task-123", "status": "queued"}),
                FakeResponse(
                    {
                        "status": "completed",
                        "data": {"b64_json": base64.b64encode(video_bytes).decode("ascii")},
                    }
                ),
            ]
        )

        def opener(_request: object, timeout: int) -> FakeResponse:
            self.assertGreater(timeout, 0)
            return next(responses)

        config = VideoAPIConfig(
            create_url="https://video.example/create",
            status_url_template="https://video.example/tasks/{task_id}",
            api_key="secret",
            model="video-model",
            poll_interval=0.01,
            result_base64_paths="data.b64_json",
        )
        client = VideoAPIClient(config, opener=opener, sleep=lambda _seconds: None)
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "clip.mp4"
            result = client.generate(
                prompt="test prompt",
                negative_prompt="watermark",
                duration=5,
                aspect_ratio="9:16",
                output_path=target,
            )
            self.assertEqual(result.task_id, "task-123")
            self.assertEqual(target.read_bytes(), video_bytes)

    def test_jimeng_api_signing_submission_polling_and_download(self) -> None:
        requests: list[object] = []
        video_bytes = b"jimeng-video"

        def opener(request: object, timeout: int) -> object:
            self.assertGreater(timeout, 0)
            requests.append(request)
            url = getattr(request, "full_url")
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            if query.get("Action") == ["CVSync2AsyncSubmitTask"]:
                body = json.loads(getattr(request, "data").decode("utf-8"))
                self.assertEqual(body["req_key"], "jimeng_ti2v_v30_pro")
                self.assertEqual(body["frames"], 241)
                self.assertEqual(body["aspect_ratio"], "9:16")
                headers = {key.lower(): value for key, value in request.header_items()}
                self.assertIn(
                    "hmac-sha256 credential=aklt-test-ak/",
                    headers["authorization"].lower(),
                )
                self.assertIn("x-date", headers)
                self.assertIn("x-content-sha256", headers)
                return FakeResponse({"code": 10000, "data": {"task_id": "jimeng-task"}})
            if query.get("Action") == ["CVSync2AsyncGetResult"]:
                body = json.loads(getattr(request, "data").decode("utf-8"))
                self.assertEqual(body["task_id"], "jimeng-task")
                return FakeResponse(
                    {
                        "code": 10000,
                        "data": {
                            "status": "done",
                            "video_url": "https://video.example/jimeng.mp4",
                        },
                    }
                )
            self.assertEqual(url, "https://video.example/jimeng.mp4")
            return BinaryResponse(video_bytes)

        config = VideoAPIConfig(
            provider="jimeng",
            create_url="https://visual.volcengineapi.com",
            api_key="AKLT-test-ak",
            secret_key="test-secret-key-that-is-long-enough",
            model="jimeng_ti2v_v30_pro",
            poll_interval=0.01,
        )
        client = VideoAPIClient(config, opener=opener, sleep=lambda _seconds: None)
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "jimeng.mp4"
            result = client.generate(
                prompt="电影感人物走入房间",
                negative_prompt="字幕，水印",
                duration=8,
                aspect_ratio="9:16",
                output_path=target,
            )
            self.assertEqual(result.task_id, "jimeng-task")
            self.assertEqual(target.read_bytes(), video_bytes)
        self.assertEqual(len(requests), 3)

    def test_jimeng_credentials_are_cleaned_after_copying_labels(self) -> None:
        access_key, secret_key = _normalize_jimeng_credentials(
            " AccessKeyId： AKLT-example \nSecretAccessKey: example-secret-value ",
            "",
        )
        self.assertEqual(access_key, "AKLT-example")
        self.assertEqual(secret_key, "example-secret-value")

    def test_jimeng_401_has_actionable_permission_message(self) -> None:
        payload = json.dumps(
            {
                "code": 50400,
                "message": "Access Denied",
                "request_id": "request-test",
            }
        ).encode("utf-8")

        def opener(request: object, timeout: int) -> object:
            raise urllib.error.HTTPError(
                getattr(request, "full_url"),
                401,
                "Unauthorized",
                {},
                io.BytesIO(payload),
            )

        client = VideoAPIClient(
            VideoAPIConfig(
                provider="jimeng",
                create_url="https://visual.volcengineapi.com",
                api_key="AKLT-test-key",
                secret_key="test-secret-key-that-is-long-enough",
                model="jimeng_ti2v_v30_pro",
            ),
            opener=opener,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(RuntimeError, "(?s)禁用旧密钥.*模型req_key.*对应即梦AI"):
                client.generate(
                    prompt="人物走入房间",
                    negative_prompt="水印",
                    duration=5,
                    aspect_ratio="9:16",
                    output_path=Path(temp_dir) / "clip.mp4",
                )

    def test_volcengine_signer_is_deterministic(self) -> None:
        from datetime import datetime, timezone

        headers = _volcengine_sign_headers(
            method="POST",
            url=(
                "https://visual.volcengineapi.com/"
                "?Action=CVSync2AsyncSubmitTask&Version=2022-08-31"
            ),
            body=b'{"req_key":"jimeng_ti2v_v30_pro"}',
            access_key="test-ak",
            secret_key="test-sk",
            region="cn-north-1",
            service="cv",
            now=datetime(2026, 6, 15, 8, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(headers["X-Date"], "20260615T083000Z")
        self.assertEqual(
            headers["X-Content-Sha256"],
            "1d39c1c255be84278c03fedf00bec1b28b20f834df2f15ec6f2bfcc68fc9f91b",
        )
        self.assertIn(
            "Credential=test-ak/20260615/cn-north-1/cv/request",
            headers["Authorization"],
        )

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
    def test_ffmpeg_assembles_selected_clips_in_order(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        self.assertIsNotNone(ffmpeg)
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            first = temp / "first.mp4"
            second = temp / "second.mp4"
            output = temp / "output.mp4"
            for path, color in ((first, "red"), (second, "blue")):
                result = subprocess.run(
                    [
                        str(ffmpeg),
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"color=c={color}:s=320x240:d=0.2",
                        "-c:v",
                        "libx264",
                        "-pix_fmt",
                        "yuv420p",
                        str(path),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
            assembled = assemble_video([first, second], output, aspect_ratio="16:9")
            self.assertTrue(assembled.exists())
            self.assertGreater(assembled.stat().st_size, 0)

    def test_direct_parser_accepts_markdown_json_fence(self) -> None:
        project = parse_ai_video_project(
            """```json
            {"shots":[{"episode":1,"scene":"客厅","title":"镜头",
            "duration_seconds":20,"shot_size":"近景","camera_movement":"固定",
            "visual_description":"人物抬头","action":"抬头","dialogue":"",
            "audio":"","continuity":"白衬衫","prompt":"人物抬头",
            "negative_prompt":"水印"}]}
            ```""",
            title="测试",
            source_script_path=Path("source.txt"),
            aspect_ratio="9:16",
            visual_style="写实",
            director_review="通过",
            target_clip_seconds=5,
        )
        self.assertEqual(project.shots[0].duration_seconds, 15)


if __name__ == "__main__":
    unittest.main()
