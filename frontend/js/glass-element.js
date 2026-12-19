/**
 * LOCUS — Liquid Glass Web Component & Optical Surface Engine
 * Uses Chromium SVG feDisplacementMap backdrop refraction via DisplacementUtils,
 * automatically synced with Light/Dark theme and Liquid Glass matte toggles,
 * with clean backdrop-blur fallback for Safari and Firefox.
 */

(function (window, document) {
  'use strict';

  function detectSVGFilterSupport() {
    const testElement = document.createElement('div');
    testElement.style.backdropFilter = 'blur(1px)';
    if (!testElement.style.backdropFilter) {
      return false;
    }

    const ua = navigator.userAgent.toLowerCase();
    const isChrome = /chrome|chromium|crios|edg/.test(ua) && !/firefox|fxios/.test(ua);
    const isFirefox = /firefox|fxios/.test(ua);
    const isSafari = /safari/.test(ua) && !/chrome|chromium|crios|edg/.test(ua);

    if (isChrome) return true;
    if (isFirefox || isSafari) return false;

    try {
      testElement.style.backdropFilter = 'url(#test)';
      return testElement.style.backdropFilter.includes('url');
    } catch (e) {
      return false;
    }
  }

  function isGlassEnabled() {
    return document.documentElement.classList.contains('liquid-glass');
  }

  function isDarkTheme() {
    return document.documentElement.classList.contains('dark-theme');
  }

  class GlassElement extends HTMLElement {
    constructor() {
      super();
      this.clicked = false;
      this.attachShadow({ mode: 'open' });
    }

    get hasSVGFilterSupport() {
      return GlassElement._svgFilterSupport;
    }

    static get observedAttributes() {
      return [
        'width',
        'height',
        'radius',
        'depth',
        'blur',
        'strength',
        'chromatic-aberration',
        'debug',
        'background-color',
        'responsive',
        'base-width',
        'base-height',
        'auto-size',
        'min-width',
        'min-height',
        'block',
        'interactive'
      ];
    }

    connectedCallback() {
      this.render();
      this.setupEventListeners();
      this.setupResponsive();

      this._surfaceHandler = () => this.updateStyles();
      document.addEventListener('locus:surface-change', this._surfaceHandler);

      if (this.autoSize || this.isBlock) {
        this.setupAutoSizeObserver();
      }
    }

    disconnectedCallback() {
      if (this._surfaceHandler) {
        document.removeEventListener('locus:surface-change', this._surfaceHandler);
      }
      if (this._mutationObserver) {
        this._mutationObserver.disconnect();
      }
      if (this._resizeObserver) {
        this._resizeObserver.disconnect();
      }
      if (this._resizeHandler) {
        window.removeEventListener('resize', this._resizeHandler);
      }
      if (this._mouseupHandler) {
        document.removeEventListener('mouseup', this._mouseupHandler);
      }
    }

    setupAutoSizeObserver() {
      this._mutationObserver = new MutationObserver(() => {
        requestAnimationFrame(() => this.updateStyles());
      });
      this._mutationObserver.observe(this, {
        childList: true,
        subtree: true,
        characterData: true
      });

      if (window.ResizeObserver) {
        this._resizeObserver = new ResizeObserver(() => {
          this.updateStyles();
        });
        const box = this.shadowRoot.querySelector('.glass-box');
        if (box) this._resizeObserver.observe(box);
      }
    }

    setupResponsive() {
      if (this.hasAttribute('responsive')) {
        this.updateResponsiveSize();
        this._resizeHandler = () => this.updateResponsiveSize();
        window.addEventListener('resize', this._resizeHandler);
      }
    }

    updateResponsiveSize() {
      const baseWidth = parseInt(this.getAttribute('base-width') || this.getAttribute('width'), 10) || 200;
      const baseHeight = parseInt(this.getAttribute('base-height') || this.getAttribute('height'), 10) || 200;
      const viewport = window.innerWidth;

      let scale = 1;
      if (viewport < 480) scale = 0.6;
      else if (viewport < 768) scale = 0.8;
      else if (viewport < 1024) scale = 0.9;

      const newWidth = Math.round(baseWidth * scale);
      const newHeight = Math.round(baseHeight * scale);

      if (newWidth !== this.width || newHeight !== this.height) {
        this.setAttribute('width', newWidth);
        this.setAttribute('height', newHeight);
      }
    }

    attributeChangedCallback() {
      if (this.shadowRoot && this.isConnected) {
        this.render();
      }
    }

    get width() { return parseInt(this.getAttribute('width'), 10) || 200; }
    get height() { return parseInt(this.getAttribute('height'), 10) || 200; }
    get radius() { return parseInt(this.getAttribute('radius'), 10) || 12; }
    get baseDepth() { return parseInt(this.getAttribute('depth'), 10) || 7; }
    get blur() { return parseInt(this.getAttribute('blur'), 10) || 6; }
    get strength() { return parseInt(this.getAttribute('strength'), 10) || 36; }
    get chromaticAberration() { return parseInt(this.getAttribute('chromatic-aberration'), 10) || 0; }
    get debug() { return this.getAttribute('debug') === 'true'; }
    get backgroundColor() { return this.getAttribute('background-color'); }
    get autoSize() { return this.hasAttribute('auto-size'); }
    get isBlock() { return this.hasAttribute('block'); }
    get isInteractive() { return this.hasAttribute('interactive'); }
    get minWidth() { return parseInt(this.getAttribute('min-width'), 10) || 0; }
    get minHeight() { return parseInt(this.getAttribute('min-height'), 10) || 0; }

    get depth() {
      return this.baseDepth / (this.clicked ? 0.72 : 1);
    }

    setupEventListeners() {
      const glassBox = this.shadowRoot.querySelector('.glass-box');
      if (!glassBox || !this.isInteractive) return;

      glassBox.addEventListener('mousedown', () => {
        this.clicked = true;
        this.updateStyles();
      });

      glassBox.addEventListener('mouseup', () => {
        this.clicked = false;
        this.updateStyles();
      });

      glassBox.addEventListener('mouseleave', () => {
        if (this.clicked) {
          this.clicked = false;
          this.updateStyles();
        }
      });

      this._mouseupHandler = () => {
        if (this.clicked) {
          this.clicked = false;
          this.updateStyles();
        }
      };
      document.addEventListener('mouseup', this._mouseupHandler);
    }

    updateStyles() {
      const glassBox = this.shadowRoot && this.shadowRoot.querySelector('.glass-box');
      if (glassBox) {
        this.applyDynamicStyles(glassBox);
      }
    }

    applyDynamicStyles(element) {
      const utils = window.DisplacementUtils;
      if (!utils) return;

      const glassOn = isGlassEnabled();
      const dark = isDarkTheme();
      const radiusPx = `${this.radius}px`;
      element.style.borderRadius = radiusPx;

      let actualWidth = this.width;
      let actualHeight = this.height;

      if (this.autoSize || this.isBlock) {
        const rect = element.getBoundingClientRect();
        actualWidth = Math.ceil(rect.width);
        actualHeight = Math.ceil(rect.height);

        if (actualWidth === 0 || actualHeight === 0) {
          return;
        }

        actualWidth = Math.max(actualWidth, this.minWidth, 40);
        actualHeight = Math.max(actualHeight, this.minHeight, 28);
      } else {
        element.style.height = `${actualHeight}px`;
        element.style.width = `${actualWidth}px`;
      }

      const defaultGlassBg = dark ? 'rgba(16, 20, 28, 0.66)' : 'rgba(255, 255, 255, 0.72)';
      const defaultMatteBg = dark ? '#0F131A' : '#FFFFFF';
      const activeBg = this.backgroundColor || (glassOn ? defaultGlassBg : defaultMatteBg);

      if (this.debug) {
        const mapUrl = utils.getDisplacementMap({
          height: actualHeight,
          width: actualWidth,
          radius: Math.min(this.radius, Math.floor(Math.min(actualWidth, actualHeight) / 2)),
          depth: this.depth
        });
        element.style.background = `url("${mapUrl}")`;
        element.style.backdropFilter = 'none';
        element.style.webkitBackdropFilter = 'none';
        element.style.boxShadow = 'none';
        element.style.border = '1px solid var(--color-border)';
        return;
      }

      if (!glassOn) {
        // Matte surface state when Liquid Glass switch is turned OFF
        element.style.backdropFilter = 'none';
        element.style.webkitBackdropFilter = 'none';
        element.style.background = this.backgroundColor || defaultMatteBg;
        element.style.border = '1px solid var(--color-border)';
        element.style.boxShadow = 'var(--shadow-sm)';
        return;
      }

      element.style.background = activeBg;
      element.style.border = `1px solid ${dark ? 'rgba(238, 240, 245, 0.12)' : 'rgba(255, 255, 255, 0.78)'}`;
      element.style.boxShadow = dark
        ? '0 8px 24px rgba(0, 0, 0, 0.48), inset 0 1px 0 rgba(238, 240, 245, 0.10)'
        : '0 6px 20px rgba(17, 24, 39, 0.08), inset 0 1px 0 rgba(255, 255, 255, 0.85)';

      if (!this.hasSVGFilterSupport) {
        const fallbackBlur = `blur(${Math.max(8, this.blur * 2)}px) saturate(150%)`;
        element.style.backdropFilter = fallbackBlur;
        element.style.webkitBackdropFilter = fallbackBlur;
      } else {
        const wSnap = Math.max(40, Math.round(actualWidth / 4) * 4);
        const hSnap = Math.max(28, Math.round(actualHeight / 4) * 4);
        const cappedR = Math.min(this.radius, Math.floor(Math.min(wSnap, hSnap) / 2));
        const filterUrl = utils.getDisplacementFilter({
          height: hSnap,
          width: wSnap,
          radius: cappedR,
          depth: this.depth,
          strength: this.strength,
          chromaticAberration: this.chromaticAberration
        });
        const bright = dark ? 'brightness(1.03)' : 'brightness(1.04)';
        const filterChain = `blur(${Math.max(1, Math.round(this.blur / 2))}px) url('${filterUrl}') blur(${this.blur}px) ${bright} saturate(1.25)`;
        element.style.backdropFilter = filterChain;
        element.style.webkitBackdropFilter = filterChain;
      }
    }

    render() {
      const hostDisplay = this.isBlock ? 'block' : (this.autoSize ? 'inline-block' : 'block');
      const boxDisplay = this.isBlock ? 'block; width: 100%;' : (this.autoSize ? 'inline-block; width: fit-content;' : 'block;');
      const pressRule = this.isInteractive
        ? `.glass-box { cursor: pointer; } .glass-box:active { transform: scale(0.98); }`
        : `.glass-box { cursor: inherit; }`;

      this.shadowRoot.innerHTML = `
        <style>
          :host {
            display: ${hostDisplay};
          }
          .glass-box {
            display: ${boxDisplay}
            ${this.minWidth ? `min-width: ${this.minWidth}px;` : ''}
            ${this.minHeight ? `min-height: ${this.minHeight}px;` : ''}
            position: relative;
            transition: transform 0.14s cubic-bezier(0.22, 1, 0.36, 1), background-color 0.22s ease, border-color 0.22s ease;
          }
          ${pressRule}
          .content {
            ${(this.autoSize || this.isBlock) ? 'width: 100%;' : 'width: 100%; height: 100%;'}
            display: var(--glass-content-display, flex);
            align-items: var(--glass-content-align, center);
            justify-content: var(--glass-content-justify, center);
            color: inherit;
            font-family: inherit;
            padding: var(--glass-padding, 0);
          }
        </style>
        <div class="glass-box">
          <div class="content">
            <slot></slot>
          </div>
        </div>
      `;

      const glassBox = this.shadowRoot.querySelector('.glass-box');
      if (this.autoSize || this.isBlock) {
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            this.applyDynamicStyles(glassBox);
          });
        });
      } else {
        this.applyDynamicStyles(glassBox);
      }
    }
  }

  // Detect SVG backdrop-filter capability eagerly so LocusGlass works even without <glass-element> in initial DOM
  GlassElement._svgFilterSupport = detectSVGFilterSupport();

  if (!customElements.get('glass-element')) {
    customElements.define('glass-element', GlassElement);
  }

  /**
   * Automatic Optical Surface Controller (LocusGlass)
   * Binds dynamic SVG feDisplacementMap edge refraction in Chromium onto floating map docks,
   * dialogs, auth surfaces, switches, and workspace cards whenever Liquid Glass is enabled.
   */
  const SURFACE_CONFIGS = [
    { selector: '.map-mode-bar', radius: 16, depth: 7, blur: 6, strength: 36, ca: 1 },
    { selector: '.cluster-legend-pill-bar', radius: 12, depth: 6, blur: 6, strength: 30, ca: 1 },
    { selector: '.compare-tray', radius: 16, depth: 7, blur: 8, strength: 32, ca: 1 },
    { selector: '.map-status-overlay', radius: 8, depth: 5, blur: 6, strength: 24, ca: 0 },
    { selector: '.account-dropdown-panel', radius: 12, depth: 6, blur: 8, strength: 26, ca: 1 },
    { selector: '.modal-dialog', radius: 16, depth: 7, blur: 10, strength: 24, ca: 0 },
    { selector: '.locus-feature-card', radius: 16, depth: 7, blur: 8, strength: 26, ca: 1 },
    { selector: '.auth-card, .form-card, .info-card, .section-card, .profile-banner, .pillar-card, .pipeline-item, .author-card, .stat-card, .table-card, .policy-section, .terms-section, .google-intel-card', radius: 14, depth: 6, blur: 8, strength: 22, ca: 0 }
  ];

  const trackedElements = new Map();
  let observer = null;

  function applySurfaceFilter(el, cfg) {
    if (!GlassElement._svgFilterSupport || !window.DisplacementUtils) return;

    if (!isGlassEnabled()) {
      el.style.backdropFilter = '';
      el.style.webkitBackdropFilter = '';
      return;
    }

    const rect = el.getBoundingClientRect();
    if (rect.width < 28 || rect.height < 22) return;

    // Snap dimensions to 4px grid to prevent redundant SVG rebuilds
    const w = Math.max(40, Math.round(rect.width / 4) * 4);
    const h = Math.max(24, Math.round(rect.height / 4) * 4);

    const computedRadius = parseFloat(window.getComputedStyle(el).borderTopLeftRadius);
    const radius = Number.isFinite(computedRadius) ? Math.round(computedRadius) : cfg.radius;

    const filterUrl = window.DisplacementUtils.getDisplacementFilter({
      height: h,
      width: w,
      radius: radius,
      depth: cfg.depth,
      strength: cfg.strength,
      chromaticAberration: cfg.ca
    });

    const dark = isDarkTheme();
    const bright = dark ? 'brightness(1.03)' : 'brightness(1.04)';
    const chain = `blur(${Math.max(1, Math.round(cfg.blur / 2))}px) url('${filterUrl}') blur(${cfg.blur}px) ${bright} saturate(1.22)`;

    el.style.backdropFilter = chain;
    el.style.webkitBackdropFilter = chain;
  }

  function refreshAllSurfaces() {
    trackedElements.forEach((cfg, el) => {
      if (!el.isConnected) {
        if (observer) observer.unobserve(el);
        trackedElements.delete(el);
        return;
      }
      applySurfaceFilter(el, cfg);
    });
  }

  function bindSurfaces() {
    if (!observer && window.ResizeObserver) {
      observer = new ResizeObserver((entries) => {
        entries.forEach((entry) => {
          const cfg = trackedElements.get(entry.target);
          if (cfg) applySurfaceFilter(entry.target, cfg);
        });
      });
    }

    SURFACE_CONFIGS.forEach((cfg) => {
      document.querySelectorAll(cfg.selector).forEach((el) => {
        if (!trackedElements.has(el)) {
          trackedElements.set(el, cfg);
          if (observer) observer.observe(el);
        }
        applySurfaceFilter(el, cfg);
      });
    });
  }

  document.addEventListener('locus:surface-change', refreshAllSurfaces);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bindSurfaces);
  } else {
    bindSurfaces();
  }

  window.GlassElement = GlassElement;
  window.LocusGlass = {
    refresh: bindSurfaces,
    recompute: refreshAllSurfaces
  };
})(window, document);
