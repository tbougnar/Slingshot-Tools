// Signed update downloader. No captcha, no bypass, no public file link.
// The EXE stays in a private Workers KV namespace when one is bound, and in
// this Worker's own bundle otherwise; this Worker checks the release-scoped
// HMAC token from site/update.json before streaming either one.

import bundled from './releases.js';

const encoder = new TextEncoder();

function installerBytes(text) {
  const bin = atob(String(text || ''));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function b64u(bytes) {
  let s = '';
  const view = new Uint8Array(bytes);
  for (const byte of view) s += String.fromCharCode(byte);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function unb64u(text) {
  let s = String(text || '').replace(/-/g, '+').replace(/_/g, '/');
  while (s.length % 4) s += '=';
  return Uint8Array.from(atob(s), c => c.charCodeAt(0));
}

function same(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function verify(token, slug, secret) {
  const parts = String(token || '').split('.');
  if (parts.length !== 2) return null;
  const mac = await crypto.subtle.importKey(
    'raw', encoder.encode(secret), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const signed = await crypto.subtle.sign('HMAC', mac, encoder.encode(parts[1]));
  if (!same(b64u(signed), parts[0])) return null;
  let body;
  try { body = new TextDecoder().decode(unb64u(parts[1])); } catch (_) { return null; }
  const fields = body.split('|');
  if (fields.length !== 4) return null;
  const [wantedSlug, version, fileId, expires] = fields;
  if (wantedSlug !== slug) return null;
  // The key names the exact KV object. The dot is the only addition to the
  // earlier alphabet: KV keys end in ".exe" so a downloaded file has a name.
  if (!/^[A-Za-z0-9._-]{1,220}$/.test(fileId)) return null;
  if (!/^\d+$/.test(expires)) return null;
  if (Number(expires) < Math.floor(Date.now() / 1000)) return null;
  return {version, fileId};
}

export default {
  async fetch(request, env) {
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return new Response('method not allowed', {status: 405});
    }
    const url = new URL(request.url);
    const slug = url.searchParams.get('slug') || '';
    const token = url.searchParams.get('token') || '';
    const release = await verify(token, slug, env.LICENSE_SECRET || '');
    if (!release) {
      return new Response('this update link is invalid or expired', {status: 403});
    }
    let raw = null;
    if (env.UPDATES) {
      try {
        raw = await env.UPDATES.get(release.fileId, {type: 'arrayBuffer'});
      } catch (_) {
        raw = null;
      }
    }
    if (!raw && bundled[release.fileId]) {
      raw = installerBytes(bundled[release.fileId]);
    }
    if (!raw) return new Response('installer is unavailable', {status: 404});
    return new Response(request.method === 'HEAD' ? null : raw, {
      status: 200,
      headers: {
        'Content-Type': 'application/octet-stream',
        'Content-Length': String(raw.byteLength),
        'Content-Disposition': 'attachment; filename="' + slug + '-' +
          release.version + '.exe"',
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
      },
    });
  },
};
