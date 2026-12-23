/**
 * Locus — No-auth stub.
 * Accounts and login gates were removed so every analysis feature works immediately
 * with local browser storage for saved zones, presets, and searches.
 */
(function (window) {
  'use strict';
  try {
    localStorage.removeItem('token');
    localStorage.removeItem('email');
    localStorage.removeItem('full_name');
    localStorage.removeItem('is_admin');
  } catch (e) {}

  window.Auth = {
    getFirstName: function () { return 'Guest'; },
    getToken: function () { return null; },
    getUser: function () { return null; },
    isAdmin: function () { return false; },
    setAuth: function () {},
    clearSessionKeys: function () {},
    clearAuth: function () {},
    renderNavAuth: function () {},
    toggleAccountMenu: function () {}
  };
})(window);
