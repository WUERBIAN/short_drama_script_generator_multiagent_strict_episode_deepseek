# 短剧剧本生成系统 - DeepSeek 多智能体严格格式版

本版本保留多智能体协作结构，同时将图形界面简化为 4 个核心功能：

1. 生成短剧剧本
2. 查看生成日志
3. 查看剧本结果，并导出/下载生成好的剧本
4. 删除生成出的剧本/日志信息

新增交互能力：

- 生成或修改过程中可点击“结束当前生成 / 修改”，停止当前流式响应并取消后续智能体调用。
- 可对选中的成品剧本填写修改意见，并指定制片人、编剧策划、编剧团队或定稿智能体负责修改。
- 修改稿会自动进入“指定智能体修改 → 导演审核 → 指定智能体按审核定稿”的三轮流程。
- 结果页提供剧本质量详细分析：除参考分外，还会列出明确优点、不足与影响、检测证据、逐维度说明、逐集诊断和优先修改建议。
- “一键再次生成”会沿用上一次完整输入；输入会保存在 `data/last_generation.json`，重启界面后仍可使用。
- 每次修改都会另存为递增版本（如 `v001`、`v002`），原版本不会被覆盖。版本记录包含父版本、修改意见、负责智能体和导演审核，可在结果页选择任意历史版本进行双栏高亮对比。
- 新增“AI视频生成”工作流：摄影指导、分镜、导演审核和定稿智能体会把成品剧本拆成AI视频镜头；每个镜头都包含时长、景别、镜头运动、动作、台词、连续性、正向提示词和负面提示词。
- AI分镜采用“场景分批规划 → 导演统一审核 → 镜头分批定稿 → 程序组装”的流程，避免长JSON在末尾被截断；单批异常时会自动缩小批次重试。
- 视频页支持配置通用REST视频生成API，逐镜头生成或批量补齐片段。修改提示词再次生成时，旧片段会保留为候选版本，由用户决定是否替换。
- 所有镜头可调整顺序并选择最终采用片段，完成后使用本机 `ffmpeg` 合并导出一个MP4视频。

## 多智能体调用流程

生成时不再一次性完成全部内容，而是采用：

```text
制片人智能体：1 次 API 调用
编剧策划智能体：1 次 API 调用
编剧团队智能体：按集生成，每集 1 次 API 调用
导演审核智能体：1 次 API 调用，统一审核全部剧本
定稿智能体：1 次 API 调用，整合全部结果
```

如果设置 5 集，总调用次数为：

```text
1 + 1 + 5 + 1 + 1 = 9 次 API 调用
```

GUI 会实时显示每一次 API 调用的进度。

## 严格剧本格式

每一集必须按如下结构输出：

```text
# 第X集《本集标题》

## 本集信息
- 本集时长
- 本集核心冲突
- 开场5秒钩子
- 结尾钩子

## 场景1：内/外. 地点 - 时间
- 出场人物
- 场景目标
- 画面说明

【动作】
人物动作、表情、走位、道具和画面内容。

人物A：（语气/动作）完整对白。
人物B：（语气/动作）完整对白。

【转场】进入下一场的方式。
```

GUI 中可以设置：

- 每集最低字数
- 每集场景数
- 生成详细程度

## 运行方法

```bash
cd short_drama_script_generator_multiagent_strict_episode_deepseek
python -m pip install -r requirements.txt
copy .env.example .env
python run_gui.py
```

然后在 `.env` 文件中填写：

```env
DEEPSEEK_API_KEY=sk-你的DeepSeekKey
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash
MAX_TOKENS=12000
REQUEST_TIMEOUT=180
AI_VIDEO_SCENE_BATCH_SIZE=2
AI_VIDEO_SHOT_BATCH_SIZE=4
AI_VIDEO_BATCH_MAX_TOKENS=7000
```

也可以不写 `.env`，直接在图形界面顶部填写 DeepSeek API Key。

## 重要说明

- 本版本没有本地模拟输出。
- 没有 DeepSeek API Key 时无法生成剧本。
- 生成时使用后台线程调用 API，界面不会因为等待接口返回而卡死。
- 普通剧本生成较长时，可适当调大 `MAX_TOKENS` 和 `REQUEST_TIMEOUT`；AI适配版剧本会自动分批生成，一般不需要单纯依赖增大输出长度。
- 如果生成 10 集以上，API 调用次数和耗时会明显增加。

## 文件保存位置

```text
data/scripts/  # 生成的剧本
data/logs/     # 生成日志
data/ai_scripts/       # AI适配版分镜剧本（JSON + Markdown）
data/video_projects/   # 各镜头的视频片段及候选版本
data/video_exports/    # 最终合并视频
```

## 视频API配置

视频页现在支持“即梦AI（火山引擎AK/SK）”和通用REST两种模式。

即梦AI 3.0 Pro 填写方式：

- 接口类型：`即梦AI（火山引擎AK/SK）`
- AccessKeyId：填写火山引擎控制台新建的 AccessKeyId
- SecretAccessKey：填写与其配套的 SecretAccessKey
- 创建地址：`https://visual.volcengineapi.com`
- 模型：`jimeng_ti2v_v30_pro`
- 状态查询地址模板：留空
- API高级设置：即梦模式无需修改

即梦3.0 Pro官方只支持5秒或10秒。程序会把1至5秒映射为5秒（121帧），6至15秒映射为10秒（241帧）。
密钥只从环境变量或界面读取，不会写入视频项目文件。建议在 `.env` 中使用
`JIMENG_ACCESS_KEY_ID` 和 `JIMENG_SECRET_ACCESS_KEY`，不要把真实密钥提交到版本库。

若返回 `HTTP 401 / code 50400 / Access Denied`，表示火山引擎拒绝了访问。请禁用已经公开的旧密钥，
从“访问控制 > 密钥管理”新建同一组AK/SK，并确认账号已开通即梦AI视频生成3.0 Pro；IAM子用户还需要
主账号授予即梦AI或视觉智能相关API调用权限。

模型输入框填写的是接口文档中的 `req_key`，不是产品展示名称。`jimeng_ti2v_v30_pro` 仅适用于
“视频生成3.0 Pro”；如果控制台开通的是“视频生成3.0 720P/1080P”，必须从对应产品的登录后接入文档
复制其 `req_key`，否则会返回 `50400 Access Denied`。

通用REST模式：

- 创建地址：提交视频生成任务的完整URL。
- 状态查询地址：异步任务查询URL，可使用 `{task_id}`。
- 请求模板：JSON格式，可使用 `{model}`、`{prompt}`、`{negative_prompt}`、`{duration}`、`{aspect_ratio}`。
- 字段路径：可在“API高级设置”中配置任务ID、状态、视频URL或Base64结果所在字段。

API Key 只从环境变量或界面读取，不会写入视频项目文件。
