/** The choices for the daily limit: from the lowest to the highest the server allows, by its step. */

export interface LimitRange {
  min: number;
  max: number;
  step: number;
}

export function limitChoices(range: LimitRange): number[] {
  if (!(range.step > 0) || range.max < range.min) return [];
  const choices: number[] = [];
  for (let minutes = range.min; minutes <= range.max; minutes += range.step) choices.push(minutes);
  return choices;
}

/** The choice that is nearest to what is set now (a setting from before the step changed is still shown as something). */
export function nearestChoice(current: number, choices: readonly number[]): number | null {
  let best: number | null = null;
  for (const choice of choices) {
    if (best === null || Math.abs(choice - current) < Math.abs(best - current)) best = choice;
  }
  return best;
}
