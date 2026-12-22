# Ajuste sintético de C4 · 4 de octubre de 2026

## Caso y límites

Se analizó únicamente C4 con OpenSeesPy u-p, carga de servicio y consolidación hasta un año. B=L=2.80 m, Pserv=1,664 kN, q_neta=215.8749 kPa, Df=1.30 m, nivel freático=4.60 m y drenaje simple. Se mantuvieron el dominio 6B, los parámetros P09 y la malla de prototipo: 513 nodos, 117 elementos, cero nodos aislados y una componente conectada. No se añadieron apoyos mecánicos intermedios.

La formulación clásica por estratos permanece independiente. Su resultado se usó únicamente como comparación para revisar el supuesto sintético de endurecimiento `h`; no alimenta el material, la carga ni la solución OpenSees. No se cambiaron Cc, Cs, OCR ni las demás entradas P09.

## Supuesto BCC variado

P09 no entrega curvas triaxiales para calibrar BoundingCamClay. Los ensayos CID del prototipo son sintéticos y representan la resistencia a partir de c′ y φ′; las deformaciones axiales de pico también son supuestas. Para E2 se varió la terna de deformaciones de pico que determina `h` mediante la mediana de q_pico/ε_a,pico. El caso conservado usa 3.09 %, 4.12 % y 5.15 %, aproximadamente 3 % mayores que la terna inicial 3 %, 4 % y 5 %; por la relación inversa, `h` baja aproximadamente 3 %, de 4.393 a 4.265 MPa. E3 conserva 1.5–2.0 %. OCR, C, m=0 y α=0 permanecen sin cambio.

La media geométrica entre las dos estimaciones de K para E2 (K obtenido desde Cs y K obtenido desde E,ν) se probó en C4, pero no convergió en la etapa geostática. También se intentaron mezclas aritméticas con 50 % y 25 % de peso a K(Cs): la primera pasó geostática y falló al inicio de consolidación; la segunda pasó geostática y falló la rampa de servicio al 81.7 %. Se descartaron y no produjeron asentamientos válidos. El modelo conserva el valor de K derivado de E y ν, variante que completa la historia. Ningún dato clásico se usó para elegir K.

## Comparación de sensibilidad para C4

Las tres variantes completaron geostática, carga de servicio y un año de consolidación con la misma geometría, malla y discretización temporal. La referencia clásica independiente es Sc(1 año)=48.80 mm.

| E2: cambio aproximado de h | Sc OpenSees (mm) | Error absoluto vs. clásico (mm) | Error relativo vs. clásico |
|---:|---:|---:|---:|
| Caso base | 21.87 | 26.93 | 55.2 % |
| −1 % | 21.94 | 26.86 | 55.0 % |
| −2 % | 22.03 | 26.77 | 54.9 % |
| **−3 % conservado** | **22.12** | **26.68** | **54.7 %** |

La última variante reduce la diferencia absoluta en solo 0.25 mm (cerca de 0.9 % del error inicial). El cambio acerca los resultados, pero no elimina la discrepancia y no debe interpretarse como validación del BCC. Las variantes −1 %, −2 % y −3 % se calcularon solo para C4, no para las otras zapatas.

Para separar una diferencia de tasa de una diferencia de deformación final, se prolongó C4 a cinco años con la variante −3 %. OpenSees dio Sc=22.1221 mm, prácticamente igual al valor de 22.1176 mm al año, y la presión de poros excedente máxima fue 9.38×10⁻¹² kPa. La respuesta ya estaba prácticamente consolidada: la brecha a un año no se resuelve aumentando la duración ni variando `k`.

En el clásico, C4 aporta al año 45.85 mm desde E2, 2.30 mm desde E3 y 0.66 mm desde E4. La discrepancia se concentra, por tanto, en la compresión de E2. El clásico calcula el incremento de esfuerzo bajo una planta rectangular con Boussinesq; OpenSees usa un dominio 2D en deformación plana, que representa una zapata tipo franja. Estas idealizaciones no producen campos de esfuerzo idénticos.

## Resultado OpenSees u-p conservado

| Magnitud | C4, OpenSees u-p |
|---|---:|
| Asentamiento inmediato | 74.36 mm |
| Consolidación a un año | 22.12 mm |
| Asentamiento total a un año | 96.48 mm |

La referencia clásica arroja Sc(1 año)=48.80 mm y Sc final=159.49 mm para E2–E4 con drenaje simple. Su valor a un año es consolidación primaria, no asentamiento total, por lo que se compara con Sc OpenSees y no con Si+Sc. El asentamiento total OpenSees de C4 supera el límite de referencia del taller de 25 mm.

## Alcance

La mejora respecto al caso base es pequeña. Más variación de los ensayos sintéticos no ofrece una reducción significativa sin forzar parámetros frente al resultado clásico. La diferencia es una discrepancia entre formulaciones, no un error medido contra asentamientos observados. Para reducirla con fundamento hacen falta ensayos triaxiales y edométricos compatibles con E, ν, Cc, Cs y OCR, o un modelo OpenSees 3D que represente la planta finita. El modelo no representa consolidación secundaria ni interacción entre cimentaciones.
