/** Says why scores show as "--", and how to change that. */
export function hiddenScoresText(remaining: number): string {
  const hikes = remaining === 1 ? '1 more hike' : `${remaining} more hikes`;
  return `Your own scores show as "--" until you rank ${hikes}.`;
}
