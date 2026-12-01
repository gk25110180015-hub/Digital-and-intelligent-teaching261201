"""Test actual HTTP 3.0 SSML behavior on the production Tuanzi voice.

PYTHONPATH=. python examples/m1/probe_doubao_phonemes.py NEW_OUTPUT
Results distinguish API rejection, successful synthesis and a listener verdict.
"""
import argparse
import hashlib
import json
import os
import uuid
import wave
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from handwriting_board.providers import doubao


ZH = "观察 phi 一在这里的值。"
EN = "Say phi again."
SOURCES = {
    "http_3": "https://docs.volcengine.com/docs/doubao-voice/seed-tts-3-0-http-streaming?lang=zh",
    "generic_tags": "https://docs.volcengine.com/docs/doubao-voice/ssm-lmarkuplanguage?lang=en",
    "languages": "https://docs.volcengine.com/docs/doubao-voice/seed-tts-3-0-language-support?lang=zh",
    "voice_registration": "https://docs.volcengine.com/docs/doubao-voice/seed-tts-3-0-intro?lang=en",
}


def variants():
    # Negative controls use the very same surface text as target /faɪ/.
    yield "zh-plain", "zh", ZH, None
    yield "en-plain", "en", EN, None
    yield "zh-break", "zh", ZH, ZH.replace("phi", '<break time="700ms"/>phi')
    for lang, carrier in (("zh", ZH), ("en", EN)):
        for alphabet, phones, name in (("cmu","F AY1","ay"), ("cmu","F IY1","iy"),
                                      ("ipa","faɪ","ay"), ("ipa","fi","iy")):
            label = f"{lang}-{alphabet}-{name}"
            markup = f'<phoneme alphabet="{alphabet}" ph="{phones}">phi</phoneme>'
            yield label, lang, carrier, carrier.replace("phi", markup)
    # SSML's language element is an explicit exploratory case; acceptance
    # in this trial is not a general declaration of tag support.
    yield "zh-lang-en-cmu", "zh", ZH, ZH.replace("phi", '<lang xml:lang="en-US"><phoneme alphabet="cmu" ph="F AY1">phi</phoneme></lang>')


def write_wav(path, data):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1,2,24000,0,"NONE","not compressed"))
        wav.writeframes(data)


def run_case(out, label, lang, carrier, markup, key, *, request=None, voice=doubao.VOICE):
    request = request or doubao.build_request(carrier, speed=.92)
    body = request["body"]
    body["language_code"] = lang
    if markup is not None:
        del body["text"]
        body["ssml"] = "<speak>"+markup+"</speak>"
    request_id = str(uuid.uuid4())
    row = dict(case=label, model=doubao.MODEL, voice=voice, endpoint=request["url"], request_id=request_id,
               payload=body, target="phi", expected_transcript=carrier, listening="pending")
    req = Request(request["url"], data=json.dumps(body, ensure_ascii=False).encode(),
                  headers={"X-Api-Key":key, "Content-Type":"application/json", "X-Request-Id":request_id})
    alignments = []
    def tapped(stream):
        for line in stream:
            if line.strip():
                event=json.loads(line)
                if event.get("event")=="alignment":
                    alignments.append(event)
            yield line
    try:
        with build_opener(doubao._NoRedirect()).open(req, timeout=75) as stream:
            row["http_status"] = stream.status
            row["provider_log_id"] = stream.headers.get("X-Tt-Logid")
            pcm, words = doubao._read_stream(tapped(stream), key)
        row.update(status="audio_received", samples=len(pcm)//2, sha256_pcm=hashlib.sha256(pcm).hexdigest(),
                   alignment_events=alignments)
        write_wav(out/(label+".wav"), pcm)
        # Preserve linkage to the complete sentence. Decline to cut if the
        # selected word is bundled with neighbors or has no real interval.
        matched = [w for w in words if w["text"].strip(" .,，。").casefold()=="phi"]
        if len(matched)==1:
            lo, hi = [round(matched[0][k]*24) for k in ("start_ms","end_ms")]
            if 0<=lo<hi<=len(pcm)//2:
                write_wav(out/(label+"-word.wav"), pcm[2*lo:2*hi])
                row["word_sample_range"]=[lo,hi]
    except HTTPError as exc:
        row.update(status="http_rejected", http_status=exc.code)
        try:
            row["provider_error"]=doubao._error(json.loads(exc.read(8192)), key)
        except (ValueError, AttributeError):
            row["provider_error"]="Non-JSON HTTP error"
    except (RuntimeError, OSError, ValueError) as exc:
        row.update(status="stream_failed", message=str(exc).replace(key,"[redacted]")[:400])
    return row


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--only", nargs="+", choices=[r[0] for r in variants()])
    args=p.parse_args()
    key=os.environ["DOUBAO_API_KEY"]
    args.output.mkdir(parents=True, exist_ok=False)
    results=[]
    for trial in variants():
        if args.only and trial[0] not in args.only:
            continue
        row=run_case(args.output,*trial,key)
        results.append(row)
        (args.output/"capability.json").write_text(json.dumps(dict(sources=SOURCES,cases=results),
                                    ensure_ascii=False,indent=2),encoding="utf8")
        print(row["case"],row["status"],row.get("provider_error",""),flush=True)
