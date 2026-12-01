from pathlib import Path
import hashlib,json,sys,zipfile
n,c=map(Path,sys.argv[1:])
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
docs=[n/'校音与试听说明.md',n/'重点发音连听.wav',*n.glob('*/video/*.mp4')]
public={p.name:sha(p) for p in docs}
for p in (c/'references/math-lexicon').glob('*'):
 if p.is_file():public['课程术语词库/'+p.name]=sha(p)
assert len(list(n.glob('*/video/*.mp4')))==3 and not list(n.glob('*/video/*.srt'))
assert all(json.load(open(n/k/'qa/narration-final.json'))['passed'] for k in ('pages','probe'))
assert json.load(open(n/'qa/encoded-terms.json'))['passed']
files={}
def add(base,prefix,patterns):
 for pattern in patterns:
  for p in base.glob(pattern):
   if p.is_file():files[prefix+p.relative_to(base).as_posix()]=p
add(c,'code/',('handwriting_board/math_lexicon.py','handwriting_board/math_reading.py','handwriting_board/narration*.py',
 'handwriting_board/__main__.py','handwriting_board/schemas/*.json','references/math-lexicon/*',
 'references/zh-classroom-v1.json','references/narration.md','tests/test_math_lexicon.py','tests/test_narration*.py','tests/test_term_audio.py'))
add(c,'code/',('.tools/narration-pronunciation/terms/*/speech.wav','.tools/narration-pronunciation/terms/*/source.json'))
(n/'qa/local-delivery.json').write_text(json.dumps(public,ensure_ascii=False,indent=2))
add(n,'',('校音与试听说明.md','qa/*.json','qa/*regression*.log','qa/delivery-checksums.log','qa/verify_term_audio.py',
 'qa/check_and_extract.py','qa/build-term-bank.py','qa/test-generic-term-boundaries.py','qa/decoded-tone-check.py','qa/generic*.wav','qa/new-sentence-test.wav','qa/protected*.wav'))
for k in ('pages','probe'):
 add(n/k,k+'/',('project.yaml','input/**/*','ir/*.json','storyboard.json','narration/*json',
 'narration/audio-cache/*.json','narration/audio-cache/*.wav','narration/term-splices/*.json','qa/*.json'))
log=(n/'qa/regression-final.log').read_text()
assert log.rstrip().endswith('OK'),log[-300:]
path=n/'校音工程与验收.zip';part=path.with_suffix('.part')
with zipfile.ZipFile(part,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
 for name,p in sorted(files.items()):z.write(p,name)
with zipfile.ZipFile(part) as z:assert z.testzip() is None
part.replace(path);print("release",sha(path),path.stat().st_size)
