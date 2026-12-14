// Sensor bench (7.0 S9): which control cells have one, and students entering a sandbox with a bench get the bench window opened
// (top right, next to the circuit window the PLC I/O wiring scenes open on the left).
import { $t } from '../../i18n';
import { computed, markRaw, watch } from 'vue';
import { session } from '../../api';
import { ed, openFloat } from '../../editor/store';
import { cellBlocks } from '../cell/state';

/** Control cells of the factory with sensor bench stations (cell.sensor_bench, vfactory/sensors/bench.py). */
export const benchCells = computed(() => cellBlocks.value.filter((b: any) => (b.params?.cell?.sensor_bench?.stations || []).length));

const shown = new Set<string>();
export function openBench(force = false) {
  if (!ed.pid || !benchCells.value.length) return;
  if (!force && shown.has(ed.pid)) return;
  shown.add(ed.pid);
  import('./SensorPanel.vue').then((m) => {
    const size = [Math.min(560, innerWidth - 80), Math.min(720, innerHeight - 140)];
    openFloat({ id: 'sensors-float', title: $t('sensors.title'), icon: 'Aim', component: markRaw(m.default), size });
    const w = (ed.floats || []).find((x: any) => x.id === 'sensors-float');
    if (w) { w.x = Math.max(40, innerWidth - size[0] - 30); w.y = 76; }
  });
}
watch(() => [ed.pid, benchCells.value.length, session.user?.role], () => {
  if (session.user?.role === 'student' && String(ed.pid || '').startsWith('sb-') && benchCells.value.length) openBench();
});
