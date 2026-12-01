"""Synthesize English carrier recordings with the exact voice of the Doubao lesson."""
import argparse
import json
from pathlib import Path

from handwriting_board.narration_audio import digest, read_wave, write_wave
from handwriting_board.providers import doubao


CARRIERS = {
    "wifi": "The network uses Wi-Fi.",
    "scifi": "She reads sci-fi.",
    "hifi": "This speaker is hi-fi.",
    "rhyme": "The giant says fee, fie, foe, fum.",
}


def probe(out, voice, speed):
    out.mkdir(exist_ok=True, parents=True)
    for name, text in CARRIERS.items():
        req=doubao.build_request(text,voice=voice,speed=speed,instructions=[
            "Speak the complete English sentence in a clear, natural classroom voice."])
        req["body"]["language_code"]="en"
        path=out/(name+".json")
        wav=out/(name+".wav")
        if path.exists() and wav.exists():
            old=json.loads(path.read_text(encoding="utf8"))
            if old["request"]==req and digest(read_wave(wav))==old["pcm_sha256"]:
                continue
        pcm,events=doubao.synthesize(req)
        write_wave(wav,pcm)
        row=dict(model=doubao.MODEL, voice=voice, speed=speed, carrier=name, script=text,request=req,
                 words=events, pcm_sha256=digest(pcm), samples=len(pcm)//2, human_listening="pending")
        path.write_text(json.dumps(row,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        print(name,events,flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("--voice",default=doubao.VOICE)
    p.add_argument("--speed",type=float,default=.92)
    args=p.parse_args()
    probe(args.out,args.voice,args.speed)
