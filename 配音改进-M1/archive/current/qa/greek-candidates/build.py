"""Generate Chinese-narrator pronunciation candidates for public Greek names."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json,os,hashlib
from handwriting_board.narration_audio import online,read_wave,save
dest=Path(os.environ['N'])/'qa/greek-candidates'
letters=json.loads(Path('references/math-lexicon/greek-letters.json').read_text())['letters']
# Disambiguate common English abbreviations and Chinese romanization homographs.
carriers={'pi':'pie','rho':'row','mu':'mew','nu':'new','chi':'kye','xi':'zai',
          'eta':'ayta','tau':'towel','upsilon':'upsilon'}
def candidate(row):
    name=row['name']
    # Store the dictionary name itself first. Ambiguous items require review.
    text=name+'.'
    d=dest/name
    d.mkdir(exist_ok=True)
    if (d/'candidate.json').exists():return
    events=online(d,text,'zh-CN-XiaoxiaoNeural','-8%')
    pcm=read_wave(d/'speech.wav')
    save(d/'candidate.json',dict(name=name,source_text=text,voice='zh-CN-XiaoxiaoNeural',rate='-8%',events=events,
         pcm_sha256=hashlib.sha256(pcm).hexdigest(),samples=len(pcm)//2))
    print(name,[x['text'] for x in events],len(pcm)//2,flush=True)
with ThreadPoolExecutor(3) as pool:list(pool.map(candidate,[r for r in letters if r['name'] not in ('phi','psi')]))
