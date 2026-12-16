# Cine DICOM: curvas de contraste (investigación)

Primer módulo independiente del flujo 3D de Slicer. Analiza **una sola inyección
y una sola proyección fija**, ya sustraída. No usar MP4, cines rotacionales,
series volumétricas o cines sin sustraer como sustitutos. No se calcula
velocidad, caudal, ni perfusión.

1. Usa un cine XA/RF multiframe desidentificado y mantenlo fuera de GitHub.
2. Verifica que la inyección y la proyección sean las mismas durante todo el cine.
   En el visor, identifica tres ROIs no superpuestas en una fase de llenado:
   una aferente, el nido y una vena. Anota la caja en píxeles del **cuadro
   original**, no de la pantalla reescalada. Origen (0,0) arriba a la izquierda.
   Si los vasos se proyectan unos sobre otros o hay movimiento, elige otra
   proyección o descarta la medición. No hay corrección automática.
3. Crea un archivo JSON, por ejemplo:
   ```json
   {"feeder":[40,54,5,5],"nidus":[110,90,8,8],"vein":[170,62,6,6]}
   ```
4. Verifica cuántos cuadros iniciales están libres de contraste (mínimo tres).
   Selecciona la polaridad según los **píxeles almacenados**: `bright` si la
   intensidad aumenta con el contraste, `dark` si disminuye. El visor puede
   invertir la pantalla. Un pico ausente obliga a revisar datos, posición,
   polaridad y ventana temporal; no indica falta de flujo.
5. Ejecuta, ajustando ruta y número de cuadros:
   ```sh
   python -m pip install numpy pydicom
   python scripts/dsa_cine_curves.py cine.dcm rois.json resultado-cine --baseline-frames 5 --polarity dark
   ```
   El directorio de salida debe ser nuevo. Algunas transferencias comprimidas
   necesitan un decodificador de pydicom compatible. Se prefiere FrameTimeVector
   sobre FrameTime. Sin ninguno se reportan índices de cuadro, no segundos.
   Usa `--frame-ms` solo si confirmaste el intervalo uniforme de adquisición;
   la salida lo registra como una sustitución explícita de los metadatos.

## Qué entrega

- **curves.svg / curves.csv:** mediana en cada ROI por cuadro, menos la línea
  basal y con polaridad ajustada para que la llegada suba.
- **summary.json:** llegada operativa (primer par de cuadros consecutivos por
  encima del mayor entre 15 % del pico y tres desviaciones robustas de la
  basal), pico observado si se resuelve antes del cierre y diferencia de
  llegada aferente–vena si ambas son detectables y mantienen el orden.
  Una llegada justo al final de la basal se marca para revisión.
  El umbral es exploratorio, no un parámetro clínico validado. El retraso
  describe esa secuencia y esas ROIs; no es caudal ni tiempo medio de tránsito.
- No copia metadatos identificables a la salida, pero las curvas siguen siendo
  datos derivados: no los publiques ni los subas al repositorio.

Precedente para el análisis temporal de cine DSA: [Rivera et al.](https://pubmed.ncbi.nlm.nih.gov/28764614/).
