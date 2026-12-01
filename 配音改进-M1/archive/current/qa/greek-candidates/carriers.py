from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os,hashlib
from handwriting_board.narration_audio import online,read_wave,save
base=Path(os.environ['N'])/'qa/greek-candidates'
carriers={'pi':'pie','mu':'mew','nu':'new','rho':'row','xi':'zee','chi':'Kai'}
def record(item):
    name,word=item
    d=base/(name+'-carrier')
    d.mkdir(exist_ok=True)
    if (d/'candidate.json').exists():return
    events=online(d,word+'.','zh-CN-XiaoxiaoNeural','-8%')
    pcm=read_wave(d/'speech.wav')
    save(d/'candidate.json',dict(name=name,source_text=word+'.',voice='zh-CN-XiaoxiaoNeural',rate='-8%',events=events,
         pcm_sha256=hashlib.sha256(pcm).hexdigest(),samples=len(pcm)//2))
    print(name,events[0]['text'],flush=True)
with ThreadPoolExecutor(3) as pool:list(pool.map(record,carriers.items()))
