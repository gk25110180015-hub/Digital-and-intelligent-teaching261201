"""Synthesize Mandarin utterances with unmodified edge-tts, retaining boundary events.

Usage: python synthesize.py --text '...' --output probe --voice zh-CN-XiaoxiaoNeural
       python synthesize.py --segments segments.json --directory audio
segments JSON: [{"id":"p1_s1","text":"..."}, ...]
No secrets, no custom SSML, no browser/session impersonation.
"""
from __future__ import annotations
import argparse, asyncio, json, pathlib, subprocess, importlib.metadata
import edge_tts
import edge_tts.communicate
# Preserve certificate verification and additionally trust the host CA store.
edge_tts.communicate._SSL_CTX.load_default_certs()

async def synthesize(text, output, voice="zh-CN-XiaoxiaoNeural", rate="-8%", boundary="WordBoundary"):
    output = pathlib.Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    mp3 = output.with_suffix(".mp3")
    wav = output.with_suffix(".wav")
    events = []
    comm = edge_tts.Communicate(text, voice, rate=rate, boundary=boundary, connect_timeout=15, receive_timeout=45)
    with mp3.open("wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                events.append({**chunk, "start_s":chunk["offset"]/1e7, "end_s":(chunk["offset"]+chunk["duration"])/1e7})
    subprocess.run(["ffmpeg","-y","-v","error","-i",str(mp3),"-ac","1","-ar","24000",str(wav)],check=True)
    probe = json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","json",str(wav)]))
    info = {"provider":"edge-tts", "version":importlib.metadata.version("edge-tts"),"voice":voice,"rate":rate,"text":text,"duration_s":float(probe["format"]["duration"]),"boundary_type":boundary,"events":events,"wav":str(wav),"mp3":str(mp3)}
    output.with_suffix(".json").write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding="utf-8")
    return info

async def main():
    p=argparse.ArgumentParser()
    p.add_argument("--text")
    p.add_argument("--output",default="probe")
    p.add_argument("--segments")
    p.add_argument("--directory",default="audio")
    p.add_argument("--voice",default="zh-CN-XiaoxiaoNeural")
    p.add_argument("--rate",default="-8%")
    p.add_argument("--boundary",choices=["WordBoundary","SentenceBoundary"],default="WordBoundary")
    a=p.parse_args()
    entries=json.loads(pathlib.Path(a.segments).read_text()) if a.segments else [{"id":a.output,"text":a.text}]
    results=[]
    for entry in entries:
        out=pathlib.Path(a.directory)/entry["id"] if a.segments else pathlib.Path(a.output)
        info=await synthesize(entry["text"],out,a.voice,a.rate,a.boundary)
        results.append(info)
        print(json.dumps({"id":entry["id"],"duration":info["duration_s"],"events":len(info["events"])},ensure_ascii=False),flush=True)
    if a.segments:
        (pathlib.Path(a.directory)/"manifest.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
if __name__=="__main__":asyncio.run(main())
