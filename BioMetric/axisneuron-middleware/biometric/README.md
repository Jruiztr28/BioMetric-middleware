# BioMetric · Grabador de sentadillas

**Una toma = una sentadilla = una etiqueta.**

Capa de BioMetric encima del middleware genérico de Protos. `main.py` no se modifica: el grabador es un suscriptor más del bus ZeroMQ.

```
Axis Neuron ─UDP 7002─> main.py ────────ZMQ :5556──┐
            ─UDP 7003─> main.py (calc) ─ZMQ :5557──┼──> biometric/app.py ──> BioMetric-Squat/
                                                   │    http://127.0.0.1:8090
```

## Instalación (una sola vez)

```bash
pip install pyzmq
```

## Probar sin el traje

1. Cierra Axis Neuron (usa los mismos puertos).
2. Doble clic en `biometric/probar_sin_traje.bat`. En la ventana del simulador el muñeco queda de pie.
3. Doble clic en `biometric/iniciar_piloto.bat`. Se abre `http://127.0.0.1:8090`.
4. Pestaña **Grabar**: sujeto `S99` → PLAY.
5. En la ventana del simulador: **Enter** (UNA sentadilla de 2,5 a 4 s, varía a propósito).
6. Cuando diga "de pie otra vez": STOP → puntajes de los fisios → Guardar sentadilla.
7. Pestaña **Tomas guardadas**: clic en la toma para reproducirla.

Los datos se guardan en `BioMetric-Squat`, al lado de la carpeta `axisneuron-middleware` (se cambia en `iniciar_piloto.bat`, línea `set OUT=`).

## El día de la captura

**Antes de empezar**

- [ ] Calibrar las IMUs en Axis Neuron.
- [ ] Axis Neuron → Settings → Broadcasting → **BVH**: *Enable*, formato *Binary*. Axis Neuron escucha en su **ServerPort (7001)** y envía al **ClientPort (7002)**: el middleware escucha en el **7002**. Activar *Displacement* en Output Format.
- [ ] **Calculation**: mismo esquema; poner su ClientPort en `set UDP_CALC=` de `iniciar_piloto.bat`.
- [ ] Doble clic en `biometric/iniciar_piloto.bat` y verificar la píldora verde.
- [ ] Hacer una toma de prueba.

**Por cada sentadilla**

1. Sujeto, condición y posición de brazos.
2. Persona quieta de pie → **PLAY** (o barra espaciadora).
3. **Una sola sentadilla**; termina quieta de pie → **STOP**.
4. Revisar: "1 sentadilla detectada" y sin avisos amarillos. Si hay avisos: Descartar y repetir.
5. A la derecha se reproduce la sentadilla. Se puede girar, pausar, ir más lento y ver de frente, de lado o desde arriba.
6. Cada fisio (o grupo) marca su puntaje debajo de su nombre. La etiqueta final aparece sola.
7. **Guardar sentadilla**.

## Participantes, ayuda y visor (v3)

- **Pestaña Participantes**: ficha única por persona (código anónimo, consentimiento, sexo, edad, estatura, peso,
  pierna dominante, actividad física, deporte, experiencia con sentadilla, lesiones previas por zona, cirugías y
  medidas segmentarias). Sin consentimiento = «Sí» no se puede grabar. Se guarda en `<código>/sujeto.json` y en
  `participantes.csv`; cada fila de `dataset_index.csv` lleva esos datos (`p_sex`, `p_age_years`, `p_injury_knee`…)
  para filtrar la base de datos.
- **Datos de cada toma**: calzado, apertura de pies, carga externa (kg), dolor 0–10, brazos y operador.
- **Botón «Ayuda / tutorial»**: colocación de las IMUs, medidas y calibración en Axis Neuron, protocolo,
  calificación, guía orientativa de alteraciones (pesos 0–3 con referencias) y problemas comunes.
- **Visor**: en vivo dentro de la app. Puntos = articulaciones; cuadros verdes = dónde va cada IMU.
  Las posiciones de *Displacement* se interpretan hueso por hueso (traslación completa o desplazamiento), así el
  muñeco toma los largos reales que envía Axis Neuron.
- **Esqueleto exacto**: exporta un BVH desde Axis Neuron (persona medida y calibrada, con Displacement) y guárdalo
  como `biometric\esqueleto_axis.bvh`; `iniciar_piloto.bat` lo usa automáticamente.

## Ángulos anatómicos y chequeo de calibración (v4, `kinematics.py`)

Al dar **STOP**, el grabador calcula ángulos clínicos a partir del BVH y revisa la calibración.
Los canales crudos del BVH (`_norm101.csv`) son Euler YXZ relativos a la T-pose: en la sentadilla
profunda la rodilla pasa de 90° y esa descomposición **salta** (aparecen ±180° falsos). Para la IA
y las métricas usa **`_angles101.csv`**.

| Archivo | Contenido |
|---|---|
| `_angles.csv` | 1 fila por frame: rodilla, cadera, tobillo, tibia y tronco de cada lado |
| `_angles101.csv` | lo mismo normalizado a 101 puntos (0–100 %), con `t_s` |

Canales por lado (`R_` / `L_`): `knee_flex`, `knee_var` (varo + / valgo −), `knee_rot`,
`knee_flex_corr`, `knee_var_corr`, `knee_rot_corr`, `hip_flex`, `hip_abd`, `hip_rot`, `ankle_dorsi`,
`tibia_incl`, `knee_track` (rodilla respecto a la línea del pie: + hacia adentro). Además
`trunk_incl` y `trunk_minus_tibia`.

**Corrección de rumbo.** Si una IMU de muslo o de pierna queda con el rumbo (heading) desviado, de pie
no se nota, pero al flexionar la rodilla la flexión se "proyecta" como varo/valgo y la rodilla del
muñeco se abre. El programa estima, por toma, el giro relativo entre muslo y canilla que hace que la
rodilla se comporte como bisagra, y guarda la rodilla corregida (`*_corr`). Ese ajuste es el mismo
sin importar cuál de los dos sensores estaba girado, así que la rodilla corregida es confiable. Lo
que no se puede saber sin una referencia externa (video) es cuál segmento estaba mal. Por eso:

- si el ajuste pasa de **15°**, aparece el aviso amarillo «la IMU de la pierna parece girada …» →
  **descartar, recalibrar en un sitio sin metal y repetir**;
- en el `.json` (`kinematics.Right/Left.frontal_plane_reliable = false`) quedan marcados como no
  confiables `hip_abd`, `hip_rot` y `knee_track` de esa toma.

En `dataset_index.csv` se agregan `angles101_csv`, `knee_heading_corr_R/L` y `kin_warnings` para
filtrar.

**Todos los avisos de calibración que puede dar el STOP** (cualquiera → descartar, recalibrar, repetir):

| Aviso | Qué significa |
|---|---|
| «la IMU de la pierna parece girada X° de rumbo» | muslo y canilla no coinciden en rumbo al flexionar (> 15°) |
| «aun corrigiendo el rumbo queda X° de varo/valgo» | el error cambió durante la toma (deriva o correa que se movió) |
| «de pie marca X° de flexión» | calibración mala: de pie la rodilla no está en ~0° |
| «la rotación tibia-fémur cambió X° entre el inicio y el final» | el rumbo derivó durante la toma |
| «Muslo …: de pie aparece rotado X°» | correa del muslo girada o calibración mala |
| «Pie …: de pie apunta X°» | IMU del pie con el rumbo desviado (los pies estaban derechos) |
| «Axis Neuron usa X cm de muslo/pierna y en la ficha hay Y» | no se actualizaron las medidas del participante en Axis Neuron |

**Probar los avisos sin el traje:**

```bat
py biometric\simulate_axis.py --error-rumbo 45     (simula lo del 7 nov: debe salir el aviso de rumbo)
py biometric\simulate_axis.py --valgo 15           (sentadilla con valgo real: NO debe salir aviso)
```

**Hardware:** Perception Neuron 2.0 (hub con cable, sensores de 9 ejes con magnetómetro), Axis Neuron 3.8.42.
Con hasta 17–18 sensores transmite a 120 Hz; con 32 sensores, a 60 Hz.

**Reprocesar tomas ya guardadas** (agrega los archivos de ángulos, corrige el `Frame Time` de los `.bvh`
y quita el aviso falso de "índice de frame reiniciado"):

```bat
py biometric\kinematics.py "..\BioMetric-Squat"
```

**Correcciones de esta versión**

- El fps se medía con la mediana del tiempo de llegada de los paquetes UDP y daba ~298 en vez de
  ~120. Los `.bvh` guardados se reproducían ~2,5 veces más rápido. Ahora se mide con frames/duración.
- El índice de frame de Axis Neuron da la vuelta de 511 a 0. Antes eso disparaba el aviso
  "¿se reinició Axis Neuron?" y marcaba la toma como no OK. Ahora se cuenta como `frame_wraps`.
- Calculation Data con nombres: `<hueso>_px…pz, vx…vz, qw…qz, ax…az, gx…gz` (16 valores por hueso,
  59 huesos en el orden del BVH; verificado con datos reales).
- La ficha del participante rechaza medidas segmentarias incoherentes con la estatura.

## Votación remota de fisioterapeutas (`vote.py`, programa aparte)

Para fisios que participan desde su casa o desde el celular. Es un proceso **independiente** del grabador:
si no se abre, se cierra o falla, la grabación y el guardado siguen funcionando igual (el grabador solo
consulta los votos con timeouts cortos y en segundo plano).

1. Abre primero `iniciar_piloto.bat` y luego **`votacion_remota.bat`**.
2. En la ventana negra aparece el **PIN** y, si hay túnel, el **enlace público** (`https://….trycloudflare.com`).
   En la app aparece la píldora **«📱 Votación · PIN …»**: al hacer clic muestra PIN, enlace y QR.
3. Los fisios abren el enlace en el celular, escriben su nombre (o grupo) y el PIN una vez.
4. Al dar STOP, la sentadilla se publica sola: la ven en 3D (pueden girarla) y votan 0–3. Pueden cambiar el
   voto mientras la toma esté en revisión. Al guardar o descartar, la votación se cierra.
5. Los votos aparecen en la calificación como tarjetas 📱 y entran al promedio (con × se excluye uno).
   En el `.json` cada puntaje queda marcado como `presencial` o `remota`.
6. Respaldo: todos los votos remotos se anotan también en `BioMetric-Squat/votos_remotos.csv`.

**Enlace para fisios fuera del laboratorio (una sola vez):** descarga `cloudflared-windows-amd64.exe` desde
<https://github.com/cloudflare/cloudflared/releases/latest>, renómbralo a `cloudflared.exe` y ponlo en la carpeta
`biometric`. No necesita cuenta. El enlace cambia cada vez que se abre la votación. Sin `cloudflared.exe`, solo
funciona con celulares en la misma red Wi‑Fi del computador (dirección `http://<IP>:8095`).

Seguridad: la página pública solo muestra la sentadilla en revisión (código del participante, sin nombres) y
recibe votos con PIN. La parte de administración (puerto 8096) solo responde dentro del computador.

## Condiciones de ejecución (códigos en los archivos)

`CORRECTA` · `VALGO_RODILLA` · `TALONES_ELEVADOS` · `FLEXION_LUMBAR` · `TRONCO_INCLINADO` · `LIBRE`.
En la app se muestran con su descripción; los rangos admisibles de la sentadilla correcta y sus
referencias están en la ayuda (sección 6) y en `player.js` (`RANGES`).

## Calibración con cámara (MediaPipe) — corrige el rumbo de cada sensor

Axis Neuron acierta la inclinación de cada Neuron (gravedad) pero el **rumbo** depende de su
brújula: con metal cerca cada sensor ve un norte distinto y el muñeco se tuerce (rodilla que «se
abre», tronco o brazos girados). `camcalib.py` + `camara.js` usan una cámara frontal como patrón:

1. Calibrar en Axis Neuron (mismo sitio donde se graba).
2. En la app: **Calibrar con cámara** → Encender cámara → Iniciar rutina (~3,5 min, 11 ejercicios:
   quieto con pies paralelos · brazos al frente · brazos en cruz · giro del tronco con los pies
   quietos apuntando a la cámara · rodilla derecha e izquierda
   arriba · cada pierna al lado · puntas de los pies afuera · 3 sentadillas lentas · quieto).
   Cada ejercicio: la app lee la instrucción (texto + voz) y, apenas termina la voz, cuenta 5 s para ponerse en posición y
   graba 10 s. Solo se envían al ajuste los cuadros de esos 10 s; el grabador guarda siempre los
   últimos 5 min del traje (`RING_S`) para poder emparejarlos.
   **Calibración parcial**: en «¿Qué calibrar?» se marcan cadera, tronco y cabeza, brazos, piernas y/o pies
   (`camcalib.PARTS`); la rutina trae solo sus ejercicios más la base (quieto, sentadillas, quieto final;
   `camcalib.ROUTINE_PARTS`, igual que `ROUTINE` de `camara.js`). `fit(..., only=grupos)` usa todos los
   sensores como referencia pero solo corrige los elegidos (los demás quedan `no_sel`). Al aplicar,
   si había una corrección activa, los grupos no elegidos la conservan (`Recorder._merge`).
   `prueba_camara.py --partes pies,cadera` prueba una calibración parcial.
   **Hombros y brazos (v11)**: las escápulas son grupos propios (`R_hombro`, `L_hombro`) y el rumbo del
   tronco se mide con el eje lateral de `Spine3` (no con la posición de los hombros). Para hombros,
   brazos y antebrazos (`FULL_GROUPS`) se corrige la **dirección completa**: además del rumbo ψ (mundo),
   una dirección u del segmento en el marco del sensor, `u ∝ Σ w·Gᵀ·Rumbo(−ψ)·Rᵀ·b` (+ un poco de "no
   cambiar"), alternada con R y ψ; se aplica como rotación mínima d→u (`bone_apply`). La rutina los ve
   desde varios ángulos (T de frente, 45° y de lado a cada lado; `TURN_PHASES`); esos cuadros solo se usan
   para hombros/brazos/antebrazos. Los no elegidos tienen peso 0 y no votan en el consenso.
   La referencia común de rumbo es el **consenso** de los sensores (el grupo más grande que coincide),
   así un tronco girado ~90° respecto a la cadera se corrige sin arrastrar a los demás. El reporte
   incluye el giro tronco–cadera estando de pie antes y después (`trunk_twist`).
3. MediaPipe Pose detecta el cuerpo en el navegador; el grabador compara la dirección de cada
   segmento (muslo, canilla, pie, brazo, antebrazo, pelvis, hombros, cabeza) con la del traje y
   estima un giro de rumbo ψ por grupo de sensores, junto con la orientación de la cámara, su
   retardo y la escala de profundidad de MediaPipe (por la constancia del largo de cada segmento).
   Los **pies** se corrigen completos (inclinación + rumbo): en los momentos quietos el pie está
   apoyado, así que debe estar plano y apuntar hacia donde la cámara ve el talón→punta. Si el pie
   estaba inclinado se asume sensor mal puesto/calibrado (corrección fija en el marco del sensor);
   si solo estaba girado, error de brújula (rumbo del mundo).
4. **Aplicar corrección**: desde ahí la vista en vivo, la reproducción, la votación remota y los
   ángulos (`_angles*.csv`) salen corregidos. Se guardan también los datos crudos
   (`_bvh.csv`, `_raw.bvh`) y la corrección usada (`camera_calibration` en el `.json`,
   `_calibracion_camara/`, columna `camera_corrected` del índice).

Vale mientras no se recalibre Axis Neuron ni se cambie de lugar. Solo corrige rumbo: no arregla
un sensor que se mueve en la correa ni una deriva posterior.

- `prueba_camara.bat`: prueba sin traje ni cámara (datos simulados con errores conocidos);
  debe terminar en `TODO OK`.
- `descargar_mediapipe.bat`: copia MediaPipe a `biometric/vendor/` para trabajar sin internet.
- Para probar la interfaz sin cámara: definir `window.BM_FAKE_POSE` en la consola del navegador.

## Versión solo cámara, sin traje (v12, `--fuente camara`)

El mismo grabador puede tomar el movimiento de una cámara en vez del traje: `app.py --fuente camara`.
El navegador corre MediaPipe Pose (`pose_cam.js`) y manda los puntos 3D a `/api/pose`; `pose_bvh.py` los
convierte al **mismo esqueleto BVH de Axis Neuron** (354 canales, YXZ) y entran al grabador como si fueran
frames del traje. Todo lo demás (detección de la sentadilla, `kinematics.py`, 101 puntos, calificación,
votación, tomas guardadas) no cambia.

- Conversión: suavizado centrado ±0,25 s (sin desfase en la toma), nivelación de la cámara (de pie y recto),
  escala de profundidad y largo de los huesos aprendidos fuera de las tomas, profundidad de rodillas/tobillos/
  codos/muñecas combinada con la del largo del hueso, pelvis con el 30 % de la inclinación del tronco
  (modelada), esqueleto escalado a la estatura del participante. Ver `MediaPipe/README.md`.
- Precisión (simulación con ruido, `prueba_mediapipe.py`): error RMS ≈ 5° en flexión de rodilla, 3–4° en
  cadera, tobillo y tronco, 2–4° en varo/valgo; con la cámara a 0°, 15° o 40°.
- Carpeta aparte `BioMetric\MediaPipe` (sin main.py ni pyzmq), puerto 8091, tomas en
  `BioMetric-Squat-MediaPipe`. Se arma o actualiza con `biometric\armar_mediapipe.bat`; los lanzadores
  están en `MediaPipe/` de este repositorio.
- Cada `.json` lleva `source: "mediapipe"` y `camera_source`; `dataset_index.csv` tiene la columna `source`.
- Pruebas: `prueba_mediapipe.py` (precisión) y `prueba_mediapipe_app.py` (app completa por HTTP).

## Logo e intro

`logo.js` dibuja el logo Mocap con la geometría del original (marcadores verdes unidos por puntos, «Bio» light +
«Metric» bold en Inter, línea verde delgada). En el encabezado está fijo en sentadilla; en la intro se pone de pie y
hace una sentadilla cada 5 s mientras las letras se mueven con ella.

## Calificación

- Panel con un recuadro por fisio o grupo: nombre editable, **+ Añadir**, **×** para quitar. Los nombres se conservan entre tomas; los puntajes se reinician.
- Escala: 0 Correcta · 1 Leve · 2 Moderada · 3 Severa.
- **Etiqueta final = promedio de los puntajes, redondeado al entero más cercano.** Los empates suben (0,5 → 1), así una sentadilla solo es "0" si la mayoría la ve correcta.
- Los recuadros sin puntaje no cuentan en el promedio.
- La etiqueta es un solo número, así que significa lo mismo aunque otro día vengan más o menos fisios.

Para que no se influyan: cada fisio decide su puntaje por su cuenta (por ejemplo, en papel) antes de marcarlo.

### Calificar después (tomas guardadas)

Si no hay fisios el día de la captura, se guarda sin puntajes: la toma queda **sin calificar**
(`label` = null) y se califica luego en la pestaña **Tomas guardadas**:

- **Una por una**: filtro «Solo sin calificar» → elegir la toma → puntajes → *Guardar calificación*.
- **Panel ciego**: *▶ Calificar pendientes con el panel* recorre las pendientes en orden aleatorio,
  sin participante ni condición («Sentadilla 3 de 12»), para que la condición pedida no sesgue el puntaje.
- **Remoto**: con `vote.py` abierto, la toma guardada se publica en los celulares (`POST /api/rate/open`;
  en el panel ciego con título neutro e id opaco). No se puede mientras haya una toma en curso.

`POST /api/rate {id, raters, remove, notes}` recalcula la etiqueta con todos los puntajes: un nombre que
ya existía se reemplaza y `remove` quita puntajes. Cada puntaje lleva `when` (`en_vivo` / `diferida`) y
`rated_at`; cada cambio queda en `label_history` (antes → después) y las observaciones en `rating_notes`.
El índice suma la columna `label_timing` (en vivo / diferida / mixta). El `.json` se reescribe de forma
atómica (archivo temporal + reemplazo).

## Qué se guarda

```
BioMetric-Squat/
├── dataset_index.csv                ← UNA FILA POR SENTADILLA: etiqueta + rutas de sus archivos
├── S01/
│   ├── sujeto.json
│   │
│   │  Para la IA (todas del mismo tamaño)
│   ├── S01_CORRECTA_01_norm101.csv     101 filas (0..100 %) × canales  + columna t_s
│   ├── S01_CORRECTA_01_vel101.csv      101 filas × velocidad de cada canal (cm/s, °/s)
│   ├── S01_CORRECTA_01.json            etiqueta final, duración, calidad, inicio/fin
│   │
│   │  En fotogramas (lo que llegó del traje)
│   ├── S01_CORRECTA_01_bvh.csv         1 fila por frame (60 por segundo)
│   ├── S01_CORRECTA_01.bvh             para reproducir aquí o en Blender
│   ├── S01_CORRECTA_01_calc.csv        Calculation Data (si está activo)
│   ├── S01_CORRECTA_01_calc_norm101.csv
│   └── S01_CORRECTA_01_events.csv
└── _descartadas/
```

### Matriz estandarizada (`_norm101.csv`)

1. Se detecta el **inicio** (la cadera empieza a bajar) y el **fin** (vuelve a la altura de pie) con `Hips_Yposition`.
2. Ese tramo se remuestrea a **101 puntos** (0 %, 1 %, …, 100 %). Los ángulos se desenvuelven antes para evitar saltos de 179° a −179°.
3. Resultado: siempre 101 filas × 354 canales, dure la sentadilla 2 s o 4 s.

### Velocidad de ejecución

- **`t_s`** (columna de `_norm101.csv` y `_vel101.csv`): el tiempo real, en segundos, en que se alcanzó cada %. Es el **vector de velocidad de ejecución**: muestra si la persona bajó rápido y subió lento, se detuvo abajo, etc. El último valor es la duración total.
- **`_vel101.csv`**: la velocidad de cada canal en cada % (derivada en el tiempo real, luego normalizada). Ejemplo: `d_Hips_Yposition` es la velocidad vertical de la cadera, en cm/s.

### Para cargar en Python

```python
import pandas as pd, numpy as np
idx = pd.read_csv("BioMetric-Squat/dataset_index.csv")
correctas = idx[idx.label == 0]                       # solo las de etiqueta 0, para entrenar
X = np.stack([pd.read_csv("BioMetric-Squat/" + p).drop(columns=["pct", "t_s"]).values
              for p in correctas.norm101_csv])        # (n_sentadillas, 101, 354)
v = np.stack([pd.read_csv("BioMetric-Squat/" + p)["t_s"].values
              for p in correctas.norm101_csv])        # (n_sentadillas, 101)
```

## Pendientes conocidos

- **Video**: no lo controla el grabador. El reproductor 3D reemplaza buena parte de esa necesidad.

## Versiones

Cada versión queda en `main` (repo Jruiztr28/BioMetric) y en el computador del laboratorio. La versión
actual se ve al pie de la Ayuda y se guarda en cada toma (`middleware_version`).

| Versión | Fecha | Qué trajo |
|---|---|---|
| base | 30 oct 2026 | Middleware Axis Neuron de kyma-un/axisneuron-middleware |
| v1 | 29–30 oct | Grabador BioMetric: una toma = una sentadilla, 101 puntos, etiquetas por fisio, reproductor 3D |
| v2 | 4 nov | Puerto 7002 de Axis Neuron, Calculation Data (7006), diagnóstico UDP |
| v3 | 5 nov | Participantes, ayuda/tutorial, votación remota por celular, logo, condiciones descriptivas |
| v4 | 10 nov | Ángulos anatómicos (`kinematics.py`), chequeo de calibración de rodilla, prueba de integración (PR #1–2) |
| v5 | 17 nov | Calibración con cámara (MediaPipe): rumbo de cada sensor (PR #3) |
| v6 | 24 nov | Pies «quebrados» (corrección completa) y rutina con piernas y pies (PR #4) |
| v7 | 24 nov | Rutina con instrucción, cuenta de 5 s y 10 s grabando (PR #5) |
| v8 | 26 nov | Tronco girado ~90° respecto a la cadera; cuenta regresiva justo después de la voz (PR #6) |
| v9 | 30 nov | Calificar después en «Tomas guardadas» y panel ciego (PR #7; ayuda de la cadera PR #8–10) |
| v10 | 30 nov | Calibración con cámara parcial: casillas por parte del cuerpo (PR #11) |
| v11 | 30 nov | Hombros y brazos: dirección completa y rutina desde varios ángulos; pies planos como brújula; arreglo del bloqueo de cardán en la rodilla a 90° (PR #12) |
| v12 | 4 dic | Versión solo cámara (MediaPipe → esqueleto de Axis Neuron), carpeta `BioMetric\MediaPipe` |
