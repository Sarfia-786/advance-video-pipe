"""Attach checkpointed still and clip assets to the timestamped editorial plan."""
from pathlib import Path
import os
import json

root = Path(os.environ["AMAZON_WORK_DIR"]).expanduser().resolve()
storyboard = root / 'storyboard.json'
plan = json.loads(storyboard.read_text())
checkpoint = json.loads((root/'generated_assets/visual-checkpoint.json').read_text())
cues = json.loads((root/'generated_assets/documentary-cues.json').read_text())['cues']
for shot in plan['shots']:
    start, end = shot['start_seconds']*1000, shot['end_seconds']*1000
    shot['narration_cues'] = [cue for cue in cues if cue['startMs'] < end and cue['endMs'] > start]
    asset = checkpoint.get(shot['scene_id'])
    if asset and (root/asset['scene_clip']).is_file():
        shot.update(asset, selected_model='ImageGen (model identifier undisclosed)',
                    selected_provider='Codex ImageGen', motion_processor='FFmpeg zoompan',
                    generation_status='animated_still_rendered',
                    cropped_asset_path=f"generated_assets/visual_frames/{shot['scene_id']}.png")
    else:
        shot['generation_status'] = 'blocked_missing_asset'
out = storyboard.with_suffix('.tmp')
out.write_text(json.dumps(plan,indent=2,ensure_ascii=False)+'\n')
out.replace(storyboard)
