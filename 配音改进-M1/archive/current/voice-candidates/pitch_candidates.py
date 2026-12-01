"""Request standard Mandarin voice prosody for public English-word pronunciation examples."""
import asyncio,os,json,subprocess
from pathlib import Path
import edge_tts
base=Path(os.environ["N"])/"voice-candidates"
async def one(term,word,hz):
 src=f"读作 {word}，接下来。"
 d=base/f"{term}-native{abs(hz)}"; d.mkdir(exist_ok=True)
 voice="zh-CN-XiaoxiaoNeural"
 req=edge_tts.Communicate(src,voice,rate="-8%",pitch=f"{hz}Hz",boundary="WordBoundary",connect_timeout=15,receive_timeout=45)
 ev=[]
 with (d/"speech.mp3").open("wb") as f:
  async for chunk in req.stream():
   if chunk["type"]=="audio":f.write(chunk["data"])
   if chunk["type"]=="WordBoundary":ev.append(dict(chunk,start_s=chunk["offset"]/1e7,end_s=(chunk["offset"]+chunk["duration"])/1e7))
 subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-i",str(d/"speech.mp3"),"-ac","1","-ar","24000",str(d/"speech.wav")],check=True)
 (d/"events.json").write_text(json.dumps(ev,ensure_ascii=False))
 (d/"source.json").write_text(json.dumps(dict(voice=voice,text=src,events=ev,rate="-8%",pitch=f"{hz}Hz"),ensure_ascii=False))
 print(d.name,ev[1]["text"],flush=True)
async def main():
 for hz in (-44,-64):await asyncio.gather(one("phi","fie",hz),one("psi","sigh",hz))
asyncio.run(main())
