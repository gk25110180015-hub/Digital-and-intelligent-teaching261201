"""Generate standalone public English dictionary words in the established Mandarin TTS voice."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from handwriting_board.narration_audio import online
from handwriting_board.storage import save
base=Path(os.environ['N'])/'voice-candidates'
voice='zh-CN-XiaoxiaoNeural'
def build(pair):
    term,word=pair
    for variant,text in [('isolate',word+'.'),('carrier','读作 '+word+'，接下来。'),('carrier2','先说 '+word+' 一次。')]:
        path=base/(term+'-'+variant)
        path.mkdir(exist_ok=True)
        try:
            events=online(path,text,voice,'-8%')
            save(path/'source.json',dict(voice=voice,text=text,events=events,rate='-8%'))
            print(path.name,[(e['text'],e['start_s'],e['end_s']) for e in events],flush=True)
        except Exception as error:
            print(path.name,'ERROR',str(error),flush=True)
with ThreadPoolExecutor(2) as pool:list(pool.map(build,[('phi','fie'),('psi','sigh')]))
