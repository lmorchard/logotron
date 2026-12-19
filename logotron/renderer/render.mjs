#!/usr/bin/env node
/**
 * Headless jslogo -> @napi-rs/canvas -> ffmpeg MP4 renderer for logotron.
 *
 * Runs a Logo program in two deterministic passes with a shared PRNG seed:
 *   Pass 1 (dry-run): validates syntax/runtime, counts turtle ops & wait frames.
 *   Pass 2 (render):  replays with adaptive frame pacing and pipes raw RGBA frames to ffmpeg.
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import { createCanvas } from '@napi-rs/canvas';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const JSLOGO_DIR = path.join(__dirname, 'vendor', 'jslogo');

function parseArgs(argv) {
  const args = {
    input: null,
    output: null,
    width: 800,
    height: 600,
    fps: 30,
    bg: '#161822',
    fg: '#f8f8f2',
    turtleColor: '#4ade80',
    maxOps: 25000,
    maxExecCalls: 250000,
    maxDrawFrames: 240,
    maxWaitSeconds: 3.0,
    holdSeconds: 1.5,
    timeoutMs: 15000,
    seed: null,
    hideTurtle: false,
    ffmpeg: 'ffmpeg',
    json: false,
  };

  for (let i = 2; i < argv.length; i++) {
    const k = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new Error(`Missing value for ${k}`);
      return argv[++i];
    };
    switch (k) {
      case '--input': args.input = next(); break;
      case '--output': args.output = next(); break;
      case '--width': args.width = Number(next()); break;
      case '--height': args.height = Number(next()); break;
      case '--fps': args.fps = Number(next()); break;
      case '--bg': args.bg = next(); break;
      case '--fg': args.fg = next(); break;
      case '--turtle-color': args.turtleColor = next(); break;
      case '--max-ops': args.maxOps = Number(next()); break;
      case '--max-exec-calls': args.maxExecCalls = Number(next()); break;
      case '--max-draw-frames': args.maxDrawFrames = Number(next()); break;
      case '--max-wait-seconds': args.maxWaitSeconds = Number(next()); break;
      case '--hold-seconds': args.holdSeconds = Number(next()); break;
      case '--timeout-ms': args.timeoutMs = Number(next()); break;
      case '--seed': args.seed = Number(next()); break;
      case '--hide-turtle': args.hideTurtle = true; break;
      case '--ffmpeg': args.ffmpeg = next(); break;
      case '--json': args.json = true; break;
      default:
        throw new Error(`Unknown argument: ${k}`);
    }
  }

  if (!args.input) throw new Error('--input is required');
  if (!args.output) throw new Error('--output is required');
  return args;
}

const JSLOGO_SOURCES = {
  floodfill: fs.readFileSync(path.join(JSLOGO_DIR, 'floodfill.js'), 'utf8'),
  turtle: fs.readFileSync(path.join(JSLOGO_DIR, 'turtle.js'), 'utf8'),
  logo: fs.readFileSync(path.join(JSLOGO_DIR, 'logo.js'), 'utf8'),
};

function createLogoSession(opts, seed) {
  const drawingCanvas = createCanvas(opts.width, opts.height);
  const drawingCtx = drawingCanvas.getContext('2d');
  const turtleCanvas = createCanvas(opts.width, opts.height);
  const turtleCtx = turtleCanvas.getContext('2d');
  const bgProbeCanvas = createCanvas(1, 1);
  const bgProbeCtx = bgProbeCanvas.getContext('2d');

  // Attach floodFill to @napi-rs/canvas context prototype inside an isolated VM context
  const ctxProto = Object.getPrototypeOf(drawingCtx);
  let pendingTick = null;

  const sandbox = {
    CanvasRenderingContext2D: { prototype: ctxProto },
    requestAnimationFrame: (cb) => {
      pendingTick = cb;
      return 1;
    },
    cancelAnimationFrame: () => {},
    console: { log: () => {}, warn: () => {}, error: () => {} },
    Date,
    Math,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Map,
    Set,
    RegExp,
    JSON,
    Error,
    Promise,
    setTimeout,
    clearTimeout,
    isFinite,
    isNaN,
    parseFloat,
    parseInt,
  };
  sandbox.self = sandbox;
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);

  vm.runInContext(JSLOGO_SOURCES.floodfill, sandbox, { filename: 'floodfill.js' });
  vm.runInContext(JSLOGO_SOURCES.turtle, sandbox, { filename: 'turtle.js' });
  vm.runInContext(JSLOGO_SOURCES.logo, sandbox, { filename: 'logo.js' });

  const turtle = new sandbox.CanvasTurtle(
    drawingCtx,
    turtleCtx,
    opts.width,
    opts.height,
    null
  );
  turtle.bgcolor = opts.bg;
  turtle.color = opts.fg;
  turtleCtx.strokeStyle = opts.turtleColor;

  const textOutput = [];
  const stream = {
    read: async () => '',
    write: async (...parts) => {
      if (textOutput.length < 200) {
        textOutput.push(parts.map(String).join(''));
      }
    },
    clear: async () => { textOutput.length = 0; },
    readback: async () => textOutput.join(''),
    textsize: 14,
    font: 'monospace',
    color: opts.fg,
  };

  const logo = new sandbox.LogoInterpreter(turtle, stream);
  logo.prng.seed(seed);
  logo.colorAlias = (c) => String(c).replace(/^"+|"+$/g, '');

  // Register harmless no-ops for UCBLogo screen-mode commands
  const noop = () => {};
  noop.minimum = 0;
  noop.default = 0;
  noop.maximum = 0;
  noop.primitive = true;
  for (const cmd of ['fullscreen', 'fs', 'splitscreen', 'ss', 'textscreen', 'ts', 'refresh', 'norefresh']) {
    logo.routines.set(cmd, noop);
  }

  let cachedBgStr = null;
  let cachedBgRgb = [22, 24, 34];

  return {
    logo,
    turtle,
    drawingCanvas,
    turtleCanvas,
    textOutput,
    getBgRgb(fallback) {
      const colorStr = turtle.bgcolor || fallback;
      if (colorStr !== cachedBgStr) {
        bgProbeCtx.clearRect(0, 0, 1, 1);
        bgProbeCtx.fillStyle = colorStr;
        bgProbeCtx.fillRect(0, 0, 1, 1);
        const px = bgProbeCanvas.data();
        cachedBgRgb = [px[0], px[1], px[2]];
        cachedBgStr = colorStr;
      }
      return cachedBgRgb;
    },
    flushTurtleOverlay() {
      if (pendingTick) {
        const fn = pendingTick;
        pendingTick = null;
        fn();
      }
    },
  };
}

function compositeFrame(session, opts, { showTurtle = true, outBuf = null } = {}) {
  const { drawingCanvas, turtleCanvas, turtle } = session;
  const drawBuf = drawingCanvas.data();
  const len = drawBuf.length;
  const out = outBuf || Buffer.allocUnsafe(len);
  drawBuf.copy(out);

  const [br, bg, bb] = session.getBgRgb(opts.bg);
  for (let i = 0; i < len; i += 4) {
    const a = out[i + 3];
    if (a < 255) {
      if (a === 0) {
        out[i] = br;
        out[i + 1] = bg;
        out[i + 2] = bb;
      } else {
        const inv = 255 - a;
        out[i] = (out[i] * a + br * inv + 127) >> 8;
        out[i + 1] = (out[i + 1] * a + bg * inv + 127) >> 8;
        out[i + 2] = (out[i + 2] * a + bb * inv + 127) >> 8;
      }
      out[i + 3] = 255;
    }
  }

  if (showTurtle && turtle.visible) {
    session.flushTurtleOverlay();
    const tBuf = turtleCanvas.data();
    for (let i = 0; i < len; i += 4) {
      const ta = tBuf[i + 3];
      if (ta === 255) {
        out[i] = tBuf[i];
        out[i + 1] = tBuf[i + 1];
        out[i + 2] = tBuf[i + 2];
      } else if (ta > 0) {
        const inv = 255 - ta;
        out[i] = (tBuf[i] * ta + out[i] * inv + 127) >> 8;
        out[i + 1] = (tBuf[i + 1] * ta + out[i + 1] * inv + 127) >> 8;
        out[i + 2] = (tBuf[i + 2] * ta + out[i + 2] * inv + 127) >> 8;
      }
    }
  }

  return out;
}

function instrumentSession(session, opts, { onTurtleOp, onWait, flushBackpressure } = {}) {
  const { logo, turtle } = session;
  let turtleOps = 0;
  let execCalls = 0;
  let timedOut = false;

  const deadline = Date.now() + opts.timeoutMs;
  const checkLimits = () => {
    if (timedOut || Date.now() > deadline) {
      timedOut = true;
      throw new Error(`Program timed out after ${Math.round(opts.timeoutMs / 1000)}s`);
    }
    if (turtleOps > opts.maxOps) {
      throw new Error(`Program exceeded ${opts.maxOps} turtle operations (possible infinite loop)`);
    }
    if (execCalls > opts.maxExecCalls) {
      throw new Error(`Program exceeded ${opts.maxExecCalls} execution steps (possible infinite loop)`);
    }
  };

  const origExecute = logo.execute;
  logo.execute = async (statements, options) => {
    execCalls++;
    checkLimits();
    if (flushBackpressure) {
      await flushBackpressure();
    }
    return origExecute(statements, options);
  };

  const bumpOp = (kind) => {
    turtleOps++;
    checkLimits();
    if (onTurtleOp) {
      onTurtleOp(turtleOps, kind);
    }
  };

  for (const method of ['move', 'turn', 'home', 'clear', 'clearscreen', 'drawtext', 'fillpath', 'fill', 'arc']) {
    const orig = turtle[method].bind(turtle);
    turtle[method] = (...a) => {
      const res = orig(...a);
      bumpOp(method);
      return res;
    };
  }

  const proto = Object.getPrototypeOf(turtle);
  for (const prop of ['position', 'heading', 'bgcolor']) {
    const desc = Object.getOwnPropertyDescriptor(proto, prop);
    if (desc && desc.get && desc.set) {
      Object.defineProperty(turtle, prop, {
        configurable: true,
        enumerable: desc.enumerable,
        get() { return desc.get.call(this); },
        set(val) {
          desc.set.call(this, val);
          bumpOp(prop);
        },
      });
    }
  }

  // Wait: track frame pauses instead of sleeping wall-clock time
  const maxWaitFramesTotal = Math.max(0, Math.round(opts.maxWaitSeconds * opts.fps));
  let usedWaitFrames = 0;
  const waitPrim = async (time) => {
    const n = Number(time);
    if (!Number.isFinite(n) || n < 0) {
      throw new Error('WAIT: Expected non-negative number');
    }
    const rawFrames = Math.round((n / 60) * opts.fps);
    const remaining = Math.max(0, maxWaitFramesTotal - usedWaitFrames);
    const frames = Math.min(rawFrames, remaining, Math.round(1.5 * opts.fps));
    usedWaitFrames += frames;
    if (frames > 0 && onWait) {
      await onWait(frames);
    }
  };
  waitPrim.minimum = 1;
  waitPrim.default = 1;
  waitPrim.maximum = 1;
  waitPrim.primitive = true;
  logo.routines.set('wait', waitPrim);

  return {
    getTurtleOps: () => turtleOps,
    getWaitFrames: () => usedWaitFrames,
  };
}

function writeFrame(stream, buf) {
  if (stream.write(buf)) {
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const onDrain = () => {
      stream.off('error', onError);
      resolve();
    };
    const onError = (err) => {
      stream.off('drain', onDrain);
      reject(err);
    };
    stream.once('drain', onDrain);
    stream.once('error', onError);
  });
}

function computePixelMetrics(buf, bgRgb, width, height) {
  const [br, bg, bb] = bgRgb;
  const totalPixels = width * height;
  let nonBgPixels = 0;
  let edgeNonBgPixels = 0;
  let minX = width;
  let maxX = -1;
  let minY = height;
  let maxY = -1;
  const colorBuckets = new Set();

  for (let y = 0; y < height; y++) {
    const isEdgeY = y < 2 || y >= height - 2;
    for (let x = 0; x < width; x++) {
      const idx = (y * width + x) * 4;
      const r = buf[idx];
      const g = buf[idx + 1];
      const b = buf[idx + 2];
      const diff = Math.abs(r - br) + Math.abs(g - bg) + Math.abs(b - bb);
      if (diff > 18) {
        nonBgPixels++;
        if (isEdgeY || x < 2 || x >= width - 2) {
          edgeNonBgPixels++;
        }
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
        colorBuckets.add(((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4));
      }
    }
  }

  const bboxWidthRatio = maxX >= minX ? (maxX - minX + 1) / width : 0;
  const bboxHeightRatio = maxY >= minY ? (maxY - minY + 1) / height : 0;
  const bgLuminance = (0.2126 * br + 0.7152 * bg + 0.0722 * bb) / 255;
  return {
    non_bg_pixels: nonBgPixels,
    non_bg_ratio: Number((nonBgPixels / Math.max(1, totalPixels)).toFixed(4)),
    bbox_width_ratio: Number(bboxWidthRatio.toFixed(4)),
    bbox_height_ratio: Number(bboxHeightRatio.toFixed(4)),
    edge_touch_ratio: Number((edgeNonBgPixels / Math.max(1, nonBgPixels)).toFixed(4)),
    unique_colors: colorBuckets.size,
    bg_luminance: Number(bgLuminance.toFixed(4)),
  };
}

async function runDryPass(program, opts, seed) {
  const drySession = createLogoSession(opts, seed);
  const dryStats = instrumentSession(drySession, opts, {});
  await drySession.logo.run(program);

  const totalOps = dryStats.getTurtleOps();
  const initialBuf = compositeFrame(createLogoSession(opts, seed), opts, { showTurtle: false });
  const finalDrawingBuf = compositeFrame(drySession, opts, { showTurtle: false });
  const metrics = computePixelMetrics(finalDrawingBuf, drySession.getBgRgb(opts.bg), opts.width, opts.height);
  const isBlank = initialBuf.equals(finalDrawingBuf) || metrics.non_bg_pixels === 0;
  return { totalOps, isBlank, metrics };
}

async function renderPng(program, opts, seed) {
  const session = createLogoSession(opts, seed);
  const stats = instrumentSession(session, opts, {});
  await session.logo.run(program);

  const totalOps = stats.getTurtleOps();
  const initialBuf = compositeFrame(createLogoSession(opts, seed), opts, { showTurtle: false });
  const finalDrawingBuf = compositeFrame(session, opts, { showTurtle: false });
  const metrics = computePixelMetrics(finalDrawingBuf, session.getBgRgb(opts.bg), opts.width, opts.height);
  const isBlank = initialBuf.equals(finalDrawingBuf) || metrics.non_bg_pixels === 0;
  const frameBuf = compositeFrame(session, opts, { showTurtle: !opts.hideTurtle });

  const ffmpegArgs = [
    '-y',
    '-hide_banner',
    '-loglevel', 'error',
    '-f', 'rawvideo',
    '-pixel_format', 'rgba',
    '-video_size', `${opts.width}x${opts.height}`,
    '-i', 'pipe:0',
    '-frames:v', '1',
    opts.output,
  ];
  const ffmpeg = spawn(opts.ffmpeg, ffmpegArgs, {
    stdio: ['pipe', 'ignore', 'pipe'],
  });
  let ffmpegStderr = '';
  ffmpeg.stderr.on('data', (chunk) => {
    ffmpegStderr += chunk.toString();
  });
  const ffmpegExit = new Promise((resolve, reject) => {
    ffmpeg.on('error', reject);
    ffmpeg.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`ffmpeg exited with code ${code}: ${ffmpegStderr.trim()}`));
    });
  });

  await writeFrame(ffmpeg.stdin, frameBuf);
  ffmpeg.stdin.end();
  await ffmpegExit;

  return {
    ok: true,
    output: opts.output,
    width: opts.width,
    height: opts.height,
    fps: opts.fps,
    turtle_ops: totalOps,
    stride: 1,
    frames: 1,
    duration_seconds: 0,
    blank: isBlank,
    seed,
    metrics,
    text_output: session.textOutput.join(''),
  };
}

async function runProgram(program, opts) {
  const seed = Number.isInteger(opts.seed) && opts.seed > 0
    ? opts.seed
    : (Math.floor(Math.random() * 0x7fffffff) || 1);
  if (opts.output.toLowerCase().endsWith('.png')) {
    return renderPng(program, opts, seed);
  }

  // --- Pass 1: dry-run for validation + op count ---
  const { totalOps, isBlank, metrics } = await runDryPass(program, opts, seed);
  const stride = Math.max(1, Math.ceil(totalOps / Math.max(1, opts.maxDrawFrames)));

  // --- Pass 2: render & pipe raw RGBA frames directly to ffmpeg ---
  const ffmpegArgs = [
    '-y',
    '-hide_banner',
    '-loglevel', 'error',
    '-f', 'rawvideo',
    '-pixel_format', 'rgba',
    '-video_size', `${opts.width}x${opts.height}`,
    '-framerate', String(opts.fps),
    '-i', 'pipe:0',
    '-threads', '2',
    '-c:v', 'libx264',
    '-preset', 'veryfast',
    '-crf', '22',
    '-pix_fmt', 'yuv420p',
    '-movflags', '+faststart',
    opts.output,
  ];

  const ffmpeg = spawn(opts.ffmpeg, ffmpegArgs, {
    stdio: ['pipe', 'ignore', 'pipe'],
  });
  let ffmpegStderr = '';
  ffmpeg.stderr.on('data', (chunk) => {
    ffmpegStderr += chunk.toString();
  });

  const ffmpegExit = new Promise((resolve, reject) => {
    ffmpeg.on('error', reject);
    ffmpeg.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`ffmpeg exited with code ${code}: ${ffmpegStderr.trim()}`));
    });
  });

  let framesWritten = 0;
  let lastOpCaptured = 0;

  const renderSession = createLogoSession(opts, seed);

  // Emit opening frame
  await writeFrame(ffmpeg.stdin, compositeFrame(renderSession, opts));
  framesWritten++;

  // Chain async writes cleanly while jslogo runs synchronously/async
  let writeChain = Promise.resolve();
  let queuedWrites = 0;
  const enqueueFrames = (buf, count = 1) => {
    queuedWrites++;
    writeChain = writeChain.then(async () => {
      try {
        for (let i = 0; i < count; i++) {
          await writeFrame(ffmpeg.stdin, buf);
          framesWritten++;
        }
      } finally {
        queuedWrites--;
      }
    });
    return writeChain;
  };

  instrumentSession(renderSession, opts, {
    flushBackpressure: async () => {
      if (queuedWrites >= 1) {
        await writeChain;
      }
    },
    onTurtleOp: (opNum) => {
      if (opNum % stride === 0) {
        lastOpCaptured = opNum;
        const buf = compositeFrame(renderSession, opts);
        enqueueFrames(buf, 1);
      }
    },
    onWait: (waitFrames) => {
      const buf = compositeFrame(renderSession, opts);
      return enqueueFrames(buf, waitFrames);
    },
  });

  try {
    await renderSession.logo.run(program);
    await writeChain;

    // Ensure final drawn state is captured if last ops fell between strides
    if (lastOpCaptured < totalOps || framesWritten <= 1) {
      await writeFrame(ffmpeg.stdin, compositeFrame(renderSession, opts));
      framesWritten++;
    }

    // Hold final frame for holdSeconds (turtle hidden or subtle? keep turtle visible if program left it visible)
    const holdFrames = Math.max(1, Math.round(opts.holdSeconds * opts.fps));
    const endBuf = compositeFrame(renderSession, opts);
    for (let i = 0; i < holdFrames; i++) {
      await writeFrame(ffmpeg.stdin, endBuf);
      framesWritten++;
    }

    ffmpeg.stdin.end();
    await ffmpegExit;
  } catch (err) {
    try { ffmpeg.stdin.destroy(); } catch {}
    try { ffmpeg.kill('SIGKILL'); } catch {}
    throw err;
  }

  return {
    ok: true,
    output: opts.output,
    width: opts.width,
    height: opts.height,
    fps: opts.fps,
    turtle_ops: totalOps,
    stride,
    frames: framesWritten,
    duration_seconds: Number((framesWritten / opts.fps).toFixed(2)),
    blank: isBlank,
    seed,
    metrics,
    text_output: renderSession.textOutput.join(''),
  };
}

async function main() {
  const opts = parseArgs(process.argv);
  const program = fs.readFileSync(opts.input, 'utf8');
  const result = await runProgram(program, opts);
  if (opts.json) {
    process.stdout.write(JSON.stringify(result) + '\n');
  } else {
    process.stdout.write(
      `Rendered ${result.output} (${result.frames} frames, ${result.duration_seconds}s, ${result.turtle_ops} ops, blank=${result.blank})\n`
    );
  }
}

main().catch((err) => {
  const message = err?.message || String(err);
  process.stderr.write(message + '\n');
  process.exit(1);
});
