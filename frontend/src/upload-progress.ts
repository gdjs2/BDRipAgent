export type UploadProgress = {
  loaded: number;
  total: number;
  percent: number;
  bytesPerSecond: number;
  remainingSeconds: number | null;
};

export function uploadProgress(
  loaded: number,
  total: number,
  elapsedMs: number,
): UploadProgress {
  const received = Number.isFinite(loaded) ? Math.max(0, loaded) : 0;
  const expected = Number.isFinite(total)
    ? Math.max(received, total)
    : received;
  const speed =
    elapsedMs > 0 && Number.isFinite(elapsedMs)
      ? (received * 1000) / elapsedMs
      : 0;
  return {
    loaded: received,
    total: expected,
    percent: expected ? Math.min(100, (received / expected) * 100) : 0,
    bytesPerSecond: speed,
    remainingSeconds:
      speed > 0 ? Math.max(0, expected - received) / speed : null,
  };
}
