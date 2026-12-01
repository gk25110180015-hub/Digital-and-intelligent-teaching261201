# 数学课程词界与读音资料

zh-calculus.json 保存课程选定的术语和可扩展的读音规则。protected_terms 按从左至右、同起点最长匹配保护词界；对 pronunciation_spans 先按 priority、再按长度选择。语言层可分别指定中文声调或英语 IPA。二重积分后紧跟“化成/化为”时，在整个术语后登记短停顿。新稿合成先生成完整术语单元，保护词后遇到“然后”“接着”等转折承接词时，短停顿落在整词末尾。复合词内的指定音节属于同一单元。未指定音素的普通术语使用合成声线读音。数学专用“撇”和 phi/psi 通过本句所绑定的板书语义对象识别。朗读与原式、路径分别保存。

- 二重积分、累次积分、积分区域、曲线等词界参考高校课程资料，词表由本项目整理。[清华大学出版社教学材料](https://www.tup.tsinghua.edu.cn/upload/books/yz/054689-01.pdf) · [齐鲁工业大学数学课程大纲](https://slx.qlu.edu.cn/_t1249/2020/0915/c13613a155037/page.htm)
- 二重积分 chóng、曲线 qǔ、做差/作差 chā、导数撇 piě 按用户对这门课的指定保存。通用《重编国语辞典修订本》将“曲线”列作 qū xiàn，因此 qǔ 标记为课程覆盖。[辞典词条](https://dict.revised.moe.edu.tw/dictView.jsp?ID=102899)
- 课堂采用英语字母名。φ、ϕ 对应 phi，ψ 对应 psi。字母表中的小写、大写与变体通过 Unicode 和现有 LaTeX 解析器识别。此处处理已确认的结构化公式。[Unicode 希腊字母和科普特文字符表](https://www.unicode.org/Public/UCD/latest/charts/nameslist/0370/) · [牛津数学系《How to Write Mathematics》附录 A](https://www.maths.ox.ac.uk/system/files/attachments/How%20to%20write%20mathematics.pdf)
- 已下载 CMUdict 1.1.1 发行包，保留原词典哈希、上游数据许可和项目用到的美式英语读法。phi 为 F AY1，psi 为 S AY1。greek-letters.json 收录 24 个字母名称和符号，english_phones 为空表示该发行包没有可用的同义英语词条；xi 的同形人名条目已排除。全局表用于数学节点识别，本次听辨验证仅覆盖成片中实际出现的声音。[CMUdict 项目](https://github.com/cmusphinx/cmudict) · [固定版本发行包](https://pypi.org/project/cmudict/1.1.1/)

## 中文女声讲解中的希腊字母

greek-letters.json 的 24 项通过 Unicode 大小写、字形变体和 tex_commands 解析为数学节点。pronunciation 保存本课程的目标音素、term_id 和中文讲解者的 voice。合成按 term_id 从 term-audio.json 读取录音并校验 PCM。释读语言 en-US 表示英语音素，录音声线为中文晓晓 zh-CN-XiaoxiaoNeural。项目 narration/term-library 指向发布的音库时，生成口语计划和配音均读取该版本。无逐笔语义的公式页从原公式树识别数学符号；普通行文里的拉丁拼写需要公式上下文。

课堂采用美式字母名。φ 读 /faɪ/，ψ 读 /saɪ/。ξ 有多种英语读法。本版音库选用美式教学材料可见的 /ziː/；字典也收录 /zaɪ/ 和 /ksaɪ/。[英语字母表](https://www.wm.edu/offices/fsl/student-resources/greek-alphabet-glossary/) · [Oxford Learner’s Dictionaries](https://www.oxfordlearnersdictionaries.com/definition/english/xi)。π、μ、ν、ρ、ξ、χ 的录音分别用 pie、mew、new、row、zee、Kai 诱导同声线英语读音，η 从同声线 beta 的元音起点截出。english_phones 保留原词典数据，pronunciation.phonemes 记录本课选用的音素。英语目标读音参考高校读音资料。[德州大学课程读音表](https://www.cs.utexas.edu/~flame/tmp/chapter01-learn-the-greek-alphabet.html) · [巴斯大学希腊字母表](https://people.bath.ac.uk/ensdasr/greekletters.pdf) · [Colorado School of Mines 托管的字母读音资料](https://www.mines.edu/greek-life/wp-content/uploads/sites/107/2021/02/NPC-Manual-of-Information_2021.pdf)

2026-11-25 的发布目录内，qa/greek-candidates/other-letters.json 记录额外 22 项的原始语音哈希、载词、时长、活动帧响度、峰值及人工听审状态。qa/greek-candidates/routing-24.json 记录 24 个单独公式从板书导入、口语计划到拼入对应真实录音的验证。φ 和 ψ 的课程上下文另有专项检测；其余 22 项通过逐词边界、声线与 PCM 检查，尚待逐项听审。
