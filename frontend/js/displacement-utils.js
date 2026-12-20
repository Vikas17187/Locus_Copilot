/**
 * LOCUS — Optical Liquid Glass Engine (Snell's Law SDF + Chromatic Dispersion + Specular Rim)
 * Models physical refraction (air n1=1.0 -> crown glass n2=1.52) across a convex squircle bezel
 * with crisp flat optical plateau so interior typography remains distortion-free while curved rims
 * bend, compress, and prismatically disperse underlying content.
 */

(function (window, document) {
  'use strict';

  const mapCache = new Map();
  const filterCache = new Map();
  const MAX_CACHE_ENTRIES = 64;

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const IOR_AIR = 1.0;
  const IOR_GLASS = 1.52;

  function clampDim(val, min) {
    return Math.max(min, Math.round(Number(val) || min));
  }

  function trimCache(cache) {
    if (cache.size >= MAX_CACHE_ENTRIES) {
      const oldestKey = cache.keys().next().value;
      cache.delete(oldestKey);
    }
  }

  /**
   * Convex squircle bezel profile: h(t) = (1 - (1 - t)^4)^(1/4) for t in [0, 1].
   * Computes Snell's Law lateral refraction magnitude + 3D surface normal at every pixel.
   */
  function buildMapsCanvas({ height, width, radius, depth, specularOpacity = 0.72 }) {
    const w = clampDim(width, 32);
    const h = clampDim(height, 24);
    const maxR = Math.floor(Math.min(w, h) / 2);
    const r = radius === 0 ? 0 : Math.min(Math.max(2, Math.round(Number(radius) || 12)), maxR);
    const maxBezel = Math.max(6, Math.floor(Math.min(w, h) * 0.42));
    const b = Math.max(6, Math.min(Math.round(Number(depth) || 14), maxBezel));
    const specAlpha = Math.max(0, Math.min(1, Number(specularOpacity)));

    const key = `${w}x${h}:${r}:${b}:${specAlpha.toFixed(2)}`;
    if (mapCache.has(key)) {
      return mapCache.get(key);
    }

    // Downsample map grid only on very wide panels (> 420px) to keep generation sub-millisecond
    const scaleFactor = Math.max(w, h) > 512 ? Math.min(1, 512 / Math.max(w, h)) : 1;
    const cw = Math.max(32, Math.round(w * scaleFactor));
    const ch = Math.max(24, Math.round(h * scaleFactor));
    const cr = Math.min(r * scaleFactor, Math.min(cw, ch) / 2);
    const cb = Math.max(4, b * scaleFactor);

    const dispCanvas = document.createElement('canvas');
    dispCanvas.width = cw;
    dispCanvas.height = ch;
    const dispCtx = dispCanvas.getContext('2d');

    const specCanvas = document.createElement('canvas');
    specCanvas.width = cw;
    specCanvas.height = ch;
    const specCtx = specCanvas.getContext('2d');

    if (!dispCtx || !specCtx) {
      return null;
    }

    const dispImg = dispCtx.createImageData(cw, ch);
    const specImg = specCtx.createImageData(cw, ch);
    const dData = dispImg.data;
    const sData = specImg.data;

    const hw = cw / 2;
    const hh = ch / 2;
    const bx = Math.max(0, hw - cr);
    const by = Math.max(0, hh - cr);

    // Directional studio rim lights (primary top-left + opposite Fresnel bounce)
    const l1x = -0.64, l1y = -0.68, l1z = 0.36;
    const l2x = 0.62, l2y = 0.66, l2z = 0.42;

    for (let y = 0; y < ch; y++) {
      const cy = y + 0.5 - hh;
      const ay = Math.abs(cy);
      const sy = cy >= 0 ? 1 : -1;
      const py = ay - by;

      for (let x = 0; x < cw; x++) {
        const idx = (y * cw + x) * 4;
        const cx = x + 0.5 - hw;
        const ax = Math.abs(cx);
        const sx = cx >= 0 ? 1 : -1;
        const px = ax - bx;

        const qx = px > 0 ? px : 0;
        const qy = py > 0 ? py : 0;

        let signedDist;
        let nx = 0;
        let ny = 0;

        if (qx > 0 || qy > 0) {
          const qLen = Math.hypot(qx, qy) || 1;
          signedDist = qLen - cr;
          nx = (sx * qx) / qLen;
          ny = (sy * qy) / qLen;
        } else {
          signedDist = Math.max(px, py) - cr;
          if (px > py) {
            nx = sx;
            ny = 0;
          } else {
            nx = 0;
            ny = sy;
          }
        }

        const edgeDist = -signedDist;

        if (edgeDist < 0 || edgeDist >= cb) {
          // Neutral interior plateau (0 displacement -> distortion-free legible typography)
          dData[idx] = 128;
          dData[idx + 1] = 128;
          dData[idx + 2] = 128;
          dData[idx + 3] = 255;

          sData[idx] = 0;
          sData[idx + 1] = 0;
          sData[idx + 2] = 0;
          sData[idx + 3] = 255;
          continue;
        }

        // t = 0 right at outer glass rim, t -> 1 where curved bezel flattens into center
        const t = Math.min(0.9999, Math.max(0.002, edgeDist / cb));
        const oneMinusT = 1 - t;
        const omt3 = oneMinusT * oneMinusT * oneMinusT;
        const omt4 = omt3 * oneMinusT;
        const surfaceHeight = Math.pow(Math.max(0.0001, 1 - omt4), 0.25);

        // Squircle glass slope dh/dt and incident air angle theta1
        const slope = omt3 / Math.pow(Math.max(0.001, 1 - omt4), 0.75);
        const clampedSlope = Math.min(6.5, slope * 1.45);
        const theta1 = Math.atan(clampedSlope);
        const sinT1 = Math.sin(theta1);
        const sinT2 = (IOR_AIR / IOR_GLASS) * sinT1;
        const theta2 = Math.asin(Math.min(0.999, sinT2));

        // Refracted ray displacement normalized smoothly across bezel width
        const rawDeviation = surfaceHeight * Math.tan(theta1 - theta2);
        const dispMag = Math.min(1, rawDeviation * 2.15 * Math.pow(oneMinusT, 0.45));

        const rByte = Math.round(128 + 127 * dispMag * nx);
        const gByte = Math.round(128 + 127 * dispMag * ny);

        dData[idx] = Math.min(255, Math.max(0, rByte));
        dData[idx + 1] = Math.min(255, Math.max(0, gByte));
        dData[idx + 2] = 128;
        dData[idx + 3] = 255;

        // 3D normal N on curved bevel for Fresnel + Blinn-Phong rim highlight
        const nz = Math.cos(theta1);
        const nxy = Math.sin(theta1);
        const N3x = nx * nxy;
        const N3y = ny * nxy;

        const dot1 = Math.max(0, N3x * l1x + N3y * l1y + nz * l1z);
        const dot2 = Math.max(0, N3x * l2x + N3y * l2y + nz * l2z);
        const fresnel = Math.pow(1 - nz, 2.2);

        const rimPrimary = Math.pow(dot1, 5) * 1.15 + fresnel * Math.max(0, -nx * 0.65 - ny * 0.75) * 0.85;
        const rimSecondary = Math.pow(dot2, 7) * 0.68 + fresnel * Math.max(0, nx * 0.55 + ny * 0.65) * 0.45;
        const bezelFalloff = Math.pow(oneMinusT, 0.65);

        const intensity = Math.min(1, (rimPrimary + rimSecondary) * bezelFalloff * specAlpha);
        const sR = Math.round(intensity * 242);
        const sG = Math.round(intensity * 252);
        const sB = Math.round(intensity * 255);

        sData[idx] = sR;
        sData[idx + 1] = sG;
        sData[idx + 2] = sB;
        sData[idx + 3] = 255;
      }
    }

    dispCtx.putImageData(dispImg, 0, 0);
    specCtx.putImageData(specImg, 0, 0);

    const result = {
      displacementUrl: dispCanvas.toDataURL('image/png'),
      specularUrl: specCanvas.toDataURL('image/png')
    };

    trimCache(mapCache);
    mapCache.set(key, result);
    return result;
  }

  /**
   * Public API compatible with DisplacementUtils.getDisplacementMap({ height, width, radius, depth }).
   */
  function getDisplacementMap({ height, width, radius = 14, depth = 14 }) {
    const maps = buildMapsCanvas({ height, width, radius, depth });
    if (maps && maps.displacementUrl) {
      return maps.displacementUrl;
    }

    // SVG gradient fallback if canvas 2D context is blocked
    const w = clampDim(width, 32);
    const h = clampDim(height, 24);
    const r = Math.min(Math.round(Number(radius) || 12), Math.floor(Math.min(w, h) / 2));
    const d = Math.max(4, Math.min(Math.round(Number(depth) || 12), Math.floor(Math.min(w, h) / 3)));
    const svg = `<svg height="${h}" width="${w}" viewBox="0 0 ${w} ${h}" xmlns="${SVG_NS}"><rect x="0" y="0" height="${h}" width="${w}" fill="#808080"/><rect x="${d}" y="${d}" height="${Math.max(4, h - 2 * d)}" width="${Math.max(4, w - 2 * d)}" rx="${r}" ry="${r}" fill="#808080"/></svg>`;
    return 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
  }

  function getSpecularMap({ height, width, radius = 14, depth = 14, specularOpacity = 0.72 }) {
    const maps = buildMapsCanvas({ height, width, radius, depth, specularOpacity });
    return maps ? maps.specularUrl : '';
  }

  /**
   * Build the SVG filter primitive markup for refractive crown glass with optional RGB dispersion + rim shine.
   */
  function buildFilterInnerXml({
    height,
    width,
    radius = 14,
    depth = 14,
    strength = 54,
    chromaticAberration = 2.5,
    blur = 0.6,
    specularOpacity = 0.72,
    brightness = 1.04,
    saturate = 1.42
  }) {
    const w = clampDim(width, 32);
    const h = clampDim(height, 24);
    const s = Math.max(0, Math.round(Number(strength) || 0));
    const ca = Math.max(0, Number(chromaticAberration) || 0);
    const bVal = Math.max(0, Number(blur) || 0);

    const maps = buildMapsCanvas({ height: h, width: w, radius, depth, specularOpacity });
    const dispHref = maps ? maps.displacementUrl : getDisplacementMap({ height: h, width: w, radius, depth });
    const specHref = maps ? maps.specularUrl : '';

    const sourceInput = bVal > 0.05 ? 'softSrc' : 'SourceGraphic';
    const preBlurXml = bVal > 0.05
      ? `<feGaussianBlur in="SourceGraphic" stdDeviation="${bVal.toFixed(2)}" result="softSrc" />`
      : '';

    let displacementXml;
    if (ca <= 0.1) {
      displacementXml = `
        <feDisplacementMap in="${sourceInput}" in2="dispMap" scale="${s}" xChannelSelector="R" yChannelSelector="G" result="refracted" />`;
    } else {
      const sR = s + ca * 2;
      const sG = s;
      const sB = Math.max(0, s - ca * 2);
      displacementXml = `
        <feDisplacementMap in="${sourceInput}" in2="dispMap" scale="${sR}" xChannelSelector="R" yChannelSelector="G" result="rawR" />
        <feColorMatrix in="rawR" type="matrix" values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0" result="chanR" />
        <feDisplacementMap in="${sourceInput}" in2="dispMap" scale="${sG}" xChannelSelector="R" yChannelSelector="G" result="rawG" />
        <feColorMatrix in="rawG" type="matrix" values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0" result="chanG" />
        <feDisplacementMap in="${sourceInput}" in2="dispMap" scale="${sB}" xChannelSelector="R" yChannelSelector="G" result="rawB" />
        <feColorMatrix in="rawB" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0" result="chanB" />
        <feBlend in="chanR" in2="chanG" mode="screen" result="rgMix" />
        <feBlend in="rgMix" in2="chanB" mode="screen" result="refracted" />`;
    }

    const gradeXml = `
      <feColorMatrix in="refracted" type="saturate" values="${saturate}" result="saturated" />
      <feComponentTransfer in="saturated" result="litGlass">
        <feFuncR type="linear" slope="${brightness}" />
        <feFuncG type="linear" slope="${brightness}" />
        <feFuncB type="linear" slope="${brightness}" />
      </feComponentTransfer>`;

    const specularXml = (specHref && specularOpacity > 0.01)
      ? `<feImage x="0" y="0" width="${w}" height="${h}" href="${specHref}" preserveAspectRatio="none" result="specMap" />
         <feBlend in="litGlass" in2="specMap" mode="screen" />`
      : '';

    return `
      <feImage x="0" y="0" width="${w}" height="${h}" href="${dispHref}" preserveAspectRatio="none" result="dispMap" />
      ${preBlurXml}
      ${displacementXml}
      ${gradeXml}
      ${specularXml}
    `;
  }

  /**
   * Standalone SVG Filter Data URL generator (compatible with standalone <glass-element> usage).
   */
  function getDisplacementFilter(opts) {
    const o = opts || {};
    const w = clampDim(o.width, 32);
    const h = clampDim(o.height, 24);
    const key = `${w}x${h}:${Math.round(o.radius || 14)}:${Math.round(o.depth || 14)}:${Math.round(o.strength || 54)}:${o.chromaticAberration ?? 2.5}:${o.blur ?? 0.6}`;
    if (filterCache.has(key)) {
      return filterCache.get(key);
    }

    const inner = buildFilterInnerXml(o);
    const svg = `<svg height="${h}" width="${w}" viewBox="0 0 ${w} ${h}" xmlns="${SVG_NS}"><defs><filter id="displace" color-interpolation-filters="sRGB" x="0%" y="0%" width="100%" height="100%">${inner}</filter></defs></svg>`;
    const url = 'data:image/svg+xml;utf8,' + encodeURIComponent(svg) + '#displace';

    trimCache(filterCache);
    filterCache.set(key, url);
    return url;
  }

  /**
   * Mounts or updates an inline <svg><defs><filter id="..."> inside either Light DOM or a ShadowRoot,
   * eliminating nested data-URI parsing bottlenecks and working inside scoped Shadow DOMs.
   */
  function ensureInlineFilter(containerRoot, filterId, opts) {
    if (!containerRoot) return null;
    const o = opts || {};
    const w = clampDim(o.width, 32);
    const h = clampDim(o.height, 24);

    let svgHost = containerRoot.querySelector('svg[data-locus-glass-defs="true"]');
    if (!svgHost) {
      svgHost = document.createElementNS(SVG_NS, 'svg');
      svgHost.setAttribute('data-locus-glass-defs', 'true');
      svgHost.setAttribute('aria-hidden', 'true');
      svgHost.style.cssText = 'position:fixed;width:0;height:0;overflow:hidden;pointer-events:none;left:-9999px;top:-9999px;';
      const defs = document.createElementNS(SVG_NS, 'defs');
      svgHost.appendChild(defs);
      containerRoot.appendChild(svgHost);
    }

    const defsEl = svgHost.querySelector('defs');
    let filterEl = defsEl.querySelector(`#${CSS.escape ? CSS.escape(filterId) : filterId}`);
    if (!filterEl) {
      filterEl = document.createElementNS(SVG_NS, 'filter');
      filterEl.setAttribute('id', filterId);
      filterEl.setAttribute('color-interpolation-filters', 'sRGB');
      filterEl.setAttribute('x', '0%');
      filterEl.setAttribute('y', '0%');
      filterEl.setAttribute('width', '100%');
      filterEl.setAttribute('height', '100%');
      defsEl.appendChild(filterEl);
    }

    const sig = `${w}x${h}:${Math.round(o.radius || 14)}:${Math.round(o.depth || 14)}:${Math.round(o.strength || 54)}:${o.chromaticAberration ?? 2.5}:${o.blur ?? 0.6}:${o.specularOpacity ?? 0.72}:${o.brightness ?? 1.04}:${o.saturate ?? 1.42}`;
    if (filterEl.getAttribute('data-sig') !== sig) {
      filterEl.setAttribute('data-sig', sig);
      filterEl.innerHTML = buildFilterInnerXml(o);
    }

    return `#${filterId}`;
  }

  window.DisplacementUtils = {
    getDisplacementMap: getDisplacementMap,
    getSpecularMap: getSpecularMap,
    getDisplacementFilter: getDisplacementFilter,
    ensureInlineFilter: ensureInlineFilter
  };
})(window, document);
