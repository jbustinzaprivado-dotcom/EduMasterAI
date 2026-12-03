# Módulos de EduMaster.ai: cómo funciona cada uno y por qué se construyó así

Guía para entender y defender el sistema en la exposición. Cada módulo responde a:
- **Para qué sirve** y **quién lo usa**.
- **Cómo funciona**, paso a paso.
- **Dónde está el código**.
- **Por qué así:** la decisión tomada frente a las alternativas, con su número Dxx de
  [`fase-0/decisiones.md`](fase-0/decisiones.md) y la sección del Documento Maestro (§).
- **Cómo mostrarlo:** qué hacer en la demo para que se vea.

Para una explicación sin tecnicismos ver [`como-funciona.md`](como-funciona.md). Para operar el sistema, ver
[`runbooks.md`](runbooks.md).

---

## 0. Arquitectura general

**Cómo funciona.** El navegador carga una aplicación React (la web). Esa aplicación habla con una API FastAPI
(Python) mediante JSON. La API guarda todo en una base de datos relacional: SQLite en la demo y PostgreSQL en la CI.
La misma API entrega la web compilada, así que toda la plataforma tiene **una sola dirección pública**, que el
túnel de Cloudflare expone a Internet.

```
Navegador ──HTTPS──▶ Cloudflare Tunnel ──▶ API FastAPI (puerto 8000) ──▶ Base de datos
                                              │  └─ sirve la web compilada (React)
                                              └─ modelo de IA (pesos NumPy) en el mismo proceso
```

**Código.**
- `apps/api/app/modules/<dominio>`: un paquete por área de negocio.
- `apps/web/src/modules/<módulo>`: una carpeta por pantalla.
- `ml/`: dataset y entrenamiento del modelo.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Monolito modular** (un proceso con módulos separados, §6.1) | Microservicios | Un equipo pequeño y un solo PC. Los módulos ya están separados por dominio, así que separarlos en servicios más adelante no exige rehacerlos. |
| **Una sola puerta pública:** la API sirve la web (D03) | Web y API en dominios distintos | Evita CORS, cookies entre dominios y dos túneles. Además, la cookie de sesión puede ser `SameSite=Strict`. |
| **PC propio + Cloudflare Tunnel** (D03) | Hosting en la nube (Render, Railway, VPS) | Sin costo y sin límites de RAM para el modelo. HTTPS y protección ante ataques los pone Cloudflare. El PC no abre puertos en el router. |
| **FastAPI + SQLAlchemy + Alembic** (§6.1) | Django, Node/Express | Es lo que recomienda el documento. Python es el mismo lenguaje del modelo, valida con tipos (Pydantic) y genera OpenAPI automáticamente. |
| **React 19 + TypeScript + Vite + Tailwind** (D12) | Angular, Vue | Lo recomienda el §6.1. El tipado estricto evita errores entre la web y la API. |
| **SQLite en la demo y PostgreSQL en la CI** (D13) | Solo PostgreSQL | La demo se instala con doble clic, sin servidor de base de datos. La CI repite todas las pruebas sobre PostgreSQL, así que el código sirve para ambos. |

---

## 1. Autenticación y sesiones

**Para qué.** Saber quién es cada persona y mantener su sesión de forma segura. Lo usan todos.

**Cómo funciona.**
1. La persona escribe el código de institución, su correo y su contraseña. El correo es único dentro de cada institución (D09).
2. La API compara la contraseña con su hash PBKDF2-SHA256 de 600 000 iteraciones. Si algo falla, responde siempre el mismo mensaje genérico, para no revelar qué dato estaba mal.
3. Si es correcta, entrega dos llaves:
   - un **token de acceso** JWT que dura 15 minutos y la web envía en cada petición;
   - un **token de renovación** guardado en una cookie `httpOnly`, `Secure` y `SameSite=Strict`, que JavaScript no puede leer.
4. Cuando el token de acceso vence, la web pide uno nuevo con la cookie. El token de renovación **rota** en cada uso. Si alguien reutiliza uno viejo, señal de robo, se cierra toda la sesión.
5. Hay un límite de intentos: 10 por minuto por IP y correo, y 60 por minuto por IP (D46).

**Código.** `identity/router_auth.py`, `identity/service.py`, `core/security.py`, `core/rate_limit.py`. En la web: `lib/auth.tsx` y `modules/auth`.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **OAuth2 propio de la API** (D08) | Keycloak u otro proveedor OIDC | Keycloak es otro servidor que habría que instalar y exponer con un segundo túnel. El diseño es compatible con OIDC: más adelante se puede conectar el login institucional. |
| **Token corto + renovación en cookie** | Un solo token largo en `localStorage` | Un token en `localStorage` lo roba cualquier XSS. Aquí el de acceso vive en memoria 15 minutos y el de renovación no es accesible desde JavaScript. |
| **Límite por IP y correo** (D46) | Límite solo por IP | La simulación de un día de clases mostró que el límite por IP bloqueaba a la persona 11 de un aula con el mismo Wi-Fi. |
| **Código de institución en el login** (D09) | Solo correo | Así una misma persona puede tener cuentas en dos instituciones y nunca se mezclan. |

**Cómo mostrarlo.** Entrar con una contraseña errónea: el mensaje no dice qué falló. Recargar la página: la sesión sigue abierta.

---

## 2. Roles, permisos e instituciones (multi-tenant)

**Para qué.** Que cada persona vea y haga solo lo que le corresponde, y que una institución nunca vea a otra.

**Cómo funciona.**
- **Roles y permisos (RBAC).** Hay 8 roles (§3). Cada uno es una lista de permisos, como `course.manage`, `ml.approve` o `ops.read`. El catálogo vive en el código (`catalog.py`) y se sincroniza con la base al arrancar. Cada endpoint declara el permiso que exige con `require("permiso")`.
- **Por atributos (ABAC).** Además del rol se mira la relación con el dato: un docente solo ve sus ofertas y un estudiante solo sus matrículas. Todo pasa por `offerings_query`.
- **Separación de instituciones.** Cada tabla tiene `organization_id` y cada consulta filtra por la institución de quien pregunta. Un recurso de otra institución responde **404**, no 403, para no revelar que existe.
- **En la web.** Ocultar un botón es solo comodidad visual. La seguridad real está en la API.

**Código.** `identity/catalog.py`, `api/deps.py` (`require` y `get_principal`), `academic/service.py` (`offerings_query`), `tests/test_permisos_y_aislamiento.py`.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Columna `organization_id` en tablas compartidas** (D04) | Un esquema o una base de datos por institución | Con muchas instituciones, una base por institución multiplica las migraciones y los respaldos. La columna es lo más simple y se prueba con tests de aislamiento. |
| **Aislamiento en la aplicación, sin RLS por ahora** (D45) | Row Level Security de PostgreSQL | El §11 la plantea como frontera *adicional* opcional. La demo usa SQLite, que no tiene RLS. Queda como siguiente paso cuando haya datos reales. |
| **404 para otra institución** | 403 | Un 403 confirma que el recurso existe; un 404 no revela nada. |
| **Catálogo de permisos en el código** | Permisos editables desde la web | Los permisos cambian junto con el código que los usa. Así quedan versionados y probados. |

**Cómo mostrarlo.** Entrar como `admin@pacifico.demo` y abrir la URL de una oferta de ANDINO: responde 404. Entrar como estudiante: el menú no muestra Analítica, y si se fuerza la URL la API responde 403.

---

## 3. Bitácora de auditoría

**Para qué.** Registrar quién hizo qué y cuándo en toda acción crítica (§11.1). La revisan la auditoría y la administración, y cada persona puede ver su propia actividad.

**Cómo funciona.**
- Cada acción importante (login, cambio de rol, nota, certificado, aprobación de modelo, exportación) llama a `record()` en la **misma transacción**. Si la acción falla, tampoco queda registro.
- Cada registro guarda el actor, la institución, el recurso, los detalles, la IP real (cabecera `CF-Connecting-IP` del túnel) y el `correlation_id`.
- En PostgreSQL un *trigger* impide hacer UPDATE o DELETE: la bitácora solo crece.
- Se pagina por cursor, no por número de página, para que sea estable aunque lleguen registros nuevos.

**Código.** `audit/`, migración `0001_identidad_y_auditoria.py` (el trigger). En la web: `modules/audit`.

**Por qué así.** Se descartó registrar con un *listener* genérico de SQLAlchemy porque registra cambios técnicos, no acciones con significado ("aprobó el modelo X con esta nota"). El trigger hace que ni un error en la aplicación pueda alterar el historial.

**Cómo mostrarlo.** Aprobar el modelo y abrir **Actividad y auditoría**: aparece `model.published` con el actor y la hora.

---

## 4. Cursos, ofertas, matrículas y lecciones

**Para qué.**
- La administración crea cursos y abre ofertas: periodo, docente y cohorte.
- Los estudiantes avanzan por las lecciones.
- El docente edita el contenido.

**Cómo funciona.**
- **Estructura.** Un **curso** tiene unidades y actividades (lectura, video, práctica). Una **oferta** es una edición concreta del curso: periodo, docente y cohorte. Una **matrícula** une a un estudiante con una oferta.
- **Lecciones.** Son texto con formato ligero (títulos, listas, negrita, código), recursos y un enlace a video. Cada edición sube la versión y queda en la auditoría (D36).
- **Progreso.** Se recalcula con cada evento de aprendizaje (módulo 5): es el porcentaje de actividades obligatorias completadas.

**Código.** `academic/router.py`, `academic/lessons.py`, `academic/service.py`. En la web: `modules/courses` (`OfferingPage` y `LessonPage`).

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **La cohorte es un campo de la oferta** (D15) | Una entidad "grupo" aparte | Basta para asignar y filtrar. Si un grupo cursa varias ofertas juntas, se separa después. |
| **Texto con formato propio, nunca HTML** (D36) | Editor HTML enriquecido | Interpretar HTML del docente abre la puerta a XSS. Una prueba lo verifica. |
| **Video por enlace** | Subida de archivos | Subir archivos exige almacenamiento, antivirus y URLs firmadas (§11). Se pospuso hasta tenerlos. |

**Pestañas (D54).** La ficha del curso se ordena en Contenido · Estudiantes y riesgo · Recomendaciones · Certificados; el estudiante solo ve Contenido. La pestaña queda en la URL (`?seccion=estudiantes`), así la notificación de una alerta abre directo la lista.

**Cómo mostrarlo.** Como docente, editar una lección: la versión sube. Como estudiante, marcar una actividad: la barra de progreso avanza.

---

## 5. Eventos de aprendizaje (tracking)

**Para qué.** Registrar lo que hace el estudiante (sesión, lección vista, actividad iniciada o completada, minutos). Es la materia prima de los indicadores, la IA y la analítica.

**Cómo funciona.**
- El navegador genera un `event_id` único para cada evento y lo envía con `POST /learning-events`.
- Si el mismo evento llega dos veces, por ejemplo porque se cortó la red y se reintentó, la API lo reconoce y responde `duplicate: true` sin contarlo de nuevo. Eso es la **idempotencia** (§10.2).
- La duración se limita a 0–4 horas, para rechazar datos absurdos.
- La API solo acepta eventos propios, de cursos donde la persona está matriculada.

**Código.** `academic/router.py` (`ingest`) y `academic/service.py` (`ingest_event`).

**Por qué así.** Se descartó el "contador simple" (sumar 1 por petición) porque con reintentos de red infla los datos, y con ellos los indicadores y el modelo. El identificador lo genera el cliente porque es el único que sabe si está reintentando.

**Cómo mostrarlo.** La simulación (`scripts/simulacion.py`) reenvía cada evento de sesión y comprueba que se marca como duplicado. En la prueba del 19-11 fueron 20 de 20.

---

## 6. Evaluaciones y notas

**Para qué.** El docente crea evaluaciones, el estudiante entrega y el docente pone la **nota oficial**.

**Cómo funciona.**
- Cada evaluación tiene un tipo, un peso, una fecha límite y un número máximo de intentos. Los pesos de una oferta suman como máximo 100 %.
- La entrega fuera de plazo queda marcada como tardía.
- La nota usa la escala 0–20. Cuenta el mejor intento calificado y el promedio se pondera por peso (D18).
- Al calificar, el estudiante recibe el aviso **en vivo** (módulo 9).
- La página Evaluaciones agrupa por curso (D63): una sección por oferta (curso · cohorte, en orden alfabético) con sus evaluaciones por fecha límite, y un selector «Curso» con «Todos» por defecto. Cada encabezado cuenta las evaluaciones, las **por entregar** (estudiante) y las entregas **por calificar** (docente).

**Código.** `academic/router.py` (assessments, submissions, attempts). En la web: `modules/courses` y la página Evaluaciones.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Escala vigesimal (0–20)** (D18) | 0–100 | Es la escala usual en Perú. El máximo es configurable por evaluación. |
| **Agrupar por curso con selector** (D63) | Lista única por fecha; pestañas; separar por estado | Con varios cursos la lista única se veía desordenada. Agrupar mantiene el orden por fecha dentro de cada curso y el selector deja ver uno solo. |
| **Nota oficial separada de la IA** (§4.6) | Que la IA califique | Una nota decide cosas de la persona. La IA solo estima y apoya; la nota la pone una persona. |

---

## 7. Rutas de aprendizaje

**Para qué.** La coordinación arma una secuencia de cursos, por ejemplo "Analista de datos junior": PY-101 → DS-201 → ML-301, y la asigna a personas o cohortes.

**Cómo funciona.**
- Las etapas van en orden y cada una exige completar la anterior (prerrequisito secuencial). Una etapa puede exigir además una nota mínima.
- Editar una ruta publicada sube su versión.
- Las excepciones, como saltar un prerrequisito, necesitan un motivo y quedan auditadas.
- El estudiante ve su avance como una línea de tiempo, con las etapas bloqueadas hasta cumplir la anterior.

**Código.** `paths/` y en la web `modules/paths`.

**Por qué así (D32).** Se descartó un grafo libre de prerrequisitos (tipo "malla" con ramas) porque complica la interfaz y la explicación, y el documento solo pide secuencias. Las competencias se guardan como etiquetas hasta que existió el catálogo de habilidades.

---

## 8. Panel de resumen (dashboard)

**Para qué.** Una vista de cómo va la institución, los cursos del docente o el propio estudiante.

**Cómo funciona.**
- **Indicadores.** Cada KPI se calcula en el momento desde la base y muestra su **valor, la variación frente al periodo anterior, la fuente y la hora de cálculo** (§13.1, criterio 25).
- **Alcance según el rol.**

  | Rol | Qué ve |
  |---|---|
  | Administración | La institución |
  | Superadministración | Toda la plataforma |
  | Docente | Solo sus cursos (corregido el 19-11 en la simulación: los estudiantes y cursos también se cuentan solo de sus ofertas) |
  | Estudiante | Su resumen personal |

- **Contenido.** La composición sigue la imagen de referencia del manual (D39): la red neuronal con sus entradas y salidas, 4 indicadores principales, el progreso semanal, el mapa, la finalización, las habilidades, las recomendaciones, la actividad y la hoja de ruta.
- **Barra lateral.** Muestra la precisión real del modelo publicado y cuántas personas están conectadas.
- **Sin desplazamiento horizontal (D58).** En el Resumen, «Dominio de habilidades» usa `HeatmapTable compact`
  (6 competencias con más evidencias, niveles P · E · I · A · X con leyenda) y «Recomendaciones de IA» usa
  `MetricsTable compact` (lista de los 5 tipos con más sugerencias, con barra de aceptación). Las tablas completas
  siguen en Habilidades y Recomendaciones.
- **Tema y estilo (D57, D59).** Claro por defecto, botón sol/luna en la barra superior y en el login. Los colores
  salen de tokens por tema en `src/index.css` (`@theme inline` + `[data-theme]`); ningún componente escribe hex.

**Código.** `dashboard/router.py`. En la web: `modules/dashboard/DashboardPage.tsx` y `components/layout/AppShell.tsx`.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Datos reales, no los de la imagen** (D39) | Copiar las cifras de la referencia | El §1 prohíbe cifras inventadas. La imagen muestra "ingresos", pero aquí no hay facturación (§4.1), así que no se muestra. |
| **Gráficos SVG propios** (D17) | ECharts o Recharts | Pesan cientos de KB por el túnel. Los propios tienen leyenda, unidades, tooltip y estados vacío, carga y error. |
| **Tema claro por defecto con botón** (D57) | Solo oscuro (§5.1); seguir la preferencia del sistema | El oscuro no se leía en el proyector. El sistema del equipo de la exposición no es el del aula: se elige a mano y se recuerda. |
| **Variantes compactas en el Resumen** (D58) | Desplazamiento horizontal; quitar columnas en todas partes | Las columnas de 1/3 no caben tablas de 6 columnas; el detalle completo sigue en su página. |
| **Calcular en cada consulta** | Tablas de agregados precalculados | Con este volumen responde en menos de 100 ms (prueba de carga). Los agregados se justifican con millones de eventos. |

---

## 9. Notificaciones en tiempo real

**Para qué.** Avisar al instante, sin recargar: nota publicada, evaluación nueva, certificado, alerta, respuesta en un debate o modelo publicado.

**Cómo funciona.**
1. La acción, por ejemplo calificar, crea la notificación en la **misma transacción** (patrón Outbox).
2. Solo si la transacción se confirma, se publica al canal en vivo del destinatario. Nunca se anuncia algo que luego se deshizo.
3. El navegador mantiene abierta una conexión **SSE** (Server-Sent Events). El servidor envía un latido cada 15 s para que el túnel no la corte.
4. Si se corta, el navegador reconecta con `Last-Event-ID` y recibe lo que se perdió.
5. Cada conexión es de **un solo usuario**. No hay canal global con datos de todos (§10.4).

**Código.** `notifications/service.py` (broker y `after_commit`) y `notifications/router.py` (`/stream`). En la web: la campana de `AppShell` y `lib/live.tsx`.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **SSE** (D28) | WebSocket | El flujo es solo servidor → navegador. SSE es HTTP normal, pasa por el túnel sin configurar nada y el navegador reconecta solo. |
| **Token en la cabecera**, leído con un *stream* de fetch | Token en la URL (`?token=`) | La URL queda en logs e historial. Con la cabecera no. |
| **Broker en memoria** (D11) | Redis Pub/Sub | Con una sola instancia basta. Con varias instancias se cambia el broker por Redis sin tocar los módulos. |
| **Guardar y luego publicar** | Publicar directamente | Si se publica y la transacción falla, el usuario ve un aviso falso. |

**Cómo mostrarlo.** Abrir dos navegadores: el docente califica y a la estudiante le aparece el aviso al instante. En la simulación del 19-11, Valeria recibió así la respuesta a su debate.

---

## 10. Certificados

**Para qué.** Emitir constancias oficiales verificables por cualquier persona.

**Cómo funciona.**
- Al completar el curso con nota final ≥ 11/20 y al menos 50 % del peso calificado, el certificado se emite **automáticamente** (D29). Lleva un folio único, un PDF con código QR y un código de verificación.
- Cualquier persona puede comprobarlo en `/verificar/<código>` sin cuenta. La página muestra solo los datos mínimos y tiene su propio límite de consultas.
- Para anularlo hace falta un motivo. Si se reemite, el certificado nuevo queda enlazado al anterior. Todo se audita.

**Código.** `certificates/`. En la web: `modules/certificates` y `VerifyPage`.

**Por qué así.** Se descartó la emisión manual, porque es lenta y propensa a errores, y también una firma con blockchain, porque es complejidad sin beneficio para el caso. El QR que apunta a la verificación pública es lo que usan las universidades. Un certificado nunca se borra: se anula con motivo, para mantener la trazabilidad.

**Cómo mostrarlo.** Descargar el PDF y abrir su enlace de verificación en una ventana privada. En la simulación se emitieron 6 certificados automáticamente cuando 6 estudiantes terminaron su curso.

---

## 11. Mapa de progreso y comunidad

**Mapa.**
- Tiene dos vistas (D47):
  - **Mundo** (por defecto), como en la imagen de referencia: un mapa de puntos con la cantidad de estudiantes por continente. Hoy todos los estudiantes DEMO están en el Perú, así que solo brilla Sudamérica, con un punto por departamento.
  - **Perú:** el progreso promedio por departamento, como un **cartograma de mosaicos**, con un cuadrado por región.
- Las regiones con menos de 3 estudiantes no se muestran ni se nombran (**k-anonimato**, D30).
- Solo lo ven los docentes y la gestión.

| Alternativa | Por qué no |
|---|---|
| Mapa geográfico real (GeoJSON) | Pesa varios MB por el túnel. El mundo es una cuadrícula de puntos de 1,3 KB, dibujada como un solo trazo, y el Perú un mosaico. |
| Inventar alumnos en otros continentes para que se vea como la referencia | El §1 prohíbe cifras inventadas: los otros continentes muestran 0. |

**Comunidad.**
- Cada oferta tiene su espacio de anuncios y debates.
- Participan los matriculados, su docente y la gestión; la auditoría solo lee (D31).
- Moderar es **ocultar con motivo** y queda auditado; nunca se borra.
- Cada persona puede silenciar un curso.

| Alternativa | Por qué no |
|---|---|
| Foro general de toda la institución | Mezcla cursos y expone a personas ante gente con la que no comparten clase. |

**Código.** `dashboard/router.py` (`/geo`), `community/`. En la web: `modules/community`.

---

## 12. Analítica y exportación

**Para qué.** Ver nueve indicadores: participación, tiempo activo, días activos, entregas, entregas a tiempo, intentos, progreso, finalización y nota. Se pueden filtrar y exportar.

**Cómo funciona.**
- Cada indicador muestra **su definición publicada** (al pasar el cursor).
- Filtros: fechas, oferta, cohorte, docente y periodo.
- El detalle por estudiante lo ven la gestión, el docente (de sus ofertas) y la auditoría. El analista solo ve agregados (D33).
- Se exporta a CSV (con `;` y BOM, para que Excel lo abra bien), XLSX y PDF, con la fecha y los filtros en el encabezado. **Cada exportación queda auditada.**

**Código.** `analytics/`. En la web: `modules/analytics`.

**Por qué así.** Se descartó un BI externo (Metabase, Power BI) porque exige otro servidor y duplicar los permisos. Aquí la analítica respeta las mismas reglas de acceso que el resto del sistema.

---

## 13. Dominio de habilidades

**Para qué.** Mostrar el nivel de cada competencia, de 0 a 4, en un mapa de calor.

**Cómo funciona.**
- Las competencias forman un catálogo de dos niveles (área → competencia). Cada curso enlaza sus competencias y cada evaluación declara cuáles evidencia.
- El nivel **estimado** lo calcula un motor de reglas a partir de las notas y el avance.
- El nivel **validado** lo fija el docente con una nota de evidencia, y es el oficial (D34).
- Los dos niveles se muestran **por separado**: la estimación nunca se confunde con el juicio del docente.

**Código.** `skills/`. En la web: `modules/skills`.

**Por qué así.** El documento prevé una cabeza de la red para esto (cabeza B de §9.1), pero no hay validaciones de docentes suficientes para entrenarla. Mientras tanto, un motor de reglas explicable es más honesto que un modelo entrenado con pocos datos.

---

## 14. Dataset DEMO y modelo neuronal de riesgo de abandono

**Para qué.** Estimar qué estudiantes podrían abandonar, para que el docente actúe a tiempo.

**Cómo funciona.**
1. **Dataset sintético** (D06, D16). `ml/src/edumaster_ml/generate.py` simula unas 13 400 matrículas con comportamientos latentes: constantes, irregulares y en riesgo, con desconexión progresiva y pausas. Usa una semilla fija y una huella SHA-256, y siempre va rotulado DEMO.
2. **Variables sin fuga.** Solo usa hechos anteriores a la fecha de corte. El mismo código calcula las variables al entrenar y al predecir.
3. **Separación temporal por cohorte.** Entrena con las cohortes antiguas, valida con las intermedias y prueba con las más recientes. Así se simula predecir el futuro, no repartir al azar.
4. **Modelos.** Se compararon dos baselines (regresión logística y Gradient Boosting) con una **red multitarea**:
   - una rama densa para las 13 variables (10 de comportamiento y notas + el nivel del curso en 3 columnas);
   - una **GRU** para la secuencia semanal;
   - una capa de fusión;
   - y las cabezas de salida.
5. **Calibración Platt** (D25): un 70 % significa de verdad un 70 %. El umbral de alerta se elige en validación con recall ≥ 0,6.
6. **Regla de publicación** (D26): la red solo se elige si supera al baseline logístico en PR-AUC de validación sin empeorar el Brier. Ganó por poco: 0,625 contra 0,610 en prueba. Su ROC-AUC es del 86,6 %.
7. **Model card.** Recoge métricas por segmento, calibración, limitaciones y el historial de entrenamiento.
8. **Datos sintéticos frente a reales.** Con el dataset público OULAD (29 228 matrículas reales) la misma red reentrenada vence a la logística, pero el modelo sintético v1.0.0 aplicado sin reentrenar cae de 0,51 a 0,31 de PR-AUC: no transfiere bien y debe reentrenarse con la población real antes de usarse con ella.

**Código.** `ml/src/edumaster_ml/` (`generate.py`, `train.py`), `ml/registry/` (pesos y model card), `ml/tests/`.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Datos sintéticos rotulados** (D06) | Datos reales | No hay datos institucionales autorizados (Ley 29733). Lo sintético se reconstruye exacto y nunca se presenta como real. |
| **Comparar contra baselines con una regla fija** (D26) | Publicar la red porque "es más avanzada" | El §9.1 lo exige. Si la red no gana, se publica el baseline. La regla se fija **antes** de ver la prueba. |
| **GRU** | Transformer o LSTM | La secuencia es corta (semanas), así que una GRU basta con menos parámetros. Un Transformer sobreajustaría con estos datos. |
| **Partición temporal** | Partición aleatoria | La aleatoria mezcla futuro y pasado e infla las métricas. |
| **Pesos en Git (~90 KB) y dataset fuera** (D21) | DVC o MLflow | Para un solo modelo pequeño, DVC y MLflow agregan servidores sin beneficio. Quedan para cuando haya más modelos (D20). |

---

## 15. Publicación del modelo, alertas y vuelta atrás

**Para qué.** Que ningún modelo se use sin aprobación humana, y que sus alertas apoyen al docente sin etiquetar al estudiante.

**Cómo funciona.**
1. **Separación de funciones** (D23): el ML Engineer registra la versión y la administración de **cada institución** la revisa y la aprueba.
2. **Inferencia.** La API calcula con **NumPy** usando los pesos exportados (D24), sin PyTorch en el servidor. Una prueba verifica que NumPy da lo mismo que PyTorch.
   Cada matrícula se mide desde su **inicio efectivo** `max(inicio del curso, fecha de matrícula)` (D65, `service.features_for`): la inactividad y el atraso se cuentan desde ahí y no entran las evaluaciones vencidas antes. Así, quien se matricula hoy en un curso empezado hace 60 días sale con ~14-19 % y no con ~80 %. No cambia el cálculo de variables del entrenamiento (en el simulador ambas fechas coinciden), así que no hubo que reentrenar. Límite: una matrícula sin actividad está fuera de la población de entrenamiento; su riesgo es una extrapolación razonable.
3. **Alertas.** El docente ve el riesgo de sus estudiantes con los **factores que lo explican** y lo marca como atendido o descartado, siempre con una nota.
4. **El estudiante no ve su propio puntaje** (D22), para no etiquetarlo.
5. **Vuelta atrás** (D44): **Retirar** el modelo exige un motivo y queda auditado. Desde ese momento no salen alertas nuevas, el historial se conserva y la red vuelve al estado "Diseño".
6. **Datasets y entrenamiento desde la web** (integrado el 01/12 desde la copia del 30/11). La página Modelos de IA separa **Publicado** y **Candidatos** y trae un asistente de 4 pasos (Origen → Validar → Entrenar → Aprobar):
   - **Origen:** el catálogo DEMO (6 versiones v1…v6 con semilla, ficha y SHA-256) o una **ficha importada** (`.datasheet.json` y sus filas, con el esquema validado y la huella verificada). Importar no publica nada.
   - **Entrenar:** la API entrena un baseline logístico o la red GRU con NumPy (`ml/training.py`, `ml/gru_train.py`) y lo registra como **versión candidata** con sus métricas. Nunca publica: sigue haciendo falta la aprobación humana.
   - **Tamaño de la red (D64):** con «Red GRU», el paso 3 muestra el recuadro «Tamaño de la red» con «Neuronas por rama (tabular y temporal)» y «Neuronas de la fusión compartida», precargados desde `GET /api/v1/ml/training-options` (permiso `ml.read`: recomendado 12/16, límites 2-64 y el motivo). Una etiqueta indica **Recomendado** o **Experimental**, el botón «Volver al recomendado (12 / 16)» lo restaura y fuera de rango el botón Entrenar se deshabilita. Con la logística el recuadro no aparece (enviar neuronas da 422). La model card guarda `architecture` (`tab`, `gru`, `fusion`, `recommended`, `parameters`) y la auditoría `model.trained` también. La vista de capas lee el tamaño real de los pesos. Se eligió 12/16 porque de 2 a 48 neuronas el PR-AUC de prueba queda dentro del ruido (DEMO y OULAD) y rinde como 24/32 con un tercio de los parámetros; no se pueden agregar ni quitar capas.
   - **Correcciones del entrenamiento web (D64):** la calibración `_platt` ahora usa Newton con la hessiana de la log-loss y búsqueda de línea (antes divergía y saturaba las probabilidades, con umbral 0,99), y la retropropagación de la GRU toma el gradiente de la compuerta r después de la derivada de tanh. El modelo publicado v1.0.0 (PyTorch) no estaba afectado.
   - **Plantillas por nivel y política de riesgo por curso** (`ml/templates.py`), visibles para el docente; no cambian la predicción.
   - Permisos nuevos `dataset.import` y `dataset.template.manage`. Migraciones 0011-0013.
   - La red dibuja la topología **del modelo en uso** (un baseline logístico no se dibuja como la GRU) y los estados que la interfaz distingue los envía la API.

**Código.** `ml/service.py`, `ml/router.py`. En la web: `modules/ml/ModelsPage.tsx` y la vista de riesgo de la oferta.

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Inferencia con NumPy** (D24) | Servir el modelo con PyTorch o TorchServe | PyTorch pesa unos 700 MB y otro servicio complica la demo. NumPy da el mismo resultado en milisegundos (0,25 s el p95 por oferta). |
| **Aprobación por institución** (D23) | Una aprobación global | Cada institución decide si confía en el modelo con su propia población. |
| **Revisión humana obligatoria** (§9.8) | Acciones automáticas, como avisar al estudiante | Una predicción equivocada que llega automáticamente al estudiante puede desmotivarlo. |

**Cómo mostrarlo.** Seguir los pasos 1–4 y 14 del guion del README.

---

## 16. Recomendaciones e IA Tutor

**Para qué.** Decirle al estudiante "¿qué hago ahora?", siempre con el motivo, y medir si la sugerencia le sirvió.

**Cómo funciona.**
- El motor `reglas-v1` (D27, D55) genera diez tipos de sugerencia, todos con datos que el sistema ya tiene:

  | Tipo | Cuándo aparece |
  |---|---|
  | Siguiente actividad | La próxima actividad obligatoria del curso |
  | Entrega próxima | Una evaluación vence en 7 días y no se entregó |
  | Entrega vencida | Venció hace menos de 14 días sin entrega (aún se puede entregar como tardía) |
  | Mejorar nota | Quedan intentos y la mejor nota está bajo 14/20 (cuenta el mejor intento) |
  | Reforzar | Nota bajo 55 %: se sugiere la práctica de esa unidad |
  | Retomar | 7 o más días sin actividad (el riesgo solo sube su prioridad, D22) |
  | Competencia | Nivel estimado principiante o elemental con evidencia de notas (D34) |
  | Certificado | Avance de 70 % o más y algo concreto que falta para certificarse (D29) |
  | Ruta | El curso es la etapa que sigue en una ruta asignada y aún no se empieza (D32) |
  | Anuncio | Un anuncio del docente en el curso sin leer |

- Cada sugerencia dice **por qué va en ese lugar** («vence en 2 días», «46 días sin actividad») y, al cerrarse, **por qué se cerró** («La entregaste», «La fecha de entrega pasó»).
- El estudiante tiene un solo botón de acción por tarjeta («Entregar ahora», «Intentar de nuevo», «Ver mi nivel»…): ir a hacerlo cuenta como aceptar.
- El modelo de riesgo solo **sube la prioridad** de "retomar", sin mostrar el puntaje.
- Cada sugerencia pasa por los estados nueva, aceptada, descartada, completada y expirada. El estudiante puede marcarla como útil o no útil.
- Se mide la aceptación y la utilidad por tipo de sugerencia, no solo los clics.
- **Por rol (D55):** el estudiante tiene su bandeja (Vigentes · Historial · Cómo me han servido) y el IA Tutor queda
  para la pregunta rápida; el docente ve **Acciones sugeridas** calculadas en el momento (entregas por calificar,
  alertas sin atender, estudiantes sin entregar algo que vence, inactivos y competencias bajas en el grupo) y las
  sugerencias de cada estudiante; la gestión ve la aceptación por tipo, por semana y por curso, y los motivos de
  descarte más frecuentes para ajustar las reglas.

**Código.** `recommendations/engine.py` y `router.py`. En la web: `modules/recommendations` (IA Tutor y Recomendaciones).

**Por qué así.**

| Decisión | Alternativas | Por qué |
|---|---|---|
| **Reglas explicables primero** (D27) | Un recomendador aprendido desde el inicio | Sin feedback real no hay con qué entrenarlo. Las reglas funcionan desde el primer día y **recogen el feedback** que entrenará la cabeza D (ranking aprendido) más adelante. |
| **Un LLM tipo chatbot** | — | Puede inventar contenido, cuesta por uso y su motivo no es verificable. Aquí cada sugerencia sale de un dato concreto del estudiante. |

---

## 17. Visualizador de la red neuronal

**Para qué.** Explicar el modelo de forma visual: sus capas, su estado y sus métricas.

**Cómo funciona.**
- La topología **viene de la API**, no está dibujada a mano.
- Sin un modelo publicado, la red aparece en estado "Diseño". La animación es una "SIMULACIÓN DEMO" que el usuario inicia y que lleva ese rótulo (D14).
- **Por capas (D48):** al cargar, la red se arma una capa tras otra. La simulación envía una onda que recorre una capa por vez, de la entrada a la salida, y vuelve a empezar.
- **Liviana:** las conexiones de cada par de capas son un solo trazo y el halo es un círculo al 25 % del color de la capa, sin filtros por nodo ni efecto neón (D59). En cada cuadro solo se redibujan los pulsos.
- Respeta `prefers-reduced-motion`.
- Al hacer clic en una capa se ve su operación, sus unidades y su dimensión tensorial.

**Recorrido real de una predicción (D51, D52).**
- Es el mismo visualizador: arriba hay un selector de oferta y de estudiante. «Ver la arquitectura» muestra el
  plano; «Todos los estudiantes» recorre la red con el promedio del grupo; un nombre, con los datos de esa persona.
- El docente (o la administración o la auditoría) también llega desde **Ver su recorrido en la red** en la alerta.
- **Animación real:** la señal avanza capa por capa; los pulsos viajan solo por las conexiones reales, con tamaño
  según cuánto aportaron, y cada neurona se enciende al llegarle, con brillo según su activación. Pausa, repetir,
  velocidad y respeto al movimiento reducido.
- **Topología real (D53):** la rama tabular y el bloque temporal son paralelos, así que se dibujan en la misma
  columna (tabular arriba, temporal abajo) y la señal llega a ambas a la vez. Ninguna conexión cruza neuronas
  ajenas; una captura cuadro a cuadro de 26 recorridos (escritorio y celular) lo midió en cero.
- **Formas de ejecución (§4.10; reemplazan los modos de D53 desde el 01/12):** «Todas» propaga todas las
  variables; «Paso a paso» avanza una capa por clic; «Camino correcto» sigue la ruta desde la variable con mayor
  aporte real (o la que se elija) hasta la cabeza C y pide contrastarla con el seguimiento docente (§9.3).
  «Por turnos» (D60) recorre una variable tras otra en orden de aporte (primero los factores reales por su
  prioridad en el curso, como «Camino correcto»; luego el resto por intensidad), ~3 s por variable con el mismo
  camino que «Camino correcto»; muestra «Variable 3 de 8: …», se pausa y se detiene en la última. Con movimiento reducido muestra cada camino completo y avanza con «Siguiente».
  El control «Pesos permitidos» oculta conexiones débiles de la vista; no edita el modelo.
- La API repite la propagación hacia delante con los datos actuales y guarda la activación de cada capa. La
  probabilidad final es la misma que da el modelo publicado (una prueba lo verifica).
- Como no caben todas las neuronas (24 + 24 + 32 en v1.0.0; con un candidato web, el tamaño real que se lee de sus pesos, D64), se muestran **las que más aportaron**, de la salida hacia atrás: las 5 de
  fusión que más empujan la salida, las 6 tabulares y 6 temporales que más alimentan a esas, y las 7 variables que
  más alimentan a las tabulares, más la secuencia semanal. Si el factor principal del estudiante no está entre
  esas 7, se agrega como 8.ª entrada con su camino real, y «Camino correcto» y «Por turnos» empiezan por él (D61):
  el texto que lo nombra y el dibujo siempre coinciden.
  Esa entrada lleva un anillo coral y el rótulo «factor principal». Si la variable en foco vale 0, su tramo hacia la
  rama tabular va discontinuo y sin pulso, con la nota «Aporta por ausencia: el valor es 0», y «Pesos permitidos»
  nunca oculta el camino en foco (D62).
- Solo se dibujan conexiones que existen: la secuencia entra al bloque temporal, no a la rama tabular. El grosor es
  cuánto aportó; el verde sube la activación y el rosado la baja.
- No crea una alerta y queda en la bitácora (`prediction.traced`). El estudiante no lo ve (D22).

**Código.** `ml/router.py` (`/architecture` y `/enrollments/{id}/trace`), `ml/trace.py` y `modules/neural-visualizer`
(`TraceView.tsx`).

**Por qué así.** Se descartó una animación permanente "en vivo" porque haría creer que el modelo está procesando datos cuando no lo hace (§5.4, §13.1, criterio 27). Para ver la red trabajar de verdad está el recorrido real (D51), que usa valores calculados y no necesita el rótulo de simulación. Se descartó elegir las neuronas al azar o por posición: no explicarían nada de esa predicción.

---

## 18. Operación y seguridad

**Para qué.** Proteger la plataforma pública y saber si está sana.

**Cómo funciona.**
- **Cabeceras de seguridad** (D40): CSP que solo permite scripts propios, anti-clickjacking, HSTS cuando hay HTTPS y `no-store` en la API.
- **Límites** (D40, D49): 2 MB por petición y 600 peticiones por minuto por persona (IP + usuario), con un
  tope de 6 000 por IP para que un aula en el mismo Wi-Fi no se bloquee.
- **Pantalla Operación** (D41): latencia p50/p95/p99 por ruta, errores 5xx, conexiones en vivo, frescura de los datos y predicciones, comparadas con los objetivos del §10.5. Las rutas se registran por plantilla, sin identificadores, así que no hay datos personales.
- **Modelo de amenazas y revisión OWASP:** ver [`fase-7/seguridad.md`](fase-7/seguridad.md).

**Código.** `core/hardening.py`, `core/metrics.py`, `system/router.py` y `modules/operations`.

**Por qué así.** Se descartaron Prometheus y Grafana porque son dos servidores más para una sola instancia. Las métricas usan los nombres estándar, así que exportarlas después es directo.

---

## 19. Respaldo, carga y puesta en marcha

**Respaldo** (D42).
- `respaldo.bat` hace una copia en caliente cifrada con AES-256-GCM y la **prueba restaurándola** en una base temporal.
- Restaurar guarda antes la base actual, para poder deshacerlo.
- Objetivos: RPO de 24 h con una tarea diaria; RTO de minutos.

| Alternativa | Por qué no |
|---|---|
| Copiar el archivo de la base a mano | Si la API está escribiendo, la copia puede quedar corrupta. Además no se cifra ni se prueba. |

**Prueba de carga** (D43).
- `scripts/carga.py` simula usuarios por rol.
- Encontró un **bloqueo real**: el pool de 15 conexiones era menor que los 40 hilos de la API, y con carga todo se colgaba. Se corrigió.
- Resultados con 40 personas:

  | Operación | p95 | Objetivo | Cumple |
  |---|---|---|---|
  | Dashboard | 0,9 s | 2,5 s | ✅ |
  | Inferencia | 0,25 s | 0,8 s | ✅ |
  | Lectura común | 0,51 s | 0,5 s | En el límite |

**Simulación de un día real** (`scripts/simulacion.py`).
- Los 13 estudiantes avanzan, entregan y consultan al tutor; el docente califica y atiende alertas; se comprueban los controles de seguridad.
- Encontró dos problemas, ya corregidos:
  - el límite de inicio de sesión que bloqueaba a un aula (D46);
  - los indicadores del docente, que mostraban totales de la institución.

**Puesta en marcha** (D44).
- `demo.bat` ejecuta un **smoke test** antes de abrir el túnel. `comprobar.bat` lo repite cuando haga falta.
- Hay runbooks para cada situación: [`runbooks.md`](runbooks.md).

**Instalar en otro equipo** (D56).
- Guía única [`despliegue.md`](despliegue.md): requisitos, Git o ZIP, equipos sin administrador o con npm bloqueado,
  actualizar, trasladar los datos y problemas frecuentes.
- `instalar.bat` exige Python 3.12+ y ya no exige Node, porque la web viene compilada (D49). Se detiene con un
  mensaje claro si fallan las migraciones o los datos DEMO.
- `actualizar.bat` se niega a correr con la plataforma abierta; hace un respaldo verificado, `git pull --ff-only`
  (nunca borra cambios locales) e `instalar.bat`.
- `demo.bat` encuentra un `cloudflared.exe` portable en la carpeta del proyecto o en `tools\`.
- Probado con una instalación limpia en una carpeta nueva: 46 s, migraciones al día y smoke test en verde.

| Alternativa | Por qué no |
|---|---|
| Instalador `.exe` o Docker | Docker exige administrador y virtualización, que los equipos del centro de estudios no permiten; un `.exe` ocultaría lo que hace. Los `.bat` se leen y se repiten sin riesgo. |

---

## 20. Pruebas automáticas

| Nivel | Qué cubre | Herramienta |
|---|---|---|
| API (112 pruebas) | Reglas de negocio, permisos, aislamiento, IA (incluye tamaño de la red, convergencia de Platt, chequeo de gradiente numérico de la GRU y matrícula tardía, D64-D65), seguridad, respaldo | pytest, sobre SQLite y PostgreSQL |
| ML | Sin fuga de datos, etiqueta correcta, NumPy = PyTorch | pytest |
| Web (18 pruebas) | Componentes y formato seguro del texto | Vitest |
| E2E (39 recorridos) | La web real en un navegador: login, permisos, accesibilidad (axe), móvil, notas en vivo entre dos navegadores, IA, tamaño de la red en el asistente, recorrido de la red, certificados, analítica, operación y rollback | Playwright (D35) |

La CI de GitHub ejecuta los cuatro grupos en cada cambio.

| Alternativa | Por qué no |
|---|---|
| Cypress para E2E | Playwright maneja dos navegadores a la vez, que hace falta para la prueba de notas en vivo, y usa el Edge que ya está instalado en Windows. |
