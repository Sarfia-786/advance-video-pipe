# AMAZON — The Living Heart of Earth

This review package contains a ten-minute editorial animatic and a 30-second pilot. The animatic uses 90 AI-generated stills with editorial camera moves, synthesized narration, an original instrumental score, procedural ambience, and burned-in subtitles.

## Download

| File | Contents |
| --- | --- |
| [Ten-minute animatic](downloads/amazon_documentary_animatic.mp4) | 193.2 MiB. H.264 at 1920 × 1080 and 30 fps with stereo 48 kHz AAC. |
| [Thirty-second pilot](downloads/amazon_documentary_preview.mp4) | 37.3 MiB. Uses the same delivery format as the animatic. |
| [Extras and validation evidence](downloads/amazon-documentary-extras.zip) | External SRT, script, storyboard, three thumbnails, contact sheets, cue data, and QA reports. |
| [Audio stems](downloads/amazon-documentary-audio-stems.zip) | Narration, music, environmental audio, and the final mix as 48 kHz stereo WAV files. |

Open a file in GitHub and choose **Download raw file**. If you use a local clone, run `git lfs pull` after checking out the review branch.

## Review notes

- FFprobe measured 600.000 seconds and counted 18,000 frames in the animatic. Chromium played the cut and sought through all ten chapters. The decoded audio measured −14.0 LUFS and −1.6 dBTP. The decode scan found no black or near-static intervals. It detected silence only during the closing fade.
- The application caption API exported 118 measured and nonoverlapping cues. Some pictures still need retiming against the narration. For example, the toucan appears under the macaw narration. The scientific references could not be independently rechecked from the cloud environment.
- Native moving-footage generation is blocked. The cloud worker lacked an authorized, reachable MuAPI connection and a GPU-backed Wan2GP installation. The review cut contains simulated camera movement over still images and synthesized environmental sound. No paid provider jobs were submitted.
- The run passed 131 Node tests, 3 PostgreSQL credit-ledger scenarios, 3 local authentication integration scenarios, and 5 HTTP account and entitlement tests. Chromium passed 5 caption cases and, after a warm-server retry, all 3 account cases. Read `feature_test_report.md` and `ffprobe_report.json` inside the extras archive for the scope and evidence.

## Re-export captions and run app QA

Use Node.js 22, as in CI, or Node.js 24, as in the review run. Start the app from the repository root and set `WORK_DIR` to the directory where you extracted the extras archive.

```bash
ELECTRON_SKIP_BINARY_DOWNLOAD=1 npm ci --no-audit --no-fund
npm run build:packages
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Use another terminal to export the preserved cue data and run the caption and policy unit tests.

```bash
curl -fsS http://127.0.0.1:3000/api/platform/v1/captions/srt \
  -H 'Content-Type: application/json' \
  --data-binary "@$WORK_DIR/generated_assets/documentary-cues.json" \
  -o "$WORK_DIR/re-exported.srt"
node --test tests/captionsSrt.test.mjs tests/captionWords.test.mjs \
  tests/platformAccounts.test.mjs tests/platformAuthConfig.test.mjs \
  tests/platformEntitlements.test.mjs tests/platformCredits.test.mjs
```

Stop the development server before building. The caption browser suite uses the production build and the stock Playwright config.

```bash
npm run build
npx --no-install playwright install --with-deps --only-shell chromium
npx --no-install playwright test --workers=2
```

The account and credit integration checks also need disposable PostgreSQL and Mailpit instances. Follow the same environment values and test commands as CI. [Platform accounts CI](../../.github/workflows/platform-accounts.yml)

## Rebuild the review cuts

The portable runner regenerated the 30-second pilot and exported its subtitles through the repository caption handler.

The [offline workflow](offline/workflow.json) reuses the preserved image plates and regenerates the audio locally. Keep an editable working directory outside the checkout. Versions of the encoder, fonts, and model libraries can change output hashes.

Use Python 3.12 on a Linux host with FFmpeg and FFprobe, with the `libx264` encoder and ASS subtitle and `loudnorm` filters. Install the FluidSynth shared library, the TimGM6mb soundfont, Open Sans, and Liberation Serif. On Debian or Ubuntu the corresponding packages include `ffmpeg`, `libfluidsynth3`, `timgm6mb-soundfont`, `fonts-open-sans`, and `fonts-liberation`.

From the repository root, set `WORK_DIR` to the extracted extras directory and keep the local app running. Install the pinned CPU narration dependencies and download the Kokoro model.

```bash
python3.12 -m venv "$WORK_DIR/.venv"
"$WORK_DIR/.venv/bin/python" -m pip install -r docs/amazon-documentary/offline/requirements.txt

curl -fL --retry 3 \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-int8-multi-lang-v1_0.tar.bz2 \
  -o "$WORK_DIR/kokoro.tar.bz2"
printf '%s  %s\n' 72c347230107ef8a31098ec4d468a605244beef5f1ed00db97efa13518800653 \
  "$WORK_DIR/kokoro.tar.bz2" | sha256sum --check
tar -xjf "$WORK_DIR/kokoro.tar.bz2" -C "$WORK_DIR"

export KOKORO_MODEL_DIR="$WORK_DIR/kokoro-int8-multi-lang-v1_0"
export AMAZON_PYTHON="$WORK_DIR/.venv/bin/python"
bash docs/amazon-documentary/offline/reproduce.sh pilot "$WORK_DIR"
bash docs/amazon-documentary/offline/reproduce.sh animatic "$WORK_DIR"
bash docs/amazon-documentary/offline/reproduce.sh verify "$WORK_DIR"
```

The helper defaults to the app at `http://127.0.0.1:3000` and the Debian TimGM6mb path. Use `AMAZON_APP_URL` or `AMAZON_SOUNDFONT` to set alternatives. Rendering reuses completed shot clips and cached narration in the working directory. The verify step checks both cuts and the four audio stems, then writes local QA outputs.
