# Riesgo de una matrícula nueva: contar desde la matrícula (D65)

**Estado: Decidido** (03/12/2026, con el usuario). Decisión D65 en `docs/fase-0/decisiones.md`.

## Problema

Un estudiante que se matricula cuando el curso ya empezó sale con **~79-80 % de riesgo** el primer día. Lo midió la sesión de análisis de IA del 03/12 (`Downloads\Contexto_sesion_IA_EduMaster_2026-12-03.md`, §3 n.º 3 y §4.5).

La causa: `service.features_for` arma el contexto con `offering.starts_on`, y `features.compute` mide desde ese inicio del curso:

- **Días sin conectarse:** sin eventos, se cuentan desde el inicio del curso; con 30 días o más llega al tope.
- **Atraso frente al calendario:** compara con lo que se esperaría avanzado según el calendario completo del curso.
- **Evaluaciones sin entregar:** se cuentan también las que vencieron antes de que la persona existiera en el curso.

Para el modelo, esa persona «lleva un mes sin conectarse y va atrasada», cuando en realidad acaba de llegar.

## Decisión

En la **inferencia**, cada matrícula se mide desde su **inicio efectivo**:

```
inicio_efectivo = max(offering.starts_on, enrollment.enrolled_at)
```

1. `features_for` pasa `EnrollmentContext(starts_on=inicio_efectivo, ends_on=offering.ends_on, …)`. Así:
   - **Días sin conectarse** (si no hay eventos) se cuentan desde `inicio_efectivo`.
   - **Atraso** = avance esperado entre `inicio_efectivo` y `ends_on` menos el avance real.
2. Las evaluaciones cuya fecha límite (`due_at`) es **anterior a `inicio_efectivo`** no entran en la lista de `features_for`: no cuentan como vencidas ni como entregadas.
3. **No cambia `features.compute`** ni el entrenamiento: en el simulador la matrícula siempre coincide con el inicio del curso, así que para los datos de entrenamiento `inicio_efectivo = starts_on`. **No hay que reentrenar** ni subir `FEATURE_SCHEMA_VERSION`. Lo mismo aplica al recorrido (`trace.py`) y a la explicación por oclusión, que reciben las variables ya calculadas.
4. La secuencia de 6 semanas no cambia: las semanas anteriores a la matrícula quedan en 0, como hoy. No se inventa actividad.
5. Los datos DEMO no cambian: sus matrículas son de 3 días antes del inicio (`app/demo/academic.py`), así que `inicio_efectivo = starts_on` y las predicciones actuales se mantienen.

## Criterios de aceptación

- Prueba de API con un curso iniciado hace 60 días y una matrícula de hoy sin eventos. El riesgo debe quedar en el rango de un estudiante en el **día 1 de un curso nuevo** (~15-22 % según el nivel, §4.5 del contexto), no en ~80 %. Se deja anotado el valor medido.
- Prueba de API: una evaluación vencida **antes** de la matrícula no aumenta «Evaluaciones sin entregar».
- Prueba de API: con una matrícula anterior al inicio del curso (caso DEMO), las variables son **idénticas** a las de antes del cambio.
- Pruebas existentes en verde.

## Límite conocido

El modelo se entrenó solo con matrículas que tuvieron actividad en las 3 semanas previas al corte. Una matrícula de hoy sin eventos sigue estando **fuera de esa población**, así que su riesgo es una extrapolación razonable, no un resultado validado. El usuario eligió no mostrar «Sin datos suficientes» (opción B descartada). Este límite se anota en la ficha del modelo o en `docs/como-funciona.md`.

## Medición (implementación, 03/12/2026)

Modelo v1.0.0 (umbral 32 %), curso iniciado hace 60 días que termina en 30, matrícula de hoy sin eventos:

| Nivel | Antes de D65 | Con D65 |
|---|---|---|
| Básico | 78,2 % (alto) | **13,9 % (bajo)** |
| Intermedio | 80,3 % (alto) | **19,4 % (medio)** |
| Avanzado | 78,3 % (alto) | **19,2 % (medio)** |

Queda en el rango de un día 1 de curso nuevo (~15-22 %). Pruebas en `apps/api/tests/test_ia.py`: `test_matricula_de_hoy_en_curso_empezado_no_sale_en_riesgo_alto`, `test_evaluacion_vencida_antes_de_la_matricula_no_cuenta` y `test_matriculas_previas_al_inicio_mantienen_sus_variables`.

## Dudas para diseño

*(Implementación anota aquí lo que no pueda resolver con este documento.)*
