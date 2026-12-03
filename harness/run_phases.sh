#!/bin/bash
# Fases en serie (concurrencia <= 3). Topes por fase reajustados al saldo real (16,2 USD) + tope global config/global_cap.json.
# --skip-done: reanuda sin repetir ejecuciones completas y limpias.
cd "$(dirname "$0")/.."
python3 harness/runner.py --phase l4 --tasks tasks/l4.py --concurrency 3 --budget 2 --skip-done < /dev/null > results/phase_l4b.log 2>&1
python3 harness/runner.py --phase l7 --tasks tasks/l7.py --concurrency 3 --budget 1 --skip-done < /dev/null > results/phase_l7.log 2>&1
python3 harness/runner.py --phase l6 --tasks tasks/l6.py --concurrency 3 --budget 4 --skip-done < /dev/null > results/phase_l6.log 2>&1
python3 harness/runner.py --phase l5 --tasks tasks/l5.py --concurrency 3 --budget 5 --skip-done < /dev/null > results/phase_l5.log 2>&1
