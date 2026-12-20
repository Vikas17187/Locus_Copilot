/**
 * Locus — Surface Material Controller (Single Dark System + Liquid Glass toggle)
 */

(function (window, document) {
  'use strict';

  function safeGet(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (e) {
      return null;
    }
  }

  function safeSet(key, val) {
    try {
      window.localStorage.setItem(key, val);
    } catch (e) {
      // Ignore restricted storage
    }
  }

  function getCurrentTheme() {
    return 'dark';
  }

  function getLiquidGlass() {
    return safeGet('liquidGlass') !== 'off';
  }

  let emitQueued = false;
  function emitSurfaceChange() {
    if (emitQueued) return;
    emitQueued = true;
    queueMicrotask(function () {
      emitQueued = false;
      document.dispatchEvent(new CustomEvent('locus:surface-change', {
        detail: { theme: 'dark', glass: getLiquidGlass() }
      }));
    });
  }

  function syncSwitches() {
    const isGlass = getLiquidGlass();
    document.querySelectorAll('[data-glass-switch], #liquidGlassSwitch').forEach(el => {
      el.setAttribute('aria-checked', String(isGlass));
      el.classList.toggle('is-on', isGlass);
    });
  }

  function applyTheme() {
    document.documentElement.classList.add('dark-theme');
    document.body && document.body.classList.add('dark-theme');
    document.documentElement.setAttribute('data-theme', 'dark');
    syncSwitches();
    emitSurfaceChange();
  }

  function applyLiquidGlass(enabled, isExplicitUserAction = false) {
    const isOn = Boolean(enabled);
    if (isExplicitUserAction) {
      safeSet('liquidGlass', isOn ? 'on' : 'off');
    }
    document.documentElement.classList.toggle('liquid-glass', isOn);
    document.body && document.body.classList.toggle('liquid-glass', isOn);
    document.documentElement.setAttribute('data-glass', isOn ? 'on' : 'off');
    syncSwitches();
    if (typeof window.onLiquidGlassChanged === 'function') {
      window.onLiquidGlassChanged(isOn);
    }
    emitSurfaceChange();
  }

  function toggleLiquidGlass() {
    applyLiquidGlass(!getLiquidGlass(), true);
  }

  function initTheme() {
    applyTheme();
    applyLiquidGlass(getLiquidGlass(), false);
  }

  window.Theme = {
    getCurrentTheme: getCurrentTheme,
    getLiquidGlass: getLiquidGlass,
    applyTheme: applyTheme,
    applyLiquidGlass: applyLiquidGlass,
    syncSwitches: syncSwitches,
    toggleLiquidGlass: toggleLiquidGlass,
    initTheme: initTheme
  };

  window.toggleLiquidGlass = toggleLiquidGlass;
})(window, document);
