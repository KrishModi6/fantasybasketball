export const positions = ["PG", "SG", "SF", "PF", "C"] as const;
export type Position = typeof positions[number];

type Player = { id: string; positions: string[] };
type Five<T> = { slots: Partial<Record<Position, T>>; total: number };

/**
 * Fill as many distinct positions as possible, then maximize the score.
 * One state per occupied-position mask. Iterating a frozen set of states for
 * each player prevents assigning a multi-position player twice.
 */
export function bestFive<T extends Player>(players: T[], score: (p: T) => number): Five<T> {
  const states = new Map<number, Five<T>>([[0, { slots: {}, total: 0 }]]);
  for (const player of players) {
    const value = score(player);
    if (!Number.isFinite(value)) continue;
    const previous = [...states];
    positions.forEach((pos, i) => {
      if (!player.positions.includes(pos)) return;
      const bit = 1 << i;
      for (const [mask, state] of previous) {
        if (mask & bit) continue;
        const next = mask | bit;
        const total = state.total + value;
        if (total > (states.get(next)?.total ?? -Infinity))
          states.set(next, { total, slots: { ...state.slots, [pos]: player } });
      }
    });
  }
  return [...states.values()].sort((a, b) =>
    Object.keys(b.slots).length - Object.keys(a.slots).length || b.total - a.total)[0];
}
