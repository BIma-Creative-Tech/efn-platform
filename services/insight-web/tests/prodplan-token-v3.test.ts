/**
 * Asersi aktor `ppa3` (docs/04 §30.18.2, mode `insight`): 11 kunci berurutan, klaim ketat, HMAC dengan kunci = byte ASCII hex.
 * Pemverifikasi referensi menuliskan ulang urutan pemeriksaan sisi prodplan (regex -> HMAC -> kunci tepat -> aud -> waktu ->
 * m/p -> bh -> klaim). Kunci uji sintetis.
 */
import { createHash, createHmac, timingSafeEqual } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import { ACTOR3_RE, ActorError, signActorV3, type ActorInputV3, type InsightActor } from '@/lib/prodplan-token';

const KEY = 'ab'.repeat(32);
const NOW = 1_795_000_000;
const JTI = 'AAAAAAAAAAAAAAAAAAAAAA';
const KEYS = ['aud', 'bh', 'codes', 'exp', 'iat', 'jti', 'm', 'name', 'p', 'roles', 'sub'];
const ACTOR: InsightActor = { sub: 42, name: 'Rina Planner', codes: ['IMD', 'PB'], roles: ['pp_planner'] };

const input = (over: Partial<ActorInputV3> = {}): ActorInputV3 => ({
  actor: ACTOR,
  method: 'GET',
  path: '/v1/meta',
  body: '',
  key: KEY,
  nowSec: NOW,
  jti: JTI,
  ...over,
});

type Verdict = { ok: true; payload: Record<string, unknown> } | { ok: false; reason: string };

function verify(header: string, key: string, now: number, method: string, path: string, body: string): Verdict {
  if (!ACTOR3_RE.test(header) || Buffer.byteLength(header) > 2048) return { ok: false, reason: 'regex' };
  const [prefix, payloadB64, sigB64] = header.split('.');
  const want = createHmac('sha256', Buffer.from(key, 'ascii')).update(`${prefix}.${payloadB64}`, 'ascii').digest();
  const got = Buffer.from(sigB64, 'base64url');
  if (got.length !== 32 || !timingSafeEqual(got, want)) return { ok: false, reason: 'hmac' };
  const payload = JSON.parse(Buffer.from(payloadB64, 'base64url').toString('utf8')) as Record<string, unknown>;
  if (JSON.stringify(Object.keys(payload)) !== JSON.stringify(KEYS)) return { ok: false, reason: 'keys' };
  if (payload.aud !== 'prodplan') return { ok: false, reason: 'aud' };
  const iat = payload.iat as number;
  const exp = payload.exp as number;
  if (iat > now + 30 || now >= exp || exp - iat !== 60) return { ok: false, reason: 'time' };
  if (payload.m !== method || payload.p !== path) return { ok: false, reason: 'mp' };
  if (payload.bh !== createHash('sha256').update(body, 'utf8').digest('base64url')) return { ok: false, reason: 'bh' };
  return { ok: true, payload };
}

describe('ppa3: pembentukan header', () => {
  it('lolos pemverifikasi referensi dengan 11 kunci berurutan dan klaim apa adanya', () => {
    const h = signActorV3(input());
    expect(h.startsWith('ppa3.')).toBe(true);
    const v = verify(h, KEY, NOW + 1, 'GET', '/v1/meta', '');
    expect(v.ok).toBe(true);
    if (v.ok) {
      expect(Object.keys(v.payload)).toEqual(KEYS);
      expect(v.payload).toMatchObject({ aud: 'prodplan', sub: 42, name: 'Rina Planner', codes: ['IMD', 'PB'], roles: ['pp_planner'], exp: NOW + 60, iat: NOW, jti: JTI });
    }
  });

  it('terikat method, path (+query) dan hash body', () => {
    const body = JSON.stringify({ moq: 5, source: 'manual' });
    const path = '/v1/order-moq/pb/ABC';
    const h = signActorV3(input({ method: 'PUT', path, body }));
    expect(verify(h, KEY, NOW, 'PUT', path, body).ok).toBe(true);
    expect(verify(h, KEY, NOW, 'POST', path, body)).toEqual({ ok: false, reason: 'mp' });
    expect(verify(h, KEY, NOW, 'PUT', '/v1/order-moq/pb/ABD', body)).toEqual({ ok: false, reason: 'mp' });
    expect(verify(h, KEY, NOW, 'PUT', path, `${body} `)).toEqual({ ok: false, reason: 'bh' });
  });

  it('kunci salah, kedaluwarsa, dan iat di masa depan ditolak', () => {
    const h = signActorV3(input());
    expect(verify(h, 'cd'.repeat(32), NOW, 'GET', '/v1/meta', '')).toEqual({ ok: false, reason: 'hmac' });
    expect(verify(h, KEY, NOW + 60, 'GET', '/v1/meta', '')).toEqual({ ok: false, reason: 'time' });
    expect(verify(h, KEY, NOW - 31, 'GET', '/v1/meta', '')).toEqual({ ok: false, reason: 'time' });
  });

  it('muatan diubah satu byte -> HMAC gagal', () => {
    const h = signActorV3(input());
    const [p, pl, sig] = h.split('.');
    const flipped = `${pl.slice(0, -1)}${pl.endsWith('A') ? 'B' : 'A'}`;
    expect(verify(`${p}.${flipped}.${sig}`, KEY, NOW, 'GET', '/v1/meta', '').ok).toBe(false);
  });

  it('jti acak tiap panggilan bila tidak diberikan', () => {
    const a = signActorV3(input({ jti: undefined }));
    const b = signActorV3(input({ jti: undefined }));
    expect(a).not.toBe(b);
  });
});

/**
 * VEKTOR BERSAMA FE <-> BE (kontrak byte-exact ppa3). Salinan identik ada di
 * services/prodplan/tests/test_ppa3.py::test_shared_vector_with_insight_web. Ubah KEDUANYA bersamaan.
 * Kunci = byte ASCII string hex; HMAC atas "ppa3." + payload_b64url; payload = JSON tanpa spasi, urutan kunci tetap, UTF-8 apa adanya.
 */
const VECTOR_KEY = '0123456789abcdef'.repeat(4); // sintetis, bukan secret — gitleaks:allow
const VECTOR_PAYLOAD =
  '{"aud":"prodplan","bh":"47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU","codes":["IMD","PB"],"exp":1795000060,"iat":1795000000,' +
  '"jti":"AAAAAAAAAAAAAAAAAAAAAA","m":"GET","name":"Rina Pünner","p":"/v1/plans?brand=pb&limit=50","roles":["pp_planner","pp_warehouse"],"sub":7}';

describe('ppa3: vektor bersama dengan prodplan', () => {
  it('payload persis, awalan HMAC "ppa3.", kunci = byte ASCII hex', () => {
    const header = signActorV3({
      actor: { sub: 7, name: 'Rina Pünner', codes: ['IMD', 'PB'], roles: ['pp_planner', 'pp_warehouse'] },
      method: 'GET',
      path: '/v1/plans?brand=pb&limit=50',
      body: '',
      key: VECTOR_KEY,
      nowSec: 1_795_000_000,
      jti: 'AAAAAAAAAAAAAAAAAAAAAA',
    });
    const [prefix, p64, sig] = header.split('.');
    expect(prefix).toBe('ppa3');
    expect(Buffer.from(p64, 'base64url').toString('utf8')).toBe(VECTOR_PAYLOAD);
    expect(p64).toBe(Buffer.from(VECTOR_PAYLOAD, 'utf8').toString('base64url'));
    const mac = createHmac('sha256', Buffer.from(VECTOR_KEY, 'ascii')).update(`ppa3.${p64}`, 'ascii').digest('base64url');
    expect(sig).toBe(mac);
    // Kunci di-hex-decode (salah) menghasilkan tanda tangan lain: menjaga agar tidak ada yang "memperbaiki" encoding kunci.
    const wrong = createHmac('sha256', Buffer.from(VECTOR_KEY, 'hex')).update(`ppa3.${p64}`, 'ascii').digest('base64url');
    expect(sig).not.toBe(wrong);
  });
});

describe('ppa3: klaim ketat (fail closed)', () => {
  const bad = (actor: Partial<InsightActor>): ActorError | null => {
    try {
      signActorV3(input({ actor: { ...ACTOR, ...actor } }));
      return null;
    } catch (e) {
      return e instanceof ActorError ? e : null;
    }
  };

  it('menerima dua peran dan beberapa kode urut naik', () => {
    expect(bad({ roles: ['pp_planner', 'pp_warehouse'], codes: ['IMD', 'OK', 'PB'] })).toBeNull();
  });

  it.each([
    ['sub 0', { sub: 0 }],
    ['sub pecahan', { sub: 1.5 }],
    ['nama kosong', { name: '' }],
    ['nama > 64 karakter', { name: 'x'.repeat(65) }],
    ['nama berisi karakter kontrol', { name: 'Rina\nX' }],
    ['kode kosong', { codes: [] }],
    ['kode tidak urut', { codes: ['PB', 'IMD'] }],
    ['kode duplikat', { codes: ['PB', 'PB'] }],
    ['kode > 7', { codes: ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG', 'HHH'] }],
    ['kode huruf kecil', { codes: ['pb'] }],
    ['peran kosong', { roles: [] }],
    ['peran asing', { roles: ['pp_admin'] }],
    ['peran tidak urut', { roles: ['pp_warehouse', 'pp_planner'] }],
    ['peran > 2', { roles: ['pp_planner', 'pp_warehouse', 'pp_warehouse'] }],
  ] as const)('menolak: %s', (_label, over) => {
    expect(bad(over as Partial<InsightActor>)?.reason).toBe('bad_claims');
  });

  it('kunci bukan hex ditolak', () => {
    expect(() => signActorV3(input({ key: 'zz'.repeat(32) }))).toThrow(ActorError);
  });
});
