# 数学课程词界与读音资料

zh-calculus.json 保存课程选定的术语和可扩展的读音规则。protected_terms 按从左至右、同起点最长匹配保护词界；对 pronunciation_spans 先按 priority、再按长度选择。语言层可分别指定中文声调或英语 IPA。二重积分后紧跟“化成/化为”时，在整个术语后登记短停顿。新稿合成先生成完整术语单元，保护词后遇到“然后”“接着”等转折承接词时，短停顿落在整词末尾。复合词内的指定音节属于同一单元。未指定音素的普通术语使用合成声线读音。数学专用“撇”和 phi/psi 通过本句所绑定的板书语义对象识别。朗读与原式、路径分别保存。

- 二重积分、累次积分、积分区域、曲线等词界参考高校课程资料，词表由本项目整理。[清华大学出版社教学材料](https://www.tup.tsinghua.edu.cn/upload/books/yz/054689-01.pdf) · [齐鲁工业大学数学课程大纲](https://slx.qlu.edu.cn/_t1249/2020/0915/c13613a155037/page.htm)
- 二重积分 chóng、曲线 qǔ、做差/作差 chā、导数撇 piě 按用户对这门课的指定保存。通用《重编国语辞典修订本》将“曲线”列作 qū xiàn，因此 qǔ 标记为课程覆盖。[辞典词条](https://dict.revised.moe.edu.tw/dictView.jsp?ID=102899)
- 课堂采用英语字母名。φ、ϕ 对应 phi，ψ 对应 psi。字母表中的小写、大写与变体通过 Unicode 和现有 LaTeX 解析器识别。此处处理已确认的结构化公式。[Unicode 希腊字母和科普特文字符表](https://www.unicode.org/Public/UCD/latest/charts/nameslist/0370/) · [牛津数学系《How to Write Mathematics》附录 A](https://www.maths.ox.ac.uk/system/files/attachments/How%20to%20write%20mathematics.pdf)
- 已下载 CMUdict 1.1.1 发行包，保留原词典哈希、上游数据许可和项目用到的美式英语读法。phi 为 F AY1，psi 为 S AY1。greek-letters.json 收录 24 个字母名称和符号，english_phones 为空表示该发行包没有可用的同义英语词条；xi 的同形人名条目已排除。全局表用于数学节点识别，本次听辨验证仅覆盖成片中实际出现的声音。[CMUdict 项目](https://github.com/cmusphinx/cmudict) · [固定版本发行包](https://pypi.org/project/cmudict/1.1.1/)
