#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 ]]; then
  echo "Usage: $0 {pilot|animatic|verify} WORK_DIRECTORY" >&2
  exit 2
fi

mode="$1"
helpers="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export AMAZON_WORK_DIR="$(cd -- "$2" && pwd)"
python_bin="${AMAZON_PYTHON:-python3}"
base_url="${AMAZON_APP_URL:-http://127.0.0.1:3000}"
cd -- "$AMAZON_WORK_DIR"
mkdir -p scene_clips generation_logs

export_srt() {
  local source="$1" destination="$2"
  curl --fail --silent --show-error --max-time 60 \
    -H 'Content-Type: application/json' --data-binary "@$source" \
    -o "$destination.part" "${base_url%/}/api/platform/v1/captions/srt"
  mv -- "$destination.part" "$destination"
}

case "$mode" in
  pilot)
    : "${KOKORO_MODEL_DIR:?Set KOKORO_MODEL_DIR to the extracted Kokoro model directory}"
    "$python_bin" "$helpers/narration.py" --pilot --speaker 17
    export_srt generated_assets/pilot-cues.json generated_assets/pilot.srt
    "$python_bin" "$helpers/sound_design.py" --pilot
    "$python_bin" "$helpers/render.py" --pilot
    ;;
  animatic)
    : "${KOKORO_MODEL_DIR:?Set KOKORO_MODEL_DIR to the extracted Kokoro model directory}"
    "$python_bin" "$helpers/narration.py" --speaker 17
    export_srt generated_assets/documentary-cues.json amazon_documentary.srt
    "$python_bin" "$helpers/sound_design.py"
    "$python_bin" "$helpers/render.py" --prepare
    "$python_bin" "$helpers/assemble_storyboard.py"
    "$python_bin" "$helpers/render.py"
    ;;
  verify)
    "$python_bin" "$helpers/media_qc.py"
    ;;
  *)
    echo "Unknown mode: $mode" >&2
    exit 2
    ;;
esac
