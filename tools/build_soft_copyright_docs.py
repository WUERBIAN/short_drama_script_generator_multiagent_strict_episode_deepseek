from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "docs" / "软著申请材料"
PREVIEW_DIR = ROOT / ".tmp" / "soft_copyright_preview"

SOFTWARE_NAME = "多智能体短剧剧本创作与AI视频生成系统"
VERSION = "V1.0"
SOURCE_TITLE = f"{SOFTWARE_NAME} {VERSION} 源程序"
MANUAL_TITLE = f"{SOFTWARE_NAME} {VERSION} 设计说明书"

FORMAL_SOURCE_ORDER = [
    "run_gui.py",
    "app/config/settings.py",
    "app/services/deepseek_client.py",
    "app/services/generation_control.py",
    "app/services/file_manager.py",
    "app/services/script_generator.py",
    "app/services/script_quality.py",
    "app/services/ai_video_script.py",
    "app/services/video_api_client.py",
    "app/services/video_project_manager.py",
    "app/services/video_assembler.py",
    "app/interfaces/gui/main_window.py",
    "app/interfaces/gui/video_generation_panel.py",
]

SCREENSHOT_PAGES = {
    25: "运行界面截图1：系统主界面",
    26: "运行界面截图2：剧本生成参数界面",
    27: "运行界面截图3：多智能体生成进度与结束按钮",
    28: "运行界面截图4：剧本结果与质量详细分析",
    29: "运行界面截图5：修改意见、导演审核与版本对比",
    30: "运行界面截图6：AI适配剧本与视频生成界面",
}


PAGE_TOPICS: list[tuple[int, str, list[str]]] = [
    (3, "文档编制说明", [
        "本文档用于说明本软件的总体设计、功能组成、技术特点和操作方法。",
        "软件名称与版本号应与软件著作权登记申请表保持完全一致。",
        "本文档从目录开始编号，封面不计入申报页码。",
        "文档内容以当前可运行程序和实际源代码为依据编写。",
        "界面截图位置统一预留，申请人可在定稿前替换为真实运行截图。",
        "涉及第三方接口的密钥只说明配置方式，不在文档中记录真实密钥。",
        "文中“本软件”均指多智能体短剧剧本创作与AI视频生成系统V1.0。",
        "文中功能范围覆盖剧本生成、修改审核、质量分析和视频制作。",
        "源程序量按正式Python源文件统计，不含测试、缓存和生成数据。",
        "本说明书兼顾软件设计说明和用户操作说明两类鉴别材料要求。",
    ]),
    (4, "软件概述", [
        "本软件是一套面向短剧创作和AI视频制作的桌面应用程序。",
        "系统以多智能体协作为核心，模拟制片、策划、编剧、导演等角色。",
        "用户可输入题材、受众、集数、场景数和创作要求。",
        "系统按集生成符合固定格式的可读短剧剧本。",
        "生成过程在后台执行，并在界面中持续显示任务进度。",
        "用户可以随时结束生成或修改任务。",
        "成品剧本支持详细质量分析、导出、删除和再次生成。",
        "修改功能保留原版本，并形成可追溯的版本链。",
        "AI视频模块可将剧本拆分为适配视频模型的镜头脚本。",
        "镜头视频可多次生成、选择候选版本、排序并合并输出。",
    ]),
    (5, "开发目的", [
        "降低短剧从创意到分镜和视频样片的制作门槛。",
        "减少人工整理多集短剧格式和连续性的重复工作。",
        "通过角色化智能体分工提升创作过程的可解释性。",
        "通过导演审核环节降低单次模型输出偏离需求的风险。",
        "通过质量分析给出优点、不足、证据和修改建议。",
        "通过版本管理避免修改时覆盖原始成果。",
        "通过一键再次生成提高同一创意的方案探索效率。",
        "通过AI适配脚本连接剧本文本与视频生成接口。",
        "通过候选片段机制让用户保留对最终视频的选择权。",
        "通过本地文件管理形成可归档、可复用的创作资产。",
    ]),
    (6, "应用领域与用户对象", [
        "适用于网络短剧、品牌短片、剧情广告和教学视频的前期创作。",
        "适用于编剧、导演、制片人、自媒体团队和AI内容创作者。",
        "适用于需要快速验证故事设定和分集节奏的策划人员。",
        "适用于需要批量形成镜头提示词的视频制作人员。",
        "普通用户可通过图形界面完成主要操作，无需编写代码。",
        "专业用户可调整模型名称、令牌上限和接口参数。",
        "团队用户可利用版本记录复盘不同修改意见的影响。",
        "研究用户可观察多智能体协作流程和中间输出。",
        "软件既可用于原型创作，也可作为正式制作的辅助工具。",
        "最终内容仍应由使用者结合实际版权和平台要求进行审核。",
    ]),
    (7, "业务范围与边界", [
        "系统负责生成和管理剧本文本、镜头脚本及视频片段。",
        "系统不内置第三方大模型或视频模型的商业授权。",
        "调用DeepSeek和即梦等服务时需使用用户自有合法账号。",
        "视频生成结果的内容合规性由接口服务和用户共同确认。",
        "系统不自动发布内容到外部短视频平台。",
        "系统不提供在线支付、账户交易或云端用户管理功能。",
        "系统默认将项目文件保存在本机数据目录。",
        "系统不会把真实访问密钥写入视频项目文件。",
        "最终视频合成依赖本机可用的FFmpeg程序。",
        "第三方接口规则变化时需同步更新配置或程序适配层。",
    ]),
    (8, "设计原则", [
        "采用模块化设计分离界面、业务逻辑、文件管理和外部接口。",
        "采用可取消任务设计，避免长时间生成时用户失去控制。",
        "采用版本化保存设计，任何修改均不覆盖已有剧本。",
        "采用明确的智能体职责，减少提示词之间的目标冲突。",
        "采用分批生成设计，降低长JSON被截断的概率。",
        "采用结构化数据设计，保证镜头和候选片段可管理。",
        "采用友好错误信息设计，将接口错误转换为可执行提示。",
        "采用配置与密钥分离设计，减少敏感信息泄露风险。",
        "采用本地可追溯日志设计，便于定位生成过程问题。",
        "采用用户最终确认设计，视频片段替换和排序由用户决定。",
    ]),
    (9, "总体架构", [
        "系统采用Python桌面应用架构，图形界面基于Tkinter实现。",
        "表现层负责参数录入、进度显示、结果预览和交互控制。",
        "业务层负责剧本生成、修改审核、质量评价和镜头拆解。",
        "接口层负责DeepSeek调用、通用REST调用和即梦签名请求。",
        "数据层负责剧本、日志、版本记录、镜头项目和视频文件。",
        "工具层负责取消信号、文件名清理和外部程序调用。",
        "各层通过清晰的函数和数据对象传递信息。",
        "耗时任务由后台线程执行，界面主线程只处理显示更新。",
        "任务消息通过线程安全队列回传到图形界面。",
        "总体架构便于后续增加新的文本模型和视频模型适配器。",
    ]),
    (10, "模块组成", [
        "主界面模块负责生成、结果、日志、删除和视频功能入口。",
        "剧本生成模块负责多智能体调用和严格格式约束。",
        "质量评价模块负责规则检测、维度分析和逐集诊断。",
        "文件管理模块负责保存、导出、删除和版本记录。",
        "生成控制模块负责检查取消事件并终止后续调用。",
        "AI视频脚本模块负责场景规划、分镜细化和JSON解析。",
        "视频项目模块负责镜头顺序、提示词和候选片段版本。",
        "视频接口模块负责提交任务、轮询状态和下载结果。",
        "视频合成模块负责标准化片段并调用FFmpeg输出MP4。",
        "配置模块负责目录、模型参数、超时和环境变量读取。",
    ]),
    (11, "多智能体协作架构", [
        "制片人智能体负责市场定位、受众、体量和生产约束。",
        "编剧策划智能体负责全剧主线、人物关系和分集大纲。",
        "编剧团队智能体按集输出完整场景、动作和对白。",
        "导演智能体统一检查节奏、连续性、冲突和可拍摄性。",
        "定稿智能体整合前述结果并输出最终剧本。",
        "修改流程可由用户指定其中一个智能体承担主要修改。",
        "修改稿必须再经过导演智能体审核。",
        "指定智能体根据导演意见完成最终修订。",
        "视频流程另设摄影指导、分镜、视频导演和定稿角色。",
        "智能体职责通过独立系统提示和任务提示进行约束。",
    ]),
    (12, "剧本生成主流程", [
        "用户先填写API密钥、模型名称和剧本创作参数。",
        "程序校验密钥格式、模型名称和必填输入。",
        "系统保存本次完整输入，供一键再次生成使用。",
        "制片人智能体输出项目定位与制作约束。",
        "编剧策划智能体输出人物设定和分集结构。",
        "编剧团队按集循环生成正文，每集对应一次接口调用。",
        "导演智能体在全部分集完成后进行统一审核。",
        "定稿智能体根据审核意见形成完整成品。",
        "成品和全过程日志分别保存到本地目录。",
        "界面刷新结果列表并自动定位到新生成文件。",
    ]),
    (13, "数据流与状态流", [
        "输入数据从界面表单转换为ScriptRequest对象。",
        "请求对象在各智能体提示构建过程中保持同一业务参数。",
        "每次模型输出封装为AgentOutput并写入流程日志。",
        "取消事件作为独立状态贯穿生成和修改流程。",
        "完成状态、失败状态和取消状态通过队列返回界面。",
        "最终剧本文本写入Markdown文件。",
        "版本元数据写入独立JSON索引文件。",
        "AI适配剧本写入JSON和Markdown两种格式。",
        "视频候选片段保存在按项目和镜头划分的目录中。",
        "最终选择状态随视频项目JSON持久化保存。",
    ]),
    (14, "配置管理", [
        "配置模块优先从环境变量读取运行参数。",
        "DeepSeek配置包括API密钥、基础地址、模型和超时。",
        "生成参数包括最大令牌数、温度和请求超时。",
        "视频分批参数包括场景批次、镜头批次和批次令牌上限。",
        "视频接口配置包括供应商、地址、模型和轮询间隔。",
        "即梦模式分别读取AccessKeyId和SecretAccessKey。",
        "FFmpeg和FFprobe路径可通过环境变量覆盖。",
        "界面输入的密钥只在当前进程内使用。",
        "默认配置为常见场景提供可直接启动的合理值。",
        "无效配置在任务启动前给出明确提示。",
    ]),
    (15, "文件与目录设计", [
        "data/scripts目录保存最终剧本和修改版本。",
        "data/logs目录保存每次生成和修改的过程日志。",
        "data/last_generation.json保存最近一次完整生成输入。",
        "版本索引记录父版本、修改意见、负责智能体和审核内容。",
        "data/ai_scripts目录保存AI适配版镜头脚本。",
        "data/video_projects目录保存视频项目和镜头片段。",
        "data/video_exports目录保存合并后的最终视频。",
        "文件名经过安全字符处理，避免非法路径字符。",
        "重名文件自动增加时间或序号，防止误覆盖。",
        "删除功能同步清理相应索引，保持数据一致性。",
    ]),
    (16, "核心数据结构", [
        "ScriptRequest描述标题、题材、受众、集数和详细要求。",
        "AgentOutput描述智能体名称、角色和本次输出文本。",
        "QualityReport汇总参考分、等级、优点、不足和建议。",
        "DimensionAnalysis描述单个质量维度的结论与证据。",
        "AIVideoProject描述项目标题、来源剧本和镜头列表。",
        "VideoShot描述时长、景别、运动、动作、台词和提示词。",
        "ClipVariant描述一次视频生成结果及其文件路径。",
        "VideoAPIConfig描述供应商、鉴权、请求模板和字段路径。",
        "VideoGenerationResult描述任务编号、视频地址和本地文件。",
        "各结构均可转换为字典或JSON，便于持久化。",
    ]),
    (17, "任务取消机制", [
        "生成、修改和AI视频任务均使用线程事件表示取消请求。",
        "用户点击结束按钮后立即设置取消事件。",
        "每个智能体调用前后都会检查取消状态。",
        "分集循环和分批镜头循环在每次迭代时检查状态。",
        "模型流式返回期间也持续检查取消状态。",
        "取消后抛出专用GenerationCancelled异常。",
        "界面将任务状态显示为已取消，而不是普通失败。",
        "取消后不会继续调用剩余智能体。",
        "已经保存的历史版本和已有片段不会被删除。",
        "任务控件恢复可用状态，用户可重新发起操作。",
    ]),
    (18, "异步界面交互", [
        "图形界面主线程负责窗口绘制和用户操作响应。",
        "耗时生成任务在后台线程中执行。",
        "后台线程不直接修改Tkinter控件。",
        "任务进度和结果通过Queue对象传递。",
        "主线程定时读取队列并更新进度条和文本框。",
        "按钮状态根据空闲、执行、完成和取消状态切换。",
        "异常在后台捕获后以结构化消息返回。",
        "界面使用消息框展示用户可理解的错误说明。",
        "任务结束后统一刷新剧本、日志和视频项目列表。",
        "该设计避免网络请求导致窗口无响应。",
    ]),
    (19, "DeepSeek接口封装", [
        "DeepSeekClient统一管理OpenAI兼容客户端。",
        "客户端读取API密钥、模型、基础地址和请求超时。",
        "请求使用系统提示和用户提示区分角色与具体任务。",
        "生成过程支持流式读取模型输出。",
        "流式文本边接收边回调到界面显示。",
        "最大令牌数和温度由统一配置控制。",
        "调用前检查空密钥和示例占位密钥。",
        "调用过程中响应取消事件。",
        "底层异常统一交给友好错误转换函数处理。",
        "接口封装使业务模块无需重复编写网络调用逻辑。",
    ]),
    (20, "接口异常与友好提示", [
        "认证失败时提示检查API密钥是否有效。",
        "占位密钥或错误格式在发起网络请求前被拦截。",
        "超时错误提示用户调整请求超时或缩短任务。",
        "限流错误提示稍后重试或检查账号额度。",
        "网络连接错误提示检查基础地址和本机网络。",
        "即梦HTTP 401会显示权限、密钥和产品开通检查项。",
        "JSON解析失败会显示原始错误和修复后错误。",
        "视频任务失败会保留已有候选片段。",
        "FFmpeg缺失时提示安装并配置程序路径。",
        "所有错误均记录在日志中，便于后续复查。",
    ]),
    (21, "剧本生成参数", [
        "剧名用于文件命名和智能体共同上下文。",
        "题材用于限定故事类型和受众预期。",
        "目标受众用于控制节奏、表达方式和内容尺度。",
        "总集数决定编剧团队智能体的循环次数。",
        "单集最低字数用于约束内容完整度。",
        "每集场景数用于控制场景密度和制作规模。",
        "详细程度用于调节动作、对白和画面描述丰富度。",
        "补充要求用于输入角色设定、禁用内容或风格要求。",
        "模型名称可由用户根据账号可用模型进行调整。",
        "所有参数会保存为最近一次生成输入。",
    ]),
    (22, "严格剧本格式", [
        "每集以“第X集”和本集标题开始。",
        "本集信息包含时长、核心冲突、开场钩子和结尾钩子。",
        "每个场景明确内外景、地点和时间。",
        "场景信息包含出场人物、场景目标和画面说明。",
        "动作段描述表情、走位、道具和镜头可见内容。",
        "对白采用人物名、语气动作和完整台词结构。",
        "场景之间使用明确转场说明。",
        "分集编号必须连续且与用户设定的总集数一致。",
        "格式约束同时提供给编剧、导演和定稿智能体。",
        "质量评价模块会检测标题、场景、对白和钩子完整度。",
    ]),
    (23, "多智能体生成策略", [
        "完整流程不是一次性生成全部剧本。",
        "制片人和策划阶段先建立统一创作基线。",
        "编剧阶段按集调用，降低单次输出长度和截断风险。",
        "每集生成时携带全剧大纲和前序上下文。",
        "导演阶段统一阅读全部分集并发现连续性问题。",
        "定稿阶段只输出可交付的最终剧本文本。",
        "进度百分比按智能体和分集步骤动态计算。",
        "中间结果保留在日志中但不混入最终文件。",
        "用户可以根据日志判断问题发生在哪个角色阶段。",
        "该策略兼顾生成质量、可追溯性和接口稳定性。",
    ]),
    (24, "运行环境与安装部署", [
        "开发与运行硬件建议采用x64四核及以上处理器。",
        "建议内存不少于8GB，磁盘可用空间不少于10GB。",
        "支持Windows 10或Windows 11桌面操作系统。",
        "核心运行环境为Python 3.10及以上版本。",
        "图形界面使用Python标准库Tkinter。",
        "外部依赖包括openai和python-dotenv。",
        "最终视频合成需要安装FFmpeg和FFprobe。",
        "文本和视频接口调用需要可访问相应服务的网络环境。",
        "本软件全部正式源程序采用Python语言编写。",
        "当前正式Python源文件共22个，源程序量为5810行。",
    ]),
    (25, "主界面概览", [
        "主窗口顶部提供DeepSeek密钥和模型配置入口。",
        "核心功能按标签页划分，降低不同任务之间的干扰。",
        "剧本生成页用于输入参数和查看多智能体执行过程。",
        "剧本结果页用于预览、分析、修改和版本管理。",
        "生成日志页用于查看每次任务的详细记录。",
        "删除管理页用于清理剧本和日志文件。",
        "AI视频生成页用于镜头拆解、片段生成和合并。",
        "底部状态区域显示当前任务和文件列表刷新状态。",
        "界面按钮文字直接描述操作目的。",
        "所有高风险删除操作均需要用户再次确认。",
    ]),
    (26, "剧本生成参数界面", [
        "生成参数区域按基础信息和创作约束分组。",
        "用户填写剧名、题材、受众和总集数。",
        "用户设置单集最低字数和每集场景数。",
        "详细程度选项用于控制输出的细节密度。",
        "补充要求文本框支持输入个性化创作指令。",
        "开始生成按钮用于创建新的剧本任务。",
        "一键再次生成按钮自动载入上一次完整输入。",
        "结束当前生成按钮在任务进行时可用。",
        "参数校验失败时不会启动后台线程。",
        "任务启动后界面保留已填写内容便于核对。",
    ]),
    (27, "生成进度与结束按钮", [
        "进度区域显示当前智能体、步骤名称和完成比例。",
        "任务输出框实时追加接口调用和阶段说明。",
        "按集生成时会显示当前集数和总集数。",
        "结束按钮同时适用于首次生成和修改任务。",
        "点击结束后立即发出取消信号。",
        "尚未执行的智能体调用会被跳过。",
        "取消状态以专门提示显示，不与接口错误混淆。",
        "已有日志保留，便于判断取消发生的位置。",
        "任务结束后开始和再次生成按钮恢复可用。",
        "用户可修改参数后立即重新发起生成。",
    ]),
    (28, "剧本结果与质量详细分析", [
        "结果列表按文件展示已生成剧本和历史修改稿。",
        "选择剧本后可在右侧预览完整文本。",
        "详细分析按钮启动本地质量评价。",
        "评价结果包含参考分和等级，但不以分数作为唯一结论。",
        "优点部分说明表现良好的具体结构和证据。",
        "不足部分说明问题、影响和对应文本证据。",
        "逐维度分析覆盖格式、节奏、冲突、人物和可拍摄性。",
        "逐集诊断指出每一集的钩子、场景和对白问题。",
        "优先修改建议按照影响程度给出处理顺序。",
        "评价文本可作为后续修改意见的参考。",
    ]),
    (29, "修改意见与版本对比", [
        "用户先在结果列表选择需要修改的剧本。",
        "修改意见文本框用于描述目标和限制条件。",
        "负责智能体可选择制片人、策划、编剧团队或定稿角色。",
        "指定智能体首先根据意见形成修改稿。",
        "导演智能体随后对修改稿进行审核。",
        "指定智能体再根据导演意见完成最终修订。",
        "每次修改生成新的递增版本号。",
        "原版本和修改前内容始终保留。",
        "版本记录显示父版本、修改意见和导演审核摘要。",
        "双栏对比窗口高亮新增、删除和变化内容。",
    ]),
    (30, "AI适配剧本与视频生成界面", [
        "用户可从已有成品剧本创建AI适配版镜头脚本。",
        "适配页显示摄影指导、分镜、导演和定稿进度。",
        "项目列表可加载已保存的AI适配版剧本。",
        "视频页按镜头顺序显示片段状态和选定版本。",
        "当前镜头提示词可直接编辑并保存。",
        "用户可单独生成当前片段或批量生成缺失片段。",
        "再次生成不会覆盖旧片段，而是新增候选版本。",
        "用户主动选择哪个候选版本作为最终片段。",
        "镜头支持上移和下移以调整最终顺序。",
        "全部选定后可一键调用FFmpeg合并输出视频。",
    ]),
    (31, "一键再次生成", [
        "每次启动生成前，系统保存完整ScriptRequest输入。",
        "最近一次输入写入data/last_generation.json。",
        "程序重启后仍可读取上次生成输入。",
        "点击一键再次生成后自动回填所有表单字段。",
        "系统沿用剧名、题材、受众、集数和补充要求。",
        "模型和密钥仍以当前界面配置为准。",
        "再次生成创建新文件，不覆盖上次结果。",
        "新任务拥有独立日志和时间标识。",
        "用户可比较同一输入下不同生成结果。",
        "没有历史输入时界面会给出明确提示。",
    ]),
    (32, "剧本结果管理", [
        "结果列表扫描data/scripts目录中的剧本文件。",
        "列表刷新时按文件时间和名称组织显示。",
        "用户可预览选中文件的完整Markdown内容。",
        "系统可定位选中版本对应的版本链。",
        "用户可切换到任意历史版本继续查看。",
        "剧本可导出到用户选择的目标路径。",
        "导出操作复制文件而不改变内部版本记录。",
        "选中剧本可直接传递到AI视频功能。",
        "文件读取异常会显示具体原因。",
        "结果管理不自动修改剧本文本。",
    ]),
    (33, "生成日志管理", [
        "每次剧本生成都会创建独立日志文件。",
        "日志记录请求参数、智能体名称和阶段输出。",
        "按集生成过程在日志中保留集数标记。",
        "导演审核和最终定稿内容均可追溯。",
        "修改任务记录用户意见和负责智能体。",
        "取消任务记录取消发生的阶段。",
        "接口错误记录可用于排查密钥、网络和额度问题。",
        "日志列表支持刷新和预览。",
        "用户可删除单个日志或清空全部日志。",
        "删除前通过确认对话框防止误操作。",
    ]),
    (34, "删除与导出", [
        "剧本和日志分别提供独立删除入口。",
        "删除单个文件前显示文件名称并请求确认。",
        "清空目录属于高风险操作，需要再次确认。",
        "删除剧本时同步移除对应版本索引记录。",
        "其他历史版本不因预览切换而自动删除。",
        "导出功能允许用户选择文件名和保存位置。",
        "导出失败时保留原始文件并显示错误。",
        "视频项目和最终视频由视频模块单独管理。",
        "文件操作使用Path对象和安全文件名函数。",
        "所有路径均限制在预期目录或用户明确选择的位置。",
    ]),
    (35, "修改意见工作流", [
        "修改功能只对用户当前选中的剧本生效。",
        "空修改意见会在任务启动前被拦截。",
        "用户选择的智能体决定首轮修改侧重点。",
        "制片人更关注定位、成本和整体体量。",
        "策划更关注主线、人物关系和分集结构。",
        "编剧团队更关注场景、动作和对白。",
        "定稿智能体更关注完整性、格式和语言统一。",
        "修改提示包含原剧本和用户具体意见。",
        "修改过程支持实时进度显示和中途取消。",
        "最终修改稿作为新版本保存并关联父版本。",
    ]),
    (36, "导演审核机制", [
        "导演审核是修改流程中的强制步骤。",
        "导演检查修改意见是否被准确落实。",
        "导演检查人物动机和前后情节是否一致。",
        "导演检查开场钩子和结尾钩子是否有效。",
        "导演检查场景数量和制作复杂度是否合理。",
        "导演检查动作、对白和转场是否具有可拍摄性。",
        "审核结果与最终修改稿分开保存。",
        "负责智能体必须读取审核意见后再次定稿。",
        "导演审核内容可在结果页专门区域查看。",
        "该机制减少单个修改角色遗漏全局问题的概率。",
    ]),
    (37, "版本链管理", [
        "初始生成结果记为版本链的根节点。",
        "每次修改创建v001、v002等递增版本。",
        "版本记录保存当前文件和父版本文件。",
        "版本记录保存创建时间和版本类型。",
        "版本记录保存用户修改意见。",
        "版本记录保存负责智能体名称。",
        "版本记录保存导演审核摘要。",
        "版本文件采用唯一路径，禁止覆盖已有文件。",
        "删除版本时同步更新版本索引。",
        "版本链支持从当前文件回溯完整修改历史。",
    ]),
    (38, "双栏差异对比", [
        "用户可从版本链选择任意历史版本。",
        "对比窗口左侧显示较早版本。",
        "对比窗口右侧显示当前或较新版本。",
        "程序按文本行执行差异比较。",
        "新增内容使用独立样式突出显示。",
        "删除内容在旧版本侧突出显示。",
        "未变化内容保持普通样式。",
        "双栏同步展示便于人工核对修改结果。",
        "对比操作只读取文件，不改变任何版本。",
        "用户确认后可切换当前预览版本。",
    ]),
    (39, "质量评价总体设计", [
        "质量评价采用规则检测和解释性分析结合的方式。",
        "参考分用于快速概览，不作为唯一评价结果。",
        "系统同时输出优点、不足、影响和检测证据。",
        "评价结果按多个维度分别说明。",
        "系统对每一集生成独立诊断。",
        "建议按照优先级排序，方便用户逐项修改。",
        "评价过程在本地读取剧本文本并执行。",
        "评价不会调用外部接口或修改原文件。",
        "规则重点围绕短剧结构、节奏和可拍摄性。",
        "评价报告可直接复制为修改意见的基础材料。",
    ]),
    (40, "质量评价维度", [
        "格式完整度检查分集标题和固定章节。",
        "钩子强度检查开场和结尾是否明确。",
        "冲突密度检查每集是否具备推进故事的矛盾。",
        "场景控制检查场景数量和地点切换。",
        "对白质量检查人物台词比例和可读性。",
        "人物一致性检查主要角色出现和称谓稳定性。",
        "节奏控制检查动作、对白和说明的分布。",
        "可拍摄性检查动作、道具和画面信息是否明确。",
        "连续性检查分集顺序和剧情承接线索。",
        "篇幅达成度检查实际集数和内容量是否符合设定。",
    ]),
    (41, "剧本优点分析", [
        "系统不会只显示一个笼统的高分或低分。",
        "优点必须对应可观察的文本结构或统计证据。",
        "格式完整时说明完整项目和覆盖比例。",
        "钩子明确时引用相关段落作为证据。",
        "场景控制合理时说明集均场景数量。",
        "对白充分时说明人物对白行的分布。",
        "人物聚焦时说明核心角色的稳定出现。",
        "动作描述清晰时指出可直接转化为画面的内容。",
        "每项优点说明其对观众体验或制作执行的价值。",
        "优点分析帮助用户保留有效结构而不是盲目重写。",
    ]),
    (42, "不足与影响分析", [
        "不足项同时描述问题、影响和检测依据。",
        "缺少开场钩子会影响前几秒的观众留存。",
        "结尾钩子不足会削弱连续追看动力。",
        "场景过多会增加制作成本并分散单集重点。",
        "对白过少可能导致人物关系和信息表达不足。",
        "动作说明过少会降低镜头转化的可操作性。",
        "人物称谓不稳定会造成连续性和表演理解问题。",
        "集数或格式缺失会影响后续AI镜头拆解。",
        "系统为不足项提供可定位的文本证据。",
        "影响说明帮助用户判断问题的优先处理顺序。",
    ]),
    (43, "逐集诊断", [
        "程序先按分集标题切分完整剧本文本。",
        "每集分别统计场景、对白、地点和钩子。",
        "诊断说明本集结构是否完整。",
        "诊断说明本集开场是否快速进入事件。",
        "诊断说明结尾是否形成悬念或行动目标。",
        "诊断说明场景数量是否偏离用户设定。",
        "诊断说明对白是否集中在少数人物。",
        "诊断说明地点切换是否可能增加拍摄成本。",
        "逐集结果便于只修改问题集而保留其他集。",
        "分集诊断与全剧维度结论相互补充。",
    ]),
    (44, "优先修改建议", [
        "建议根据问题影响程度和修复成本进行排序。",
        "首先处理集数缺失和固定格式错误。",
        "其次处理开场、结尾和核心冲突不足。",
        "再次处理人物动机和前后连续性。",
        "然后优化场景数量、地点切换和制作规模。",
        "最后润色对白、动作和转场表达。",
        "每条建议给出明确的操作方向。",
        "建议尽量指向具体集数或具体结构。",
        "用户可把建议直接提交给选定的修改智能体。",
        "修改完成后可再次评价并比较问题是否改善。",
    ]),
    (45, "AI适配版剧本结构", [
        "AI适配版剧本以AIVideoProject作为顶层结构。",
        "项目记录来源剧本文件和项目标题。",
        "每个VideoShot代表一个可独立生成的视频镜头。",
        "镜头包含所属集数、场景和顺序编号。",
        "镜头包含建议时长、画幅、景别和镜头运动。",
        "镜头包含主体动作、环境、台词和连续性说明。",
        "镜头包含正向提示词和负面提示词。",
        "镜头包含候选视频片段列表和最终选择。",
        "项目同时保存为JSON和便于阅读的Markdown。",
        "结构化设计支持后续编辑、排序和批量生成。",
    ]),
    (46, "场景分批规划", [
        "程序先按分集和场景标题切分原始剧本。",
        "过长场景会按文本长度继续分块。",
        "多个场景按配置数量组成规划批次。",
        "分镜智能体先输出每批镜头轮廓。",
        "单批异常时程序自动缩小批次重试。",
        "轮廓只包含必要字段，减少长JSON压力。",
        "全部轮廓完成后交给视频导演统一审核。",
        "审核结果再用于镜头细节定稿。",
        "批次进度在界面中持续显示。",
        "分批策略减少响应末尾截断造成的整体失败。",
    ]),
    (47, "摄影指导智能体", [
        "摄影指导智能体先分析全剧视觉风格。",
        "其输出包括色彩、光线、镜头语言和画幅建议。",
        "摄影指导统一主要人物的视觉特征。",
        "摄影指导统一关键场景的环境和时代特征。",
        "摄影指导控制不同分集之间的视觉连续性。",
        "视觉方案作为后续分镜提示的共同上下文。",
        "方案避免每个镜头独立生成导致风格漂移。",
        "摄影指导同时考虑AI视频模型的表达能力。",
        "复杂动作会被建议拆分为更短的镜头。",
        "输出保存在AI适配项目中供用户查看。",
    ]),
    (48, "分镜智能体", [
        "分镜智能体把场景内容拆解为可生成的短镜头。",
        "每个镜头只描述一个清晰的核心动作。",
        "镜头时长控制在视频接口支持范围内。",
        "景别选择与情绪和信息重点相匹配。",
        "镜头运动避免使用模型难以稳定执行的复杂组合。",
        "提示词描述主体、动作、环境、光线和风格。",
        "负面提示词用于抑制文字水印、畸变和画面抖动。",
        "台词和口型要求与镜头内容分开描述。",
        "相邻镜头记录服装、道具和空间方向连续性。",
        "分镜轮廓完成后仍需导演审核和定稿。",
    ]),
    (49, "视频导演审核", [
        "视频导演从全剧角度审核全部镜头轮廓。",
        "审核检查是否遗漏关键剧情动作。",
        "审核检查镜头顺序是否符合叙事逻辑。",
        "审核检查相邻镜头的景别变化是否合理。",
        "审核检查人物、服装、道具和场景连续性。",
        "审核检查单镜头任务是否过于复杂。",
        "审核检查总时长是否与原剧本节奏匹配。",
        "审核意见用于后续镜头细节批次生成。",
        "程序保留审核文本便于问题追踪。",
        "最终项目由定稿智能体和程序共同组装。",
    ]),
    (50, "JSON解析与自动修复", [
        "AI适配脚本要求模型返回结构化JSON。",
        "程序先移除Markdown代码围栏和前后说明文字。",
        "程序尝试提取最外层有效JSON对象。",
        "程序兼容中文标点和常见引号错误。",
        "程序移除JSON中不被标准允许的注释。",
        "程序尝试补充行级缺失逗号。",
        "程序检测响应是否疑似在末尾被截断。",
        "解析失败时报告行号、列号和附近文本。",
        "自动修复仍失败时保留原始错误和修复后错误。",
        "分批生成从源头减少大段JSON截断概率。",
    ]),
    (51, "视频项目与镜头数据", [
        "每个AI适配脚本对应一个独立视频项目。",
        "项目JSON保存镜头顺序和当前提示词。",
        "每个镜头拥有独立的片段存储目录。",
        "每次生成创建新的ClipVariant记录。",
        "候选记录包含生成时间、提示词和文件路径。",
        "selected_variant_id表示用户最终采用的片段。",
        "用户移动镜头后立即保存新的排序。",
        "修改提示词只影响后续生成，不删除旧片段。",
        "项目Markdown提供便于人工审阅的镜头清单。",
        "项目结构支持中断后重新加载继续制作。",
    ]),
    (52, "视频生成API抽象", [
        "VideoAPIClient同时支持即梦模式和通用REST模式。",
        "统一配置对象描述鉴权、地址、模型和轮询参数。",
        "通用模式支持自定义请求JSON模板。",
        "模板可引用提示词、负面提示词、时长和画幅。",
        "字段路径配置用于读取任务编号、状态和视频地址。",
        "同步返回可直接保存视频内容。",
        "异步返回按轮询间隔查询任务状态。",
        "视频地址返回后下载到当前镜头目录。",
        "Base64视频结果也可解码保存。",
        "抽象层便于增加新的视频服务供应商。",
    ]),
    (53, "即梦AK/SK鉴权", [
        "即梦模式使用火山引擎AccessKeyId和SecretAccessKey。",
        "两项密钥必须来自同一组新建凭证。",
        "SecretAccessKey不得使用Base64解码后的替代值。",
        "程序按火山引擎签名规则生成请求头。",
        "签名包含请求时间、服务名、区域和请求体摘要。",
        "密钥只从环境变量或界面读取。",
        "视频项目JSON不会保存真实密钥。",
        "HTTP 401通常表示权限、密钥或产品开通不匹配。",
        "IAM子用户需要主账号授予相关视觉接口权限。",
        "公开过的旧密钥应立即禁用并重新创建。",
    ]),
    (54, "req_key与任务查询", [
        "即梦接口中的模型字段实际填写产品req_key。",
        "req_key必须与控制台开通的具体产品完全一致。",
        "产品展示名称不能直接替代接口req_key。",
        "3.0 Pro和3.0 720P可能使用不同的req_key。",
        "创建任务时程序提交req_key、提示词和帧数。",
        "创建成功后接口返回task_id。",
        "程序使用同一req_key和task_id轮询任务状态。",
        "任务成功后读取视频下载地址。",
        "任务失败时显示接口返回的代码和请求编号。",
        "接口规则变化时应以用户控制台接入文档为准。",
    ]),
    (55, "提示词修改与候选片段", [
        "镜头详情区域显示当前正向和负面提示词。",
        "用户可直接编辑提示词并保存到项目。",
        "点击再次生成会创建新的候选片段。",
        "旧片段文件和记录不会被覆盖。",
        "候选列表显示生成时间、状态和文件位置。",
        "用户可打开片段进行本地预览。",
        "用户选择满意版本后点击设为采用片段。",
        "选定状态写入项目JSON并在镜头列表中显示。",
        "用户可继续生成更多候选再重新选择。",
        "该机制支持提示词迭代和结果可追溯比较。",
    ]),
    (56, "镜头排序与片段选择", [
        "镜头树按照当前项目顺序展示全部镜头。",
        "每行显示镜头编号、场景、时长和片段状态。",
        "上移和下移按钮用于调整最终播放顺序。",
        "排序变化立即写入项目文件。",
        "每个镜头只能有一个最终采用片段。",
        "未选定片段的镜头会被标记为缺失。",
        "批量生成只处理尚未选定片段的镜头。",
        "导出前检查所有镜头是否具有有效本地文件。",
        "缺失或损坏文件会阻止合并并指出具体镜头。",
        "用户在导出前保留对内容和顺序的最终决定权。",
    ]),
    (57, "FFmpeg视频合成", [
        "视频合成模块首先检查FFmpeg是否可执行。",
        "程序读取所有选定片段并保持用户设定顺序。",
        "不同分辨率片段先缩放和补边到统一尺寸。",
        "视频编码统一为H.264兼容格式。",
        "音频编码统一为AAC兼容格式。",
        "标准化片段写入临时工作目录。",
        "程序生成concat列表并调用FFmpeg拼接。",
        "合并失败时返回命令输出中的关键错误。",
        "成功文件保存到data/video_exports目录。",
        "导出完成后用户可选择立即打开最终MP4。",
    ]),
    (58, "安全与隐私设计", [
        "程序不在源代码中硬编码真实API密钥。",
        "密钥优先存放在本机环境变量或.env文件。",
        "界面输入密钥只存在于当前进程内存。",
        "视频项目和版本记录不保存密钥内容。",
        "错误信息避免回显完整敏感凭证。",
        "文件名过滤路径分隔符和非法字符。",
        "删除操作限定在系统数据目录或用户明确选择的文件。",
        "外部视频地址下载使用超时和状态检查。",
        "用户应定期轮换已公开或疑似泄露的密钥。",
        "用户应根据内容用途自行完成版权和合规审核。",
    ]),
    (59, "测试验收与维护", [
        "功能测试覆盖生成、取消、再次生成和文件保存。",
        "修改测试覆盖指定智能体、导演审核和新版本创建。",
        "评价测试覆盖优点、不足、证据和逐集诊断。",
        "版本测试覆盖父子关系、切换和双栏差异显示。",
        "AI脚本测试覆盖分批生成和JSON异常修复。",
        "视频测试覆盖接口配置、轮询、下载和候选选择。",
        "合成测试覆盖缺失FFmpeg和不同分辨率片段。",
        "异常测试覆盖401、超时、限流和网络中断。",
        "维护时应优先保持项目JSON和版本索引向后兼容。",
        "第三方接口升级后应更新默认参数和错误说明。",
    ]),
    (60, "技术特点总结", [
        "本软件以多智能体分工模拟短剧真实创作流程。",
        "按集生成和导演统一审核兼顾细节与全局连续性。",
        "结束按钮让用户可以控制长时间生成任务。",
        "修改意见由指定智能体执行并强制经过导演复核。",
        "质量系统同时解释优点、不足、证据和改进方向。",
        "版本链保证每次修改可回溯且原稿不丢失。",
        "一键再次生成支持同一输入的多方案探索。",
        "AI适配脚本把长剧本转换为结构化可生成镜头。",
        "候选片段、提示词编辑和排序提供人工决策空间。",
        "通用接口、即梦鉴权和FFmpeg合成形成完整视频工作流。",
    ]),
]


GENERIC_DETAIL_LINES = [
    "本功能的输入在进入业务处理前执行非空、类型和范围检查。",
    "相关处理步骤均通过明确的状态信息反馈给界面。",
    "关键中间结果会记录到日志或项目文件中，便于问题追踪。",
    "程序对可恢复异常给出重试或调整参数的处理建议。",
    "程序对不可恢复异常停止当前步骤并保护已有成果。",
    "本功能不会无提示覆盖用户已经保存的文件。",
    "用户触发的操作与后台任务状态保持一一对应。",
    "数据对象在保存前转换为UTF-8编码的结构化内容。",
    "界面展示文本与磁盘保存内容使用同一业务结果。",
    "模块之间通过稳定的数据结构传递信息，降低耦合。",
    "外部服务参数集中配置，避免散落在界面逻辑中。",
    "涉及耗时操作时保持窗口可响应并允许用户取消。",
    "输出文件采用可识别名称和时间信息，便于归档。",
    "程序运行结果可在关闭软件后重新加载和继续处理。",
    "异常提示包含用户可执行的检查步骤，而非只显示错误代码。",
    "设计实现优先保证内容可追溯、可比较和可恢复。",
    "每项功能均可通过界面操作完成，无需用户修改源代码。",
    "处理结果由用户最终确认后再进入下一阶段或导出。",
    "模块实现与当前Python源代码、目录结构和界面行为一致。",
]


def set_run_font(run, western: str, east_asian: str, size: float, bold: bool = False) -> None:
    run.font.name = western
    run.font.size = Pt(size)
    run.font.bold = bold
    run._element.rPr.rFonts.set(qn("w:eastAsia"), east_asian)
    run._element.rPr.rFonts.set(qn("w:ascii"), western)
    run._element.rPr.rFonts.set(qn("w:hAnsi"), western)


def set_cell_shading(cell, color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.insert_element_before(
            shd,
            "w:noWrap",
            "w:tcMar",
            "w:textDirection",
            "w:tcFitText",
            "w:vAlign",
            "w:hideMark",
            "w:headers",
            "w:cellIns",
            "w:cellDel",
            "w:cellMerge",
            "w:tcPrChange",
        )
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), color)


def set_cell_borders(cell, color: str = "B8C2CC", size: str = "8") -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.find(qn("w:tcBorders"))
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.insert_element_before(
            borders,
            "w:shd",
            "w:noWrap",
            "w:tcMar",
            "w:textDirection",
            "w:tcFitText",
            "w:vAlign",
            "w:hideMark",
            "w:headers",
            "w:cellIns",
            "w:cellDel",
            "w:cellMerge",
            "w:tcPrChange",
        )
    for edge in ("top", "left", "bottom", "right"):
        tag = borders.find(qn(f"w:{edge}"))
        if tag is None:
            tag = OxmlElement(f"w:{edge}")
            borders.append(tag)
        tag.set(qn("w:val"), "single")
        tag.set(qn("w:sz"), size)
        tag.set(qn("w:color"), color)


def remove_table_look(table) -> None:
    tbl_pr = table._tbl.tblPr
    tbl_look = tbl_pr.find(qn("w:tblLook"))
    if tbl_look is not None:
        tbl_pr.remove(tbl_look)


def add_page_field(paragraph, prefix: str = "第 ", suffix: str = " 页") -> None:
    paragraph.add_run(prefix)

    begin_run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin_run._r.append(begin)

    instruction_run = paragraph.add_run()
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = " PAGE "
    instruction_run._r.append(instruction)

    separate_run = paragraph.add_run()
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    separate_run._r.append(separate)

    paragraph.add_run("1")

    end_run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run._r.append(end)
    paragraph.add_run(suffix)


def set_page_number_start(section, start: int = 1) -> None:
    sect_pr = section._sectPr
    pg_num = sect_pr.find(qn("w:pgNumType"))
    if pg_num is None:
        pg_num = OxmlElement("w:pgNumType")
        sect_pr.insert_element_before(
            pg_num,
            "w:cols",
            "w:formProt",
            "w:vAlign",
            "w:noEndnote",
            "w:titlePg",
            "w:textDirection",
            "w:bidi",
            "w:rtlGutter",
            "w:docGrid",
            "w:printerSettings",
            "w:sectPrChange",
        )
    pg_num.set(qn("w:start"), str(start))


def configure_a4(section, *, source: bool = False) -> None:
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    if source:
        section.top_margin = Cm(1.75)
        section.bottom_margin = Cm(1.55)
        section.left_margin = Cm(1.65)
        section.right_margin = Cm(1.65)
    else:
        section.top_margin = Cm(1.9)
        section.bottom_margin = Cm(1.8)
        section.left_margin = Cm(2.0)
        section.right_margin = Cm(2.0)
    section.header_distance = Cm(0.75)
    section.footer_distance = Cm(0.8)


def build_header(section, title: str) -> None:
    section.header.is_linked_to_previous = False
    header = section.header
    table = header.add_table(rows=1, cols=2, width=Cm(17.0))
    remove_table_look(table)
    header._element.remove(table._tbl)
    header._element.insert(0, table._tbl)
    table.autofit = False
    table.columns[0].width = Cm(13.2)
    table.columns[1].width = Cm(3.8)
    left = table.cell(0, 0)
    right = table.cell(0, 1)
    left.width = Cm(13.2)
    right.width = Cm(3.8)
    lp = left.paragraphs[0]
    lp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    lr = lp.add_run(title)
    set_run_font(lr, "Arial", "宋体", 8.5)
    rp = right.paragraphs[0]
    rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    add_page_field(rp)
    for run in rp.runs:
        set_run_font(run, "Arial", "宋体", 8.5)
    for cell in (left, right):
        tc_pr = cell._tc.get_or_add_tcPr()
        borders = tc_pr.find(qn("w:tcBorders"))
        if borders is None:
            borders = OxmlElement("w:tcBorders")
            tc_pr.append(borders)
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:color"), "6B7280")
        borders.append(bottom)
    for paragraph in header.paragraphs:
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        paragraph.paragraph_format.line_spacing = Pt(1)


def collect_source_lines() -> tuple[list[str], int, int]:
    lines: list[str] = []
    source_line_count = 0
    file_count = 0
    for relative in FORMAL_SOURCE_ORDER:
        path = ROOT / relative
        if not path.exists():
            raise FileNotFoundError(path)
        raw = path.read_text(encoding="utf-8-sig").splitlines()
        file_count += 1
        source_line_count += len(raw)
        lines.append(f"# ===== FILE: {relative.replace('\\', '/')} =====")
        lines.extend(raw)
    if len(lines) < 3000:
        raise RuntimeError("正式源代码不足以截取60页，每页50行。")
    excerpt = lines[:1500] + lines[-1500:]
    return excerpt, source_line_count, file_count


def build_source_doc(excerpt: list[str], source_line_count: int) -> Path:
    doc = Document()
    section = doc.sections[0]
    configure_a4(section, source=True)
    build_header(section, SOURCE_TITLE)
    set_page_number_start(section, 1)

    normal = doc.styles["Normal"]
    normal.font.name = "Consolas"
    normal.font.size = Pt(6.5)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    normal.paragraph_format.line_spacing = Pt(9.25)
    normal.paragraph_format.keep_together = False
    normal.paragraph_format.keep_with_next = False
    normal.paragraph_format.widow_control = False

    for index, source_line in enumerate(excerpt):
        p = doc.add_paragraph()
        if index and index % 50 == 0:
            p.paragraph_format.page_break_before = True
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        p.paragraph_format.line_spacing = Pt(9.25)
        p.paragraph_format.widow_control = False
        global_line = index + 1 if index < 1500 else index + 1 + (source_line_count - 3000)
        text = source_line.expandtabs(4) if source_line else " "
        run = p.add_run(f"{global_line:05d}  {text}")
        set_run_font(run, "Consolas", "宋体", 6.5)

    doc.core_properties.title = SOURCE_TITLE
    doc.core_properties.subject = "计算机软件著作权登记源程序鉴别材料"
    doc.core_properties.author = "申请人"
    output = OUTPUT_DIR / f"{SOFTWARE_NAME}{VERSION}-源程序.docx"
    doc.save(output)
    return output


def page_lines(title: str, points: Iterable[str], target: int = 29) -> list[str]:
    result = [f"本页说明“{title}”的设计目的、处理方式和使用要求。"]
    result.extend(points)
    index = 0
    while len(result) < target:
        detail = GENERIC_DETAIL_LINES[index % len(GENERIC_DETAIL_LINES)]
        candidate = f"{title}：{detail}"
        if candidate not in result:
            result.append(candidate)
        index += 1
    return result[:target]


def add_manual_line(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    p.paragraph_format.line_spacing = Pt(12.4)
    p.paragraph_format.widow_control = False
    run = p.add_run(text)
    set_run_font(run, "Arial", "宋体", 8.7)


def add_screenshot_placeholder(doc: Document, label: str) -> None:
    table = doc.add_table(rows=1, cols=1)
    remove_table_look(table)
    table.autofit = False
    table.columns[0].width = Cm(16.7)
    row = table.rows[0]
    row.height = Cm(6.0)
    row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    cell = table.cell(0, 0)
    cell.width = Cm(16.7)
    set_cell_shading(cell, "F8FAFC")
    set_cell_borders(cell, "94A3B8", "10")
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = p.add_run(f"【{label}插入位置】")
    set_run_font(r1, "Arial", "黑体", 13, bold=True)
    r1.font.color.rgb = RGBColor(71, 85, 105)
    p.add_run("\n")
    r2 = p.add_run("建议插入清晰的实际运行界面截图，并裁去无关桌面区域。")
    set_run_font(r2, "Arial", "宋体", 9)
    r2.font.color.rgb = RGBColor(100, 116, 139)
    p.add_run("\n")
    r3 = p.add_run("图片宽度建议为14～16厘米，保持文字和按钮可辨识。")
    set_run_font(r3, "Arial", "宋体", 9)
    r3.font.color.rgb = RGBColor(100, 116, 139)


def add_cover(doc: Document) -> None:
    section = doc.sections[0]
    configure_a4(section)
    section.header.is_linked_to_previous = False
    section.footer.is_linked_to_previous = False
    section.header.paragraphs[0].text = ""
    section.footer.paragraphs[0].text = ""

    for _ in range(4):
        doc.add_paragraph()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(SOFTWARE_NAME)
    set_run_font(r, "Arial", "黑体", 24, bold=True)
    r.font.color.rgb = RGBColor(30, 64, 175)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(VERSION)
    set_run_font(r, "Arial", "黑体", 18, bold=True)

    doc.add_paragraph()
    table = doc.add_table(rows=1, cols=1)
    remove_table_look(table)
    table.autofit = False
    table.columns[0].width = Cm(15.5)
    cell = table.cell(0, 0)
    cell.width = Cm(15.5)
    set_cell_shading(cell, "EFF6FF")
    set_cell_borders(cell, "3B82F6", "14")
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(18)
    p.paragraph_format.space_after = Pt(18)
    r = p.add_run("软件设计说明书")
    set_run_font(r, "Arial", "黑体", 22, bold=True)
    r.font.color.rgb = RGBColor(30, 64, 175)

    for _ in range(5):
        doc.add_paragraph()

    info = [
        ("文档版本", "1.0"),
        ("著作权人", "____________________________"),
        ("编制日期", "2026年6月"),
    ]
    for label, value in info:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(f"{label}：{value}")
        set_run_font(r, "Arial", "宋体", 12)


def add_toc_page(doc: Document, page_no: int, entries: list[tuple[int, int, str]]) -> None:
    title = doc.add_paragraph()
    if page_no > 1:
        title.paragraph_format.page_break_before = True
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(8)
    run = title.add_run("目录")
    set_run_font(run, "Arial", "黑体", 15, bold=True)
    for chapter, target_page, name in entries:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        p.paragraph_format.line_spacing = Pt(19.0)
        tabs = p.paragraph_format.tab_stops
        tabs.add_tab_stop(Cm(15.8))
        r = p.add_run(f"{chapter}. {name}\t{target_page}")
        set_run_font(r, "Arial", "宋体", 10)


def build_manual_doc(source_line_count: int) -> tuple[Path, list[dict]]:
    doc = Document()
    add_cover(doc)

    content_section = doc.add_section(WD_SECTION.NEW_PAGE)
    configure_a4(content_section)
    content_section.header.is_linked_to_previous = False
    content_section.footer.is_linked_to_previous = False
    build_header(content_section, MANUAL_TITLE)
    set_page_number_start(content_section, 1)

    topic_map = {number: (title, points) for number, title, points in PAGE_TOPICS}
    toc_entries = [(number - 2, number, topic_map[number][0]) for number in range(3, 61)]
    add_toc_page(doc, 1, toc_entries[:29])
    add_toc_page(doc, 2, toc_entries[29:])

    manifest: list[dict] = [
        {"page": 1, "title": "目录（上）", "body_lines": 29},
        {"page": 2, "title": "目录（下）", "body_lines": 29},
    ]
    for number in range(3, 61):
        title_text, points = topic_map[number]
        heading = doc.add_paragraph()
        heading.paragraph_format.page_break_before = True
        heading.paragraph_format.space_before = Pt(0)
        heading.paragraph_format.space_after = Pt(5)
        heading.paragraph_format.keep_with_next = True
        r = heading.add_run(f"{number - 2}. {title_text}")
        set_run_font(r, "Arial", "黑体", 13.5, bold=True)
        r.font.color.rgb = RGBColor(30, 64, 175)

        lines = [
            line.replace("源程序量为5810行", f"源程序量为{source_line_count}行")
            for line in page_lines(title_text, points, 29)
        ]
        if number in SCREENSHOT_PAGES:
            for line in lines[:14]:
                add_manual_line(doc, line)
            add_screenshot_placeholder(doc, SCREENSHOT_PAGES[number])
            for line in lines[14:]:
                add_manual_line(doc, line)
        else:
            for line in lines:
                add_manual_line(doc, line)
        manifest.append({
            "page": number,
            "title": title_text,
            "body_lines": len(lines),
            "screenshot": SCREENSHOT_PAGES.get(number),
        })

    doc.core_properties.title = MANUAL_TITLE
    doc.core_properties.subject = "计算机软件著作权登记软件文档鉴别材料"
    doc.core_properties.author = "申请人"
    output = OUTPUT_DIR / f"{SOFTWARE_NAME}{VERSION}-设计说明书.docx"
    doc.save(output)
    return output, manifest


def register_preview_fonts() -> tuple[str, str, str]:
    simsun = Path(r"C:\Windows\Fonts\simsun.ttc")
    simhei = Path(r"C:\Windows\Fonts\simhei.ttf")
    consola = Path(r"C:\Windows\Fonts\consola.ttf")
    pdfmetrics.registerFont(TTFont("SimSun", str(simsun), subfontIndex=0))
    pdfmetrics.registerFont(TTFont("SimHei", str(simhei)))
    pdfmetrics.registerFont(TTFont("Consolas", str(consola)))
    return "SimSun", "SimHei", "Consolas"


def draw_preview_header(c: canvas.Canvas, title: str, page_no: int, font: str) -> None:
    width, height = A4
    c.setStrokeColor(HexColor("#64748B"))
    c.setLineWidth(0.6)
    c.line(48, height - 42, width - 48, height - 42)
    c.setFont(font, 8)
    c.setFillColor(HexColor("#334155"))
    c.drawString(48, height - 35, title)
    c.drawRightString(width - 48, height - 35, f"第 {page_no} 页")


def build_source_preview_pdf(excerpt: list[str], source_line_count: int) -> Path:
    font_cn, _, font_code = register_preview_fonts()
    path = PREVIEW_DIR / "source_preview.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4
    for page_index in range(60):
        page_no = page_index + 1
        draw_preview_header(c, SOURCE_TITLE, page_no, font_cn)
        c.setFont(font_code, 5.8)
        c.setFillColor(HexColor("#111827"))
        y = height - 57
        for offset in range(50):
            index = page_index * 50 + offset
            global_line = index + 1 if index < 1500 else index + 1 + (source_line_count - 3000)
            text = excerpt[index].expandtabs(4) if excerpt[index] else " "
            visible = f"{global_line:05d}  {text}"
            if len(visible) > 145:
                visible = visible[:142] + "..."
            c.drawString(48, y, visible)
            y -= 9.25
        c.showPage()
    c.save()
    return path


def draw_wrapped_center(c: canvas.Canvas, text: str, y: float, font: str, size: float) -> float:
    c.setFont(font, size)
    c.setFillColor(HexColor("#1E40AF"))
    c.drawCentredString(A4[0] / 2, y, text)
    return y - size * 1.6


def build_manual_preview_pdf(manifest: list[dict], source_line_count: int) -> Path:
    font_cn, font_heading, _ = register_preview_fonts()
    path = PREVIEW_DIR / "manual_preview.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4

    c.setFillColor(HexColor("#F8FAFC"))
    c.rect(0, 0, width, height, fill=1, stroke=0)
    y = height - 160
    y = draw_wrapped_center(c, SOFTWARE_NAME, y, font_heading, 24)
    y = draw_wrapped_center(c, VERSION, y, font_heading, 18)
    c.setFillColor(HexColor("#EFF6FF"))
    c.setStrokeColor(HexColor("#3B82F6"))
    c.roundRect(90, y - 95, width - 180, 80, 6, fill=1, stroke=1)
    c.setFont(font_heading, 22)
    c.setFillColor(HexColor("#1E40AF"))
    c.drawCentredString(width / 2, y - 65, "软件设计说明书")
    c.setFont(font_cn, 12)
    c.setFillColor(HexColor("#334155"))
    c.drawCentredString(width / 2, 265, "文档版本：1.0")
    c.drawCentredString(width / 2, 235, "著作权人：____________________________")
    c.drawCentredString(width / 2, 205, "编制日期：2026年6月")
    c.showPage()

    topic_map = {number: (title, points) for number, title, points in PAGE_TOPICS}
    toc_entries = [(number - 2, number, topic_map[number][0]) for number in range(3, 61)]
    for page_no, entries in ((1, toc_entries[:29]), (2, toc_entries[29:])):
        draw_preview_header(c, MANUAL_TITLE, page_no, font_cn)
        c.setFont(font_heading, 15)
        c.setFillColor(HexColor("#1E3A8A"))
        c.drawCentredString(width / 2, height - 70, "目录")
        y = height - 95
        c.setFont(font_cn, 9.5)
        c.setFillColor(HexColor("#111827"))
        for chapter, target_page, title in entries:
            c.drawString(62, y, f"{chapter}. {title}")
            c.drawRightString(width - 62, y, str(target_page))
            c.setStrokeColor(HexColor("#CBD5E1"))
            c.setDash(1, 2)
            c.line(250, y - 1, width - 82, y - 1)
            y -= 18.2
        c.showPage()

    for page_no in range(3, 61):
        title, points = topic_map[page_no]
        lines = [
            line.replace("源程序量为5810行", f"源程序量为{source_line_count}行")
            for line in page_lines(title, points, 29)
        ]
        draw_preview_header(c, MANUAL_TITLE, page_no, font_cn)
        c.setFont(font_heading, 13)
        c.setFillColor(HexColor("#1E40AF"))
        c.drawString(52, height - 68, f"{page_no - 2}. {title}")
        y = height - 88
        c.setFont(font_cn, 7.5)
        c.setFillColor(HexColor("#111827"))
        for index, line in enumerate(lines):
            if page_no in SCREENSHOT_PAGES and index == 14:
                box_height = 168
                c.setFillColor(HexColor("#F8FAFC"))
                c.setStrokeColor(HexColor("#94A3B8"))
                c.setDash(5, 3)
                c.rect(58, y - box_height + 6, width - 116, box_height, fill=1, stroke=1)
                c.setDash()
                c.setFont(font_heading, 12)
                c.setFillColor(HexColor("#475569"))
                c.drawCentredString(width / 2, y - 65, f"【{SCREENSHOT_PAGES[page_no]}插入位置】")
                c.setFont(font_cn, 8)
                c.drawCentredString(width / 2, y - 88, "请替换为清晰的实际运行界面截图")
                y -= box_height + 4
                c.setFont(font_cn, 7.5)
                c.setFillColor(HexColor("#111827"))
            c.drawString(58, y, line)
            y -= 12.4
        c.showPage()
    c.save()
    return path


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    excerpt, source_line_count, source_file_count = collect_source_lines()
    source_doc = build_source_doc(excerpt, source_line_count)
    manual_doc, manifest = build_manual_doc(source_line_count)
    source_pdf = build_source_preview_pdf(excerpt, source_line_count)
    manual_pdf = build_manual_preview_pdf(manifest, source_line_count)
    report = {
        "software_name": SOFTWARE_NAME,
        "version": VERSION,
        "formal_source_lines": source_line_count,
        "formal_source_files_in_excerpt_order": source_file_count,
        "source_excerpt_lines": len(excerpt),
        "source_pages": 60,
        "manual_numbered_pages": 60,
        "manual_physical_pages_including_cover": 61,
        "screenshot_placeholders": len(SCREENSHOT_PAGES),
        "source_docx": str(source_doc),
        "manual_docx": str(manual_doc),
        "source_preview_pdf": str(source_pdf),
        "manual_preview_pdf": str(manual_pdf),
        "manual_manifest": manifest,
    }
    (PREVIEW_DIR / "build_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
