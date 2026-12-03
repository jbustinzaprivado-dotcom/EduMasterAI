# Diseño e implementación

Desde el 01/12/2026 los cambios de EduMaster.ai se trabajan en dos sesiones:

| Sesión | Hace | Escribe en | No hace |
|---|---|---|---|
| **Diseño** | Decide con el usuario: opciones + recomendación, anota lo elegido y resuelve dudas | `docs/diseno/`, `docs/fase-0/decisiones.md` | Programar |
| **Implementación** | Programa y prueba solo lo `Decidido`; anota dudas; afina valores provisionales | código, pruebas, `docs/bitacora.md`, `docs/como-funciona.md`, `docs/modulos.md` | Decidir diseño |

Reglas:

- **Los documentos mandan sobre la conversación.** El Documento Maestro sigue siendo la norma. Toda desviación se registra como decisión (Dxx) con su motivo.
- Implementación no decide: si algo es ambiguo, lo anota en **Dudas para diseño** (al final de cada especificación), implementa lo que esté claro y avisa.
- Los valores marcados como *provisionales* (colores, tamaños) pueden afinarse tras probarlos. Implementación actualiza su línea en la especificación con el mismo cambio.
- Commit y push solo cuando el usuario lo pida (sin Co-Authored-By). `apps/web/dist` se versiona con `git add -f`.

## Especificaciones

| Archivo | Tema | Estado |
|---|---|---|
| [frontend-v2.md](frontend-v2.md) | Tema claro/oscuro, estilo editorial y dashboard sin desplazamiento horizontal (D57-D59) | Decidido |
| [riesgo-matricula-nueva.md](riesgo-matricula-nueva.md) | Riesgo de una matrícula nueva medido desde la matrícula (D65) | Decidido |
