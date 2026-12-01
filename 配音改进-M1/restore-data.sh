#!/usr/bin/env bash
# 从仓库提供的两套字形源包恢复完整索引，并恢复课程的版本化音库链接。
set -eu
root=$(cd "$(dirname "$0")" && pwd)
python_bin=${BOARD_PYTHON:-python3}
"$python_bin" "$root/engine/bin/install_hanzi_data.py" --archive "$root/datasets/hanzi-writer-data-2.0.1.tgz"
"$python_bin" "$root/engine/bin/import_phasec.py" "$root/datasets/makemeahanzi" --all --output "$root/engine/.tools/phasec/full-index"
for course in pages probe; do
  target="$root/archive/current/$course/narration/term-library"
  if [ -e "$target" ] || [ -L "$target" ]; then
    if [ "$(realpath "$target")" != "$(realpath "$root/archive/current/voice-library")" ]; then
      echo "已有其他音库，请核对 $target" >&2
      exit 1
    fi
  else
    ln -s ../../voice-library "$target"
  fi
done
