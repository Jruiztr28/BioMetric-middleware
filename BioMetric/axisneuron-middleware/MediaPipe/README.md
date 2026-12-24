# BioMetric · versión solo cámara (MediaPipe)

Grabador de sentadillas **sin el traje Perception Neuron**: una cámara y MediaPipe Pose (Google) detectan
33 puntos del cuerpo y `pose_bvh.py` los convierte al **mismo esqueleto BVH de Axis Neuron** (59 huesos,
354 canales con desplazamiento, orden YXZ). Por eso el resto es idéntico al middleware del traje: una
sentadilla por toma, detección automática, ángulos anatómicos (`kinematics.py`), normalización a 101
puntos, calificación de fisioterapeutas (en vivo, remota o después), tomas guardadas y `dataset_index.csv`.

## Uso

1. (Una vez, con internet, opcional) `descargar_mediapipe.bat`: deja MediaPipe en `vendor/` para trabajar sin internet.
2. Doble clic en `iniciar_mediapipe.bat` → se abre `http://127.0.0.1:8091` (el grabador del traje usa el 8090; pueden convivir).
3. **Encender cámara** (panel arriba a la izquierda). La persona de pie, quieta ~5 s, y 2–3 sentadillas de prueba:
   la app aprende sola la nivelación de la cámara, el largo de los huesos y la escala de profundidad.
4. Registrar al participante **con su estatura** (el esqueleto se escala a ella) y grabar: PLAY → una sentadilla → STOP → calificar → Guardar.

Las tomas van a `BioMetric\BioMetric-Squat-MediaPipe` (aparte de las del traje). Cada `.json` lleva
`"source": "mediapipe"` y `camera_source` (escala de profundidad, nivelación, estatura usada); el índice
tiene la columna `source`.

## Cámara

- En diagonal (30–45° respecto al frente), a la altura de la cadera, a 2,5–3,5 m, fija en trípode.
- De la cabeza a los pies visibles, también abajo en la sentadilla. Buena luz, sin contraluz, ropa ajustada.
- ≥ 20 cuadros/s (el panel lo muestra). Ventana del navegador visible mientras se graba.

## Cómo se convierte la cámara al esqueleto (pose_bvh.py)

| Paso | Qué hace |
|---|---|
| Suavizado centrado | Parábola local (±0,25 s) por punto: sin desfase en la toma; la vista en vivo va 0,25 s atrasada. Talones y puntas con más cuadros hacia atrás. |
| Nivelación | De pie y recto, tobillos → hombros = vertical: corrige la inclinación de la cámara. |
| Escala de profundidad | MediaPipe comprime z; se busca la escala que deja constantes los largos de los huesos. |
| Largo de huesos | Muslo, pierna, tronco, brazo y antebrazo: la profundidad de cada extremo combina la de MediaPipe con la del largo (`dz² = L² − dx² − dy²`), pesando cada una por su incertidumbre. |
| Rotaciones | Cada hueso con dos direcciones (p. ej. muslo: cadera→rodilla y el plano de la rodilla; pie: talón→punta). Columna repartida en 4 vértebras; la pelvis toma el 30 % de la inclinación del tronco (modelada: la cámara no la ve). |
| Raíz | Altura de la cadera por cinemática directa desde el pie más bajo (como Axis Neuron). |

Lo que la cámara mide bien: flexión de rodilla y cadera, dorsiflexión, inclinación del tronco, bajada de la
cadera. Con cuidado: varo/valgo fino y giros alrededor del hueso. La toma avisa si hay menos de 20 cuadros/s;
los avisos del traje (rumbo de IMUs, correas) no aplican: si la rotación sale inestable queda anotado en
`quality.camera_notes` del `.json`, sin marcar la toma.

## Pruebas (sin cámara)

`prueba_mediapipe.bat` corre:
1. `prueba_mediapipe.py` — cuerpo simulado → MediaPipe simulado (ruido, profundidad comprimida ×0,7, cámara
   girada 15° e inclinada 6°) → BVH → ángulos, comparados con el cuerpo real. Tolerancias RMS: rodilla 6°,
   cadera 8°, varo/valgo 5°, tobillo 8°, tronco 6°. Variables: `BM_CAM_YAW=40` (cámara en diagonal), `BM_SEED`.
2. `prueba_mediapipe_app.py` — la app completa en el puerto 8098 con un «navegador» falso: PLAY, una
   sentadilla, STOP, guardar y revisar `.json`, `.bvh`, `norm101` e índice.

## Origen

Mismo código que `axisneuron-middleware/biometric` (repositorio Jruiztr28/BioMetric): `app.py --fuente camara`.
Para actualizar esta carpeta después de un cambio en el repositorio: `biometric\armar_mediapipe.bat`.
