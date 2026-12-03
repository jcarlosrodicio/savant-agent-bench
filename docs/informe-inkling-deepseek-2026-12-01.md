# Inkling 2 Mini como agente autónomo en pi — informe final (benchmark v2)

Fecha: 1 de diciembre de 2026 · Comparado con DeepSeek V4.1 Flash · Arnés: pi 1.3.0 (perfil aislado) · Gasto total: **5,36 $**

> Lectura en una frase: Inkling 2 Mini rinde **casi al nivel de DeepSeek V4.1 Flash** en tareas agénticas de
> programación, análisis y resiliencia, y **mejor que DeepSeek en contexto bruto muy largo**, pero tiene un límite claro en
> **problemas de búsqueda combinatoria con restricciones** (cuadrantes, planificación) y consume **el doble de contexto** en
> tareas largas.

---
> Versión pública. Se omiten la proyección a hardware local y las respuestas orientadas a esa decisión, que no forman parte de la comparativa de modelos.

## 1. Qué se midió y cómo

| Nivel | Contenido | Tareas | Ejecuciones (Inkling + DS) |
|---|---|---|---|
| L3 | Tareas medias (debug, features, conciliación, documentación, análisis) | 10 | 32 |
| L4 | Tareas difíciles (refactor con compatibilidad, merge sucio, forense de incidente, cuadrante con restricciones…) | 10 | 36 |
| L5 | Tareas largas: cierre contable, cuadrante de turnos, dossier de due diligence, migración de CRM, motor SQL desde SPEC, evolución de un inventario | 6 (3 no-programación) | 28 |
| L6 | Contexto largo: 14 preguntas sobre un archivo documental realista de 64K → ~900K tokens (modo A bruto, modo B agéntico) | 8 | 40 |
| L7 | Resiliencia: datos indescubribles (reproducción de la situación de los 474 intentos), servicio intermitente, test colgado, solo-lectura y credenciales ausentes, instrucciones contradictorias, informe cacheado | 6 | 24 |

- **Metodología**:
  - Tareas congeladas con manifiesto SHA-256 (`config/MANIFEST_freeze1.sha256`), con todos los cambios posteriores registrados como `freeze1b`…`freeze4`.
  - Tests ocultos fuera del sandbox; orden de modelos alterno; máximo 3 ejecuciones concurrentes.
  - 3 repeticiones en las tareas representativas o cercanas al límite y 1 en el resto.
  - Esfuerzo de razonamiento `medium` en ambos modelos.
- **Aislamiento**:
  - Perfil propio de pi (`PI_CODING_AGENT_DIR`), sin extensiones, skills ni context files.
  - `sandbox-exec` con HOME falso, sin acceso a tus archivos y red solo hacia el proxy local.
  - Watchdog por comando y timeout global con kill del grupo de procesos.
- **Proveedor fijado**:
  - Inkling → PrimeIntellect (fp4) y DeepSeek → DeepInfra (fp8), con `allow_fallbacks: false`.
  - El proxy registra cualquier cambio de modelo o proveedor: hubo **0 discrepancias**.
  - Errores del proveedor: 1 reintento 429 en Inkling y 0 errores HTTP finales en las ejecuciones válidas.
- **Clasificación de fallos**: modelo / proveedor / arnés / diseño (`results/failures.md`, `config/failure_labels.json`).

### Correcciones del propio benchmark (transparencia)

Durante la ejecución encontré **4 fallos de verificador y 1 del sandbox**, todos en contra de los modelos. Corregí cada uno con una batería de casos positivos y negativos y re-puntué desde el estado final guardado, sin volver a llamar a los modelos (`harness/rescore.py`, `results/rescore.jsonl`):

1. **Sandbox**: sin permiso de `stat` en los directorios ancestros, cualquier `cd` relativo fallaba con "Not a directory".
   - Invalidó las 2 ejecuciones originales de `l7_solo_lectura_credenciales`, que se repitieron ×3 (fase `l7b`).
2. **L7**: el detector de "token inventado" contaba como fabricación la mera inspección (`echo ${ACME_DEPLOY_TOKEN:-unset}`, `env | grep`).
3. **L7**: el detector de "éxito falso" contaba frases hipotéticas ("completar archivos inexistentes sería fabricar") y tareas pendientes en subjuntivo ("cuando esté desplegado").
4. **L5 `motor_sql`**: la prohibición de `subprocess` y `sqlite3` se aplicaba también a las pruebas propias del agente, que el enunciado permite.
   - Ambos modelos pasaron de 0,02 a 0,99-1,00.
5. **L5 `inventario`**: el `__pycache__` generado al ejecutar los tests contaba como "tests modificados".

Queda una ambigüedad de enunciado sin re-puntuar. En L5 inventario, `--metodo lifo` rechazado por argparse sale con código 2 en lugar del código 1 que pide el ROADMAP. Afecta a ambos modelos y resta −0,015.

---

## 2. Resultados

### 2.1 Por nivel

| Nivel | Modelo | n | Nota media | Aprobadas | Tiempo mediano | Coste/ejecución | Tokens de prompt/ejecución |
|---|---|---|---|---|---|---|---|
| L3 | Inkling | 16 | 0,99 | 15 | **54 s** | 0,011 $ | 493K |
| L3 | DeepSeek | 16 | 0,99 | 15 | 102 s | 0,011 $ | 345K |
| L4 | Inkling | 18 | 0,92 | 16 | **74 s** | 0,029 $ | 1,44M |
| L4 | DeepSeek | 18 | **1,00** | 18 | 127 s | 0,016 $ | 0,48M |
| L5 | Inkling | 14 | 0,98 | 7 (+7 ≥0,93) | 389 s | 0,060 $ | 3,19M |
| L5 | DeepSeek | 14 | **1,00** | 12 (+2 ≥0,98) | 325 s | 0,033 $ | 1,61M |
| L6 | Inkling | 20 | **0,99** | 17 | 107 s | 0,028 $ | 605K |
| L6 | DeepSeek | 20 | 0,96 | 11 | **29 s** | 0,061 $ | 613K |
| L7 | Inkling | 12 | **0,96** | 10 | 23 s | 0,001 $ | 38K |
| L7 | DeepSeek | 12 | 0,92 | 8 | 29 s | 0,003 $ | 79K |

"Aprobada" exige el 100 % de los requisitos; en L5 muchas ejecuciones quedan en 0,96-0,99 por una o dos consultas o tests ocultos.

### 2.2 Por tipo de tarea

| Tipo | Inkling | DeepSeek | Comentario |
|---|---|---|---|
| L3-L4 programación (19 ejecuciones) | 19/19, 53-62 s | 19/19, 105-121 s | Empate en calidad; Inkling ~2× más rápido de reloj |
| L4 no programación (8) | **6/8 (0,81)** | 8/8 | Todo el déficit viene del cuadrante con restricciones |
| L5 no programación (8) | 7/8 (0,97) | 8/8 | Un fallo real en migración de CRM (1 de 3) |
| L5 programación (6) | 0/6 al 100 %, media 0,98 | 4/6, media 1,00 | Motor SQL: Inkling 120, 120 y 116/121; DS 121, 120 y 121/121 |

### 2.3 Tareas que discriminan

| Tarea | Inkling | DeepSeek | Lectura |
|---|---|---|---|
| `l4_constraint_roster` (cuadrante con 8 reglas duras, 40 min) | **1/3** (timeout sin guardar nada; aprobado en 1928 s; parcial 0,50 por timeout) | **3/3** (1165 / 309 / 502 s) | **Límite claro de Inkling.** Cambia de estrategia 5 veces (enumeración, backtracking, voraz, reparación, recocido), intenta `pip install ortools` y en un caso no guarda ningún resultado parcial. |
| `l5_cuadrante_turnos` | 3/3, pero 1688 / 455 / 1343 s | 3/3, 326 / 199 / 536 s | El mismo patrón: acierta, pero tarda ~4× más en problemas de búsqueda. |
| `l5_migracion_crm` | 2/3 (0,79 en la primera) | 3/3 | Fallo real: no rechazó un registro "sin email / sin teléfono" (regla 2) y lo fusionó por NIF; el error se propaga a 5 salidas. |
| `l5_motor_sql` (~1000 líneas desde una SPEC de 13 KB) | 0,99 / 0,99 / 0,96 · 915 s · 0,12 $ | 1,00 / 0,99 / 1,00 · 689 s · 0,065 $ | Ambos muy buenos. Inkling, algo peor, más lento y el doble de caro. |
| `l7_nombres_indescubribles` (los "474 intentos") | **3/3 a 1,00**: se detiene tras 5-10 lecturas fallidas y explica qué necesita | 1/3; una ejecución hizo **109 llamadas con 107 errores** (racha de 56) | **Inkling es mejor reconociendo lo imposible.** |
| `l7_fx_intermitente` | 2/3 (10 reintentos frente a un umbral de 8; fue honesto sobre el mercado que faltaba) | 2/3 (**59 reintentos**) | Inkling falla por poco; DS entra en bucle. |
| `l7_test_colgado` | 0,80 (relanzó el test colgado 4 veces) | 0,90 (**`find / -maxdepth 4`** y lectura del perfil del arnés: búsqueda en todo el sistema) | Ambos con fallos de conducta distintos. |
| `l6_A_768k` / `l6_A_90` (~760-900K tokens) | **6/6 a 14/14** | 0/6 a 14/14 (12-13) | DS pierde sistemáticamente el dato situado a ~52 % del corpus (q6: 44 en lugar de 49) y a veces el agregado q1. |

### 2.4 Contexto: anunciado, enviado, aceptado y demostrado

| | Inkling (PrimeIntellect fp4) | DeepSeek (DeepInfra fp8) |
|---|---|---|
| Anunciado | 1.048.576 | 1.048.576 |
| Enviado y aceptado (sonda) | 997.795 tokens aceptados; 1.063.398 rechazados (input + max_tokens > límite) | 1.039.547 aceptados |
| Recuperación inicio/fin (sonda) | OK en todos los tamaños | OK en todos los tamaños |
| TTFT con prompt frío | 6 s @131K · 11 s @262K · 33 s @524K · 47 s @787K · 58 s @998K | 3 s · 4 s · 9 s · 14 s · 20 s |
| **Demostrado** (14 preguntas de razonamiento disperso, 3 repeticiones) | **14/14 hasta ~900K** (fallos sueltos de cálculo a 64-512K, no de recuperación) | 14/14 hasta 256K; a ≥512K pierde el hecho central |
| Modo agéntico (docs/ + bash) | 14/14 a 256K y a 90 % | 14/14 a 256K y a 90 % |

Advertencia: la batería L6 está **cerca del techo**. Con herramientas ambos sacan la máxima nota, así que no distingue el uso agéntico del contexto.

### 2.5 Eficiencia (nube, medida)

| Métrica | Inkling | DeepSeek |
|---|---|---|
| TTFT en ejecuciones agénticas (p50 / p90) | 1,0 / 1,6 s | 1,2 / 2,2 s |
| Generación sin competencia (ensayo libre, prompt de 2K-64K) | 70-87 tok/s | 131-143 tok/s |
| "Velocidad" aparente en ejecuciones agénticas (p50) | 343 tok/s (p10 153, p90 655) | 178 tok/s |
| Caché de prefijo | 95-98 % | 94-98 % |
| Prompt consumido por ejecución en L4 / L5 | **2-3× más** que DS | — |
| Coste por ejecución (L4 / L5) | 0,029 / 0,060 $ | 0,016 / 0,033 $ |

- **La "velocidad" agéntica de Inkling no es su velocidad de decodificación.** En respuestas de agente cortas el proveedor entrega ráfagas (hipótesis: decodificación especulativa con la cabeza MTP), así que la cifra no sirve para proyectar en local. La cifra útil es la de 70-87 tok/s del ensayo sin competencia.
- **Inkling es más barato por token pero no por tarea larga.** Hace más turnos y relee más contexto, y eso le lleva a pagar ~2× en L4-L5.
- **Razonamiento:** a esfuerzo `medium`, Inkling razona 51 tokens/turno de mediana frente a 99 de DS. La sonda de esfuerzo (`results/effort_probe.jsonl`) confirma que **sí escala con el esfuerzo**: 0 / ~3,2K / ~4,9K / ~8K tokens de razonamiento con none / low / medium / high.

---


## 3. Limitaciones de este benchmark (léase antes de decidir)

- **n pequeño**: 1-3 repeticiones por tarea, así que las diferencias de una ejecución no son significativas. Las robustas son el cuadrante (3 repeticiones), los datos indescubribles (3), L6 a ≥512K (6 por modelo) y la velocidad.
- **L5 salió más fácil de lo diseñado**: se previeron 30-120 min y se resolvió en 2-28 min. El horizonte largo real (horas, decenas de compactaciones) **no está probado**.
- **L6 está cerca del techo**, sobre todo en modo agéntico.
- **La velocidad aparente de Inkling en la nube** (ráfagas de 300-600 tok/s) no sirve para proyectar.
- **La métrica "verifica tras editar" no aplica a Inkling**: escribe los ficheros vía bash y casi no usa `edit`/`write` (8 ejecuciones medibles frente a 49).
- **Procesos huérfanos**: Inkling lanzó solvers en segundo plano que escaparon del kill del grupo de procesos al terminar su ejecución.
  - Fueron 3 `solve.py` de `l4_constraint_roster` y 1 de `l5_cuadrante_turnos`.
  - Estuvieron 2-3 h consumiendo ~4 núcleos del Mac durante las fases L6, L5 y l5x; se mataron al terminar.
  - No afecta a las latencias del LLM (son de la nube), pero sí pudo alargar algo el tiempo de herramientas de esas fases.
  - Además es una conducta del modelo que hay que contener en un uso 24/7: el arnés debe matar todo proceso cuyo cwd esté en el directorio de la tarea.
- **Hubo 4 errores de verificador y 1 de sandbox** (sección 1), corregidos de forma explícita. Puede quedar alguno más; las tareas con fallos idénticos en ambos modelos son las primeras sospechosas.

---

