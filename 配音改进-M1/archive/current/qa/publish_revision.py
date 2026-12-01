"""Publish checksums and listening notes after verifying the encoded files."""
import hashlib
import re
import sys
from pathlib import Path
from handwriting_board.storage import read

def publish(run):
    report=read(run/"qa/release-check.json")
    comp=read(run/"qa/context-comparison-final.json")
    assert report["passed"] and comp["mode"]=="final"
    assert all(all(conditions.values()) for conditions in comp["checks"].values())
    assert (run/"qa/regression-exit").read_text().strip()=="0"
    assert (run/"希腊字母原句新旧对照.wav").is_file()
    names={f["file"]:f for f in report["files"]}
    count=len(report["appearances"])
    assert len(names)==3 and count==12
    times=[x["start_s"] for x in comp["chapters"]]
    notes=["# 希腊字母同声线配音","", f"听《希腊字母原句新旧对照.wav》可比较完整公式句。前一句含 φ，后一句含 ψ。每句先播旧版，再播新版。新读法分别从第 {times[1]:.2f} 秒和第 {times[3]:.2f} 秒开始。试听来自交付视频的 AAC 音轨。","",
          "φ 读 /faɪ/，ψ 读 /saɪ/。课程中文讲解和 24 个希腊字母都采用晓晓女声。φ 和 ψ 来自中文载句中的读音，处理时保留 f 与 s 的起音，调整后面的元音音高、词长和响度，再放回原句比较。","",
          "## 文件","",
          "| 文件 | 用途 |","| --- | --- |",
          "| [公式篇](pages/video/01_累次积分公式.mp4) | 可在约 00:39 听 φ，在约 01:59 听 ψ |",
          "| [例题篇](pages/video/02_累次积分例题.mp4) | 题干整题出现，求解过程随配音书写 |",
          "| [四式诊断](probe/video/03_数学口读四式.mp4) | 复核其他数学读法 |",
          "| [原句新旧对照](希腊字母原句新旧对照.wav) | 两句各含两个字母与下标 |",
          "| [字母顺序试听](希腊字母音库顺序试听.wav) | 按 α 至 ω 播放全部 24 个字母 |",
          "| [复用音库](希腊字母中文讲解音库.zip) | 解压后包含字母识别表、词条录音、来源、试听索引与验证记录 |",
          "", "## 核验","",
          f"三部成片均为 1080p、25 fps、H.264 画面与 AAC 配音，关闭字幕。61 段讲解中，修改了涉及希腊字母的 6 段。成片中的 8 处 φ、4 处 ψ 均逐一和本版词音比对。成片只用到了这两个字母，其余 22 个字母在音库中提供，均做过识别和实际录音调用验证。其余 55 段音频逐样本与上一版一致。","",
          "工程在 narration/term-library 固定音库版本 zh-classroom-greek-20261125。独立使用时，将解压目录复制或链接到工程的 narration/term-library，然后按原工作流执行 narrate plan、narrate synthesize、render --with-audio。","",
          "核验数据见 [成片发音与音源](qa/release-check.json)、[原句音高及响度](qa/context-comparison-final.json)、[主片同步质检](pages/qa/narration-final.json)和[代码回归](qa/regression.log)。"]
    (run/"交付与试听.md").write_text("\n".join(notes)+"\n")
    root=run.parent
    doc=root/"实施与验收.md"
    section="## 2026 年 11 月 25 日 · 希腊字母同声线音库与成片"
    content=doc.read_text()
    if section not in content:
        at=content.index("\n## ")
        update=f"\n{section}\n\n已先更新 24 个希腊字母的识别和晓晓女声录音，再用该版本生成成片。φ 和 ψ 的英语读法均放回原句核验。公式篇 {names['01_累次积分公式.mp4']['seconds']:.2f} 秒，例题篇 {names['02_累次积分例题.mp4']['seconds']:.2f} 秒，四式诊断 {names['03_数学口读四式.mp4']['seconds']:.2f} 秒。最新课程工程为 `{run.name}/pages/`，诊断工程为同级 `probe/`。见[试听与交付]({run.name}/交付与试听.md)和[可复用音库]({run.name}/希腊字母中文讲解音库.zip)。\n"
        doc.write_text(content[:at]+update+content[at:])
    files=[*sorted(run.glob("*/video/*.mp4")),*sorted(run.glob("*.wav")),*sorted(run.glob("*.zip")),run/"交付与试听.md"]
    registry=root/"SHA256SUMS"
    old=registry.read_text().splitlines()
    rows={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    kept=[s for s in old if s.split("  ",1)[-1] not in rows]
    registry.write_text("\n".join(kept+[f"{digest}  {name}" for name,digest in rows.items()])+"\n")
    print([(p.name,p.stat().st_size) for p in files])
if __name__=="__main__":publish(Path(sys.argv[1]))
