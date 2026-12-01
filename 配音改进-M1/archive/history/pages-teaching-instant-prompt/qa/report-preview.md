# 数学板书视频质量检查

结果为 **通过**。

用解码帧核对静态笔画合成、页首、停留和内容清单。截图提供原文与布局坐标。

汉字每笔按配对中线渐显上游笔画外形；数学符号按教学模板和公式语法树调度。

| 成品 | 编码 | 分辨率 | 帧率 | 时长（秒） |
|---|---|---:|---:|---:|
| preview/01_累次积分公式.mp4 | h264 | 1280 × 720 | 25/1 | 152.800000 |
| preview/02_累次积分例题.mp4 | h264 | 1280 × 720 | 25/1 | 108.760000 |

## preview/01_累次积分公式.mp4

- page_01 核对 11 个元素，笔迹像素召回率 100.00%，整页平均像素误差 0.59，末页停留 2.00 秒。
  按轨迹或显现单元计数，动画等级为 stroke_template (762)。
  轨迹与显现来源为 makemeahanzi/graphics.txt (591), designed_symbol_template (171)。
- page_02 核对 8 个元素，笔迹像素召回率 100.00%，整页平均像素误差 0.48，末页停留 2.00 秒。
  按轨迹或显现单元计数，动画等级为 stroke_template (504)。
  轨迹与显现来源为 makemeahanzi/graphics.txt (333), designed_symbol_template (171)。

## preview/02_累次积分例题.mp4

- page_03 核对 10 个元素，笔迹像素召回率 100.00%，整页平均像素误差 0.29，末页停留 2.00 秒。
  按轨迹或显现单元计数，动画等级为 stroke_template (479)。
  轨迹与显现来源为 makemeahanzi/graphics.txt (300), designed_symbol_template (179)。
  页首完整显示 e001, e002, e003, e004，已核对题面与背景。
- page_04 核对 12 个元素，笔迹像素召回率 100.00%，整页平均像素误差 0.28，末页停留 2.00 秒。
  按轨迹或显现单元计数，动画等级为 stroke_template (725)。
  轨迹与显现来源为 makemeahanzi/graphics.txt (618), designed_symbol_template (107)。
  页首完整显示 e001, e002, e003, e004，已核对题面与背景。

完整的分区笔迹指标、上下限与分数等公式 token 见同目录 report.json。
