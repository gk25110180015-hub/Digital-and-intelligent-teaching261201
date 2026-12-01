# Phase C 可行性调研与两组样例实施记录

日期：2026-11-23

**服务器续作（2026-11-23）**　下文记录了第一次调研时遇到的下载失败。后续已在指定服务器取得固定提交的原始 `graphics.txt` 和许可，完成四页全量字符查询、1080p 逐笔验证短片及两段 720p 完整预览。短片 65 笔的结束帧和 195 个笔中帧均已核验。最新结果、视频和逐项指标见[服务器实施与验收](PhaseC成果/实施与验收.md)。

首轮审阅后，又按用户选择生成了同时调整笔形、布局和速度的教学版。公式和例题两片分别为 152.80 秒和 146.52 秒，原有的 601 笔数学书写时长逐笔保留。[教学版预览与核验](PhaseC成果/实施与验收.md#最新教学调整版)

## 1. 结论先行

已完成全网资料检索、数据源与许可核查、四张原始测试图片的本地可用性检查，以及本地渲染环境检查。

**本轮没有把两段视频冒充为 Phase C 成品。** 当前执行容器可以读取四张图片，并具备 Python、OpenCV、FFmpeg、XeLaTeX 和中文字体；但执行容器无法访问 GitHub/raw.githubusercontent.com，`requests` 和容器下载均出现 DNS 解析失败。因此，无法在当前运行环境中取得 Make Me a Hanzi 的逐笔画数据文件。若改用字体轮廓或像素显现来代替真实笔顺，会违背 Phase C 的定义。

因此，本轮完成的是：找到可用且许可边界明确的汉字真实笔顺数据源，验证其数据结构，确定数学符号路径的工程方案，并形成可在服务器联网环境执行的落地工作流。**尚未完成两组视频的真实汉字笔顺 + 数学符号逐笔画端到端渲染。**

## 2. 汉字真实笔顺数据源

### 2.1 首选：Make Me a Hanzi

项目地址：

- https://github.com/skishore/makemeahanzi
- 数据说明：https://github.com/skishore/makemeahanzi#format
- Hanzi Writer Data：https://github.com/chanind/hanzi-writer-data
- 动画引擎：https://github.com/chanind/hanzi-writer

Make Me a Hanzi 提供 9000 多个常用简体、繁体汉字的笔画顺序矢量图形。`graphics.txt` 是按行分隔的 JSON；每条记录包含：

- `character`：汉字；
- `strokes`：按正确笔顺排列的 SVG path；
- `medians`：与每一笔对应的中线点序列。

数据坐标系为 1024×1024，Y 轴方向与常见 SVG 屏幕坐标相反。官方说明建议使用如下变换：

```xml
<g transform="scale(1, -1) translate(0, -900)">
  <path d="..."/>
</g>
```

这意味着数据不只是每个字的静态轮廓，而是每一笔的独立矢量轮廓及其中心线，可用于真正的逐笔书写动画。中心线可用于笔尖运动，stroke outline 可用于显示实际笔画形状。

### 2.2 许可注意事项

Hanzi Writer 的程序代码是 MIT；其使用的汉字笔画数据源自 Make Me a Hanzi / Arphic 字体数据，数据按 Arphic Public License（APL）分发。**不能因为 Hanzi Writer 代码是 MIT，就把笔画数据也标成 MIT。**

若项目下载、修改或再分发笔画数据：
- 保留 APL 原文及来源声明；
- 记录数据版本、下载时间、修改内容；
- 修改后的相关笔画数据按 APL 要求处理；
- 将程序代码与笔画数据分开记录许可证；
- 商业部署前由项目负责人核对完整许可文本。

本项目建议直接使用上游 `hanzi-writer-data` 或 Make Me a Hanzi 的数据，并在 `assets/stroke_data/hanzi/NOTICE.md` 记录来源、版本和许可。

## 3. 数学符号笔画路径：与汉字数据分开建设

本轮检索未找到一个覆盖本样例所有数学符号、具有统一许可且可直接作为标准数学笔顺的权威开源数据集。不能把字体 glyph 的轮廓描边说成真实数学书写笔顺。

建议建立项目自有的 `math-stroke-templates`。由数学对象模板库提供明确、可审查的中心线笔画路径和顺序。优先覆盖本例：

- 基本运算：`+`、`-`、`=`；
- 关系符号：`≤`、`≥`、`∈`；
- 积分类：`∫`、`∬`；
- 括号：`()`, `[]`, `{}`；
- 分数线、根号；
- 希腊字母：`φ`、`ψ`；
- 拉丁字母、数字；
- 上下标及微分符号；
- 数学函数与区域描述中出现的逗号、竖线等标点。

每个模板应有：
- 规范化 viewBox；
- 多条中心线 stroke；
- 每笔方向和顺序；
- 笔画间依赖关系；
- 笔尖路径采样；
- 数据作者、版本、审查状态；
- 自动化预览和单元测试。

数学符号模板的顺序应是教学书写约定，不应宣称存在唯一国际标准笔顺。对有多种自然写法的符号，应支持风格配置。

## 4. 两组测试图片的真实实施策略

输入顺序：

1. `image(20261123-021729).png`
2. `image(20261123-021745).png`
3. `image(20261123-021910).png`
4. `image(20261123-021923).png`

输出分组：

- 样例 A：图片 1 → 图片 2（累次积分公式讲解）
- 样例 B：图片 3 → 图片 4（累次积分例题）

### 4.1 识别与分解

对每张图做 OCR / 公式识别，生成元素列表：
- 中文字符序列；
- 数学 token；
- LaTeX 公式 AST；
- 元素 bbox；
- 阅读顺序；
- 颜色、字号和页面位置。

每个中文字符查询 Make Me a Hanzi 数据。每个数学 token 查询数学符号模板库。公式 AST 将对象组织成依赖图。

### 4.2 笔画级时间轴

对于一个中文字符：
1. 按数据记录的 `strokes` 顺序取出笔画；
2. 用 `medians` 作为笔尖运动路径；
3. 根据中线长度分配书写时长；
4. 笔尖移动时，逐渐显示对应笔画轮廓；
5. 字符完成后进入下一个字符。

对于数学公式：
1. 解析 LaTeX 结构；
2. 分解为积分号、上下限、变量、括号、被积函数、微分等数学对象；
3. 根据模板 stroke 顺序绘制对象；
4. 按公式语法依赖和视觉阅读顺序安排对象；
5. 公式完成后进行整体停顿。

注意：分数、根号、上下标和积分上下限不能简单按截图像素从左向右扫描；需要由数学结构控制书写次序。

### 4.3 两种动画必须共用时间轴

中文笔画、数学符号笔画、几何路径、笔尖位置、停顿和页面切换都进入同一 Timeline。渲染时将 stroke 的完成比例映射到路径长度；对中心线采用弧长参数化，避免速度因路径采样点密度而忽快忽慢。

## 5. 本轮实际工具与检查结果

| 工具/资源 | 本轮用途 | 结果 |
|---|---|---|
| Web 搜索 | 检索 Make Me a Hanzi、Hanzi Writer、许可与数据说明 | 成功 |
| GitHub 网页内容读取 | 核对 `graphics.txt` schema、`strokes`、`medians` 与坐标系 | 成功 |
| Python / PIL | 检查四张源图是否存在及尺寸 | 成功，约 2048×1070 |
| OpenCV | 前一轮已用于图像行块分析和显现样例 | 可用 |
| FFmpeg | 检查视频编码能力 | 可用 |
| XeLaTeX | 检查数学排版工具 | 可用 |
| `fc-list` | 检查中文字体 | 可用，含 Noto CJK 与 AR PL 字体 |
| Python `requests` | 尝试下载 `graphics.txt` | 失败：DNS 无法解析 raw.githubusercontent.com |
| `container.download` | 尝试下载同一数据文件 | 失败：下载不可达 |

## 6. 当前限制与下一步可执行方案

当前限制不是算法上无法实现，而是本轮代码执行环境不能连接 GitHub 下载原始笔画数据。Web 检索能阅读项目说明，但不能把大体量数据文件直接注入本地 Python 渲染进程。

建议在用户的联网服务器上执行：

```bash
mkdir -p assets/stroke_data/hanzi
git clone https://github.com/skishore/makemeahanzi.git \
  assets/stroke_data/hanzi/makemeahanzi

# 或采用 Hanzi Writer Data 的上游数据包；具体版本固定后写入 lock/manifest。
```

随后：
1. 核验并保留 APL 许可文件；
2. 解析 `graphics.txt`，提取本次四页中出现的所有汉字；
3. 生成按字符索引的本地 stroke JSON；
4. 为本例建立数学符号模板；
5. 将四张图转成统一 IR；
6. 先生成低分辨率逐笔画预览；
7. 逐字核对笔顺、逐符号核对路径；
8. 用户确认后渲染两段最终视频；
9. 输出 QA 报告、来源清单与复现配置。

如果服务器无法直接访问 GitHub，可由用户在可联网机器下载上游仓库压缩包，再上传到服务器。不要用未经核验的第三方镜像替代上游数据。

## 7. 资料来源

1. Make Me a Hanzi 官方仓库与数据格式说明：  
   https://github.com/skishore/makemeahanzi  
   官方说明 `graphics.txt` 中每个字符的 `strokes` 按正确笔顺排序，并提供对应 `medians`。该仓库也说明其图形数据来源及坐标变换。

2. Hanzi Writer 官方仓库：  
   https://github.com/chanind/hanzi-writer  
   说明其为汉字笔顺动画开源库，并指出数据来源为 Make Me a Hanzi；代码 MIT 与笔画数据 APL 分开。

3. Hanzi Writer Data：  
   https://github.com/chanind/hanzi-writer-data

4. Make Me a Hanzi 许可及来源说明：  
   https://github.com/skishore/makemeahanzi/blob/master/COPYING

5. OpenHanzi 数据来源与许可概述（辅助核对）：  
   https://openhanzi.com/en/data-sources/

6. StrokeFox 数据下载及许可说明（辅助核对）：  
   https://strokefox.com/data/

---

## 最终状态

- [x] 已检索真实汉字笔顺数据源
- [x] 已核对汉字 stroke / median 数据结构
- [x] 已核对坐标系与变换方式
- [x] 已区分程序代码许可与数据许可
- [x] 已确定数学符号路径模板的建设方式
- [x] 已检查四张输入图片和本地视频工具链
- [ ] 尚未成功下载汉字真实笔顺数据
- [ ] 尚未完成两个样例的 Phase C 真实笔画级视频
- [ ] 尚未完成全页中文与数学对象的逐笔画人工验收

**不得将本轮记录描述为 Phase C 已完成。**
