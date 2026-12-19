/**
 * QuantumFacts Studio V15 — Broadcast-Grade Procedural 2.5D/3D Engineering & Science Animation Library
 * Powered by Rust Skia (@napi-rs/canvas) — 100% deterministic, 30fps smooth motion, zero AI hallucinations!
 */

export const UI_FONT = "'Segoe UI', 'Noto Sans', 'DejaVu Sans', Arial, sans-serif";

export const clamp = (v, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, v));
export const lerp = (a, b, t) => a + (b - a) * clamp(t, 0, 1);
export const easeOutCubic = (t) => 1 - Math.pow(1 - clamp(t), 3);
export const easeInOutCubic = (t) => {
  const x = clamp(t);
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
};
export const easeOutBack = (t) => {
  const x = clamp(t);
  const c1 = 1.70158;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
};

export function hexToRgb(hex) {
  const h = String(hex || '#38bdf8').replace('#', '').trim();
  if (h.length === 3) {
    return [parseInt(h[0] + h[0], 16), parseInt(h[1] + h[1], 16), parseInt(h[2] + h[2], 16)];
  }
  if (h.length === 6) {
    return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
  }
  return [56, 189, 248];
}

export function shadeColor(hex, factor = 1.0, alpha = 1.0) {
  const [r, g, b] = hexToRgb(hex);
  const clamp255 = (v) => Math.max(0, Math.min(255, Math.round(v)));
  const nr = factor >= 1 ? clamp255(r + (255 - r) * (factor - 1)) : clamp255(r * factor);
  const ng = factor >= 1 ? clamp255(g + (255 - g) * (factor - 1)) : clamp255(g * factor);
  const nb = factor >= 1 ? clamp255(b + (255 - b) * (factor - 1)) : clamp255(b * factor);
  return `rgba(${nr},${ng},${nb},${alpha})`;
}

export function roundRectPath(ctx, x, y, w, h, r = 12) {
  const rad = Math.min(r, Math.abs(w) / 2, Math.abs(h) / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

// ============================================================================
// 1. CLEAN ENVIRONMENT BACKDROPS (MATCHED PER GENRE — ZERO RANDOM MUD SLABS!)
// ============================================================================

export function drawEnvironment(ctx, W, H, t, kind = 'clean_studio', opts = {}) {
  const isVert = H > W;
  ctx.save();

  if (kind === 'earth_cutaway') {
    // Signature South Indian Daylight Yard + Deep Geological Soil-to-Granite Cutaway!
    const groundY = opts.groundY ?? H * (isVert ? 0.34 : 0.32);

    // Bright daylight sky
    const sky = ctx.createLinearGradient(0, 0, 0, groundY);
    sky.addColorStop(0, '#38bdf8');
    sky.addColorStop(0.55, '#bae6fd');
    sky.addColorStop(1, '#fef3c7');
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, W, groundY);

    // Warm sun glow
    const sunX = W * 0.84;
    const sunY = groundY * 0.35;
    const sunG = ctx.createRadialGradient(sunX, sunY, 8, sunX, sunY, W * 0.16);
    sunG.addColorStop(0, 'rgba(255,251,214,0.95)');
    sunG.addColorStop(0.4, 'rgba(254,240,138,0.35)');
    sunG.addColorStop(1, 'rgba(254,240,138,0)');
    ctx.fillStyle = sunG;
    ctx.fillRect(0, 0, W, groundY);

    // Gently drifting fluffy clouds
    for (let i = 0; i < 3; i++) {
      const cx = ((W * (0.18 + i * 0.32) + t * (10 + i * 4)) % (W + 240)) - 120;
      const cy = groundY * (0.28 + (i % 2) * 0.18);
      const sc = isVert ? 0.85 : 1.05;
      ctx.fillStyle = 'rgba(255,255,255,0.82)';
      ctx.beginPath();
      ctx.arc(cx, cy, 32 * sc, 0, Math.PI * 2);
      ctx.arc(cx + 30 * sc, cy - 8 * sc, 38 * sc, 0, Math.PI * 2);
      ctx.arc(cx + 64 * sc, cy, 28 * sc, 0, Math.PI * 2);
      ctx.fill();
    }

    // Terracotta brick compound wall on left/right horizon
    const wallH = Math.max(36, groundY * 0.18);
    ctx.fillStyle = '#b45309';
    ctx.fillRect(0, groundY - wallH, W, wallH);
    ctx.fillStyle = '#d97706';
    for (let by = groundY - wallH + 6; by < groundY - 4; by += 14) {
      const rowOff = Math.floor(by / 14) % 2 === 0 ? 0 : 18;
      for (let bx = rowOff; bx < W; bx += 36) {
        ctx.fillRect(bx, by, 30, 9);
      }
    }
    // White wall coping & pillars
    ctx.fillStyle = '#f8fafc';
    ctx.fillRect(0, groundY - wallH - 5, W, 6);
    for (const px of [W * 0.08, W * 0.90]) {
      ctx.fillStyle = '#e2e8f0';
      ctx.fillRect(px - 10, groundY - wallH - 18, 20, wallH + 18);
      ctx.fillStyle = '#cbd5e1';
      ctx.fillRect(px - 14, groundY - wallH - 22, 28, 7);
    }

    // Lush green grass strip at surface
    const grass = ctx.createLinearGradient(0, groundY - 8, 0, groundY + 14);
    grass.addColorStop(0, '#4ade80');
    grass.addColorStop(1, '#15803d');
    ctx.fillStyle = grass;
    ctx.fillRect(0, groundY - 6, W, 18);

    // Subsurface geological strata layers
    const subH = H - groundY;
    const yClay = groundY + subH * 0.28;
    const yRock = groundY + subH * 0.54;

    // Layer 1: Sandy tan topsoil
    const l1 = ctx.createLinearGradient(0, groundY, 0, yClay);
    l1.addColorStop(0, '#d6a468');
    l1.addColorStop(1, '#b67d46');
    ctx.fillStyle = l1;
    ctx.fillRect(0, groundY + 10, W, yClay - groundY);

    // Layer 2: Reddish brown clay
    const l2 = ctx.createLinearGradient(0, yClay, 0, yRock);
    l2.addColorStop(0, '#92400e');
    l2.addColorStop(1, '#6b2e13');
    ctx.fillStyle = l2;
    ctx.fillRect(0, yClay, W, yRock - yClay);

    // Layer 3: Hard speckled grey granite bedrock
    const l3 = ctx.createLinearGradient(0, yRock, 0, H);
    l3.addColorStop(0, '#475569');
    l3.addColorStop(0.5, '#334155');
    l3.addColorStop(1, '#1e293b');
    ctx.fillStyle = l3;
    ctx.fillRect(0, yRock, W, H - yRock);

    // Deterministic geological speckles & pebbles (zero flicker!)
    for (let i = 0; i < 95; i++) {
      const rx = ((i * 197 + 41) % 997) / 997 * W;
      const ry = groundY + 16 + (((i * 313 + 79) % 991) / 991) * (subH - 24);
      const r = 2 + (i % 4);
      ctx.fillStyle = ry > yRock ? (i % 2 === 0 ? 'rgba(203,213,225,0.22)' : 'rgba(15,23,42,0.35)') : 'rgba(69,26,3,0.24)';
      ctx.beginPath();
      ctx.arc(rx, ry, r, 0, Math.PI * 2);
      ctx.fill();
    }

    // Signature crisp zig-zag bedrock boundary line
    ctx.strokeStyle = '#e2e8f0';
    ctx.lineWidth = 3;
    ctx.beginPath();
    const zigW = 28;
    ctx.moveTo(0, yRock);
    for (let zx = 0; zx <= W + zigW; zx += zigW) {
      ctx.lineTo(zx + zigW / 2, yRock + ((Math.floor(zx / zigW) % 2 === 0) ? -7 : 7));
    }
    ctx.stroke();

    // Left vertical depth ruler ticks
    const rulerX = W * 0.042;
    ctx.strokeStyle = 'rgba(255,255,255,0.65)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(rulerX, groundY + 10);
    ctx.lineTo(rulerX, H - 40);
    ctx.stroke();
    ctx.font = `700 ${Math.round(H * (isVert ? 0.012 : 0.015))}px ${UI_FONT}`;
    ctx.fillStyle = 'rgba(255,255,255,0.85)';
    const maxDepth = opts.maxDepthFt || 1000;
    for (let k = 0; k <= 5; k++) {
      const ty = groundY + 10 + (k / 5) * (subH - 90);
      ctx.beginPath();
      ctx.moveTo(rulerX, ty);
      ctx.lineTo(rulerX + 14, ty);
      ctx.stroke();
      ctx.fillText(`${Math.round((k / 5) * maxDepth)} ft`, rulerX + 18, ty + 5);
    }
  } else if (kind === 'modern_room') {
    // Clean sunlit modern interior studio for Home Appliances (Fridge, AC, Cooker, RO, Induction, Phone)
    const wall = ctx.createLinearGradient(0, 0, 0, H * 0.78);
    wall.addColorStop(0, '#0f172a');
    wall.addColorStop(0.55, '#1e293b');
    wall.addColorStop(1, '#334155');
    ctx.fillStyle = wall;
    ctx.fillRect(0, 0, W, H);

    // Subtle engineering grid backdrop
    ctx.strokeStyle = 'rgba(148,163,184,0.08)';
    ctx.lineWidth = 1;
    const step = Math.round(Math.min(W, H) * 0.045);
    for (let x = 0; x < W; x += step) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
    }
    for (let y = 0; y < H; y += step) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
    }

    // Soft studio radial spotlight behind hero
    const spot = ctx.createRadialGradient(W * 0.5, H * 0.52, 20, W * 0.5, H * 0.52, Math.max(W, H) * 0.48);
    spot.addColorStop(0, 'rgba(56,189,248,0.16)');
    spot.addColorStop(0.6, 'rgba(56,189,248,0.04)');
    spot.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = spot;
    ctx.fillRect(0, 0, W, H);

    // Clean sleek floor pedestal plane
    const floorY = H * (isVert ? 0.78 : 0.80);
    const floorG = ctx.createLinearGradient(0, floorY, 0, H);
    floorG.addColorStop(0, '#1e293b');
    floorG.addColorStop(1, '#0b1120');
    ctx.fillStyle = floorG;
    ctx.fillRect(0, floorY, W, H - floorY);
    ctx.strokeStyle = 'rgba(56,189,248,0.35)';
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(0, floorY); ctx.lineTo(W, floorY); ctx.stroke();
  } else if (kind === 'clean_factory') {
    // Sleek Modern High-Tech Industrial Factory / Cleanroom (Currency Press, Microchip, Bio-CNG, Tyre, Steel)
    const bg = ctx.createLinearGradient(0, 0, 0, H);
    bg.addColorStop(0, '#0b1324');
    bg.addColorStop(0.65, '#16233b');
    bg.addColorStop(1, '#0f172a');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Overhead industrial light beams
    for (const bx of [W * 0.25, W * 0.5, W * 0.75]) {
      const beam = ctx.createRadialGradient(bx, 0, 10, bx, H * 0.35, H * 0.45);
      beam.addColorStop(0, 'rgba(226,232,240,0.12)');
      beam.addColorStop(1, 'rgba(226,232,240,0)');
      ctx.fillStyle = beam;
      ctx.fillRect(0, 0, W, H * 0.75);
    }

    // Subtle CAD blueprint grid
    ctx.strokeStyle = 'rgba(56,189,248,0.07)';
    ctx.lineWidth = 1;
    const step = 48;
    for (let x = 0; x < W; x += step) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = 0; y < H; y += step) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }

    // Factory epoxy floor with subtle hazard accent line
    const floorY = H * (isVert ? 0.77 : 0.78);
    ctx.fillStyle = '#1e293b';
    ctx.fillRect(0, floorY, W, H - floorY);
    ctx.fillStyle = '#f59e0b';
    ctx.fillRect(0, floorY, W, 4);
  } else if (kind === 'medical_studio') {
    // Clean Educational 3D Biology & Human Body Studio (Heart, Kidney, Lungs, Brain, Eye, Stomach)
    const bg = ctx.createRadialGradient(W * 0.5, H * 0.48, 30, W * 0.5, H * 0.48, Math.max(W, H) * 0.65);
    bg.addColorStop(0, '#162844');
    bg.addColorStop(0.55, '#0c182e');
    bg.addColorStop(1, '#060c18');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Floating microscopic ambient bokeh cells
    for (let i = 0; i < 18; i++) {
      const bx = ((i * 173 + t * (12 + (i % 5) * 4)) % (W + 100)) - 50;
      const by = ((i * 251 + Math.sin(t + i) * 18) % H);
      const r = 8 + (i % 5) * 6;
      ctx.fillStyle = i % 2 === 0 ? 'rgba(56,189,248,0.08)' : 'rgba(244,63,94,0.07)';
      ctx.beginPath();
      ctx.arc(bx, by, r, 0, Math.PI * 2);
      ctx.fill();
    }
  } else if (kind === 'ocean_cutaway') {
    // Ships, Submarines, Artificial Islands, Desalination, Undersea Internet Cables
    const waterY = opts.waterY ?? H * (isVert ? 0.38 : 0.38);
    const sky = ctx.createLinearGradient(0, 0, 0, waterY);
    sky.addColorStop(0, '#0284c7');
    sky.addColorStop(0.65, '#7dd3fc');
    sky.addColorStop(1, '#e0f2fe');
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, W, waterY);

    const sea = ctx.createLinearGradient(0, waterY, 0, H);
    sea.addColorStop(0, '#0369a1');
    sea.addColorStop(0.45, '#0c4a6e');
    sea.addColorStop(1, '#082f49');
    ctx.fillStyle = sea;
    ctx.fillRect(0, waterY, W, H - waterY);

    // Animated wave crest
    ctx.beginPath();
    ctx.moveTo(0, H);
    ctx.lineTo(0, waterY);
    for (let wx = 0; wx <= W; wx += 20) {
      const wy = waterY + Math.sin(wx * 0.02 + t * 3.2) * 8 + Math.cos(wx * 0.035 - t * 2.1) * 4;
      ctx.lineTo(wx, wy);
    }
    ctx.lineTo(W, H);
    ctx.closePath();
    ctx.fillStyle = sea;
    ctx.fill();
    ctx.strokeStyle = 'rgba(224,242,254,0.8)';
    ctx.lineWidth = 4;
    ctx.stroke();
  } else {
    // Default sleek dark-navy 3D engineering studio
    const bg = ctx.createRadialGradient(W * 0.5, H * 0.45, 20, W * 0.5, H * 0.45, Math.max(W, H) * 0.65);
    bg.addColorStop(0, '#1e293b');
    bg.addColorStop(1, '#090e1a');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = 'rgba(148,163,184,0.08)';
    ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 54) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = 0; y < H; y += 54) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
  }
  ctx.restore();
}

// ============================================================================
// 2. 3D-SHADED MECHANICAL, FLUID & ENGINEERING PRIMITIVES
// ============================================================================

export function drawCylinder3D(ctx, x, y, w, h, color = '#3b82f6', opts = {}) {
  ctx.save();
  const horizontal = Boolean(opts.horizontal);
  const capRatio = opts.capRatio ?? 0.22;
  const g = horizontal
    ? ctx.createLinearGradient(x, y, x, y + h)
    : ctx.createLinearGradient(x, y, x + w, y);
  g.addColorStop(0, shadeColor(color, 0.52));
  g.addColorStop(0.24, shadeColor(color, 1.0));
  g.addColorStop(0.42, shadeColor(color, 1.52));
  g.addColorStop(0.75, shadeColor(color, 0.85));
  g.addColorStop(1, shadeColor(color, 0.42));

  if (opts.shadow !== false) {
    ctx.shadowColor = 'rgba(0,0,0,0.38)';
    ctx.shadowBlur = 16;
    ctx.shadowOffsetX = 6;
    ctx.shadowOffsetY = 8;
  }
  ctx.fillStyle = g;
  if (opts.rounded) {
    roundRectPath(ctx, x, y, w, h, Math.min(w, h) * 0.25);
    ctx.fill();
  } else {
    ctx.fillRect(x, y, w, h);
  }
  ctx.shadowColor = 'transparent';

  // Crisp subtle edge rim
  ctx.strokeStyle = shadeColor(color, 0.35, 0.75);
  ctx.lineWidth = 2;
  if (opts.rounded) {
    roundRectPath(ctx, x, y, w, h, Math.min(w, h) * 0.25);
    ctx.stroke();
  } else {
    ctx.strokeRect(x, y, w, h);
  }

  // Elliptical 3D top/bottom caps
  if (!horizontal && opts.caps !== false) {
    const ry = Math.max(4, Math.min(18, w * capRatio));
    ctx.fillStyle = shadeColor(color, 1.25);
    ctx.beginPath();
    ctx.ellipse(x + w / 2, y, w / 2, ry, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = shadeColor(color, 0.4, 0.7);
    ctx.stroke();

    ctx.fillStyle = shadeColor(color, 0.72);
    ctx.beginPath();
    ctx.ellipse(x + w / 2, y + h, w / 2, ry, 0, 0, Math.PI);
    ctx.fill();
  }
  ctx.restore();
}

export function drawBox3D(ctx, x, y, w, h, depth = 22, color = '#475569', opts = {}) {
  ctx.save();
  const dx = depth * 0.75;
  const dy = -depth * 0.55;

  if (opts.shadow !== false) {
    ctx.shadowColor = 'rgba(0,0,0,0.42)';
    ctx.shadowBlur = 20;
    ctx.shadowOffsetY = 10;
  }

  // Top face
  ctx.fillStyle = shadeColor(color, 1.28);
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x + dx, y + dy);
  ctx.lineTo(x + w + dx, y + dy);
  ctx.lineTo(x + w, y);
  ctx.closePath();
  ctx.fill();

  // Right side face
  ctx.fillStyle = shadeColor(color, 0.65);
  ctx.beginPath();
  ctx.moveTo(x + w, y);
  ctx.lineTo(x + w + dx, y + dy);
  ctx.lineTo(x + w + dx, y + h + dy);
  ctx.lineTo(x + w, y + h);
  ctx.closePath();
  ctx.fill();

  // Front face
  const fg = ctx.createLinearGradient(x, y, x, y + h);
  fg.addColorStop(0, shadeColor(color, 1.08));
  fg.addColorStop(1, shadeColor(color, 0.84));
  ctx.fillStyle = fg;
  ctx.fillRect(x, y, w, h);

  ctx.shadowColor = 'transparent';
  ctx.strokeStyle = shadeColor(color, 0.35, 0.8);
  ctx.lineWidth = 2;
  ctx.strokeRect(x, y, w, h);

  // Optional inner cutaway window revealing inside dark chamber
  if (opts.cutaway) {
    const pad = opts.cutawayPad ?? Math.min(w, h) * 0.10;
    const ig = ctx.createLinearGradient(x + pad, y + pad, x + w - pad, y + h - pad);
    ig.addColorStop(0, '#0f172a');
    ig.addColorStop(1, '#1e293b');
    ctx.fillStyle = ig;
    roundRectPath(ctx, x + pad, y + pad, w - pad * 2, h - pad * 2, 12);
    ctx.fill();
    ctx.strokeStyle = 'rgba(148,163,184,0.45)';
    ctx.lineWidth = 2;
    ctx.stroke();
  }
  ctx.restore();
}

export function drawSpinningGear(ctx, cx, cy, radius = 48, teeth = 12, angle = 0, color = '#94a3b8') {
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(angle);
  const outerR = radius;
  const innerR = radius * 0.80;
  const step = (Math.PI * 2) / teeth;

  ctx.shadowColor = 'rgba(0,0,0,0.4)';
  ctx.shadowBlur = 12;
  ctx.beginPath();
  for (let i = 0; i < teeth; i++) {
    const a0 = i * step;
    const a1 = a0 + step * 0.22;
    const a2 = a0 + step * 0.50;
    const a3 = a0 + step * 0.72;
    if (i === 0) ctx.moveTo(Math.cos(a0) * innerR, Math.sin(a0) * innerR);
    else ctx.lineTo(Math.cos(a0) * innerR, Math.sin(a0) * innerR);
    ctx.lineTo(Math.cos(a1) * outerR, Math.sin(a1) * outerR);
    ctx.lineTo(Math.cos(a2) * outerR, Math.sin(a2) * outerR);
    ctx.lineTo(Math.cos(a3) * innerR, Math.sin(a3) * innerR);
  }
  ctx.closePath();

  const gg = ctx.createRadialGradient(-radius * 0.25, -radius * 0.25, radius * 0.1, 0, 0, outerR);
  gg.addColorStop(0, shadeColor(color, 1.45));
  gg.addColorStop(0.65, shadeColor(color, 0.95));
  gg.addColorStop(1, shadeColor(color, 0.55));
  ctx.fillStyle = gg;
  ctx.fill();
  ctx.shadowColor = 'transparent';
  ctx.strokeStyle = shadeColor(color, 0.35);
  ctx.lineWidth = 2;
  ctx.stroke();

  // Inner recessed ring & hub bolts
  ctx.fillStyle = shadeColor(color, 0.6);
  ctx.beginPath(); ctx.arc(0, 0, radius * 0.55, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#0f172a';
  ctx.beginPath(); ctx.arc(0, 0, radius * 0.24, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = shadeColor(color, 1.35);
  for (let b = 0; b < 4; b++) {
    const ba = (b * Math.PI) / 2;
    ctx.beginPath();
    ctx.arc(Math.cos(ba) * radius * 0.40, Math.sin(ba) * radius * 0.40, Math.max(3, radius * 0.08), 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

export function drawHelicalDrill(ctx, cx, topY, bottomY, radius = 26, phase = 0, opts = {}) {
  ctx.save();
  const h = Math.max(30, bottomY - topY);
  // Central brushed steel shaft
  drawCylinder3D(ctx, cx - radius * 0.62, topY, radius * 1.24, h - radius * 1.1, opts.shaftColor || '#cbd5e1', { caps: false, shadow: false });

  // Animated helical spiral flutes descending smoothly
  ctx.save();
  ctx.beginPath();
  ctx.rect(cx - radius * 1.15, topY, radius * 2.3, h - radius * 0.8);
  ctx.clip();
  const pitch = radius * 1.45;
  const shift = ((phase * pitch) % pitch + pitch) % pitch;
  for (let fy = topY - pitch + shift; fy < bottomY; fy += pitch) {
    const fg = ctx.createLinearGradient(cx - radius, fy, cx + radius, fy + pitch * 0.55);
    fg.addColorStop(0, '#334155');
    fg.addColorStop(0.5, '#f8fafc');
    fg.addColorStop(1, '#475569');
    ctx.strokeStyle = fg;
    ctx.lineWidth = Math.max(7, radius * 0.36);
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(cx - radius * 0.95, fy);
    ctx.lineTo(cx + radius * 0.95, fy + pitch * 0.52);
    ctx.stroke();
  }
  ctx.restore();

  // Heavy tapered drill bit head + Tungsten Carbide buttons!
  const headY = bottomY - radius * 1.2;
  const hg = ctx.createLinearGradient(cx - radius, headY, cx + radius, headY);
  hg.addColorStop(0, '#1e293b');
  hg.addColorStop(0.45, '#94a3b8');
  hg.addColorStop(1, '#1e293b');
  ctx.fillStyle = hg;
  ctx.beginPath();
  ctx.moveTo(cx - radius * 1.12, headY);
  ctx.lineTo(cx + radius * 1.12, headY);
  ctx.lineTo(cx + radius * 0.78, bottomY);
  ctx.lineTo(cx - radius * 0.78, bottomY);
  ctx.closePath();
  ctx.fill();
  ctx.strokeStyle = '#0f172a';
  ctx.lineWidth = 2;
  ctx.stroke();

  // Tungsten Carbide metallic domes oscillating across the bit face
  if (opts.carbide !== false) {
    const nBtns = 5;
    for (let i = 0; i < nBtns; i++) {
      const u = ((i / nBtns + phase * 0.45) % 1) * 2 - 1;
      const bx = cx + u * radius * 0.75;
      const by = bottomY - 2;
      const br = Math.max(4, radius * 0.22);
      const bg = ctx.createRadialGradient(bx - 2, by - 2, 1, bx, by, br);
      bg.addColorStop(0, '#fef08a');
      bg.addColorStop(0.5, '#f59e0b');
      bg.addColorStop(1, '#78350f');
      ctx.fillStyle = bg;
      ctx.beginPath();
      ctx.arc(bx, by, br, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  ctx.restore();
}

export function drawFlowPipe(ctx, points, pipeWidth = 22, opts = {}) {
  if (!points || points.length < 2) return;
  ctx.save();
  const pipeColor = opts.pipeColor || '#475569';
  const fluidColor = opts.fluidColor || '#38bdf8';
  const endColor = opts.endColor || fluidColor;
  const flowPhase = opts.flowPhase ?? 0;

  const trace = () => {
    ctx.beginPath();
    ctx.moveTo(points[0][0], points[0][1]);
    for (let i = 1; i < points.length; i++) {
      ctx.lineTo(points[i][0], points[i][1]);
    }
  };

  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';

  // Outer pipe shell
  ctx.strokeStyle = shadeColor(pipeColor, 0.45);
  ctx.lineWidth = pipeWidth + 6;
  trace(); ctx.stroke();

  ctx.strokeStyle = pipeColor;
  ctx.lineWidth = pipeWidth;
  trace(); ctx.stroke();

  // Inner channel
  const p0 = points[0];
  const pn = points[points.length - 1];
  const fg = ctx.createLinearGradient(p0[0], p0[1], pn[0], pn[1]);
  fg.addColorStop(0, shadeColor(fluidColor, 0.85, 0.45));
  fg.addColorStop(1, shadeColor(endColor, 0.85, 0.45));
  ctx.strokeStyle = fg;
  ctx.lineWidth = Math.max(6, pipeWidth * 0.56);
  trace(); ctx.stroke();

  // Compute cumulative segment lengths for smooth uniform-speed flowing droplets/chevrons!
  const segs = [];
  let totalLen = 0;
  for (let i = 0; i < points.length - 1; i++) {
    const dx = points[i + 1][0] - points[i][0];
    const dy = points[i + 1][1] - points[i][1];
    const len = Math.hypot(dx, dy);
    segs.push({ x0: points[i][0], y0: points[i][1], dx, dy, len, start: totalLen });
    totalLen += len;
  }

  const spacing = opts.spacing || 44;
  const count = Math.max(3, Math.floor(totalLen / spacing));
  const [r1, g1, b1] = hexToRgb(fluidColor);
  const [r2, g2, b2] = hexToRgb(endColor);

  for (let k = 0; k < count; k++) {
    const dist = (((k / count) + flowPhase) % 1 + 1) % 1 * totalLen;
    const u = dist / Math.max(1, totalLen);
    const seg = segs.find((s) => dist >= s.start && dist <= s.start + s.len) || segs[segs.length - 1];
    const localU = seg.len > 0 ? (dist - seg.start) / seg.len : 0;
    const px = seg.x0 + seg.dx * localU;
    const py = seg.y0 + seg.dy * localU;
    const ang = Math.atan2(seg.dy, seg.dx);

    const cr = Math.round(lerp(r1, r2, u));
    const cg = Math.round(lerp(g1, g2, u));
    const cb = Math.round(lerp(b1, b2, u));

    ctx.save();
    ctx.translate(px, py);
    ctx.rotate(ang);
    ctx.shadowColor = `rgba(${cr},${cg},${cb},0.9)`;
    ctx.shadowBlur = 10;
    ctx.fillStyle = `rgb(${cr},${cg},${cb})`;
    const sz = Math.max(4, pipeWidth * 0.30);
    ctx.beginPath();
    ctx.moveTo(sz * 1.4, 0);
    ctx.lineTo(-sz, -sz * 0.85);
    ctx.lineTo(-sz * 0.4, 0);
    ctx.lineTo(-sz, sz * 0.85);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  ctx.restore();
}

export function drawFanTurbine(ctx, cx, cy, radius = 56, blades = 6, angle = 0, color = '#38bdf8') {
  ctx.save();
  ctx.translate(cx, cy);
  // Outer shroud ring
  ctx.strokeStyle = '#64748b';
  ctx.lineWidth = Math.max(5, radius * 0.14);
  ctx.beginPath(); ctx.arc(0, 0, radius, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = 'rgba(15,23,42,0.75)';
  ctx.beginPath(); ctx.arc(0, 0, radius * 0.92, 0, Math.PI * 2); ctx.fill();

  ctx.rotate(angle);
  for (let i = 0; i < blades; i++) {
    ctx.save();
    ctx.rotate((i * Math.PI * 2) / blades);
    const bg = ctx.createLinearGradient(0, -radius * 0.15, radius * 0.86, radius * 0.25);
    bg.addColorStop(0, shadeColor(color, 1.35));
    bg.addColorStop(1, shadeColor(color, 0.72));
    ctx.fillStyle = bg;
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.quadraticCurveTo(radius * 0.45, -radius * 0.32, radius * 0.86, -radius * 0.08);
    ctx.quadraticCurveTo(radius * 0.52, radius * 0.22, 0, 0);
    ctx.fill();
    ctx.restore();
  }
  // Center spinner cap
  const cg = ctx.createRadialGradient(-4, -4, 2, 0, 0, radius * 0.22);
  cg.addColorStop(0, '#f8fafc');
  cg.addColorStop(1, '#334155');
  ctx.fillStyle = cg;
  ctx.beginPath(); ctx.arc(0, 0, radius * 0.22, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
}

export function drawShockwave(ctx, cx, cy, t, color = '#ffffff', maxR = 110) {
  ctx.save();
  for (let i = 0; i < 3; i++) {
    const p = ((t * 1.4 + i * 0.33) % 1);
    const r = 10 + easeOutCubic(p) * maxR;
    const alpha = (1 - p) * 0.85;
    ctx.strokeStyle = shadeColor(color, 1.0, alpha);
    ctx.lineWidth = Math.max(2, (1 - p) * 6);
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
}

export function drawHeatWaves(ctx, x, y, w, h, t, color = '#ef4444', count = 5, dir = -1) {
  ctx.save();
  ctx.lineCap = 'round';
  for (let i = 0; i < count; i++) {
    const lx = x + ((i + 0.5) / count) * w;
    ctx.strokeStyle = shadeColor(color, 1.1, 0.75);
    ctx.lineWidth = 4;
    ctx.beginPath();
    for (let s = 0; s <= 20; s++) {
      const u = s / 20;
      const py = y + u * h;
      const px = lx + Math.sin(u * Math.PI * 3 + t * 5.0 * dir + i * 1.3) * 10;
      if (s === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.stroke();
  }
  ctx.restore();
}

export function drawGaugeMeter(ctx, cx, cy, r = 58, value01 = 0.65, label = 'TEMP', displayText = '22°C', color = '#38bdf8') {
  ctx.save();
  ctx.shadowColor = 'rgba(0,0,0,0.45)';
  ctx.shadowBlur = 16;
  ctx.fillStyle = 'rgba(15,23,42,0.92)';
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();
  ctx.shadowColor = 'transparent';
  ctx.strokeStyle = 'rgba(148,163,184,0.45)';
  ctx.lineWidth = 3;
  ctx.stroke();

  const aStart = Math.PI * 0.78;
  const aSpan = Math.PI * 1.44;
  ctx.strokeStyle = 'rgba(71,85,105,0.65)';
  ctx.lineWidth = Math.max(7, r * 0.16);
  ctx.lineCap = 'round';
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.76, aStart, aStart + aSpan); ctx.stroke();

  const aCur = aStart + aSpan * clamp(value01);
  ctx.strokeStyle = color;
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.76, aStart, aCur); ctx.stroke();

  // Needle
  ctx.strokeStyle = '#f8fafc';
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(cx, cy);
  ctx.lineTo(cx + Math.cos(aCur) * r * 0.56, cy + Math.sin(aCur) * r * 0.56);
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.beginPath(); ctx.arc(cx, cy, 5, 0, Math.PI * 2); ctx.fill();

  ctx.textAlign = 'center';
  ctx.fillStyle = '#94a3b8';
  ctx.font = `700 ${Math.round(r * 0.22)}px ${UI_FONT}`;
  ctx.fillText(String(label || '').toUpperCase().slice(0, 12), cx, cy + r * 0.36);
  ctx.fillStyle = '#ffffff';
  ctx.font = `800 ${Math.round(r * 0.32)}px ${UI_FONT}`;
  ctx.fillText(String(displayText || '').slice(0, 10), cx, cy + r * 0.68);
  ctx.restore();
}

export function drawStylizedRupeeNote(ctx, cx, cy, w = 360, h = 165, phase = 0, opts = {}) {
  ctx.save();
  ctx.translate(cx - w / 2, cy - h / 2);
  ctx.shadowColor = 'rgba(0,0,0,0.45)';
  ctx.shadowBlur = 22;
  ctx.shadowOffsetY = 10;

  // Authentic Stone-Grey Indian ₹500 educational schematic base
  const g = ctx.createLinearGradient(0, 0, w, h);
  g.addColorStop(0, '#d6d3cb');
  g.addColorStop(0.5, '#e5e2da');
  g.addColorStop(1, '#c7c3b8');
  ctx.fillStyle = g;
  roundRectPath(ctx, 0, 0, w, h, 10);
  ctx.fill();
  ctx.shadowColor = 'transparent';

  // Decorative inner border & geometric guilloche lines
  ctx.strokeStyle = '#57534e';
  ctx.lineWidth = 3;
  roundRectPath(ctx, 8, 8, w - 16, h - 16, 6);
  ctx.stroke();

  // Tactile Intaglio diagonal bleed lines on left & right edges (real ₹500 feature!)
  ctx.strokeStyle = '#44403c';
  ctx.lineWidth = 2.5;
  for (let i = 0; i < 5; i++) {
    const by = 28 + i * 11;
    ctx.beginPath(); ctx.moveTo(12, by); ctx.lineTo(26, by - 6); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(w - 26, by - 6); ctx.lineTo(w - 12, by); ctx.stroke();
  }

  // Watermark oval window (glows gently when inspected!)
  const wmGlow = 0.25 + 0.25 * Math.sin(phase * Math.PI * 2);
  ctx.fillStyle = `rgba(255,255,255,${0.45 + wmGlow})`;
  ctx.beginPath();
  ctx.ellipse(w * 0.22, h * 0.52, w * 0.11, h * 0.30, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = 'rgba(120,113,108,0.45)';
  ctx.lineWidth = 1.5;
  ctx.stroke();
  ctx.fillStyle = 'rgba(87,83,78,0.62)';
  ctx.font = `700 ${Math.round(h * 0.105)}px ${UI_FONT}`;
  ctx.textAlign = 'center';
  ctx.fillText('WATERMARK', w * 0.22, h * 0.55, w * 0.20);

  // Color-Shifting Metallic Security Thread (Emerald Green <-> Electric Blue shimmer!)
  const shift = 0.5 + 0.5 * Math.sin(phase * Math.PI * 2);
  const thrCol = `rgb(${Math.round(lerp(16, 37, shift))},${Math.round(lerp(185, 99, shift))},${Math.round(lerp(129, 235, shift))})`;
  for (let sy = 14; sy < h - 18; sy += 22) {
    ctx.fillStyle = thrCol;
    ctx.fillRect(w * 0.54, sy, 8, 14);
  }

  // Crisp Official-Style Educational '₹500' Denomination (NEVER gibberish!)
  ctx.fillStyle = '#1c1917';
  ctx.textAlign = 'left';
  ctx.font = `900 ${Math.round(h * 0.26)}px ${UI_FONT}`;
  ctx.fillText('₹500', w * 0.61, h * 0.43, w * 0.34);

  // Optically Variable Ink badge (clamped cleanly inside right border!)
  ctx.fillStyle = thrCol;
  ctx.font = `800 ${Math.round(h * 0.105)}px ${UI_FONT}`;
  ctx.fillText('COLOR-SHIFT INK', w * 0.61, h * 0.63, w * 0.34);

  ctx.fillStyle = '#44403c';
  ctx.textAlign = 'center';
  ctx.font = `700 ${Math.round(h * 0.092)}px ${UI_FONT}`;
  ctx.fillText('100% COTTON SECURITY PAPER', w * 0.50, h * 0.87, w * 0.84);

  // Optional UV scanner sweep bar
  if (opts.uvScan) {
    const sx = ((phase * 1.2) % 1) * w;
    const uvg = ctx.createLinearGradient(sx - 28, 0, sx + 28, 0);
    uvg.addColorStop(0, 'rgba(168,85,247,0)');
    uvg.addColorStop(0.5, 'rgba(168,85,247,0.55)');
    uvg.addColorStop(1, 'rgba(168,85,247,0)');
    ctx.fillStyle = uvg;
    ctx.fillRect(sx - 28, 0, 56, h);
  }
  ctx.restore();
}

export function drawCallout(ctx, tx, ty, lx, ly, text, color = '#facc15', t = 1) {
  ctx.save();
  const p = easeOutCubic(Math.min(1, t * 2.2));
  const pulse = 1 + 0.22 * Math.sin(t * 5);

  // Target anchor glow dot
  ctx.fillStyle = shadeColor(color, 1.0, 0.30 * p);
  ctx.beginPath(); ctx.arc(tx, ty, 13 * pulse, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = color;
  ctx.beginPath(); ctx.arc(tx, ty, 6, 0, Math.PI * 2); ctx.fill();

  // Crisp bent white pointer line
  const mx = tx + (lx - tx) * 0.45;
  ctx.strokeStyle = `rgba(255,255,255,${0.92 * p})`;
  ctx.lineWidth = 2.8;
  ctx.beginPath();
  ctx.moveTo(tx, ty);
  ctx.lineTo(mx, ly);
  ctx.lineTo(lx, ly);
  ctx.stroke();

  // Label pill
  const label = String(text || '').trim().slice(0, 28);
  ctx.font = `800 22px ${UI_FONT}`;
  const tw = ctx.measureText(label).width;
  const pw = tw + 28;
  const ph = 38;
  const px = lx >= tx ? lx : lx - pw;
  const py = ly - ph / 2;

  ctx.fillStyle = `rgba(12,18,32,${0.90 * p})`;
  roundRectPath(ctx, px, py, pw, ph, 10);
  ctx.fill();
  ctx.strokeStyle = shadeColor(color, 1.0, 0.9 * p);
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.fillStyle = color;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.fillText(label, px + 14, ly + 1);
  ctx.restore();
}

export function drawFailStamp(ctx, cx, cy, size = 76, t = 0.5) {
  ctx.save();
  const sc = easeOutBack(clamp(t * 2.4));
  const shake = t < 0.6 ? Math.sin(t * 42) * (1 - t / 0.6) * 8 : 0;
  ctx.translate(cx + shake, cy);
  ctx.scale(sc, sc);
  ctx.shadowColor = 'rgba(239,68,68,0.65)';
  ctx.shadowBlur = 24;
  ctx.strokeStyle = '#ef4444';
  ctx.lineWidth = Math.max(12, size * 0.22);
  ctx.lineCap = 'round';
  const d = size * 0.5;
  ctx.beginPath(); ctx.moveTo(-d, -d); ctx.lineTo(d, d); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(d, -d); ctx.lineTo(-d, d); ctx.stroke();
  ctx.restore();
}

export function drawWaterJet(ctx, cx, y, spread = 80, height = 140, t = 0) {
  ctx.save();
  for (let i = 0; i < 24; i++) {
    const p = ((t * 1.8 + i * 0.13) % 1);
    const side = (i % 2 === 0 ? 1 : -1) * (0.25 + ((i * 37) % 100) / 130);
    const dx = side * spread * p;
    const dy = -height * Math.sin(p * Math.PI * 0.85) + p * p * height * 0.65;
    const r = (1 - p * 0.5) * 7;
    ctx.fillStyle = i % 3 === 0 ? 'rgba(224,242,254,0.9)' : 'rgba(56,189,248,0.85)';
    ctx.beginPath();
    ctx.arc(cx + dx, y + dy, r, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

export function drawGlowParticles(ctx, cx, cy, spreadX = 120, spreadY = 120, t = 0, color = '#38bdf8', count = 18, dirY = -1) {
  ctx.save();
  const [r, g, b] = hexToRgb(color);
  for (let i = 0; i < count; i++) {
    const p = ((t * (0.55 + (i % 4) * 0.15) + i * 0.173) % 1 + 1) % 1;
    const ox = (((i * 197 + 31) % 100) / 100 - 0.5) * 2 * spreadX;
    const sway = Math.sin(t * 3.2 + i * 1.7) * 14;
    const px = cx + ox + sway;
    const py = cy + dirY * (p - 0.5) * spreadY;
    const alpha = Math.sin(p * Math.PI) * 0.85;
    const rad = 3 + (i % 4) * 2.2;
    ctx.fillStyle = `rgba(${r},${g},${b},${alpha.toFixed(3)})`;
    ctx.beginPath();
    ctx.arc(px, py, rad, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

export function drawTruckRig(ctx, cx, groundY, scale = 1.0, t = 0, opts = {}) {
  // Broadcast-grade 3D-shaded Indian Borewell / Heavy Drilling Truck on surface!
  ctx.save();
  ctx.translate(cx, groundY);
  ctx.scale(scale, scale);

  const engineVib = Math.sin(t * 38) * (opts.running === false ? 0 : 1.1);
  const cabCol = opts.cabColor || '#1d4ed8';
  const accentCol = opts.accentColor || '#facc15';
  const mastH = opts.mastHeight || 225;
  const drillHeadU = clamp(opts.drillHeadU ?? (0.18 + 0.62 * (0.5 + 0.5 * Math.sin(t * 1.2))));

  // Soft ground contact shadow
  ctx.fillStyle = 'rgba(15,23,42,0.42)';
  ctx.beginPath();
  ctx.ellipse(38, 4, 175, 13, 0, 0, Math.PI * 2);
  ctx.fill();

  // Heavy chassis steel bed
  drawBox3D(ctx, -110, -48 + engineVib, 275, 22, 16, '#334155', { shadow: false });

  // Hydraulic yellow outrigger stabilizer jacks planted into ground
  for (const jx of [-92, 128]) {
    drawCylinder3D(ctx, jx, -42, 14, 44, accentCol, { caps: false, shadow: false });
    ctx.fillStyle = '#1e293b';
    ctx.fillRect(jx - 8, -3, 30, 8);
  }

  // Heavy yellow air-compressor & diesel generator pack on flatbed
  drawBox3D(ctx, -12, -108 + engineVib, 112, 60, 18, accentCol, { shadow: false });
  // Exhaust cooling louvers on generator
  ctx.fillStyle = '#1e293b';
  for (let ly = -96; ly <= -62; ly += 10) {
    ctx.fillRect(8, ly + engineVib, 52, 5);
  }
  // Pressure dome tank
  drawCylinder3D(ctx, 108, -96 + engineVib, 44, 48, '#ef4444', { rounded: true, caps: true, shadow: false });

  // Truck Cab (right side, facing right)
  drawBox3D(ctx, 152, -112 + engineVib, 74, 66, 18, cabCol, { shadow: false });
  // Windshield glass with sky reflection
  const wg = ctx.createLinearGradient(178, -102, 222, -74);
  wg.addColorStop(0, '#bae6fd');
  wg.addColorStop(0.5, '#38bdf8');
  wg.addColorStop(1, '#0369a1');
  ctx.fillStyle = wg;
  roundRectPath(ctx, 180, -102 + engineVib, 42, 28, 5);
  ctx.fill();
  ctx.strokeStyle = '#0f172a';
  ctx.lineWidth = 2;
  ctx.stroke();
  // Headlight glow
  ctx.fillStyle = '#fef08a';
  ctx.fillRect(218, -62 + engineVib, 9, 10);

  // Heavy tires (3 rugged axles)
  for (const wx of [-56, 36, 184]) {
    ctx.fillStyle = '#0f172a';
    ctx.beginPath(); ctx.arc(wx, -16, 22, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#334155';
    ctx.lineWidth = 4;
    ctx.stroke();
    ctx.fillStyle = '#94a3b8';
    ctx.beginPath(); ctx.arc(wx, -16, 10, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = '#1e293b';
    ctx.beginPath(); ctx.arc(wx, -16, 4, 0, Math.PI * 2); ctx.fill();
  }

  // Tall Vertical Lattice Hydraulic Drilling Mast Tower centered at x = -65 (over borehole x = -65 -> Wait! center drill at cx = 0!)
  // NOTE: Place mast right over cx = 0 so caller can align drawHelicalDrill(ctx, cx, groundY - 120, drillBottomY)!
  ctx.restore();
  ctx.save();
  ctx.translate(cx, groundY);
  ctx.scale(scale, scale);

  // Re-anchor mast precisely over x = 0!
  const mastW = 48;
  const mastTop = -mastH;
  // Twin steel mast columns
  drawCylinder3D(ctx, -mastW / 2 - 5, mastTop, 10, mastH - 12, '#cbd5e1', { caps: false, shadow: false });
  drawCylinder3D(ctx, mastW / 2 - 5, mastTop, 10, mastH - 12, '#cbd5e1', { caps: false, shadow: false });
  // Cross truss braces
  ctx.strokeStyle = '#64748b';
  ctx.lineWidth = 3;
  for (let by = mastTop + 14; by < -24; by += 26) {
    ctx.beginPath();
    ctx.moveTo(-mastW / 2, by);
    ctx.lineTo(mastW / 2, by + 22);
    ctx.moveTo(mastW / 2, by);
    ctx.lineTo(-mastW / 2, by + 22);
    ctx.stroke();
  }
  // Top crown block pulley
  drawBox3D(ctx, -mastW / 2 - 8, mastTop - 16, mastW + 16, 18, 10, accentCol, { shadow: false });
  // Traveling Rotary Top-Drive Head sliding along mast
  const headY = lerp(mastTop + 24, -64, drillHeadU);
  drawBox3D(ctx, -28, headY, 56, 36, 14, '#0284c7', { shadow: false });
  drawSpinningGear(ctx, 0, headY + 18, 13, 8, t * 8, accentCol);

  // Curved flexible high-pressure air hose from compressor to rotary head
  ctx.strokeStyle = '#0f172a';
  ctx.lineWidth = 7;
  ctx.beginPath();
  ctx.moveTo(100, -90 + engineVib);
  ctx.bezierCurveTo(90, mastTop + 10, 40, headY - 24, 18, headY + 12);
  ctx.stroke();
  ctx.strokeStyle = '#f59e0b';
  ctx.lineWidth = 3;
  ctx.stroke();

  ctx.restore();
}

export function drawApplianceShell(ctx, x, y, w, h, opts = {}) {
  // Sleek 3D Home Appliance Cutaway Housing (AC Unit, Fridge, Cooker, RO Purifier)
  ctx.save();
  const bodyColor = opts.bodyColor || '#e2e8f0';
  const depth = opts.depth ?? 22;
  drawBox3D(ctx, x, y, w, h, depth, bodyColor, { cutaway: opts.cutaway !== false, cutawayPad: opts.cutawayPad ?? Math.min(w, h) * 0.08 });

  // Top metallic trim bar + glowing LED telemetry strip (exact measured width — zero edge touch!)
  const barH = Math.max(24, Math.min(44, h * 0.13));
  const title = String(opts.title || '').trim().toUpperCase();
  const rTxt = opts.readout ? String(opts.readout).replace(/\b(\d+)\s*C\b/g, '$1°C') : '';
  let rw = 0;
  if (rTxt) {
    ctx.font = `900 ${Math.round(barH * 0.54)}px ${UI_FONT}`;
    rw = Math.max(76, Math.ceil(ctx.measureText(rTxt).width) + 26);
  }
  if (title) {
    ctx.font = `800 ${Math.round(barH * 0.48)}px ${UI_FONT}`;
    const maxTitleW = Math.max(120, w - rw - (rTxt ? 42 : 28));
    const pillW = Math.min(maxTitleW, Math.ceil(ctx.measureText(title).width) + 30);
    ctx.fillStyle = 'rgba(15,23,42,0.90)';
    roundRectPath(ctx, x + 14, y + 10, pillW, barH, 8);
    ctx.fill();
    ctx.strokeStyle = opts.accentColor || '#38bdf8';
    ctx.lineWidth = 1.8;
    ctx.stroke();
    ctx.fillStyle = '#f8fafc';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(title, x + 28, y + 10 + barH / 2 + 1, pillW - 24);
  }

  // Optional digital LED temperature readout on top-right of shell
  if (rTxt) {
    ctx.fillStyle = '#020617';
    roundRectPath(ctx, x + w - rw - 14, y + 10, rw, barH, 8);
    ctx.fill();
    ctx.strokeStyle = opts.readoutColor || '#22d3ee';
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.fillStyle = opts.readoutColor || '#22d3ee';
    ctx.font = `900 ${Math.round(barH * 0.54)}px ${UI_FONT}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(rTxt, x + w - rw / 2 - 14, y + 10 + barH / 2 + 1, rw - 12);
  }

  // Subtle diagonal glass specular reflection streak across cutaway pane
  if (opts.cutaway !== false) {
    ctx.save();
    const pad = opts.cutawayPad ?? Math.min(w, h) * 0.08;
    roundRectPath(ctx, x + pad, y + pad, w - pad * 2, h - pad * 2, 12);
    ctx.clip();
    const sheen = ctx.createLinearGradient(x, y, x + w * 0.6, y + h * 0.5);
    sheen.addColorStop(0, 'rgba(255,255,255,0.09)');
    sheen.addColorStop(0.4, 'rgba(255,255,255,0.02)');
    sheen.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = sheen;
    ctx.fillRect(x, y, w, h);
    ctx.restore();
  }
  ctx.restore();
}

export function drawConveyorBelt(ctx, x, y, w, h = 44, phase = 0, opts = {}) {
  ctx.save();
  const r = h / 2;
  // Support legs down to floor
  const legH = opts.legHeight || 95;
  ctx.fillStyle = '#334155';
  ctx.fillRect(x + r + 18, y + h - 4, 14, legH);
  ctx.fillRect(x + w - r - 32, y + h - 4, 14, legH);
  ctx.fillStyle = '#475569';
  ctx.fillRect(x + r + 10, y + h + legH - 10, 30, 10);
  ctx.fillRect(x + w - r - 40, y + h + legH - 10, 30, 10);

  // Outer rubber belt loop
  ctx.shadowColor = 'rgba(0,0,0,0.45)';
  ctx.shadowBlur = 14;
  ctx.fillStyle = '#1e293b';
  roundRectPath(ctx, x, y, w, h, r);
  ctx.fill();
  ctx.shadowColor = 'transparent';
  ctx.strokeStyle = '#64748b';
  ctx.lineWidth = 4;
  ctx.stroke();

  // Animated top & bottom moving belt cleats!
  const step = 34;
  const shift = ((phase * step) % step + step) % step;
  ctx.fillStyle = opts.cleatColor || '#f59e0b';
  for (let cx = x + r + shift; cx < x + w - r; cx += step) {
    ctx.fillRect(cx - 4, y - 3, 8, 7);
    ctx.fillRect(x + w - (cx - x) - 4, y + h - 4, 8, 7);
  }

  // Spinning steel rollers along belt
  const nRoll = Math.max(3, Math.floor((w - h) / 90) + 2);
  for (let i = 0; i < nRoll; i++) {
    const rx = x + r + (i / (nRoll - 1)) * (w - h);
    const ry = y + r;
    const rr = r * 0.68;
    ctx.fillStyle = '#94a3b8';
    ctx.beginPath(); ctx.arc(rx, ry, rr, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#0f172a';
    ctx.lineWidth = 2;
    ctx.stroke();
    // Rotating spokes
    const ang = phase * Math.PI * 2;
    ctx.beginPath();
    ctx.moveTo(rx - Math.cos(ang) * rr * 0.75, ry - Math.sin(ang) * rr * 0.75);
    ctx.lineTo(rx + Math.cos(ang) * rr * 0.75, ry + Math.sin(ang) * rr * 0.75);
    ctx.moveTo(rx - Math.cos(ang + Math.PI / 2) * rr * 0.75, ry - Math.sin(ang + Math.PI / 2) * rr * 0.75);
    ctx.lineTo(rx + Math.cos(ang + Math.PI / 2) * rr * 0.75, ry + Math.sin(ang + Math.PI / 2) * rr * 0.75);
    ctx.stroke();
  }
  ctx.restore();
}

export function drawOrganVessel(ctx, points, width = 26, flowPhase = 0, opts = {}) {
  // Pulsing organic blood vessel / airway / renal tubule with moving cells!
  if (!points || points.length < 2) return;
  ctx.save();
  const vesselColor = opts.vesselColor || '#dc2626';
  const cellColor = opts.cellColor || '#fca5a5';
  const pulse = 1 + 0.08 * Math.sin(flowPhase * Math.PI * 4);

  const trace = () => {
    ctx.beginPath();
    ctx.moveTo(points[0][0], points[0][1]);
    for (let i = 1; i < points.length; i++) ctx.lineTo(points[i][0], points[i][1]);
  };
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  ctx.strokeStyle = shadeColor(vesselColor, 0.45);
  ctx.lineWidth = width * pulse + 6;
  trace(); ctx.stroke();

  ctx.strokeStyle = shadeColor(vesselColor, 0.92);
  ctx.lineWidth = width * pulse;
  trace(); ctx.stroke();

  // Compute segments and draw glowing biconcave cells flowing smoothly
  const segs = [];
  let totalLen = 0;
  for (let i = 0; i < points.length - 1; i++) {
    const dx = points[i + 1][0] - points[i][0];
    const dy = points[i + 1][1] - points[i][1];
    const len = Math.hypot(dx, dy);
    segs.push({ x0: points[i][0], y0: points[i][1], dx, dy, len, start: totalLen });
    totalLen += len;
  }
  const count = Math.max(4, Math.floor(totalLen / 38));
  for (let k = 0; k < count; k++) {
    const dist = (((k / count) + flowPhase) % 1 + 1) % 1 * totalLen;
    const seg = segs.find((s) => dist >= s.start && dist <= s.start + s.len) || segs[segs.length - 1];
    const u = seg.len > 0 ? (dist - seg.start) / seg.len : 0;
    const px = seg.x0 + seg.dx * u;
    const py = seg.y0 + seg.dy * u;
    const ang = Math.atan2(seg.dy, seg.dx);
    ctx.save();
    ctx.translate(px, py);
    ctx.rotate(ang);
    ctx.fillStyle = cellColor;
    ctx.beginPath();
    ctx.ellipse(0, ((k % 3) - 1) * width * 0.16, width * 0.28, width * 0.17, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }
  ctx.restore();
}

// ============================================================================
// 3. YOUTUBE-SAFE ANIMATED GAMIFIED BUILD CHECKLIST HUD
// ============================================================================

export function drawBuildHUD(ctx, W, H, sceneMeta, t) {
  ctx.save();
  const isVert = H > W;
  const padX = Math.round(W * (isVert ? 0.045 : 0.028));
  // CRITICAL: On 9:16 Shorts, start at 13.5% from top so YouTube Shorts Pause/Mute/Menu buttons NEVER cover HUD!
  const padY = Math.round(H * (isVert ? 0.138 : 0.038));

  const checklist = Array.isArray(sceneMeta.build_checklist) ? sceneMeta.build_checklist.slice(0, 6) : [];
  if (checklist.length > 0) {
    const pillH = Math.round(H * (isVert ? 0.032 : 0.046));
    const gap = Math.round(H * (isVert ? 0.007 : 0.009));
    const fontSz = Math.round(H * (isVert ? 0.0155 : 0.0205));
    const iconR = Math.round(pillH * 0.33);
    const maxPillW = Math.round(W * (isVert ? 0.45 : 0.25));

    let curY = padY;
    checklist.forEach((item, idx) => {
      const label = String(item.label || '').trim().slice(0, 22);
      const st = String(item.state || 'pending').toLowerCase();
      let bg, bd, circ, fg, mode;
      if (['done', 'complete', 'completed', 'checked', 'ok', 'pass'].includes(st)) {
        bg = 'rgba(10,42,30,0.90)'; bd = 'rgba(34,197,94,0.92)'; circ = '#22c55e'; fg = '#ecfdf5'; mode = 'done';
      } else if (['failed', 'fail', 'error', 'x'].includes(st)) {
        bg = 'rgba(62,16,20,0.92)'; bd = 'rgba(239,68,68,0.95)'; circ = '#ef4444'; fg = '#fee2e2'; mode = 'failed';
      } else {
        bg = 'rgba(15,23,42,0.86)'; bd = 'rgba(148,163,184,0.48)'; circ = '#475569'; fg = '#cbd5e1'; mode = 'pending';
      }

      // Subtle pop animation on the latest unlocked/failed item!
      const isLastDone = mode !== 'pending' && (idx === checklist.length - 1 || String(checklist[idx + 1]?.state || 'pending') === 'pending');
      const pop = isLastDone ? lerp(0.92, 1.0, easeOutBack(clamp(t * 2.2))) : 1.0;

      ctx.font = `700 ${fontSz}px ${UI_FONT}`;
      const tw = ctx.measureText(label).width;
      const pillW = Math.min(maxPillW, Math.max(Math.round(W * (isVert ? 0.26 : 0.14)), iconR * 2 + tw + 42));

      ctx.save();
      ctx.translate(padX + pillW / 2, curY + pillH / 2);
      ctx.scale(pop, pop);
      ctx.translate(-(padX + pillW / 2), -(curY + pillH / 2));

      ctx.shadowColor = 'rgba(0,0,0,0.42)';
      ctx.shadowBlur = 10;
      ctx.fillStyle = bg;
      roundRectPath(ctx, padX, curY, pillW, pillH, pillH / 2);
      ctx.fill();
      ctx.shadowColor = 'transparent';
      ctx.strokeStyle = bd;
      ctx.lineWidth = 2;
      ctx.stroke();

      const cx = padX + Math.round(pillH * 0.52);
      const cy = curY + Math.round(pillH / 2);
      ctx.fillStyle = circ;
      ctx.beginPath(); ctx.arc(cx, cy, iconR, 0, Math.PI * 2); ctx.fill();

      if (mode === 'done') {
        ctx.strokeStyle = '#052e16';
        ctx.lineWidth = Math.max(3, iconR * 0.28);
        ctx.lineCap = 'round'; ctx.lineJoin = 'round';
        ctx.beginPath();
        ctx.moveTo(cx - iconR * 0.42, cy + iconR * 0.04);
        ctx.lineTo(cx - iconR * 0.08, cy + iconR * 0.38);
        ctx.lineTo(cx + iconR * 0.45, cy - iconR * 0.34);
        ctx.stroke();
      } else if (mode === 'failed') {
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = Math.max(3, iconR * 0.26);
        ctx.lineCap = 'round';
        const d = iconR * 0.36;
        ctx.beginPath(); ctx.moveTo(cx - d, cy - d); ctx.lineTo(cx + d, cy + d); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(cx + d, cy - d); ctx.lineTo(cx - d, cy + d); ctx.stroke();
      } else {
        ctx.fillStyle = '#f8fafc';
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.font = `800 ${Math.round(iconR * 1.35)}px ${UI_FONT}`;
        ctx.fillText('?', cx, cy + 1);
      }

      ctx.fillStyle = fg;
      ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.font = `700 ${fontSz}px ${UI_FONT}`;
      ctx.fillText(label, cx + iconR + 12, cy + 1, maxPillW - iconR * 2 - 28);
      ctx.restore();

      curY += pillH + gap;
    });
  }

  // Top-Right Spec / Telemetry Box + Status Callout Badge
  const specLbl = String(sceneMeta.spec_label || '').trim().toUpperCase().slice(0, 24);
  const specVal = String(sceneMeta.spec_value || '').trim().replace(/\b(\d+)\s*C\b/g, '$1°C').slice(0, 20);
  let rightBottom = padY;
  if (specLbl || specVal) {
    const lblSz = Math.round(H * (isVert ? 0.0125 : 0.0155));
    const valSz = Math.round(H * (isVert ? 0.021 : 0.028));
    ctx.font = `800 ${valSz}px ${UI_FONT}`;
    const vw = ctx.measureText(specVal).width;
    ctx.font = `700 ${lblSz}px ${UI_FONT}`;
    const lw = ctx.measureText(specLbl).width;
    const boxW = Math.min(Math.round(W * (isVert ? 0.43 : 0.26)), Math.max(Math.round(W * (isVert ? 0.28 : 0.15)), Math.max(vw, lw) + 42));
    const boxH = Math.round(H * (isVert ? 0.064 : 0.088));
    const x0 = W - padX - boxW;

    ctx.shadowColor = 'rgba(0,0,0,0.45)';
    ctx.shadowBlur = 14;
    ctx.fillStyle = 'rgba(15,23,42,0.92)';
    roundRectPath(ctx, x0, padY, boxW, boxH, 16);
    ctx.fill();
    ctx.shadowColor = 'transparent';
    ctx.strokeStyle = '#facc15';
    ctx.lineWidth = 2.5;
    ctx.stroke();

    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillStyle = '#facc15';
    ctx.font = `800 ${lblSz}px ${UI_FONT}`;
    ctx.fillText(specLbl, x0 + 18, padY + Math.round(boxH * 0.16), boxW - 32);
    ctx.fillStyle = '#ffffff';
    ctx.font = `900 ${valSz}px ${UI_FONT}`;
    ctx.fillText(specVal, x0 + 18, padY + Math.round(boxH * 0.48), boxW - 32);
    rightBottom = padY + boxH + Math.round(H * 0.012);
  }

  const badge = String(sceneMeta.callout_badge || '').trim().slice(0, 28);
  if (badge) {
    const cst = String(sceneMeta.callout_status || 'info').toLowerCase();
    const bg = cst === 'fail' ? 'rgba(153,27,27,0.95)' : (cst === 'unlock' || cst === 'done' ? 'rgba(6,95,70,0.95)' : 'rgba(30,41,59,0.92)');
    const bd = cst === 'fail' ? '#f87171' : (cst === 'unlock' || cst === 'done' ? '#34d399' : '#facc15');
    const cSz = Math.round(H * (isVert ? 0.0145 : 0.019));
    ctx.font = `800 ${cSz}px ${UI_FONT}`;
    const bw = Math.min(Math.round(W * (isVert ? 0.44 : 0.28)), ctx.measureText(badge).width + 32);
    const bh = Math.round(H * (isVert ? 0.032 : 0.044));
    const bx0 = W - padX - bw;

    const slide = lerp(24, 0, easeOutCubic(clamp(t * 2.5)));
    ctx.fillStyle = bg;
    roundRectPath(ctx, bx0 + slide, rightBottom, bw, bh, 12);
    ctx.fill();
    ctx.strokeStyle = bd;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = '#ffffff';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(badge, bx0 + slide + bw / 2, rightBottom + bh / 2 + 1, bw - 20);
  }

  // Clean subtle top-right-above-floor channel badge (NEVER collides with YouTube player buttons!)
  if (sceneMeta.channel_name) {
    const wm = `@${String(sceneMeta.channel_name).replace(/\s+/g, '')}`;
    ctx.font = `700 ${Math.round(H * (isVert ? 0.013 : 0.016))}px ${UI_FONT}`;
    ctx.fillStyle = 'rgba(255,255,255,0.45)';
    ctx.textAlign = 'right'; ctx.textBaseline = 'bottom';
    const wmY = isVert ? Math.round(H * 0.965) : Math.round(H * 0.032);
    ctx.fillText(wm, W - padX, wmY);
  }
  ctx.restore();
}

export function drawAnatomicalHeart3D(ctx, cx, cy, scale = 1.0, t = 0, opts = {}) {
  // Real sculpted 4-chamber 3D anatomical beating heart cutaway (NEVER a plain red circle!)
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(scale, scale);

  // Physiological 72 BPM Lub-Dub double-peak systolic contraction
  const period = 60 / 72;
  const p = ((t % period) + period) % period / period;
  const atriaSqueeze = Math.exp(-Math.pow((p - 0.14) / 0.048, 2));
  const ventSqueeze = Math.exp(-Math.pow((p - 0.29) / 0.062, 2));
  const beatScaleX = 1.0 - 0.055 * ventSqueeze + 0.015 * Math.sin(p * Math.PI * 2);
  const beatScaleY = 1.0 - 0.045 * ventSqueeze - 0.020 * atriaSqueeze;

  // 1. Superior & Inferior Vena Cava (Sapphire Blue — Deoxygenated Blood Returning to Right Atrium)
  drawOrganVessel(ctx, [[-82, -210], [-74, -108], [-64, -45]], 34, t * 0.85, { vesselColor: '#1d4ed8', cellColor: '#93c5fd' });
  drawOrganVessel(ctx, [[-76, 178], [-68, 86], [-62, -18]], 30, t * 0.85, { vesselColor: '#1e40af', cellColor: '#93c5fd' });

  // 2. Curved Crimson Aortic Arch with 3 Carotid/Subclavian Branches!
  drawOrganVessel(ctx, [[12, -55], [2, -142], [-28, -182], [-66, -172], [-86, -135]], 38, t * 1.15, { vesselColor: '#dc2626', cellColor: '#fecaca' });
  for (const bx of [-42, -16, 8]) {
    drawCylinder3D(ctx, bx - 7, -228, 14, 52, '#dc2626', { caps: true, shadow: false });
  }

  // 3. Bifurcated Pulmonary Artery (Violet-Blue branching left & right to lungs)
  drawOrganVessel(ctx, [[-18, 16], [-14, -92], [58, -124], [132, -118]], 30, t * 0.95, { vesselColor: '#4f46e5', cellColor: '#c7d2fe' });
  drawOrganVessel(ctx, [[-14, -92], [-96, -106], [-138, -96]], 26, t * 0.95, { vesselColor: '#4338ca', cellColor: '#c7d2fe' });

  // 4. Pulmonary Veins entering Left Atrium (Bright Oxygenated Crimson)
  drawOrganVessel(ctx, [[146, -54], [96, -42], [62, -32]], 22, t * 1.05, { vesselColor: '#ef4444', cellColor: '#fee2e2' });
  drawOrganVessel(ctx, [[144, -14], [96, -18], [62, -18]], 22, t * 1.05, { vesselColor: '#ef4444', cellColor: '#fee2e2' });

  // 5. Sculpted Anatomical Heart Myocardium Silhouette (tilted anatomical apex pointing lower-right!)
  ctx.save();
  ctx.scale(beatScaleX, beatScaleY);
  ctx.shadowColor = 'rgba(225,29,72,0.48)';
  ctx.shadowBlur = 32;

  const drawHeartOutline = () => {
    ctx.beginPath();
    ctx.moveTo(0, -102);
    ctx.bezierCurveTo(88, -118, 134, -42, 118, 42);
    ctx.bezierCurveTo(104, 114, 48, 164, 14, 178); // Anatomical apex
    ctx.bezierCurveTo(-48, 152, -116, 98, -122, 16);
    ctx.bezierCurveTo(-128, -58, -78, -112, 0, -102);
    ctx.closePath();
  };

  const myoG = ctx.createRadialGradient(-28, -32, 18, 0, 22, 185);
  myoG.addColorStop(0, '#fb7185');
  myoG.addColorStop(0.45, '#be123c');
  myoG.addColorStop(0.85, '#881337');
  myoG.addColorStop(1, '#4c0519');
  ctx.fillStyle = myoG;
  drawHeartOutline();
  ctx.fill();
  ctx.shadowColor = 'transparent';
  ctx.strokeStyle = '#fda4af';
  ctx.lineWidth = 3.5;
  ctx.stroke();

  // 6. Cutaway 4 Distinct Interior Chambers (RA, RV, LA, LV) + Thick Muscular Septum!
  // Right Atrium (viewer's left-top — deep venous blue-crimson)
  ctx.fillStyle = '#1e3a8a';
  ctx.beginPath(); ctx.ellipse(-56, -34, 38, 34, -0.2, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = '#60a5fa'; ctx.lineWidth = 2; ctx.stroke();

  // Right Ventricle (viewer's left-bottom)
  ctx.fillStyle = '#1d4ed8';
  ctx.beginPath(); ctx.ellipse(-44, 58, 42, 54, 0.25, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = '#60a5fa'; ctx.lineWidth = 2; ctx.stroke();

  // Left Atrium (viewer's right-top — rich oxygenated ruby)
  ctx.fillStyle = '#991b1b';
  ctx.beginPath(); ctx.ellipse(54, -36, 36, 32, 0.2, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = '#fca5a5'; ctx.lineWidth = 2; ctx.stroke();

  // Left Ventricle (viewer's right-bottom — thickest muscular pumping chamber!)
  ctx.fillStyle = '#b91c1c';
  ctx.beginPath(); ctx.ellipse(42, 56, 40, 58, -0.22, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = '#fecaca'; ctx.lineWidth = 2.5; ctx.stroke();

  // Muscular Interventricular Septum wall dividing blue & red sides
  const sepG = ctx.createLinearGradient(-12, -40, 14, 150);
  sepG.addColorStop(0, '#f43f5e');
  sepG.addColorStop(1, '#881337');
  ctx.fillStyle = sepG;
  ctx.beginPath();
  ctx.moveTo(-10, -68); ctx.lineTo(12, -68); ctx.lineTo(14, 142); ctx.lineTo(-8, 142); ctx.closePath();
  ctx.fill();

  // 7. Animated Hinged Tricuspid (left) & Mitral (right) Valve Leaflets opening during diastole, snapping shut on Lub!
  const avOpen = 1.0 - ventSqueeze;
  const flapAng = 0.22 + 0.65 * avOpen;
  for (const vx of [-50, 48]) {
    ctx.strokeStyle = '#f8fafc';
    ctx.lineWidth = 5;
    ctx.lineCap = 'round';
    ctx.beginPath();
    ctx.moveTo(vx - 24, 4);
    ctx.lineTo(vx - 24 + Math.cos(flapAng) * 24, 4 + Math.sin(flapAng) * 24);
    ctx.moveTo(vx + 24, 4);
    ctx.lineTo(vx + 24 - Math.cos(flapAng) * 24, 4 + Math.sin(flapAng) * 24);
    ctx.stroke();
  }

  // 8. Flowing Animated Blue (Right side) & Red (Left side) Blood Cells Through All 4 Chambers!
  drawFlowPipe(ctx, [[-60, -48], [-52, 4], [-40, 66], [-18, -12]], 10, {
    pipeColor: 'rgba(30,58,138,0.2)', fluidColor: '#60a5fa', endColor: '#38bdf8', flowPhase: t * 1.1, spacing: 26,
  });
  drawFlowPipe(ctx, [[56, -44], [48, 6], [40, 68], [14, -46]], 10, {
    pipeColor: 'rgba(153,27,27,0.2)', fluidColor: '#fca5a5', endColor: '#ef4444', flowPhase: t * 1.1, spacing: 26,
  });

  // 9. Glowing Golden SA-Node Natural Pacemaker Spark firing right before atrial systole!
  const spark = Math.exp(-Math.pow((p - 0.10) / 0.04, 2));
  if (spark > 0.05) {
    const sg = ctx.createRadialGradient(-78, -54, 2, -78, -54, 28 + spark * 22);
    sg.addColorStop(0, `rgba(254,240,138,${(0.95 * spark).toFixed(2)})`);
    sg.addColorStop(0.5, `rgba(250,204,21,${(0.55 * spark).toFixed(2)})`);
    sg.addColorStop(1, 'rgba(250,204,21,0)');
    ctx.fillStyle = sg;
    ctx.beginPath(); ctx.arc(-78, -54, 28 + spark * 22, 0, Math.PI * 2); ctx.fill();
  }

  // Subtle crisp chamber abbreviations
  ctx.font = `800 18px ${UI_FONT}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = '#dbeafe';
  ctx.fillText('RA', -56, -34);
  ctx.fillText('RV', -44, 62);
  ctx.fillStyle = '#fee2e2';
  ctx.fillText('LA', 54, -36);
  ctx.fillText('LV', 42, 62);

  ctx.restore();
  ctx.restore();
}

export const Studio3D = {
  UI_FONT,
  clamp,
  lerp,
  easeOutCubic,
  easeInOutCubic,
  easeOutBack,
  hexToRgb,
  shadeColor,
  roundRectPath,
  drawEnvironment,
  drawCylinder3D,
  drawBox3D,
  drawSpinningGear,
  drawHelicalDrill,
  drawFlowPipe,
  drawFanTurbine,
  drawShockwave,
  drawHeatWaves,
  drawGaugeMeter,
  drawStylizedRupeeNote,
  drawCallout,
  drawFailStamp,
  drawWaterJet,
  drawGlowParticles,
  drawTruckRig,
  drawApplianceShell,
  drawConveyorBelt,
  drawOrganVessel,
  drawAnatomicalHeart3D,
  drawBuildHUD,
};
