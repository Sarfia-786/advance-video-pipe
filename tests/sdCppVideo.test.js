const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const { fileURLToPath } = require('node:url');
const Module = require('node:module');

const { WAN_VIDEO_MODEL, getWanVideoConfig, buildWanVideoArgs } = require('../electron/lib/sdCppVideo');

function fixtures(t) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sd-wan-'));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    function file(name) {
        const pathname = path.join(dir, name);
        fs.writeFileSync(pathname, 'checkpoint fixture');
        return pathname;
    }
    const env = {
        OPEN_GENERATIVE_AI_SD_WAN_MODEL: file('Wan transformer.gguf'),
        OPEN_GENERATIVE_AI_SD_WAN_T5XXL: file('UMT5 text encoder.gguf'),
        OPEN_GENERATIVE_AI_SD_WAN_VAE: file('Wan 2.1 VAE.safetensors'),
    };
    return { dir, file, env };
}

test('Wan is unready until it has an executable and three readable files', (t) => {
    const { dir, file, env } = fixtures(t);
    const missing = getWanVideoConfig(process.execPath, {});
    assert.equal(missing.ready, false);
    assert.match(missing.unavailableReason, /OPEN_GENERATIVE_AI_SD_WAN_MODEL/);
    assert.match(missing.unavailableReason, /OPEN_GENERATIVE_AI_SD_WAN_T5XXL/);
    assert.match(missing.unavailableReason, /OPEN_GENERATIVE_AI_SD_WAN_VAE.*OPEN_GENERATIVE_AI_SD_WAN_TAE/);

    assert.match(getWanVideoConfig(dir, env).unavailableReason, /OPEN_GENERATIVE_AI_SD_CLI/);
    assert.match(getWanVideoConfig(process.execPath, {
        ...env, OPEN_GENERATIVE_AI_SD_WAN_MODEL: dir,
    }).unavailableReason, /OPEN_GENERATIVE_AI_SD_WAN_MODEL/);

    const vae = getWanVideoConfig(process.execPath, env);
    assert.equal(vae.ready, true);
    assert.equal(vae.decoderFlag, '--vae');
    assert.equal(vae.files.decoder, env.OPEN_GENERATIVE_AI_SD_WAN_VAE);

    const taePath = file('taew2_1.safetensors');
    const tae = getWanVideoConfig(process.execPath, { ...env, OPEN_GENERATIVE_AI_SD_WAN_TAE: taePath });
    assert.equal(tae.ready, true);
    assert.equal(tae.decoderFlag, '--taesd');
    assert.equal(tae.files.decoder, taePath);
});

test('sd.cpp receives CPU video options, checkpoint paths and WebM output as individual arguments', (t) => {
    const { dir, file, env } = fixtures(t);
    const config = getWanVideoConfig(process.execPath, {
        ...env, OPEN_GENERATIVE_AI_SD_WAN_TAE: file('taew2_1.safetensors'),
    });
    const output = path.join(dir, 'generated video.webm');
    const { args, steps } = buildWanVideoArgs(config, {
        prompt: 'A jaguar walking',
        aspect_ratio: '9:16',
        steps: 2,
        video_length: 5,
        negative_prompt: 'blur',
    }, output, 42);
    const value = (flag) => args[args.indexOf(flag) + 1];
    assert.equal(steps, 2);
    assert.equal(value('-M'), 'vid_gen');
    assert.equal(value('--backend'), 'cpu');
    assert.equal(value('--diffusion-model'), config.files.model);
    assert.equal(value('--t5xxl'), config.files.textEncoder);
    assert.equal(value('--taesd'), config.files.decoder);
    assert.equal(args.includes('--vae'), false);
    assert.equal(value('-p'), 'A jaguar walking');
    assert.equal(value('-o'), output);
    assert.equal(value('-W'), '288');
    assert.equal(value('-H'), '512');
    assert.equal(value('--video-frames'), '5');
    assert.equal(value('--fps'), '16');
    assert.equal(value('--seed'), '42');
    assert.equal(value('-n'), 'blur');
    assert.throws(() => buildWanVideoArgs(config, { video_length: 6 }, output, 42), /multiple of four plus one/);
});

test('the desktop catalog exposes Wan CPU only in text-to-video and dispatches it to sd.cpp', async (t) => {
    const { getLocalModelById, localT2VModels, localI2VModels } = await import('../src/lib/localModels.js');
    const { localAI } = await import('../src/lib/localInferenceClient.js');
    const { id, name, type, provider, aspectRatios } = WAN_VIDEO_MODEL;
    const front = getLocalModelById(id);
    assert.deepEqual(front, { id, name, type, family: 'wan', provider, aspectRatios });
    assert.ok(localT2VModels.includes(front));
    assert.ok(!localI2VModels.includes(front));
    const previousWindow = global.window;
    t.after(() => { global.window = previousWindow; });
    global.window = {
        localAI: {
            isElectron: true,
            generate: params => ({ engine: 'sdcpp', params }),
            wan2gp: { generate: params => ({ engine: 'wan2gp', params }) },
        },
    };
    assert.equal((await localAI.generate({ model: id })).engine, 'sdcpp');
    assert.equal((await localAI.generate({ model: 'wan2gp:wan21-t2v-1.3b' })).engine, 'wan2gp');
    assert.equal((await localAI.generate({ model: 'dreamshaper-8' })).engine, 'sdcpp');
});

test('sd.cpp IPC preserves image results and saves or cleans up video runs', async (t) => {
    const { dir, env } = fixtures(t);
    const originalEnv = {};
    for (const [key, value] of Object.entries({
        ...env,
        OPEN_GENERATIVE_AI_SD_CLI: process.execPath,
        OPEN_GENERATIVE_AI_SD_WAN_TAE: '',
        OPEN_GENERATIVE_AI_LOCAL_AI_DIR: dir,
    })) {
        originalEnv[key] = process.env[key];
        process.env[key] = value;
    }
    t.after(() => {
        for (const [key, value] of Object.entries(originalEnv)) {
            if (value === undefined) delete process.env[key];
            else process.env[key] = value;
        }
    });

    const handlers = new Map();
    const progress = [];
    const electron = {
        ipcMain: { handle: (name, handler) => handlers.set(name, handler) },
        app: { getPath: () => dir, on: () => {} },
        BrowserWindow: { getAllWindows: () => [{ webContents: { send: (_, event) => progress.push(event) } }] },
    };
    let processFixture;
    const originalLoad = Module._load;
    Module._load = function (request, parent, isMain) {
        if (request === 'electron') return electron;
        const loaded = originalLoad.call(this, request, parent, isMain);
        if (request !== 'child_process' || !parent?.filename.endsWith('localInference.js')) return loaded;
        return {
            ...loaded,
            spawn(binary, args) {
                const child = new EventEmitter();
                child.stdout = new EventEmitter();
                child.stderr = new EventEmitter();
                child.kill = (signal) => { child.signal = signal; };
                processFixture = { child, binary, args, out: args[args.indexOf('-o') + 1] };
                return child;
            },
        };
    };
    try {
        require('../electron/lib/localInference').register();
    } finally {
        Module._load = originalLoad;
    }

    function start(params) {
        const pending = handlers.get('local-ai:generate')(null, params);
        // Keep a failed assertion from leaving the engine timer running.
        const { child } = processFixture;
        t.after(() => child.emit('close', null));
        pending.catch(() => {});
        return pending;
    }

    const models = await handlers.get('local-ai:list-models')();
    assert.equal(models.find(model => model.id === WAN_VIDEO_MODEL.id).ready, true);
    const videoParams = { model: WAN_VIDEO_MODEL.id, prompt: 'moving water', steps: 2, video_length: 5, seed: 5 };
    const generation = start(videoParams);
    const { child, out, binary } = processFixture;
    assert.equal(binary, process.execPath);
    await assert.rejects(handlers.get('local-ai:generate')(null, videoParams), /already running/);
    child.stderr.emit('data', Buffer.from('step 1/2'));
    fs.writeFileSync(out, 'WebM result fixture');
    child.emit('close', 0);
    const video = await generation;
    assert.match(video.path, /\.webm$/);
    assert.equal(video.mediaType, 'video');
    assert.equal(fileURLToPath(video.url), video.path);
    assert.equal(fs.readFileSync(video.path, 'utf8'), 'WebM result fixture');
    assert.ok(!fs.existsSync(path.dirname(out)));
    assert.deepEqual(progress.map(event => event.status), ['starting', 'generating', 'done']);

    const cancelled = start(videoParams);
    handlers.get('local-ai:cancel-generation')();
    assert.equal(processFixture.child.signal, 'SIGTERM');
    processFixture.child.emit('close', null);
    await assert.rejects(cancelled, /Generation cancelled/);
    assert.ok(!fs.existsSync(path.dirname(processFixture.out)));

    const noVideo = start(videoParams);
    processFixture.child.emit('close', 0);
    await assert.rejects(noVideo, /produced no WebM video/);
    assert.ok(!fs.existsSync(path.dirname(processFixture.out)));

    fs.writeFileSync(path.join(dir, 'models', 'DreamShaper_8_pruned.safetensors'), 'image model fixture');
    const imageGeneration = start({ model: 'dreamshaper-8', prompt: 'still frame', seed: 12 });
    assert.match(processFixture.out, /\.png$/);
    assert.ok(!processFixture.args.includes('vid_gen'));
    fs.writeFileSync(processFixture.out, 'image result fixture');
    processFixture.child.emit('close', 0);
    assert.deepEqual(await imageGeneration, {
        url: `data:image/png;base64,${Buffer.from('image result fixture').toString('base64')}`,
        seed: 12,
    });
    assert.ok(!fs.existsSync(processFixture.out));
});
