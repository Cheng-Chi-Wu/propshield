import type { InsuranceFrictionTier, PropertyAssessment } from '@/types/propshield';

export type TierOrPending = InsuranceFrictionTier | 'PENDING';

export const TIER_HEX: Record<TierOrPending, string> = {
  HIGH: '#B3332B',
  ELEVATED: '#B97A0E',
  LOW: '#2E7558',
  PENDING: '#7B8893',
};

export const TIER_TEXT: Record<TierOrPending, string> = {
  HIGH: 'text-high',
  ELEVATED: 'text-elevated-ink', // #B97A0E is 3.6:1 on white: too light for text
  LOW: 'text-low',
  PENDING: 'text-muted', // #7B8893 is 3.6:1 on white: too light for text
};

export const TIER_BG: Record<TierOrPending, string> = {
  HIGH: 'bg-high',
  ELEVATED: 'bg-elevated',
  LOW: 'bg-low',
  PENDING: 'bg-pending',
};

export const TIER_ORDER: TierOrPending[] = ['HIGH', 'ELEVATED', 'LOW', 'PENDING'];

export function tierOf(p: PropertyAssessment): TierOrPending {
  return p.risk_scores?.insurance_friction_tier ?? 'PENDING';
}

export function scoreHex(score: number): string {
  return score >= 75 ? TIER_HEX.HIGH : score >= 45 ? TIER_HEX.ELEVATED : TIER_HEX.LOW;
}
