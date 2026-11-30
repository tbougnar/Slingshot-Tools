// Signed update downloader. No captcha, no bypass, no public file link.
// The current build of each app is embedded in this Worker's bundle at deploy
// time, together with the exact capability tokens the manifest publishes. A
// request is served only when its token is in that map, names this app and has
// not expired, so no signing secret has to be installed on the Worker.

import bundled, {access} from './releases.js';

function installerBytes(text) {
  const bin = atob(String(text || ''));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export default {
  async fetch(request) {
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return new Response('method not allowed', {status: 405});
    }
    const url = new URL(request.url);
    const slug = url.searchParams.get('slug') || '';
    const token = url.searchParams.get('token') || '';
    if (url.pathname === '/health') {
      // Counts and short prefixes only. Tokens are published in the manifest
      // anyway, so this leaks nothing, and it lets a release prove that the
      // live bundle really is the one it just signed.
      const body = JSON.stringify({
        releases: Object.keys(bundled).length,
        tokens: Object.keys(access).length,
        prefixes: Object.keys(access).map(t => t.slice(0, 6)),
      });
      return new Response(body, {
        headers: {'Content-Type': 'application/json', 'Cache-Control': 'no-store'},
      });
    }
    const grant = Object.prototype.hasOwnProperty.call(access, token)
      ? access[token] : null;
    if (!grant || grant.slug !== slug ||
        Number(grant.expires) < Math.floor(Date.now() / 1000)) {
      return new Response('this update link is invalid or expired', {status: 403});
    }
    if (!bundled[grant.fileId]) {
      return new Response('installer is unavailable', {status: 404});
    }
    const raw = installerBytes(bundled[grant.fileId]);
    return new Response(request.method === 'HEAD' ? null : raw, {
      status: 200,
      headers: {
        'Content-Type': 'application/octet-stream',
        'Content-Length': String(raw.byteLength),
        'Content-Disposition': 'attachment; filename="' + slug + '-' +
          grant.version + '.exe"',
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
      },
    });
  },
};
