/**
 * LOCUS — API Client
 * Preserves host on localhost/127.0.0.1 | Safe storage access | Bearer Auth
 */

(function (window) {
  'use strict';

  function safeGetStorage(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (e) {
      return null;
    }
  }

  function safeRemoveStorage(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (e) {
      // Ignore restricted storage contexts
    }
  }

  function getApiBase() {
    const host = window.location.hostname;
    const isLocal = host === 'localhost' || host === '127.0.0.1';
    if (isLocal && window.location.port !== '8000') {
      return `${window.location.protocol}//${host}:8000/api`;
    }
    return '/api';
  }

  async function apiFetch(endpoint, options = {}) {
    const base = getApiBase();
    const url = endpoint.startsWith('http') ? endpoint : `${base}${endpoint.startsWith('/') ? '' : '/'}${endpoint}`;

    const headers = {
      'Content-Type': 'application/json',
      ...(options.headers || {})
    };

    const token = safeGetStorage('token');
    if (token && !headers['Authorization']) {
      headers['Authorization'] = `Bearer ${token}`;
    }

    const config = {
      ...options,
      headers: headers
    };

    if (config.body && typeof config.body === 'object' && !(config.body instanceof FormData)) {
      config.body = JSON.stringify(config.body);
    }

    try {
      const response = await fetch(url, config);

      if (response.status === 401 && token) {
        safeRemoveStorage('token');
        safeRemoveStorage('email');
        safeRemoveStorage('full_name');
        safeRemoveStorage('is_admin');
        if (typeof window.Auth !== 'undefined' && typeof window.Auth.renderNavAuth === 'function') {
          window.Auth.renderNavAuth();
        }
        window.dispatchEvent(new CustomEvent('locus:session-expired'));
      }

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        const errorMsg = data.detail || data.message || `Request failed with status ${response.status}`;
        const error = new Error(errorMsg);
        error.status = response.status;
        error.data = data;
        throw error;
      }

      return data;
    } catch (err) {
      if (!err.status && err.name === 'TypeError') {
        throw new Error('Unable to reach LOCUS API server.');
      }
      throw err;
    }
  }

  window.API = {
    getBase: getApiBase,
    fetch: apiFetch
  };

  window.apiFetch = apiFetch;
})(window);
