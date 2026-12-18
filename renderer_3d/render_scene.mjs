#!/usr/bin/env node
/**
 * QuantumFacts Studio V15 — Zero-Disk-Bloat Direct-to-FFmpeg 30fps Procedural 3D Renderer!
 *
 * Modes:
 *   1) Preview + Motion Audit:
 *      node render_scene.mjs --script <anim.mjs> --meta <scenes.json> --preview-sheet <sheet.jpg> --report <report.json> --width 1920 --height 1080
 *   2) Full 30fps Scene Video Render:
 *      node render_scene.mjs --script <anim.mjs> --meta <scenes.json> --scene <1..N> --duration <sec> --width 1920 --height 1080 --fps 30 --out <clip.mp4>
 */
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { spawn } from 'node:child_process';
import { createCanvas } from '@napi-rs/canvas';
import { Studio3D } from './primitives.mjs';

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i];
    if (k.startsWith('--')) {
      const key = k.slice(2);
      const val = argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[++i] : 'true';
      args[key] = val;
    }
  }
  return args;
}

function computeBufferMeanDiff(bufA, bufB) {
  // Sample every 16th pixel (R,G,B) for instant <1ms motion check!
  let sum = 0;
  let cnt = 0;
  for (let i = 0; i < bufA.length; i += 64) {
    sum += Math.abs(bufA[i] - bufB[i]) + Math.abs(bufA[i + 1] - bufB[i + 1]) + Math.abs(bufA[i + 2] - bufB[i + 2]);
    cnt += 3;
  }
  return cnt > 0 ? sum / cnt : 0;
}

function drawSafeFrame(renderFn, ctx, W, H, sceneIdx, t, dur, sceneMeta) {
  ctx.save();
  ctx.clearRect(0, 0, W, H);
  // Safe base backdrop in case scene code forgets fill
  ctx.fillStyle = '#0f172a';
  ctx.fillRect(0, 0, W, H);
  const progress = Math.max(0, Math.min(1, t / Math.max(0.1, dur)));
  renderFn(ctx, W, H, sceneIdx, t, progress, Studio3D, sceneMeta);
  ctx.restore();
  // Always draw crisp YouTube-safe Animated Build Checklist HUD cleanly on top!
  if (sceneMeta && (sceneMeta.build_checklist?.length || sceneMeta.spec_label || sceneMeta.callout_badge)) {
    Studio3D.drawBuildHUD(ctx, W, H, sceneMeta, t);
  }
}

async function main() {
  const args = parseArgs(process.argv);
  const scriptPath = path.resolve(args.script || '');
  const metaPath = path.resolve(args.meta || '');
  const W = parseInt(args.width || '1920', 10);
  const H = parseInt(args.height || '1080', 10);
  const fps = parseInt(args.fps || '30', 10);

  const meta = JSON.parse(fs.readFileSync(metaPath, 'utf-8'));
  const scenes = Array.isArray(meta.scenes) ? meta.scenes : [];
  const mod = await import(`${pathToFileURL(scriptPath).href}?v=${Date.now()}`);
  const renderFn = mod.renderScene || mod.default;
  if (typeof renderFn !== 'function') {
    throw new Error('Animation module must export `renderScene(ctx, W, H, sceneNumber, t, progress, S, meta)`!');
  }

  // Mode 1: Fast multi-scene preview sheet + motion verification report (<1.5s!)
  if (args['preview-sheet']) {
    const outSheet = path.resolve(args['preview-sheet']);
    const outReport = args.report ? path.resolve(args.report) : null;
    const canvas = createCanvas(W, H);
    const ctx = canvas.getContext('2d');

    const cols = Math.min(3, Math.max(1, scenes.length));
    const rows = Math.ceil(scenes.length / cols);
    const cellW = W > H ? 560 : 320;
    const cellH = Math.round(cellW * (H / W));
    const sheet = createCanvas(cols * cellW, rows * cellH);
    const sctx = sheet.getContext('2d');
    sctx.fillStyle = '#090e1a';
    sctx.fillRect(0, 0, sheet.width, sheet.height);

    const report = { ok: true, scenes: [], errors: [] };
    for (let i = 0; i < scenes.length; i++) {
      const sc = scenes[i];
      const sNum = sc.scene_number || i + 1;
      try {
        drawSafeFrame(renderFn, ctx, W, H, sNum, 0.35, 4.0, sc);
        const b1 = Buffer.from(ctx.getImageData(0, 0, W, H).data);

        drawSafeFrame(renderFn, ctx, W, H, sNum, 2.65, 4.0, sc);
        const b2 = Buffer.from(ctx.getImageData(0, 0, W, H).data);

        const diff = computeBufferMeanDiff(b1, b2);
        const col = i % cols;
        const row = Math.floor(i / cols);
        sctx.drawImage(canvas, col * cellW, row * cellH, cellW, cellH);
        // Clean scene badge on contact sheet for Vision QA
        sctx.fillStyle = 'rgba(0,0,0,0.72)';
        sctx.fillRect(col * cellW + 8, row * cellH + cellH - 32, 110, 26);
        sctx.fillStyle = '#facc15';
        sctx.font = 'bold 16px sans-serif';
        sctx.fillText(`SCENE ${sNum}`, col * cellW + 16, row * cellH + cellH - 13);

        report.scenes.push({ scene_number: sNum, motion_diff: Number(diff.toFixed(2)), ok: true });
      } catch (err) {
        report.ok = false;
        report.errors.push(`Scene ${sNum}: ${err.message || String(err)}`);
        report.scenes.push({ scene_number: sNum, motion_diff: 0, ok: false, error: String(err) });
      }
    }

    fs.mkdirSync(path.dirname(outSheet), { recursive: true });
    fs.writeFileSync(outSheet, sheet.toBuffer('image/jpeg', 88));
    if (outReport) {
      fs.mkdirSync(path.dirname(outReport), { recursive: true });
      fs.writeFileSync(outReport, JSON.stringify(report, null, 2));
    }
    if (!report.ok) {
      console.error('PREVIEW_FAILED:', report.errors.join(' | '));
      process.exit(1);
    }
    console.log('PREVIEW_OK', JSON.stringify(report.scenes));
    return;
  }

  // Mode 1B: Optional 4-frame temporal motion strip for visual QA of smooth animation!
  if (args['motion-strip']) {
    const outStrip = path.resolve(args['motion-strip']);
    const sceneNum = parseInt(args.scene || '1', 10);
    const scMeta = scenes.find((s) => (s.scene_number || 0) === sceneNum) || scenes[sceneNum - 1] || {};
    const canvas = createCanvas(W, H);
    const ctx = canvas.getContext('2d');
    const times = [0.25, 1.35, 2.45, 3.55];
    const cellW = W > H ? 480 : 270;
    const cellH = Math.round(cellW * (H / W));
    const strip = createCanvas(cellW * times.length, cellH);
    const sctx = strip.getContext('2d');
    for (let k = 0; k < times.length; k++) {
      drawSafeFrame(renderFn, ctx, W, H, sceneNum, times[k], 4.0, scMeta);
      sctx.drawImage(canvas, k * cellW, 0, cellW, cellH);
      sctx.fillStyle = 'rgba(0,0,0,0.75)';
      sctx.fillRect(k * cellW + 8, cellH - 30, 128, 24);
      sctx.fillStyle = '#38bdf8';
      sctx.font = `bold 15px ${Studio3D.UI_FONT}`;
      sctx.fillText(`S${sceneNum} t=${times[k].toFixed(2)}s`, k * cellW + 14, cellH - 13);
    }
    fs.mkdirSync(path.dirname(outStrip), { recursive: true });
    fs.writeFileSync(outStrip, strip.toBuffer('image/jpeg', 90));
    console.log(`STRIP_OK scene=${sceneNum} -> ${outStrip}`);
    return;
  }

  // Mode 2: Render ONE full 30fps scene clip piped directly into FFmpeg!
  const sceneNum = parseInt(args.scene || '1', 10);
  const duration = Math.max(0.8, parseFloat(args.duration || '4.0'));
  const outMp4 = path.resolve(args.out || 'out.mp4');
  const scMeta = scenes.find((s) => (s.scene_number || 0) === sceneNum) || scenes[sceneNum - 1] || {};
  const totalFrames = Math.max(fps, Math.round(duration * fps));

  fs.mkdirSync(path.dirname(outMp4), { recursive: true });
  const ff = spawn(
    'ffmpeg',
    [
      '-y', '-loglevel', 'error',
      '-f', 'rawvideo', '-vcodec', 'rawvideo', '-pix_fmt', 'rgba',
      '-s', `${W}x${H}`, '-r', String(fps), '-i', '-',
      '-c:v', 'libx264', '-profile:v', 'high', '-level', '4.2',
      '-preset', 'veryfast', '-crf', '17', '-threads', '2',
      '-pix_fmt', 'yuv420p', '-an',
      outMp4,
    ],
    { stdio: ['pipe', 'ignore', 'pipe'] },
  );

  let errTxt = '';
  ff.stderr.on('data', (d) => { errTxt += d.toString(); });

  const canvas = createCanvas(W, H);
  const ctx = canvas.getContext('2d');
  const tStart = Date.now();

  for (let f = 0; f < totalFrames; f++) {
    const t = f / fps;
    drawSafeFrame(renderFn, ctx, W, H, sceneNum, t, duration, scMeta);
    const rawRgba = canvas.data();
    if (!ff.stdin.write(rawRgba)) {
      await new Promise((resolve) => ff.stdin.once('drain', resolve));
    }
  }
  ff.stdin.end();

  const rc = await new Promise((resolve) => ff.on('close', resolve));
  if (rc !== 0) {
    throw new Error(`FFmpeg pipe failed (rc=${rc}): ${errTxt.slice(-400)}`);
  }
  console.log(`RENDER_OK scene=${sceneNum} ${W}x${H} ${totalFrames}f (${duration.toFixed(2)}s) in ${((Date.now() - tStart) / 1000).toFixed(2)}s -> ${outMp4}`);
}

main().catch((err) => {
  console.error(err?.stack || String(err));
  process.exit(1);
});
