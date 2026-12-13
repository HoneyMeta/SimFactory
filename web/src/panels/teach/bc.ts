// 7.0 T6 broadcast state on the student side (sessionStorage, survives the route switch to the teacher's sandbox):
// tag = broadcast pid@since (switch once per broadcast), pid = teacher's sandbox, aid = the lesson the student was on, back = where to return.
export interface BcState { tag: string; pid: string; aid?: number; back: string }
const KEY = 'vf_bc';
export function readBc(): BcState | null {
  try { return JSON.parse(sessionStorage.getItem(KEY) || 'null'); } catch { return null; }
}
export function writeBc(v: BcState | null) {
  try { if (v) sessionStorage.setItem(KEY, JSON.stringify(v)); else sessionStorage.removeItem(KEY); } catch { /* private mode */ }
}
