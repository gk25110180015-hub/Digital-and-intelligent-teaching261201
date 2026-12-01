"""Export verified same-script WAVs and provenance for the blinded listening tool."""
import argparse
from pathlib import Path
import shutil
from handwriting_board.narration_audio import digest
from handwriting_board.storage import read, save


def export(project, out):
    bundle = read(project/"narration/audio_bundle.json")
    out.mkdir(exist_ok=True,parents=True)
    units = []
    for u in bundle["utterances"]:
        ident = u["utterance_id"]
        data = project/u["audio_path"]
        if digest(data.read_bytes()) != u["audio_sha256"]:
            raise ValueError("WAV hash mismatch: "+ident)
        shutil.copyfile(data,out/(ident+".wav"))
        units.append(dict(id=ident,text=u["spoken_text"],audio_sha256=u["audio_sha256"],
                          model=u["model"],voice=u["voice"],rate=u["rate"],request_hash=u["request_hash"]))
    save(out/"manifest.json",{"units":units})


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    export(args.project,args.output)
