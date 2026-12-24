<p align="center"><img src="docs/img/00_navidad.png" alt="Feliz Navidad y feliz año nuevo 2027 · Línea de investigación BioMetric" width="100%"></p>

# 🎄 Para mi equipo de BioMetric

Queridos semilleristas:

Este semestre ustedes hicieron que BioMetric dejara de ser una idea en un papel. Se pusieron el traje una y otra vez y contaron sentadillas hasta perder la cuenta. Ayudaron a calibrar IMUs que no se dejaban, y tuvieron paciencia cuando el muñeco «abría las rodillas» sin razón. Gracias a ustedes hoy tenemos una base de datos de verdad.

Por eso mi regalo de Navidad es este: **el middleware completo de BioMetric, para que lo tengan en sus propios computadores**. Ahora pueden practicar, explorar el código, entender cómo se guarda cada sentadilla y proponer mejoras sin depender del PC del laboratorio. Es suyo.

**Los quiero mucho.** Gracias por la energía, por las risas en el laboratorio y por creer en este proyecto. Les deseo una **feliz Navidad** con sus familias y un **feliz año nuevo 2027**, lleno de salud, descanso y muchas cosas bonitas. Nos vemos el próximo semestre con más sentadillas. 🏋️‍♀️✨

Con cariño,
**Juan**

---

## ⬇️ Descarga

**[Descargar BioMetric-middleware_v12.zip](https://github.com/Jruiztr28/BioMetric-middleware/raw/main/BioMetric-middleware_v12.zip)** (≈ 0,4 MB).

La carpeta [`BioMetric/`](BioMetric/) de este repositorio tiene exactamente lo mismo que el `.zip`, por si quieren leer el código sin descargar nada.

Funciona en **Windows** (archivos `.bat`), **macOS** (archivos `.command`) y **Linux** (archivos `.sh`).

## Contenido

1. [Qué es el middleware](#1-qué-es-el-middleware)
2. [Lo que necesitan](#2-lo-que-necesitan)
3. [Descomprimir y conocer las carpetas](#3-descomprimir-y-conocer-las-carpetas)
4. [Instalar (una sola vez)](#4-instalar-una-sola-vez)
5. [Tres formas de usarlo](#5-tres-formas-de-usarlo)
6. [Recorrido por la aplicación, paso a paso](#6-recorrido-por-la-aplicación-paso-a-paso)
7. [Dónde se guarda todo](#7-dónde-se-guarda-todo)
8. [Cómo funciona por dentro](#8-cómo-funciona-por-dentro)
9. [Problemas comunes](#9-problemas-comunes)
10. [Buenas prácticas con los datos](#10-buenas-prácticas-con-los-datos)

---

## 1. Qué es el middleware

El traje **Perception Neuron** tiene sensores inerciales (IMUs) en cada segmento del cuerpo. El programa **Axis Neuron** convierte esas lecturas en un esqueleto 3D y lo transmite por la red. El **middleware de BioMetric** recibe ese esqueleto y graba **una sentadilla por toma**. Además:

- revisa la calidad de la toma;
- deja que los fisioterapeutas la califiquen de 0 a 3;
- guarda todo ordenado por participante, listo para analizar o entrenar modelos.

```mermaid
flowchart LR
  T["Traje Perception Neuron<br/>(IMUs)"] --> AN["Axis Neuron<br/>(Windows)"]
  AN -- "UDP 7002 · BVH" --> M1["main.py<br/>middleware BVH"]
  AN -- "UDP 7006 · Calculation" --> M2["main.py<br/>middleware Calc"]
  M1 -- "ZeroMQ :5556" --> APP["biometric/app.py<br/>grabador"]
  M2 -- "ZeroMQ :5557" --> APP
  APP -- "http://127.0.0.1:8090" --> NAV["Navegador"]
  APP --> DATA[("BioMetric-Squat/")]
  CAM["Cámara + MediaPipe<br/>(en el navegador)"] --> APPC["MediaPipe/app.py<br/>http://127.0.0.1:8091"]
  APPC --> DATAC[("BioMetric-Squat-MediaPipe/")]
```

- **`main.py`** (middleware genérico del semillero Protos) recibe el traje por UDP y lo reparte por ZeroMQ. Si se abre `http://127.0.0.1:8080` muestra el esqueleto en vivo.
- **`biometric/app.py`** es el grabador de BioMetric. Es la página que usamos en el laboratorio, con las pestañas **Grabar**, **Participantes** y **Tomas guardadas**.
- **`MediaPipe/`** es la versión **solo cámara**: no necesita traje. MediaPipe detecta 33 puntos del cuerpo en el video, y el programa los convierte al **mismo esqueleto BVH de Axis Neuron**. Por eso todo lo demás funciona igual.

## 2. Lo que necesitan

| | Para qué | Dónde |
|---|---|---|
| **Python 3.9 o más nuevo** | Corre todo el middleware | [python.org/downloads](https://www.python.org/downloads/). En Windows, marquen **«Add python.exe to PATH»** al instalar |
| **pyzmq** | Recibir el traje por ZeroMQ | Lo instala `instalar_requisitos` (paso 4) |
| **Chrome, Edge o Firefox** | Ver la aplicación | — |
| **Axis Neuron 3.8** *(solo para grabar con el traje)* | Recibe el traje y lo transmite | Solo existe para Windows (ver [5B](#b-con-el-traje-perception-neuron)) |
| **Una cámara web** *(solo para la versión con cámara)* | MediaPipe | La primera vez necesita internet |

Para practicar con el **simulador** no hace falta ni traje ni Axis Neuron.

## 3. Descomprimir y conocer las carpetas

1. Descarguen el `.zip` (enlace arriba).
2. **Descomprímanlo completo.** No abran los archivos desde dentro del `.zip`, porque así no funcionan.
   - **Windows:** clic derecho sobre el `.zip` → **Extraer todo…** → **Extraer**.
   - **macOS:** doble clic sobre el `.zip`.
   - **Linux:** `unzip BioMetric-middleware_v12.zip`
3. Queda una carpeta **`BioMetric`**. Pueden moverla a donde quieran (Documentos, Escritorio…).

<img src="docs/img/10_carpeta_biometric.png" alt="Contenido de la carpeta BioMetric" width="820">

Dentro de **`axisneuron-middleware/biometric`** están los lanzadores del grabador. Para cada `.bat` (Windows) hay un `.sh` (Linux y Mac), y los principales tienen además un `.command` para abrirlos con doble clic en Mac:

<img src="docs/img/11_carpeta_middleware.png" alt="Contenido de axisneuron-middleware/biometric" width="820">

La carpeta **`MediaPipe`** tiene sus propios lanzadores: `iniciar_mediapipe.bat`, `.command` y `.sh`.

## 4. Instalar (una sola vez)

| Sistema | Qué hacer |
|---|---|
| **Windows** | Doble clic en **`instalar_requisitos.bat`**. Busca Python e instala `pyzmq`. Si no encuentra Python, abre la página para descargarlo |
| **macOS** | Doble clic en **`instalar_requisitos.command`**. Si macOS dice que no se puede abrir: **clic derecho → Abrir → Abrir** (solo la primera vez) |
| **Linux** | En una terminal, dentro de la carpeta `BioMetric`: `./instalar_requisitos.sh` |

En Mac y Linux se crea un entorno de Python propio en `BioMetric/.venv`, que los lanzadores usan solos. Así no se toca el Python del sistema.

> En Ubuntu/Debian, si dice que falta `venv`: `sudo apt install python3-venv` y vuelvan a correrlo.

## 5. Tres formas de usarlo

### A. Sin traje, con el simulador (para empezar y practicar)

1. Abran el **simulador**: `axisneuron-middleware/biometric/probar_sin_traje.bat` (Windows), `probar_sin_traje.command` (Mac) o `./probar_sin_traje.sh` (Linux). Se abre una ventana donde el muñeco queda de pie.
2. Abran el **grabador**: `iniciar_piloto.bat` / `.command` / `.sh`. Se abre el navegador en **http://127.0.0.1:8090**.
3. Registren un participante de prueba, elíjanlo en **Grabar**, den **PLAY** y vuelvan a la ventana del simulador.
4. **Enter en la ventana del simulador = una sentadilla.** Cuando termine, den **STOP**, califiquen y den **Guardar sentadilla**.

> Si en ese computador está abierto Axis Neuron, ciérrenlo mientras usan el simulador, porque los dos usan el puerto 7002.

### B. Con el traje Perception Neuron

1. Calibren las IMUs en **Axis Neuron**.
2. En **Settings → Broadcasting**:
   - **BVH:** *Enable*, formato *Binary*, **ClientPort 7002** (Axis Neuron escucha en su ServerPort 7001 y envía al 7002), con **Displacement** activo en *Output Format*.
   - **Calculation** *(opcional)*: *Enable*, ClientPort **7006**.
   - *TCP/UDP* = **UDP**, *Udp Ips* = **127.0.0.1**.
3. Doble clic en **`iniciar_piloto.bat`**. Se abren varias ventanas negras: son el middleware, **déjenlas abiertas**. Arriba en la app debe aparecer la píldora verde **«Traje transmitiendo · 120 Hz · 354 canales»**.

**Mac o Linux con el traje:** Axis Neuron solo corre en Windows, pero puede enviar a otro computador de la misma red.

- En Axis Neuron pongan en *Udp Ips* la IP del Mac o del Linux (en vez de 127.0.0.1).
- Allí corran `iniciar_piloto.command` / `.sh`.
- Permitan los puertos UDP 7002 y 7006 en el firewall.

### C. Solo con cámara (MediaPipe)

1. Doble clic en **`MediaPipe/iniciar_mediapipe.bat`** (Mac: `.command`, Linux: `./iniciar_mediapipe.sh`). Se abre **http://127.0.0.1:8091**.
2. **Encender cámara.** El navegador pide permiso: denle **Permitir**.
3. Ubiquen la cámara en diagonal (30–45° respecto al frente), a la altura de la cadera, a 2,5–3,5 m, y que se vea todo el cuerpo.
4. La persona se queda quieta de pie unos 5 s y hace 2–3 sentadillas de prueba. Con eso la app aprende la nivelación, el largo de los huesos y la profundidad.
5. Registren al participante **con su estatura** y graben igual que con el traje.

> La primera vez MediaPipe se descarga de internet. Para trabajar sin internet, corran una vez `descargar_mediapipe` (`.bat` o `.sh`).

<img src="docs/img/09_camara.png" alt="Versión solo cámara" width="900">

## 6. Recorrido por la aplicación, paso a paso

Las capturas son de esta misma versión, con el simulador y participantes de ejemplo.

**Pantalla de inicio.** Presionen cualquier tecla para entrar.

<img src="docs/img/01_inicio.png" alt="Pantalla de inicio" width="900">

### Pestaña «Participantes»: registrar a la persona

Cada persona tiene una ficha única con un **código** (P001, P002…), **nunca el nombre**. La ficha incluye consentimiento, sexo, edad, estatura, peso, pierna dominante, actividad física, lesiones previas y medidas de muslo, pierna y pie. **Sin consentimiento = «Sí» no se puede grabar.**

<img src="docs/img/02_participante.png" alt="Ficha de participante" width="900">

### Pestaña «Grabar»: preparar la toma

Escojan participante, condición (correcta, valgo, talones elevados…), posición de brazos, calzado, apertura de pies y carga. A la derecha se ve el **esqueleto en vivo**. Los puntos son articulaciones y los cuadros verdes indican dónde va cada IMU; naranja es el lado derecho y azul el izquierdo.

<img src="docs/img/03_grabar.png" alt="Pestaña Grabar" width="900">

### PLAY → una sentadilla → STOP

**Una toma = una sentadilla.** La persona empieza quieta de pie, hace **una** sentadilla y termina quieta de pie. **PLAY** y **STOP** también funcionan con la barra espaciadora.

<img src="docs/img/04_grabando.png" alt="Grabando" width="900">

### Revisión automática

Al dar STOP, el programa mide solo:

- la duración de la sentadilla;
- cuánto bajó la cadera;
- cuántas sentadillas detectó (debe ser **1**);
- la frecuencia de muestreo y los cuadros perdidos.

También revisa la calibración. Si sale un **aviso amarillo**: **Descartar**, recalibrar y repetir. A la derecha se repite la sentadilla en 3D. Se puede girar, pausar, ir más lento o verla de frente, de lado o desde arriba.

<img src="docs/img/05_revision.png" alt="Revisión de la toma" width="900">

### Calificación de los fisioterapeutas

Cada fisio (o grupo) marca **0 Correcta · 1 Leve · 2 Moderada · 3 Severa** debajo de su nombre. La **etiqueta final** es el promedio redondeado y aparece sola. Luego den **Guardar sentadilla**.

Si ese día no hay fisios, guarden sin puntajes y califiquen después en *Tomas guardadas*. Para votar desde el celular está `votacion_remota` (ver [sección 8](#votación-remota)).

<img src="docs/img/06_calificacion.png" alt="Calificación" width="900">

### Pestaña «Tomas guardadas»

Aquí está la lista de todas las sentadillas, con su etiqueta. Al hacer clic en una toma:

- se reproduce en 3D;
- se ven sus datos;
- se puede **completar o cambiar la calificación**.

El filtro sirve para buscar por participante o condición, y «Solo sin calificar» muestra lo pendiente.

<img src="docs/img/07_tomas_guardadas.png" alt="Tomas guardadas" width="900">

### Botón «Ayuda / tutorial»

El botón **Ayuda / tutorial** es un manual completo dentro de la app. Explica:

- la colocación de las IMUs;
- medidas y calibración;
- el protocolo de captura y la calificación;
- la guía de alteraciones;
- qué se guarda;
- los problemas comunes.

<img src="docs/img/08_ayuda.png" alt="Ayuda y tutorial" width="900">

## 7. Dónde se guarda todo

Todo queda **dentro de la carpeta `BioMetric`**, al lado del código:

| Carpeta | Qué guarda |
|---|---|
| **`BioMetric/BioMetric-Squat/`** | Las grabaciones con el **traje** (y con el simulador) |
| **`BioMetric/BioMetric-Squat-MediaPipe/`** | Las grabaciones con **cámara** |

<img src="docs/img/12_carpeta_datos.png" alt="Carpeta BioMetric-Squat" width="820">

### Los participantes

- **`P001/sujeto.json`** es la ficha de cada participante, dentro de su carpeta.
- **`participantes.csv`** tiene todas las fichas en una tabla.
- Cada fila de `dataset_index.csv` lleva copiados esos datos (`p_sex`, `p_age_years`, `p_injury_knee`…) para filtrar.

### Las grabaciones

Cada sentadilla guardada deja varios archivos con el mismo nombre base, **`<participante>_<condición>_<número>`**, por ejemplo `P001_CORRECTA_01`:

<img src="docs/img/13_carpeta_participante.png" alt="Archivos de una toma" width="820">

| Archivo | Contenido |
|---|---|
| `dataset_index.csv` *(en la raíz)* | **El archivo para empezar cualquier análisis**: una fila por sentadilla con etiqueta, promedio, puntajes de cada fisio, condición, datos del participante, duración, bajada de cadera y nombres de sus archivos |
| `….json` | Todo el detalle: etiqueta, puntaje de cada fisio (en vivo o después, presencial o remoto), historial de cambios, calidad de datos y copia de la ficha |
| `….bvh` | La sentadilla en 3D. Se reproduce en *Tomas guardadas*, en Axis Neuron o en Blender |
| `…_bvh.csv` | Fotogramas tal como llegaron del traje (~120 por segundo) |
| `…_angles.csv` | Ángulos clínicos por fotograma: rodilla (flexión, varo/valgo, rotación), cadera, tobillo, inclinación de tibia y tronco, de cada lado |
| `…_angles101.csv` | **Los mismos ángulos en 101 puntos (0 % a 100 % de la sentadilla).** Es lo más cómodo para comparar sentadillas o entrenar modelos |
| `…_norm101.csv` | Todos los canales del traje en 101 puntos |
| `…_vel101.csv` | Velocidades de cada canal en 101 puntos |
| `…_calc.csv`, `…_calc_norm101.csv` | Calculation Data de Axis Neuron (si está activa) |
| `…_events.csv` | Marcas de sincronización del botón «Sync», por ejemplo para alinear con sEMG |

> Para ángulos, usen **`_angles101.csv`**, no los canales crudos de `_norm101.csv`. En sentadilla profunda la rodilla pasa de 90° y los ángulos de Euler del BVH «saltan» ±180°.

### Cambiar la carpeta de datos

- **Windows:** editen la línea `set OUT=` en `iniciar_piloto.bat` o `iniciar_mediapipe.bat`.
- **Mac y Linux:** corran, por ejemplo, `OUT=/ruta/a/mis/datos ./iniciar_piloto.sh`.

## 8. Cómo funciona por dentro

### Puertos

| Puerto | Quién | Para qué |
|---|---|---|
| UDP **7002** | Axis Neuron → `main.py` | Esqueleto BVH (ClientPort) |
| UDP **7006** | Axis Neuron → `main.py` | Calculation Data (opcional) |
| ZeroMQ **5556 / 5557** | `main.py` → `app.py` | Reparte los fotogramas (BVH / Calc) |
| HTTP **8080 / 8081** | `main.py` | Visor simple del middleware |
| HTTP **8090** | `biometric/app.py` | **El grabador (traje)** |
| HTTP **8091** | `MediaPipe/app.py` | **El grabador (cámara)** |
| HTTP **8095 / 8096** | `vote.py` | Votación remota (celulares / administración) |

### Qué pasa en cada toma

1. **PLAY** empieza a guardar en memoria los fotogramas que llegan.
2. **STOP**:
   - detecta la sentadilla por la bajada de la cadera (inicio, fondo y fin) y cuenta cuántas hubo;
   - calcula los ángulos anatómicos (`kinematics.py`);
   - revisa la calibración. Si una IMU de muslo o pierna quedó con el rumbo girado, la rodilla «se abre» en el muñeco: avisa y guarda también la rodilla corregida (`*_corr`).
3. **Normaliza** la sentadilla a 101 puntos, del 0 % al 100 % del movimiento, para que todas tengan el mismo tamaño.
4. **Guardar** escribe los archivos de la [sección 7](#7-dónde-se-guarda-todo) y agrega una fila a `dataset_index.csv`.

### Archivos de código

| Archivo | Qué hace |
|---|---|
| `axisneuron-middleware/main.py` | Middleware UDP → ZeroMQ + visor web |
| `axisneuron-middleware/tui/` | Visor en la terminal, en Rust (opcional: `cargo run --release`) |
| `biometric/app.py` + `app.html` | Grabador: servidor y página |
| `biometric/kinematics.py` | Ángulos anatómicos y chequeo de calibración |
| `biometric/player.js` | Visor 3D |
| `biometric/simulate_axis.py` | Traje simulado (`--valgo 15`, `--error-rumbo 45` para probar avisos) |
| `biometric/pose_bvh.py`, `pose_cam.js` | Cámara → esqueleto BVH de Axis Neuron |
| `biometric/camcalib.py`, `camara.js` | Calibración del traje con ayuda de la cámara |
| `biometric/vote.py`, `vote.html` | Votación remota |
| `biometric/prueba_*.py` | Pruebas automáticas (`prueba_integracion`, `prueba_camara`, `prueba_mediapipe`) |

La documentación técnica completa está en [`BioMetric/axisneuron-middleware/biometric/README.md`](BioMetric/axisneuron-middleware/biometric/README.md) y en [`BioMetric/MediaPipe/README.md`](BioMetric/MediaPipe/README.md).

### Votación remota

1. Abran el grabador y luego `votacion_remota` (`.bat` / `.sh`).
2. Aparece un **PIN**. En la app, la píldora 📱 muestra el enlace y un código QR.
3. Los fisios lo abren en el celular (en la misma Wi-Fi) y votan cada sentadilla en 3D.

Si en el computador está instalado `cloudflared`, el enlace funciona desde cualquier lugar.

### Otras herramientas

- `reprocesar_tomas` recalcula los ángulos de las tomas ya guardadas.
- `prueba_integracion` corre el flujo completo sin traje y dice si todo está bien.

## 9. Problemas comunes

| Problema | Solución |
|---|---|
| Píldora roja **«Sin datos del traje»** | Revisen Broadcasting en Axis Neuron (sección [5B](#b-con-el-traje-perception-neuron)): UDP, BVH *Enable*, *Binary*, ClientPort **7002**. Con el simulador: que su ventana esté abierta |
| **«354 canales» sale 180** | Falta activar **Displacement** en *Output Format*. Sin él no se detecta la sentadilla |
| **WinError 10013 / 10048** u «Address already in use» | Hay otra copia corriendo. Cierren las ventanas negras viejas o ejecuten: Windows `taskkill /IM python.exe /F`; Mac/Linux `pkill -f main.py; pkill -f app.py` |
| «No encontré Python» | Instalen Python (sección 2). En Windows, marquen **Add python.exe to PATH** |
| Mac: «no se puede abrir porque es de un desarrollador no identificado» | Clic derecho → **Abrir** → **Abrir**. O en la Terminal: `xattr -dr com.apple.quarantine ~/Downloads/BioMetric` |
| Linux: «Permiso denegado» al correr un `.sh` | `chmod +x *.sh` en esa carpeta, o `bash archivo.sh` |
| El muñeco no imita bien, o «abre las rodillas» | Revisen correas y medidas, alejen celulares y metal, y recalibren. Si sale el aviso de rumbo: descartar, recalibrar y repetir |
| Cámara: «No se pudo cargar MediaPipe» | La primera vez necesita internet, o corran `descargar_mediapipe` una vez |
| Cámara: el navegador no pide permiso | Abran exactamente `http://127.0.0.1:8091`. En el candado de la barra de direcciones: Cámara → Permitir |

## 10. Buenas prácticas con los datos

- Solo **códigos** de participante (P001, P002…), **nunca nombres**. La lista que relaciona código con nombre se guarda aparte, con los consentimientos firmados.
- **No suban datos de participantes a GitHub.** El `.gitignore` de este repositorio ya ignora las carpetas `BioMetric-Squat*` por si hacen un *fork*.
- Las grabaciones reales del laboratorio se manejan dentro de la línea de investigación.

---

<p align="center">
Línea de investigación <b>BioMetric</b> · Semillero Protos · Universidad Nacional de Colombia<br>
Middleware base (<code>main.py</code>, <code>tui/</code>) del semillero Protos · Grabador BioMetric v12 (diciembre 2026)<br>
🎄 ¡Feliz Navidad y feliz 2027! 🎄
</p>
