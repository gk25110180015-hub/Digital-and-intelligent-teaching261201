"""Cut acoustically bounded words, compare the prosody options and write reusable units."""
from analyse import *
import subprocess
def active(y):
 k=120
 blocks=y[:len(y)//k*k].reshape(-1,k)
 level=np.sqrt(np.mean(blocks**2,axis=1))
 ix=np.flatnonzero(level>25/32768)
 return max(0,(ix[0]-3)*k),min(len(y),(ix[-1]+4)*k)
def prep(y):
 # Compare measured level over speech-bearing 10 ms windows.
 z=y[:len(y)//240*240].reshape(-1,240)
 z=z[(z*z).mean(axis=1)>10**(-39/10)]
 db=10*np.log10(np.mean(z*z))
 gain=np.clip(-18.3-db,-3,3)
 y=y*10**(gain/20)
 y[:84]*=np.linspace(0,1,84);y[-120:]*=np.linspace(1,0,120)
 return y,round(db,2),round(gain,2)
def features(y):
 d=samples(y);voiced=d[(d[:,2]>0)&(d[:,1]>-32)]
 return dict(duration_s=round(len(y)/sr,3),f0_median_hz=round(float(np.median(voiced[:,2])),1),
             active_rms_db=round(float(10*np.log10(np.mean(y[np.abs(y)>.012]**2))),1))
def review():
 metrics={}
 for name, acut,bcut in [('phi',.557,.912),('psi',.553,.944)]:
  for kind in ('isolate','carrier','native44','native64','preserved'):
   d=base/f'{name}-{kind}';d.mkdir(exist_ok=True)
   src=base/f'{name}-carrier' if kind=='preserved' else d
   x=read(src/'speech.wav')
   a,b=active(x) if kind=='isolate' else (round(acut*sr),round(bcut*sr))
   if kind=='preserved':
    freq=.81 if name=='phi' else .745
    write(d/'unprocessed.wav',x[a:b])
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(d/'unprocessed.wav'),
     '-af',f'rubberband=pitch={freq}:formant=preserved:pitchq=quality','-ar',str(sr),str(d/'adjusted.wav')],check=True)
    y=read(d/'adjusted.wav')
   else:y=x[a:b].copy()
   y,origdb,gain=prep(y)
   write(d/'unit.wav',y)
   metrics[d.name]=dict(**features(y),raw_gain_db=float(gain),raw_active_rms=float(origdb),
    carrier_start_sample=int(a),carrier_end_sample=int(b),source_file=str((src/'speech.wav').relative_to(base)),pitch_method=kind)
 (base/'candidate-metrics.json').write_text(json.dumps(metrics,indent=2))
 print([(n,m['duration_s'],m['f0_median_hz'],m['active_rms_db']) for n,m in metrics.items()])
if __name__=='__main__':review()
