"""Register the two checked classroom variants; retain the previous recording IDs."""
from pathlib import Path
import os,hashlib,json
from handwriting_board.narration_pronunciation_audio import register,INDEX,BANK,term_pcm
from handwriting_board.storage import read,save
folder=Path(os.environ['N'])/'voice-candidates'
records={}
for letter,word,phones in [('phi','fie','faɪ'),('psi','sigh','saɪ')]:
    old=read(INDEX)['terms'][letter]['recording']
    path=folder/(letter+'-selected.wav'); meta=read(folder/(letter+'-selected.json'))
    new=register(letter,path,'en-US',phones,word,'zh-CN-XiaoxiaoNeural')
    source=read(BANK/new/'source.json')
    source['provenance']=meta
    save(BANK/new/'source.json',source)
    raw,unit_meta=term_pcm(new)
    records[letter]=dict(previous_recording=old,recording=new,target_ipa=phones,
                         intended_language='en-US',synthesis_voice=source['voice'],public_recorded_word=word,
                         source=source['provenance'],raw_pcm_sha256=unit_meta['raw_pcm_sha256'],
                         inserted_samples=len(raw),effective_unit_sha256=hashlib.sha256(raw.tobytes()).hexdigest())
save(folder/'installed-units.json',records)
print([(k,v['recording'],v['inserted_samples']) for k,v in records.items()])
