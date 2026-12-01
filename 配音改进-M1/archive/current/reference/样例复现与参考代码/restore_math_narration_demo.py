"""Recover exact demo utterance PCM and metadata from three delivered WAV tracks.

python restore_math_narration_demo.py --data 数学配音样例_口语与时间轴.json --output restored --images-dir images
Only Python standard library is needed. The images option is optional for the
four mathematical stroke probes; it is required to render the source slides.
"""
import argparse,hashlib,json,wave
from pathlib import Path

def load(p):return json.loads(p.read_text(encoding='utf-8'))
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--data',type=Path,required=True)
    ap.add_argument('--output',type=Path,default=Path('restored'));ap.add_argument('--images-dir',type=Path)
    a=ap.parse_args();data=load(a.data);out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    tracks={}
    for tr in data['audio_tracks']:
        p=a.data.parent/tr['filename']
        if hashlib.sha256(p.read_bytes()).hexdigest()!=tr['sha256']:raise ValueError(f'Track checksum mismatch: {p}')
        with wave.open(str(p),'rb') as f:
            if (f.getframerate(),f.getnchannels(),f.getsampwidth())!=(24000,1,2):raise ValueError('Expected 24kHz mono PCM16')
            tracks[tr['id']]=f.readframes(f.getnframes())
    def restore(items,dirname):
        folder=out/dirname;folder.mkdir(exist_ok=True);result=[]
        for original in items:
            m=dict(original);sid=m['id'];start=m['sample_start']*2;count=m['sample_count']*2
            raw=tracks[m['track_id']][start:start+count]
            if len(raw)!=count or hashlib.sha256(raw).hexdigest()!=m['pcm_sha256']:raise ValueError(f'PCM mismatch: {sid}')
            wav=folder/(sid+'.wav')
            with wave.open(str(wav),'wb') as f:
                f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes(raw)
            m['wav']=str(wav);dump(folder/(sid+'.json'),m);result.append(m)
        dump(folder/'manifest.json',result)
        return result
    mainmeta=restore(data['main_audio_segments'],'audio')
    probes=restore(data['stroke_probe']['clips'],'probe_audio')
    project=data['narration_project']
    if a.images_dir:
        images=a.images_dir.resolve();paths={}
        for src in data['input_sources']:
            p=images/src['filename']
            if hashlib.sha256(p.read_bytes()).hexdigest()!=src['sha256']:raise ValueError(f'Source image checksum mismatch: {p.name}')
            paths[str(src['page'])]=str(p)
        project['sources']=paths
    dump(out/'narration_project.json',project)
    dump(out/'tts_segments.json',[{'id':s['id'],'text':s['tts_text'] if 'tts_text' in s else s['text']} for s in project['segments']])
    print(json.dumps({'restored_main':len(mainmeta),'restored_probes':len(probes),'output':str(out),'all_pcm_hashes_verified':True},ensure_ascii=False))

if __name__=='__main__':main()
