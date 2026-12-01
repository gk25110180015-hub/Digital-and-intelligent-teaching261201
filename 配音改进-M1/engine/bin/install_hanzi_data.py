"""Install the pinned original Hanzi Writer character data with its upstream license."""
import argparse
import base64
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile
from urllib.request import urlopen

VERSION = "2.0.1"
SHA512 = "nbQwM+MaryGoq7pBMIZLCd3lFq03nXuJuwku1+6UbjL58uU+9OULVcMkoNvNuJSoIV7f1bbPRfD4D/LQa5S7qg=="


def install(archive, target):
    if base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode() != SHA512:
        raise ValueError("字符包 SHA-512 校验失败")
    target.mkdir(parents=True,exist_ok=True)
    with tarfile.open(archive,"r:gz") as package:
        for entry in package:
            name=PurePosixPath(entry.name).name
            if entry.isfile() and (name=="ARPHICPL.TXT" or
                    len(name)==6 and name.endswith(".json") and "\u3400"<=name[0]<="\u9fff"):
                (target/name).write_bytes(package.extractfile(entry).read())


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--archive",type=Path)
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        archive=args.archive
        if not archive:
            archive=Path(tmp)/"data.tgz"
            url=f"https://registry.npmjs.org/hanzi-writer-data/-/hanzi-writer-data-{VERSION}.tgz"
            with urlopen(url,timeout=60) as response,archive.open("wb") as out:
                shutil.copyfileobj(response,out)
        install(archive,Path(__file__).resolve().parents[1]/"handwriting_board/hanzi_data")
