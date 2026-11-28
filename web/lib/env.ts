// Server-only: DEMO_READONLY is not exposed to the client bundle.
export function isReadonly(): boolean {
  return process.env.DEMO_READONLY === "1";
}
