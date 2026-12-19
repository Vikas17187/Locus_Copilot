/**
 * LOCUS — Optical Liquid Glass Displacement Map & SVG Filter Utilities
 * Builds perimeter-refractive feDisplacementMap SVG filters (neutral #808080 center
 * preserves crisp text legibility while bending light along rounded glass bevels).
 */

(function (window) {
  'use strict';

  const filterCache = new Map();
  const MAX_CACHE_ENTRIES = 72;

  function clampDimension(val, min) {
    const num = Math.round(Number(val) || min);
    return Math.max(min, num);
  }

  /**
   * Generate the SVG displacement map data URL matching element bounds and corner radius.
   */
  function getDisplacementMap({ height, width, radius, depth }) {
    const w = clampDimension(width, 24);
    const h = clampDimension(height, 20);
    const maxR = Math.floor(Math.min(w, h) / 2);
    const r = Math.min(Math.max(0, Math.round(Number(radius) || 0)), maxR);
    const d = Math.max(1, Math.min(Math.round(Number(depth) || 6), Math.floor(Math.min(w, h) / 3)));

    const y1 = Math.ceil((r / h) * 15);
    const y2 = Math.floor(100 - (r / h) * 15);
    const x1 = Math.ceil((r / w) * 15);
    const x2 = Math.floor(100 - (r / w) * 15);

    const innerW = Math.max(4, w - 2 * d);
    const innerH = Math.max(4, h - 2 * d);

    const svg = `<svg height="${h}" width="${w}" viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg">
      <style>.mix { mix-blend-mode: screen; }</style>
      <defs>
        <linearGradient id="Y" x1="0" x2="0" y1="${y1}%" y2="${y2}%">
          <stop offset="0%" stop-color="#0F0" />
          <stop offset="100%" stop-color="#000" />
        </linearGradient>
        <linearGradient id="X" x1="${x1}%" x2="${x2}%" y1="0" y2="0">
          <stop offset="0%" stop-color="#F00" />
          <stop offset="100%" stop-color="#000" />
        </linearGradient>
      </defs>
      <rect x="0" y="0" height="${h}" width="${w}" fill="#808080" />
      <g filter="blur(2px)">
        <rect x="0" y="0" height="${h}" width="${w}" fill="#000080" />
        <rect x="0" y="0" height="${h}" width="${w}" fill="url(#Y)" class="mix" />
        <rect x="0" y="0" height="${h}" width="${w}" fill="url(#X)" class="mix" />
        <rect x="${d}" y="${d}" height="${innerH}" width="${innerW}" fill="#808080" rx="${r}" ry="${r}" filter="blur(${d}px)" />
      </g>
    </svg>`;

    return 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
  }

  /**
   * Generate the SVG feDisplacementMap filter data URL (+ optional subtle chromatic aberration).
   */
  function getDisplacementFilter({
    height,
    width,
    radius = 12,
    depth = 7,
    strength = 36,
    chromaticAberration = 1
  }) {
    const w = clampDimension(width, 24);
    const h = clampDimension(height, 20);
    const r = Math.max(0, Math.round(Number(radius) || 0));
    const d = Math.max(1, Math.round(Number(depth) || 6));
    const s = Math.max(0, Math.round(Number(strength) || 0));
    const ca = Math.max(0, Number(chromaticAberration) || 0);

    const cacheKey = `${w}x${h}:${r}:${d}:${s}:${ca}`;
    if (filterCache.has(cacheKey)) {
      return filterCache.get(cacheKey);
    }

    const displacementMapUrl = getDisplacementMap({ height: h, width: w, radius: r, depth: d });

    let filterBody;
    if (ca <= 0) {
      filterBody = `
        <feImage x="0" y="0" height="${h}" width="${w}" href="${displacementMapUrl}" result="displacementMap" />
        <feDisplacementMap
          transform-origin="center"
          in="SourceGraphic"
          in2="displacementMap"
          scale="${s}"
          xChannelSelector="R"
          yChannelSelector="G"
        />`;
    } else {
      filterBody = `
        <feImage x="0" y="0" height="${h}" width="${w}" href="${displacementMapUrl}" result="displacementMap" />
        <feDisplacementMap
          transform-origin="center"
          in="SourceGraphic"
          in2="displacementMap"
          scale="${s + ca * 2}"
          xChannelSelector="R"
          yChannelSelector="G"
        />
        <feColorMatrix type="matrix"
          values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0"
          result="displacedR" />
        <feDisplacementMap
          in="SourceGraphic"
          in2="displacementMap"
          scale="${s + ca}"
          xChannelSelector="R"
          yChannelSelector="G"
        />
        <feColorMatrix type="matrix"
          values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0"
          result="displacedG" />
        <feDisplacementMap
          in="SourceGraphic"
          in2="displacementMap"
          scale="${s}"
          xChannelSelector="R"
          yChannelSelector="G"
        />
        <feColorMatrix type="matrix"
          values="0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0"
          result="displacedB" />
        <feBlend in="displacedR" in2="displacedG" mode="screen" />
        <feBlend in2="displacedB" mode="screen" />`;
    }

    const svg = `<svg height="${h}" width="${w}" viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <filter id="displace" color-interpolation-filters="sRGB">
          ${filterBody}
        </filter>
      </defs>
    </svg>`;

    const filterUrl = 'data:image/svg+xml;utf8,' + encodeURIComponent(svg) + '#displace';

    if (filterCache.size >= MAX_CACHE_ENTRIES) {
      const firstKey = filterCache.keys().next().value;
      filterCache.delete(firstKey);
    }
    filterCache.set(cacheKey, filterUrl);
    return filterUrl;
  }

  window.DisplacementUtils = {
    getDisplacementMap: getDisplacementMap,
    getDisplacementFilter: getDisplacementFilter
  };
})(window);
