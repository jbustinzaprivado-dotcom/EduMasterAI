# Frontend v2: tema claro, estilo editorial y dashboard sin desplazamiento

**Estado: Decidido** (01/12/2026, con el usuario). Decisiones D57, D58 y D59 en `docs/fase-0/decisiones.md`.

Por qué: en la exposición, el proyector no permitía leer casi nada del tema oscuro. El dashboard tenía tablas con barra de desplazamiento horizontal que escondían columnas. Además, el estilo copiaba tanto la imagen de referencia que resultaba común.

> **Desviación del Documento Maestro.** §5.1 fija una paleta oscura (#06152B, azul eléctrico, cian, violeta, brillos). Esta especificación la reemplaza por una identidad propia con tema claro por defecto. Se mantiene todo lo demás de §5: la composición del dashboard (§5.2), los colores *por función* de la red (§5.3: entrada, proyección, ocultas, temporal, salidas), las reglas de animación (§5.4), WCAG AA y la tipografía Inter para el texto.

---

## 1. Temas (D57)

- Dos temas: **claro** (por defecto) y **oscuro**. Se elige con un botón sol/luna en la barra superior, junto a las notificaciones. Si el tema actual es claro, el botón muestra el ícono `Moon` y su `aria-label` es «Cambiar a tema oscuro»; en el tema oscuro, al revés.
- La elección se guarda en `localStorage` con la clave `edumaster.theme` (`"light"` | `"dark"`). Sin valor guardado se usa **claro**; no se sigue la preferencia del sistema.
- El tema se aplica con `data-theme="light|dark"` en `<html>`. Para que no haya un parpadeo oscuro al cargar, el atributo se pone **antes** de React con un script propio pequeño: `public/theme-init.js`, cargado en el `<head>` de `index.html`. No puede ser un script en línea porque la CSP (D40) solo permite scripts propios.
- `<meta name="theme-color">` se actualiza con el color `bg` del tema elegido.
- La pantalla de inicio de sesión también respeta el tema. Allí el botón va en la esquina superior derecha.

### Mecanismo de tokens

Se mantienen los **nombres** de los tokens actuales para no tocar cada `className` (`bg`, `surface`, `surface-2`, `primary`, `cyan`, `violet`, `teal`, `danger`, `warning`, `text`, `muted`, `line`). Cambia su significado y su valor:

- En `@theme inline` de `src/index.css`, cada `--color-x` apunta a una variable de tema (`--color-bg: var(--t-bg)`, etc.). `:root, [data-theme="light"]` y `[data-theme="dark"]` definen esas variables.
- Tokens nuevos: `on-primary` (texto sobre botones primarios), `accent` (coral, solo decorativo), `sky` (azul claro para la capa de proyección de la red, §5.3) y `font-display`.
- **Ningún componente escribe colores sueltos** (hex, `rgb()`, `text-white`, `#1a8cf0`…). Hoy hay ~95 en 20 archivos: gráficos, red neuronal, recorrido, mapas, heatmap, botones y login. Todos pasan a tokens:
  - En SVG: `fill="var(--color-muted)"`, `stroke="var(--color-line)"`.
  - Con transparencia: clases `/NN` de Tailwind o `color-mix(in srgb, var(--color-x) NN%, transparent)`.
  - Si algún código concatena un hex con un alfa (`${color}33`), se cambia por `color-mix`.
- Las series de los gráficos reciben `color: "var(--color-cyan)"` y similares, no hex.

### Paleta (valores *provisionales*; se pueden afinar tras verlos en el proyector, siempre con AA)

Afinado por implementación (01/12/2026): en claro, el texto de los badges de aviso y error (sobre su fondo al 10 %) quedaba en 4,3:1, y el `cyan` de la pestaña activa sobre `primary` al 20 %, en 4,47:1. Se oscurecieron 4 valores del tema claro; el oscuro no cambia. Con eso, todas las combinaciones de texto medidas pasan 4,5:1, salvo el heatmap (ver Dudas).

| Token | Función | Claro | Oscuro |
|---|---|---|---|
| `bg` | Fondo de página | `#F6F3EC` marfil | `#141318` carbón cálido |
| `surface` | Tarjetas, modales, popovers | `#FFFDF8` | `#1C1B21` |
| `surface-2` | Relleno secundario, pistas, celdas vacías | `#EFE9DE` | `#26252C` |
| `text` | Texto y títulos | `#1C1B1F` tinta | `#F2EEE6` |
| `muted` | Etiquetas y texto secundario | `#5E584F` | `#A9A296` |
| `line` | Bordes de 1 px y líneas de cuadrícula | `#DED6C8` | `#34323A` |
| `primary` | Acción principal, serie 1 | `#3B3FB6` índigo | `#8E92F2` |
| `on-primary` | Texto sobre `primary` | `#FFFFFF` | `#141318` |
| `cyan` | Estado activo, enlaces, foco | `#2853B8` (afinado AA; antes `#2B59C3`) | `#8DB4F5` |
| `sky` | Capa de proyección (§5.3) | `#5B8BD9` | `#A9C7F5` |
| `violet` | IA, recomendaciones, serie 2, temporal | `#7B3FA0` ciruela | `#C79BE8` |
| `teal` | Éxito y progreso positivo | `#1C7350` verde bosque (afinado AA; antes `#1E7A55`) | `#6CCB9C` |
| `warning` | Aviso, DEMO | `#975800` (afinado AA; antes `#A35F00`) | `#E5B05C` |
| `danger` | Error y riesgo alto | `#B53A27` (afinado AA; antes `#C2412D`) | `#F08471` |
| `accent` | Coral decorativo (filetes, marcador de menú); nunca texto pequeño | `#E4572E` | `#F07B55` |

El nombre `cyan` se conserva por compatibilidad, aunque ya no sea cian. Se aclara con un comentario en `index.css`.

## 2. Estilo editorial sobrio (D59)

- **Tipografía**: títulos en **Fraunces** (serif variable de Google Fonts, pesos 500-600). El texto, las tablas y los números de tabla siguen en Inter. `font-display` se usa en: `h1` de página y saludo del dashboard, título de `Panel`, valor de `KpiCard`, centro del `Donut` y marca «EduMaster.ai» del menú. Fraunces se carga en el mismo `<link>` de Google Fonts que Inter (la CSP ya lo permite) y su respaldo es `Georgia, serif`.
- **Superficies planas**: `.panel` = fondo `surface`, borde 1 px `line`, radio **12 px**, sombra mínima `0 1px 2px rgb(0 0 0 / .05)` en claro y ninguna en oscuro. Sin degradados.
- **Sin brillos**: se eliminan todos los `glow`, `drop-shadow` y `shadow-[0_0_…]` (paneles, botones, barra de progreso, líneas de gráficos, login). `.panel-glow` pasa a ser un **filete superior de 3 px** en `primary`, que sirve para marcar el panel destacado (la red neuronal).
- **Títulos de panel**: Fraunces 17 px y 600, sin `tracking-wide`. El subtítulo sigue en Inter 12 px `muted`.
- **Menú lateral**: fondo `surface` con borde derecho `line`. Los nombres de sección (Aprendizaje, Inteligencia, Gestión) van en versalitas: 11 px, mayúsculas, `tracking-[0.08em]`, `muted`. El ítem activo lleva texto `text`, fondo `surface-2` y una barra de 3 px en `accent` a la izquierda (reemplaza el resaltado cian).
- **Botones**: primario = `bg-primary text-on-primary`; *hover* = `primary` al 90 % (`color-mix`), sin sombra. Fantasma = borde `line`, fondo transparente, *hover* con borde `text/30`. Radio 8 px.
- **Badges**: se mantienen los tonos (fondo al 10-12 % y texto del tono). Se elimina el `text-[#b593ff]` del violeta: usa `text-violet`.
- **Foco**: contorno 2 px `cyan`.
- **Gráficos**: líneas de 2 px sin sombra, área al 8 %, puntos con relleno `surface`, cuadrícula `line`, ejes y leyenda `muted`, pista del donut `surface-2`.
- **Red neuronal y recorrido**: los colores por capa salen de tokens (entrada `cyan`, proyección `sky`, ocultas `primary`, temporal `violet`, salidas `teal`; riesgo alto `danger`). El halo de D48 se mantiene, pero al 25 % del color de la capa y sin efecto de neón. La animación y su lógica (D48, D51-D53) **no cambian**.
- **Heatmap**: la intensidad se calcula con `color-mix(in srgb, var(--color-violet) P%, var(--color-surface))` (o `teal` en validado), con P = 15-90 según el valor. El texto es `on-primary` cuando P > 55 y `text` en otro caso. Una celda vacía usa `surface-2`.
- **Login**: se eliminan los degradados radiales azul y violeta. Queda un fondo `bg` con la tarjeta `panel`, la marca en Fraunces y un filete `accent` de 40 px bajo la marca.
- **Mapas** (mundo y Perú): puntos de tierra en `line`, valores en `primary`/`cyan` y onda de D47 en `accent`.

## 3. Dashboard sin desplazamiento horizontal (D58)

Regla: **ningún panel del Resumen tiene barra de desplazamiento horizontal ni contenido cortado** con anchos de 1024, 1366 y 1920 px ni en móvil (375 px). Hoy la rompen dos tablas metidas en columnas de 1/3:

1. **Dominio de habilidades** (`HeatmapTable` con `min-w-[620px]`). En el dashboard se usa una variante `compact`:
   - Sin `min-width` ni `overflow-x-auto`; `table-fixed`. La columna de competencia ocupa ~40 % y su nombre se trunca con `title` completo. El código no se muestra.
   - Encabezados de nivel abreviados **P · E · I · A · X**, cada uno con `title` y `abbr`. Debajo va una leyenda de una línea: «P principiante · E elemental · I intermedio · A avanzado · X experto».
   - Máximo **6 competencias**, ordenadas por número de estudiantes con evidencia (de mayor a menor), con el enlace «Ver detalle» que ya existe. Si hay más, se agrega «+N más en Habilidades».
   - Celdas de 28 px de alto.
   - La página Habilidades sigue usando la tabla completa.
2. **Recomendaciones de IA** para gestión (`MetricsTable`, `min-w-[560px]`, 6 columnas). En el dashboard se usa una variante `compact` que **no es una tabla**: una lista con una fila por tipo de recomendación, que muestra:
   - El nombre del tipo y, a la derecha, el % de aceptación en negrita.
   - Una barra de progreso fina (`ProgressBar`) con la aceptación.
   - Una línea `muted`: «N generadas · M completadas · utilidad U %».
   - Los 5 tipos con más recomendaciones generadas, más el enlace «Ver todo».
   - La tabla completa sigue en la página Recomendaciones.
3. En los demás paneles del Resumen (actividad, hoja de ruta, KPI, red, progreso, mapa, finalización) se revisa que nada se desborde. Los textos largos se truncan con `title` y no se envuelven en un contenedor con desplazamiento.
4. **Prueba E2E nueva**: en el Resumen, con 1024 y 1366 px de ancho, para cada `section.panel` se cumple `scrollWidth <= clientWidth + 1` y no hay ningún elemento con `overflow-x: auto|scroll` que de verdad desborde. Se prueba como docente y como administración (son las vistas con tablas).

## 4. Pruebas y cierre

- La prueba axe existente (sin fallas críticas) se corre en **ambos temas**. Se agrega una prueba E2E del botón de tema: cambia, persiste al recargar y actualiza `data-theme`.
- `npm run typecheck`, `npm test`, `npm run e2e` (desde PowerShell) y el build en verde. Se recompila `apps/web/dist` (D49).
- Revisión visual en el navegador de: Resumen, Red neuronal (recorrido animado), Habilidades, Recomendaciones, Analítica, Login y una ventana modal, en ambos temas y con 1366×768 (proyector típico).
- Documentación: entrada en `docs/bitacora.md`, `docs/como-funciona.md` (apartado de interfaz) y `docs/modulos.md` si menciona colores. Las capturas y los PDF de `docs/pdf` quedan desactualizados: se regeneran en una tarea aparte cuando el usuario lo pida.
- Sin commit ni push hasta que el usuario lo pida.

## Fuera de alcance

- Tablas con desplazamiento horizontal en **otras** páginas (Usuarios, Analítica, Actividad, Curso, Modelos, Operación, Recomendaciones, Habilidades): son tablas de detalle y se quedan como están, salvo que el usuario lo pida.
- Cambios de composición del dashboard (orden de paneles, §5.2 / D39): no cambian.

## Dudas para diseño

*(Implementación anota aquí lo que no pueda resolver con este documento.)*

1. **Texto del heatmap (y del mapa del Perú).** La regla «texto `on-primary` cuando P > 55» da 2,6:1 en el tema claro (con P = 56, la mezcla de ciruela todavía es clara y el texto blanco casi no se ve). Por eso se implementó así: en cada celda se elige, entre `on-primary` y `text`, el que tenga **más contraste** con el color real de la celda (se lee del tema activo). Con eso, el peor caso es de unos 4:1 en la franja media (P ≈ 60-80 en claro y 58-68 en oscuro). **Ninguna pareja de dos colores de texto llega a 4,5:1 en toda la escala continua.** Para cumplir AA en todas las celdas, diseño tendría que elegir entre: (a) saltarse la franja media (p. ej., P en 15-45 y 80-90); (b) celdas con texto más grande o en negrita (umbral de 3:1 para texto grande); (c) aceptar unos 4:1 en las celdas medias, porque el número también está en el `title`.
2. **Favicon.** `public/favicon.svg` sigue con la paleta antigua (fondo `#06152B`, cian y violeta). No está en la especificación. Se usa en la barra lateral y en el login. No se cambió.
3. **Pulsos de la simulación de la red** (antes cian claro `#9fe8ff`). No están en la tabla. Se usó el token `cyan`.
4. **`.panel-glow` en otros lugares.** Además de la red neuronal, se usa en ventanas modales, avisos emergentes, certificados emitidos, anuncios de comunidad, recomendaciones nuevas y la ruta asignada. En todos esos lugares ahora se ve el filete superior `primary`. En el login se quitó porque la especificación pide una tarjeta `panel`. ¿Se mantiene en los demás?
5. **Fondo de las ventanas modales** (`bg-black/60`). Se mantuvo igual en ambos temas. No es un color de la paleta, sino una capa oscura para separar la ventana de la página.
