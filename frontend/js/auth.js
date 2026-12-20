/**
 * LOCUS — Authentication & Navigation Session State
 * Safe storage access | Pre-escape initial extraction | Keyboard-accessible account menu
 */

(function (window) {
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

  function safeRemove(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (e) {
      // Ignore restricted storage
    }
  }

  function getToken() {
    return safeGet('token');
  }

  function getUser() {
    const token = getToken();
    if (!token) return null;
    return {
      email: safeGet('email') || '',
      isAdmin: safeGet('is_admin') === 'true'
    };
  }

  function isAdmin() {
    return safeGet('is_admin') === 'true';
  }

  function setAuth(token, user) {
    if (!token) return;
    safeSet('token', token);
    if (user) {
      if (user.email) safeSet('email', user.email);
      if (user.is_admin !== undefined) safeSet('is_admin', String(user.is_admin));
    }
    renderNavAuth();
  }

  function clearAuth() {
    safeRemove('token');
    safeRemove('email');
    safeRemove('is_admin');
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

    const adminNavItem = document.getElementById('navAdminItem');
    if (adminNavItem) {
      adminNavItem.style.display = (user && user.isAdmin) ? '' : 'none';
    }

    const container = document.getElementById('navAuthContainer');
    if (!container) return;

    if (token && user) {
      const rawEmail = user.email || 'user@locus';
      const rawShort = rawEmail.split('@')[0] || 'Account';
      const rawInitial = (rawShort.charAt(0) || 'U').toUpperCase();

      const email = DOM.escapeHtml(rawEmail);
      const shortName = DOM.escapeHtml(rawShort);
      const initial = DOM.escapeHtml(rawInitial);

      container.innerHTML = `
        <div class="apple-account-menu" id="appleAccountMenu">
          <button type="button" class="account-pill-btn" aria-haspopup="menu" aria-label="Account menu for ${email}" aria-expanded="false">
            <span class="account-avatar-circle">${initial}</span>
            <span class="account-pill-label" style="max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${shortName}</span>
            <svg class="account-chevron" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
          </button>
          <div class="account-dropdown-panel" id="accountDropdownPanel" role="menu">
            <div class="dropdown-header">
              <div class="dropdown-user-name">${shortName}</div>
              <div class="dropdown-user-email">${email}</div>
            </div>
            <div class="dropdown-divider"></div>
            <a href="dashboard.html" class="dropdown-item" role="menuitem">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>
              Dashboard
            </a>
            ${user.isAdmin ? `
              <a href="admin.html" class="dropdown-item" role="menuitem">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 3a14 14 0 0 0 0 18 14 14 0 0 0 0-18"/><path d="M3 12h18"/></svg>
                Admin
              </a>
            ` : ''}
            <div class="dropdown-divider"></div>
            <button type="button" class="dropdown-item dropdown-signout" id="navSignOutBtn" role="menuitem">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
              Sign out
            </button>
          </div>
        </div>
      `;

      const pillBtn = container.querySelector('.account-pill-btn');
      if (pillBtn) pillBtn.addEventListener('click', toggleAccountMenu);
      const signOutBtn = container.querySelector('#navSignOutBtn');
      if (signOutBtn) signOutBtn.addEventListener('click', clearAuth);
    } else {
      const authMode = container.getAttribute('data-auth-mode');
      if (authMode === 'minimal') {
        container.innerHTML = `
          <div class="nav-auth-pair">
            <a href="login.html" class="nav-auth-link">Sign in</a>
            <a href="register.html" class="btn btn-primary btn-sm nav-signup-btn">Sign up</a>
          </div>
        `;
      } else {
        container.innerHTML = `
          <a href="login.html" class="nav-auth-link">Sign in</a>
        `;
      }
    }

    if (window.LocusGlass && typeof window.LocusGlass.refresh === 'function') {
      window.LocusGlass.refresh();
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
    if (e.key === 'Escape') {
      closeAccountMenu(true);
    }
  });

  document.addEventListener('DOMContentLoaded', renderNavAuth);

  window.Auth = {
    getToken: getToken,
    getUser: getUser,
    isAdmin: isAdmin,
    setAuth: setAuth,
    clearAuth: clearAuth,
    renderNavAuth: renderNavAuth,
    toggleAccountMenu: toggleAccountMenu
  };
})(window);
