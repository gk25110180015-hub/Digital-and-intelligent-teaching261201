# 中文数学口读与同步

## 新教学视频的配音基准

2026 年 12 月 1 日，用户确认《豆包-公式篇-φ连读版.mp4》为后续数学教学视频的默认配音基准。服务器上的正式成片为 `/home/user7/codex-workspace/board-video-runs/greek-pronunciation-rag-20261201/input-ssml/cmu-course/video/page_01.mp4`。在本地工作区使用下方相对链接，首处“φ 一在 x 处的值”在 00:38.84。[本地工作区参考成片](../../../12月1日-豆包SSML整句版/豆包-公式篇-φ连读版.mp4)

新讲稿默认使用 `doubao`，可省略 `--provider`。模型为 Doubao-Seed-TTS-3.0，使用团子声线（`multi_female_tuanzi_v3_uranus_bigtts`）、普通话课堂语气和 `--rate=-8%`，每次合成一个完整教学短句。复现已有参考录音的工程时，显式选择 `--provider reference`。

含 φ 的句子用 `doubao_greek_ssml=cmu-phi-v1`，在整句 SSML 中提交 `<phoneme alphabet="cmu" ph="F AY1">phi</phoneme>`。φ 读一个音节 /faɪ/，清辅音 /f/ 直接接双元音 /aɪ/。φ₁、φ₂ 分别连读“phi 一”“phi 二”，随即接后面的“在 x 处的值”。同句其他希腊字母，以及只含其他希腊字母的句子，继续按课程 IPA 表读英语字母名。新成片从最终 MP4 连续复听字母、数字和后续中文，并核对相应笔画时标。[课程 IPA 表](math-lexicon/greek-ipa.json) · [合成、局部重合成与归档复现](../examples/m1/README.md)

用户明确指定其他发音、声线、后端或盲听对照时，在独立方案中按该要求生成。拉丁名配 IPA 的 φ、原字形 SSML、供体音节局部修音和 Qwen 均可用于这种对照。要复现已固定的旧课件，沿用该工程保存的讲稿、选音和缓存。

```bash
bin/handwriting-board narrate plan --project "$PROJECT"
bin/handwriting-board narrate synthesize --project "$PROJECT" --rate=-8%
bin/handwriting-board render --project "$PROJECT" --quality final --with-audio
bin/handwriting-board narrate qa --project "$PROJECT" --quality final
```

## 复现 11 月的参考音轨与音库

从当前工程的 project.yaml 运行。参考素材目录同时包含口语 JSON 与“参考原始音轨”子目录。下面四页示例使用已审阅的 57 段口语。首次输入图片、PDF、Markdown、LaTeX 或文本时，先按常规入口建项并核对 Board IR，再生成口语稿。未解决的数学歧义在口语稿中核对。

```bash
bin/handwriting-board narrate plan --project "$PROJECT" --reference "$REFERENCE"
bin/handwriting-board narrate synthesize --project "$PROJECT" --reference "$REFERENCE" --provider reference
bin/handwriting-board narrate schedule --project "$PROJECT" --quality final
bin/handwriting-board render --project "$PROJECT" --quality final --with-audio
bin/handwriting-board narrate qa --project "$PROJECT" --quality final
```

通用工程可省略 plan 的 --reference。reference 后端按实际 PCM 样本位置和哈希复用随附录音。经授权合成新文案时用 --provider edge-preview；要优先使用参考录音，仅为变化语段请求服务时用 --provider auto。默认声线 zh-CN-XiaoxiaoNeural，语速 --rate=-8%。网络或供应商失败后可重新执行 synthesize，成功的语段可复用。

服务器也提供 local-auto，用随附录音和本地普通话试读引擎验证修改；本地试读音色与成片不同。Azure 可选适配器需要已配置的 Speech SDK、语音凭证和区域。本次成片使用参考录音，Azure 服务未联测。

**数学术语。** 本课程的保护词、断句和强制音素保存在 [zh-calculus.json](math-lexicon/zh-calculus.json)，希腊字母的名称、变体及美式读音见 [greek-letters.json](math-lexicon/greek-letters.json)，来源与许可见 [词典说明](math-lexicon/SOURCES.md)。课程采用二重积分（chóng）、曲线（qǔ）、作差（chā）、导数撇（piě），φ 和 ψ 使用英语字母名。检查新词时应试听实际编码音轨，并保留板书原字。

**希腊字母音库。** 11 月 25 日归档的 24 个希腊字母采用与当版中文讲解一致的晓晓女声。工程可在 `narration/term-library/` 固定一版音库（或将该目录链接到解压后的音库）。`narrate plan` 从这里读取字母识别表与术语表，`narrate synthesize` 从同一目录读取词条、录音与校验值。也可在合成命令中显式传入 `--term-library <目录>`。课程快照为 `zh-classroom-greek-20261125`，音库索引含按字母顺序排列的试听时间。该版讲解从中文载句中选取晓晓的 φ /faɪ/ 与 ψ /saɪ/ 录音，保留辅音起音，并将元音音高、时长和响度与邻近中文对齐。

**课程读法。** 复制同目录的 zh-classroom-v1.json 到工程 narration/pronunciation.json，或向 plan 指定 --profile 字典文件。aliases 可按数学符号配置课程读音，例如分别设置 φ、ψ。逐句覆盖优先。

**局部读法修改。** 先看 narration/plan.json 中的 id 与 bindings，在 narration/overrides.json 中按 id 写入 spoken_text。tts_text 用于供应商发音，subtitle_text 可单独编辑。词锚改词时一并按 object_id 设置 anchors，并在重合成后检查相应服务事件。仅修改字幕时保留语音文本。以上命令重跑后核对解码报告。

**读法与笔顺。** f(x) 读“f x”，f′(x) 读“f 撇 x”。未单独朗读的括号仍绘制。分数按中文次序口读，笔画沿用工程顺序。静态入场的题干保留首帧完整呈现。解答在对应短语的实际音频窗口书写。合并事件保留短语粒度，笔画时段由调度器分配。诊断片的撇使用独立边界，报告给出首次可见帧与服务时间的差值。

**交付和复核。** 本课程在 project.yaml 中设置 settings.narration.subtitles 为 false。video/ 输出仅含画面与声音的 MP4；字幕开启时另有同名 SRT。narration/plan.json 可查原式、口语与对象关系；audio_bundle.json 可查语音来源、样本数、哈希和原始边界；timeline-final.json 中的帧与样本位置相对于各自输出视频。qa/narration-final.json 对成片音轨和画面作独立核对。人耳重点试听撇、希腊字母、界限、分数和换序处。
