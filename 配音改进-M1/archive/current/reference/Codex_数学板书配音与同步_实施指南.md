# 给 Codex 的执行任务：为现有逐笔画板书引擎增加自然数学口读与配音同步

版本：2026-11-25。交付性质：服务器增量开发任务书，含可直接生成的 `SKILL.md` 内容、接口契约、样例数据、实测记录与验收要求。

## 0. 先读这段：当前工程状态与本次目标

用户已在服务器基本解决汉字与数学对象的逐笔画书写。请先检查现有代码、`AGENTS.md`、Skill、Board IR、数学结构、笔画对象 ID、调度器和渲染入口，在已有系统上增加配音能力。**本任务的主线是自然数学口读和音画同步；复用已完成的笔画引擎。**

继续保留三类输入：图片/PDF、LaTeX/Markdown、纯文本。它们继续汇入现有统一内容 IR；配音层读取已经确认的数学内容，不额外建立一套彼此不一致的 OCR/公式真值。

首期模式设为 `read_only`：把已有板书按中文课堂习惯读出来，允许等价口语化、省略没有必要念出的符号名称，但不新增证明、解释、例题、结论。用户明确要求：

- `f(x)` 读“f x”，无需念“左括号、右括号”；括号仍完整书写。
- `f'(x)` 默认读“f 撇 x”；撇号是必须读出的数学信息。
- 朗读节奏应参与书写时间安排，产生边写边读的效果。

先完成可运行的真实音频与笔画同步，再完善界面。已有明确要求与已确认内容不要反复询问；仅对会改变数学含义、未确定的读法或缺失的服务配置集中提问。

## 1. 本次样例已实现的内容及边界

### 1.1 三个视频

| 文件 | 时长 | 实际画面与同步方式 |
|---|---:|---|
| `01_累次积分公式_自然口读配音.mp4` | 152.12 秒 | 原图1、2；31个口语短语；按真实音频时长重新显现原图内容 |
| `02_累次积分例题_自然口读配音.mp4` | 138.60 秒 | 原图3、4；26个口语短语；公式、解法、换序、结果保持原文 |
| `03_数学口读_真实笔画同步测试.mp4` | 16.20 秒 | `f(x)`、`f'(x)`、`52/15`、根号下 `x+1`；28条人工中心线笔画 |

所有视频为 1920×1080、25 fps、H.264/AAC，使用标准中文合成声线，并在画面标注 AI 合成语音。

**两段主样例是配音与短语同步验证。** 当前聊天取得的是原图和旧版逐行显现素材，没有接入用户远程服务器的新笔画代码，因此主样例的 `visual_backend` 明确是 `source_region_reveal`，不得把它们描述为已验证服务器上的整页 Phase C 集成。服务器实施时应将这些短语与源公式映射到已有 stroke groups，并用原有引擎重新渲染。

第三个短片才是本轮实际完成的数学中心线笔画配音集成：`f'(x)` 的撇号具有独立对象 ID，使用服务返回的“撇”时间边界；分数和根式按整体数学短语同步。不朗读的括号仍有明确的书写时间。

### 1.2 实际语音数据

- 客户端：`edge-tts==7.3.1`；声线：`zh-CN-XiaoxiaoNeural`；语速：`-8%`。
- 两个主样例共57段；原始 PCM 总时长269.664秒；585个服务返回边界事件。
- 四个诊断短语原始语音共9.000秒；14个边界事件。
- 音频为24000Hz、16-bit、单声道；主样例最高峰值约−2.317 dBFS，无削波。
- 语段之间与页面末尾添加了明确的静音，因此成片总时长大于原始配音总时长。
- 57段均完成输入文本与边界文本的规范化一致性检查；这属于元数据核查，不等于独立听审。

### 1.3 一个真正测到的同步点

第三个短片中，“撇”的服务时间范围为全片4.538833–4.824166秒。解码后的4.52秒帧中，目标撇号区域尚无墨迹；4.56秒帧已有墨迹。第一可见帧相对服务边界偏移约21.167毫秒，低于25fps的一帧40毫秒。

这个结果证明**代码调度与编码后视频帧相对于服务时间戳的对应关系**。它不等于人工标定的真实音素起点，也不能外推为整套中文数学表达式都能达到21毫秒精度。

### 1.4 实测发现

服务把 `p3_02`、`p4_02` 中的“I 等于 x 加 y”返回为一个合并边界事件。相反，诊断片中的“f”“撇”“x”分别有独立事件。因此必须存储 `alignment_granularity`：不能因为事件名叫 `WordBoundary`，就把合并短语按字数等分，宣称拥有真实逐字对齐。

## 2. 系统结构

```mermaid
flowchart TD
    A[现有三类输入与内容 IR] --> B[数学语义与对象 ID]
    B --> C[中文口语计划]
    C --> D[TTS 与音频边界]
    B --> E[现有笔画路径与依赖]
    D --> F[统一同步调度]
    E --> F
    F --> G[现有引擎重新渲染]
    G --> H[视频 音轨 字幕与验收]
```

核心模块建议如下；如果现有项目有对应模块，直接扩展其接口。

| 模块 | 输入 | 输出 | 职责边界 |
|---|---|---|---|
| `math_speech_planner` | 现有数学 AST、正文、读法配置 | `narration_plan.json` | 产生可审查的口语与数学对象映射 |
| `pronunciation_profile` | 课程读法、声线能力 | 口语别名/SSML | 统一字母、希腊字母、prime等读法 |
| `tts_provider` | 一段口语或供应商支持的SSML | 音频、原始边界、能力清单 | 与具体语音服务隔离 |
| `audio_measure` | 实际音频 | 样本数、时长、峰值 | 时间以音频实际样本为准 |
| `speech_stroke_scheduler` | 口语映射、边界、现有笔画计划 | 全局时间轴 | 处理无声符号、多对多映射与节奏冲突 |
| `existing_stroke_renderer` | 原路径与新的起止时间 | 视频帧 | 保留已经验证的字形和笔顺 |
| `mux_and_qa` | 音轨、视频、时间轴 | MP4、字幕、报告 | 检查成片，而非只检查中间数据 |

最小 Python 接口：

```python
plan_narration(board_ir, reading_profile) -> NarrationPlan
synthesize(plan, provider, voice) -> AudioBundle
schedule(board_ir, stroke_plan, narration, audio_bundle) -> SyncedTimeline
render_existing_engine(board_ir, synced_timeline) -> SilentVideo
mux_and_validate(video, audio_bundle, synced_timeline) -> Deliverables
```

## 3. 数学口读规则：根据语义决定，不做全局字符替换

以下为本课程的可配置默认读法，不宣称存在唯一的全国统一读法。保留用户已明确选择的“f 撇 x”。

| 板书 | 默认中文口语 | 实现要求 |
|---|---|---|
| `f(x)` | f x | 函数调用括号不读，但仍画 |
| `f'(x)` | f 撇 x | prime映射独立对象，禁止当普通标点丢弃 |
| `f''(x)` | f 两撇 x | 也可选二阶导数；课程内一致 |
| `f^{(n)}(x)` | f 在 x 处的 n 阶导数 | 仅在语义确认是导数时使用 |
| `f(x,y)` | f x y | 多参数可用轻停顿分开 |
| `f(x+1)` | f 在 x 加一处的值 | 与 `f(x)+1` 的“f x，加一”区分 |
| `x^2` / `x^3` | x 平方 / x 立方 | 指数归属正确 |
| `x^n` | x 的 n 次方 | 不误解成下标 |
| `x_i` | x 下标 i | 允许明确的上下文简读，不默认删下标语义 |
| `52/15` | 十五分之五十二 | 中文分母先读，不能倒置 |
| `y^2/2` | 二分之 y 平方 | 整个 `y^2` 为分子 |
| `(a+b)/(c+d)` | a 加 b 的和，除以 c 加 d 的和 | 保留分子分母作用范围 |
| `sqrt(y)` | 根号 y | 简单根式 |
| `sqrt(x+1)` | x 加一，整体开平方 | 与“根号 x，加一”区分 |
| `(a+b)c` | a 加 b 的和，乘 c | 不读成 `a+bc` |
| `a<=x<=b` | a 小于等于 x，小于等于 b | 可用“含端点”表闭区间 |
| `x=0,2` | x 等于零或二 | 此处逗号表示两个解 |
| `phi_1(x)` | 斐一 x | 严格模式首次读“斐下标一 x” |
| `psi_1(y)` | 普赛一 y | 不得和phi合并成一个别名 |
| `sigma` | 西格玛 | 课程词典可改 |
| `int_a^b f(x) dx` | 从 a 到 b，f x 对 x 的定积分 | 保留变量、上下限和被积函数 |
| `iint_D f(x,y) dσ` | f x y 在区域 D 上的二重积分 | 可等价省略dσ字面音，但区域与二重积分语义保留 |
| `[F(y)]_u^v` | F y，取上限 v、下限 u，作差 | 不把上下标当指数；上限减下限 |

至少支持 `FunctionCall`、`Derivative/Prime`、`Add`、`Multiply`、`Fraction`、`Power`、`Root`、`Integral`、`Subscript`、`Relation`、`Interval`、`SetBuilder` 等对象。数学排版 AST 不总能确认数学语义；如 `(a,b)` 是开区间还是点坐标、`f^n` 是幂还是迭代，必须利用现有内容上下文或标为待确认。

允许模型协助将已确认内容组织成自然短句，但应以结构化数学信息和确定性规则约束其输出。模型生成口语不能修改原式，更不能自己补推导。

### 3.1 四种文本必须分开

```json
{
  "source_latex": "f'(x)",
  "spoken_text": "f 撇 x",
  "tts_text": "f 撇 x。",
  "subtitle_text": "f 撇 x"
}
```

`source_latex`/AST 是数学真值；`spoken_text` 是审稿用口语；`tts_text`或`ssml`是供应商适配结果；字幕可以用口语或数学文本，单独配置。若某声线把字母读错，在供应商发音层修复，不能把板书永久改成“艾克斯”等音译。

### 3.2 省略信息必须可审计

对未读出的括号、集合花括号、逗号、分数线等保存 `speech_policy=silent_attached` 及 `attach_to`。这不是删除绘图对象。对于微分记号采用语义化读法，记录 `speech_policy=semantic_paraphrase`，例如 `dy` 对应“关于 y 积分”。

为每条口语保存对应 `semantic_node_ids`、源文件/页码、对象ID和规则版本。一个对象对应多段语音、多对象对应一段语音都是合法的。

## 4. 数据契约

在现有schema上增补以下字段，具体命名可适配现有代码；必须保留含义。

```json
{
  "schema_version": "1.0",
  "board_revision": "actual-content-hash",
  "mode": "read_only",
  "reading_profile": "zh-classroom-v1",
  "utterances": [
    {
      "id": "u_derivative",
      "source_latex": "f'(x)",
      "semantic_node_ids": ["expr_derivative"],
      "spoken_text": "f 撇 x。",
      "tts_text": "f 撇 x。",
      "subtitle_text": "f 撇 x",
      "bindings": [
        {"object_ids": ["f"], "spoken_span": [0, 1], "policy": "word_anchor"},
        {"object_ids": ["prime"], "spoken_span": [2, 3], "policy": "word_anchor"},
        {"object_ids": ["x"], "spoken_span": [4, 5], "policy": "word_anchor"},
        {"object_ids": ["lparen", "rparen"], "policy": "silent_attached", "attach_to": "expr_derivative"}
      ],
      "pause_after_ms": 240
    }
  ]
}
```

`spoken_span` 是当前规范化口语字符串中的半开区间；任何别名替换都必须同时更新字符映射。重复字母不能靠全局 `find()` 绑定；用有序token映射，保留原始供应商事件。不同SDK的字符offset单位需实测校准。

音频结果至少含：

```json
{
  "utterance_id": "u_derivative",
  "provider": "edge-preview",
  "provider_version": "7.3.1",
  "voice": "zh-CN-XiaoxiaoNeural",
  "rate": "-8%",
  "sample_rate": 24000,
  "sample_count": 44928,
  "duration_s": 1.872,
  "audio_path": "audio/u_derivative.wav",
  "audio_sha256": "actual-audio-hash",
  "alignment_granularity": "provider_word_or_phrase",
  "events": [
    {"text": "撇", "start_s": 0.416833, "end_s": 0.702166, "source": "provider"}
  ]
}
```

这里的事件仅示意一个语段内的相对坐标；落地时直接使用实测数据，不抄固定时间。本次完整原始事件随示例JSON交付。

全局时间轴至少包含：`utterance_id`、`object_id`、`stroke_id`、`audio_sample_start`、`audio_sample_count`、`stroke_start_s`、`stroke_end_s`、`timing_source`、`alignment_granularity`、`lead_ms`、`pause_after_ms`、`page_id`。

## 5. 配音后端选择与边界

### 5.1 已实测的预览后端：edge-tts

本次用 `edge-tts==7.3.1` 真实生成了全部音轨。它可以作为快速演示适配器。它是第三方客户端，不等同于Azure正式SDK，也不应承诺服务稳定性或商业SLA。[R1]

使用标准声线 `zh-CN-XiaoxiaoNeural`，无需克隆真人声音。本次数学字母直接用 `f x y I D a b c d`，希腊字母用可编辑的“斐”“普赛”“西格玛”。

**edge-tts不支持任意自定义SSML**；其上游说明已移除这类支持。因此不要向这个适配器发送 `bookmark`、`phoneme` 或任意 `break` 并假设会生效。句间固定停顿可在本地PCM拼接时添加，后端切换后再使用对应的SSML子集。[R1]

### 5.2 正式服务适配器：Azure Speech

官方SDK可提供 `BookmarkReached` 与 `WordBoundary`。SSML书签本身不发声；事件中的音频偏移适合关联数学对象。[R2][R3]

当前官方文档列出的Math domain与MathML数学朗读支持语种包含`zh-CN`，并说明数学表达式默认不读括号。可将其作为可选功能，但仍须通过用户的具体读法回归测试，尤其“f 撇 x”与复杂分式。[R4]

不要推断所有声线、HD声线、地区与SDK版本都支持所有标签。每个后端/声线先运行能力探测，将 `supports_ssml`、`supports_bookmarks`、`supports_word_boundaries`、`supports_phoneme`、`supports_mathml` 分别登记。

生产凭证从服务器环境读取，禁止写进提示词、Skill或日志。若没有凭证，先用已授权可用的预览后端完成接口；不要伪造成功的云服务调用。

### 5.3 后续本地TTS扩展

可将官方CosyVoice项目作为中文本地语音后端的候选；先评估实际模型、授权、服务器资源和课程发音，再固定版本。[R7] 本轮没有部署或实测这个后端，也未验证它提供原生词级时间戳。没有时间戳时使用短语分段实测时长，或另加已知稿件的强制对齐器。

### 5.4 数学朗读开源库的用途

SRE可参考其语义树与数学语音规则架构，但当前官方语言列表未列中文。MathCAT官方用户指南列有繁体中文`zh-tw`，并区分更接近课堂的ClearSpeak与可能有歧义的简短读法。不要据此声称已经获得适合本用户的开箱即用简体中文口读器。[R5][R6]

本项目应保存自己的课程读法配置和回归用例，TTS与数学语义工具都作为可替换模块。

## 6. 统一时间轴：先合成真实音频，再安排笔画

### 6.1 时间来源必须可追溯

优先采用已验证的供应商对象书签，其次采用实际词/短语边界；没有边界时，用每段真实WAV的样本数确定短语窗口。强制对齐是可选增强，需要记录模型和置信度。按字数比例推算只能标记为 `estimated`，不可混入已测量时间。

以最终PCM的采样数作为全局时间基准。设第i段音频有 `N_i` 个样本，段后停顿有 `G_i` 个样本，采样率为 `f_s`：

```text
start_sample[i+1] = start_sample[i] + N_i + G_i
global_event_time = start_sample[i] / f_s + local_event_time
video_frame_time[k] = k / fps
```

避免每段先四舍五入到毫秒再累计，避免长视频累积漂移。最后用少量静音把音轨补齐到最终视频帧边界。

Azure音频offset的tick为100纳秒，秒数为 `offset/10_000_000`。[R3] 本次edge事件也按该尺度转换，并与实际WAV范围核验。供应商字段单位分别适配，不能把所有时间字段都当毫秒。服务回调到达的系统时钟时间不是播放时间。

音频解码、裁掉开头静音、重采样、时间拉伸、合成多个片段，都必须同步更新边界。首版可保留原始头尾静音，减少错误来源。

### 6.2 三种绑定策略

**`word_anchor`：有独立且可靠的口语项。** 如“f 撇 x”的“撇”直接绑定prime笔画。对分辨率有限的时间戳，记录容差，不能宣称音素精度。

**`semantic_group` / `compound_phrase`：一个复合数学对象对应完整短语。** 如“十五分之五十二”绑定整个分数。可以继续先写52、再分数线、再写15，不必为中文分母先读而反转所有书写规则。

**`silent_attached`：必须写但不单独朗读的对象。** 左右括号、分数线、必要逗号等附着于所属函数/分数/集合。为这些笔画分配时间，不用零时长瞬间填充，也不用删对象来追音频。

### 6.3 笔画内部的速度安排

复用现有路径弧长计算、笔顺和抬笔信息。组内每笔可采用下列权重：

```text
weight[j] = path_length[j] + corner_penalty[j] + pen_lift_cost[j]
duration[j] = writing_budget * weight[j] / sum(weight)
```

此处是工程设计，不是测得的人类书写定律。各权重项须在同一归一化尺度下定义。若有最小时长约束，先检查 `writing_budget >= sum(min_duration)`；可行时采用 `duration[j] = min_duration[j] + (writing_budget - sum(min_duration)) * weight[j] / sum(weight)`。若还有上限则使用有界分配；预算不可行时执行下一节冲突处理，不能再次缩放破坏最小时长。任何一笔都必须有正时长。路径推进使用弧长参数化，再应用速度曲线，避免控制点密集处忽快忽慢。

保留单笔尖的串行依赖。跨对象的音频锚点不能让同一个笔尖在两个位置同时写；若重叠，必须执行冲突解决策略并在日志记录。

### 6.4 说得快、写不完时怎么办

设笔画组原始书写时间为 `B`，语音窗口为 `T`。允许的书写缩放比为 `lambda_min..lambda_max`，初始可取 `0.5..1.6`，具体由用户已有引擎的视觉效果调参：

```text
lambda = clamp(T / B, lambda_min, lambda_max)
planned_writing_time = lambda * B
```

- 写得比讲得快：写完后停笔或保持当前对象，等待语音自然结束。
- 讲得比写得快：在语义边界增加留白，或拆成较短语段，或在合理范围重新合成较慢语音。
- 如果内部prime等词级锚点冲突，只在句尾补静音不会自动修复锚点；需重新分段/调度，必要时重合成。新音频产生后重新计算全部受影响的后续时间。
- 不要把整段语音强行加速以适配旧的15秒视频；不要无限加速汉字，出现一帧写完整字的跳变。

允许未来优化声画双向约束；首期以自然语音为主、笔画有速度上限、必要停顿补偿的确定性策略即可。

### 6.5 初始节奏配置

以下是本项目的可调工程初值，不是规范要求：

```yaml
mode: read_only
language: zh-CN
voice: zh-CN-XiaoxiaoNeural
provider: edge-preview
rate: '-8%'
fps: 25
sample_rate: 24000
subtitle_mode: spoken
writing_lead_ms: 120
utterance_pause_ms: 240
page_start_pause_ms: 480
page_end_pause_ms: 1350
alignment_policy: semantic_first
word_anchor_tolerance_ms: 250
estimated_speech_alignment_allowed_in_final: false
keep_unspoken_symbols: true
```

两段主样例只利用首末服务边界作为短语窗口；主片内部区域显现进度是短语内分配，不是逐词测量。这一点要在报告中明确。

分别记录 `audio_anchor_source` 与 `stroke_schedule_method`，例如 `provider_phrase_boundary` 和 `constrained_arc_length`。禁止的是伪造语音词边界；在真实短语窗口内确定性生成笔画调度是合法且必要的。不要把组内所有笔画起止时间都标成供应商测得。

## 7. 供应商最小适配代码

以下示例展示本轮已执行路线的核心逻辑。生产代码增加缓存、受控重试、原子写入、失败清理和路径验证；调用方式与工程依赖按服务器实际环境调整。

```python
import asyncio
import json
import subprocess
import wave
from pathlib import Path
import edge_tts

async def synthesize_one(utterance_id, tts_text, out_dir,
                         voice='zh-CN-XiaoxiaoNeural', rate='-8%'):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mp3 = out_dir / f'{utterance_id}.mp3'
    wav = out_dir / f'{utterance_id}.wav'
    events = []
    request = edge_tts.Communicate(
        tts_text, voice, rate=rate, boundary='WordBoundary',
        connect_timeout=15, receive_timeout=45,
    )
    with mp3.open('wb') as stream:
        async for item in request.stream():
            if item['type'] == 'audio':
                stream.write(item['data'])
            elif item['type'] == 'WordBoundary':
                events.append({
                    'text': item['text'],
                    'start_s': item['offset'] / 10_000_000,
                    'end_s': (item['offset'] + item['duration']) / 10_000_000,
                    'timing_source': 'provider',
                })
    subprocess.run([
        'ffmpeg', '-y', '-v', 'error', '-i', str(mp3),
        '-ac', '1', '-ar', '24000', str(wav),
    ], check=True)
    with wave.open(str(wav), 'rb') as audio:
        n = audio.getnframes()
        sr = audio.getframerate()
    result = {
        'utterance_id': utterance_id, 'tts_text': tts_text,
        'voice': voice, 'rate': rate, 'audio_path': str(wav),
        'sample_count': n, 'sample_rate': sr,
        'duration_s': n / sr, 'events': events,
    }
    (out_dir / f'{utterance_id}.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    return result
```

本环境曾遇到客户端CA集合缺少系统信任链。已用系统CA补充到客户端SSLContext解决，并保持证书验证；未关闭TLS验证。服务器若无此问题不应添加环境专用补丁。若需补丁，应固定客户端版本，并封装测试，避免依赖私有内部变量扩散到全工程。

批量缓存键至少包含：供应商/模型版本、voice、rate、语言、`tts_text`或SSML字节、发音词典版本。原始边界与实际音频必须成对缓存。只修改字幕不重合成声音；修改口语只重合成受影响片段并重排下游时间。

正式Azure适配器利用支持的 `sub`、`phoneme`、`break`、`prosody`、`bookmark`；标准SSML中对应的标记机制还包括 `mark`，不同服务需转换。[R2][R8] 不要把两个方言标签混着发给一个服务。

## 8. 可由Codex写入服务器的SKILL.md

先查看服务器现有Skill目录约定。已有 `handwriting-board` 时，可作为其子工作流或新增 `narrate-math-board`；不要无故重命名现有Skill。下方是一份完整精简的Skill正文模板。详细规则与schema放在引用文件，避免每次加载整份工程任务书。

````markdown
---
name: narrate-math-board
description: 为现有数学逐笔画板书增加中文课堂式口读、TTS配音、数学对象与声音同步、字幕和成片验收。当用户要求边写边读、数学符号自然读法、调整配音与笔画节奏时使用。复用图片/PDF、LaTeX/Markdown、纯文本进入的现有Board IR和笔画引擎。
---

# 数学板书配音与同步

## 执行入口

读取当前项目的AGENTS.md、既有Board IR、笔画对象与渲染入口。复用已验证的笔画路径和笔顺。读取 references/chinese-math-reading.md、references/data-contract.md、references/timing.md；按供应商再读取 references/providers.md。

## 工作流

1. 从已经确认的内容IR取得数学语义、文字与稳定对象ID；保留三类输入。
2. 使用read_only模式生成口语计划。遵守用户明确的“f x”“f 撇 x”读法；保留数学作用范围。仅对真正歧义或缺失信息集中请求选择。
3. 保存source_latex、spoken_text、tts_text/ssml、subtitle_text和对象映射。未朗读符号标为silent_attached，继续绘制。
4. 合成短语音频并缓存实际WAV、样本数和供应商原始事件。按声线能力使用SSML；edge预览后端不使用任意自定义SSML。
5. 以音频样本数建立全局时间轴。真实词边界对应word_anchor，复合数学式对应semantic_group；无真实边界不得伪造逐字精度。
6. 调整现有笔画起止时间，保留笔顺、单笔尖依赖与速度约束。冲突时分段、增加自然停顿或重合成；不无限加速笔画。
7. 使用原有引擎重新渲染，按同一时间轴生成字幕，FFmpeg合成MP4。
8. 检查原文数学信息、对象覆盖、音频完整性、音视频流时长、解码后关键帧以及发音抽查。报告实际同步粒度与未验证项。
9. 交付MP4、口语计划、时间轴和QA。用户修改一条读法后局部重做，不覆盖数学源内容。

## 必须通过

- f(x)不念括号名而完整画出括号；f'(x)的撇不丢失。
- 52/15读十五分之五十二；分子分母不倒置。
- f(x+1)与f(x)+1、根号下x+1与根号x再加1有不同口语。
- 累次积分内外变量、上下限、微分变量正确。
- 不朗读的对象仍在最终画面；无截断音轨和负时长笔画。
- 时间来源明确，禁止把估计当实测；自动ASR不等于人工听审。

## 实现约束

保持TTS适配器可替换；凭证来自服务器环境。按当前项目授权继续可逆开发与验证，避免重复确认。遇到无法完成的操作明确报告实际错误和已完成部分。
````

建议Skill文件结构：

```text
narrate-math-board/
  SKILL.md
  references/
    chinese-math-reading.md
    data-contract.md
    timing.md
    providers.md
  scripts/
    plan_narration.py
    synthesize_narration.py
    schedule_narration.py
    render_narrated_board.py
    validate_narrated_video.py
  assets/
    zh-classroom-v1.yaml
    regression_cases.json
```

把业务代码放进原项目Python包或已有模块；这些scripts可作为薄CLI入口，避免重复一套业务逻辑。Skill模板在用户服务器落地，当前交付不声称已部署到远程服务器。

## 9. Codex分阶段执行与验收

### 阶段A：接入现有系统

1. 给出当前工程中内容IR、数学节点、stroke ID、时间轴、渲染入口的实际文件路径。
2. 运行现有最小逐笔画样例，保留基线输出和已有测试结果。
3. 为口语与音频增加schema、配置和TTS适配器；沿用已有ID，不重新生成不稳定ID。
4. 建立 `read_only` 读法规则与局部覆盖机制。用户对某一公式的读法修改必须写入计划，并确实作用于执行阶段。

验收：三类输入都能通过既有统一IR生成最小口语计划；若输入适配器本来就存在，复用它。计划已经确认的状态直接进入执行，不回到确认循环。

### 阶段B：先跑四个最小配音笔画测试

测试 `f(x)`、`f'(x)`、`52/15`、根号下 `x+1`。选择可用的标准中文声线。合成真实音频，记录边界并驱动现有笔画引擎；按真实解码帧验证prime和最终完整公式。

验收：语音可听、括号未丢、prime有独立对象、分数未倒读、根号覆盖范围正确。报告到底是词级锚定还是短语级绑定，不能统称精确逐字同步。

### 阶段C：接入四页累次积分原样例

用附带的57段口语和源公式对照表为起点，映射服务器现有数学节点/stroke groups。渲染两个视频：前两页一段，后两页一段。

**服务器验收必须使用现有真实笔画引擎。** 本轮原图区域显现后端只用于当前样例的配音验证，不得替换用户已完成的Phase C。若缺失笔画对象ID，先补适配层与映射，不退回图片扫描线冒充完成。

验收：两种积分次序、phi/psi、分数、根号、原函数上下限和最终52/15一致；没有自行补写第二种积分次序的完整计算。

### 阶段D：局部修改与稳定性

将“f 撇 x”对应短语更改一次，再改回；仅失效相应音频缓存并重排下游。修改“二分之y”为“y除以二”时，数学源与笔画路径保持不变，更新口语与绑定即可。

验收：同一缓存重跑不重复请求语音；任务中断可恢复；失败片段不会被当成有效缓存；成片不缺页、不缺音轨。

建议CLI目标（请实现或适配现有命令；这些不是声称现在已有的服务器命令）：

```bash
handwriting-board narrate plan --project project.yaml --profile zh-classroom-v1
handwriting-board narrate synthesize --project project.yaml --provider edge-preview
handwriting-board narrate schedule --project project.yaml
handwriting-board render --project project.yaml --with-audio --quality preview
handwriting-board narrate qa --project project.yaml
```

## 10. 最小回归集与成片QA

| 检查项 | 通过条件 |
|---|---|
| f(x) / f'(x) | 口语区别明确；两种括号完整；prime有笔画与语音锚点 |
| f(x+1) / f(x)+1 | 口语不会混同 |
| sqrt(x+1) / sqrt(x)+1 | 根号作用范围可辨 |
| 52/15 / 15/52 | 两个读法顺序不同且正确 |
| (a+b)/(c+d) | 分子和分母范围保留 |
| phi_1(x) / psi_1(y) | 别名、下标与变量不混淆 |
| 两种累次积分 | 内外层、积分限、微分变量正确 |
| silent_attached | 所有未念出的必要符号仍被绘制 |
| 合并WordBoundary | 保留合并粒度，不虚构细粒度时戳 |
| 全局样本时钟 | 单调，片段不丢失、不重复，停顿可解释 |
| 单笔尖 | 无未授权并行落笔；依赖满足 |
| 速度范围 | 无负时长、瞬间整字出现、无限加速 |
| 编码后成片 | 视频/音频均可完整解码，无截断 |
| 长视频漂移 | 开头/中段/末尾检查均通过项目容差 |
| 缓存与修改 | 修改一段仅重合成该段，后续时轴重排 |

音频侧检查：PCM格式、样本数、峰值/削波、非空语音、无意外超长静音。字幕来自最终时间轴，不能还用初始估算时间。视频侧检查：字体与公式完整、首帧背景、页面切换、最终帧、安全边距。

最终需听审关键发音与连贯性。ASR回转写可找漏词/数值错误，但对“撇”、英文单字母、同音希腊字母会出错；不能把ASR转写一致当成人耳听审证明，也不能因ASR写成同音字而盲改数学内容。

本轮独立ASR用 `faster-whisper==1.2.1`、官方 `SYSTRAN/faster-whisper-small`，CPU int8，未输入预期稿件；8个初始抽查与4个定向候选的真实转写保存在随附数据中。最终采用“y除以二”的等价口读替换两处“二分之y”；数学原式不变。两种prime发音候选未使自动识别更可靠，保留用户要求的“f 撇 x”与原音频，标为需要人工试听确认。主结果“十五分之五十二”及根式范围可由该抽查辅助确认；其余不确定项保留复核标记。该模型与工具不是生产必需依赖。[R9]

## 11. 本次实际工作流与调用工具

| 步骤 | 实际工具/实现 | 得到的结果 |
|---|---|---|
| 检索与核实 | 网页搜索与官方文档读取 | edge-tts限制、Azure边界/数学朗读、SRE/MathCAT适用范围、SSML标准 |
| 读取素材 | 四张原始PNG、旧MD与旧MP4；图像检查 | 内容与页面分组确认 |
| 转写与口语规划 | 本次人工式视觉转写，独立数学复核 | 57段口语、源公式、区域/对象映射 |
| 真实配音 | Python、edge-tts 7.3.1 | WAV/MP3与原始服务边界 |
| 片段调度 | Python样本计数、JSON时间轴 | 自然语速、句间/页间停顿、字幕 |
| 主样例画面 | Pillow、NumPy、原图语义区域显现 | 配音同步验证画面；不是恢复汉字真实笔顺 |
| 小型笔画验证 | 人工中心线模板、弧长采样 | f/prime/分数/根式28笔实际动画 |
| 编码与解码 | FFmpeg、ffprobe | H.264/AAC、1080p、25fps，解码后同步检查 |
| 辅助发音检查 | faster-whisper small，无稿件提示 | 真实ASR抽查记录，不冒充人工听审 |

本轮没有使用通用文生视频模型生成公式，没有训练或克隆真人声音，没有在用户服务器执行部署。两段主视频的口语规划和区域标注属于这四页的样例实现，不应把它描述为已完成任意图片/PDF的全自动数学朗读。

## 12. 官方资料

- **[R1] edge-tts官方仓库**：https://github.com/rany2/edge-tts 。重点核对Custom SSML、语速参数与字幕/边界能力。
- **[R2] Azure语音合成与事件**：https://learn.microsoft.com/en-us/azure/ai-services/speech-service/how-to-speech-synthesis ；SSML结构与书签：https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-synthesis-markup-structure 。
- **[R3] Azure Python WordBoundary字段**：https://learn.microsoft.com/en-us/python/api/azure-cognitiveservices-speech/azure.cognitiveservices.speech.speechsynthesiswordboundaryeventargs?view=azure-python 。
- **[R4] Azure数学表达式与发音控制**：https://learn.microsoft.com/en-us/azure/ai-services/speech-service/speech-synthesis-markup-pronunciation 。
- **[R5] Speech Rule Engine**：https://speechruleengine.org/ ；https://github.com/speech-rule-engine/speech-rule-engine 。
- **[R6] MathCAT用户指南**：https://daisy.github.io/MathCAT/users.html 。
- **[R7] CosyVoice官方项目**：https://github.com/FunAudioLLM/CosyVoice （检索时重定向到 https://github.com/QwenAudio/CosyVoice ）。
- **[R8] W3C SSML 1.1**：https://www.w3.org/TR/speech-synthesis/ 。
- **[R9] faster-whisper与模型**：https://github.com/SYSTRAN/faster-whisper ；https://huggingface.co/Systran/faster-whisper-small 。

以上技术事实于2026-11-25核对；服务器实施时锁定实际依赖版本与声线能力，不把网页示例当作自动覆盖所有供应商的承诺。

## 13. 给Codex的最终完成标准

请实际创建/修改代码并运行测试，最后提供：改动文件、调用命令、两段真实逐笔画配音成片、四个最小口读测试、口语稿与对象映射、音频边界与全局时间轴、QA报告和已知限制。

只给TTS接入说明、只把整段声音附到旧视频上、只验证字幕时间，均不满足服务器任务。完成标准是：**数学内容正确，读法符合用户要求，不读的符号仍写出，现有真实笔画按语义口语节奏完成，成片可播放和可复核。**

## 附录：直接复现本次样例

交付中的 `数学配音样例_口语与时间轴.json` 含57段口语、源公式对应、服务原始事件、成片时间轴、四个诊断片段以及全部28条中心线笔画坐标；另保留三条原始PCM音轨，便于在不重新调用TTS的情况下核对本轮时间数据。

| 文件 | 用途 |
|---|---|
| `数学配音样例_口语与时间轴.json` | 结构化口语与音频/笔画映射 |
| `配音样例_质量检查报告.json` | 编码后时长、解码结果、图像内容覆盖、音频元数据与局限 |
| `01_formula_narration.wav` | 第一段完整原始PCM音轨 |
| `02_example_narration.wav` | 第二段完整原始PCM音轨 |
| `03_speech_stroke_probe.wav` | 四个笔画诊断式的完整原始PCM音轨 |
| `restore_math_narration_demo.py` | 按样本位置恢复61个语段，并逐段验证PCM哈希 |
| `math_narration_tts_reference.py` | 本次TTS最小可执行参考，供需要重新合成时使用 |
| `math_stroke_sync_reference.py` | 四个数学对象的真实中心线笔画同步示例 |
| `source_reveal_demo_reference.py` | 主样例当前画面后端，仅为区域显现演示 |

先准备Python、NumPy、Pillow、FFmpeg和Noto Sans CJK字体。复现旧音频无需edge-tts、API凭证或GPU。将上述JSON、三个WAV和参考脚本放在一个目录；四张原图放入`images/`并保留原文件名。

```bash
python restore_math_narration_demo.py \
  --data 数学配音样例_口语与时间轴.json \
  --output restored --images-dir images

python math_stroke_sync_reference.py \
  --segments restored/probe_audio/manifest.json \
  --output reconstructed/probe.mp4

python source_reveal_demo_reference.py \
  --project restored/narration_project.json \
  --output reconstructed --video 1

python source_reveal_demo_reference.py \
  --project restored/narration_project.json \
  --output reconstructed --video 2
```

只复现四个笔画诊断式时，第一条命令可省略`--images-dir images`。参考渲染程序中的字体路径可按服务器实际安装位置调整。不同FFmpeg/字体版本可能改变视频字节，但恢复的语音PCM和语义时间轴应一致。

本轮已实际执行恢复：57个主语段和4个诊断语段均通过PCM哈希核验；交付的笔画参考代码恢复出与成片完全相同的28条笔画坐标和调度时间。两个主视频与诊断视频的音视频流时长差均为0毫秒，全部可解码；四页的最终内容覆盖检查通过。这里仍不替代人耳听审。

如果需要重新合成新的稿件，安装固定版本 `edge-tts==7.3.1` 后调用参考TTS脚本；重新生成的声音可能存在版本/服务差异，应重新测量时间，不把旧的事件时间套到新音频。
