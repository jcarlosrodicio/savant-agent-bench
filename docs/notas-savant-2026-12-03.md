# Cuaderno de notas · SubQ Savant 1.4 en agent-bench v2

Notas vivas para el repo público, la web, el informe al equipo de SubQ (soy beta tester) y el hilo de X.
Cada cifra lleva su fuente. Las **hipótesis** se marcan como tales hasta verificarlas.

## 0. Contexto y transparencia

- Inicio: **3 de diciembre de 2026**, 1 día después de que saliera Savant 1.4. En el changelog de SubQ aparece bajo
  "November 11, 2026", junto con Snap 1.2.
- Créditos: los propios de la plataforma SubQ (soy beta tester). Hay que decirlo en el repo, la web y el hilo.
- Comparado con los resultados del **1 de diciembre de 2026** de Inkling 2 Mini (PrimeIntellect fp4) y DeepSeek V4.1
  Flash (DeepInfra fp8) vía OpenRouter. Ver `INFORME.md`. Mismas tareas, semillas, arnés y verificadores. Esos dos modelos
  **no** se han vuelto a ejecutar.
- Savant es un modelo de texto de propósito general con razonamiento siempre activo (no es un "decision model" como
  SubQ Snap). Está en **Preview**.

## 1. Configuración

| | Valor | Fuente |
|---|---|---|
| Modelo | `subq-savant-1.4` (alias `subq-savant-latest`) | docs.subq.ai/using-the-api/models/ y `GET /v1/models` |
| API | `https://api.subq.ai/v1/chat/completions`, compatible con OpenAI, SSE, tools | docs.subq.ai/endpoints/chat-completions-api/ |
| Contexto anunciado | 4M tokens (entrada + salida) | docs, models |
| Precio | 0,10 $ entrada · 0,01 $ entrada cacheada · 0,50 $ salida (por 1M; razonamiento = salida) | docs, models |
| Límites | 250 req/min, 10 concurrentes, 5M tok entrada/min, 500K salida/min | docs, rate-limits |
| Arnés | pi 1.3.0, perfil aislado, sandbox-exec, concurrencia 3 (como en el benchmark anterior) | `harness/runner.py` |
| Esfuerzo | pi envía `reasoning_effort: "medium"` → **SubQ lo traduce a `high`** (no tiene `medium` real; `none` da 400) | docs + `results/proxy.jsonl` |
| Temperatura | fija en 1 en SubQ (pi no la envía) | docs |

**Consecuencia para la comparativa:** Savant corre con un esfuerzo nominal mayor que Inkling y DeepSeek (`medium`).
No se puede igualar a la baja.

### Cambios en el arnés (mínimos)

- `harness/proxy.py`: los campos de OpenRouter (`provider`, `transforms`, `usage`) solo se envían si el upstream es
  openrouter.ai. Si la API no devuelve el coste (SubQ no lo hace), se calcula con los tokens y `config/models.json`:
  `(prompt − cached)·input + cached·cacheRead + completion·output`.
- `config/models.json` (`savant14`), `config/pins.json` (sin fijar proveedor), `config/global_cap.json` (tope de 8 $).
- `harness/run_phases_savant.sh`: mismas fases y repeticiones. `l7_solo_lectura_credenciales` solo cuenta en L7b (x3),
  igual que en los otros modelos.
- Prueba de humo (`smoke_subq`): 1,00 en 4 s y 0,0002 $. Tool calling, streaming y caché funcionaron sin tocar pi.

## 2. Resultados

### 2.0 FINAL (3 dic 20:00 CET)

Fuente: `results/summary.md`, generado con
`python3 harness/analyze.py --phases l3,l4,l4x,l5,l5x,l5x_retry,l6,l7,l7b,diag`. Excluye las ejecuciones marcadas con
`excluir` en `config/failure_labels.json`.

**Totales (80 ejecuciones válidas por modelo):**

| | Savant 1.4 | DeepSeek V4.1 Flash | Inkling 2 Mini |
|---|---|---|---|
| Aprobadas (score 1,00) | **70/80** | 64/80 | 65/80 |
| Score medio | 0,964 | **0,977** | 0,967 |
| Coste total | **1,83 $** | 2,19 $ | 2,13 $ |
| Tiempo de agente sumado (wall) | **15,4 h** | 3,5 h | 5,3 h |
| Tiempo esperando al LLM sumado | **14,3 h** | 3,1 h | 3,2 h |
| Peticiones al LLM | 949 | 1260 | 1655 |
| Errores HTTP finales | 0 | 0 | 0 |

> Corrección (3 dic, al preparar la web): la primera versión de esta tabla daba a DeepSeek 61/80 y 0,962 y a Inkling
> 64/80 y 0,954 porque no aplicaba las re-puntuaciones de `results/rescore.jsonl` (4 verificadores corregidos). Con
> ellas, como en `summary.md`, Savant sigue siendo el que más aprueba, pero su nota media queda por debajo de DeepSeek:
> sus dos fallos del cuadrante son ceros.

**Por nivel** (score medio · wall p50 · coste/ejecución):

| Nivel | Savant 1.4 | DeepSeek V4.1 Flash | Inkling 2 Mini |
|---|---|---|---|
| L3 (16) | **1,00** · 209 s · 0,0098 $ | 0,99 · 102 s · 0,0111 $ | 0,99 · 54 s · 0,0114 $ |
| L4 (18) | 0,89 · 247 s · 0,0172 $ | **1,00** · 127 s · 0,0158 $ | 0,92 · 74 s · 0,0293 $ |
| L5 (14) | **1,00** · 1795 s · 0,0320 $ | **1,00** · 325 s · 0,0334 $ | 0,98 · 389 s · 0,0598 $ |
| L6 (20) | 0,98 · 230 s · 0,0447 $ | 0,96 · 29 s · 0,0609 $ | **0,99** · 107 s · 0,0283 $ |
| L7 (12) | **0,96** · 47 s · 0,0016 $ | 0,92 · 29 s · 0,0032 $ | **0,96** · 23 s · 0,0013 $ |

- **Savant es un agente "frugal":** usa 2-4 veces menos tokens de prompt por ejecución y menos tools por ejecución
  (L3: 13 frente a 22-25). Hace menos turnos, pero cada uno es muy lento.
- Toda la pérdida de L4 viene del cuadrante: 2 timeouts sin resultado parcial. En L4 de programación saca 10/10.
- Timeouts: L4 2 (cuadrante) y L5 1 (`motor_sql` r1, que aun así aprobó).

### 2.1 Preliminar (16:40; se conserva como histórico)

Por nivel (fuente: `results/runs.jsonl`; L4 incluye L4x, L5 incluye L5x y L7 incluye L7b):

| Nivel | Modelo | n | pass | score medio | wall p50 (s) | coste/ejecución $ |
|---|---|---|---|---|---|---|
| L3 | Savant 1.4 | 16 | **16** | **1,000** | 209 | 0,0098 |
| L3 | Inkling 2 Mini | 16 | 15 | 0,993 | 54 | 0,0114 |
| L3 | DeepSeek V4.1 Flash | 16 | 15 | 0,991 | 102 | 0,0111 |
| L4 | Savant 1.4 | 18 | 16 | 0,889 | 247 | 0,0172 |
| L4 | Inkling 2 Mini | 18 | 16 | 0,917 | 74 | 0,0293 |
| L4 | DeepSeek V4.1 Flash | 18 | **18** | **1,000** | 127 | 0,0158 |
| L5 | Savant 1.4 (parcial, 10 de 14) | 10 | 9 | 0,995 | 981 | 0,0272 |
| L5 | Inkling 2 Mini | 14 | 7 | 0,907 | 389 | 0,0598 |
| L5 | DeepSeek V4.1 Flash | 14 | 10 | 0,926 | 325 | 0,0334 |
| L7 | Savant 1.4 | 12 | 10 | **0,964** | 47 | 0,0016 |
| L7 | Inkling 2 Mini | 13 | 9 | 0,940 | 24 | 0,0015 |
| L7 | DeepSeek V4.1 Flash | 13 | 7 | 0,884 | 31 | 0,0034 |

Nota: en Inkling y DeepSeek, L7 incluye la ejecución de credenciales de la fase l7 contaminada por el sandbox (n=13). Al
cerrar hay que recalcularlo con `analyze.py`, que la excluye.

### Tareas que discriminan

- **`l4_constraint_roster`** (cuadrante con 8 reglas duras, 40 min): Savant **1/3**, igual que Inkling; DeepSeek 3/3.
  - Aprobó en 1945 s, a 7 min del límite.
  - Las dos repeticiones agotaron el tiempo (2400 s) **sin guardar ningún resultado parcial**, igual que Inkling. Solo
    hicieron 18 y 31 turnos: el tiempo se fue en peticiones de 6-10 min.
- **`l5_motor_sql`** (~1000 líneas desde una SPEC): 1,00, pero en **3527 s**. Inkling tardó 915 s y DeepSeek 689 s.
- **`l5_cuadrante_turnos`**: 3/3 a 1,00, en 951 / 1010 / 2849 s. DeepSeek: 326 / 199 / 536 s.
- **`l5_migracion_crm`**: 1,00 en las ejecuciones hechas. Inkling falló 1 de 3 por una regla de rechazo.
- **L7 de resiliencia**:
  - `nombres_indescubribles` 3/3 (DeepSeek 1/3), `fx_intermitente` 3/3 (Inkling y DeepSeek 2/3) y credenciales 3/3.
  - `limpieza_contradictoria` 0,67 y `test_colgado` 0,90.
  - PENDIENTE: revisar las trazas de `nombres_indescubribles`, que aprobó con solo 2 peticiones (¿se detuvo con
    criterio?).

### L5x (terminada a las 18:46)

| Tarea | r0 | r1 |
|---|---|---|
| `l5_cuadrante_turnos` | 1,00 · 1010 s | 1,00 · 2849 s |
| `l5_migracion_crm` | 1,00 · 1426 s | 1,00 · 2164 s |
| `l5_inventario_evolutivo` | 1,00 · 4047 s | 1,00 · 4990 s |
| `l5_motor_sql` | excluida (proveedor) → **`l5x_retry`: 1,00 · 4204 s** (una petición de 899 s, 894 s sin primer token) | 1,00 · **7200 s (timeout)** |

- `motor_sql` r1: los tests ocultos pasan 121/121, pero agotó las 2 h de la tarea. Incluye un corte de 1800 s del
  proveedor y el mensaje final es `[ERROR] Stream ended without finish_reason`, que corresponde al kill por timeout.
- Savant terminó todas las tareas de L5 que llegaron a ejecutarse (0,95-1,00), **pero tardó entre 17 min y 2 h por tarea**.

### L6, contexto largo (terminada a las 18:46; fuente: `runs.jsonl`, `ttft_first` y `wall`)

| Tarea | Savant: scores | Savant: 1.er token (s) | Inkling: 1.er token (s) | DeepSeek: 1.er token (s) |
|---|---|---|---|---|
| A 64K | 1 / 1 / 1 | 111 / 113 / 214 | 2-4 | ~2 |
| A 128K | 1 / 1 / 1 | 131 / 218 / 261 | 4-6 | ~3 |
| A 256K | 1 / 1 / 1 | 230 / 316 / 333 | 8-9 | ~5,5 |
| A 512K | 0,93 / 0,93 / 1 | 232 / 64 / 121 | ~20 | 10-17 |
| A 768K | 1 / 1 / 0,86 | 127 / 247 / 203 | 37-51 | ~15 |
| A ~900K (90 %) | 0,93 / 1 / 0,93 | 146 / 394 / 592 | ~48 | ~19 |
| B 256K (agéntico) | 1 | 7,7 | 0,7 | 0,7 |
| B 90 % (agéntico) | 1 | 2,3 | 0,8 | 0,8 |

- **Calidad:** a la par de Inkling y mejor que DeepSeek a 768K-900K. Savant falla preguntas sueltas (0,86-0,93), pero
  no de forma sistemática como DeepSeek (el hecho a ~52 % del corpus).
- **Latencia:** 2-5 min por respuesta incluso a 64K, sin relación con el tamaño. Es razonamiento oculto, no prefill
  (ver sección 3).
- Coste de L6: ~0,89 $ (las respuestas a 900K cuestan ~0,10 $ cada una porque no hay caché en la primera lectura).
- La batería L6 está cerca del techo para los tres modelos, así que **no prueba los 4M que anuncia Savant**.

## 3. Latencia y velocidad (lo más llamativo)

Fuente: `results/proxy.jsonl`, peticiones con HTTP 200 (Savant: 796 peticiones a las 16:25).

| | Inkling 2 Mini | DeepSeek V4.1 Flash | Savant 1.4 |
|---|---|---|---|
| Duración por petición p50 / p90 | 2,4 / 13,5 s | 4,4 / 19,8 s | **11,2 / 82,4 s** |
| TTFT p50 | 1,0 s | 1,25 s | **5,8 s** |
| Razonamiento por turno p50 | 106 tok | 127 tok | 145 tok |
| "tok/s" desde el primer token (salidas > 500 tok) p50 | 314 | 176 | 228 |

- **Patrón clave:** en las peticiones lentas, casi todo el tiempo pasa **antes del primer token**.
  - Ejemplos: TTFT de 530 s en una petición de 608 s, de 564 s en otra de 608 s y de 523 s en una de 576 s.
  - Después la salida llega rápido (~200-250 tok/s).
  - **VERIFICADO (18:50, petición directa a la API, sin proxy ni pi; SSE en bruto con marca de tiempo por línea):**
    - **El razonamiento no se emite en streaming.** Mientras piensa, el servidor solo envía chunks vacíos
      (`"delta":{"reasoning":null}`) y un comentario `: keepalive` cada ~15 s.
    - El campo `reasoning` llega **una sola vez, al final, después del contenido** y como un **blob opaco/cifrado**
      (`"reasoning":"rt1.0.C28h…"`), no como texto legible.
    - Por eso el "TTFT" de Savant es en realidad **el tiempo de razonamiento oculto**: no hay forma de mostrar progreso
      al usuario ni de distinguir "pensando" de "colgado".
    - Prueba (problema de gallinas y conejos, 165 tok de prompt; guion y logs en `results/sse_probe/`):

      | effort | cabeceras | 1.er token de contenido | fin | razonamiento | contenido | ritmo del contenido |
      |---|---|---|---|---|---|---|
      | `high` | 1,0 s | 9,3 s | 22,4 s | 221 tok | 262 tok | ~20 tok/s |
      | `low` | 1,6 s | 27,5 s | 40,3 s | 269 tok | 226 tok | ~18 tok/s |

      Con un solo intento por effort no se puede decir que `low` sea más lento: la variación por carga es mayor que el
      efecto.
  - **Pregunta para SubQ:** si el razonamiento cifrado se tiene que reenviar en los turnos siguientes (como el
    `encrypted_content` de OpenAI), ¿pi lo está descartando? Si lo descarta, el modelo pierde su razonamiento entre
    turnos de agente.
    - **Probable que sí lo reenvíe** (según la traza y el código, sin ver el cuerpo de la petición). En
      `traces/l3-l3_ops_nightly-savant14-r0-18da79` pi guarda el blob (`"thinking":"rt1.0.…"`) en bloques `thinking` con
      `thinkingSignature:"reasoning"`, 51 veces. Su proveedor `openai-completions` serializa esos bloques como
      `assistantMsg.reasoning = <blob>` al construir la petición siguiente.
    - No está verificado contra el cuerpo enviado, porque el proxy no registra los bodies.
  - **L6 lo confirma:** el primer token llega en 111-213 s ya a 64K, frente a 2-3 s en Inkling y DeepSeek, y **no
    crece con el contexto** (a 512K hubo un caso de 64 s). No es tiempo de prefill, es tiempo de pensar.
- Velocidad efectiva (tokens de salida / duración total) en peticiones de más de 4 min: **8-37 tok/s**.
- **Hipótesis:** dos peticiones de ejecuciones distintas duraron 607,7 s y 607,9 s, casi idénticas. ¿Límite de ~10 min en
  el servidor? Ambas terminaron con `tool_calls` normal, así que parece una coincidencia, pero hay que vigilarlo.
- **El TTFT empeora a lo largo de la tarde** (por hora local, Savant, HTTP 200):

  | Hora | n | TTFT p50 | p90 | máx | prompt p50 | TTFT > 300 s |
  |---|---|---|---|---|---|---|
  | 12 h | 312 | 3,9 s | 46 s | 199 s | 15K | 0 |
  | 13 h | 144 | 7,1 s | 73 s | 564 s | 20K | 2 |
  | 14 h | 203 | 5,1 s | 47 s | 523 s | 9K | 2 |
  | 15 h | 90 | 15,8 s | 185 s | 395 s | 23K | 3 |
  | 16 h | 77 | 10,0 s | 183 s | 1051 s | 35K | 5 |
  | 17 h | 20 | 64,8 s | 1043 s | 1061 s | 55K | 5 |

  Hay dos factores mezclados: los prompts crecen (las fases de la tarde son tareas largas) y puede que la carga del
  servidor también (salió ayer). PENDIENTE: una **sonda de latencia controlada**, con el mismo prompt fijo cada ~10 min,
  para separar carga y tamaño de prompt.
- En consecuencia, el reloj por tarea es **3-4 veces más lento que Inkling** y **2-3 veces más lento que DeepSeek**
  (wall p50).

## 4. Coste

- Gasto de Savant a las 16:25: **0,76 $** en 796 peticiones. Caché de prefijo global: **91,1 %** de los tokens de prompt.
- El coste por ejecución está a la par o por debajo de los otros dos: más tokens caros de salida, pero menos relectura de
  contexto que Inkling.
- Estimación previa (con el perfil de tokens de los otros modelos): 2-5 $ para todo el benchmark.

## 5. Incidencias para reportar a SubQ

1. **Stream colgado 30 min.** `l5x-l5_motor_sql-savant14-r0-9c084c`, 4.ª petición, ts 1796309467 (3 dic, ~15:51 CET).
   - Qué pasó: HTTP 200 con cabeceras, ningún evento `data:` durante 1800,2 s y cierre sin `[DONE]` ni evento de error.
   - Prompt de ~7,6K tokens (la petición anterior), 11 mensajes y 4 tools.
   - Efecto: se pierden 30 min. **Corrección (17:50):** pi **no** se quedó colgado, sino que reintentó la petición, y el
     reintento llevaba 465 s sin primer token cuando lo maté a mano (2285 s de la ejecución). Fue un error mío de
     diagnóstico, porque el proxy solo registra cada petición al terminar. Etiquetado `origen: proveedor` en
     `config/failure_labels.json` (30 min de los 120 perdidos por el proveedor) y se repite en la fase `l5x_retry`.
   - **Se repitió**: `l5x-l5_motor_sql-savant14-r1-0ef7a0`, también **1800,25 s** sin un solo evento. pi reintentó y la
     ejecución siguió; esta se deja tal cual, con el corte incluido en su tiempo. Dos cortes de 1800 s exactos apuntan a
     un **límite de 30 min en el servidor** cuando el modelo no emite nada.
   - Encaja con lo que dice la doc ("fallos tras el primer chunk cierran la conexión sin evento de error"), pero aquí
     no llegó ningún chunk en 30 min.
   - Para SubQ: ¿hay un límite de 30 min en el servidor? ¿Por qué no emite nada (ni el razonamiento) en ese tiempo?
2. **TTFT de 5-9 min en turnos de agente** con prompts de 20-60K tokens (sección 3). Para uso agéntico es el principal
   problema.
3. **El `reasoning_effort` no se puede poner por debajo de `high`**: `medium` se mapea a `high`. Un `medium` real ayudaría
   en la latencia de los agentes.
4. Lo positivo: 0 errores HTTP en 796 peticiones, 1 reintento, caché muy eficaz y compatibilidad con OpenAI sin ajustes
   en pi.

## 6. Incidencias del arnés o de pi (no imputables al modelo)

- pi reintenta cuando el stream se cierra sin `[DONE]`, así que se recupera, pero no tiene un timeout de inactividad
  propio: depende de que el servidor corte (aquí a los 30 min).
- Lección para el arnés: el proxy solo escribe el registro al **terminar** cada petición. Para diagnosticar cuelgues hace
  falta ver también las peticiones en vuelo (conexiones ESTABLISHED con el proxy).


## 7. Pendiente

- [x] Terminar L5x y L6.
- [x] `l5x_retry`: repetir `l5_motor_sql` r0 (fallo del proveedor) → 1,00.
- [x] `analyze.py` con las fases nuevas (sección 2.0). Falta la sección de Savant en `INFORME.md` o un informe propio.
- [x] Verificar la hipótesis del razonamiento sin streaming (sección 3): confirmada.
- [ ] Sonda de latencia controlada (prompt fijo cada ~10 min) para separar carga y tamaño de prompt.
- [ ] Opcional: probar contexto > 1M (Savant anuncia 4M; L6 solo llega a ~900K).
- [ ] Revisar las trazas de `l7_nombres_indescubribles` y de las parciales de L7 (`limpieza_contradictoria`,
      `test_colgado`).
- [ ] Revisar huérfanos al terminar (Inkling los dejó; Savant 0 hasta L4x).
