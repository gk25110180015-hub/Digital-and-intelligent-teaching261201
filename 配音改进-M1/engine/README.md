# 数学板书视频 Agent

输入图片、多页 PDF、LaTeX、Markdown 或纯文本，得到一份可编辑的分镜、逐页动画时间轴、720p 预览、1080p 视频和解码质检报告。Codex 可通过 `$handwriting-board` 调用同一套命令。

制作带配音的教学视频时，默认以用户确认的《豆包-公式篇-φ连读版.mp4》为基准。团子声线整句讲解，φ 连读 /faɪ/ 与中文下标。[课程配音规则与制作命令](references/narration.md)

## 在已部署服务器复现四图样例

以下命令在 `BOARD_USER@BOARD_HOST` 的终端运行。完整样例成品位于 `~/codex-workspace/board-video-runs/cumulative_integrals_20261123_1147`。

```bash
cd ~/codex-workspace/handwriting-board
project="$HOME/codex-workspace/board-video-runs/integrals-$(date +%Y%m%d-%H%M%S)"
bin/handwriting-board plan --input sample-input --output "$project" --grouping '1,2;3,4'
bin/handwriting-board show --project "$project"
bin/handwriting-board validate --project "$project"
bin/handwriting-board render --project "$project" --quality preview
bin/handwriting-board render --project "$project" --quality final
bin/handwriting-board qa --project "$project"
~/miniconda3/envs/myenv/bin/python -m handwriting_board.math_audit "$project"
```

已登记的四张原图按 SHA-256 匹配校对稿。显式传入多个文件时，CLI 使用调用者给出的顺序。手工分组页码从 1 开始；Python API 和 `project.yaml` 中的数组下标从 0 开始。每页放入一个组。使用 `--input 图片1 图片2` 指定顺序。可只传一个目录。项目中的 `input/` 保存原始素材，`ir/` 保存页面对象，`logs/timeline-final.json` 保存实际成片的时间轴。单页内容或设置改变时，渲染器按内容重新选择页面缓存。

## 输入与审阅

| 输入 | 处理方式 |
| --- | --- |
| 图片、扫描 PDF | 校正方向和透明通道，识别行区，调用 Tesseract。泛用扫描件保留原图和待核对候选。已知样例可直接与逐项校对的原图记录比对。 |
| 带文本层的 PDF | Poppler 逐页提取文字位置并栅格化，图片页改用 OCR。坐标和 PDF 页码写入页面 IR。 |
| LaTeX、Markdown | 直接读取结构与公式源。支持标题、混排行内公式、列表、定理和证明、矩阵与对齐环境、本地栅格插图。对自定义宏、未支持环境及缺失图形保留源码并提示复核。复杂 TikZ 可提供已编译 PDF 以保留绘图。 |
| 纯文本 | `plan --text '计算 1+2=3。'` 或 `--input 讲义.txt` 生成待审分镜。自然语言中的数学描述可经规则或显式启用的模型生成候选表达式。 |

用 `show` 读取当前 IR 的分镜。可在工作台编辑，或直接修改 `ir/*.json` 后运行 `validate`。确认指定行时执行 `bin/handwriting-board approve --project "$project" --elements 1/e001`。用户确认整份计划后可使用 `--elements all`。带审阅要求的内容变化后需要重新确认。截图模式下，修改转写影响校对记录；修改最终可见文字需编辑源图，或使用结构化讲义重新排版。

## 动画与配置

- 原图复刻以原像素作为每页完成画面。四图样例的已核对汉字采用原图字框与授权中线配准，积分号沿图像中心线推进，部分横线采用手工方向模板。其余字符或未配准区域按像素显现。笔画中线与原字体的对齐属于近似。
- 结构化源经过 `vector_parser.py`、`vector_layout.py` 和 `vector.py` 生成语法树、空间排版、笔画及依赖。分子、分母、分数线、根号、积分主体、上下标和矩阵行列可独立调度。常用符号使用项目模板，汉字优先使用许可笔顺，缺失时采用系统字体轮廓。可使用 `vector.to_svg` 导出路径。
- `project.yaml` 使用兼容 YAML 的 JSON。可调 `speed`、`pause`、`hold`、`fps`、`pen`、`background`、`mode`。速度 1 为标准，2 为两倍速。背景可选 `original`、`white`、`blackboard` 或十六进制颜色。每行支持 `duration`、`pause_after`、`writing_speed`。结构化源支持 `glyph_outline`，截图优先使用忠实保留原版式的 `auto` 或 `page_reveal`。显示笔尖时，仅在有路径的时间段绘制。
- QA 的 `motion_sources` 和 `motion_levels` 记录逐页实际策略。来源包含原图显现、授权笔顺、人工数学模板和字体轮廓。截图样例另有 SHA-256、逐字转写比对、逐公式 TeX 编译和 SVG 审计；泛用材料的数学正确性还依赖审阅。

## 模型接口

离线样例不需要 API。对陌生截图可在 `plan` 添加 `--vision`，对纯文本添加 `--planner`。进程从 `BOARD_API_KEY` 读取密钥，通过 `BOARD_BASE_URL`、`BOARD_MODEL`、`BOARD_API_TIMEOUT` 配置服务、模型与超时。本次服务器使用提供的接口完成了两次实测。纯文本“求 x 的平方。”生成候选式 `x^2`，合成图片生成候选式 `x+1=2`，两者均进入待确认状态。模型生成的视觉行必须与输入区域 ID 完整对应，纯文本步骤须按原顺序、完整引用原文。

## 浏览器工作台

服务器工作台监听 `127.0.0.1:8765`，支持上传、编辑分镜、确认、预览、最终渲染、查看状态、失败重试及下载。用下面的命令在本机建立转发；终端会打印带当前会话口令的本地访问链接。浏览器打开该链接，使用期间保持 SSH 会话开启。

```bash
ssh -t -L 8765:127.0.0.1:8765 BOARD_USER@BOARD_HOST 'cat ~/codex-workspace/handwriting-board/.tools/workbench/access.log && exec bash -l'
```

任务根目录为 `~/codex-workspace/board-private-jobs`，权限 0700。按操作系统用户及任务 ID 隔离，队列依次执行，重启后可重试中断作业。服务由当前账号进程运行。服务器重新开机后，可重新启动并获取新的会话链接：

```bash
cd ~/codex-workspace/handwriting-board
umask 077
export PATH="$PWD/.tools/root/usr/bin:$HOME/miniconda3/envs/myenv/bin:$PATH"
export LD_LIBRARY_PATH="$PWD/.tools/root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export TESSDATA_PREFIX="$PWD/.tools/root/usr/share/tesseract-ocr/5/tessdata"
nohup python -u -m handwriting_board.workbench --root ~/codex-workspace/board-private-jobs --port 8765 >.tools/workbench/access.log 2>&1 </dev/null &
```

## 运行环境与测试

服务器复用 Python 3.12.13 的 `myenv`、系统 FFmpeg 6.1.1、Poppler、Noto CJK、已有教学项目中的 Tectonic 和缓存。Tesseract 5.3.4、简体中文和英文识别数据、TeX Live 的补充字体定义安装在项目的 `.tools/`。编码使用 CPU。复现测试使用 `BOARD_SAMPLE_DIR="$PWD/sample-input" ~/miniconda3/envs/myenv/bin/python -m unittest discover -s tests -v`。

新环境可用 Python 3.11+ 虚拟环境安装 `requirements.txt`；另备 FFmpeg、ffprobe、Poppler 和支持中文的字体。运行完整 OCR 需要 Tesseract 和对应语言包。CLI 优先使用 `BOARD_PYTHON`、项目 `.venv/bin/python` 或记录在 `.tools/python` 中的解释器。本地源码自带覆盖样例的笔顺子集，可用 `python bin/install_hanzi_data.py` 安装校验过的 2.0.1 全量数据。额外字库可通过 `HANZI_DATA_DIR` 指定。[字符数据许可](https://hanziwriter.org/license.html)

```python
from handwriting_board.pipeline import create_project, render_project

project = create_project(["page1.png", "page2.png"], "work", grouping=[[0, 1]])
# 先展示 storyboard.json，处理待确认分区，再调用渲染。
render_project(project, quality="preview")
```

## Phase C 轮廓与中线渲染

该模式使用 Make Me a Hanzi 的原始 graphics.txt。固定提交是 `bddc96d41bef78427ed0e034e9f7e31d71fd1b92`。本地和服务器的 `handwriting_board/phasec_data/manifest.json` 记录上游文件哈希、原始行号、单字哈希、笔数及四页字符出现次数。每个字符文件是一条未经改写的上游记录，随附 COPYING 以及全部五种上游 APL 许可文本。[固定版本](https://github.com/skishore/makemeahanzi/tree/bddc96d41bef78427ed0e034e9f7e31d71fd1b92)

每笔用中线的弧长驱动笔尖，在对应 SVG 笔画轮廓内逐渐上墨。数学符号采用项目定义的中心线，分子、分母、上下标、积分限等沿数学语法树布局。项目设置用 `mode: phase_c`，每行样式可用 `symbol_style: bottom_up_integrals` 选择另一种积分号笔向。默认每笔至少占三帧。短片和完整课件使用同一个逐笔调度器。四页课件保留行序、公式及色块，并根据汉字字形和符号模板重新排版。

以下命令在服务器 `~/codex-workspace/handwriting-board` 运行。使用新的输出目录，或在已经建好的工程中直接运行 render 和 qa。

```bash
cd ~/codex-workspace/handwriting-board
export PATH="$HOME/miniconda3/envs/myenv/bin:$PATH"
python -m handwriting_board.phasec_project pilot --output /tmp/board-pilot
bin/handwriting-board render --project /tmp/board-pilot --quality final
bin/handwriting-board qa --project /tmp/board-pilot
python -m handwriting_board.phasec_audit /tmp/board-pilot --quality final
python -m handwriting_board.phasec_pen_audit /tmp/board-pilot --quality final

python -m handwriting_board.phasec_project pages --input sample-input --output /tmp/board-pages
bin/handwriting-board render --project /tmp/board-pages --quality preview
bin/handwriting-board qa --project /tmp/board-pages --quality preview
python -m handwriting_board.phasec_audit /tmp/board-pages --quality preview
python -m handwriting_board.math_audit /tmp/board-pages
```

审阅者选择放大公式、加快正文并调整笔形时，用教学版预设创建另一个工程，便于两版并看。四页样例用下面的命令。逐笔短片同样支持 `--presentation teaching`。

```bash
python -m handwriting_board.phasec_project pages --presentation teaching --input sample-input --output /tmp/board-pages-teaching
bin/handwriting-board render --project /tmp/board-pages-teaching --quality preview
bin/handwriting-board qa --project /tmp/board-pages-teaching --quality preview
python -m handwriting_board.phasec_audit /tmp/board-pages-teaching --quality preview
python -m handwriting_board.math_audit /tmp/board-pages-teaching
```

教学版为独立公式扩大书写区域，将上下标调到主体字号的 80%，并对齐例题推导中的等号。普通文字加快，最短一笔占两帧。行内数学和独立公式沿用原版逐笔帧数。汉字沿上游轮廓单侧加墨字身的 8/1024，积分号采用起收钩更深的中心线。IR 在 `source_region` 保留原图位置，在 `bbox` 记录教学版的书写位置。

`phasec_audit` 需要 librsvg 的 `rsvg-convert`，会从上游 SVG 独立绘图、核对实际 MP4 解码帧并比较笔形和中线顺序；`qa` 同时检查编码、时间轴和解码末帧。审阅完整预览后，可将最后两个视频命令和笔形核验命令的质量改为 `final`。服务器原始字库在 `.tools/phasec/makemeahanzi/`。可在新环境从固定版本用以下命令重建索引，或为其他讲义导出更多字。

```bash
python bin/import_phasec.py .tools/phasec/makemeahanzi
python bin/import_phasec.py .tools/phasec/makemeahanzi --all --output /tmp/board-all-hanzi
export PHASEC_HANZI_DIR=/tmp/board-all-hanzi
```

服务器已在 `.tools/phasec/full-index/` 建立 9,574 条原始图形的完整索引，CLI 和已启动的工作台使用该索引。部署在其他机器时可先使用随源码提供的样例子集。遇到缺字或缺模板时，Phase C 会报告对应字符。新讲义可使用同一 `plan --mode phase_c` 入口。新符号模板的作者、版本、适用笔向与审查信息由 `phasec_symbols.template_metadata` 提供。
