/**
 * Amandemen A2 ADR-051 (docs/04 §30.18): persetujuan satu orang KHUSUS ESB staging. Murni.
 */
import { describe, expect, it } from 'vitest';
import { sodBlock, sodSubject } from '@/lib/prodplan-format';
import { parseMeta } from '@/lib/prodplan-types';

const STG = { esb_env: 'staging', staging_self_approve: true };
const OWN = { created_by_sub: 7, submitted_by_sub: 7 };

describe('staging self-approve', () => {
  it('meta: hanya boolean true persis yang mengaktifkan', () => {
    expect(parseMeta({ esb_env: 'staging', staging_self_approve: true })?.staging_self_approve).toBe(true);
    expect(parseMeta({ esb_env: 'staging', staging_self_approve: 'true' })?.staging_self_approve).toBe(false);
    expect(parseMeta({ esb_env: 'staging' })?.staging_self_approve).toBe(false);
  });

  it('staging + flag: tanpa petunjuk blokir untuk rencana staging', () => {
    expect(sodBlock(OWN, sodSubject(STG, { esb_env: 'staging' }, 7))).toBeNull();
  });

  it('production atau flag mati: petunjuk SoD tetap muncul', () => {
    expect(sodSubject({ esb_env: 'production', staging_self_approve: true }, { esb_env: 'production' }, 7)).toBe(7);
    expect(sodSubject(STG, { esb_env: 'production' }, 7)).toBe(7);
    expect(sodSubject({ esb_env: 'staging', staging_self_approve: false }, { esb_env: 'staging' }, 7)).toBe(7);
    expect(sodSubject(null, { esb_env: 'staging' }, 7)).toBe(7);
    expect(sodBlock(OWN, sodSubject(null, { esb_env: 'staging' }, 7))).toContain('pemisahan tugas');
  });
});
