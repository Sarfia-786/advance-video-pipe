const fs = require('fs');
const os = require('os');
const path = require('path');
const { resolveGenerationSteps, resolveGuidanceScale } = require('./localInferenceRuntime');

const RESOLUTIONS = { '16:9': [512, 288], '9:16': [288, 512], '1:1': [384, 384] };
const WAN_VIDEO_MODEL = {
    id: 'sdcpp:wan21-t2v-1.3b',
    name: 'Wan 2.1 1.3B (sd.cpp CPU)',
    description: 'Local text-to-video using your Wan 2.1 model files and a recent sd-cli. CPU generation can take a long time.',
    provider: 'sdcpp',
    type: 'video',
    family: 'wan',
    aspectRatios: Object.keys(RESOLUTIONS),
    defaultSteps: 20,
    defaultGuidance: 6,
    tags: ['video', 'cpu'],
};

const CONFIG = {
    model: 'OPEN_GENERATIVE_AI_SD_WAN_MODEL',
    textEncoder: 'OPEN_GENERATIVE_AI_SD_WAN_T5XXL',
    vae: 'OPEN_GENERATIVE_AI_SD_WAN_VAE',
    tae: 'OPEN_GENERATIVE_AI_SD_WAN_TAE',
};

function readableFile(file, mode = fs.constants.R_OK) {
    try {
        fs.accessSync(file, mode);
        const stat = fs.statSync(file);
        return stat.isFile() && stat.size > 0;
    } catch {
        return false;
    }
}

function getWanVideoConfig(binaryPath, env = process.env) {
    const tae = env[CONFIG.tae]?.trim();
    const decoderEnv = tae ? CONFIG.tae : CONFIG.vae;
    const files = {};
    const missing = [];
    for (const [name, variable] of [['model', CONFIG.model], ['textEncoder', CONFIG.textEncoder], ['decoder', decoderEnv]]) {
        const value = env[variable]?.trim();
        if (value && readableFile(value)) {
            files[name] = path.resolve(value);
        } else {
            missing.push(name === 'decoder' && !value ? `${CONFIG.vae} (or ${CONFIG.tae})` : variable);
        }
    }

    if (missing.length) {
        return { ready: false, unavailableReason: `Set these variables to readable Wan 2.1 files before launching the app: ${missing.join(', ')}.` };
    }
    if (!readableFile(binaryPath, fs.constants.X_OK)) {
        return { ready: false, unavailableReason: 'Set OPEN_GENERATIVE_AI_SD_CLI to a recent sd-cli with CPU and WebM support before launching the app.' };
    }
    return { ready: true, files, decoderFlag: tae ? '--taesd' : '--vae' };
}

function buildWanVideoArgs(config, params, outPath, seed) {
    const dimensions = Object.hasOwn(RESOLUTIONS, params.aspect_ratio) ? RESOLUTIONS[params.aspect_ratio] : RESOLUTIONS['16:9'];
    const steps = resolveGenerationSteps(params, WAN_VIDEO_MODEL);
    const frames = Number(params.video_length ?? 33);
    if (!Number.isSafeInteger(frames) || frames <= 1 || frames % 4 !== 1) {
        throw new Error('Wan 2.1 needs a video frame count of 5, 9, 13, or another multiple of four plus one.');
    }
    const { model, textEncoder, decoder } = config.files;
    const args = [
        '-M', 'vid_gen',
        '--backend', 'cpu',
        '-t', String(os.availableParallelism()),
        '--diffusion-model', model,
        '--t5xxl', textEncoder,
        config.decoderFlag, decoder,
        '-p', params.prompt || '',
        '-o', outPath,
        '-W', String(dimensions[0]), '-H', String(dimensions[1]),
        '--video-frames', String(frames), '--fps', '16',
        '--steps', String(steps),
        '--cfg-scale', String(resolveGuidanceScale(params, WAN_VIDEO_MODEL)),
        '--sampling-method', 'euler', '--flow-shift', '3.0',
        '--seed', String(seed),
        '-v',
    ];
    if (params.negative_prompt) args.push('-n', params.negative_prompt);
    return { args, steps };
}

module.exports = { WAN_VIDEO_MODEL, getWanVideoConfig, buildWanVideoArgs };
