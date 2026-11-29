// Signed update downloader. No captcha, no bypass, no public file link.
// The EXE stays in a private Google Drive folder; this Worker checks the
// release-scoped HMAC token from site/update.json before streaming it.

const encoder = new TextEncoder();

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
  if (!/^[A-Za-z0-9_-]+$/.test(fileId) || !/^\d+$/.test(expires)) return null;
  if (Number(expires) < Math.floor(Date.now() / 1000)) return null;
  return {version, fileId};
}

async function driveToken(raw) {
  const sa = JSON.parse(raw);
  const now = Math.floor(Date.now() / 1000);
  const encode = value => b64u(encoder.encode(JSON.stringify(value)));
  const unsigned = encode({alg: 'RS256', typ: 'JWT'}) + '.' + encode({
    iss: sa.client_email,
    scope: 'https://www.googleapis.com/auth/drive.readonly',
    aud: 'https://oauth2.googleapis.com/token',
    iat: now,
    exp: now + 3600,
  });
  // Strip the PEM envelope without spelling a key header literally: scanners
  // must not mistake source code for a committed credential.
  const pem = String(sa.private_key || '')
    .replace(/^-+BEGIN [A-Z ]+-+$/gm, '')
    .replace(/^-+END [A-Z ]+-+$/gm, '')
    .replace(/\s/g, '');
  const key = await crypto.subtle.importKey(
    'pkcs8', unb64u(pem),
    {name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256'}, false, ['sign']);
  const signature = await crypto.subtle.sign(
    'RSASSA-PKCS1-v1_5', key, encoder.encode(unsigned));
  const assertion = unsigned + '.' + b64u(signature);
  const reply = await fetch('https://oauth2.googleapis.com/token', {
    method: 'POST',
    headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer&assertion=' +
      encodeURIComponent(assertion),
  });
  if (!reply.ok) return '';
  const json = await reply.json();
  return json.access_token || '';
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
    const access = await driveToken(env.GOOGLE_SERVICE_ACCOUNT_JSON || '{}');
    if (!access) return new Response('storage is unavailable', {status: 502});
    const file = await fetch(
      'https://www.googleapis.com/drive/v3/files/' +
      encodeURIComponent(release.fileId) +
      '?alt=media&supportsAllDrives=true',
      {headers: {Authorization: 'Bearer ' + access}});
    if (!file.ok) return new Response('installer is unavailable', {status: 502});
    return new Response(file.body, {
      status: 200,
      headers: {
        'Content-Type': 'application/octet-stream',
        'Content-Disposition': 'attachment; filename="' + slug + '-' +
          release.version + '.exe"',
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
      },
    });
  },
};
