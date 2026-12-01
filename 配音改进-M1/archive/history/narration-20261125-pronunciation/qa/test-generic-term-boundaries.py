import tempfile,os
from pathlib import Path
import numpy as np
from handwriting_board.math_lexicon import apply_lexicon
from handwriting_board.storage import read,save
from handwriting_board.narration_audio import synthesize,read_wave,write_wave
n=Path(os.environ['N'])
texts=['化成两个定积分然后求解。','计算曲线积分然后作差。']
rows=[]
with tempfile.TemporaryDirectory(dir=n) as tmp:
    d=Path(tmp)
    us=[dict(id=f'example{i}',spoken_text=s,source_text=s,tts_text=s,subtitle_text=s,bindings=[]) for i,s in enumerate(texts)]
    apply_lexicon(us)
    save(d/'narration/plan.json',dict(reading_profile="classroom",board_revision="test",utterances=us))
    bundle=synthesize(d,provider='local-auto',reference=d/'absent')
    for i,(u,a) in enumerate(zip(us,bundle['utterances'])):
        raw=read_wave(d/a['audio_path'])
        x=np.frombuffer(raw,'<i2')
        audit=read(d/'narration/term-splices'/(u['id']+'.json'))
        g=next(v for v in audit['lexical_units'] if v['text']==('定积分' if i==0 else '曲线积分'))
        assert g['protected'] and g['pause_after_samples']==4800
        assert not x[g['end_sample']:g['end_sample']+4800].any()
        if i:
            first,second=next((e,f) for e,f in zip(a['events'],a['events'][1:]) if e['text']=='曲线' and f['text']=='积分')
            assert abs(second['start_s']-first['end_s'])<1e-7
        write_wave(n/'qa'/f'generic-phrase-{i+1}.wav',raw)
        rows.append(dict(text=texts[i],passed=True,unit=g,events=a['events']))
    again=synthesize(d,provider='local-auto',reference=d/'absent')
    assert again['cache_hits']==2
save(n/'qa/generic-boundaries.json',dict(passed=True,cache_hits=2,cases=rows))
print('Both math compounds were kept intact, 200 ms silence measured after each.')
