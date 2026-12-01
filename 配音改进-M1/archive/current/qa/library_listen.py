"""Build an ordered audition and a reusable, checked library package."""
import hashlib
import os
import sys
import wave
from pathlib import Path
from zipfile import ZIP_DEFLATED,ZipFile
from handwriting_board.narration_pronunciation_audio import load_term_library,term_pcm
from handwriting_board.storage import read,save

def build(root):
    libdir=root/"voice-library"
    lib=load_term_library(libdir)
    table=read(libdir/"greek-letters.json")
    path=root/"希腊字母音库顺序试听.wav"
    rows=[]
    md=["# 希腊字母中文讲解音库","",
        "这版音库为中文数学板书讲解配音。试听按希腊字母表顺序播放，各词之间留有 0.45 秒，便于逐个辨认。",
        "", "| 序号 | 字母 | 名称 | 试听起点 | 词条录音 |","| ---: | --- | --- | ---: | --- |"]
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,24000,0,"NONE","not compressed"))
        for i,row in enumerate(table["letters"],1):
            name=row["name"];token=lib[1]["terms"][name]["recording"]
            rec,info=term_pcm(token,lib)
            if i>1:w.writeframes(bytes(round(24000*.45)*2))
            start=w.getnframes()/24000
            w.writeframes(rec.tobytes())
            rows.append(dict(name=name,symbol=row["lower"],voice=info["voice"],recording=token,
                             start_s=round(start,3),duration_s=len(rec)/24000,raw_pcm_sha256=info["raw_pcm_sha256"]))
            md.append(f'| {i} | {row["upper"]} {row["lower"]} | {name} | {start:.2f} 秒 | [播放](terms/{token}/speech.wav) |')
    md+=["","## 工作流用法","",
         "greek-letters.json 保存符号和名称映射，term-audio.json 将词条关联到实际录音。每份录音旁的 source.json 记录合成来源。library.json 标识本版及其校验信息。",
         "", "在服务器代码目录运行配音时，narrate synthesize 可传 --term-library 指向解压后的本目录。当前教学工程的 narration/term-library 已指向这一版。φ、ψ 另有累次积分原句的新旧对照可供试听。"]
    (libdir/"音库索引.md").write_text("\n".join(md)+"\n",encoding="utf8")
    save(libdir/"试听索引.json",rows)
    zipfile=root/"希腊字母中文讲解音库.zip"
    part=zipfile.with_suffix(".part")
    with ZipFile(part,"w",compression=ZIP_DEFLATED,compresslevel=4) as z:
        for p in sorted(libdir.rglob("*")):
            if p.is_file():z.write(p,p.relative_to(libdir).as_posix())
    with ZipFile(part) as z:assert z.testzip() is None
    os.replace(part,zipfile)
    print(len(rows),zipfile.stat().st_size,hashlib.sha256(zipfile.read_bytes()).hexdigest())

if __name__=="__main__":build(Path(sys.argv[1]))
