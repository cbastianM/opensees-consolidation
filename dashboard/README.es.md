# Dashboard de asentamientos · Taller P09

Aplicación local de solo lectura que presenta las zapatas del taller, los resultados OpenSeesPy, la referencia clásica independiente y las decisiones de modelado. No es una calculadora de casos interactiva: el dashboard lee `resultados_p09.json`.

## Abrir la aplicación

Desde esta carpeta en PowerShell:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Streamlit abre la dirección local que muestra la terminal (normalmente `http://localhost:8501`).

## Regenerar el conjunto de resultados

```powershell
.\.venv\Scripts\python.exe generar_resultados_p09.py
```

El generador calcula una historia OpenSees u-p por columna hasta **20 años**, con salidas exactas en **1, 5, 10 y 20 años**, y guarda avances en `resultados_p09.json`. La referencia clásica se calcula de forma independiente en esos mismos tiempos. La aplicación recarga el JSON al refrescar la página.

Para revisar primero una sola zapata y continuar después el lote en un archivo separado:

```powershell
.\.venv\Scripts\python.exe generar_resultados_p09.py --case C4 --workers 1 --output resultados_p09_20y.json
.\.venv\Scripts\python.exe generar_resultados_p09.py --resume --output resultados_p09_20y.json
```

El generador conserva 2.000 pasos en el primer horizonte, salvo C1 y C4, que ya necesitaban 4.000 en las corridas convergidas. Prolonga el espaciado temporal hacia los 20 años y agrega pasos exactos en los cuatro tiempos solicitados. El tiempo comienza al final de la rampa de servicio; un año equivale a 365,25 días. La carga se mantiene constante.

La guía P09 incluye las posiciones y cargas de las 24 columnas, pero no define dimensiones B×L. Para construir este conjunto fijo, se adoptan zapatas cuadradas predimensionadas con Terzaghi: carga de servicio Pserv, Df=1.30 m, nivel freático=4.60 m, FS=3 y redondeo a 0.05 m. La dimensión define la geometría OpenSees; el método clásico no calcula ni corrige los asentamientos OpenSees.

## Qué muestra el dashboard

- **Selector de tiempo:** permite consultar los resultados guardados a 1, 5, 10 o 20 años; actualiza tablas, criterios, comparación, asentamiento diferencial y análisis del taller.
- **Resumen:** asentamiento inmediato, incremento por consolidación y total OpenSees al tiempo seleccionado, distribución en planta y curvas hasta 20 años.
- **Resultados por zapata:** cargas, ubicación, B×L, presión neta, respuesta OpenSees y diagnóstico explícito de corridas fallidas.
- **Comparación:** pestañas separadas para asentamiento inmediato, asentamiento por consolidación y asentamiento total, con gráficos, tablas y diferencias firmadas, absolutas y relativas por zapata. La referencia clásica usa la misma franja 2D, presión, perfil, permeabilidad y bordes hidráulicos. Cada método forma su total con sus propios componentes. Estas diferencias no son errores frente a mediciones de campo.
- **Modelo y decisiones:** malla C4 9_4_QuadUP con nodos, GDL y apoyos; estratigrafía; materiales; CID sintéticos; criterios y explicaciones desplegables.
- **Horizontes de tiempo:** resumen de los cuatro años, curvas por zapata, presión de poros excedente, tabla de todas las zapatas y descarga CSV de las comparaciones.

## Definición de los métodos

### OpenSeesPy

- Modelo bidimensional en deformación plana con elemento transitorio u-p `9_4_QuadUP`. Los nodos de esquina tienen ux, uy y presión de poros; los nodos auxiliares tienen ux y uy.
- Arcillas CL/CH E1–E3: `BoundingCamClay` con OCR de P09. Limo E4 y arena E5: `ElasticIsotropic` como idealización elástica.
- Etapas: estado geostático, reequilibrio plástico, rampa de carga de servicio y disipación transitoria. `Si` es el incremento durante la rampa; `Sc(t)` es el incremento posterior; `St(t)` se obtiene de la misma historia u-p.
- Malla gruesa de prototipo: dominio lateral `max(6B, 8 m)`, tres elementos bajo B y altura vertical objetivo de 2 m. Los laterales fijan ux y la base fija uy; no hay apoyos mecánicos intermedios. El caso del conjunto usa drenaje simple en la cara superior.
- La permeabilidad k de P09 controla el flujo u-p; cv no entra en el análisis de OpenSees.

### Referencia clásica independiente

El asentamiento inmediato clásico representa la zapata con la **misma franja infinita 2D** que OpenSees. Integra la deformación vertical elástica bajo B usando el campo de esfuerzos Boussinesq para una franja y el módulo confinado del material de la corrida: `K + 4G/3` para BoundingCamClay, y el equivalente `Eν` para los estratos elásticos. Es una solución clásica estratificada y linealizada; el cálculo OpenSees conserva la plasticidad del material.

La referencia de consolidación conserva Cc/Cs, e₀ y OCR para la compresión, e integra el flujo vertical por estratos con un esquema de volúmenes finitos. La difusividad equivalente se obtiene de la misma permeabilidad y del almacenamiento linealizado de los materiales OpenSees: `cv,eq = k/(γw mv) = kM/γw`, donde `M = K + 4G/3` para BCC. Se fija presión excedente nula en el nivel freático y se adopta la misma condición hidráulica inferior que en el modelo u-p. El `cv` tabulado/original del perfil se conserva visible como dato, pero no controla esta comparación alineada. La conversión lineal de k y M aproxima la tasa de consolidación; no transforma Cc/Cs en BoundingCamClay.

**Total clásico = inmediato clásico + consolidación clásica.** Los resultados clásicos se conservan aparte; ninguno se suma a la historia OpenSees. El dashboard compara inmediato con inmediato, consolidación con consolidación y total con total, al mismo tiempo y con iguales entradas de geometría, desplante y carga de servicio.

Para cada componente se guarda la diferencia firmada OpenSees−clásico, su valor absoluto y el porcentaje `100 × |OpenSees−clásico| / |clásico|`. Si la referencia es cero, el porcentaje queda sin definir. Las medias porcentuales son promedios de las diferencias relativas absolutas por zapata, calculados por componente.

Para actualizar solo las referencias y comparaciones de un JSON existente, conservando las corridas OpenSees:

```powershell
.\.venv\Scripts\python.exe generar_resultados_p09.py --refresh-references
```

### Datos faltantes

P09 no aporta curvas CID para calibrar BoundingCamClay. Los nueve CID y las deformaciones pico del prototipo son sintéticos; estiman objetivos a partir de c′ y φ′ de la guía. Los parámetros constitutivos faltantes son hipótesis aproximadas, no resultados de ensayos ni una calibración experimental. El archivo JSON guarda estas hipótesis y los parámetros usados por cada corrida convergida.

## Lectura de los resultados guardados

El estado de convergencia se consulta en el propio JSON y el dashboard. Cada corrida válida conserva las cuatro salidas en `opensees.snapshots` y la historia reducida en `opensees.history`. El esquema 3 añade `classic_immediate` (cálculo y aportes por estrato), `classic_settlements_by_time` (los tres componentes clásicos), `classic_settlement_history` (sus curvas) y `comparison_settlements_by_time` (las diferencias de los tres componentes). Se mantienen las referencias de consolidación en `classic_consolidation_by_time` y `classic_consolidation_history`. Estas curvas no interpolan ni modifican resultados OpenSees. Los campos heredados `Sc_1y_mm` y `St_1y_mm` siguen representando exclusivamente el primer año.

La tabla de horizontes permite comprobar cuánto cambia la consolidación después del primer año. Si la presión de poros excedente se ha disipado, la consolidación primaria puede estabilizarse y dar valores muy próximos en los años posteriores; esos valores proceden del solver, no de una extrapolación del resultado anual.

La franja 2D no representa los efectos tridimensionales de una zapata finita ni la interacción entre cimentaciones. El prototipo tampoco incluye consolidación secundaria. Estos resultados sirven para mostrar el flujo del modelo y requieren validación geotécnica antes de diseño.

## Archivos principales

- `app.py`: dashboard fijo de Streamlit.
- `resultados_p09.json`: datos del taller, dimensiones adoptadas, resultados a 1/5/10/20 años, historias reducidas a 101 puntos más salidas exactas y diagnósticos.
- `generar_resultados_p09.py`: generador reproducible de las 24 corridas.
- `app_interactiva_respaldo.py`: versión anterior con controles de análisis.
- `consolidacion_opensees.py`: implementación de la malla y las corridas u-p.
- `datos_p09.py`: cargas, posiciones, estratos y criterios transcritos.
