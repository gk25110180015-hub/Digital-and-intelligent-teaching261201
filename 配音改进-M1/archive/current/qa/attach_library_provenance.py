"""Include the source utterance, processing details and routing proof in the distributed bank."""
import hashlib
import shutil
import sys
from pathlib import Path
from handwriting_board.storage import read,save

def attach(run):
    bank=run/"voice-library"
    terms=read(bank/"term-audio.json")["terms"]
    others=read(run/"qa/greek-candidates/other-letters.json")
    for stage in others:
        assert stage["recording"]==terms[stage["name"]]["recording"]
    reports=bank/"provenance"
    reports.mkdir(exist_ok=True)
    shutil.copy2(run/"qa/greek-candidates/other-letters.json",reports/"other-letters.json")
    shutil.copy2(run/"qa/greek-candidates/routing-24.json",reports/"routing-24.json")
    for name in ("phi","psi"):
        token=terms[name]["recording"]
        meta=read(bank/"terms"/token/"source.json")
        shutil.copy2(run/"voice-candidates"/meta["provenance"]["source_file"],reports/f"{name}-carrier.wav")
    for f in ("context-comparison-candidate.json",):
        shutil.copy2(run/"qa"/f,reports/f)

if __name__=="__main__":
    attach(Path(sys.argv[1]))
