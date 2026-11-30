export const SENSITIVITY_MIN = 0;
export const SENSITIVITY_MAX = 100;

/** Risk-score thresholds for a sensitivity, in percent (docs/mvp-decisions.md §5). */
export function thresholds(sensitivity: number): { challengeAt: number; blockAt: number } {
  return {
    challengeAt: 60 - (40 * sensitivity) / 100,
    blockAt: 95 - (25 * sensitivity) / 100,
  };
}

export function formatPercent(value: number): string {
  return `${Number(value.toFixed(1))}%`;
}
