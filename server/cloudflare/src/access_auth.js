/**
 * Cloudflare Access JWT verification for the Worker.
 *
 * Access signs a JWT (header `Cf-Access-Jwt-Assertion`) for every request it lets through. The
 * Worker must verify signature, issuer, audience and expiry itself: the header alone is spoofable
 * on any path that bypasses Access (e.g. a *.workers.dev URL).
 */

const JWKS_TTL_MS = 3_600_000;
const CLOCK_SKEW_SEC = 60;

let jwksCache = { teamDomain: '', keys: null, fetchedAt: 0 };

function b64urlToBytes(s) {
  const padded = s.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(s.length / 4) * 4, '=');
  const bin = atob(padded);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function parseJsonPart(part) {
  try {
    return JSON.parse(new TextDecoder().decode(b64urlToBytes(part)));
  } catch (_) {
    return null;  // malformed token part: treated as an invalid token by the caller
  }
}

async function defaultFetchJwks(teamDomain) {
  const resp = await fetch(`https://${teamDomain}/cdn-cgi/access/certs`);
  if (!resp.ok) return null;
  return resp.json();
}

async function findKey(teamDomain, kid, fetchJwks, now) {
  const fresh = jwksCache.teamDomain === teamDomain && jwksCache.keys
    && now * 1000 - jwksCache.fetchedAt < JWKS_TTL_MS;
  if (fresh) {
    const hit = jwksCache.keys.find(k => k.kid === kid);
    if (hit) return hit;
  }
  // Unknown kid or stale cache: refetch once (Access rotates signing keys).
  const jwks = await fetchJwks(teamDomain);
  if (!jwks || !Array.isArray(jwks.keys)) return null;
  jwksCache = { teamDomain, keys: jwks.keys, fetchedAt: now * 1000 };
  return jwks.keys.find(k => k.kid === kid) || null;
}

/**
 * Returns the verified JWT payload, or null for anything that is not a valid token for this app.
 * `cfg` = { teamDomain, aud }; either empty means Access auth is not configured -> always null.
 * `deps` (tests only) = { fetchJwks(teamDomain), now (unix seconds) }.
 */
export async function verifyAccessJwt(token, cfg, deps = {}) {
  const { teamDomain, aud } = cfg || {};
  if (!token || !teamDomain || !aud) return null;
  const parts = String(token).split('.');
  if (parts.length !== 3 || !parts[2]) return null;

  const header = parseJsonPart(parts[0]);
  const payload = parseJsonPart(parts[1]);
  if (!header || !payload || header.alg !== 'RS256' || !header.kid) return null;

  const now = deps.now ?? Math.floor(Date.now() / 1000);
  if (typeof payload.exp !== 'number' || payload.exp <= now) return null;
  if (typeof payload.nbf === 'number' && payload.nbf > now + CLOCK_SKEW_SEC) return null;
  const audList = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
  if (!audList.includes(aud)) return null;
  if (payload.iss !== `https://${teamDomain}`) return null;

  const jwk = await findKey(teamDomain, header.kid, deps.fetchJwks || defaultFetchJwks, now);
  if (!jwk) return null;
  const key = await crypto.subtle.importKey(
    'jwk', jwk, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify'],
  );
  const ok = await crypto.subtle.verify(
    'RSASSA-PKCS1-v1_5', key, b64urlToBytes(parts[2]), new TextEncoder().encode(`${parts[0]}.${parts[1]}`),
  );
  return ok ? payload : null;
}
