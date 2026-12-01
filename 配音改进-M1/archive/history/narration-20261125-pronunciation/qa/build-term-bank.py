"""Synthesize isolated public dictionary entries; no project utterances are sent."""
from pathlib import Path
from handwriting_board.narration_audio import online,save
from concurrent.futures import ThreadPoolExecutor
BANK=Path('.tools/narration-pronunciation/terms')
PUBLIC={'double-integral':('二虫积分。','zh-CN-XiaoxiaoNeural'),'convert':('化成。','zh-CN-XiaoxiaoNeural'),'curve':('取线。','zh-CN-XiaoxiaoNeural'),'difference':('做插。','zh-CN-XiaoxiaoNeural'),'prime':('苤。','zh-CN-XiaoxiaoNeural'),'phi':('fie.','en-US-JennyNeural'),'psi':('sigh.','en-US-JennyNeural'),'one':('一。','zh-CN-XiaoxiaoNeural'),'two':('二。','zh-CN-XiaoxiaoNeural')}
def work(item):
 name,(text,voice)=item
 d=BANK/name
 d.mkdir(exist_ok=True)
 events=online(d,text,voice,'-8%')
 save(d/'source.json',dict(text=text,voice=voice,events=events,rate='-8%'))
 print(name,[(e['text'],e['start_s'],e['end_s']) for e in events],flush=True)
with ThreadPoolExecutor(3) as pool:list(pool.map(work,PUBLIC.items()))
