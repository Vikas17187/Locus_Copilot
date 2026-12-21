/**
 * Locus — Theme & Surface Material Controller
 * Architectural Daylight Light Mode + Obsidian Dark Mode + Liquid Glass toggle.
 */

(function (window, document) {
  'use strict';

  function safeGet(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }

  function safeSet(key, val) {
    try { window.localStorage.setItem(key, val); } catch (e) {}
  }

  function triggerSmoothTransition() {
    const root = document.documentElement;
    root.classList.add('theme-transitioning');
    clearTimeout(triggerSmoothTransition._timer);
    triggerSmoothTransition._timer = setTimeout(function () {
      root.classList.remove('theme-transitioning');
    }, 280);
  }

  function getCurrentTheme() {
    return safeGet('theme') === 'light' ? 'light' : 'dark';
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
        detail: { theme: getCurrentTheme(), glass: getLiquidGlass() }
      }));
    });
  }

  function syncSwitches() {
    const isDark = getCurrentTheme() === 'dark';
    const isGlass = getLiquidGlass();

    document.querySelectorAll('[data-dark-switch], #darkModeSwitch').forEach(el => {
      el.setAttribute('aria-checked', String(isDark));
      el.classList.toggle('is-on', isDark);
    });
    document.querySelectorAll('[data-theme-toggle-btn]').forEach(btn => {
      const label = isDark ? 'Switch to light mode' : 'Switch to dark mode';
      btn.setAttribute('aria-label', label);
      btn.setAttribute('title', label);
    });
    document.querySelectorAll('[data-glass-switch], #liquidGlassSwitch').forEach(el => {
      el.setAttribute('aria-checked', String(isGlass));
      el.classList.toggle('is-on', isGlass);
    });
  }

  function applyTheme(theme, isExplicitUserAction = false) {
    const isDark = theme !== 'light';
    const effective = isDark ? 'dark' : 'light';

    if (isExplicitUserAction) {
      triggerSmoothTransition();
      safeSet('theme', effective);
    }

    document.documentElement.classList.toggle('dark-theme', isDark);
    document.body && document.body.classList.toggle('dark-theme', isDark);
    document.documentElement.setAttribute('data-theme', effective);

    syncSwitches();

    if (typeof window.onThemeChanged === 'function') {
      window.onThemeChanged(effective);
    }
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

  function toggleTheme() {
    applyTheme(getCurrentTheme() === 'dark' ? 'light' : 'dark', true);
  }

  function toggleLiquidGlass() {
    applyLiquidGlass(!getLiquidGlass(), true);
  }

  function initTheme() {
    applyTheme(getCurrentTheme(), false);
    applyLiquidGlass(getLiquidGlass(), false);
  }

  window.Theme = {
    getCurrentTheme: getCurrentTheme,
    getLiquidGlass: getLiquidGlass,
    applyTheme: applyTheme,
    applyLiquidGlass: applyLiquidGlass,
    syncSwitches: syncSwitches,
    toggleTheme: toggleTheme,
    toggleLiquidGlass: toggleLiquidGlass,
    initTheme: initTheme
  };

  window.toggleTheme = toggleTheme;
  window.toggleLiquidGlass = toggleLiquidGlass;
})(window, document);
