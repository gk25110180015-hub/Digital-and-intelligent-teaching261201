"""Keep the original unvoiced /f/ or /s/ attack and transition to the adjusted vowel."""
from analyse import *
from prepare import prep,features
for label,transition in [('phi',.107),('psi',.135)]:
 d=base/(label+'-preserved'); original=read(base/(label+'-carrier')/'unit.wav'); voiced=read(d/'unit.wav')
 assert len(original)==len(voiced)
 n=len(original);start=round((transition-.012)*sr);stop=round((transition+.012)*sr)
 # Preserve the original pronunciation of aperiodic consonants when shifting voiced pitch.
 weight=np.ones(n);weight[:start]=0
 weight[start:stop]=.5-.5*np.cos(np.linspace(0,np.pi,stop-start))
 blend=(1-weight)*original+weight*voiced
 y,level,gain=prep(blend)
 path=base/f'{label}-selected.wav'
 write(path,y)
 report=dict(source='zh-CN-XiaoxiaoNeural',rate='-8%',public_carrier='读作 '+('fie' if label=='phi' else 'sigh')+'，接下来。',
  method='Mandarin carrier recording; original fricative, cosine crossfade into formant-preserving pitch-adjusted vowel; level alignment',
  crossfade_start_sample=start,crossfade_end_sample=stop,normalized_rms_requested_db=-18.3,
  pitch_ratio=.81 if label=='phi' else .745,final_level_trim_db=gain,
  metrics=features(y),source_file=f'{label}-carrier/speech.wav')
 (base/f'{label}-selected.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 print(label,report['metrics'])
