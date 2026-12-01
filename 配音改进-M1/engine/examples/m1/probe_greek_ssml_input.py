"""Probe Seed TTS 3.0 with the Greek glyph and the exact SSML shown in the course screenshot.

From engine: PYTHONPATH=. python examples/m1/probe_greek_ssml_input.py OUTPUT --jobs 2
Use --dry-run to inspect requests offline, or --only with labels from --list.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import unicodedata
from urllib.error import HTTPError
from urllib.request import Request, build_opener
import uuid
import wave

from handwriting_board.providers import doubao


IMAGE = '其中{0}表示正弦信号的初始相位。'
FORMULA = '{0}括号x括号，等于正弦括号内{1}t'
CLASSROOM = '对每个这样的 x，{0} 一在 x 处的值小于等于 y，而 y 又小于等于 {1} 二在 x 处的值。'
MORE = '当 {0} 与 {1} 的和等于 {2} 时，{3} 表示夹角。'
PHI = ('φ','faɪ')


def make_case(name,template,targets,alphabet='ipa',*,field=True,plain=False,literal=False):
    req=doubao.build_request(template.format(*[t[0] for t in targets]),speed=.92)
    body=req['body']
    expected=body['text']
    if not literal:
        del body['text']
        tags=[escape(g) if plain else f'<phoneme alphabet="{alphabet}" ph="{escape(p,quote=True)}">{escape(g)}</phoneme>' for g,p in targets]
        body['ssml']='<speak>'+escape(template).format(*tags)+'</speak>'
        if field:
            body['text_type']='ssml'
    return dict(case=name,endpoint=req['url'],payload=body,template=template,targets=targets,expected=expected)


def cases():
    # The first four are a two-by-two, with equal visible text and one changed
    # parameter on each edge. Repeated independent requests expose ordinary TTS variation.
    for label,ipa in [('ay','faɪ'),('iy','fiː')]:
        for suffix,field in [('typed',True),('untyped',False)]:
            yield make_case('image-'+label+'-'+suffix,IMAGE,[('φ',ipa)],field=field)
        yield make_case('image-'+label+'-typed-repeat',IMAGE,[('φ',ipa)])
    yield make_case('image-glyph-plain-text',IMAGE,[PHI],literal=True)
    yield make_case('image-glyph-plain-ssml',IMAGE,[PHI],plain=True)
    yield make_case('image-latin-ipa-ay',IMAGE,[('phi','faɪ')])
    yield make_case('image-latin-ipa-iy',IMAGE,[('phi','fiː')])
    yield make_case('image-glyph-cmu-ay',IMAGE,[('φ','F AY1')],'cmu')
    yield make_case('image-glyph-cmu-iy',IMAGE,[('φ','F IY1')],'cmu')
    yield make_case('image-latin-cmu-ay',IMAGE,[('phi','F AY1')],'cmu')
    yield make_case('image-latin-cmu-iy',IMAGE,[('phi','F IY1')],'cmu')
    yield make_case('image-formula',FORMULA,[PHI,('ω','ˈəʊmɪɡə')])
    yield make_case('classroom-subscript-ay',CLASSROOM,[PHI,PHI])
    yield make_case('classroom-subscript-iy',CLASSROOM,[('φ','fiː'),('φ','fiː')])
    yield make_case('classroom-latin-cmu-ay',CLASSROOM,[('phi','F AY1')]*2,'cmu')
    yield make_case('extra-greek-formula',MORE,[('α','ˈælfə'),('β','ˈbeɪtə'),('π','paɪ'),('θ','ˈθeɪtə')])


def supplemental_cases():
    # A true omission and two lexical vowel controls on the exact screenshot
    # carrier permit a direct comparison when the glyph disappears from alignment.
    for word in ('','fight','feet'):
        label=word or 'omitted'
        yield make_case('image-lexical-'+label,IMAGE,[(word,'')],literal=True)
    for name,template,targets in [('image-formula',FORMULA,[PHI,('ω','ˈəʊmɪɡə')]),
                                   ('extra-greek-formula',MORE,[('α','ˈælfə'),('β','ˈbeɪtə'),('π','paɪ'),('θ','ˈθeɪtə')]),
                                   ('classroom-subscript-ay',CLASSROOM,[PHI,PHI])]:
        yield make_case(name+'-untyped',template,targets,field=False)


def normal(text):
    return ''.join(c for c in unicodedata.normalize('NFKC',text).casefold() if c.isalnum())


def segment(case,words,count):
    """Use exact surrounding returned tokens. A missing glyph never receives a synthetic timestamp."""
    fixed=re.split(r'\{\d+\}',case['template'])
    pattern='(.*?)'.join(re.escape(normal(piece)) for piece in fixed)
    clean=[normal(w['text']) for w in words]
    joined=''.join(clean)
    match=re.fullmatch(pattern,joined)
    spans=[]
    pos=0
    for token in clean:
        spans.append((pos,pos+len(token)))
        pos+=len(token)
    windows=[]
    for i,target in enumerate(case['targets'],1):
        result=dict(target=target[0],requested_ph=target[1],status='surrounding_transcript_mismatch')
        windows.append(result)
        if not match:
            continue
        a,b=match.span(i)
        result['returned_text']=joined[a:b]
        before=[j for j,(s,e) in enumerate(spans) if e<=a and e>s]
        after=[j for j,(s,e) in enumerate(spans) if s>=b and e>s]
        if before and after:
            left=words[before[-1]]['end_ms']*24
            right=words[after[0]]['start_ms']*24
            if 0<=left<=right<=count:
                result['neighbor_gap_samples']=[left,right]
        if a==b:
            result['status']='missing_from_word_alignment'
            continue
        members=[j for j,(s,e) in enumerate(spans) if e>s and a<=s<e<=b]
        if not members or spans[members[0]][0]!=a or spans[members[-1]][1]!=b:
            result['status']='merged_with_neighbor_in_word_alignment'
            continue
        lo,hi=words[members[0]]['start_ms']*24,words[members[-1]]['end_ms']*24
        if 0<=lo<hi<=count:
            result.update(status='separate_provider_window',samples=[lo,hi],
                          returned_tokens=[words[j]['text'] for j in members])
        else:
            result['status']='invalid_provider_range'
    return windows


def write_json(path,obj):
    temp=path.with_suffix('.json.tmp')
    temp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    temp.replace(path)


def wav(path,pcm):
    with wave.open(str(path),'wb') as output:
        output.setparams((1,2,24000,0,'NONE','not compressed'))
        output.writeframes(pcm)


def run(case,out,key):
    uid=case['case']
    row=dict(**case,request_id=str(uuid.uuid4()),human_listening='pending',status='request_prepared')
    path=out/(uid+'.json')
    write_json(path,row)
    if not key:
        return row
    request=Request(case['endpoint'],data=json.dumps(case['payload'],ensure_ascii=False).encode('utf8'),
                    headers={'X-Api-Key':key,'X-Request-Id':row['request_id'],'Content-Type':'application/json'})
    events=[]
    def tapped(stream):
        for line in stream:
            if line.strip():
                e=json.loads(line)
                if e.get('event')!='audio':
                    events.append(json.loads(json.dumps(e,ensure_ascii=False).replace(key,'[redacted]')))
            yield line
    try:
        with build_opener(doubao._NoRedirect()).open(request,timeout=90) as response:
            row['http_status']=response.status
            row['provider_log_id']=response.headers.get('X-Tt-Logid')
            pcm,words=doubao._read_stream(tapped(response),key)
        count=len(pcm)//2
        wav(out/(uid+'.wav'),pcm)
        trans=''.join(e.get('text','') for e in events if e.get('event')=='alignment')
        windows=segment(case,words,count)
        for idx,win in enumerate(windows,1):
            if 'samples' in win:
                a,b=win['samples']
                win['file']=f'{uid}-target{idx}.wav'
                wav(out/win['file'],pcm[2*a:2*b])
        row.update(status='audio_received',sample_count=count,sha256_pcm=hashlib.sha256(pcm).hexdigest(),
                   words=words,provider_transcript=trans,normalized_transcript_matches=(normal(trans)==normal(case['expected'])),
                   target_windows=windows)
    except HTTPError as exc:
        row.update(status='http_rejected',http_status=exc.code,error=exc.read(4096).decode('utf8','replace').replace(key,'[redacted]'))
    except (OSError,ValueError,RuntimeError) as exc:
        row.update(status='request_failed',error=str(exc).replace(key,'[redacted]')[:500])
    row['service_events_except_audio']=events
    write_json(path,row)
    print(uid,row['status'],row.get('provider_transcript',''),flush=True)
    return row


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path,nargs='?')
    p.add_argument('--list',action='store_true')
    p.add_argument('--dry-run',action='store_true')
    p.add_argument('--supplement',action='store_true',help='Use the omission, lexical and optional-field follow-up requests')
    p.add_argument('--only',nargs='+',choices=[c['case'] for c in [*cases(),*supplemental_cases()]])
    p.add_argument('--jobs',type=int,choices=range(1,5),default=1)
    args=p.parse_args()
    available=[*cases(),*supplemental_cases()]
    entries=([c for c in available if c['case'] in args.only] if args.only else
             list(supplemental_cases() if args.supplement else cases()))
    if args.list:
        print('\n'.join(c['case'] for c in entries))
        return
    if args.output is None:
        p.error('output directory required')
    key=None if args.dry_run else os.environ['DOUBAO_API_KEY']
    if not args.dry_run and not key:
        p.error('DOUBAO_API_KEY is empty')
    args.output.mkdir(parents=True,exist_ok=False)
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        results=list(executor.map(lambda c:run(c,args.output,key),entries))
    write_json(args.output/'probe-manifest.json',dict(model=doubao.MODEL,voice=doubao.VOICE,cases=[dict(case=r['case'],status=r['status']) for r in results],
             note='Alignment text is returned vendor metadata, not an independent transcription or a listener judgement.'))


if __name__=='__main__':
    main()
