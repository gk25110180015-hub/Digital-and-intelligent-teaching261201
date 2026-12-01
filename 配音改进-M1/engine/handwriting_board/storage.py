import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

import fcntl
import yaml


def read(path):
    raw = Path(path).read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return yaml.safe_load(raw)


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    os.replace(f.name, path)


@contextmanager
def project_lock(root):
    with (Path(root)/".board.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
