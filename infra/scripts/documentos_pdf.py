"""Genera los PDF de la documentación con capturas del sistema (docs/pdf).

  0. EduMaster_AI_Como_Funciona.pdf: la explicación sencilla (docs/como-funciona.md) con capturas.
  1. EduMaster_AI_Documentacion_Sistema.pdf: presentación, instalación en otro equipo, operación, módulos (con capturas),
     seguridad, pruebas de carga y acta de aceptación.
  2. EduMaster_AI_Informe_Desarrollo.pdf: resumen ejecutivo, capturas principales, bitácora, backlog,
     decisiones, mapa de procesos y glosario.

Requisitos: `pip install markdown` y Microsoft Edge (o Chrome) para imprimir a PDF.
Las capturas se regeneran con `node scripts/capturas.mjs` (en apps/web) sobre la API aislada de pruebas.
Uso (desde la raíz):  python infra/scripts/documentos_pdf.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
SHOTS = DOCS / "capturas"
OUT = DOCS / "pdf"

# Capturas que acompañan a cada módulo de docs/modulos.md (por número de sección).
FIGURES: dict[int, list[tuple[str, str]]] = {
    1: [("01-login", "Inicio de sesión con código de institución, correo y contraseña.")],
    2: [("23-usuarios-roles", "Administración de usuarios y roles de la institución.")],
    3: [("22-auditoria", "Bitácora de auditoría: quién hizo qué y cuándo.")],
    4: [("07-cursos-docente", "Catálogo de cursos visto por el docente."),
        ("10-leccion", "Lección con contenido con formato, recursos y versión.")],
    6: [("11-evaluaciones-docente", "Evaluaciones del docente: entregas y calificación.")],
    7: [("14-rutas-coordinacion", "Ruta «Analista de datos junior» vista por la coordinación."),
        ("18-ruta-estudiante", "La misma ruta vista por la estudiante: etapas bloqueadas hasta cumplir la anterior.")],
    8: [("02-dashboard-admin", "Panel de la administración: red neuronal etiquetada, indicadores, progreso, mapa, "
         "finalización, habilidades, actividad y hoja de ruta."),
        ("16-dashboard-estudiante", "Panel personal de la estudiante."),
        ("25-movil-estudiante", "El mismo panel en un teléfono (390 px)."),
        ("30-dashboard-oscuro", "El panel en tema oscuro: se cambia con el botón sol/luna y se recuerda (D57).")],
    9: [("19-notificaciones", "Notificaciones en vivo (SSE) en la campana.")],
    10: [("20-certificados", "Certificados emitidos automáticamente, con folio y PDF."),
         ("21-verificacion-publica", "Verificación pública sin sesión: solo datos mínimos.")],
    11: [("13-comunidad", "Comunidad del curso: anuncios y debates con moderación.")],
    12: [("15-analitica", "Analítica con indicadores definidos, filtros y exportación auditada.")],
    13: [("12-habilidades-heatmap", "Mapa de calor de competencias: nivel estimado y validado.")],
    14: [("03-modelo-candidato", "Model card: comparación con baselines, segmentos, calibración y limitaciones.")],
    15: [("04-modelo-confirmar-aprobacion", "Aprobación humana antes de publicar el modelo en la institución."),
         ("08-oferta-riesgo-ia", "Riesgo de abandono por estudiante en la oferta del docente."),
         ("09-alerta-factores", "Alerta con los factores que la explican; el docente la atiende o descarta."),
         ("31-entrenamiento-versionado", "Asistente de datasets y entrenamiento versionado: origen, validación, "
          "entrenamiento candidato y aprobación.")],
    16: [("17-ia-tutor", "IA Tutor: «¿Qué hago ahora?» con motivo e impacto esperado."),
         ("27-recomendaciones-estudiante", "Bandeja de la estudiante: Vigentes · Historial · Cómo me han servido."),
         ("28-acciones-docente", "Acciones sugeridas para el docente, calculadas en el momento."),
         ("29-recomendaciones-metricas", "Métricas para la gestión: aceptación por tipo, semana y curso, y motivos de descarte.")],
    17: [("06-red-neuronal", "Visualizador de la arquitectura con el modelo publicado y el inspector de capa."),
         ("26-red-recorrido", "Recorrido real de la predicción de una estudiante, capa por capa hasta la salida."),
         ("32-recorrido-camino-correcto", "«Camino correcto»: la ruta de la variable con mayor aporte real, "
          "para contrastar con el seguimiento docente.")],
    18: [("24-operacion", "Pantalla de Operación: latencia, errores y conexiones frente a los objetivos de §10.5.")],
}

CSS = """
@page { size: A4; margin: 18mm 16mm 20mm 16mm;
  @bottom-right { content: counter(page) " / " counter(pages); font: 9pt Inter, Segoe UI, sans-serif; color: #6b7a90; }
  @bottom-left { content: "EduMaster.ai · %(title)s"; font: 9pt Inter, Segoe UI, sans-serif; color: #6b7a90; } }
@page :first { @bottom-right { content: none; } @bottom-left { content: none; } }
* { box-sizing: border-box; }
body { font: 10.5pt/1.5 "Segoe UI", Inter, Arial, sans-serif; color: #12233d; margin: 0; }
h1 { font-size: 21pt; color: #06152b; border-bottom: 3px solid #087fe5; padding-bottom: 4px; margin: 0 0 12px;
     break-before: page; }
h2 { font-size: 14pt; color: #087fe5; margin: 20px 0 6px; break-after: avoid; }
h3 { font-size: 12pt; color: #06152b; margin: 14px 0 4px; break-after: avoid; }
p, li { orphans: 3; widows: 3; }
a { color: #087fe5; text-decoration: none; }
code { font-family: Consolas, monospace; font-size: 9pt; background: #eef3fa; padding: 1px 4px; border-radius: 3px; }
pre { background: #0b1e3a; color: #dfe9f7; padding: 8px 10px; border-radius: 6px; white-space: pre-wrap;
      font-size: 8.8pt; break-inside: avoid; }
pre code { background: none; color: inherit; padding: 0; }
table { border-collapse: collapse; width: 100%%; margin: 8px 0 12px; font-size: 9pt; break-inside: auto; }
th { background: #06152b; color: #fff; text-align: left; padding: 5px 6px; }
td { border-bottom: 1px solid #d9e2ef; padding: 4px 6px; vertical-align: top; }
tr { break-inside: avoid; }
hr { border: 0; border-top: 1px solid #d9e2ef; margin: 16px 0; }
figure { margin: 10px 0 16px; break-inside: avoid; text-align: center; }
figure.movil img { max-height: 150mm; border: 1px solid #c8d4e6; border-radius: 6px; }
.slice { width: 100%%; overflow: hidden; border: 1px solid #c8d4e6; border-radius: 6px; }
.slice img { display: block; width: 100%%; }
figcaption { font-size: 9pt; color: #4b5d78; margin-top: 4px; }
.cover { height: 252mm; display: flex; flex-direction: column; justify-content: center; padding: 0 12mm;
         background: linear-gradient(160deg, #06152b 0%%, #0b2c58 60%%, #087fe5 140%%); color: #fff;
         border-radius: 10px; }
.cover h1 { border: 0; color: #fff; font-size: 34pt; break-before: avoid; margin: 0; }
.cover .brand span { color: #20c8f5; }
.cover .sub { font-size: 15pt; color: #cfe3ff; margin: 6px 0 26px; }
.cover .meta { font-size: 10.5pt; color: #9fb8db; line-height: 1.8; }
.cover-shot { margin-top: 24px; border-color: #2a4a7a; }
.toc { break-before: page; }
.toc h1 { break-before: avoid; }
.toc ol { padding-left: 18px; } .toc li { margin: 2px 0; } .toc ul { margin: 2px 0 6px; font-size: 9.5pt; }
.note { background: #eef6ff; border-left: 4px solid #087fe5; padding: 8px 12px; border-radius: 4px; margin: 10px 0; }
"""


def md(text: str) -> str:
    return markdown.markdown(text, extensions=["tables", "fenced_code", "toc", "sane_lists"])


def clean(text: str) -> str:
    """Quita los enlaces a otros .md (en el PDF no navegan) y conserva el texto."""
    text = re.sub(r"\[([^\]]+)\]\((?!https?:)[^)]*\)", r"\1", text)
    return text


def jpeg_size(path: Path) -> tuple[int, int]:
    """Ancho y alto de un JPEG leyendo su cabecera (sin librerías de imagen)."""
    data = path.read_bytes()
    i = 2
    while i < len(data):
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + length
    raise ValueError(f"No se pudo leer el tamaño de {path.name}")


SLICE = 1.15  # alto/ancho máximo de cada tramo: cabe en una página A4 a ancho completo y se lee bien


def figure(name: str, caption: str) -> str:
    """Una captura. Si es más alta que una página, se parte en tramos legibles a ancho completo (con CSS)."""
    path = SHOTS / f"{name}.jpg"
    uri = path.resolve().as_uri()
    if "movil" in name:
        return f'\n\n<figure class="movil"><img src="{uri}" alt="{caption}"><figcaption>{caption}</figcaption></figure>\n\n'
    w, h = jpeg_size(path)
    step = int(w * SLICE)
    n = max(1, -(-h // step))
    if n > 1 and h - (n - 1) * step < w * 0.25:  # un último tramo diminuto se suma al anterior
        n -= 1
    blocks = []
    for k in range(n):
        part_h = (h - k * step) if k == n - 1 else step
        label = f"{caption} (parte {k + 1} de {n})" if n > 1 else caption
        blocks.append(
            f'<figure><div class="slice" style="aspect-ratio:{w}/{part_h}">'
            f'<img src="{uri}" alt="{caption}" style="transform:translateY(-{100 * k * step / h:.4f}%)"></div>'
            f'<figcaption>{label}</figcaption></figure>')
    return "\n\n" + "".join(blocks) + "\n\n"


def read(rel: str) -> str:
    return clean((DOCS / rel).read_text(encoding="utf-8"))


# Capturas para la explicación sencilla (docs/como-funciona.md), por número de sección.
FIGURES_SIMPLE: dict[int, list[tuple[str, str]]] = {
    1: [("02-dashboard-admin", "Así se ve la plataforma: el panel de la administración.")],
    2: [("01-login", "La puerta de entrada: institución, correo y contraseña.")],
    5: [("22-auditoria", "La «caja negra»: cada acción importante queda registrada.")],
    6: [("18-ruta-estudiante", "La malla curricular de la estudiante: etapas que se desbloquean en orden.")],
    8: [("10-leccion", "Una lección: el estudiante la marca y su progreso avanza.")],
    9: [("09-alerta-factores", "El termómetro: riesgo con sus motivos; el docente decide qué hacer."),
        ("26-red-recorrido", "La radiografía: los datos reales de la estudiante cruzan la red hasta la probabilidad.")],
    10: [("17-ia-tutor", "El GPS de estudio: «¿Qué hago ahora?» con su porqué."),
         ("27-recomendaciones-estudiante", "La bandeja de la estudiante: lo vigente, lo ya cerrado y cuánto le ha servido.")],
    11: [("19-notificaciones", "El timbre: el aviso llega al instante, sin recargar.")],
    12: [("21-verificacion-publica", "El diploma con código: cualquiera lo verifica sin cuenta.")],
    15: [("12-habilidades-heatmap", "El estimado y el oficial: mapa de calor de competencias.")],
    19: [("30-dashboard-oscuro", "El interruptor de la luz: el mismo panel en tema oscuro.")],
}


def with_figures(rel: str, figmap: dict[int, list[tuple[str, str]]]) -> str:
    """El documento con las capturas al final de cada sección numerada («## N. …»)."""
    text = read(rel)
    parts = re.split(r"(?m)^(?=## \d+\. )", text)
    out = [parts[0].split("\n", 1)[1]]  # sin el título del archivo
    for part in parts[1:]:
        n = int(re.match(r"## (\d+)\.", part).group(1))
        body = part.rstrip().removesuffix("---").rstrip()
        figs = "".join(figure(f, c) for f, c in figmap.get(n, []))
        out.append(body + figs + "\n\n---\n\n")
    return "".join(out)


def readme_body() -> str:
    text = clean((ROOT / "README.md").read_text(encoding="utf-8"))
    start = text.index("## Qué funciona hoy")
    return text[start:]


def toc(chapters: list[tuple[str, str, str]]) -> str:
    items = []
    for title, anchor, html in chapters:
        subs = re.findall(r"<h2[^>]*>(.*?)</h2>", html)
        sub = "".join(f"<li>{re.sub('<[^>]+>', '', s)}</li>" for s in subs[:24])
        items.append(f'<li><b>{title}</b>{f"<ul>{sub}</ul>" if sub else ""}</li>')
    return f'<section class="toc"><h1>Contenido</h1><ol>{"".join(items)}</ol></section>'


def cover(title: str, subtitle: str, shot: str) -> str:
    uri = (SHOTS / f"{shot}.jpg").resolve().as_uri()
    return f"""<section class="cover">
  <div class="brand" style="font-size:13pt;letter-spacing:.2em;color:#9fb8db">APRENDE · PRACTICA · DESTACA</div>
  <h1 class="brand">EduMaster<span>.ai</span></h1>
  <div class="sub">{title}<br><span style="font-size:11.5pt">{subtitle}</span></div>
  <div class="meta">Plataforma de aprendizaje inteligente · proyecto académico grupal<br>
  Repositorio: github.com/jbustinzaprivado-dotcom/EduMasterAI<br>
  Generado el {date.today().strftime('%d/%m/%Y')} · datos de instituciones DEMO (sintéticos)</div>
  <div class="slice cover-shot" style="aspect-ratio:16/9"><img src="{uri}" alt="Panel de EduMaster.ai"></div>
</section>"""


def page(title: str, short: str, body: str) -> str:
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><title>{title}</title>'
            f'<style>{CSS % {"title": short}}</style></head><body>{body}</body></html>')


def build(name: str, title: str, short: str, subtitle: str, shot: str,
          chapters: list[tuple[str, str, str]], intro: str = "") -> Path:
    body = cover(title, subtitle, shot) + toc(chapters) + intro + "".join(
        f'<h1 id="{a}">{t}</h1>' + h for t, a, h in chapters)
    OUT.mkdir(parents=True, exist_ok=True)
    html = OUT / f"{name}.html"
    html.write_text(page(title, short, body), encoding="utf-8")
    pdf = OUT / f"{name}.pdf"
    browser = next((p for p in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        shutil.which("msedge") or "", shutil.which("chromium") or "", shutil.which("google-chrome") or "",
    ) if p and Path(p).exists()), None)
    if not browser:
        sys.exit("No se encontró Edge ni Chrome para imprimir el PDF.")
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    "--allow-file-access-from-files", "--virtual-time-budget=8000",
                    f"--print-to-pdf={pdf}", html.resolve().as_uri()], check=True, capture_output=True)
    html.unlink()
    return pdf


def body_of(title_anchor_md: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    out = []
    for title, anchor, text in title_anchor_md:
        text = re.sub(r"^# (.+)$", r"## \1", text, flags=re.M)
        out.append((title, anchor, md(text)))
    return out


def main() -> None:
    missing = [f for m in (FIGURES, FIGURES_SIMPLE) for figs in m.values() for f, _ in figs
               if not (SHOTS / f"{f}.jpg").exists()]
    if missing:
        sys.exit(f"Faltan capturas en docs/capturas: {missing}. Ejecuta apps/web/scripts/capturas.mjs.")

    sistema = body_of([
        ("Presentación del sistema", "presentacion", readme_body()),
        ("Instalar en otro equipo", "instalacion", read("despliegue.md")),
        ("Operación (runbooks)", "despliegue", read("runbooks.md")),
        ("Módulos: funcionamiento y decisiones", "modulos", with_figures("modulos.md", FIGURES)),
        ("Seguridad", "seguridad", read("fase-7/seguridad.md")),
        ("Pruebas de carga · escenario aula", "carga-aula", read("fase-7/carga-aula.md")),
        ("Pruebas de carga · escenario estrés", "carga-estres", read("fase-7/carga-estres.md")),
        ("Acta de aceptación (UAT)", "uat", read("fase-7/aceptacion-uat.md")),
    ])
    a = build("EduMaster_AI_Documentacion_Sistema", "Documentación del sistema", "Documentación del sistema",
              "Instalación, operación, módulos con capturas, seguridad y aceptación", "02-dashboard-admin", sistema)

    resumen = """
<div class="note">EduMaster.ai es una plataforma de aprendizaje con IA construida según el Documento Maestro
(especificación funcional y técnica v1.0) y su manual de procedimientos, siguiendo las fases 0 a 8 del §14.</div>

| Aspecto | Resultado |
|---|---|
| Periodo | Propuesto el 12-11-2026 · desarrollo del 17-11 al 19-11-2026 · exposición de avance el 19-11-2026 · mejoras finales del 25-11 al 26-11-2026 · frontend v2 y entrenamiento desde la web el 01-12-2026 |
| Fases del §14 | 0 a 8 completas (ver backlog). Pendientes no bloqueantes: escaneo de dependencias en la CI y ranking aprendido (cabeza D) |
| Arquitectura | Monolito modular: FastAPI + SQLAlchemy/Alembic, React 19 + TypeScript, PyTorch para entrenar y NumPy para predecir |
| Despliegue | PC propio + Cloudflare Tunnel (HTTPS público), smoke test previo, respaldo cifrado, runbooks y guía para instalar en otro equipo con `actualizar.bat` |
| IA | Riesgo de abandono con red multitarea GRU calibrada (ROC-AUC 0,866 en prueba), aprobación humana por institución, rollback, recorrido real de cada predicción por la red y entrenamiento versionado desde la web (siempre como candidato) |
| Recomendaciones | Motor de reglas explicable con 10 tipos de sugerencia, motivo de prioridad y de cierre, y una vista por rol |
| Calidad | 104 pruebas de API, 5 de ML, 8 de web y 34 recorridos E2E con Playwright (incluye accesibilidad en ambos temas); CI con 4 trabajos en cada cambio |
| Seguridad | OAuth2 con renovación rotatoria, RBAC/ABAC, aislamiento multi-institución, OWASP Top 10, cabeceras CSP/HSTS |
| Rendimiento | Aula de 40 personas: dashboard p95 0,9 s (objetivo 2,5 s), inferencia 0,25 s (objetivo 0,8 s) |
| Interfaz | Tema claro por defecto con botón sol/luna, estilo editorial propio y Resumen sin desplazamiento horizontal (D57-D59) |
| Decisiones | 59 decisiones registradas (D01-D59), cada una con la sección del documento que la respalda |

### Hallazgos de las pruebas en entorno real (19-11-2026)

1. **Prueba de carga:** el pool de conexiones (15) era menor que los hilos de la API (40); con carga la plataforma se
   congelaba. Se alineó y ahora soporta 70 peticiones por segundo sin errores (D43).
2. **Simulación de un día de clases:** el límite de inicio de sesión por IP bloqueaba a la persona 11 de un aula que
   comparte Wi-Fi; ahora es por IP + correo (D46). El resumen del docente contaba totales de toda la institución.
3. **Revisión visual con capturas:** las acciones automáticas aparecían como «Usuario no identificado»; ahora se
   distinguen del sistema y de intentos de acceso.

### Hallazgos de las mejoras finales (25 y 26-11-2026)

4. **Límite por persona:** con todo el público en el mismo Wi-Fi, el límite general de la API solo por IP se agotaba;
   ahora es por persona, con un tope por IP diez veces mayor (D49).
5. **Simulación cuadro a cuadro del visualizador:** las ramas paralelas de la red se dibujaban en serie y entre 5 y 8
   conexiones por recorrido cruzaban neuronas ajenas; con la topología real son 0 en 26 recorridos (D53).
6. **Instalación limpia desde cero:** se probó en una carpeta nueva (46 s, smoke test en verde) y el instalador ya no
   exige Node ni sigue adelante si fallan las migraciones (D56).

### Hallazgos tras la exposición (01-12-2026)

7. **Proyector:** el tema oscuro casi no se leía proyectado. Se agregó un tema claro por defecto con botón para
   cambiar y se reemplazó la paleta copiada de la referencia por una identidad propia (D57, D59). Al medir el
   contraste, 4 colores del tema claro se oscurecieron para cumplir AA.
8. **Tablas del Resumen:** dos tablas en columnas de un tercio tenían barra horizontal y escondían columnas; ahora
   usan variantes compactas y una prueba E2E lo verifica a 1024 y 1366 px (D58).
"""
    principales = "".join(figure(f, c) for f, c in [
        ("02-dashboard-admin", "Panel de la administración."),
        ("05-modelo-publicado", "Modelo publicado tras la aprobación humana."),
        ("08-oferta-riesgo-ia", "Riesgo de abandono en la oferta del docente."),
        ("17-ia-tutor", "IA Tutor del estudiante."),
    ])
    informe = body_of([
        ("Resumen ejecutivo", "resumen", resumen),
        ("Capturas principales", "capturas", principales),
        ("Bitácora de desarrollo", "bitacora", read("bitacora.md")),
        ("Backlog y estado por fase", "backlog", read("fase-0/backlog.md")),
        ("Registro de decisiones", "decisiones", read("fase-0/decisiones.md")),
        ("Mapa de procesos", "procesos", read("fase-0/mapa-de-procesos.md")),
        ("Glosario", "glosario", read("fase-0/glosario.md")),
    ])
    b = build("EduMaster_AI_Informe_Desarrollo", "Informe de desarrollo", "Informe de desarrollo",
              "Fases 0 a 8 · bitácora, decisiones y resultados", "05-modelo-publicado", informe)
    sencillo = body_of([
        ("Cómo funciona EduMaster.ai", "como-funciona", with_figures("como-funciona.md", FIGURES_SIMPLE)),
    ])
    c = build("EduMaster_AI_Como_Funciona", "Cómo funciona (explicación sencilla)", "Cómo funciona",
              "Guía para exponer: cada idea con una comparación de la vida real", "17-ia-tutor", sencillo)
    for p in (a, b, c):
        print(f"{p}  ({p.stat().st_size / 1_000_000:.1f} MB)")


if __name__ == "__main__":
    main()
