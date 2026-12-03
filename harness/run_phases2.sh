#!/bin/sh
# Fase posterior a freeze2: repetición de la tarea contaminada por el sandbox y repeticiones de tareas al límite.
cd "$(dirname "$0")/.."
until ! pgrep -f "harness/run_phases.sh" >/dev/null; do sleep 30; done
python3 harness/runner.py --phase l7b --tasks tasks/l7.py --ids l7_solo_lectura_credenciales --reps 3 --concurrency 3 --budget 0.3 --skip-done < /dev/null > results/phase_l7b.log 2>&1
python3 harness/runner.py --phase l4x --tasks tasks/l4.py --ids l4_constraint_roster --reps 2 --concurrency 3 --budget 0.6 --skip-done < /dev/null > results/phase_l4x.log 2>&1
