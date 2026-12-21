/**
 * Locus — Authentication & Account Menu
 * First-name display, Appearance toggles (Dark mode & Liquid glass), Admin for admins only.
 */

(function (window) {
  'use strict';

  function safeGet(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }

  function safeSet(key, val) {
    try { window.localStorage.setItem(key, val); } catch (e) {}
  }

  function safeRemove(key) {
    try { window.localStorage.removeItem(key); } catch (e) {}
  }

  function getFirstName(fullName, email) {
    const cleaned = String(fullName || '').trim();
    if (cleaned) return cleaned.split(/\s+/)[0];
    const prefix = String(email || '').split('@')[0] || 'Account';
    const alpha = prefix.replace(/[0-9._-]+$/, '').replace(/[._-]+/g, ' ').trim();
    const base = alpha || prefix;
    return base.charAt(0).toUpperCase() + base.slice(1);
  }

  function getToken() { return safeGet('token'); }

  function getUser() {
    const token = getToken();
    if (!token) return null;
    const email = safeGet('email') || '';
    const fullName = safeGet('full_name') || '';
    return {
      email: email,
      fullName: fullName,
      firstName: getFirstName(fullName, email),
      isAdmin: safeGet('is_admin') === 'true'
    };
  }

  function isAdmin() { return safeGet('is_admin') === 'true'; }

  function setAuth(token, user) {
    if (!token) return;
    safeSet('token', token);
    if (user) {
      if (user.email) safeSet('email', user.email);
      if (user.full_name !== undefined && user.full_name !== null) safeSet('full_name', String(user.full_name));
      if (user.is_admin !== undefined) safeSet('is_admin', String(user.is_admin));
    }
    renderNavAuth();
  }

  function clearSessionKeys() {
    safeRemove('token');
    safeRemove('email');
    safeRemove('full_name');
    safeRemove('is_admin');
  }

  function clearAuth() {
    clearSessionKeys();
    renderNavAuth();
    window.location.href = 'index.html';
  }

  function closeAccountMenu(returnFocus) {
    const menu = document.getElementById('appleAccountMenu');
    if (!menu || !menu.classList.contains('open')) return;
    menu.classList.remove('open');
    const btn = menu.querySelector('.account-pill-btn');
    if (btn) {
      btn.setAttribute('aria-expanded', 'false');
      if (returnFocus) btn.focus();
    }
  }

  function renderNavAuth() {
    const user = getUser();
    const token = getToken();
    const container = document.getElementById('navAuthContainer');
    if (!container) return;

    if (token && user) {
      const rawEmail = user.email || 'Account';
      const rawDisplay = user.firstName || 'Account';
      const rawInitial = (rawDisplay.charAt(0) || 'U').toUpperCase();
      const isDark = window.Theme ? window.Theme.getCurrentTheme() === 'dark' : document.documentElement.classList.contains('dark-theme');
      const isGlass = window.Theme ? window.Theme.getLiquidGlass() : document.documentElement.classList.contains('liquid-glass');

      const email = DOM.escapeHtml(rawEmail);
      const displayName = DOM.escapeHtml(rawDisplay);
      const initial = DOM.escapeHtml(rawInitial);

      container.innerHTML = `
        <div class="apple-account-menu" id="appleAccountMenu">
          <button type="button" class="account-pill-btn" aria-haspopup="menu" aria-label="Account menu for ${displayName}" aria-expanded="false">
            <span class="account-avatar-circle">${initial}</span>
            <span class="account-pill-label" style="max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${displayName}</span>
            <svg class="account-chevron" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
          </button>
          <div class="account-dropdown-panel" id="accountDropdownPanel" role="menu">
            <div class="dropdown-header">
              <div class="dropdown-user-name">${displayName}</div>
              <div class="dropdown-user-email">${email}</div>
            </div>
            <div class="dropdown-divider"></div>
            <a href="dashboard.html" class="dropdown-item" role="menuitem">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>
              Dashboard
            </a>
            ${user.isAdmin ? `
              <a href="admin.html" class="dropdown-item" role="menuitem">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 3a14 14 0 0 0 0 18 14 14 0 0 0 0-18"/><path d="M3 12h18"/></svg>
                Admin
              </a>
            ` : ''}
            <div class="dropdown-divider"></div>
            <div class="dropdown-section-label">Appearance</div>
            <button
              type="button"
              class="locus-switch-row${isDark ? ' is-on' : ''}"
              id="darkModeSwitch"
              data-dark-switch
              role="menuitemcheckbox"
              aria-checked="${isDark}"
            >
              <span class="locus-switch-row-label">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>
                Dark mode
              </span>
              <span class="locus-switch-track" aria-hidden="true">
                <span class="locus-switch-thumb"></span>
              </span>
            </button>
            <button
              type="button"
              class="locus-switch-row${isGlass ? ' is-on' : ''}"
              id="liquidGlassSwitch"
              data-glass-switch
              role="menuitemcheckbox"
              aria-checked="${isGlass}"
            >
              <span class="locus-switch-row-label">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
                Liquid glass
              </span>
              <span class="locus-switch-track" aria-hidden="true">
                <span class="locus-switch-thumb"></span>
              </span>
            </button>
            <div class="dropdown-divider"></div>
            <button type="button" class="dropdown-item dropdown-signout" id="navSignOutBtn" role="menuitem">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
              Sign out
            </button>
          </div>
        </div>
      `;

      const pillBtn = container.querySelector('.account-pill-btn');
      if (pillBtn) pillBtn.addEventListener('click', toggleAccountMenu);
      const darkBtn = container.querySelector('#darkModeSwitch');
      if (darkBtn) {
        darkBtn.addEventListener('click', function (e) {
          e.stopPropagation();
          if (window.Theme) window.Theme.toggleTheme();
        });
      }
      const glassBtn = container.querySelector('#liquidGlassSwitch');
      if (glassBtn) {
        glassBtn.addEventListener('click', function (e) {
          e.stopPropagation();
          if (window.Theme) window.Theme.toggleLiquidGlass();
        });
      }
      const signOutBtn = container.querySelector('#navSignOutBtn');
      if (signOutBtn) signOutBtn.addEventListener('click', clearAuth);
    } else {
      container.innerHTML = `
        <div class="nav-auth-pair">
          <a href="login.html" class="nav-auth-link">Sign in</a>
          <a href="register.html" class="btn btn-primary btn-sm nav-signup-btn">Sign up</a>
        </div>
      `;
    }
  }

  function toggleAccountMenu(e) {
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }
    const menu = document.getElementById('appleAccountMenu');
    if (!menu) return;
    const isOpen = menu.classList.contains('open');
    menu.classList.toggle('open', !isOpen);
    const btn = menu.querySelector('.account-pill-btn');
    if (btn) btn.setAttribute('aria-expanded', String(!isOpen));
    if (!isOpen) {
      const firstItem = menu.querySelector('[role="menuitem"]');
      if (firstItem) firstItem.focus();
    }
  }

  document.addEventListener('click', function (e) {
    const menu = document.getElementById('appleAccountMenu');
    if (menu && menu.classList.contains('open') && !menu.contains(e.target)) {
      closeAccountMenu(false);
    }
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') closeAccountMenu(true);
  });

  document.addEventListener('DOMContentLoaded', renderNavAuth);

  window.Auth = {
    getFirstName: getFirstName,
    getToken: getToken,
    getUser: getUser,
    isAdmin: isAdmin,
    setAuth: setAuth,
    clearSessionKeys: clearSessionKeys,
    clearAuth: clearAuth,
    renderNavAuth: renderNavAuth,
    toggleAccountMenu: toggleAccountMenu
  };
})(window);
