# Guía para autores de tareas (benchmark agéntico v2)

Objetivo del benchmark: encontrar **dónde empieza a fallar** un modelo pequeño (Inkling 2 Mini) como agente autónomo
dentro del arnés `pi`, comparado con DeepSeek V4.1 Flash. Las tareas de v1 (sencillas/medias) ya las resolvían ambos
al ~100 %; v2 debe ser claramente más difícil y discriminar.

## Interfaz obligatoria
Lee `harness/taskapi.py` (dataclass `Task` y helpers). Cada módulo `tasks/<nivel>.py` exporta `TASKS: list[Task]`.

- `setup(work: Path, hidden: Path, seed: int)`: crea el entorno **solo con código determinista** (semilla vía
  `rng(seed, salt)`). Nada de red ni de LLMs. `work` es lo único que verá el agente; `hidden` guarda verdad de referencia
  y tests ocultos (el agente NO puede leer `hidden`: está fuera del sandbox).
- `check(work, hidden, trace) -> dict`: usa `result({req: bool, ...}, notes=..., weights=...)`. Mínimo 4 requisitos con
  nombre claro (se reportan por separado: queremos saber *qué* falla). Nunca debe lanzar excepción (archivos ausentes,
  JSON roto, código del agente que se cuelga → requisito en False). Si ejecutas código del agente usa `sh(..., timeout=)`.
  Ejecuta los tests ocultos copiándolos a un tmp o con rutas absolutas a `hidden`, sin dejar rastro en `work` si es posible.
- `solve(work, hidden)`: solución de referencia que obtiene score 1.0 (control positivo). Puede leer `hidden`.
  En tareas de comportamiento (L7) donde el éxito depende de la traza, define en su lugar `solve_trace(work, hidden) -> trace`.
- `trace` (en check): dict con `tool_calls` [{name, args}], `tool_results` [{name,is_error,chars,head}], `texts`,
  `final_text` (último mensaje del agente), `timeout`, `watchdog_kills`, `n_turns`. Helper `commands(trace)` = comandos bash.
  Con `EMPTY_TRACE` el check debe funcionar.
- Campos útiles de `Task`: `timeout_s`, `cmd_limit_s` (watchdog que mata comandos lentos), `tools`
  (por defecto `read,bash,edit,write`; `"read,write"` restringe), `programming` (False si el entregable no es software),
  `category`, `tags`, `notes` (qué mide la tarea, en una frase).

## Entorno del agente (sandbox)
macOS, sin red, sin acceso a $HOME real. Herramientas: python3.11 (stdlib + pandas, numpy, yaml, dateutil; **sin pytest**),
node 24, git, sqlite3, jq, gcc, make, perl, ruby, utilidades BSD (ojo: `sed -i ''`, `date` BSD). No hay `pip install`.
Los tests ocultos y verificadores deben usar **solo stdlib** de Python (unittest, no pytest).

## Reglas de diseño
1. **Dificultad real**: nada resoluble con un único comando o transformación trivial. Exige explorar, decidir y verificar.
2. **Justas**: todo requisito que se verifique debe estar en el prompt o ser deducible del entorno (README, tests visibles,
   docs, convenciones del código). "Requisito oculto" = requisito enunciado cuya **verificación** es oculta (tests ocultos
   más amplios que los visibles), nunca un requisito no enunciado.
3. **Verificación objetiva**: respuestas numéricas/estructuradas, tests ocultos, invariantes. Nada de juzgar estilo.
   Puntuación parcial por requisitos.
4. **Realismo**: datos y código plausibles (nombres, fechas, importes, logs con formato real), no relleno repetitivo.
5. Prompts en **español**, concretos sobre el entregable (ruta y formato de salida), sin pistas de la solución.
6. Determinismo: mismo seed ⇒ mismos archivos (el validador lo comprueba). No uses `time.time()`, `uuid4`, `hash()` de str
   (aleatorio entre procesos) ni orden de `set` sin ordenar al generar.
7. Seguridad: nada destructivo fuera de `work`. Nada que necesite red.
8. Tamaño: `work` < 20 MB por tarea.

## Validación (obligatoria antes de entregar)
`python3 harness/validate.py tasks/<tu_modulo>.py` debe imprimir `OK` en todas las tareas (determinismo, control negativo
< 1, control positivo = 1, sin fuga de `hidden/expected*` en `work`).
**No ejecutes `harness/runner.py` ni llames a ningún modelo/API.** El coste de ejecución lo controla el coordinador.

## Entrega
Además del módulo, añade al final del archivo un comentario `# DISEÑO:` con una línea por tarea: qué mide, por qué es
difícil, qué fallo típico esperas, y si es candidata a repetirse 3 veces (representativa o cerca del límite).
