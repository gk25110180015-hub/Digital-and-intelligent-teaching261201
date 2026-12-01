"""Record spectral/changing-vowel evidence for the evaluated dictionary terms."""
from analyse import *
from scipy.signal import lfilter
def formants(x,t):
    y=x[int(sr*(t-.02)):int(sr*(t+.02))]
    if len(y)<500:return []
    y=resample_poly(y,5,12); fs=10000
    y=lfilter([1,-.96],[1],y)*np.hamming(len(y))
    order=12
    ac=correlate(y,y)[len(y)-1:len(y)+order]
    roots=np.roots(np.r_[1,solve_toeplitz(ac[:order],-ac[1:])])
    roots=roots[(np.imag(roots)>0)&(np.abs(roots)>.83)]
    fr=np.angle(roots)*fs/(2*np.pi)
    return sorted(int(f) for f in fr if 220<f<4900)
def desc(x):
    d=samples(x)
    v=d[(d[:,2]>0)&(d[:,1]>-32)]
    if not len(v):return {}
    centers=np.quantile(v[:,0],[.1,.35,.6,.85])
    f=v[0,0]
    pre=d[(d[:,0]<f-.01)&(d[:,1]>-48)]
    return dict(vowel_centers_s=[round(float(t),3) for t in centers],
       lpc_resonances_hz=[formants(x,t) for t in centers],
       prevoicing_centroid_hz=round(float(np.median(pre[:,3]))) if len(pre) else None,
       prevoicing_frame_rms_db=round(float(np.median(pre[:,1])),2) if len(pre) else None)
out={}
for t in ('phi','psi'):
 for v in ('carrier','native44','preserved'):
    out[f'{t}-{v}']=desc(read(base/f'{t}-{v}'/'unit.wav'))
 x=read(Path(os.environ['C'])/'.tools/narration-pronunciation/terms'/t/'speech.wav')
 out[t+'-legacy']=desc(x)
(base/'phonetic-inspection.json').write_text(json.dumps(out,indent=2))
for k,v in out.items():print(k,v['prevoicing_centroid_hz'],v['prevoicing_frame_rms_db'],v['lpc_resonances_hz'])
