---
name: handwriting-board
description: 将图片、PDF、LaTeX、Markdown 或自然语言讲义转为可审阅分镜和逐步书写的数学板书视频。用于按数学结构绘制笔画、忠实复刻课件、生成中文课堂口读、同步配音和字幕，调整节奏并复核视频。
---

在本 Skill 目录执行 `bin/handwriting-board`，也可以使用已安装的同名命令。项目内的路径相对于 `project.yaml`。每次新任务选择独立输出目录。

1. 用 `plan --input 路径 --output 工作目录` 建立项目，直接输入文字可用 `--text '原文'`。显式的多个文件按给定顺序，目录中的四张验收图片按内容哈希识别页序。用 `--grouping '1,2;3,4'` 分组。用 `show --project 工作目录` 查看每页的文字、公式、区域、时长和疑点。
2. 向用户展示待审阅的分镜或图片区域，核对积分上下限、变量、分数、根号范围及低置信度标记。在 `ir/*.json` 调整 `content`、`source_tex`、`reading_order`、`bbox` 和 `pause_after`。已授权的原图复刻可沿用原配色、自动混合、标准速度和无笔尖。需要视觉选择时提供原课件／白板／黑板或自定义颜色、动画模式、快慢、光标及分组选项。
3. 纯文本计划、未知 OCR、未知宏或待定推导须经用户确认。根据回复执行 `approve --project 工作目录 --elements 1/e001 2/e002` 或在用户确认全部后使用 `--elements all`。保留原图疑点和不支持的源代码。未知公式可提供重新排版后的 PDF 走像素回退。禁止猜测缺失公式或替用户批准。
4. 执行 `validate --project 工作目录`，然后 `render --project 工作目录 --quality preview`。向用户展示 `preview/preview.mp4` 和 `preview/contact_sheet.png`。修改分镜后可重新渲染。有明确成片要求且无需待定选择时，继续 `render --project 工作目录 --quality final`、`qa --project 工作目录`。
5. 交付 `video/` 内文件、项目配置、可编辑 IR、预览和 QA。查看报告和 `logs/timeline-final.json` 中的笔画来源。区分原图像素、对齐到原图的笔顺中线、人工数学符号模板、字体轮廓。按对象实际来源描述成片。

`--vision` 和 `--planner` 仅在任务允许将素材发送至已配置的服务时启用。它们生成待用户核对的候选内容。离线渲染无需密钥。安装、参数、数据许可和样例复现见 [README.md](README.md)。

要求按真实汉字笔顺和数学中心线书写时，使用 `--mode phase_c`。该模式读取每一笔的上游 SVG 外形和配对中线，缺字或缺少符号模板时报告具体对象。四张已校对课件可直接重建为结构化板书。对其他截图，先取得完整、经确认的结构化转写。指定的汉字与数学符号试片可用 `python -m handwriting_board.phasec_project pilot --output 工作目录` 建项；逐笔解码检查和数据版本见 README 的 Phase C 段落。

涉及配音或边写边读时，按[中文数学口读与同步](references/narration.md)生成口语稿、音轨和配音成片，并核验实际编码结果。
