"""Tkinter GUI for multi-agent short-drama generation and revision."""
from __future__ import annotations

import difflib
import os
import queue
import threading
import tkinter as tk
from dataclasses import asdict, replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from app.config import settings
from app.services import file_manager
from app.services.deepseek_client import DeepSeekClient, validate_deepseek_api_key
from app.services.generation_control import GenerationCancelled
from app.services.script_generator import ScriptGenerator, ScriptRequest
from app.services.script_quality import evaluate_script
from app.interfaces.gui.video_generation_panel import VideoGenerationPanel


REVISION_AGENTS = {
    "制片人智能体（定位/商业/成本）": "producer",
    "编剧策划智能体（结构/人物/冲突）": "outline",
    "编剧团队智能体（场景/动作/台词）": "writer",
    "定稿智能体（综合修订/格式统一）": "editor",
}


class ShortDramaSimpleGUI(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("短剧剧本生成系统 - DeepSeek 多智能体版")
        self.geometry("1280x820")
        self.minsize(1080, 700)

        self.message_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.current_task: Optional[str] = None
        self.cancel_event: Optional[threading.Event] = None
        self.current_script_path: Optional[Path] = None
        self.script_paths: list[Path] = []
        self.log_paths: list[Path] = []
        self.last_request: Optional[ScriptRequest] = None
        self.last_model = ""
        self.script_requests: dict[str, ScriptRequest] = {}
        self.version_compare_paths: dict[str, Path] = {}

        self._build_ui()
        self._restore_last_generation()
        self.refresh_all_lists()
        self._set_task_controls(False)
        self.after(100, self._drain_queue)

    # ----------------------------- UI -----------------------------
    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=10)
        root.pack(fill=tk.BOTH, expand=True)
        root.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)

        self.notebook = ttk.Notebook(root)
        self.notebook.grid(row=0, column=0, sticky="nsew")

        self.generate_tab = ttk.Frame(self.notebook, padding=10)
        self.logs_tab = ttk.Frame(self.notebook, padding=10)
        self.results_tab = ttk.Frame(self.notebook, padding=10)
        self.video_tab = ttk.Frame(self.notebook)
        self.delete_tab = ttk.Frame(self.notebook, padding=10)

        self.notebook.add(self.generate_tab, text="1. 生成短剧剧本")
        self.notebook.add(self.results_tab, text="2. 剧本结果 / 修改 / 评价")
        self.notebook.add(self.video_tab, text="3. AI视频生成")
        self.notebook.add(self.logs_tab, text="4. 查看生成日志")
        self.notebook.add(self.delete_tab, text="5. 删除剧本 / 日志")

        self._build_generate_tab()
        self._build_results_tab()
        self.video_panel = VideoGenerationPanel(
            self.video_tab,
            get_llm_config=self._api_config,
            set_global_status=lambda text: self.status_var.set(text),
        )
        self._build_logs_tab()
        self._build_delete_tab()

        bottom = ttk.Frame(root)
        bottom.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        bottom.columnconfigure(0, weight=1)
        self.status_var = tk.StringVar(value="就绪。生成、修改和导演审核均在后台运行。")
        ttk.Label(bottom, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        ttk.Button(bottom, text="刷新全部列表", command=self.refresh_all_lists).grid(row=0, column=1, sticky="e")

    def _build_generate_tab(self) -> None:
        self.generate_tab.columnconfigure(1, weight=1)
        self.generate_tab.rowconfigure(2, weight=1)

        form = ttk.LabelFrame(self.generate_tab, text="生成参数", padding=10)
        form.grid(row=0, column=0, columnspan=2, sticky="ew")
        for index in range(4):
            form.columnconfigure(index, weight=1 if index in (1, 3) else 0)

        self.api_key_var = tk.StringVar(value=os.getenv("DEEPSEEK_API_KEY", settings.DEEPSEEK_API_KEY))
        self.model_var = tk.StringVar(value=os.getenv("DEEPSEEK_MODEL", settings.DEEPSEEK_MODEL))
        self.title_var = tk.StringVar(value="我的短剧项目")
        self.theme_var = tk.StringVar(value="焦虑与自洽")
        self.genre_var = tk.StringVar(value="都市情感")
        self.platform_var = tk.StringVar(value="抖音")
        self.episode_var = tk.IntVar(value=3)
        self.duration_var = tk.IntVar(value=90)
        self.audience_var = tk.StringVar(value="18-35岁年轻人")
        self.commercial_var = tk.StringVar(value="广告植入")
        self.min_words_var = tk.IntVar(value=1200)
        self.scene_count_var = tk.IntVar(value=4)
        self.detail_level_var = tk.StringVar(value="标准")
        self.progress_value = tk.DoubleVar(value=0)
        self.progress_text_var = tk.StringVar(value="进度：等待开始")

        row = 0
        self._add_entry(form, row, "DeepSeek API Key（必填）", self.api_key_var, show="*")
        self._add_entry(form, row, "模型", self.model_var, col=2)
        row += 1
        self._add_entry(form, row, "项目名称", self.title_var)
        self._add_entry(form, row, "主题 / 创意", self.theme_var, col=2)
        row += 1
        self._add_combo(
            form,
            row,
            "剧本类型",
            self.genre_var,
            ["都市情感", "悬疑推理", "喜剧搞笑", "青春校园", "古装穿越", "现实主义", "家庭伦理"],
        )
        self._add_combo(
            form,
            row,
            "目标平台",
            self.platform_var,
            ["抖音", "快手", "微信视频号", "小红书", "B站"],
            col=2,
        )
        row += 1
        self._add_spin(form, row, "集数", self.episode_var, 1, 30)
        self._add_spin(form, row, "每集时长 / 秒", self.duration_var, 30, 300, col=2)
        row += 1
        self._add_entry(form, row, "目标受众", self.audience_var)
        self._add_entry(form, row, "商业需求", self.commercial_var, col=2)
        row += 1
        self._add_spin(form, row, "每集最低字数", self.min_words_var, 500, 5000)
        self._add_spin(form, row, "每集场景数", self.scene_count_var, 2, 8, col=2)
        row += 1
        self._add_combo(form, row, "生成详细程度", self.detail_level_var, ["简略", "标准", "详细", "非常详细"])

        extra_box = ttk.LabelFrame(self.generate_tab, text="补充要求（可选）", padding=10)
        extra_box.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 8))
        extra_box.columnconfigure(0, weight=1)
        self.extra_text = tk.Text(extra_box, height=4, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        self.extra_text.grid(row=0, column=0, sticky="ew")
        self.extra_text.insert(
            "1.0",
            "例如：主角是刚毕业的女生；结尾要反转；场景尽量控制在办公室和出租屋。",
        )

        run_box = ttk.Frame(self.generate_tab)
        run_box.grid(row=2, column=0, sticky="nsw", padx=(0, 10))
        self.generate_button = ttk.Button(run_box, text="开始生成短剧剧本", command=self.start_generate)
        self.generate_button.pack(fill=tk.X, pady=(0, 6))
        self.stop_button = ttk.Button(run_box, text="结束当前生成 / 修改", command=self.stop_current_task)
        self.stop_button.pack(fill=tk.X, pady=6)
        self.regenerate_button = ttk.Button(run_box, text="一键再次生成（沿用上次输入）", command=self.regenerate_last)
        self.regenerate_button.pack(fill=tk.X, pady=6)

        progress_frame = ttk.LabelFrame(run_box, text="多智能体任务进度", padding=8)
        progress_frame.pack(fill=tk.X, pady=(8, 8))
        ttk.Progressbar(progress_frame, variable=self.progress_value, maximum=100, mode="determinate").pack(fill=tk.X)
        ttk.Label(progress_frame, textvariable=self.progress_text_var, wraplength=230, justify=tk.LEFT).pack(
            fill=tk.X, pady=(6, 0)
        )

        ttk.Button(
            run_box,
            text="打开剧本目录",
            command=lambda: file_manager.open_directory(settings.SCRIPTS_DIR),
        ).pack(fill=tk.X, pady=4)
        ttk.Button(
            run_box,
            text="打开日志目录",
            command=lambda: file_manager.open_directory(settings.LOGS_DIR),
        ).pack(fill=tk.X, pady=4)
        ttk.Button(
            run_box,
            text="清空任务输出",
            command=lambda: self.generate_output.delete("1.0", tk.END),
        ).pack(fill=tk.X, pady=4)

        output_box = ttk.LabelFrame(self.generate_tab, text="任务输出 / API 调用进度", padding=8)
        output_box.grid(row=2, column=1, sticky="nsew")
        output_box.rowconfigure(0, weight=1)
        output_box.columnconfigure(0, weight=1)
        self.generate_output = tk.Text(output_box, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        scroll = ttk.Scrollbar(output_box, command=self.generate_output.yview)
        self.generate_output.configure(yscrollcommand=scroll.set)
        self.generate_output.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

    def _build_results_tab(self) -> None:
        self.results_tab.columnconfigure(1, weight=1)
        self.results_tab.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(self.results_tab, text="剧本结果列表", padding=8)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 8))
        self.script_listbox = tk.Listbox(left, width=40, exportselection=False)
        self.script_listbox.pack(fill=tk.BOTH, expand=True)
        self.script_listbox.bind("<<ListboxSelect>>", lambda _event: self.preview_selected_script())
        ttk.Button(left, text="刷新剧本", command=self.refresh_scripts).pack(fill=tk.X, pady=(8, 0))
        ttk.Button(left, text="查看选中剧本", command=self.preview_selected_script).pack(fill=tk.X, pady=4)
        ttk.Button(left, text="详细分析选中剧本", command=self.evaluate_selected_script).pack(fill=tk.X, pady=4)
        ttk.Button(left, text="导出 / 下载选中剧本", command=self.export_selected_script).pack(fill=tk.X, pady=4)
        ttk.Button(left, text="将选中剧本制作成AI视频", command=self.open_selected_script_in_video).pack(
            fill=tk.X, pady=4
        )
        self.results_regenerate_button = ttk.Button(
            left,
            text="一键再次生成（沿用上次输入）",
            command=self.regenerate_last,
        )
        self.results_regenerate_button.pack(fill=tk.X, pady=4)

        right = ttk.Frame(self.results_tab)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=3)
        right.rowconfigure(1, weight=2)

        preview_box = ttk.LabelFrame(right, text="剧本预览", padding=8)
        preview_box.grid(row=0, column=0, sticky="nsew")
        preview_box.rowconfigure(0, weight=1)
        preview_box.columnconfigure(0, weight=1)
        self.script_preview = tk.Text(preview_box, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        preview_scroll = ttk.Scrollbar(preview_box, command=self.script_preview.yview)
        self.script_preview.configure(yscrollcommand=preview_scroll.set)
        self.script_preview.grid(row=0, column=0, sticky="nsew")
        preview_scroll.grid(row=0, column=1, sticky="ns")

        tools = ttk.Notebook(right)
        tools.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        revision_tab = ttk.Frame(tools, padding=8)
        quality_tab = ttk.Frame(tools, padding=8)
        version_tab = ttk.Frame(tools, padding=8)
        tools.add(revision_tab, text="提出修改意见")
        tools.add(quality_tab, text="剧本质量详细分析")
        tools.add(version_tab, text="版本管理 / 对比")
        self._build_revision_panel(revision_tab)
        self._build_quality_panel(quality_tab)
        self._build_version_panel(version_tab)

    def _build_revision_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        parent.rowconfigure(1, weight=1)
        parent.rowconfigure(3, weight=1)

        ttk.Label(parent, text="选择负责修改的智能体").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.revision_agent_var = tk.StringVar(value=list(REVISION_AGENTS)[2])
        ttk.Combobox(
            parent,
            textvariable=self.revision_agent_var,
            values=list(REVISION_AGENTS),
            state="readonly",
        ).grid(row=0, column=1, sticky="ew")

        feedback_box = ttk.LabelFrame(parent, text="修改意见", padding=5)
        feedback_box.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(6, 6))
        feedback_box.columnconfigure(0, weight=1)
        feedback_box.rowconfigure(0, weight=1)
        self.revision_feedback = tk.Text(feedback_box, height=5, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        self.revision_feedback.grid(row=0, column=0, sticky="nsew")

        button_row = ttk.Frame(parent)
        button_row.grid(row=2, column=0, columnspan=2, sticky="ew")
        button_row.columnconfigure(0, weight=1)
        button_row.columnconfigure(1, weight=1)
        self.revise_button = ttk.Button(
            button_row,
            text="交给选中智能体修改并由导演审核",
            command=self.start_revision,
        )
        self.revise_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.revision_stop_button = ttk.Button(button_row, text="结束当前任务", command=self.stop_current_task)
        self.revision_stop_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        review_box = ttk.LabelFrame(parent, text="导演审核结果", padding=5)
        review_box.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        review_box.columnconfigure(0, weight=1)
        review_box.rowconfigure(0, weight=1)
        self.director_review = tk.Text(review_box, height=5, wrap=tk.WORD, font=("Microsoft YaHei UI", 9))
        self.director_review.grid(row=0, column=0, sticky="nsew")

    def _build_quality_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)
        self.quality_summary_var = tk.StringVar(value="选择剧本后将自动生成优点、不足和逐项分析。")
        ttk.Label(parent, textvariable=self.quality_summary_var, font=("Microsoft YaHei UI", 11, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )
        self.quality_output = tk.Text(parent, height=10, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        self.quality_output.grid(row=1, column=0, sticky="nsew")
        quality_scroll = ttk.Scrollbar(parent, command=self.quality_output.yview)
        self.quality_output.configure(yscrollcommand=quality_scroll.set)
        quality_scroll.grid(row=1, column=1, sticky="ns")

    def _build_version_panel(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        parent.rowconfigure(2, weight=1)
        self.current_version_var = tk.StringVar(value="选择剧本后显示版本信息。")
        ttk.Label(
            parent,
            textvariable=self.current_version_var,
            font=("Microsoft YaHei UI", 10, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))

        ttk.Label(parent, text="选择要比较的历史版本").grid(row=1, column=0, sticky="w", padx=(0, 8))
        self.compare_version_var = tk.StringVar()
        self.compare_version_combo = ttk.Combobox(
            parent,
            textvariable=self.compare_version_var,
            values=[],
            state="readonly",
        )
        self.compare_version_combo.grid(row=1, column=1, sticky="ew")

        info_box = ttk.LabelFrame(parent, text="版本链与修改记录", padding=5)
        info_box.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(6, 6))
        info_box.columnconfigure(0, weight=1)
        info_box.rowconfigure(0, weight=1)
        self.version_output = tk.Text(info_box, height=8, wrap=tk.WORD, font=("Microsoft YaHei UI", 9))
        self.version_output.grid(row=0, column=0, sticky="nsew")
        version_scroll = ttk.Scrollbar(info_box, command=self.version_output.yview)
        self.version_output.configure(yscrollcommand=version_scroll.set)
        version_scroll.grid(row=0, column=1, sticky="ns")

        button_row = ttk.Frame(parent)
        button_row.grid(row=3, column=0, columnspan=2, sticky="ew")
        button_row.columnconfigure(0, weight=1)
        button_row.columnconfigure(1, weight=1)
        ttk.Button(button_row, text="与选中版本对比", command=self.compare_selected_version).grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )
        ttk.Button(button_row, text="切换到选中版本", command=self.open_selected_version).grid(
            row=0, column=1, sticky="ew", padx=(4, 0)
        )

    def _build_logs_tab(self) -> None:
        self.logs_tab.columnconfigure(1, weight=1)
        self.logs_tab.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(self.logs_tab, text="生成日志列表", padding=8)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 8))
        self.log_listbox = tk.Listbox(left, width=42, exportselection=False)
        self.log_listbox.pack(fill=tk.BOTH, expand=True)
        self.log_listbox.bind("<<ListboxSelect>>", lambda _event: self.preview_selected_log())
        ttk.Button(left, text="刷新日志", command=self.refresh_logs).pack(fill=tk.X, pady=(8, 0))
        ttk.Button(
            left,
            text="打开日志目录",
            command=lambda: file_manager.open_directory(settings.LOGS_DIR),
        ).pack(fill=tk.X, pady=4)

        right = ttk.LabelFrame(self.logs_tab, text="日志内容", padding=8)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        self.log_preview = tk.Text(right, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        scroll = ttk.Scrollbar(right, command=self.log_preview.yview)
        self.log_preview.configure(yscrollcommand=scroll.set)
        self.log_preview.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

    def _build_delete_tab(self) -> None:
        self.delete_tab.columnconfigure(0, weight=1)
        self.delete_tab.columnconfigure(1, weight=1)
        self.delete_tab.rowconfigure(0, weight=1)

        script_box = ttk.LabelFrame(self.delete_tab, text="删除剧本文件", padding=8)
        script_box.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        script_box.rowconfigure(0, weight=1)
        script_box.columnconfigure(0, weight=1)
        self.delete_script_listbox = tk.Listbox(script_box, exportselection=False)
        self.delete_script_listbox.grid(row=0, column=0, sticky="nsew")
        ttk.Button(script_box, text="刷新剧本列表", command=self.refresh_scripts).grid(
            row=1, column=0, sticky="ew", pady=(8, 0)
        )
        ttk.Button(script_box, text="删除选中剧本", command=self.delete_selected_script).grid(
            row=2, column=0, sticky="ew", pady=4
        )
        ttk.Button(script_box, text="清空全部剧本", command=self.clear_all_scripts).grid(
            row=3, column=0, sticky="ew", pady=4
        )

        log_box = ttk.LabelFrame(self.delete_tab, text="删除日志文件", padding=8)
        log_box.grid(row=0, column=1, sticky="nsew")
        log_box.rowconfigure(0, weight=1)
        log_box.columnconfigure(0, weight=1)
        self.delete_log_listbox = tk.Listbox(log_box, exportselection=False)
        self.delete_log_listbox.grid(row=0, column=0, sticky="nsew")
        ttk.Button(log_box, text="刷新日志列表", command=self.refresh_logs).grid(
            row=1, column=0, sticky="ew", pady=(8, 0)
        )
        ttk.Button(log_box, text="删除选中日志", command=self.delete_selected_log).grid(
            row=2, column=0, sticky="ew", pady=4
        )
        ttk.Button(log_box, text="清空全部日志", command=self.clear_all_logs).grid(
            row=3, column=0, sticky="ew", pady=4
        )

    def _add_entry(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        var: tk.StringVar,
        col: int = 0,
        show: str = "",
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(0, 8), pady=3)
        ttk.Entry(parent, textvariable=var, show=show).grid(row=row, column=col + 1, sticky="ew", pady=3)

    def _add_combo(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        var: tk.StringVar,
        values: list[str],
        col: int = 0,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(0, 8), pady=3)
        ttk.Combobox(parent, textvariable=var, values=values, state="readonly").grid(
            row=row, column=col + 1, sticky="ew", pady=3
        )

    def _add_spin(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        var: tk.IntVar,
        min_value: int,
        max_value: int,
        col: int = 0,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(0, 8), pady=3)
        ttk.Spinbox(parent, textvariable=var, from_=min_value, to=max_value).grid(
            row=row, column=col + 1, sticky="ew", pady=3
        )

    # ------------------------ task lifecycle -----------------------
    def _collect_request(self) -> ScriptRequest:
        return ScriptRequest(
            title=self.title_var.get().strip() or "未命名短剧",
            theme=self.theme_var.get().strip() or "待定主题",
            genre=self.genre_var.get().strip() or "都市情感",
            platform=self.platform_var.get().strip() or "抖音",
            episode_count=max(1, int(self.episode_var.get())),
            duration_per_episode=max(30, int(self.duration_var.get())),
            target_audience=self.audience_var.get().strip() or "18-35岁年轻人",
            commercial_requirements=self.commercial_var.get().strip(),
            extra_requirements=self.extra_text.get("1.0", tk.END).strip(),
            min_words_per_episode=max(500, int(self.min_words_var.get())),
            scene_count_per_episode=max(2, int(self.scene_count_var.get())),
            detail_level=self.detail_level_var.get().strip() or "标准",
        )

    def _api_config(self) -> Optional[tuple[str, str]]:
        api_key = self.api_key_var.get().strip()
        model = self.model_var.get().strip()
        key_error = validate_deepseek_api_key(api_key)
        if key_error:
            messagebox.showerror("API Key 无效", key_error)
            return None
        if not model:
            messagebox.showerror("缺少模型", "请填写模型名称。")
            return None
        os.environ["DEEPSEEK_API_KEY"] = api_key
        os.environ["DEEPSEEK_MODEL"] = model
        return api_key, model

    def start_generate(self) -> None:
        if self.current_task:
            return
        self._launch_generation(self._collect_request())

    def regenerate_last(self) -> None:
        if self.current_task:
            return
        if not self.last_request:
            messagebox.showinfo("暂无上次输入", "请先完成或启动一次剧本生成。")
            return
        self._apply_request_to_form(self.last_request)
        self._launch_generation(replace(self.last_request))

    def _launch_generation(self, request: ScriptRequest) -> None:
        config = self._api_config()
        if not config:
            return
        api_key, model = config
        self.last_request = replace(request)
        self.last_model = model
        file_manager.save_last_generation({"request": asdict(request), "model": model})

        self.current_task = "generate"
        self.cancel_event = threading.Event()
        self._set_task_controls(True)
        self.notebook.select(self.generate_tab)
        self.progress_value.set(0)
        self.progress_text_var.set("进度：0%｜正在启动多智能体生成流程")
        self.status_var.set("多智能体正在生成剧本，可随时点击“结束当前生成 / 修改”。")
        self._append_generate_output(
            "\n"
            + "=" * 70
            + f"\n开始生成：《{request.title}》\n"
            + f"预计调用 {4 + request.episode_count} 次 API；每集不少于 {request.min_words_per_episode} 字。\n"
        )
        thread = threading.Thread(
            target=self._generate_worker,
            args=(request, api_key, model, self.cancel_event),
            daemon=True,
        )
        thread.start()

    def _generate_worker(
        self,
        request: ScriptRequest,
        api_key: str,
        model: str,
        cancel_event: threading.Event,
    ) -> None:
        def progress(percent: int, text: str) -> None:
            self.message_queue.put(("progress", {"percent": percent, "text": text, "task": "generate"}))

        try:
            generator = ScriptGenerator(DeepSeekClient(api_key=api_key, model=model))
            script_path, log_path, script_text = generator.generate(
                request,
                progress=progress,
                cancel_event=cancel_event,
            )
            self.message_queue.put(
                (
                    "generated",
                    {
                        "script_path": script_path,
                        "log_path": log_path,
                        "script_text": script_text,
                        "request": request,
                    },
                )
            )
        except GenerationCancelled:
            self.message_queue.put(("cancelled", {"task": "generate"}))
        except Exception as exc:
            self.message_queue.put(("error", {"task": "generate", "message": str(exc)}))

    def start_revision(self) -> None:
        if self.current_task:
            return
        path = self._selected_script_path(self.script_listbox)
        if not path:
            messagebox.showinfo("请选择剧本", "请先在结果列表中选择要修改的剧本。")
            return
        feedback = self.revision_feedback.get("1.0", tk.END).strip()
        if not feedback:
            messagebox.showinfo("请填写修改意见", "请先说明希望如何修改剧本。")
            return
        config = self._api_config()
        if not config:
            return
        api_key, model = config
        agent_key = REVISION_AGENTS[self.revision_agent_var.get()]
        request = self.script_requests.get(str(path.resolve()))
        if request is None:
            stored_request = file_manager.request_from_version(path)
            if stored_request:
                try:
                    request = ScriptRequest(**stored_request)
                except (TypeError, ValueError):
                    request = None
            if request is None:
                request = replace(self.last_request or self._collect_request(), title=path.stem)
        file_manager.ensure_version_record(path, title=request.title, request=asdict(request))
        script_text = path.read_text(encoding="utf-8", errors="replace")

        self.current_task = "revision"
        self.cancel_event = threading.Event()
        self._set_task_controls(True)
        self.progress_value.set(0)
        self.progress_text_var.set("进度：0%｜正在启动定向修改流程")
        self.status_var.set("选中智能体正在修改，完成后将自动交给导演审核并再次定稿。")
        self.director_review.delete("1.0", tk.END)
        self._append_generate_output(
            "\n"
            + "=" * 70
            + f"\n开始修改：{path.name}\n"
            + f"指定智能体：{self.revision_agent_var.get()}\n"
            + "流程：指定智能体修改 → 导演审核 → 指定智能体按审核定稿\n"
        )
        thread = threading.Thread(
            target=self._revision_worker,
            args=(request, path, script_text, feedback, agent_key, api_key, model, self.cancel_event),
            daemon=True,
        )
        thread.start()

    def _revision_worker(
        self,
        request: ScriptRequest,
        source_path: Path,
        script_text: str,
        feedback: str,
        agent_key: str,
        api_key: str,
        model: str,
        cancel_event: threading.Event,
    ) -> None:
        def progress(percent: int, text: str) -> None:
            self.message_queue.put(("progress", {"percent": percent, "text": text, "task": "revision"}))

        try:
            generator = ScriptGenerator(DeepSeekClient(api_key=api_key, model=model))
            script_path, log_path, final_script, director_review = generator.revise(
                request=request,
                script_text=script_text,
                feedback=feedback,
                agent_key=agent_key,
                source_path=source_path,
                progress=progress,
                cancel_event=cancel_event,
            )
            self.message_queue.put(
                (
                    "revised",
                    {
                        "script_path": script_path,
                        "log_path": log_path,
                        "script_text": final_script,
                        "director_review": director_review,
                        "request": request,
                        "source_path": source_path,
                    },
                )
            )
        except GenerationCancelled:
            self.message_queue.put(("cancelled", {"task": "revision"}))
        except Exception as exc:
            self.message_queue.put(("error", {"task": "revision", "message": str(exc)}))

    def stop_current_task(self) -> None:
        if not self.current_task or not self.cancel_event:
            return
        self.cancel_event.set()
        self.stop_button.configure(state=tk.DISABLED)
        self.revision_stop_button.configure(state=tk.DISABLED)
        self.progress_text_var.set("正在结束当前任务，请稍候……")
        self.status_var.set("已发送结束请求，当前模型响应会尽快停止。")
        self._append_generate_output("\n已请求结束当前任务，正在关闭模型响应……\n")

    def _set_task_controls(self, running: bool) -> None:
        normal_or_disabled = tk.DISABLED if running else tk.NORMAL
        self.generate_button.configure(state=normal_or_disabled)
        self.revise_button.configure(state=normal_or_disabled)
        repeat_state = tk.DISABLED if running or not self.last_request else tk.NORMAL
        self.regenerate_button.configure(state=repeat_state)
        self.results_regenerate_button.configure(state=repeat_state)
        stop_state = tk.NORMAL if running else tk.DISABLED
        self.stop_button.configure(state=stop_state)
        self.revision_stop_button.configure(state=stop_state)

    def _finish_task(self) -> None:
        self.current_task = None
        self.cancel_event = None
        self._set_task_controls(False)

    def _drain_queue(self) -> None:
        try:
            while True:
                msg_type, payload = self.message_queue.get_nowait()
                if msg_type == "progress" and isinstance(payload, dict):
                    percent = int(payload.get("percent", 0))
                    text = str(payload.get("text", ""))
                    self.progress_value.set(percent)
                    self.progress_text_var.set(f"进度：{percent}%｜{text}")
                    self.status_var.set(text)
                    self._append_generate_output(f"【{percent:>3}%】{text}\n")
                elif msg_type in ("generated", "revised") and isinstance(payload, dict):
                    path = Path(payload["script_path"])
                    request = payload["request"]
                    self.current_script_path = path
                    self.script_requests[str(path.resolve())] = request
                    self._finish_task()
                    self.progress_value.set(100)
                    action = "生成" if msg_type == "generated" else "修改并审核"
                    self.progress_text_var.set(f"进度：100%｜{action}完成")
                    self.status_var.set(f"{action}完成：{path.name}")
                    self._append_generate_output(
                        f"\n完成。\n剧本：{path}\n日志：{payload['log_path']}\n"
                    )
                    if msg_type == "revised":
                        self.director_review.delete("1.0", tk.END)
                        self.director_review.insert(tk.END, payload["director_review"])
                    self.refresh_all_lists()
                    self._select_script_path(path)
                    self.notebook.select(self.results_tab)
                elif msg_type == "cancelled":
                    task_name = "生成" if self.current_task == "generate" else "修改"
                    self._finish_task()
                    self.progress_value.set(0)
                    self.progress_text_var.set(f"进度：{task_name}已结束")
                    self.status_var.set(f"{task_name}已由用户结束，已完成的过程记录保存在日志中。")
                    self._append_generate_output(f"\n{task_name}已结束，不再继续调用后续智能体。\n")
                    self.refresh_logs()
                elif msg_type == "error" and isinstance(payload, dict):
                    error_text = str(payload.get("message", "未知错误"))
                    task_name = "生成" if payload.get("task") == "generate" else "修改"
                    self._finish_task()
                    self.progress_value.set(0)
                    self.progress_text_var.set(f"进度：{task_name}失败")
                    self.status_var.set(f"{task_name}失败，请查看错误信息和日志。")
                    self._append_generate_output(f"\n{task_name}失败：{error_text}\n")
                    self.refresh_all_lists()
                    messagebox.showerror(f"{task_name}失败", error_text)
        except queue.Empty:
            pass
        self.after(100, self._drain_queue)

    def _append_generate_output(self, text: str) -> None:
        self.generate_output.insert(tk.END, text)
        self.generate_output.see(tk.END)

    # ------------------------ last input state ---------------------
    def _restore_last_generation(self) -> None:
        payload = file_manager.load_last_generation()
        if not payload:
            return
        try:
            request = ScriptRequest(**payload["request"])
        except (KeyError, TypeError, ValueError):
            return
        self.last_request = request
        self.last_model = str(payload.get("model", ""))
        self._apply_request_to_form(request)
        if self.last_model:
            self.model_var.set(self.last_model)

    def _apply_request_to_form(self, request: ScriptRequest) -> None:
        self.title_var.set(request.title)
        self.theme_var.set(request.theme)
        self.genre_var.set(request.genre)
        self.platform_var.set(request.platform)
        self.episode_var.set(request.episode_count)
        self.duration_var.set(request.duration_per_episode)
        self.audience_var.set(request.target_audience)
        self.commercial_var.set(request.commercial_requirements)
        self.min_words_var.set(request.min_words_per_episode)
        self.scene_count_var.set(request.scene_count_per_episode)
        self.detail_level_var.set(request.detail_level)
        self.extra_text.delete("1.0", tk.END)
        self.extra_text.insert("1.0", request.extra_requirements)

    # ----------------------------- lists ---------------------------
    def refresh_all_lists(self) -> None:
        self.refresh_scripts()
        self.refresh_logs()
        if hasattr(self, "video_panel"):
            self.video_panel.refresh_all()

    def refresh_scripts(self) -> None:
        self.script_paths = file_manager.list_scripts()
        for listbox in (self.script_listbox, self.delete_script_listbox):
            listbox.delete(0, tk.END)
            for path in self.script_paths:
                listbox.insert(tk.END, file_manager.version_display_name(path))

    def refresh_logs(self) -> None:
        self.log_paths = file_manager.list_logs()
        for listbox in (self.log_listbox, self.delete_log_listbox):
            listbox.delete(0, tk.END)
            for path in self.log_paths:
                listbox.insert(tk.END, path.name)

    def _selected_script_path(self, listbox: tk.Listbox) -> Optional[Path]:
        selection = listbox.curselection()
        if not selection:
            return None
        index = selection[0]
        return self.script_paths[index] if index < len(self.script_paths) else None

    def _selected_log_path(self, listbox: tk.Listbox) -> Optional[Path]:
        selection = listbox.curselection()
        if not selection:
            return None
        index = selection[0]
        return self.log_paths[index] if index < len(self.log_paths) else None

    def _select_script_path(self, path: Path) -> None:
        target = str(path.resolve())
        for index, candidate in enumerate(self.script_paths):
            if str(candidate.resolve()) == target:
                self.script_listbox.selection_clear(0, tk.END)
                self.script_listbox.selection_set(index)
                self.script_listbox.see(index)
                self.preview_selected_script()
                break

    # ----------------------------- logs ----------------------------
    def preview_selected_log(self) -> None:
        path = self._selected_log_path(self.log_listbox)
        if not path:
            return
        content = path.read_text(encoding="utf-8", errors="replace")
        self.log_preview.delete("1.0", tk.END)
        self.log_preview.insert(tk.END, content)
        self.status_var.set(f"正在查看日志：{path.name}")

    # ---------------------------- scripts --------------------------
    def preview_selected_script(self) -> None:
        path = self._selected_script_path(self.script_listbox)
        if not path:
            return
        content = path.read_text(encoding="utf-8", errors="replace")
        self.current_script_path = path
        if str(path.resolve()) not in self.script_requests:
            stored_request = file_manager.request_from_version(path)
            if stored_request:
                try:
                    self.script_requests[str(path.resolve())] = ScriptRequest(**stored_request)
                except (TypeError, ValueError):
                    pass
        self.script_preview.delete("1.0", tk.END)
        self.script_preview.insert(tk.END, content)
        self.status_var.set(f"正在查看剧本：{path.name}")
        self._refresh_version_panel(path)
        self.evaluate_selected_script(show_message=False)

    def _refresh_version_panel(self, path: Path) -> None:
        request = self.script_requests.get(str(path.resolve()))
        record = file_manager.ensure_version_record(
            path,
            title=request.title if request else "",
            request=asdict(request) if request else None,
        )
        versions = file_manager.list_script_versions(path)
        current_version = int(record.get("version", 1))
        self.current_version_var.set(
            f"当前：v{current_version:03d}｜{record.get('title', path.stem)}｜文件始终独立保存"
        )

        self.version_compare_paths.clear()
        compare_values: list[str] = []
        default_value = ""
        parent_path = str(record.get("parent_path") or "")
        for version in versions:
            version_path = settings.SCRIPTS_DIR / str(version.get("path", ""))
            if version_path.resolve() == path.resolve():
                continue
            label = self._version_label(version)
            compare_values.append(label)
            self.version_compare_paths[label] = version_path
            if version_path.name == parent_path:
                default_value = label
        if not default_value and compare_values:
            earlier: list[str] = []
            for label in compare_values:
                comparison_record = file_manager.get_version_record(self.version_compare_paths[label])
                if comparison_record and int(comparison_record.get("version", 0)) < current_version:
                    earlier.append(label)
            default_value = earlier[-1] if earlier else compare_values[0]
        self.compare_version_combo.configure(values=compare_values)
        self.compare_version_var.set(default_value)

        lines = [
            f"当前版本：v{current_version:03d}",
            f"创建时间：{str(record.get('created_at', '')).replace('T', ' ')}",
            f"版本类型：{'初始生成' if record.get('source') in ('generation', 'legacy') else '用户修改'}",
        ]
        if record.get("parent_path"):
            lines.append(
                f"基于版本：v{int(record.get('parent_version', 1)):03d}（{record.get('parent_path')}）"
            )
        if record.get("agent_name"):
            lines.append(f"修改智能体：{record.get('agent_name')}")
        if record.get("feedback"):
            lines.extend(["", "本版修改意见：", str(record.get("feedback"))])
        if record.get("director_review"):
            lines.extend(["", "导演审核摘要：", self._short_text(str(record.get("director_review")), 600)])
        lines.extend(["", "版本历史："])
        for version in versions:
            marker = " ← 当前" if version.get("path") == path.name else ""
            source = "初始版" if version.get("source") in ("generation", "legacy") else "修改版"
            lines.append(
                f"- v{int(version.get('version', 1)):03d} {source}｜"
                f"{str(version.get('created_at', '')).replace('T', ' ')}｜{version.get('path')}{marker}"
            )
        self.version_output.delete("1.0", tk.END)
        self.version_output.insert(tk.END, "\n".join(lines))
        self.version_output.see("1.0")

    def compare_selected_version(self) -> None:
        current = self._selected_script_path(self.script_listbox)
        comparison = self.version_compare_paths.get(self.compare_version_var.get())
        if not current:
            messagebox.showinfo("请选择剧本", "请先选择当前剧本版本。")
            return
        if not comparison or not comparison.exists():
            messagebox.showinfo("暂无可比较版本", "当前版本链中还没有其他可比较版本。")
            return
        self._show_version_comparison(comparison, current)

    def open_selected_version(self) -> None:
        comparison = self.version_compare_paths.get(self.compare_version_var.get())
        if not comparison:
            messagebox.showinfo("暂无历史版本", "请选择一个历史版本。")
            return
        self._select_script_path(comparison)

    def _show_version_comparison(self, older_path: Path, newer_path: Path) -> None:
        older_text = older_path.read_text(encoding="utf-8", errors="replace")
        newer_text = newer_path.read_text(encoding="utf-8", errors="replace")
        older_lines = older_text.splitlines(keepends=True)
        newer_lines = newer_text.splitlines(keepends=True)
        matcher = difflib.SequenceMatcher(None, older_lines, newer_lines)
        added = removed = changed = 0

        window = tk.Toplevel(self)
        window.title("剧本版本对比")
        window.geometry("1280x760")
        window.minsize(900, 560)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)

        summary_var = tk.StringVar()
        ttk.Label(window, textvariable=summary_var, font=("Microsoft YaHei UI", 10, "bold")).grid(
            row=0, column=0, sticky="ew", padx=10, pady=8
        )
        panes = ttk.Panedwindow(window, orient=tk.HORIZONTAL)
        panes.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))

        left_box = ttk.LabelFrame(panes, text=f"对比版本：{file_manager.version_display_name(older_path)}", padding=6)
        right_box = ttk.LabelFrame(panes, text=f"当前版本：{file_manager.version_display_name(newer_path)}", padding=6)
        panes.add(left_box, weight=1)
        panes.add(right_box, weight=1)
        left_text = self._comparison_text_widget(left_box)
        right_text = self._comparison_text_widget(right_box)

        for tag, left_start, left_end, right_start, right_end in matcher.get_opcodes():
            if tag == "equal":
                self._insert_comparison_lines(left_text, older_lines[left_start:left_end], "")
                self._insert_comparison_lines(right_text, newer_lines[right_start:right_end], "")
            elif tag == "delete":
                removed += left_end - left_start
                self._insert_comparison_lines(left_text, older_lines[left_start:left_end], "removed")
            elif tag == "insert":
                added += right_end - right_start
                self._insert_comparison_lines(right_text, newer_lines[right_start:right_end], "added")
            else:
                changed += max(left_end - left_start, right_end - right_start)
                self._insert_comparison_lines(left_text, older_lines[left_start:left_end], "changed")
                self._insert_comparison_lines(right_text, newer_lines[right_start:right_end], "changed")

        for widget in (left_text, right_text):
            widget.configure(state=tk.DISABLED)
        summary_var.set(
            f"绿色为新增，红色为删除，黄色为改写｜新增 {added} 行，删除 {removed} 行，改写约 {changed} 行"
        )

    def _comparison_text_widget(self, parent: ttk.LabelFrame) -> tk.Text:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        widget = tk.Text(parent, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        scrollbar = ttk.Scrollbar(parent, command=widget.yview)
        widget.configure(yscrollcommand=scrollbar.set)
        widget.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        widget.tag_configure("added", background="#d9f7d9")
        widget.tag_configure("removed", background="#ffd9d9")
        widget.tag_configure("changed", background="#fff1b8")
        return widget

    def _insert_comparison_lines(self, widget: tk.Text, lines: list[str], tag: str) -> None:
        content = "".join(lines)
        if content and not content.endswith("\n"):
            content += "\n"
        if tag:
            widget.insert(tk.END, content, tag)
        else:
            widget.insert(tk.END, content)

    def _version_label(self, record: dict[str, object]) -> str:
        source = "初始版" if record.get("source") in ("generation", "legacy") else "修改版"
        created_at = str(record.get("created_at", "")).replace("T", " ")
        return f"v{int(record.get('version', 1)):03d} · {source} · {created_at}"

    def _short_text(self, text: str, limit: int) -> str:
        compact = " ".join(text.split())
        return compact if len(compact) <= limit else compact[:limit] + "……"

    def evaluate_selected_script(self, show_message: bool = True) -> None:
        path = self._selected_script_path(self.script_listbox)
        if not path:
            if show_message:
                messagebox.showinfo("请选择剧本", "请先选择一个剧本文件。")
            return
        content = path.read_text(encoding="utf-8", errors="replace")
        request = self.script_requests.get(str(path.resolve()))
        report = evaluate_script(content, request)
        self.quality_summary_var.set(
            f"详细分析已生成｜参考分：{report.overall_score}/100（{report.grade}）"
        )
        self.quality_output.delete("1.0", tk.END)
        self.quality_output.insert(tk.END, report.to_text())
        self.quality_output.see("1.0")
        self.status_var.set(f"质量详细分析完成：{path.name}。")

    def export_selected_script(self) -> None:
        path = self._selected_script_path(self.script_listbox)
        if not path:
            messagebox.showinfo("提示", "请先选择一个剧本文件。")
            return
        target_dir = filedialog.askdirectory(title="选择下载 / 导出位置")
        if not target_dir:
            return
        target = file_manager.export_file(path, Path(target_dir))
        messagebox.showinfo("导出成功", f"剧本已导出到：\n{target}")
        self.status_var.set(f"已导出剧本：{target}")

    def open_selected_script_in_video(self) -> None:
        path = self._selected_script_path(self.script_listbox)
        if not path:
            messagebox.showinfo("请选择剧本", "请先选择要制作成AI视频的剧本。")
            return
        self.video_panel.select_source_path(path)
        self.notebook.select(self.video_tab)
        self.status_var.set(f"已将剧本送入AI视频工作流：{path.name}")

    # ----------------------------- delete --------------------------
    def delete_selected_script(self) -> None:
        path = self._selected_script_path(self.delete_script_listbox)
        if not path:
            messagebox.showinfo("提示", "请先选择要删除的剧本。")
            return
        if messagebox.askyesno("确认删除", f"确定删除剧本文件吗？\n{path.name}"):
            file_manager.delete_file(path)
            self.script_requests.pop(str(path.resolve()), None)
            self.refresh_scripts()
            self.status_var.set(f"已删除剧本：{path.name}")

    def delete_selected_log(self) -> None:
        path = self._selected_log_path(self.delete_log_listbox)
        if not path:
            messagebox.showinfo("提示", "请先选择要删除的日志。")
            return
        if messagebox.askyesno("确认删除", f"确定删除日志文件吗？\n{path.name}"):
            file_manager.delete_file(path)
            self.refresh_logs()
            self.status_var.set(f"已删除日志：{path.name}")

    def clear_all_scripts(self) -> None:
        if messagebox.askyesno("确认清空", "确定清空全部剧本文件吗？此操作不可恢复。"):
            count = file_manager.clear_directory(settings.SCRIPTS_DIR, settings.SCRIPT_SUFFIXES)
            self.script_requests.clear()
            self.refresh_scripts()
            self.script_preview.delete("1.0", tk.END)
            self.quality_output.delete("1.0", tk.END)
            self.status_var.set(f"已清空 {count} 个剧本文件。")

    def clear_all_logs(self) -> None:
        if messagebox.askyesno("确认清空", "确定清空全部日志文件吗？此操作不可恢复。"):
            count = file_manager.clear_directory(settings.LOGS_DIR, settings.LOG_SUFFIXES)
            self.refresh_logs()
            self.log_preview.delete("1.0", tk.END)
            self.status_var.set(f"已清空 {count} 个日志文件。")


if __name__ == "__main__":
    app = ShortDramaSimpleGUI()
    app.mainloop()
