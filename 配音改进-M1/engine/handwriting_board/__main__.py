import argparse
import json
from pathlib import Path
import sys
import tempfile

from .pipeline import approve, create_project, render_project, validate_project
from .storage import read


def grouping(text):
    try:
        return [[int(v)-1 for v in group.split(",")] for group in text.split(";")]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("以 1,2;3,4 指定页码分组") from exc


def main(argv=None):
    cli=argparse.ArgumentParser(prog="handwriting-board",description="生成可追溯的数学板书分镜、视频与质检报告")
    sub=cli.add_subparsers(dest="action",required=True)
    plan=sub.add_parser("plan",help="导入文件并生成待审阅的项目")
    source=plan.add_mutually_exclusive_group(required=True)
    source.add_argument("--input",nargs="+",type=Path)
    source.add_argument("--text",help="直接输入自然语言，先生成分镜")
    plan.add_argument("--output",type=Path,required=True)
    plan.add_argument("--grouping",type=grouping)
    plan.add_argument("--vision",action="store_true",help="调用配置的视觉模型生成待核对转写")
    plan.add_argument("--planner",action="store_true",help="调用配置的模型整理自然语言分镜")
    for key,kind in (("fps",int),("speed",float),("pause",float),("hold",float),("background",str)):
        plan.add_argument("--"+key,type=kind)
    plan.add_argument("--mode",choices=["auto","page_reveal","glyph_outline","stroke_template","phase_c"])
    plan.add_argument("--pen",action="store_true",default=None)
    narration = sub.add_parser("narrate", help="数学口读、配音、同步与编码后核验")
    steps = narration.add_subparsers(dest="step", required=True)
    for step in ("plan", "synthesize", "schedule", "qa"):
        command = steps.add_parser(step)
        command.add_argument("--project", type=Path, required=True)
        if step in ("plan", "synthesize"):
            command.add_argument("--reference", type=Path, help="可选的配音参考素材目录")
        if step == "plan":
            command.add_argument("--profile", default="zh-classroom-v1")
        if step == "synthesize":
            command.add_argument("--term-library", type=Path, help="使用指定版本的术语音库")
            command.add_argument("--provider", choices=["reference","auto","edge-preview","local-auto","azure","doubao","qwen"],
                                 help="覆盖讲稿的默认供应商；新讲稿默认使用豆包")
            command.add_argument("--voice", help="供应商音色，默认使用该后端的课程女声")
            command.add_argument("--rate", default="-8%")
        if step in ("schedule", "qa"):
            command.add_argument("--quality", choices=["preview", "final"], default="final")
    for name in ("validate","approve","render","qa","show"):
        p=sub.add_parser(name)
        p.add_argument("--project",type=Path,required=True)
        if name=="approve":
            p.add_argument("--elements",nargs="+",required=True,help="已核对的页码/对象，例如 1/e001，或 all")
        if name=="render":
            p.add_argument("--with-audio", action="store_true", help="按实际配音时间轴渲染板书并合成音轨")
            p.add_argument("--quality",choices=["preview","final"],required=True)
        if name=="qa":
            p.add_argument("--quality",choices=["preview","final"],default="final")
    args=cli.parse_args(argv)
    if args.action=="plan":
        opts={k:getattr(args,k) for k in ("fps","speed","pause","hold","pen","background","mode") if getattr(args,k) is not None}
        with tempfile.TemporaryDirectory() as tmp:
            inputs=args.input
            if args.text is not None:
                f=Path(tmp)/"板书原文.txt"
                f.write_text(args.text,encoding="utf8")
                inputs=[f]
            path=create_project(inputs,args.output,args.grouping,opts,args.vision,args.planner)
        print(path)
        print("分镜",path.parent/"storyboard.json")
        print("待确认对象",validate_project(path))
    else:
        p=args.project
        if p.is_dir():
            p=p/"project.yaml"
        if args.action == "narrate" or (args.action == "render" and args.with_audio):
            from .storage import project_lock
            root = p.resolve().parent
            with project_lock(root):
                validate_project(p, ready=True)
                if args.action == "render":
                    from .narration_render import render
                    render(root, quality=args.quality)
                    print(root / ("video" if args.quality == "final" else "preview"))
                elif args.step == "plan":
                    from .narration_plan import plan
                    plan(root, reference=args.reference, profile=args.profile)
                    print(root / "narration/plan.json")
                elif args.step == "synthesize":
                    from .narration_audio import synthesize
                    synthesize(root, provider=args.provider, reference=args.reference,
                               voice=args.voice, rate=args.rate, term_library=args.term_library)
                    print(root / "narration/audio_bundle.json")
                elif args.step == "schedule":
                    from .narration_render import schedule
                    schedule(root, quality=args.quality)
                    print(root / "narration" / f"timeline-{args.quality}.json")
                else:
                    from .narration_qa import audit
                    result = audit(root, quality=args.quality)
                    print(root / "qa" / f"narration-{args.quality}.json")
                    for issue in result["errors"]:
                        print(issue, file=sys.stderr)
                    return int(not result["passed"])
            return 0
        if args.action=="validate":
            print(json.dumps({"valid":True,"pending":validate_project(p)},ensure_ascii=False))
        elif args.action=="approve":
            approve(p,args.elements)
            print("剩余待确认对象",validate_project(p))
        elif args.action=="show":
            from .pipeline import storyboard
            from .storage import project_lock
            with project_lock(p.resolve().parent):
                validate_project(p)
                storyboard(p.resolve().parent,read(p))
            print(json.dumps(read(p.parent/"storyboard.json"),ensure_ascii=False,indent=2))
        elif args.action=="render":
            for path in render_project(p,args.quality):
                print(path)
        elif args.action=="qa":
            from .qa import qa
            from .storage import project_lock
            with project_lock(p.resolve().parent):
                validate_project(p,ready=True)
                result=qa(p,quality=args.quality)
            print(p.parent/("qa/report-preview.md" if args.quality=="preview" else "qa/report.md"))
            for issue in result["errors"]:
                print(issue,file=sys.stderr)
            return int(not result["passed"])
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,OSError,RuntimeError) as error:
        sys.exit(str(error))
