// Pure helpers for the stage poll. No imports: the node test runner loads this file directly.

/** Delay before the next /api/stage poll after `failures` consecutive errors. */
export function nextPollDelay(failures: number): number {
  return Math.min(5000 * 2 ** failures, 60000);
}

export function prefersStill(reducedMotion: boolean, webgl: boolean): "static" | "still" | "live" {
  return !webgl ? "static" : reducedMotion ? "still" : "live";
}

/** Signals whose id is not in `prev`, oldest first. `next` is newest first, as /api/stage sends it. */
export function newSignals<T extends { id: string; kind: string }>(prev: Set<string>, next: T[]): T[] {
  return next.filter((s) => !prev.has(s.id)).reverse();
}
