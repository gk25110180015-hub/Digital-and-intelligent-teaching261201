import hashlib,json,os,sys,tempfile
from pathlib import Path
from handwriting_board.math_reading import read_math
from handwriting_board.narration_plan import create_project,storyboard,validate_project,plan,vectorize
from handwriting_board.storage import read,save
from handwriting_board.narration_pronunciation_audio import compose_new_reading,term_spec,term_pcm
qa=Path(os.environ["N"])/"qa/greek-candidates"
table=read(Path("references/math-lexicon/greek-letters.json"))
results=[]
with tempfile.TemporaryDirectory(dir=qa) as work:
    work=Path(work)
    for row in table["letters"]:
        name=row["name"]
        tex="\\"+name
        assert all(read_math(s)==name for s in (row["lower"],row["upper"],*row["variants"],*row["tex_commands"]))
        md=work/f"{name}.md"
        md.write_text(f"$$\n{tex}\n$$\n")
        cfgfile=create_project([md],work/name,settings={"mode":"auto","pen":True})
        cfg=read(cfgfile)
        pgfile=cfgfile.parent/cfg["pages"][0]
        pg=read(pgfile)
        e=pg["elements"][0]
        e.update(bbox=[240,120,1680,330],duration=1.8,style=dict(writing_mode="phase_c",align="center",color="#18355b",symbol_style="teaching"))
        e["style"].pop("writing_mode")
        save(pgfile,pg)
        storyboard(cfgfile.parent,cfg)
        u=plan(cfgfile.parent)["utterances"][0]
        assert u["spoken_text"]==name+"。",u
        span,=u["pronunciation_spans"]
        assert span["term_id"]==name
        rec,phones=term_spec(span)
        x,src=term_pcm(rec)
        assert src["voice"]=="zh-CN-XiaoxiaoNeural",src
        m,pcm=compose_new_reading(cfgfile.parent,u,src["voice"],"-8%","local-auto")
        assert pcm==x.tobytes() and m["placements"][0]["term_id"]==name
        results.append(dict(name=name,tex=tex,spoken=u["spoken_text"],recording=rec,phonemes=phones,samples=m["sample_count"],voice=src["voice"],mapped_forms=[row["lower"],row["upper"],*row["variants"],*row["tex_commands"]]))
        print(name,flush=True)
(qa/"routing-24.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n")
