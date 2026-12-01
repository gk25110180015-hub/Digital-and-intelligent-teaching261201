"""Reproducible phrase-synchronous demonstration from source slide regions.

This backend reveals source regions; it does NOT claim to recover handwriting.
Production uses the same measured timeline with the existing stroke renderer.
"""
import argparse, json, math, subprocess, wave
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, SR = 1920, 1080, 25, 24000
FONT_PATH = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'

def font(size):
    return ImageFont.truetype(FONT_PATH, size, index=2)

def wav_read(path):
    with wave.open(str(path),'rb') as w:
        if (w.getframerate(),w.getsampwidth(),w.getnchannels()) != (SR,2,1):
            raise ValueError(f'Unexpected PCM format: {path}')
        return np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').copy()

def wav_write(path, a):
    with wave.open(str(path),'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(a.astype('<i2').tobytes())

def stamp(t):
    ms=round(t*1000)
    return f'{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}'

def wrap(text, draw, f, maxwidth):
    lines=[]; part=''
    for c in text:
        if draw.textlength(part+c,font=f)>maxwidth and part:
            lines.append(part);part=c
        else:part+=c
    if part:lines.append(part)
    return lines

def inspect_coverage(project, out):
    reports=[]
    for page,path in project['sources'].items():
        arr=np.array(Image.open(path).convert('RGB'))
        ink=arr.min(2)<205
        ink[:9]=False;ink[-9:]=False;ink[:,:9]=False;ink[:,-9:]=False
        mask=np.zeros(ink.shape,dtype=bool)
        for seg in project['segments']:
            if seg['page']!=int(page):continue
            for x0,y0,x1,y1 in seg['regions']:mask[y0:y1,x0:x1]=True
        missed=ink&~mask
        ys,xs=np.where(missed)
        r=dict(page=int(page),ink_pixels=int(ink.sum()),unassigned_pixels=int(missed.sum()),
               covered_fraction=float(1-missed.sum()/max(1,ink.sum())))
        if len(xs):
            r['unassigned_bbox']=[int(xs.min()),int(ys.min()),int(xs.max()),int(ys.max())]
            im=Image.fromarray(arr);d=ImageDraw.Draw(im)
            d.rectangle(r['unassigned_bbox'],outline='red',width=4)
            im.save(out/f'page{page}_unassigned.png')
        reports.append(r)
    (out/'source_region_coverage.json').write_text(json.dumps(reports,indent=2))
    return reports

def make_page(path):
    src=Image.open(path).convert('RGB')
    a=np.array(src)
    # Most pixels in each row are background. Median recovers original flat panel.
    rowbg=np.median(a[:,110:-100],axis=1).astype('uint8')
    clean=a.copy()
    ink=a.min(2)<254
    ink[:9]=False;ink[-9:]=False;ink[:,:9]=False;ink[:,-9:]=False
    clean[ink]=np.broadcast_to(rowbg[:,None,:],a.shape)[ink]
    scale=min(1800/src.width,905/src.height)
    size=(round(src.width*scale),round(src.height*scale))
    pos=((W-size[0])//2,53+(905-size[1])//2)
    return dict(src=src,clean=Image.fromarray(clean),scale=scale,size=size,pos=pos)

def subtitle_overlay(text):
    im=Image.new('RGBA',(W,115),(255,255,255,255));d=ImageDraw.Draw(im)
    d.line((88,0,W-88,0),fill=(219,228,237),width=2)
    f=font(30);lines=wrap(text,d,f,W-240)
    if len(lines)>2:raise ValueError('Subtitle exceeds two lines')
    for i,line in enumerate(lines):
        width=d.textlength(line,font=f)
        d.text(((W-width)/2,12+40*i),line,font=f,fill=(33,53,73))
    return im.convert('RGB')

def render(project_path, out, video, images_only=False):
    out.mkdir(parents=True,exist_ok=True)
    project=json.loads(project_path.read_text())
    segs=[s for s in project['segments'] if s['video']==video]
    sources={int(k):make_page(v) for k,v in project['sources'].items() if int(k) in {s['page'] for s in segs}}
    reports=inspect_coverage(project,out)
    if images_only:
        print(json.dumps(reports));return
    audio_dir=project_path.parent/'audio'
    timeline=[];chunks=[];n=0;page_windows=[]
    def silence(seconds):
        nonlocal n
        count=round(seconds*SR);chunks.append(np.zeros(count,dtype='<i2'));n+=count
    for page in sorted(sources):
        page_start=n/SR;silence(0.48)
        for s in [s for s in segs if s['page']==page]:
            meta=json.loads((audio_dir/f"{s['id']}.json").read_text())
            pcm=wav_read(audio_dir/f"{s['id']}.wav")
            start=n/SR;chunks.append(pcm);n+=len(pcm)
            events=meta['events'];speech_start=events[0]['start_s'] if events else 0
            speech_end=events[-1]['end_s'] if events else len(pcm)/SR
            row=dict(s,start_s=start,end_s=n/SR,
                speech_start_s=start+speech_start,speech_end_s=start+speech_end,
                render_start_s=start+max(0,speech_start-0.12),
                render_end_s=start+speech_end+0.05,
                timing_source='provider_wordboundaries_as_phrase_endpoints',
                actual_mapping_granularity='semantic_phrase',
                sample_start=round(start*SR),sample_count=len(pcm),
                global_word_boundaries=[dict(text=e['text'],start_s=start+e['start_s'],end_s=start+e['end_s']) for e in events])
            timeline.append(row);silence(s.get('pause_after_s',0.24))
        silence(1.35)
        page_windows.append(dict(page=page,start_s=page_start,end_s=n/SR))
    frames=math.ceil(n/SR*FPS);silence(frames/FPS-n/SR)
    audio=np.concatenate(chunks);dur=len(audio)/SR
    basename='01_累次积分公式_自然口读配音' if video==1 else '02_累次积分例题_自然口读配音'
    wav_path=out/(basename+'.wav');wav_write(wav_path,audio)
    srt='\n\n'.join(f"{i+1}\n{stamp(s['speech_start_s'])} --> {stamp(s['end_s'])}\n{s['spoken_text']}" for i,s in enumerate(timeline))+'\n'
    (out/(basename+'.srt')).write_text(srt)
    data=dict(schema_version='1.0',video=video,fps=FPS,sample_rate=SR,duration_s=dur,
              frame_count=frames,visual_backend='source_region_reveal',
              input_scope='original_user_slides_not_remote_server_stroke_engine',
              page_windows=page_windows,segments=timeline)
    (out/(basename+'_时间轴.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2))
    dest=out/(basename+'.mp4')
    cmd=['ffmpeg','-y','-hide_banner','-loglevel','error','-f','rawvideo','-pixel_format','rgb24','-video_size',f'{W}x{H}',
         '-framerate',str(FPS),'-i','pipe:0','-i',str(wav_path),'-c:v','libx264','-preset','veryfast','-crf','21','-threads','2',
         '-pix_fmt','yuv420p','-c:a','aac','-b:a','128k','-ar',str(SR),'-movflags','+faststart',str(dest)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    page_index=0;seg_index=0;current_page=None;completed_ids=set();base=None
    subtitles={s['id']:subtitle_overlay(s['spoken_text']) for s in timeline}
    empty_sub=subtitle_overlay('')
    thumb_times={round(frames*x):f'v{video}_{name}.png' for x,name in [(0.02,'start'),(.27,'formula'),(.51,'page2'),(.9,'late'),(.995,'final')]}
    try:
        for fidx in range(frames):
            t=fidx/FPS
            while page_index+1<len(page_windows) and t>=page_windows[page_index]['end_s']:page_index+=1
            page=page_windows[page_index]['page'];info=sources[page]
            if page!=current_page:
                base=Image.new('RGB',(W,H),'white')
                bg=info['clean'].resize(info['size'],Image.Resampling.LANCZOS)
                base.paste(bg,info['pos'])
                d=ImageDraw.Draw(base)
                d.text((90,9),'累次积分 · '+('公式讲解' if video==1 else '例题求解'),font=font(23),fill=(32,66,101))
                d.text((1460,10),f"第 {page_index+1} / 2 页   ·   AI合成语音",font=font(20),fill=(104,119,135))
                current_page=page
            while seg_index<len(timeline) and t>=timeline[seg_index]['end_s']:
                old=timeline[seg_index]
                if old['page']==page:
                    for box in old['regions']:paste_region(base,info,box,1)
                completed_ids.add(old['id']);seg_index+=1
            active=timeline[seg_index] if seg_index<len(timeline) and timeline[seg_index]['page']==page and t>=timeline[seg_index]['start_s'] else None
            frame=base.copy()
            if active:
                prog=max(0,min(1,(t-active['render_start_s'])/max(.01,active['render_end_s']-active['render_start_s'])))
                weights=[max(20,b[2]-b[0]) for b in active['regions']]
                elapsed=prog*sum(weights)
                for box,weight in zip(active['regions'],weights):
                    paste_region(frame,info,box,max(0,min(1,elapsed/weight)));elapsed-=weight
                frame.paste(subtitles[active['id']],(0,965))
            else:frame.paste(empty_sub,(0,965))
            draw=ImageDraw.Draw(frame)
            draw.rectangle((90,1055,W-90,1060),fill=(237,242,247))
            draw.rectangle((90,1055,90+(W-180)*t/dur,1060),fill=(53,113,166))
            if fidx in thumb_times:frame.save(out/thumb_times[fidx])
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        if proc.wait()!=0:raise RuntimeError('FFmpeg failed')
    except BaseException:
        proc.kill();raise
    print(json.dumps(dict(video=str(dest),duration_s=dur,segments=len(timeline),frames=frames),ensure_ascii=False),flush=True)

def paste_region(frame,info,box,progress):
    if progress<=0:return
    x0,y0,x1,y1=box;x1=x0+max(1,round((x1-x0)*progress))
    s=info['scale'];px,py=info['pos']
    target=(round(x0*s)+px,round(y0*s)+py,round(x1*s)+px,round(y1*s)+py)
    if target[2]<=target[0] or target[3]<=target[1]:return
    tile=info['src'].crop((x0,y0,x1,y1)).resize((target[2]-target[0],target[3]-target[1]),Image.Resampling.LANCZOS)
    frame.paste(tile,target[:2])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--project',type=Path,default=Path(__file__).with_name('narration_project.json'))
    p.add_argument('--output',type=Path,default=Path(__file__).with_name('output'));p.add_argument('--video',type=int,choices=[1,2],required=True)
    p.add_argument('--check-regions',action='store_true');a=p.parse_args()
    render(a.project,a.output,a.video,a.check_regions)
