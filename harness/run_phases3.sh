#!/bin/sh
# Repeticiones (x2 adicionales -> 3 en total) de las tareas L5 cercanas al límite, tras freeze3.
cd "$(dirname "$0")/.."
until ! pgrep -f "harness/run_phases2.sh" >/dev/null; do sleep 30; done
python3 harness/runner.py --phase l5x --tasks tasks/l5.py --ids l5_migracion_crm,l5_cuadrante_turnos,l5_inventario_evolutivo,l5_motor_sql --reps 2 --concurrency 3 --budget 1.2 --skip-done < /dev/null > results/phase_l5x.log 2>&1
