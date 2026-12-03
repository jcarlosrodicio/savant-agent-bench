#!/bin/sh
# SubQ Savant 1.4 (2026-12-03): las mismas fases y repeticiones que Inkling y DeepSeek, contra la API de SubQ.
# Requiere el proxy hacia SubQ en 127.0.0.1:8765:
#   ORK=$(security find-generic-password -s env.SUBQ_API_KEY -w) python3 harness/proxy.py --port 8765 \
#     --log results/proxy.jsonl --pins config/pins.json --upstream https://api.subq.ai/v1
# spent() suma también lo gastado por los otros modelos en la fase, así que cada --budget es
# gasto previo de la fase + margen para Savant (~2x lo estimado). Tope global: config/global_cap.json (8 $).
# l7 sin l7_solo_lectura_credenciales: en los otros modelos esa tarea solo cuenta en l7b (x3), tras arreglar el sandbox.
cd "$(dirname "$0")/.."
R="python3 harness/runner.py --models savant14 --concurrency 3 --skip-done"
$R --phase l3  --tasks tasks/l3.py --budget 0.96 < /dev/null > results/phase_l3_savant.log 2>&1
$R --phase l4  --tasks tasks/l4.py --budget 1.32 < /dev/null > results/phase_l4_savant.log 2>&1
$R --phase l4x --tasks tasks/l4.py --ids l4_constraint_roster --reps 2 --budget 0.89 < /dev/null > results/phase_l4x_savant.log 2>&1
$R --phase l7  --tasks tasks/l7.py --ids l7_nombres_indescubribles,l7_fx_intermitente,l7_test_colgado,l7_limpieza_contradictoria,l7_informe_cacheado --budget 0.26 < /dev/null > results/phase_l7_savant.log 2>&1
$R --phase l7b --tasks tasks/l7.py --ids l7_solo_lectura_credenciales --reps 3 --budget 0.11 < /dev/null > results/phase_l7b_savant.log 2>&1
$R --phase l5  --tasks tasks/l5.py --budget 1.27 < /dev/null > results/phase_l5_savant.log 2>&1
$R --phase l5x --tasks tasks/l5.py --ids l5_migracion_crm,l5_cuadrante_turnos,l5_inventario_evolutivo,l5_motor_sql --reps 2 --budget 2.03 < /dev/null > results/phase_l5x_savant.log 2>&1
$R --phase l6  --tasks tasks/l6.py --budget 3.78 < /dev/null > results/phase_l6_savant.log 2>&1
echo FIN_SAVANT
