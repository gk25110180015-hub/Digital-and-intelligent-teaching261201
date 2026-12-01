# 数学板书视频工程 · 2026-11-30 阶段归档

制作新课程请使用 12 月 1 日确认的豆包 φ 连读配音基准。下文的 `--provider reference` 命令用于复现 11 月已归档的参考录音。[新课程配音规则、正式成片位置和制作命令](engine/references/narration.md)

给下一阶段讨论的阅读入口。当前可复现的成果是一节《累次积分》课。从四张已校对的原图，项目生成两部中文女声讲解的无字幕板书视频。两页例题入场即显示完整题干，解题区跟随讲解逐笔书写。另有一段 11.92 秒的短片，用于检查函数、导数、分数和根式的读法与落笔。成片版本为 11 月 25 日，11 月 30 日重新核对服务器并在独立目录复测。

![同一例题在首帧、推导、第一种解法结果和换序后的实际画面](示范样例/例题关键帧.png)

| 想了解的问题 | 从这里看 |
| --- | --- |
| 服务器架构、功能分别怎么实现？ | [项目架构与实现](项目架构与实现.md)，含一条公式从板书对象到声音和帧的贯穿示例 |
| 汉字笔顺、数学名词、多音字、希腊字母的依据是什么？ | [数据与音库来源](数据与音库来源.md)，区分上游数据、教师指定读法、参考音轨和本项目加工的录音 |
| 视频、声音的实际效果怎样？ | [示范样例与时间点](示范样例/README.md) · [φ、ψ 的成片新旧对照](示范样例/希腊字母原句新旧对照.wav) |
| 代码、工程和证据在哪里？ | [实现](engine/handwriting_board) · [测试](engine/tests) · [当前四页工程](archive/current/pages) · [验收结果](archive/current/qa/release-check.json) |
| 下一阶段如何讨论？ | [可直接发给 GPT Pro 的讨论提纲](下一阶段讨论提纲.md) |

## 当前达到的效果

公式篇 183.92 秒，例题篇 162.44 秒。两部主片共 2,470 笔、57 段讲解，加上短片共 61 段。术语表控制“二重积分 / 化成”的边界以及“曲线、作差、撇”的课程读音。24 个希腊字母都关联到晓晓女声音库。本课用到的 8 个 φ 和 4 个 ψ 均从编码后的成片核对过；其余 22 个通过识别与录音调用验证。关于课堂自然度、陌生页识别和高密度推导的节奏，可分别用听辨、转写审阅和落笔时间来评价。[成片口读核验](archive/current/qa/context-comparison-final.json) · [四页同步质检](archive/current/pages/qa/narration-final.json)

## 归档结构与复现

`engine/` 对应服务器上的 `handwriting-board/`，包含引擎源码、命令行、工作台、测试、已校对输入、词库与运行所需的课程录音。`archive/current/` 对应 `narration-20261125-greek-voice/`，同时收录原来跨目录引用的参考素材、音库、主片和诊断片工程、音频缓存与验收。`datasets/` 保存能离线重建两套完整字形索引的上游数据和许可。`archive/history/` 选录原始设计说明、阶段验收和对照数据。其中的历史链接、服务器文件清单按生成时的目录解释。旧渲染的重复副本、工作台登录状态、Python 环境和操作系统安装包留在部署端。

Linux 复现时使用 Python 3.12、FFmpeg/ffprobe、Fontconfig 和 Noto Sans CJK SC 字体。服务器实测 FFmpeg 6.1.1。仓库中的三个视频可直接播放。以下命令在仓库根目录运行，先复现最短的四式诊断片。将 `probe` 换成 `pages` 即可运行四页课程；渲染会重写该工程的输出，建议在克隆副本中执行。

```bash
python3 -m venv engine/.venv
. engine/.venv/bin/activate
python -m pip install -r engine/requirements.txt
bash restore-data.sh
export BOARD_SAMPLE_DIR="$PWD/engine/sample-input"
course="$PWD/archive/current/probe"
reference="$PWD/archive/current/reference"
engine/bin/handwriting-board validate --project "$course"
engine/bin/handwriting-board narrate plan --project "$course" --reference "$reference"
engine/bin/handwriting-board narrate synthesize --project "$course" --reference "$reference" --provider reference
engine/bin/handwriting-board render --project "$course" --quality final --with-audio
engine/bin/handwriting-board narrate qa --project "$course" --quality final
```

11 月 30 日，原服务器的交付清单 23 项全部匹配，当前代码 84 项测试通过。独立目录从原包重建了 9,574 条 Phase C 笔形索引，用固定音库和参考素材重新合成，主片 57 段与诊断片 4 段的 PCM 摘要全部与交付版一致。对陌生文稿启用在线语音、OCR 或外部模型时，需准备对应服务或运行依赖。清空语音缓存后再次独立重建，61 段 PCM 仍全部匹配，四式诊断片的 MP4 也逐字节一致。[无缓存复测](archive/current/qa/2026-11-30-fresh.log) · [索引与工程复现](archive/current/qa/2026-11-30-reproduction.log) · [测试记录](archive/current/qa/2026-11-30-regression.log) · [部署说明](engine/README.md)

原始输入、上游数据和词典许可见各目录中的说明。归档把连接地址和少数日志中的服务器账户路径改为通用写法。独立音库压缩包同步更新了一条来源路径，词条录音、识别表及其校验信息沿用发布版。
