"""AI-adapted script and video clip production interface."""
from __future__ import annotations

import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from app.config import settings
from app.services import file_manager, video_project_manager
from app.services.ai_video_script import AIVideoProject, AIVideoScriptGenerator, VideoShot
from app.services.deepseek_client import DeepSeekClient
from app.services.generation_control import GenerationCancelled
from app.services.video_api_client import VideoAPIClient, VideoAPIConfig
from app.services.video_assembler import assemble_video


JIMENG_PROVIDER_LABEL = "即梦AI（火山引擎AK/SK）"
GENERIC_PROVIDER_LABEL = "通用REST API"


class VideoGenerationPanel(ttk.Frame):
    def __init__(
        self,
        parent: ttk.Frame,
        *,
        get_llm_config: Callable[[], Optional[tuple[str, str]]],
        set_global_status: Callable[[str], None],
    ) -> None:
        super().__init__(parent)
        self.grid(row=0, column=0, sticky="nsew")
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)

        self.get_llm_config = get_llm_config
        self.set_global_status = set_global_status
        self.message_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.cancel_event: Optional[threading.Event] = None
        self.busy_task = ""

        self.source_paths: dict[str, Path] = {}
        self.project_paths: dict[str, Path] = {}
        self.current_project_path: Optional[Path] = None
        self.current_project: Optional[AIVideoProject] = None
        self.shot_tree_ids: dict[str, str] = {}
        self.variant_ids: list[str] = []

        self._build_ui()
        self.refresh_all()
        self.after(100, self._drain_queue)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        notebook = ttk.Notebook(self)
        notebook.grid(row=0, column=0, sticky="nsew")

        self.adapt_tab = ttk.Frame(notebook, padding=10)
        self.clips_tab = ttk.Frame(notebook, padding=10)
        notebook.add(self.adapt_tab, text="1. 生成AI适配版剧本")
        notebook.add(self.clips_tab, text="2. 生成视频片段与合并")
        self._build_adapt_tab()
        self._build_clips_tab()

    def _build_adapt_tab(self) -> None:
        self.adapt_tab.columnconfigure(0, weight=1)
        self.adapt_tab.rowconfigure(2, weight=1)

        source_box = ttk.LabelFrame(self.adapt_tab, text="选择原始剧本并进行多智能体拆解", padding=8)
        source_box.grid(row=0, column=0, sticky="ew")
        source_box.columnconfigure(1, weight=1)
        source_box.columnconfigure(5, weight=1)

        ttk.Label(source_box, text="原始剧本").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.source_var = tk.StringVar()
        self.source_combo = ttk.Combobox(source_box, textvariable=self.source_var, state="readonly")
        self.source_combo.grid(row=0, column=1, sticky="ew")
        ttk.Button(source_box, text="刷新", command=self.refresh_sources).grid(row=0, column=2, padx=6)

        ttk.Label(source_box, text="画幅").grid(row=0, column=3, sticky="w", padx=(8, 6))
        self.aspect_ratio_var = tk.StringVar(value="9:16")
        ttk.Combobox(
            source_box,
            textvariable=self.aspect_ratio_var,
            values=["9:16", "16:9", "1:1"],
            state="readonly",
            width=8,
        ).grid(row=0, column=4, sticky="w")

        ttk.Label(source_box, text="视觉风格").grid(row=0, column=5, sticky="e", padx=(8, 6))
        self.visual_style_var = tk.StringVar(value="写实电影感，真实人物表演，统一服装与光线")
        ttk.Entry(source_box, textvariable=self.visual_style_var).grid(row=0, column=6, sticky="ew")

        ttk.Label(source_box, text="每段目标时长").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.clip_seconds_var = tk.IntVar(value=5)
        ttk.Spinbox(source_box, textvariable=self.clip_seconds_var, from_=1, to=15, width=8).grid(
            row=1, column=1, sticky="w", pady=(8, 0)
        )
        self.adapt_button = ttk.Button(
            source_box,
            text="生成AI适配版剧本（摄影指导 → 分镜 → 导演审核 → 定稿）",
            command=self.start_adaptation,
        )
        self.adapt_button.grid(row=1, column=3, columnspan=3, sticky="ew", padx=8, pady=(8, 0))
        self.adapt_stop_button = ttk.Button(source_box, text="结束任务", command=self.stop_task, state=tk.DISABLED)
        self.adapt_stop_button.grid(row=1, column=6, sticky="ew", pady=(8, 0))

        project_box = ttk.LabelFrame(self.adapt_tab, text="AI适配版剧本", padding=8)
        project_box.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        project_box.columnconfigure(1, weight=1)
        ttk.Label(project_box, text="已生成项目").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.adapt_project_var = tk.StringVar()
        self.adapt_project_combo = ttk.Combobox(
            project_box,
            textvariable=self.adapt_project_var,
            state="readonly",
        )
        self.adapt_project_combo.grid(row=0, column=1, sticky="ew")
        self.adapt_project_combo.bind("<<ComboboxSelected>>", lambda _event: self.load_adapt_preview())
        ttk.Button(project_box, text="刷新", command=self.refresh_projects).grid(row=0, column=2, padx=6)
        ttk.Button(project_box, text="加载到视频生成页", command=self.load_project_from_adapt).grid(
            row=0, column=3, padx=(0, 6)
        )
        ttk.Button(
            project_box,
            text="打开AI剧本目录",
            command=lambda: file_manager.open_directory(settings.AI_SCRIPTS_DIR),
        ).grid(row=0, column=4)

        preview_box = ttk.LabelFrame(self.adapt_tab, text="AI适配版剧本预览", padding=8)
        preview_box.grid(row=2, column=0, sticky="nsew")
        preview_box.columnconfigure(0, weight=1)
        preview_box.rowconfigure(0, weight=1)
        self.adapt_preview = tk.Text(preview_box, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        preview_scroll = ttk.Scrollbar(preview_box, command=self.adapt_preview.yview)
        self.adapt_preview.configure(yscrollcommand=preview_scroll.set)
        self.adapt_preview.grid(row=0, column=0, sticky="nsew")
        preview_scroll.grid(row=0, column=1, sticky="ns")

        self.adapt_status_var = tk.StringVar(value="选择原始剧本后生成AI分镜。")
        ttk.Label(self.adapt_tab, textvariable=self.adapt_status_var).grid(row=3, column=0, sticky="w", pady=(6, 0))

    def _build_clips_tab(self) -> None:
        self.clips_tab.columnconfigure(0, weight=1)
        self.clips_tab.rowconfigure(2, weight=2)
        self.clips_tab.rowconfigure(3, weight=2)

        project_box = ttk.LabelFrame(self.clips_tab, text="视频项目", padding=8)
        project_box.grid(row=0, column=0, sticky="ew")
        project_box.columnconfigure(1, weight=1)
        ttk.Label(project_box, text="AI适配版剧本").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.video_project_var = tk.StringVar()
        self.video_project_combo = ttk.Combobox(
            project_box,
            textvariable=self.video_project_var,
            state="readonly",
        )
        self.video_project_combo.grid(row=0, column=1, sticky="ew")
        self.video_project_combo.bind("<<ComboboxSelected>>", lambda _event: self.load_video_project())
        ttk.Button(project_box, text="加载", command=self.load_video_project).grid(row=0, column=2, padx=6)
        ttk.Button(project_box, text="API高级设置", command=self.open_api_settings).grid(row=0, column=3, padx=6)
        ttk.Button(
            project_box,
            text="打开片段目录",
            command=lambda: file_manager.open_directory(settings.VIDEO_PROJECTS_DIR),
        ).grid(row=0, column=4)

        api_box = ttk.LabelFrame(self.clips_tab, text="视频生成API", padding=8)
        api_box.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        for column in (1, 3, 5):
            api_box.columnconfigure(column, weight=1)
        provider_value = (
            JIMENG_PROVIDER_LABEL
            if settings.VIDEO_API_PROVIDER == "jimeng"
            else GENERIC_PROVIDER_LABEL
        )
        self.video_provider_var = tk.StringVar(value=provider_value)
        self.video_api_key_var = tk.StringVar(
            value=os.getenv(
                "JIMENG_ACCESS_KEY_ID",
                settings.JIMENG_ACCESS_KEY_ID,
            )
            if provider_value == JIMENG_PROVIDER_LABEL
            else os.getenv("VIDEO_API_KEY", settings.VIDEO_API_KEY)
        )
        self.video_secret_key_var = tk.StringVar(
            value=os.getenv("JIMENG_SECRET_ACCESS_KEY", settings.JIMENG_SECRET_ACCESS_KEY)
        )
        self.video_api_url_var = tk.StringVar(value=os.getenv("VIDEO_API_URL", settings.VIDEO_API_URL))
        self.video_api_model_var = tk.StringVar(value=os.getenv("VIDEO_API_MODEL", settings.VIDEO_API_MODEL))
        self.video_status_url_var = tk.StringVar(
            value=os.getenv("VIDEO_API_STATUS_URL", settings.VIDEO_API_STATUS_URL)
        )
        self.video_request_template_var = tk.StringVar(value=settings.VIDEO_API_REQUEST_TEMPLATE)
        self.video_extra_headers_var = tk.StringVar(value="{}")
        self.video_auth_header_var = tk.StringVar(value="Authorization")
        self.video_auth_prefix_var = tk.StringVar(value="Bearer ")
        self.video_task_paths_var = tk.StringVar(value="id,task_id,request_id,data.id")
        self.video_status_paths_var = tk.StringVar(value="status,state,data.status")
        self.video_result_paths_var = tk.StringVar(
            value="url,video_url,output.url,data.url,data.0.url,output.0.url"
        )
        self.video_base64_paths_var = tk.StringVar(value="b64_json,data.0.b64_json")

        ttk.Label(api_box, text="接口类型").grid(row=0, column=0, sticky="w")
        provider_combo = ttk.Combobox(
            api_box,
            textvariable=self.video_provider_var,
            values=[JIMENG_PROVIDER_LABEL, GENERIC_PROVIDER_LABEL],
            state="readonly",
        )
        provider_combo.grid(row=0, column=1, sticky="ew", padx=(6, 12))
        provider_combo.bind("<<ComboboxSelected>>", self._apply_video_provider_defaults)
        self.video_key_label_var = tk.StringVar(value="AccessKeyId")
        ttk.Label(api_box, textvariable=self.video_key_label_var).grid(row=0, column=2, sticky="w")
        ttk.Entry(api_box, textvariable=self.video_api_key_var, show="*").grid(
            row=0, column=3, sticky="ew", padx=(6, 12)
        )
        self.video_secret_label = ttk.Label(api_box, text="SecretAccessKey")
        self.video_secret_label.grid(row=0, column=4, sticky="w")
        self.video_secret_entry = ttk.Entry(
            api_box,
            textvariable=self.video_secret_key_var,
            show="*",
        )
        self.video_secret_entry.grid(row=0, column=5, sticky="ew", padx=(6, 0))

        ttk.Label(api_box, text="创建地址").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(api_box, textvariable=self.video_api_url_var).grid(
            row=1, column=1, columnspan=2, sticky="ew", padx=(6, 12), pady=(6, 0)
        )
        ttk.Label(api_box, text="模型 req_key").grid(row=1, column=3, sticky="w", pady=(6, 0))
        ttk.Entry(api_box, textvariable=self.video_api_model_var).grid(
            row=1,
            column=4,
            columnspan=2,
            sticky="ew",
            padx=(6, 0),
            pady=(6, 0),
        )
        ttk.Label(api_box, text="状态查询地址模板").grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(api_box, textvariable=self.video_status_url_var).grid(
            row=2, column=1, columnspan=5, sticky="ew", padx=(6, 0), pady=(6, 0)
        )
        self.video_provider_hint_var = tk.StringVar()
        ttk.Label(
            api_box,
            textvariable=self.video_provider_hint_var,
            foreground="#8a4b08",
        ).grid(row=3, column=0, columnspan=6, sticky="w", pady=(6, 0))
        self._apply_video_provider_defaults()

        tree_box = ttk.LabelFrame(self.clips_tab, text="镜头顺序与视频片段状态", padding=6)
        tree_box.grid(row=2, column=0, sticky="nsew")
        tree_box.columnconfigure(0, weight=1)
        tree_box.rowconfigure(0, weight=1)
        columns = ("order", "episode", "scene", "title", "duration", "status", "prompt")
        self.shot_tree = ttk.Treeview(tree_box, columns=columns, show="headings", selectmode="browse")
        headings = {
            "order": "顺序",
            "episode": "集",
            "scene": "场景",
            "title": "镜头",
            "duration": "时长",
            "status": "选定片段",
            "prompt": "提示词摘要",
        }
        widths = {"order": 50, "episode": 45, "scene": 140, "title": 150, "duration": 55, "status": 90, "prompt": 420}
        for column in columns:
            self.shot_tree.heading(column, text=headings[column])
            self.shot_tree.column(column, width=widths[column], stretch=column in ("scene", "title", "prompt"))
        shot_scroll = ttk.Scrollbar(tree_box, command=self.shot_tree.yview)
        self.shot_tree.configure(yscrollcommand=shot_scroll.set)
        self.shot_tree.grid(row=0, column=0, sticky="nsew")
        shot_scroll.grid(row=0, column=1, sticky="ns")
        self.shot_tree.bind("<<TreeviewSelect>>", lambda _event: self.show_selected_shot())

        details = ttk.Panedwindow(self.clips_tab, orient=tk.HORIZONTAL)
        details.grid(row=3, column=0, sticky="nsew", pady=(8, 8))
        prompt_box = ttk.LabelFrame(details, text="当前镜头提示词（可直接修改）", padding=6)
        variants_box = ttk.LabelFrame(details, text="视频片段版本（选择是否替换）", padding=6)
        details.add(prompt_box, weight=3)
        details.add(variants_box, weight=2)
        self._build_prompt_editor(prompt_box)
        self._build_variant_panel(variants_box)

        actions = ttk.Frame(self.clips_tab)
        actions.grid(row=4, column=0, sticky="ew")
        for index in range(9):
            actions.columnconfigure(index, weight=1)
        ttk.Button(actions, text="保存提示词", command=self.save_current_prompt).grid(row=0, column=0, sticky="ew", padx=2)
        self.generate_clip_button = ttk.Button(actions, text="生成/再次生成当前片段", command=self.start_generate_current)
        self.generate_clip_button.grid(row=0, column=1, sticky="ew", padx=2)
        self.generate_missing_button = ttk.Button(actions, text="生成全部缺失片段", command=self.start_generate_missing)
        self.generate_missing_button.grid(row=0, column=2, sticky="ew", padx=2)
        ttk.Button(actions, text="设为采用片段", command=self.select_current_variant).grid(
            row=0, column=3, sticky="ew", padx=2
        )
        ttk.Button(actions, text="上移镜头", command=lambda: self.move_current_shot(-1)).grid(
            row=0, column=4, sticky="ew", padx=2
        )
        ttk.Button(actions, text="下移镜头", command=lambda: self.move_current_shot(1)).grid(
            row=0, column=5, sticky="ew", padx=2
        )
        ttk.Button(actions, text="打开选定片段", command=self.open_selected_clip).grid(
            row=0, column=6, sticky="ew", padx=2
        )
        self.video_stop_button = ttk.Button(actions, text="结束视频任务", command=self.stop_task, state=tk.DISABLED)
        self.video_stop_button.grid(row=0, column=7, sticky="ew", padx=2)
        self.export_button = ttk.Button(actions, text="按当前顺序合并导出视频", command=self.start_export)
        self.export_button.grid(row=0, column=8, sticky="ew", padx=2)

        self.video_status_var = tk.StringVar(value="加载AI适配版剧本后，可逐镜头生成视频。")
        ttk.Label(self.clips_tab, textvariable=self.video_status_var).grid(row=5, column=0, sticky="w", pady=(6, 0))

    def _build_prompt_editor(self, parent: ttk.LabelFrame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)
        ttk.Label(parent, text="正向提示词").grid(row=0, column=0, sticky="w")
        self.shot_prompt_text = tk.Text(parent, height=9, wrap=tk.WORD, font=("Microsoft YaHei UI", 10))
        prompt_scroll = ttk.Scrollbar(parent, command=self.shot_prompt_text.yview)
        self.shot_prompt_text.configure(yscrollcommand=prompt_scroll.set)
        self.shot_prompt_text.grid(row=1, column=0, sticky="nsew")
        prompt_scroll.grid(row=1, column=1, sticky="ns")
        ttk.Label(parent, text="负面提示词").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.negative_prompt_text = tk.Text(parent, height=3, wrap=tk.WORD, font=("Microsoft YaHei UI", 9))
        self.negative_prompt_text.grid(row=3, column=0, columnspan=2, sticky="ew")

    def _build_variant_panel(self, parent: ttk.LabelFrame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)
        self.shot_info_var = tk.StringVar(value="请选择镜头。")
        ttk.Label(parent, textvariable=self.shot_info_var, wraplength=430, justify=tk.LEFT).grid(
            row=0, column=0, sticky="ew", pady=(0, 6)
        )
        self.variant_listbox = tk.Listbox(parent, exportselection=False)
        variant_scroll = ttk.Scrollbar(parent, command=self.variant_listbox.yview)
        self.variant_listbox.configure(yscrollcommand=variant_scroll.set)
        self.variant_listbox.grid(row=1, column=0, sticky="nsew")
        variant_scroll.grid(row=1, column=1, sticky="ns")
        self.variant_listbox.bind("<<ListboxSelect>>", lambda _event: self.show_variant_info())
        self.variant_info_var = tk.StringVar(value="")
        ttk.Label(parent, textvariable=self.variant_info_var, wraplength=430, justify=tk.LEFT).grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0)
        )

    # ------------------------- refresh/load ------------------------
    def refresh_all(self) -> None:
        self.refresh_sources()
        self.refresh_projects()

    def refresh_sources(self) -> None:
        current = self.source_var.get()
        self.source_paths.clear()
        values: list[str] = []
        for path in file_manager.list_scripts():
            label = file_manager.version_display_name(path)
            self.source_paths[label] = path
            values.append(label)
        self.source_combo.configure(values=values)
        if current in values:
            self.source_var.set(current)
        elif values:
            self.source_var.set(values[0])

    def select_source_path(self, path: Path) -> None:
        self.refresh_sources()
        target = str(Path(path).resolve())
        for label, candidate in self.source_paths.items():
            if str(candidate.resolve()) == target:
                self.source_var.set(label)
                break

    def refresh_projects(self) -> None:
        current_adapt = self.adapt_project_var.get()
        current_video = self.video_project_var.get()
        self.project_paths.clear()
        values: list[str] = []
        for path in video_project_manager.list_projects():
            try:
                project = video_project_manager.load_project(path)
                label = f"{video_project_manager.project_display_name(path)}｜{project.project_id[:8]}"
            except Exception:
                label = path.name
            self.project_paths[label] = path
            values.append(label)
        self.adapt_project_combo.configure(values=values)
        self.video_project_combo.configure(values=values)
        if current_adapt in values:
            self.adapt_project_var.set(current_adapt)
        elif values:
            self.adapt_project_var.set(values[0])
        if current_video in values:
            self.video_project_var.set(current_video)
        elif values:
            self.video_project_var.set(values[0])

    def load_adapt_preview(self) -> None:
        path = self.project_paths.get(self.adapt_project_var.get())
        if not path:
            return
        try:
            project = video_project_manager.load_project(path)
        except Exception as exc:
            messagebox.showerror("加载失败", str(exc))
            return
        self.adapt_preview.delete("1.0", tk.END)
        self.adapt_preview.insert(tk.END, video_project_manager.project_to_markdown(project))
        self.adapt_preview.see("1.0")

    def load_project_from_adapt(self) -> None:
        label = self.adapt_project_var.get()
        if label not in self.project_paths:
            messagebox.showinfo("请选择项目", "请先选择AI适配版剧本。")
            return
        self.video_project_var.set(label)
        self.load_video_project()

    def load_video_project(self) -> None:
        path = self.project_paths.get(self.video_project_var.get())
        if not path:
            return
        try:
            project = video_project_manager.load_project(path)
        except Exception as exc:
            messagebox.showerror("加载失败", str(exc))
            return
        self.current_project_path = path
        self.current_project = project
        self.aspect_ratio_var.set(project.aspect_ratio)
        self._refresh_shot_tree()
        self.video_status_var.set(f"已加载《{project.title}》，共 {len(project.shots)} 个镜头。")
        self.set_global_status(self.video_status_var.get())

    def _refresh_shot_tree(self, select_shot_id: str = "") -> None:
        for item in self.shot_tree.get_children():
            self.shot_tree.delete(item)
        self.shot_tree_ids.clear()
        if not self.current_project:
            return
        for shot in sorted(self.current_project.shots, key=lambda item: item.order):
            selected = video_project_manager.selected_variant(shot)
            status = f"已选 {len(shot.variants)}版" if selected else f"未选（{len(shot.variants)}版）"
            item_id = self.shot_tree.insert(
                "",
                tk.END,
                values=(
                    shot.order,
                    shot.episode,
                    shot.scene,
                    shot.title,
                    f"{shot.duration_seconds}s",
                    status,
                    self._short_text(shot.prompt, 80),
                ),
            )
            self.shot_tree_ids[item_id] = shot.shot_id
            if shot.shot_id == select_shot_id:
                self.shot_tree.selection_set(item_id)
                self.shot_tree.see(item_id)
        if select_shot_id:
            self.show_selected_shot()

    # ------------------------- adaptation --------------------------
    def start_adaptation(self) -> None:
        if self.busy_task:
            return
        source_path = self.source_paths.get(self.source_var.get())
        if not source_path:
            messagebox.showinfo("请选择剧本", "请先选择要拆解的原始剧本。")
            return
        llm_config = self.get_llm_config()
        if not llm_config:
            return
        api_key, model = llm_config
        self.busy_task = "adapt"
        self.cancel_event = threading.Event()
        self._set_busy(True)
        self.adapt_status_var.set("正在启动多智能体影视化拆解……")
        script_text = source_path.read_text(encoding="utf-8", errors="replace")
        title = file_manager.get_version_record(source_path)
        project_title = str(title.get("title")) if title else source_path.stem
        thread = threading.Thread(
            target=self._adapt_worker,
            args=(
                api_key,
                model,
                project_title,
                source_path,
                script_text,
                self.aspect_ratio_var.get(),
                self.visual_style_var.get().strip(),
                max(1, min(15, int(self.clip_seconds_var.get()))),
                self.cancel_event,
            ),
            daemon=True,
        )
        thread.start()

    def _adapt_worker(
        self,
        api_key: str,
        model: str,
        title: str,
        source_path: Path,
        script_text: str,
        aspect_ratio: str,
        visual_style: str,
        target_seconds: int,
        cancel_event: threading.Event,
    ) -> None:
        def progress(percent: int, text: str) -> None:
            self.message_queue.put(("adapt_progress", {"percent": percent, "text": text}))

        try:
            generator = AIVideoScriptGenerator(DeepSeekClient(api_key=api_key, model=model))
            project = generator.generate(
                title=title,
                script_text=script_text,
                source_script_path=source_path,
                aspect_ratio=aspect_ratio,
                visual_style=visual_style,
                target_clip_seconds=target_seconds,
                progress=progress,
                cancel_event=cancel_event,
            )
            path = video_project_manager.save_project(project)
            self.message_queue.put(("adapt_done", {"path": path, "project": project}))
        except GenerationCancelled:
            self.message_queue.put(("video_cancelled", {"task": "AI适配版生成"}))
        except Exception as exc:
            self.message_queue.put(("video_error", {"task": "AI适配版生成", "message": str(exc)}))

    # ------------------------- shot editing ------------------------
    def selected_shot(self) -> Optional[VideoShot]:
        if not self.current_project:
            return None
        selection = self.shot_tree.selection()
        if not selection:
            return None
        shot_id = self.shot_tree_ids.get(selection[0], "")
        try:
            return video_project_manager.find_shot(self.current_project, shot_id)
        except ValueError:
            return None

    def show_selected_shot(self) -> None:
        shot = self.selected_shot()
        if not shot:
            return
        self.shot_prompt_text.delete("1.0", tk.END)
        self.shot_prompt_text.insert("1.0", shot.prompt)
        self.negative_prompt_text.delete("1.0", tk.END)
        self.negative_prompt_text.insert("1.0", shot.negative_prompt)
        self.shot_info_var.set(
            f"镜头 {shot.order}｜第{shot.episode}集｜{shot.scene}\n"
            f"{shot.shot_size}｜{shot.camera_movement}｜{shot.duration_seconds}秒\n"
            f"动作：{shot.action}\n台词：{shot.dialogue or '无'}"
        )
        self._refresh_variants(shot)

    def _refresh_variants(self, shot: VideoShot) -> None:
        self.variant_listbox.delete(0, tk.END)
        self.variant_ids = []
        selected_index = -1
        for index, variant in enumerate(shot.variants):
            marker = "【采用】" if variant.variant_id == shot.selected_variant_id else "候选"
            label = f"{marker} {variant.created_at.replace('T', ' ')}｜{Path(variant.path).name}"
            self.variant_listbox.insert(tk.END, label)
            self.variant_ids.append(variant.variant_id)
            if variant.variant_id == shot.selected_variant_id:
                selected_index = index
        if selected_index >= 0:
            self.variant_listbox.selection_set(selected_index)
            self.variant_listbox.see(selected_index)
        self.show_variant_info()

    def show_variant_info(self) -> None:
        shot = self.selected_shot()
        selection = self.variant_listbox.curselection()
        if not shot or not selection or selection[0] >= len(self.variant_ids):
            self.variant_info_var.set("尚未生成视频片段。")
            return
        variant_id = self.variant_ids[selection[0]]
        variant = next((item for item in shot.variants if item.variant_id == variant_id), None)
        if not variant:
            return
        selected_text = "当前采用版本" if variant.variant_id == shot.selected_variant_id else "候选版本"
        self.variant_info_var.set(
            f"{selected_text}\n文件：{variant.path}\n任务ID：{variant.task_id or '无'}\n"
            f"生成提示词：{self._short_text(variant.prompt, 180)}"
        )

    def save_current_prompt(self) -> bool:
        project = self.current_project
        shot = self.selected_shot()
        if not project or not shot:
            messagebox.showinfo("请选择镜头", "请先选择一个镜头。")
            return False
        prompt = self.shot_prompt_text.get("1.0", tk.END).strip()
        if not prompt:
            messagebox.showinfo("提示词为空", "请填写视频生成提示词。")
            return False
        negative = self.negative_prompt_text.get("1.0", tk.END).strip()
        video_project_manager.update_shot_prompt(project, shot.shot_id, prompt, negative)
        self._refresh_shot_tree(select_shot_id=shot.shot_id)
        self.video_status_var.set(f"镜头 {shot.order} 的提示词已保存。")
        return True

    def move_current_shot(self, offset: int) -> None:
        project = self.current_project
        shot = self.selected_shot()
        if not project or not shot:
            return
        if video_project_manager.move_shot(project, shot.shot_id, offset):
            self._refresh_shot_tree(select_shot_id=shot.shot_id)

    # ------------------------- video API ---------------------------
    def start_generate_current(self) -> None:
        if self.busy_task:
            return
        project = self.current_project
        shot = self.selected_shot()
        if not project or not shot:
            messagebox.showinfo("请选择镜头", "请先选择要生成视频的镜头。")
            return
        if not self.save_current_prompt():
            return
        try:
            config = self._video_api_config()
        except RuntimeError as exc:
            messagebox.showerror("视频API配置错误", str(exc))
            return
        had_selection = bool(shot.selected_variant_id)
        self._start_clip_worker(project, [shot.shot_id], config, ask_replace=had_selection)

    def start_generate_missing(self) -> None:
        if self.busy_task:
            return
        project = self.current_project
        if not project:
            messagebox.showinfo("请选择项目", "请先加载AI适配版剧本。")
            return
        missing = [
            shot.shot_id
            for shot in sorted(project.shots, key=lambda item: item.order)
            if not video_project_manager.selected_variant(shot)
        ]
        if not missing:
            messagebox.showinfo("无需生成", "所有镜头都已经选定视频片段。")
            return
        try:
            config = self._video_api_config()
        except RuntimeError as exc:
            messagebox.showerror("视频API配置错误", str(exc))
            return
        self._start_clip_worker(project, missing, config, ask_replace=False)

    def _start_clip_worker(
        self,
        project: AIVideoProject,
        shot_ids: list[str],
        config: VideoAPIConfig,
        *,
        ask_replace: bool,
    ) -> None:
        self.busy_task = "clips"
        self.cancel_event = threading.Event()
        self._set_busy(True)
        thread = threading.Thread(
            target=self._clip_worker,
            args=(project, shot_ids, config, ask_replace, self.cancel_event),
            daemon=True,
        )
        thread.start()

    def _clip_worker(
        self,
        project: AIVideoProject,
        shot_ids: list[str],
        config: VideoAPIConfig,
        ask_replace: bool,
        cancel_event: threading.Event,
    ) -> None:
        try:
            client = VideoAPIClient(config)
            for index, shot_id in enumerate(shot_ids, 1):
                shot = video_project_manager.find_shot(project, shot_id)
                variant_id, output_path = video_project_manager.create_variant_path(project, shot)

                def progress(text: str, shot_order: int = shot.order) -> None:
                    self.message_queue.put(
                        (
                            "clip_progress",
                            {
                                "text": f"镜头 {shot_order}（{index}/{len(shot_ids)}）：{text}",
                                "shot_id": shot_id,
                            },
                        )
                    )

                result = client.generate(
                    prompt=shot.prompt,
                    negative_prompt=shot.negative_prompt,
                    duration=shot.duration_seconds,
                    aspect_ratio=project.aspect_ratio,
                    output_path=output_path,
                    cancel_event=cancel_event,
                    progress=progress,
                )
                variant = video_project_manager.add_variant(
                    project,
                    shot_id,
                    variant_id=variant_id,
                    path=result.output_path,
                    prompt=shot.prompt,
                    task_id=result.task_id,
                    select=not shot.selected_variant_id,
                )
                self.message_queue.put(
                    (
                        "clip_done",
                        {
                            "shot_id": shot_id,
                            "variant_id": variant.variant_id,
                            "ask_replace": ask_replace and len(shot_ids) == 1,
                        },
                    )
                )
            self.message_queue.put(("clips_batch_done", {"count": len(shot_ids)}))
        except GenerationCancelled:
            self.message_queue.put(("video_cancelled", {"task": "视频生成"}))
        except Exception as exc:
            self.message_queue.put(("video_error", {"task": "视频生成", "message": str(exc)}))

    def select_current_variant(self) -> None:
        project = self.current_project
        shot = self.selected_shot()
        selection = self.variant_listbox.curselection()
        if not project or not shot or not selection:
            messagebox.showinfo("请选择片段", "请先选择一个候选视频片段。")
            return
        variant_id = self.variant_ids[selection[0]]
        video_project_manager.select_variant(project, shot.shot_id, variant_id)
        self._refresh_shot_tree(select_shot_id=shot.shot_id)
        self.video_status_var.set(f"镜头 {shot.order} 已采用所选片段。")

    def open_selected_clip(self) -> None:
        shot = self.selected_shot()
        if not shot:
            return
        variant = video_project_manager.selected_variant(shot)
        if not variant:
            messagebox.showinfo("尚未选定", "当前镜头还没有选定视频片段。")
            return
        file_manager.open_file(Path(variant.path))

    def _video_api_config(self) -> VideoAPIConfig:
        request_template = self.video_request_template_var.get().strip()
        try:
            json.loads(request_template)
            json.loads(self.video_extra_headers_var.get().strip() or "{}")
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"请求模板或附加请求头不是合法JSON：{exc}") from exc
        provider = "jimeng" if self.video_provider_var.get() == JIMENG_PROVIDER_LABEL else "generic"
        return VideoAPIConfig(
            create_url=self.video_api_url_var.get().strip(),
            api_key=self.video_api_key_var.get().strip(),
            model=self.video_api_model_var.get().strip(),
            provider=provider,
            secret_key=self.video_secret_key_var.get().strip(),
            status_url_template=self.video_status_url_var.get().strip(),
            request_template=request_template,
            poll_interval=settings.VIDEO_API_POLL_INTERVAL,
            timeout=settings.VIDEO_API_TIMEOUT,
            authorization_header=self.video_auth_header_var.get().strip(),
            authorization_prefix=self.video_auth_prefix_var.get(),
            extra_headers_json=self.video_extra_headers_var.get().strip() or "{}",
            task_id_paths=self.video_task_paths_var.get().strip(),
            status_paths=self.video_status_paths_var.get().strip(),
            result_url_paths=self.video_result_paths_var.get().strip(),
            result_base64_paths=self.video_base64_paths_var.get().strip(),
        )

    def _apply_video_provider_defaults(self, _event: object = None) -> None:
        is_jimeng = self.video_provider_var.get() == JIMENG_PROVIDER_LABEL
        self.video_key_label_var.set("AccessKeyId" if is_jimeng else "API Key")
        self.video_secret_label.configure(text="SecretAccessKey" if is_jimeng else "Secret（通常留空）")
        if is_jimeng:
            self.video_provider_hint_var.set(
                "模型req_key必须与控制台实际开通的产品完全一致；3.0 720P不能使用"
                "jimeng_ti2v_v30_pro。请从对应产品的接入文档复制req_key。"
            )
            if not self.video_api_url_var.get().strip():
                self.video_api_url_var.set("https://visual.volcengineapi.com")
            if not self.video_api_model_var.get().strip():
                self.video_api_model_var.set("jimeng_ti2v_v30_pro")
        else:
            self.video_provider_hint_var.set("通用REST模式按视频平台提供的API文档填写。")

    def open_api_settings(self) -> None:
        window = tk.Toplevel(self)
        window.title("视频API高级设置")
        window.geometry("900x600")
        window.minsize(700, 500)
        window.columnconfigure(1, weight=1)
        window.rowconfigure(3, weight=1)

        ttk.Label(window, text="请求JSON模板").grid(row=0, column=0, sticky="nw", padx=10, pady=8)
        request_text = tk.Text(window, height=9, wrap=tk.WORD)
        request_text.insert("1.0", self.video_request_template_var.get())
        request_text.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=8)

        ttk.Label(window, text="附加请求头JSON").grid(row=1, column=0, sticky="w", padx=10, pady=5)
        headers_var = tk.StringVar(value=self.video_extra_headers_var.get())
        ttk.Entry(window, textvariable=headers_var).grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=5)

        fields = ttk.Frame(window)
        fields.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=6)
        fields.columnconfigure(1, weight=1)
        labels_vars = [
            ("鉴权请求头", self.video_auth_header_var),
            ("鉴权前缀", self.video_auth_prefix_var),
            ("任务ID字段路径", self.video_task_paths_var),
            ("状态字段路径", self.video_status_paths_var),
            ("视频URL字段路径", self.video_result_paths_var),
            ("Base64视频字段路径", self.video_base64_paths_var),
        ]
        for row, (label, variable) in enumerate(labels_vars):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
            ttk.Entry(fields, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=3)

        help_text = (
            "即梦AI模式会自动使用火山引擎AK/SK签名，此窗口中的鉴权请求头、请求模板和字段路径无需修改。\n"
            "模板占位符：{model}、{prompt}、{negative_prompt}、{duration}、{aspect_ratio}\n"
            "字段路径支持逗号分隔候选值和数组下标，例如 data.0.url。\n"
            "状态查询地址中的 {task_id} 会替换成创建接口返回的任务ID。\n"
            "非 Bearer 鉴权可将请求头改为 X-API-Key 等，并将鉴权前缀清空。"
        )
        ttk.Label(window, text=help_text, justify=tk.LEFT).grid(
            row=3, column=0, columnspan=2, sticky="nw", padx=10, pady=8
        )

        def save() -> None:
            template = request_text.get("1.0", tk.END).strip()
            try:
                json.loads(template)
                json.loads(headers_var.get().strip() or "{}")
            except json.JSONDecodeError as exc:
                messagebox.showerror("格式错误", str(exc), parent=window)
                return
            self.video_request_template_var.set(template)
            self.video_extra_headers_var.set(headers_var.get().strip() or "{}")
            window.destroy()

        ttk.Button(window, text="保存设置", command=save).grid(
            row=4, column=0, columnspan=2, pady=10
        )

    # ------------------------- export ------------------------------
    def start_export(self) -> None:
        if self.busy_task:
            return
        project = self.current_project
        if not project:
            messagebox.showinfo("请选择项目", "请先加载AI适配版剧本。")
            return
        try:
            clips = video_project_manager.selected_clip_paths(project)
        except RuntimeError as exc:
            messagebox.showerror("无法导出", str(exc))
            return
        default_name = f"{video_project_manager.safe_video_filename(project.title)}_AI成片.mp4"
        target = filedialog.asksaveasfilename(
            title="导出合并视频",
            initialdir=str(settings.VIDEO_EXPORTS_DIR),
            initialfile=default_name,
            defaultextension=".mp4",
            filetypes=[("MP4视频", "*.mp4")],
        )
        if not target:
            return
        self.busy_task = "export"
        self.cancel_event = threading.Event()
        self._set_busy(True)
        thread = threading.Thread(
            target=self._export_worker,
            args=(clips, Path(target), project.aspect_ratio),
            daemon=True,
        )
        thread.start()

    def _export_worker(self, clips: list[Path], target: Path, aspect_ratio: str) -> None:
        try:
            output = assemble_video(
                clips,
                target,
                aspect_ratio=aspect_ratio,
                progress=lambda text: self.message_queue.put(("export_progress", text)),
                cancel_event=self.cancel_event,
            )
            self.message_queue.put(("export_done", output))
        except GenerationCancelled:
            self.message_queue.put(("video_cancelled", {"task": "视频合并"}))
        except Exception as exc:
            self.message_queue.put(("video_error", {"task": "视频合并", "message": str(exc)}))

    # ------------------------- task state --------------------------
    def stop_task(self) -> None:
        if self.cancel_event:
            self.cancel_event.set()
            self.adapt_status_var.set("正在结束任务……")
            self.video_status_var.set("正在结束任务……")

    def _set_busy(self, busy: bool) -> None:
        state = tk.DISABLED if busy else tk.NORMAL
        self.adapt_button.configure(state=state)
        self.generate_clip_button.configure(state=state)
        self.generate_missing_button.configure(state=state)
        self.export_button.configure(state=state)
        stop_state = tk.NORMAL if busy else tk.DISABLED
        self.adapt_stop_button.configure(state=stop_state)
        self.video_stop_button.configure(state=stop_state)

    def _finish_task(self) -> None:
        self.busy_task = ""
        self.cancel_event = None
        self._set_busy(False)

    def _drain_queue(self) -> None:
        try:
            while True:
                msg_type, payload = self.message_queue.get_nowait()
                if msg_type == "adapt_progress" and isinstance(payload, dict):
                    text = f"{payload.get('percent', 0)}%｜{payload.get('text', '')}"
                    self.adapt_status_var.set(text)
                    self.set_global_status(str(payload.get("text", "")))
                elif msg_type == "adapt_done" and isinstance(payload, dict):
                    self._finish_task()
                    self.refresh_projects()
                    project = payload["project"]
                    path = Path(payload["path"])
                    label = next((key for key, value in self.project_paths.items() if value == path), "")
                    if label:
                        self.adapt_project_var.set(label)
                        self.video_project_var.set(label)
                    self.adapt_preview.delete("1.0", tk.END)
                    self.adapt_preview.insert(tk.END, video_project_manager.project_to_markdown(project))
                    self.adapt_status_var.set(f"生成完成：{len(project.shots)} 个AI视频镜头。")
                    self.set_global_status(self.adapt_status_var.get())
                elif msg_type == "clip_progress" and isinstance(payload, dict):
                    self.video_status_var.set(str(payload.get("text", "")))
                    self.set_global_status(self.video_status_var.get())
                elif msg_type == "clip_done" and isinstance(payload, dict):
                    if not self.current_project:
                        continue
                    shot_id = str(payload.get("shot_id", ""))
                    self._refresh_shot_tree(select_shot_id=shot_id)
                    if payload.get("ask_replace"):
                        replace = messagebox.askyesno(
                            "新片段已生成",
                            "是否用新生成的片段替换当前采用片段？\n选择“否”会保留为候选版本。",
                        )
                        if replace:
                            video_project_manager.select_variant(
                                self.current_project,
                                shot_id,
                                str(payload.get("variant_id", "")),
                            )
                            self._refresh_shot_tree(select_shot_id=shot_id)
                elif msg_type == "clips_batch_done" and isinstance(payload, dict):
                    self._finish_task()
                    self.refresh_projects()
                    self.video_status_var.set(f"视频生成完成，本次新增 {payload.get('count', 0)} 个片段。")
                    self.set_global_status(self.video_status_var.get())
                elif msg_type == "export_progress":
                    self.video_status_var.set(str(payload))
                    self.set_global_status(str(payload))
                elif msg_type == "export_done":
                    self._finish_task()
                    self.video_status_var.set(f"视频已合并导出：{payload}")
                    self.set_global_status(self.video_status_var.get())
                    if messagebox.askyesno("导出完成", f"视频已导出：\n{payload}\n\n是否立即打开？"):
                        file_manager.open_file(Path(payload))
                elif msg_type == "video_cancelled" and isinstance(payload, dict):
                    self._finish_task()
                    text = f"{payload.get('task', '任务')}已结束。"
                    self.adapt_status_var.set(text)
                    self.video_status_var.set(text)
                    self.set_global_status(text)
                elif msg_type == "video_error" and isinstance(payload, dict):
                    self._finish_task()
                    task = str(payload.get("task", "视频任务"))
                    message = str(payload.get("message", "未知错误"))
                    self.adapt_status_var.set(f"{task}失败。")
                    self.video_status_var.set(f"{task}失败。")
                    self.set_global_status(f"{task}失败。")
                    messagebox.showerror(f"{task}失败", message)
        except queue.Empty:
            pass
        self.after(100, self._drain_queue)

    def _short_text(self, text: str, limit: int) -> str:
        compact = " ".join(text.split())
        return compact if len(compact) <= limit else compact[:limit] + "……"
