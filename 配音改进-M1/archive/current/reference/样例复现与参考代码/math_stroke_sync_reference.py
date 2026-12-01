"""Render four mathematics speech/stroke probes with authored centreline paths.

Usage:
  python render_probe.py --segments audio/manifest.json --output result.mp4

Input: an array of four objects, in the order f(x), f'(x), 52/15, sqrt(x+1).
Each object accepts wav, duration_s (or duration), text (or spoken_text), and
events (or word_boundaries) with text/start_s/end_s. It also accepts optional
start_s (absolute start), hold_after, and writing_end_s (relative override).
All paths below are manually authored open centreline paths, never font
outlines. Their order is one pedagogical convention, not a universal standard.
"""
from __future__ import annotations
import argparse
import json
import math
import subprocess
import wave
from pathlib import Path
from dataclasses import dataclass, field
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 25
INK = (23, 53, 82)
ACCENT = (0, 132, 145)
FONT_PATH = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'


def cubic(p0, p1, p2, p3, steps=35):
    ts = np.linspace(0, 1, steps)
    return [tuple((1-t)**3*np.array(p0)+3*(1-t)**2*t*np.array(p1)+
                  3*(1-t)*t*t*np.array(p2)+t**3*np.array(p3)) for t in ts]


def path(*pieces):
    points = []
    for piece in pieces:
        points += piece
    return points


def glyph(name):
    """Normalised manually authored strokes. y increases downwards."""
    if name == 'f':
        return [cubic((64, 9), (34, -10), (29, 49), (21, 100)),
                [(12, 45), (61, 45)]]
    if name == 'x':
        return [[(10, 29), (62, 86)], [(65, 27), (10, 88)]]
    if name == '(':
        return [cubic((26, 4), (0, 29), (0, 75), (26, 102))]
    if name == ')':
        return [cubic((5, 4), (33, 30), (33, 77), (5, 102))]
    if name == "'":
        return [[(17, 0), (6, 27)]]
    if name == '5':
        return [[(57, 5), (15, 5), (12, 42)],
                path(cubic((12, 42), (68, 20), (74, 86), (31, 93)),
                     cubic((31, 93), (17, 95), (5, 87), (4, 83))) ]
    if name == '2':
        return [path(cubic((7, 23), (13, -8), (68, -1), (63, 28)),
                     cubic((63, 28), (59, 47), (28, 67), (7, 91)),
                     [(7, 91), (67, 91)])]
    if name == '1':
        return [[(14, 22), (36, 4), (36, 92)], [(16, 93), (58, 93)]]
    if name == '+':
        return [[(8, 55), (68, 55)], [(38, 25), (38, 85)]]
    raise ValueError(f'Unsupported centreline glyph {name}')


@dataclass
class Stroke:
    id: str
    object_id: str
    points: list
    start: float
    end: float
    row: int
    width: float = 5.0
    spoken_anchor: str | None = None
    binding_level: str = 'phrase'
    source: str = 'authored_centerline_template_v1'
    distances: np.ndarray = field(init=False, repr=False)

    def __post_init__(self):
        p = np.array(self.points, dtype=float)
        self.distances = np.r_[0., np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]

    def partial_points(self, t):
        if t <= self.start:
            return []
        if t >= self.end:
            return self.points
        progress = (t-self.start)/(self.end-self.start)
        # A gentle velocity envelope, parameterised by arclength.
        progress = progress*progress*(3-2*progress)
        d = progress*self.distances[-1]
        j = min(len(self.points)-2, int(np.searchsorted(self.distances, d, side='right')-1))
        r = (d-self.distances[j])/max(1e-9, self.distances[j+1]-self.distances[j])
        tip = np.array(self.points[j])*(1-r)+np.array(self.points[j+1])*r
        return self.points[:j+1]+[tuple(tip)]


def add_glyph(strokes, name, object_id, x, y, scale, begin, end, row,
              anchor=None, binding='phrase'):
    ps = glyph(name)
    # Preserve the defined order; production adds a bounded duration allocator.
    if end <= begin:
        raise ValueError('Non-positive writing window')
    lens = [sum(math.dist(a,b) for a,b in zip(p,p[1:])) for p in ps]
    total = sum(lens)
    cursor = begin
    for i, (p, length) in enumerate(zip(ps, lens)):
        finish = end if i == len(ps)-1 else cursor+(end-begin)*length/total
        points = [(x+u*scale, y+v*scale) for u,v in p]
        strokes.append(Stroke(f'{object_id}.stroke{i}', object_id, points,
                              cursor, finish, row, 5.2*scale, anchor, binding))
        cursor = finish


def event(clip, token, occurrence=0):
    hits = [e for e in clip.get('events', clip.get('word_boundaries', []))
            if e.get('text','').strip().lower() == token.lower()]
    if len(hits) <= occurrence:
        return None
    hit = hits[occurrence]
    return (float(hit.get('start_s', hit.get('start',0))),
            float(hit.get('end_s', hit.get('end',0))))


def load_clips(filename):
    p = Path(filename)
    value = json.loads(p.read_text(encoding='utf-8'))
    if isinstance(value,dict):
        value = value.get('segments', value.get('clips'))
    if len(value) != 4:
        raise ValueError('Provide exactly four speech segments: function, prime, fraction, root.')
    clips = []
    cursor = 1.0
    for i,c in enumerate(value):
        c = dict(c)
        wav = Path(c['wav'])
        if not wav.is_absolute():
            wav = p.parent/wav
        with wave.open(str(wav),'rb') as f:
            if f.getnchannels()!=1 or f.getsampwidth()!=2:
                raise ValueError('Expected mono PCM16 WAV, e.g. FFmpeg -ac 1 -ar 24000.')
            audio = np.frombuffer(f.readframes(f.getnframes()),dtype=np.int16)
            sr = f.getframerate()
        c.update(id=c.get('id',f'probe_{i+1}'),wav=str(wav),audio=audio,sample_rate=sr,
                 duration_s=len(audio)/sr, start_s=float(c.get('start_s',cursor)))
        c['spoken_text'] = c.get('spoken_text',c.get('text',''))
        c['end_s'] = c['start_s']+c['duration_s']
        cursor = c['end_s']+float(c.get('hold_after',1.25))
        clips.append(c)
    if len({c['sample_rate'] for c in clips}) != 1:
        raise ValueError('All clips must use the same sample rate.')
    return clips, cursor+1.2


def build_strokes(clips):
    strokes = []
    row_y = [235,425,620,835]
    for r,clip in enumerate(clips):
        t = clip['start_s']
        dur = clip['duration_s']
        x,y = 570,row_y[r]
        if r in (0,1):
            f = event(clip,'f')
            xx = event(clip,'x')
            if not f or not xx:
                raise ValueError('This word-anchor probe requires real f and x boundaries; use phrase mode in production when unavailable.')
            add_glyph(strokes,'f',f'r{r}.function',x,y,1.05,
                      t+max(0,f[0]-.08),t+f[1],r,'f','word')
            after_f = f[1]
            shift=0
            if r==1:
                pr=event(clip,'撇')
                if not pr:
                    raise ValueError('Prime probe requires a real 撇 boundary; cannot claim word alignment without it.')
                add_glyph(strokes,"'",'r1.prime',x+72,y-3,.7,
                          t+pr[0],t+pr[1],r,'撇','word')
                after_f=pr[1]
                shift=20
            lp_begin = after_f
            lp_end = after_f+.12
            add_glyph(strokes,'(',f'r{r}.silent_open',x+80+shift,y,1.05,
                      t+lp_begin,t+lp_end,r,None,'silent_attached')
            xs=max(xx[0],lp_end)
            xe=max(xx[1],xs+.24)
            add_glyph(strokes,'x',f'r{r}.argument',x+119+shift,y,1.05,
                      t+xs,t+xe,r,'x','word_window')
            add_glyph(strokes,')',f'r{r}.silent_close',x+204+shift,y,1.05,
                      t+xe,t+xe+.16,r,None,'silent_attached')
        elif r==2:
            events=clip.get('events',[])
            b=events[0]['start_s'] if events else 0.0
            e=events[-1]['end_s'] if events else dur
            e=max(e,b+1.6)
            total=e-b
            y-=28
            add_glyph(strokes,'5','r2.fraction.numerator.5',x+5,y,.7,
                      t+b,t+b+total*.23,r,clip['spoken_text'],'compound_phrase')
            add_glyph(strokes,'2','r2.fraction.numerator.2',x+60,y,.7,
                      t+b+total*.23,t+b+total*.45,r,clip['spoken_text'],'compound_phrase')
            strokes.append(Stroke('r2.fraction.bar.stroke0','r2.fraction.bar',
                [(x-5,y+76),(x+122,y+76)],t+b+total*.45,t+b+total*.55,r,4.3,
                clip['spoken_text'],'compound_phrase'))
            add_glyph(strokes,'1','r2.fraction.denominator.1',x+8,y+87,.7,
                      t+b+total*.55,t+b+total*.74,r,clip['spoken_text'],'compound_phrase')
            add_glyph(strokes,'5','r2.fraction.denominator.5',x+60,y+87,.7,
                      t+b+total*.74,t+e,r,clip['spoken_text'],'compound_phrase')
        else:
            # The complete radical is a single semantic binding. Its coverage is
            # explicit; no ambiguous "sqrt(x) + 1" interpretation is introduced.
            ev=clip.get('events',[])
            b=ev[0]['start_s'] if ev else 0.0
            e=ev[-1]['end_s'] if ev else dur
            span=max(1.6,e-b)
            x-=30
            strokes.append(Stroke('r3.root.symbol.stroke0','r3.root.symbol',
                [(x,y+58),(x+13,y+51),(x+31,y+92),(x+57,y+8),(x+309,y+8)],
                t+b,t+b+.28*span,r,5.0,clip['spoken_text'],'compound_phrase'))
            add_glyph(strokes,'x','r3.root.radicand.x',x+75,y+11,.8,
                      t+b+.28*span,t+b+.53*span,r,clip['spoken_text'],'compound_phrase')
            add_glyph(strokes,'+','r3.root.radicand.plus',x+153,y+11,.8,
                      t+b+.53*span,t+b+.75*span,r,clip['spoken_text'],'compound_phrase')
            add_glyph(strokes,'1','r3.root.radicand.one',x+232,y+11,.8,
                      t+b+.75*span,t+b+span,r,clip['spoken_text'],'compound_phrase')
    return strokes


def font(size):
    return ImageFont.truetype(FONT_PATH,size)


def static_frame():
    im=Image.new('RGB',(W,H),'#ffffff')
    d=ImageDraw.Draw(im)
    d.text((95,55),'数学口读与笔画同步',font=font(54),fill=INK)
    d.text((98,132),'按数学语义绑定声音；保留没有读出的书写符号。',font=font(27),fill='#647787')
    labels=['函数记号','导数记号','分数','根式']
    reads=['f x','f 撇 x','十五分之五十二','x 加一，整体开平方']
    notes=['括号随函数对象写出','“撇”对齐独立的一笔','分数整体绑定同一短语','根号覆盖整个 x + 1']
    ys=[235,425,620,835]
    for i,y in enumerate(ys):
        d.text((100,y+13),f'0{i+1}',font=font(28),fill='#008491')
        d.text((163,y+10),labels[i],font=font(34),fill=INK)
        d.text((1040,y+7),'读作  '+reads[i],font=font(33),fill=INK)
        d.text((1040,y+60),notes[i],font=font(25),fill='#6C7D8A')
        if i<3:
            line_y=y+155 if i!=2 else y+188
            d.line([(100,line_y),(1810,line_y)],fill='#E7EDF2',width=2)
    d.text((100,1020),'AI 合成语音 · 数学笔画为人工中心线模板 · 分数与根式采用短语级同步',
           font=font(22),fill='#6C7D8A')
    return im


def render_frame(base,strokes,t,scale=2,show_tip=True):
    layer=Image.new('RGBA',(W*scale,H*scale),(255,255,255,0))
    d=ImageDraw.Draw(layer)
    tip=None
    for s in strokes:
        pts=s.partial_points(t)
        if len(pts)<2:
            continue
        p=[(round(x*scale),round(y*scale)) for x,y in pts]
        width=max(1,round(s.width*scale))
        d.line(p,fill=INK+(255,),width=width,joint='curve')
        rad=width/2
        for xx,yy in [p[0],p[-1]]:
            d.ellipse((xx-rad,yy-rad,xx+rad,yy+rad),fill=INK+(255,))
        if s.start<t<s.end:
            tip=pts[-1]
    layer=layer.resize((W,H),Image.Resampling.LANCZOS)
    out=Image.alpha_composite(base.convert('RGBA'),layer).convert('RGB')
    if tip and show_tip:
        dd=ImageDraw.Draw(out)
        xx,yy=tip
        dd.ellipse((xx-5,yy-5,xx+5,yy+5),fill=ACCENT)
    return out


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--segments',required=True)
    p.add_argument('--output',required=True)
    p.add_argument('--fps',type=int,default=25)
    p.add_argument('--still-only',action='store_true')
    a=p.parse_args()
    out=Path(a.output)
    out.parent.mkdir(parents=True,exist_ok=True)
    clips,total=load_clips(a.segments)
    strokes=build_strokes(clips)
    total=max(total,max(s.end for s in strokes)+1.5)
    sr=clips[0]['sample_rate']
    samples=math.ceil(total*sr)
    mix=np.zeros(samples,dtype=np.int16)
    for c in clips:
        offset=round(c['start_s']*sr)
        mix[offset:offset+len(c['audio'])]=c['audio']
    wav_out=out.with_suffix('.wav')
    with wave.open(str(wav_out),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(sr);f.writeframes(mix.tobytes())
    base=static_frame()
    render_frame(base,strokes,total,show_tip=False).save(out.with_suffix('.png'))
    # Export evidence, preserving provider events and declared sync precision.
    timeline={'schema':'math_speech_probe_v1','fps':a.fps,'width':W,'height':H,
              'duration_s':total,'rendering':'authored_centreline_strokes',
              'known_limits':['Templates are illustrative authored handwriting paths, not a unique mathematical stroke standard.',
                              'Prime uses a provider word boundary; fractions and radicals bind the whole spoken phrase.',
                              'Silent parentheses remain visible and are allocated explicit writing time.'],
              'clips':[{k:v for k,v in c.items() if k not in ['audio']} for c in clips],
              'strokes':[{k:v for k,v in s.__dict__.items() if k!='distances'} for s in strokes]}
    out.with_suffix('.timeline.json').write_text(json.dumps(timeline,ensure_ascii=False,indent=2),encoding='utf-8')
    if a.still_only:
        print(out.with_suffix('.png'))
        return
    cmd=['ffmpeg','-y','-v','error','-f','rawvideo','-pixel_format','rgb24',
         '-video_size',f'{W}x{H}','-framerate',str(a.fps),'-i','-',
         '-i',str(wav_out),'-c:v','libx264','-preset','veryfast','-crf','20',
         '-pix_fmt','yuv420p','-c:a','aac','-b:a','128k','-ar',str(sr),
         '-movflags','+faststart','-shortest',str(out)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    n=math.ceil(total*a.fps)
    for i in range(n):
        proc.stdin.write(render_frame(base,strokes,i/a.fps).tobytes())
        if i%100==0:print(f'{i}/{n}',flush=True)
    proc.stdin.close()
    if proc.wait()!=0:raise RuntimeError('FFmpeg failed')
    print(json.dumps({'video':str(out),'duration_s':total,'frames':n,'strokes':len(strokes)},ensure_ascii=False))


if __name__=='__main__':
    main()
