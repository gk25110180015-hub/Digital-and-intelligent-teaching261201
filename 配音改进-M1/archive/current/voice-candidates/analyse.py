from pathlib import Path
import os,json,wave
from scipy.signal import correlate,find_peaks, resample_poly
from scipy.linalg import solve_toeplitz
import numpy as np
base=Path(os.environ['N'])/'voice-candidates'
sr=24000
def read(p):
 with wave.open(str(p)) as f:return np.frombuffer(f.readframes(f.getnframes()),'<i2').astype(float)/32768.
def write(p,y):
 with wave.open(str(p),'wb') as f:
  f.setparams((1,2,sr,0,'NONE','not compressed'))
  f.writeframes(np.rint(np.clip(y,-.999,.999)*32768).astype('<i2').tobytes())
def samples(y):
 rows=[]
 for center in range(480,len(y)-480,120):
  v=y[center-480:center+480].copy();v-=v.mean();n=len(v);win=np.hanning(n);spec=np.abs(np.fft.rfft(v*win))**2
  rms=20*np.log10(np.linalg.norm(v)/np.sqrt(n)+1e-9)
  lag=np.arange(48,250);ac=correlate(v,v,mode='full',method='fft')[n-1+lag]
  power=np.r_[0,np.cumsum(v*v)]
  cc=ac/np.maximum(1e-10,(power[n-lag]*(power[n]-power[lag]))**.5)
  peaks=find_peaks(cc)[0];f0=0
  if len(peaks) and rms>-47:
   ix=peaks[(cc[peaks]>.68)&(cc[peaks]>=max(cc[peaks])*.955)]
   if len(ix):f0=sr/lag[ix[0]]
  freqs=np.arange(len(spec))*sr/n
  centroid=sum(freqs*spec)/max(1e-9,sum(spec))
  rows.append([center/sr,rms,f0,centroid])
 return np.asarray(rows)
def view():
 for p in sorted(base.glob('p*-*/speech.wav')):
  d=samples(read(p));ev=json.load(open(p.parent/'events.json'));s=next(x for x in ev if x['text'] in ('fie','sigh'))
  print(p.parent.name,s['start_s'],s['end_s'])
  print(' '.join(f'{t:.2f}:{l:.0f}/{hz:.0f}/{cen/1000:.1f}' for t,l,hz,cen in d[::4] if s['start_s']-.06<=t<=s['end_s']+.22))
if __name__=='__main__':view()
