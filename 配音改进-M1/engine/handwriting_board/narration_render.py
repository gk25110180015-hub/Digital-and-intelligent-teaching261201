"""Schedule real PCM and the existing Phase C pen on a shared sample/frame clock."""
from collections import defaultdict
from hashlib import sha256
from itertools import groupby
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .render import (_duration, encoder, ffmpeg, frame_size, phasec_sequence,
                     read_project, save_json)
from .render_page import PageFrame, complete_phasec_stroke, schedule_strokes, vector_strokes
from .phasec_ink import brisk_frame_budgets, standard_frame_budgets
from .semantic_timing import check_observation, step_records

SR = 24000


def _read(path):
    return json.loads(path.read_text(encoding='utf8'))


def _load_page(page, settings, fps):
    result = {}
    for el in sorted(page['elements'], key=lambda e:e['reading_order']):
        if el.get('needs_human_review') and not el.get('human_approved'):
            raise ValueError(f"Unapproved content: {el['id']}")
        strokes = schedule_strokes(vector_strokes(el))
        frames = round(_duration(el, strokes)*fps/(settings.get('speed',1)*el.get('writing_speed',1)))
        baseline = standard_frame_budgets(el, strokes, max(1,frames), settings)
        budgets = brisk_frame_budgets(el, strokes, baseline, settings)
        for stroke,budget in zip(strokes,budgets):
            key=(el['id'],stroke['id'])
            if key in result:
                raise ValueError(f'Duplicate stroke {key}')
            result[key] = (el,stroke,budget)
    return result


def _pcm(root, audio):
    path=(root/audio['audio_path']).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Audio outside project')
    with wave.open(str(path),'rb') as stream:
        if (stream.getframerate(),stream.getsampwidth(),stream.getnchannels())!=(SR,2,1):
            raise ValueError(f'Expected mono 24 kHz s16 PCM: {path}')
        if audio['sample_count']!=stream.getnframes() or audio['sample_count']<=0:
            raise ValueError(f'Audio size mismatch: {path}')
        data=stream.readframes(stream.getnframes())
    if len(data)!=2*audio['sample_count'] or not np.any(np.frombuffer(data,dtype='<i2')):
        raise ValueError(f'Empty/truncated audio: {path}')
    if sha256(data).hexdigest()!=audio['pcm_sha256']:
        raise ValueError(f'Corrupt PCM: {path}')
    return data


def _allocate(baselines, available, hard_end):
    # Preserve long/short gesture budgets from the established teaching preset.
    lows=[max(2,math.ceil(.5*n)) for n in baselines]
    highs=[max(low,math.ceil(1.6*n)) for n,low in zip(baselines,lows)]
    if hard_end and sum(lows)>available:
        raise ValueError('An interior word anchor conflicts with minimum pen time; split or resynthesize')
    total=max(sum(lows), min(available,sum(highs)))
    capacity=[hi-lo for hi,lo in zip(highs,lows)]
    spare=total-sum(lows)
    if spare==0:
        return lows
    slots=[spare*x/sum(capacity) for x in capacity]
    extra=[math.floor(s) for s in slots]
    for i in sorted(range(len(slots)),key=lambda i:-(slots[i]-extra[i]))[:spare-sum(extra)]:
        extra[i]+=1
    return [n+x for n,x in zip(lows,extra)]


def _word_event(binding, events, utterance, allow_phrase_fallback=False):
    # Select by offset in the ordered transcript, including when a token repeats.
    def tokens(s):
        return ''.join(c.casefold() for c in s if c.isalnum())
    lo,hi=binding['spoken_span']
    spoken=utterance['spoken_text']
    offset=len(tokens(spoken[:lo]))
    want=tokens(spoken[lo:hi])
    if not want or tokens(binding['anchor_text'])!=want:
        raise ValueError(f"Invalid anchor span in {utterance['id']}")
    cursor=0
    for event in events:
        token=tokens(event['text'])
        if cursor==offset and token==want:
            return event
        cursor+=len(token)
    if allow_phrase_fallback:
        return None
    raise ValueError(f"No independent service event for {utterance['id']} / {want}")


def _phrase(utterance,audio,items,page_start,start,fps,lead_ms):
    uid=utterance['id']
    sr=audio['sample_rate']
    if sr!=SR:
        raise ValueError('Sample rate mismatch')
    boundary=audio['events']
    previous=0
    for e in boundary:
        if not (0<=previous<=e['start_s']<=e['end_s']<=audio['sample_count']/sr+.001):
            raise ValueError(f'Invalid speech boundary in {uid}')
        previous=e['start_s']
    head=boundary[0]['start_s'] if boundary else 0
    tail=boundary[-1]['end_s'] if boundary else audio['sample_count']/sr
    def to_frame(sec):
        return math.ceil((start+round(sec*sr))*fps/sr)
    phrase_begin=max(page_start,to_frame(max(0,head-lead_ms/1000)))
    chosen={}
    for binding in utterance['bindings']:
        for sid in binding['stroke_ids']:
            key=(binding['element_id'],sid)
            if key not in items or key in chosen:
                raise ValueError(f'{uid}: missing or duplicate stroke {key}')
            if items[key][1]['object_id'] not in binding['object_ids']:
                raise ValueError(f'{uid}: object mismatch on {sid}')
            chosen[key]=binding
    ordered=[(e,s,n,chosen[key]) for key,(e,s,n) in items.items() if key in chosen]
    phrase_source='provider_phrase_boundary' if boundary else 'measured_pcm'
    if audio.get('audio_anchor_source')=='measured_splice_and_provider':
        phrase_source='measured_splice_and_provider'
    static=[]
    moving=[]
    for el,stroke,budget,b in ordered:
        rec=dict(stroke_id=stroke['id'],object_id=stroke['object_id'],element_id=el['id'],
                 utterance_id=uid,page_id=utterance['page_id'],audio_sample_start=start,
                 audio_sample_count=audio['sample_count'],policy=b['policy'],
                 alignment_granularity=audio['alignment_granularity'],pause_after_ms=utterance.get('pause_after_ms',240),
                 lead_ms=lead_ms,timing_source=phrase_source)
        if b.get('attach_to') is not None:
            rec['attach_to']=b['attach_to']
        if el.get('style',{}).get('display_on_entry'):
            rec.update(start_frame=page_start,end_frame=page_start,display_on_entry=True,stroke_schedule_method='page_entry')
            static.append(rec)
        else:
            moving.append((rec,budget,b))
    if 'board_steps' in utterance:
        return step_records(utterance,audio,static,moving,page_start,start,fps,_allocate)
    anchors={}
    for i,(rec,_,binding) in enumerate(moving):
        if binding['policy']=='word_anchor' and (i==0 or moving[i-1][2] is not binding):
            event=_word_event(binding,boundary,utterance,
                              allow_phrase_fallback=audio.get('provider') in ('doubao','qwen'))
            if event is None:
                rec.update(timing_source='phrase_estimate',alignment_granularity='measured_utterance',
                           unresolved_word_anchor=binding['anchor_text'])
                continue
            anchors[i]=to_frame(event['start_s'])
            rec.update(anchor_text=event['text'],anchor_local_s=event['start_s'],
                       timing_source=event.get('timing_source','provider_word_boundary'),alignment_granularity='word_anchor',lead_ms=0)
    anchors.setdefault(0,phrase_begin)
    anch=list(sorted(anchors))
    # Keep prime on its measured boundary. Other measured anchors can move by
    # at most the configured quarter-second tolerance to fit attached brackets.
    earliest,latest={},{}
    for i in anch:
        target=anchors[i]
        if i>=len(moving) or not moving[i][0].get('anchor_text'):
            earliest[i]=latest[i]=target
            continue
        exact=moving[i][0]['anchor_text']=='撇'
        tolerance=0 if exact else math.floor(.25*fps)
        earliest[i]=max(to_frame(0),target-tolerance)
        latest[i]=target+tolerance
    def required(i,j):
        return sum(max(2,math.ceil(n*.5)) for _,n,_ in moving[i:j])
    for i,j in zip(reversed(anch[:-1]),reversed(anch[1:])):
        latest[i]=min(latest[i],latest[j]-required(i,j))
    for k,i in enumerate(anch):
        if k:
            prev=anch[k-1]
            earliest[i]=max(earliest[i],anchors[prev]+required(prev,i))
        if earliest[i]>latest[i]:
            raise ValueError(f"{uid}: insufficient pen time between measured word anchors")
        preferred=anchors[i]
        anchors[i]=min(latest[i],max(earliest[i],preferred))
        if i<len(moving) and moving[i][0].get('anchor_text'):
            moving[i][0]['anchor_adjustment_frames']=anchors[i]-preferred
    finish=phrase_begin
    records=list(static)
    for j,index in enumerate(anch):
        stop=anch[j+1] if j+1<len(anch) else len(moving)
        if stop==index:
            continue
        cursor=anchors[index]
        end=anchors[stop] if stop in anchors else max(cursor,to_frame(tail))
        group=moving[index:stop]
        counts=_allocate([n for _,n,_ in group],end-cursor,stop in anchors)
        for (rec,n,_),duration in zip(group,counts):
            rec.update(start_frame=cursor,end_frame=cursor+duration,baseline_frames=n,
                       stroke_schedule_method='bounded_phasec_frame_budgets')
            records.append(rec)
            cursor+=duration
        finish=cursor
    for r in records:
        r['stroke_start_s']=r['start_frame']/fps
        r['stroke_end_s']=r['end_frame']/fps
    return records,finish


def schedule(project,quality='final'):
    frame_size(quality)  # Validate the output profile before constructing paths.
    root,cfg,pages=read_project(project)
    folder=root/'narration'
    plan=_read(folder/'plan.json')
    bundle=_read(folder/'audio_bundle.json')
    revision=sha256(json.dumps([cfg,pages],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if revision!=plan['board_revision'] or any(u.get('needs_reading_review') for u in plan['utterances']):
        raise ValueError('Rebuild or review the narration plan before scheduling')
    if bundle.get('board_revision')!=plan['board_revision']:
        raise ValueError('Outdated audio bundle')
    audio={x['utterance_id']:x for x in bundle['utterances']}
    uu=plan['utterances']
    if len(audio)!=len(bundle['utterances']) or len(audio)!=len(uu) or set(audio)!={u['id'] for u in uu}:
        raise ValueError('Audio coverage mismatch')
    by_page=defaultdict(list)
    for u in uu:
        by_page[u['page_id']].append(u)
        if bundle.get('provider_mode') in ('doubao', 'qwen'):
            from .native_sentence import check_published_reading
            check_published_reading(u, audio[u['id']], bundle['provider_mode'])
        if audio[u['id']]['tts_text']!=u['tts_text']:
            raise ValueError(f"Stale audio for {u['id']}; run synthesize")
    project_pages={p['page_id'] for p in pages}
    if set(by_page)!=project_pages:
        raise ValueError('Narration plan and project have different pages')
    settings=cfg['settings']
    fps=int(settings.get('fps',25))
    if not 0<fps<=120:
        raise ValueError('Invalid video frame rate')
    frame_sample=lambda k: round(k*SR/fps)
    sample_frame=lambda n: math.ceil(n*fps/SR)
    timing=settings.get('narration',{})
    ms=lambda n: round(SR*n/1000)
    groups=[]
    sounds=folder/quality
    sounds.mkdir(exist_ok=True)
    for g in cfg['groups']:
        fname=g['filename']
        if Path(fname).name!=fname or not fname.lower().endswith('.mp4'):
            raise ValueError(f'Invalid output name: {fname}')
        target=sounds/(Path(fname).stem+'.wav')
        group=dict(filename=fname,pages=[],utterances=[],audio_path=str(target.relative_to(root)))
        track=bytearray()
        cursor=0
        for index in g['pages']:
            page=pages[index]
            pid=page['page_id']
            if not by_page[pid]:
                raise ValueError(f'Page without narration: {pid}')
            items=_load_page(page,settings,fps)
            start_frame=group['pages'][-1]['end_frame'] if group['pages'] else 0
            cursor=frame_sample(start_frame)+ms(timing.get('page_start_pause_ms',480))
            strokes=[]
            completed={}
            pg=dict(page_id=pid,start_frame=start_frame,strokes=strokes)
            for u in by_page[pid]:
                a=audio[u['id']]
                data=_pcm(root,a)
                track.extend(bytes(2*cursor-len(track)))
                track.extend(data)
                check_observation(u,items,completed,start_frame,cursor,SR,fps)
                rows,finish=_phrase(u,a,items,start_frame,cursor,fps,timing.get('writing_lead_ms',120))
                strokes.extend(rows)
                for row in rows:
                    completed[row['element_id'],row['stroke_id']]=row['end_frame']
                speech_end=cursor+a['sample_count']
                write_end=frame_sample(finish)
                group['utterances'].append(dict(utterance_id=u['id'],page_id=pid,audio_sample_start=cursor,
                    audio_sample_count=a['sample_count'],audio_path=a['audio_path'],events=a['events'],
                    subtitle_text=u['subtitle_text'],alignment_granularity=a['alignment_granularity'],
                    writing_tail_samples=max(0,write_end-speech_end),pause_after_ms=u.get('pause_after_ms',240)))
                if 'board_steps' in u:
                    group['utterances'][-1].update(visual_policy=u.get('visual_policy','write'),
                        visible_refs=u.get('visible_refs',[]), semantic_step_count=len(u['board_steps']))
                cursor=max(speech_end,write_end)+ms(u.get('pause_after_ms',240))
            actual=[(s['element_id'],s['stroke_id']) for s in strokes]
            if actual!=list(items):
                bad=next((i for i,(a,b) in enumerate(zip(actual,items)) if a!=b),min(len(actual),len(items)))
                raise ValueError(f'{pid}: speech bindings violate pen order/coverage at stroke {bad}: {actual[bad:bad+2]} vs {list(items)[bad:bad+2]}')
            cursor+=ms(timing.get('page_end_pause_ms',1350))
            pg['end_frame']=sample_frame(cursor)
            cursor=frame_sample(pg['end_frame'])
            group['pages'].append(pg)
        group.update(frames=group['pages'][-1]['end_frame'],sample_count=cursor)
        track.extend(bytes(2*cursor-len(track)))
        with tempfile.TemporaryDirectory(dir=sounds) as tmp:
            pending=Path(tmp)/'audio.wav'
            with wave.open(str(pending),'wb') as w:
                w.setparams((1,2,SR,0,'NONE','not compressed'))
                w.writeframes(track)
            os.replace(pending,target)
        groups.append(group)
    ledger=dict(version=1,board_revision=plan['board_revision'],quality=quality,sample_rate=SR,fps=fps,groups=groups)
    save_json(folder/f'timeline-{quality}.json',ledger)
    return ledger


def _subtitles(group):
    def stamp(sample):
        ms=round(1000*sample/SR)
        seconds,ms=divmod(ms,1000)
        minutes,s=divmod(seconds,60)
        h,m=divmod(minutes,60)
        return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'
    lines=[]
    for n,u in enumerate(group['utterances'],1):
        at=u['audio_sample_start']
        lines.extend([str(n),f"{stamp(at)} --> {stamp(at+u['audio_sample_count'])}",u['subtitle_text'],''])
    return '\n'.join(lines)+'\n'


def _draw_page(root,page,sheet,settings,size,emit):
    frame=PageFrame(page,root,size,settings)
    canvas=Image.fromarray(frame.blank)
    font_path=subprocess.check_output(['fc-match','-f','%{file}','Noto Sans CJK SC'],text=True)
    font=ImageFont.truetype(font_path,max(12,round(size[1]*.017)))
    label='AI 合成语音'
    ImageDraw.Draw(canvas).text((size[0]-10,size[1]-3),label,font=font,anchor='rb',fill='#556575')
    elements={el['id']:el for el in page['elements']}
    table={el['id']:{s['id']:s for s in vector_strokes(el)} for el in elements.values()}
    for r in sheet['strokes']:
        if r.get('display_on_entry'):
            el=elements[r['element_id']]
            complete_phasec_stroke(canvas,table[el['id']][r['stroke_id']],frame,el['style'].get('phasec_pen'))
    active=np.array(canvas)
    cursor=sheet['start_frame']
    for r in sheet['strokes']:
        if r.get('display_on_entry'):
            continue
        if r['start_frame']<cursor:
            raise ValueError('Overlapping pen events')
        for _ in range(r['start_frame']-cursor):
            emit(active)
        el=elements[r['element_id']]
        stroke=table[el['id']][r['stroke_id']]
        n=r['end_frame']-r['start_frame']
        active,_=phasec_sequence(active,[stroke],frame,n,settings,r['start_frame'],emit,el,frame_budgets=[n])
        cursor=r['end_frame']
    for _ in range(sheet['end_frame']-cursor):
        emit(active)


def _publish_group(clip, audio, dest, group, subtitles):
    final=clip.parent/'final.mp4'
    inputs=['-i',str(clip),'-i',str(audio)]
    tracks=['-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','128k']
    srt=clip.parent/'zh.srt'
    if subtitles:
        srt.write_text(_subtitles(group),encoding='utf8')
        inputs.extend(['-i',str(srt)])
        tracks.extend(['-map','2:s:0','-c:s','mov_text','-metadata:s:s:0','language=zho',
                       '-disposition:s:0','0'])
    subprocess.run([ffmpeg(),'-nostdin','-hide_banner','-loglevel','error','-y',*inputs,*tracks,
                    '-metadata','comment=AI 合成语音','-movflags','+faststart',str(final)],check=True)
    os.replace(final,dest)
    sidecar=dest.with_suffix('.srt')
    if subtitles:
        os.replace(srt,sidecar)
    else:
        sidecar.unlink(missing_ok=True)


def render(project,quality='final'):
    root,cfg,pages=read_project(project)
    lookup={p['page_id']:p for p in pages}
    ledger=schedule(project,quality)
    folder=root/('video' if quality=='final' else 'preview')
    folder.mkdir(exist_ok=True)
    logs=root/'logs'
    logs.mkdir(exist_ok=True)
    size=frame_size(quality)
    outputs=[]
    for group in ledger['groups']:
        dest=folder/group['filename']
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            work=Path(tmp)
            clip=work/'board.mp4'
            with encoder(clip,size,ledger['fps'],logs/f'ffmpeg-narrated-{quality}.log') as emit:
                for sheet in group['pages']:
                    _draw_page(root,lookup[sheet['page_id']],sheet,cfg['settings'],size,emit)
            _publish_group(clip, root/group['audio_path'], dest, group,
                           cfg['settings'].get('narration',{}).get('subtitles',True))
        outputs.append(dest)
    return outputs
