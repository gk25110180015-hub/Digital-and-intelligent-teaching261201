# 两例整句配音听评

后续课件以用户确认的《豆包-公式篇-φ连读版.mp4》为默认配音基准。团子声线按完整教学短句连读 φ、中文下标和后续讲解。用户明确要求比较后端、原字形或旧读法时，可按本文相应实验流程另建版本。[本地工作区参考成片](../../../../12月1日-豆包SSML整句版/豆包-公式篇-φ连读版.mp4) · [服务器基准成片位置与新课件的默认制作命令](../../references/narration.md)

## 在服务器上合成双后端对照

在独立的 `engine` 开发副本下执行以下命令。豆包读取环境变量 `DOUBAO_API_KEY`，阿里读取 `QWEN_API_KEY`。本轮经授权的北京 Token Plan 凭据使用 `QWEN_API_HOST=token-plan.cn-beijing.maas.aliyuncs.com`。选择 `BOARD_MODEL=qwen4-max` 可用同一阿里配置运行原有视觉转写及文本分镜候选。

```bash
export PYTHONPATH="$PWD"
export QWEN_API_HOST=token-plan.cn-beijing.maas.aliyuncs.com
for provider in doubao qwen; do
  python examples/m1/prepare_cases.py "$ARCHIVED_PAGES" "$RUN/$provider"
  bin/handwriting-board narrate synthesize --project "$RUN/$provider" --provider "$provider"
  python examples/m1/export_units.py "$RUN/$provider" "$RUN/units/$provider"
  python examples/m1/check_retake.py "$RUN/$provider" "$RUN/retry-$provider"
  python examples/m1/revise_lesson.py "$ARCHIVED_PAGES" "$RUN/teaching-$provider"
  bin/handwriting-board narrate synthesize --project "$RUN/teaching-$provider" --provider "$provider"
  bin/handwriting-board render --project "$RUN/teaching-$provider" --quality final --with-audio
  bin/handwriting-board narrate qa --project "$RUN/teaching-$provider" --quality final
  python examples/m1/audit_teaching_sync.py \
    --plan "$RUN/teaching-$provider/narration/plan.json" \
    --timeline "$RUN/teaching-$provider/narration/timeline-final.json" \
    --output "$RUN/teaching-$provider/qa/讲写同步.json"
done
```

`ARCHIVED_PAGES` 指向交付的四页工程，`RUN` 指向新的试验目录。教师式解释版与同稿盲听分别派生，逐句留存源公式、教学意图和笔画绑定。豆包普通文本句使用原生拼音词典或文本别名，新编希腊字母句按下文的整句 SSML 读法处理。Qwen 使用拼音和 CMU 音素标签。每次服务调用提交一个语义单元，原始响应音频与规范化的 24 kHz PCM 分别保留。豆包词时标按回传文本映射，Qwen 完整 WAV 接口按实测句长调度。

## 修改一个读法

修订讲稿按当前板书对象组织。写标题和定义时，先说正在落笔的词。写推导时可说明理由，把上下限、代入项和结果分别绑定到笔画组。要讲解已经写成的结构时，使用 `visual_policy=observe` 和指向该结构的 `visible_refs`。生成的 `qa/逐行讲写对照.md` 可用于核稿。单下标按“phi 一、phi 二”连读，`累次积分` 由课程词典指定为 `lei3 ci4 ji1 fen1`。原 M1 十五单元解释稿的对应入口为 `make_teaching.py`。

在派生工程的 `narration/plan.json` 定位目标 `id`，在该句的 `native_controls` 中给出半开字符范围 `start/end`、原词 `text`、类型 `kind` 与读法 `value`。需要带上下文返修时，将其 `pronunciation_strategy` 设为 `contextual_sentence_retry`，并填写 `retry_context`。使用同一后端和音色重跑 `narrate synthesize`、`narrate schedule` 或带声音的渲染。逐句请求正文、模型、音色和速度共同决定缓存命中。

`check_retake.py` 将“曲线”从课程覆盖 qǔ xiàn 改为通用 qū xiàn，在新工程内重合成并重排预览时间线。它检查其他 14 句的文件路径和 PCM 哈希，输出 `retake-proof.json` 和连续前后句试听 `retry-with-neighbors.wav`。听评包采用课程读音。

`groups.json` 冻结公式篇第 1 页和例题篇第 3 页的连续讲稿。30 个归档 cue 合并为 15 个语义单元，内部标点按教学语气调整。生成时会逐字核对合并前后的正文、字母与数字，保留来源 cue。公式篇包含 φ 的上下标及二重积分，例题篇覆盖曲线、变量积分次序、上下限、作差和最终分数。

## 希腊字母的豆包整句输入

新讲稿从 `references/math-lexicon/greek-ipa.json` 选择 24 个字母的英语课堂读名。图示十项优先，例如 β /ˈbiːtə/、θ /ˈθiːtə/、φ /faɪ/、ω /ˈəʊmɪɡə/。引擎按原话顺序识别希腊字形、TeX 命令或完整英文名。Σ 读大写字母名 sigma，∑ 留给公式求和规则。正文、板书和上下标仍沿用原稿。

在每句的 `doubao_greek_ssml` 字段选择输入方式。默认使用 Doubao-Seed-TTS-3.0 团子（`multi_female_tuanzi_v3_uranus_bigtts`），语速 `--rate=-8%`。φ 读一个音节 /faɪ/，/f/ 后直接接 /aɪ/。单下标按“phi 一”“phi 二”与后面的中文连续讲出。每句通过顶层 `ssml` 提交，表中的标签位于 `<speak>…</speak>` 内。

| 配置 | φ 的实际请求 | 用途 |
| --- | --- | --- |
| `cmu-phi-v1` | `<phoneme alphabet="cmu" ph="F AY1">phi</phoneme>` | 用户确认的默认 φ 连读方案。含 φ 的整句提交此音素和课堂读音提示，其他字母继续使用课程 IPA。 |
| `ipa-v1` | `<phoneme alphabet="ipa" ph="faɪ">phi</phoneme>` | 只含其他希腊字母时采用此配置。表中 φ 写法用于显式指定的 IPA 对照或旧版复现。 |
| `ipa-glyph-v1` | `<phoneme alphabet="ipa" ph="faɪ">φ</phoneme>` | 在独立试验句中复现原字形输入。逐句复听时保留原始响应和相邻词之间的音频。 |

相位句、公式和课堂句的实测里，φ、ω、α、β、π、θ 的原字形曾各返回 30 毫秒的字幕窗。这个窗容不下核验元音所用的 32 毫秒分析帧。保留两侧相邻词之间的实际录音后，φ 的 /faɪ/ 和 /fiː/ 对照可测出不同的元音频谱。其他字母的读名及整句听感须分别试听。早期附加公式实验给 β 和 θ 提交了美式元音，图示英式读音以正式词表为准。

在服务器的 `engine` 目录执行下面的命令。`SOURCE` 为上一版已审讲稿的完整豆包工程，`RUN` 为工作目录，`$RUN/greek-native` 为尚未创建的派生工程。迁移只取消目标句已固定的旧录音，保留逐句请求缓存。实测的 32 句讲稿包含 4 个目标句、8 次 φ。重跑同一版合成可复用相同请求和校验通过的音频，各配置的请求及所选读音均计入缓存身份。

```sh
export PYTHONPATH="$PWD"
python examples/m1/native_greek_edition.py prepare "$SOURCE" "$RUN/greek-native"
bin/handwriting-board narrate synthesize --project "$RUN/greek-native" --provider doubao
python examples/m1/native_greek_edition.py verify "$SOURCE" "$RUN/greek-native" "$RUN/greek-native/qa/native-greek.json"
bin/handwriting-board render --project "$RUN/greek-native" --quality final --with-audio
bin/handwriting-board narrate qa --project "$RUN/greek-native" --quality final
```

`verify` 核对正式配置的原讲稿顺序、每个音素标签、供应商回传整句文本、原始 PCM 与发布 WAV，并逐句对照无改动的音频。报告含实际提交的 SSML、字母原始位置和回传词时标。`audio_bundle.json` 的 `greek_ssml_evidence` 保存所选字形、标签正文、读音和来源。接口文档列出顶层 `ssml`，并要求在目标版本核实标签兼容性。[豆包 3.0 HTTP 接口](https://docs.volcengine.com/docs/doubao-voice/seed-tts-3-0-http-streaming?lang=zh)

精确复现已确认的公式篇时，`CMU_REAL` 指向四份已存档的 CMU 整句 JSON 回执与对应 WAV。以下命令将它们导入独立工程，核对每份原始请求、回执、音色、整句波形和词时标，再通过标准缓存重用。新教案使用自己的完整教学短句和 `cmu-phi-v1` 发起正常豆包合成。

```sh
python examples/m1/reuse_native_receipts.py "$SOURCE" "$CMU_REAL" "$RUN/cmu-course"
bin/handwriting-board narrate synthesize --project "$RUN/cmu-course" --provider doubao
python examples/m1/native_greek_edition.py verify "$SOURCE" "$RUN/cmu-course" "$RUN/cmu-quality/native-requests.json"
python examples/m1/export_greek_review.py "$SOURCE" "$RUN/cmu-course" "$RUN/cmu-release" --compare-previous
```

原字形、拉丁字母名以及 /faɪ/ 与 /fiː/ 的同句对照可独立复现。

```sh
python examples/m1/probe_greek_ssml_input.py "$RUN/phi-input-probe" --only image-ay-typed image-iy-typed image-ay-untyped image-latin-ipa-ay image-latin-ipa-iy
```

用本版正式词表试听其余九个图示字母时，下面的命令生成三句中文数学讲解、连续试听 WAV 及 `chart-sentences.json`。记录中可逐项核对 β 和 θ 的英式音标、Σ 的字母名，以及豆包返回的整句字幕和词时标。

```sh
python examples/m1/sample_greek_chart.py "$RUN/chart-nine"
```

### 归档公式篇的局部复听

以下流程用于复现早期公式篇。该版的 `reading_evidence` 记录课程检索结果，CMU 整句候选与同声线英语载句的局部返修音频并列保存。局部返修用原句录音定位，按声线、原句哈希和实际词界固定。旧计划重跑 `narrate synthesize` 会验证所选录音。上面的 `prepare` 可从该版派生新的整句 IPA 工程。[Cambridge Dictionary 的 sci-fi](https://dictionary.cambridge.org/pronunciation/english/sci-fi)

以下命令在 `engine` 下运行。`SOURCE` 指向 12 月 1 日讲写修订的豆包工程，`RUN` 指向本次试验目录。新课程的录音需要单独定位声窗。

```sh
export PYTHONPATH="$PWD"
python examples/m1/probe_classroom_cmu.py "$SOURCE" "$RUN/cmu-real" --all
python examples/m1/probe_phi_donors.py "$RUN/english-donors"
python examples/m1/extract_phi_donors.py "$RUN/english-donors"
python examples/m1/repair_phi.py "$SOURCE" "$RUN/english-donors/scifi-syllable.json" "$RUN/repaired"
python examples/m1/export_greek_review.py "$SOURCE" "$RUN/repaired" "$RUN/review" --native-trial "$RUN/cmu-real"
bin/handwriting-board narrate qa --project "$RUN/repaired" --quality final
```

### 已确认读音的音色修订

教师已听准 φ 后，可从保存了该次选择的豆包工程派生新版。程序保留被认可的音节作为发音来源，分别利用每次出现时前后中文的音高、音量和原句节奏，调整元音的声调走势与收尾。原句中的取音范围及声线由项目里的录音记录校验。新版按听者反馈单独验收音色。

```sh
python -m pip install praat-parselmouth==0.4.6
python examples/m1/adapt_phi_voice.py "$ACCEPTED_PROJECT" "$RUN/contextual" --match-vowel-reference
bin/handwriting-board narrate synthesize --project "$RUN/contextual" --provider doubao
python examples/m1/export_greek_review.py "$ACCEPTED_PROJECT" "$RUN/contextual" "$RUN/listening" --compare-previous
bin/handwriting-board narrate qa --project "$RUN/contextual" --quality final
```

在“φ 一在……、φ 二在……”的讲稿中，`--match-vowel-reference` 选取对应“在”的有声元音作为逐处音色参考。处理记录保存参考词的样本范围和哈希。试听文件《同一句-先上版后新版》从前后两个版本的成片分别解码，中间留一秒空白。《成片原句-φ一和φ二》收录新版的连续课堂语音。

## 导出归档基线

```sh
python build_blind.py --pages /path/to/archive/current/pages --baseline-only --output /path/to/new-baseline
```

基线使用归档的 24 kHz 单声道 PCM 和讲稿中的句后停顿。公式篇 79.874 秒，例题篇 76.786 秒。成片等待书写的静音不进入纯音频比较。组织者记录保留来源、文件及 PCM 哈希核验、时间轴样本数核对和基线响度。此模式另外导出将来可用的三组空白评分表。

## 组装匿名对照

每个候选目录提供 15 个以语义单元首个 cue 命名的 WAV 和 `manifest.json`。WAV 必须是 24 kHz、单声道、16 位 PCM。清单示意如下，实际需要填入全部语义单元、完整原文、真实模型及音色和文件哈希。

```json
{
  "units": [
    {
      "id": "p1_01",
      "text": "累次积分。累次积分，是把二重积分化成两个定积分，依次计算。",
      "model": "<实际模型>",
      "voice": "<实际音色>",
      "audio_sha256": "<完整 WAV 的 SHA-256>"
    }
  ]
}
```

```sh
python build_blind.py --pages /path/to/archive/current/pages --candidate doubao=/path/to/doubao --candidate qwen=/path/to/qwen --output /path/to/new-comparison
```

每篇独立打乱代码。片段在 BS.1770 整合响度上匹配至共同目标，按各自原始动态使用一次固定增益，留 2 dB 样本峰值余量，再核对输出响度。源录音、模型、音色、整句分组与盲码保存在“组织者”目录。仅分发“听者”目录。每种方案的讲稿实词和组间停顿一致，各自保留句内韵律。跨厂商偏好同时包含声线和分段方式的影响。

## 回收评分

“听者”内的说明和两张 CSV 提供 2 名数学教师、3 名学生的个人播放顺序、自然度、连贯性、节奏、误读定位和两两偏好。每人可使用独立副本。收回后将所有评分表和偏好表分别传给汇总器。

```sh
python summarize_listening.py --key '对照/组织者/揭盲与电平.json' --ratings 回收/*评分.csv --preferences 回收/*偏好.csv --output 听评汇总.json
```

空白回表保留“待人工听评”，部分回表保留人数和缺失数量。核对关键数学错误、课程读法和个别差评后，再决定是否选用主后端。

## 回归检查

```sh
python test_blind.py /path/to/archive/current/pages
```

测试在临时目录使用人工正弦信号核对匿名、电平、缺失资产和回表处理，结束后自动清理。
