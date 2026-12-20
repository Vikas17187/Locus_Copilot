/**
 * LOCUS — Optical Liquid Glass Web Component & Layer Orchestrator
 * Combines inline GPU-accelerated Chromium SVG Snell's Law feDisplacementMap +
 * RGB chromatic dispersion + Fresnel specular rim mapping with multi-layer CSS rims
 * and automatic backdrop-blur fallback for Safari and Firefox.
 */

(function (window, document) {
  'use strict';

  let idCounter = 0;

  function detectSVGFilterSupport() {
    const testEl = document.createElement('div');
    testEl.style.backdropFilter = 'blur(1px)';
    if (!testEl.style.backdropFilter) {
      return false;
    }

    const ua = navigator.userAgent.toLowerCase();
    const isChromium = /chrome|chromium|crios|edg/.test(ua) && !/firefox|fxios/.test(ua);
    const isFirefox = /firefox|fxios/.test(ua);
    const isSafari = /safari/.test(ua) && !/chrome|chromium|crios|edg/.test(ua);

    if (isChromium) return true;
    if (isFirefox || isSafari) return false;

    try {
      testEl.style.backdropFilter = 'url(#test)';
      return testEl.style.backdropFilter.includes('url');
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
      this._filterId = `locus_ge_${++idCounter}`;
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
        'interactive',
        'specular'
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
    get radius() { return parseInt(this.getAttribute('radius'), 10) || 22; }
    get baseDepth() { return parseInt(this.getAttribute('depth'), 10) || 14; }
    get blur() {
      const val = parseFloat(this.getAttribute('blur'));
      return Number.isFinite(val) ? val : 0.7;
    }
    get strength() { return parseInt(this.getAttribute('strength'), 10) || 58; }
    get chromaticAberration() {
      const val = parseFloat(this.getAttribute('chromatic-aberration'));
      return Number.isFinite(val) ? val : 2.5;
    }
    get specularOpacity() {
      const val = parseFloat(this.getAttribute('specular'));
      return Number.isFinite(val) ? val : 0.82;
    }
    get debug() { return this.getAttribute('debug') === 'true'; }
    get backgroundColor() { return this.getAttribute('background-color'); }
    get autoSize() { return this.hasAttribute('auto-size'); }
    get isBlock() { return this.hasAttribute('block'); }
    get isInteractive() { return this.hasAttribute('interactive'); }
    get minWidth() { return parseInt(this.getAttribute('min-width'), 10) || 0; }
    get minHeight() { return parseInt(this.getAttribute('min-height'), 10) || 0; }

    get depth() {
      return this.clicked ? Math.min(28, Math.round(this.baseDepth * 1.25)) : this.baseDepth;
    }

    setupEventListeners() {
      const glassBox = this.shadowRoot.querySelector('.glass-box');
      if (!glassBox || !this.isInteractive) return;

      glassBox.addEventListener('pointermove', (e) => {
        if (!isGlassEnabled()) return;
        const rect = glassBox.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const px = (((e.clientX - rect.left) / rect.width) * 100).toFixed(1) + '%';
        const py = (((e.clientY - rect.top) / rect.height) * 100).toFixed(1) + '%';
        glassBox.style.setProperty('--lg-x', px);
        glassBox.style.setProperty('--lg-y', py);
      });

      glassBox.addEventListener('pointerdown', () => {
        this.clicked = true;
        this.updateStyles();
      });

      glassBox.addEventListener('pointerup', () => {
        if (this.clicked) {
          this.clicked = false;
          this.updateStyles();
        }
      });

      glassBox.addEventListener('pointerleave', () => {
        glassBox.style.setProperty('--lg-x', '28%');
        glassBox.style.setProperty('--lg-y', '18%');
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

      element.classList.toggle('is-liquid-active', glassOn);
      element.classList.toggle('is-dark-mode', dark);

      if (!glassOn) {
        element.style.backdropFilter = 'none';
        element.style.webkitBackdropFilter = 'none';
        element.style.background = '';
        element.style.border = '';
        element.style.boxShadow = '';
        return;
      }

      // Ultra-clear translucent optical glass body so underlying light passes & refracts vividly
      const glassBg = this.backgroundColor || (dark
        ? 'rgba(255, 255, 255, 0.055)'
        : 'rgba(255, 255, 255, 0.24)');

      element.style.background = glassBg;
      element.style.border = dark
        ? '1px solid rgba(255, 255, 255, 0.16)'
        : '1px solid rgba(255, 255, 255, 0.72)';
      element.style.boxShadow = dark
        ? '0 14px 36px rgba(0, 0, 0, 0.45), inset 0 1px 1px rgba(255, 255, 255, 0.34), inset 0 -1px 2px rgba(45, 212, 191, 0.18)'
        : '0 10px 28px rgba(17, 24, 39, 0.10), inset 0 1px 1px rgba(255, 255, 255, 0.90), inset 0 -1px 2px rgba(14, 116, 144, 0.14)';

      if (!this.hasSVGFilterSupport) {
        const fallback = `blur(16px) saturate(165%)`;
        element.style.backdropFilter = fallback;
        element.style.webkitBackdropFilter = fallback;
      } else {
        const wSnap = Math.max(40, Math.round(actualWidth / 4) * 4);
        const hSnap = Math.max(28, Math.round(actualHeight / 4) * 4);
        const cappedR = Math.min(this.radius, Math.floor(Math.min(wSnap, hSnap) / 2));

        const filterRef = utils.ensureInlineFilter(this.shadowRoot, this._filterId, {
          height: hSnap,
          width: wSnap,
          radius: cappedR,
          depth: this.depth,
          strength: this.strength,
          chromaticAberration: this.chromaticAberration,
          blur: this.blur,
          specularOpacity: this.specularOpacity,
          brightness: dark ? 1.08 : 1.04,
          saturate: 1.48
        });

        const filterChain = `url('${filterRef}')`;
        element.style.backdropFilter = filterChain;
        element.style.webkitBackdropFilter = filterChain;
      }
    }

    render() {
      const hostDisplay = this.isBlock ? 'block' : (this.autoSize ? 'inline-block' : 'block');
      const boxDisplay = this.isBlock ? 'block; width: 100%;' : (this.autoSize ? 'inline-block; width: fit-content;' : 'block;');
      const pressRule = this.isInteractive
        ? `.glass-box { cursor: pointer; } .glass-box:active { transform: scale(0.975); }`
        : `.glass-box { cursor: inherit; }`;

      this.shadowRoot.innerHTML = `
        <style>
          :host {
            display: ${hostDisplay};
          }
          .glass-box {
            --lg-x: 28%;
            --lg-y: 18%;
            display: ${boxDisplay}
            ${this.minWidth ? `min-width: ${this.minWidth}px;` : ''}
            ${this.minHeight ? `min-height: ${this.minHeight}px;` : ''}
            position: relative;
            overflow: hidden;
            transition: transform 0.14s cubic-bezier(0.22, 1, 0.36, 1), background-color 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
          }
          .glass-box.is-liquid-active::before {
            content: "";
            position: absolute;
            inset: 0;
            border-radius: inherit;
            pointer-events: none;
            background: radial-gradient(120% 90% at var(--lg-x) var(--lg-y), rgba(255, 255, 255, 0.28) 0%, rgba(255, 255, 255, 0.06) 34%, transparent 65%);
            mix-blend-mode: screen;
            z-index: 1;
          }
          .glass-box.is-liquid-active::after {
            content: "";
            position: absolute;
            inset: 0;
            border-radius: inherit;
            padding: 1.5px;
            pointer-events: none;
            background: linear-gradient(135deg, rgba(255, 255, 255, 0.65) 0%, rgba(255, 255, 255, 0.10) 42%, rgba(45, 212, 191, 0.32) 100%);
            -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
            -webkit-mask-composite: xor;
            mask-composite: exclude;
            z-index: 2;
          }
          ${pressRule}
          .content {
            position: relative;
            z-index: 3;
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

  GlassElement._svgFilterSupport = detectSVGFilterSupport();

  if (!customElements.get('glass-element')) {
    customElements.define('glass-element', GlassElement);
  }

  /**
   * Automatic Multi-Layer Optical Surface Orchestrator (LocusGlass)
   * Binds inline Snell's Law SVG filters + directional specular cursor glare onto
   * floating map capsules, cards, dialogs, dropdowns, and sticky navigation chrome.
   */
  const SURFACE_CONFIGS = [
    { selector: '.site-header, .locus-landing-header', radius: 0, depth: 10, blur: 1.0, strength: 44, ca: 2.0, spec: 0.55 },
    { selector: '.phone-tab-bar', radius: 0, depth: 10, blur: 1.0, strength: 44, ca: 2.0, spec: 0.55 },
    { selector: '.map-mode-bar', radius: 16, depth: 14, blur: 0.25, strength: 68, ca: 3.5, spec: 0.95 },
    { selector: '.cluster-legend-pill-bar', radius: 12, depth: 12, blur: 0.25, strength: 56, ca: 3.0, spec: 0.90 },
    { selector: '.compare-tray', radius: 16, depth: 14, blur: 0.5, strength: 60, ca: 3.0, spec: 0.90 },
    { selector: '.map-status-overlay', radius: 8, depth: 10, blur: 0.25, strength: 48, ca: 2.5, spec: 0.85 },
    { selector: '.account-dropdown-panel', radius: 12, depth: 12, blur: 0.8, strength: 52, ca: 2.5, spec: 0.85 },
    { selector: '.modal-dialog', radius: 16, depth: 18, blur: 1.0, strength: 54, ca: 2.5, spec: 0.82 },
    { selector: '.locus-feature-card', radius: 16, depth: 20, blur: 0.4, strength: 64, ca: 3.0, spec: 0.92 },
    { selector: '.auth-card, .form-card, .info-card, .section-card, .profile-banner, .pillar-card, .pipeline-item, .author-card, .stat-card, .table-card, .policy-section, .terms-section, .google-intel-card', radius: 14, depth: 16, blur: 0.6, strength: 52, ca: 2.5, spec: 0.82 }
  ];

  const trackedElements = new Map();
  let observer = null;

  function assignFilterId(el) {
    if (!el.dataset.locusGlassId) {
      el.dataset.locusGlassId = `locus_opt_${++idCounter}`;
    }
    return el.dataset.locusGlassId;
  }

  function applySurfaceFilter(el, cfg) {
    const glassOn = isGlassEnabled();
    el.classList.toggle('locus-glass-optics', glassOn);

    if (!glassOn) {
      el.style.backdropFilter = '';
      el.style.webkitBackdropFilter = '';
      return;
    }

    if (!GlassElement._svgFilterSupport || !window.DisplacementUtils) {
      return;
    }

    const rect = el.getBoundingClientRect();
    if (rect.width < 28 || rect.height < 22) return;

    const w = Math.max(40, Math.round(rect.width / 4) * 4);
    const h = Math.max(24, Math.round(rect.height / 4) * 4);
    const computedRadius = cfg.radius === 0 ? 0 : parseFloat(window.getComputedStyle(el).borderTopLeftRadius);
    const radius = Number.isFinite(computedRadius) ? Math.round(computedRadius) : cfg.radius;

    const filterId = assignFilterId(el);
    const dark = isDarkTheme();

    const filterRef = window.DisplacementUtils.ensureInlineFilter(document.body, filterId, {
      height: h,
      width: w,
      radius: radius,
      depth: cfg.depth,
      strength: cfg.strength,
      chromaticAberration: cfg.ca,
      blur: cfg.blur,
      specularOpacity: cfg.spec,
      brightness: dark ? 1.08 : 1.04,
      saturate: 1.45
    });

    if (filterRef) {
      const chain = `url('${filterRef}')`;
      el.style.backdropFilter = chain;
      el.style.webkitBackdropFilter = chain;
    }
  }

  function attachSpecularTracking(el) {
    if (el.dataset.locusSpecBound) return;
    el.dataset.locusSpecBound = '1';

    el.addEventListener('pointermove', (e) => {
      if (!isGlassEnabled()) return;
      const rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      el.style.setProperty('--lg-x', (((e.clientX - rect.left) / rect.width) * 100).toFixed(1) + '%');
      el.style.setProperty('--lg-y', (((e.clientY - rect.top) / rect.height) * 100).toFixed(1) + '%');
    });

    el.addEventListener('pointerleave', () => {
      el.style.setProperty('--lg-x', '24%');
      el.style.setProperty('--lg-y', '16%');
    });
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
          attachSpecularTracking(el);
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
