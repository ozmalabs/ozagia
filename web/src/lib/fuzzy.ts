/**
 * Subsequence match used by the command palette, in the same spirit as the
 * TUI's filter: every query character must appear in order.
 *
 * Scores favour matches at word starts and consecutive runs, then shorter
 * candidates. Returns null when the query does not match.
 */
export function fuzzyScore(query: string, candidate: string): number | null {
  const q = query.trim().toLocaleLowerCase();
  if (!q) return 0;
  const text = candidate.toLocaleLowerCase();
  let score = 0;
  let from = 0;
  let previous = -2;
  for (const char of q) {
    if (char === ' ') continue;
    const index = text.indexOf(char, from);
    if (index === -1) return null;
    const wordStart = index === 0 || /[\s/_\-.:]/.test(text[index - 1]);
    score += wordStart ? 8 : 1;
    if (index === previous + 1) score += 4;
    previous = index;
    from = index + 1;
  }
  return score - text.length * 0.01;
}

export function fuzzyFilter<T>(query: string, items: readonly T[], text: (item: T) => string): T[] {
  return items
    .map((item, order) => ({ item, order, score: fuzzyScore(query, text(item)) }))
    .filter((entry): entry is { item: T; order: number; score: number } => entry.score !== null)
    .sort((a, b) => b.score - a.score || a.order - b.order)
    .map((entry) => entry.item);
}
