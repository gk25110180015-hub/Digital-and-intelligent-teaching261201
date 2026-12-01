"""Prepare classroom Greek donors in the Mandarin lecturer's voice."""
import hashlib, json, os, wave
from pathlib import Path
import numpy as np
from handwriting_board.narration_pronunciation_audio import register
from handwriting_board.vector_parser import SYMBOLS

folder=Path(os.environ["N"])/"qa/greek-candidates"
lexfile=Path("references/math-lexicon/greek-letters.json")
table=json.loads(lexfile.read_text())
table["version"]="2026-11-25-zh-female-greek-v1"
table["sources"]=["https://www.cs.utexas.edu/~flame/tmp/chapter01-learn-the-greek-alphabet.html","https://people.bath.ac.uk/ensdasr/greekletters.pdf","https://www.mines.edu/greek-life/wp-content/uploads/sites/107/2021/02/NPC-Manual-of-Information_2021.pdf"]
overrides={"eta":"EY1 T AH0","xi":"Z IY1","omicron":"AA1 M IH0 K R AA2 N","tau":"T AW1","upsilon":"AH1 P S IH0 L AA2 N","mu":"M Y UW1"}
carriers={"mu","nu","rho","xi","chi","pi"}
commands=SYMBOLS | {"omicron":"ο","varkappa":"ϰ"}
report=[]
def dbfs(y):
    return 20*np.log10(max(1.,np.sqrt(np.mean(y*y)))/32768.)
for row in table["letters"]:
    name=row["name"]
    glyphs=[row["lower"],row["upper"],*row["variants"]]
    row["tex_commands"]=["\\"+k for k,v in commands.items() if v in glyphs]
    p=dict(term_id=name,language="en-US",alphabet="arpabet",phonemes=overrides.get(name) or row["english_phones"],voice="zh-CN-XiaoxiaoNeural")
    if name in ("phi","psi"):
        p.update(alphabet="ipa",phonemes={"phi":"faɪ","psi":"saɪ"}[name])
    row["pronunciation"]=p
    if name in ("phi","psi"): continue
    carrier="beta" if name=="eta" else name+"-carrier" if name in carriers else name
    directory=folder/carrier
    meta=json.loads((directory/"candidate.json").read_text())
    with wave.open(str(directory/"speech.wav")) as fin:
        assert (fin.getframerate(),fin.getnchannels(),fin.getsampwidth())==(24000,1,2)
        x=np.frombuffer(fin.readframes(fin.getnframes()),"<i2").astype(float)
    assert len(meta["events"])==1 and meta["events"][0]["text"].lower()==meta["source_text"].strip(".").lower()
    if name=="eta":
        # Remove the unvoiced burst and onset of /b/ in /beɪtə/.
        x=x[round(.226*24000):]
    y=np.pad(x,(0,(-len(x))%240)).reshape(-1,240)
    rms=np.sqrt(np.mean(y*y,axis=1))
    active=np.flatnonzero(rms>max(28.,rms.max()*.009))
    begin=max(0,active[0]*240-240)
    end=min(len(x),(active[-1]+1)*240+360)
    measured=y[rms>max(96.,rms.max()*.09)].flatten()
    gain=min(10**(np.clip(-18.3-dbfs(measured),-7.,7.)/20),(.88*32768)/np.abs(x).max())
    voiced=x[begin:end].copy()*gain
    fade=96
    voiced[:fade]*=np.sin(np.linspace(0,np.pi/2,fade))**2
    voiced[-fade:]*=np.cos(np.linspace(0,np.pi/2,fade))**2
    pcm=np.rint(voiced).astype("<i2").tobytes()
    out=folder/name/"donor.wav"
    with wave.open(str(out),"wb") as fout:
        fout.setparams((1,2,24000,0,"NONE","not compressed"))
        fout.writeframes(pcm)
    rid=register(name,out,p["language"],p["phonemes"],name,p["voice"])
    report.append(dict(name=name,source_text=meta["source_text"],voice=meta["voice"],rate=meta["rate"],
                       source_pcm_sha256=meta["pcm_sha256"],recording=rid,pcm_sha256=hashlib.sha256(pcm).hexdigest(),
                       carrier=carrier,cut_start_samples=round(.226*24000) if name=="eta" else 0,
                       active_rms_dbfs=round(dbfs(measured*gain),2),peak_dbfs=round(20*np.log10(np.max(np.abs(voiced))/32768),2),
                       duration_ms=round(len(voiced)/24),provider_boundary=meta["events"][0]["text"],
                       verification="PCM, source word boundary, duration, level and peak checked",human_audition=False))
assert len(report)==22
(folder/"other-letters.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
lexfile.write_text(json.dumps(table,ensure_ascii=False,indent=2)+"\n")
print("registered",len(report),[(r["name"],r["duration_ms"],r["active_rms_dbfs"]) for r in report])
