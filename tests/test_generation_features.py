from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import settings
from app.services import file_manager
from app.services.deepseek_client import friendly_api_error, validate_deepseek_api_key
from app.services.generation_control import GenerationCancelled
from app.services.script_generator import ScriptGenerator, ScriptRequest
from app.services.script_quality import evaluate_script


class FakeClient:
    model = "fake-model"
    base_url = "https://example.invalid"

    def __init__(self, outputs: list[str]) -> None:
        self.outputs = iter(outputs)
        self.calls: list[dict[str, object]] = []

    def generate(self, **kwargs: object) -> str:
        self.calls.append(kwargs)
        return next(self.outputs)


def make_request() -> ScriptRequest:
    return ScriptRequest(
        title="测试短剧",
        theme="成长",
        genre="都市情感",
        platform="抖音",
        episode_count=1,
        duration_per_episode=90,
        target_audience="18-35岁",
        min_words_per_episode=500,
        scene_count_per_episode=2,
    )


class GenerationFeatureTests(unittest.TestCase):
    def test_api_key_validation_rejects_empty_placeholder_and_bad_format(self) -> None:
        self.assertIsNotNone(validate_deepseek_api_key(""))
        self.assertIsNotNone(validate_deepseek_api_key("your_deepseek_api_key_here"))
        self.assertIsNotNone(validate_deepseek_api_key("not-a-key"))
        self.assertIsNone(validate_deepseek_api_key("sk-" + ("a" * 30)))

    def test_authentication_error_is_translated_to_clear_message(self) -> None:
        class AuthenticationFailure(Exception):
            status_code = 401

        message = friendly_api_error(AuthenticationFailure("Authentication Fails"))
        self.assertIn("鉴权失败", message)
        self.assertIn("API Key", message)

    def test_revision_runs_selected_agent_director_and_final_pass(self) -> None:
        client = FakeClient(["第一轮完整修改稿", "导演审核意见", "导演审核后最终剧本"])
        generator = ScriptGenerator(client)  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as temp_dir:
            scripts_dir = Path(temp_dir) / "scripts"
            logs_dir = Path(temp_dir) / "logs"
            versions_file = Path(temp_dir) / "script_versions.json"
            scripts_dir.mkdir()
            logs_dir.mkdir()
            source_path = scripts_dir / "测试短剧_剧本_旧版.txt"
            source_path.write_text("原剧本", encoding="utf-8")
            with (
                patch.object(settings, "SCRIPTS_DIR", scripts_dir),
                patch.object(settings, "LOGS_DIR", logs_dir),
                patch.object(settings, "VERSIONS_FILE", versions_file),
            ):
                script_path, log_path, final_script, review = generator.revise(
                    request=make_request(),
                    script_text="原剧本",
                    feedback="加强结尾反转",
                    agent_key="writer",
                    source_path=source_path,
                )
                versions = file_manager.list_script_versions(script_path)
                source_preserved = source_path.exists()

        self.assertEqual(len(client.calls), 3)
        self.assertEqual(final_script, "导演审核后最终剧本")
        self.assertEqual(review, "导演审核意见")
        self.assertTrue(source_preserved)
        self.assertTrue(script_path.name.endswith(".txt"))
        self.assertIn("_v002_", script_path.name)
        self.assertTrue(log_path.name.endswith(".txt"))
        self.assertEqual([record["version"] for record in versions], [1, 2])
        self.assertEqual(versions[-1]["parent_path"], source_path.name)
        self.assertEqual(versions[-1]["feedback"], "加强结尾反转")

    def test_version_chain_increments_without_overwriting_previous_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            scripts_dir = Path(temp_dir) / "scripts"
            versions_file = Path(temp_dir) / "script_versions.json"
            scripts_dir.mkdir()
            with (
                patch.object(settings, "SCRIPTS_DIR", scripts_dir),
                patch.object(settings, "VERSIONS_FILE", versions_file),
            ):
                first = file_manager.save_initial_script(
                    "版本测试",
                    "第一版",
                    request={"title": "版本测试"},
                )
                second, _ = file_manager.save_revision_script(
                    title="版本测试",
                    content="第二版",
                    source_path=first,
                    feedback="调整结尾",
                    agent_name="编剧团队",
                    director_review="审核通过",
                )
                third, _ = file_manager.save_revision_script(
                    title="版本测试",
                    content="第三版",
                    source_path=second,
                    feedback="加强开场",
                    agent_name="编剧团队",
                    director_review="审核通过",
                )
                versions = file_manager.list_script_versions(third)

                self.assertEqual(first.read_text(encoding="utf-8"), "第一版")
                self.assertEqual(second.read_text(encoding="utf-8"), "第二版")
                self.assertEqual(third.read_text(encoding="utf-8"), "第三版")
                self.assertEqual([record["version"] for record in versions], [1, 2, 3])
                self.assertEqual(versions[-1]["parent_path"], second.name)

    def test_generation_can_be_cancelled_before_first_agent(self) -> None:
        client = FakeClient([])
        generator = ScriptGenerator(client)  # type: ignore[arg-type]
        cancel_event = threading.Event()
        cancel_event.set()

        with tempfile.TemporaryDirectory() as temp_dir:
            logs_dir = Path(temp_dir) / "logs"
            logs_dir.mkdir()
            with patch.object(settings, "LOGS_DIR", logs_dir):
                with self.assertRaises(GenerationCancelled):
                    generator.generate(make_request(), cancel_event=cancel_event)

        self.assertEqual(client.calls, [])

    def test_quality_report_rewards_complete_script(self) -> None:
        complete = """
# 第1集《真相》
## 本集信息
- 开场5秒钩子：女主当众撕毁合同。
- 结尾钩子：合同背面出现真正签名。
## 场景1：内. 办公室 - 日
- 出场人物：林夏、周明
- 场景目标：揭露冲突
- 画面说明：林夏推开门。
【动作】
林夏把合同拍在桌上。
林夏：（克制）这不是我的签名。
周明：（震惊）你有证据吗？
【转场】切到走廊。
## 场景2：内. 走廊 - 日
- 出场人物：林夏、周明
- 场景目标：制造反转
- 画面说明：监控灯闪烁。
【动作】
周明翻到合同背面。
林夏：（坚定）真正的签名在这里。
周明：（低声）原来是他。
【转场】画面切黑。
""" + ("冲突推进，人物动作清晰，对白完整。" * 80)
        incomplete = "# 第1集\n这是一个剧情梗概。"

        complete_report = evaluate_script(complete, make_request())
        incomplete_report = evaluate_script(incomplete, make_request())

        self.assertGreater(complete_report.overall_score, incomplete_report.overall_score)
        self.assertEqual(sum(score for score, _ in complete_report.dimension_scores.values()), complete_report.overall_score)
        self.assertTrue(complete_report.strengths)
        self.assertTrue(complete_report.weaknesses)
        self.assertTrue(complete_report.dimension_analysis)
        self.assertTrue(complete_report.episode_analysis)

        report_text = complete_report.to_text()
        self.assertIn("剧本优点", report_text)
        self.assertIn("不足与潜在风险", report_text)
        self.assertIn("检测依据", report_text)
        self.assertIn("影响说明", report_text)
        self.assertIn("逐集诊断", report_text)


if __name__ == "__main__":
    unittest.main()
