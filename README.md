# CAM Multi-Cámara

Aplicación web local para convertir uno o varios teléfonos móviles en
cámaras inalámbricas y visualizar sus transmisiones desde una
computadora. También permite enviar cada cámara a **OBS Studio** o a
**VLC** mediante una URL MJPEG.

El proyecto utiliza Python, Flask, WebSocket y la cámara del navegador
del teléfono. La interfaz se abre desde la computadora y permite crear y
eliminar cámaras dinámicamente, consultar su estado y obtener un código
QR para conectar cada celular.

> **Estado del proyecto:** README elaborado a partir del código fuente
> compartido. No se han indicado todavía el nombre definitivo del
> repositorio, la versión de Python probada ni una licencia de
> distribución.

## Características

-   **Panel multi-cámara:** interfaz web adaptable que muestra las
    cámaras agregadas.
-   **Alta y baja dinámica:** crea cámaras desde el panel y las elimina
    cuando ya no se necesitan.
-   **Transmisión desde el celular:** utiliza la cámara del dispositivo
    mediante `getUserMedia()` y envía imágenes JPEG por WebSocket.
-   **Vista en vivo en la PC:** cada cámara aparece en una tarjeta con
    indicador `LIVE` u `OFFLINE`.
-   **Integración con OBS Studio y VLC:** entrega una URL HTTP con flujo
    MJPEG independiente del panel HTTPS.
-   **Conexión mediante QR:** genera un código QR para abrir
    directamente el transmisor correspondiente a cada cámara.
-   **Controles de imagen:** permite elegir resolución, FPS, orientación
    y rotación.
-   **Vista previa local:** el celular muestra la imagen que está
    enviando.
-   **Certificado HTTPS local:** genera automáticamente un certificado
    autofirmado para habilitar el acceso a la cámara desde el navegador
    móvil.
-   **Estadísticas de transmisión:** muestra resolución enviada, FPS
    aproximados, bitrate y tamaño del búfer.

## Cómo funciona

La aplicación se divide en dos servicios:

  ------------------------------------------------------------------------
  Servicio                        Puerto Protocolo        Función
  ---------------- --------------------- ---------------- ----------------
  Panel y                         `5000` HTTPS +          Interfaz,
  recepción de                           WebSocket seguro transmisores
  cámaras                                (WSS)            móviles, API y
                                                          recepción de
                                                          imágenes

  Salida para                     `5001` HTTP             Distribución de
  OBS/VLC                                                 cada cámara
                                                          mediante MJPEG
  ------------------------------------------------------------------------

Flujo general:

1.  Se ejecuta el servidor en la computadora.
2.  Se abre el panel en `https://localhost:5000/`.
3.  Se pulsa **Añadir Cámara**.
4.  Se abre la cámara creada y se escanea el QR con el teléfono, o se
    abre manualmente la dirección indicada.
5.  Se acepta el aviso del certificado autofirmado, si el navegador lo
    presenta.
6.  En el teléfono se concede permiso para utilizar la cámara y se pulsa
    **Iniciar Transmisión**.
7.  El servidor recibe los JPEG por WebSocket y los publica como MJPEG.
8.  El panel de la PC, OBS Studio o VLC puede mostrar el flujo.

## Requisitos

-   Una computadora con Python instalado.
-   Un teléfono con navegador compatible con
    `navigator.mediaDevices.getUserMedia()` y WebSocket.
-   La computadora y el teléfono conectados a la misma red local.
-   Puertos TCP `5000` y `5001` disponibles y permitidos por el
    firewall.
-   OBS Studio o VLC, si se desea utilizar la salida MJPEG.

La versión mínima de Python no está declarada en el código. Se
recomienda utilizar **Python 3.10 o posterior** y verificar la
compatibilidad de las dependencias en el sistema operativo elegido.

## Instalación

### 1. Descargar el proyecto

Clona el repositorio o descarga sus archivos:

``` bash
git clone https://github.com/USUARIO/REPOSITORIO.git
cd REPOSITORIO
```

Reemplaza `USUARIO/REPOSITORIO` por la dirección real del repositorio.

### 2. Crear un entorno virtual (recomendado)

**Windows:**

``` powershell
py -m venv .venv
.venv\Scripts\activate
```

**Linux:**

``` bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Instalar dependencias

``` bash
python -m pip install --upgrade pip
python -m pip install Flask flask-sock cryptography segno pillow
```

`segno` y `pillow` se utilizan para generar los códigos QR. Son
opcionales para el funcionamiento básico de la transmisión:

-   Sin `segno`, la aplicación sigue funcionando, pero no puede generar
    QR.
-   Con `segno` y `pillow`, el QR se entrega como PNG.
-   Con `segno` pero sin `pillow`, el código intenta utilizar `pypng` si
    está instalado; si no hay un backend PNG, genera el QR como SVG.

Instalación alternativa del backend PNG:

``` bash
python -m pip install pypng
```

## Ejecución

Guarda el código principal en un archivo, por ejemplo `cam_multi.py`, y
ejecútalo:

``` bash
python cam_multi.py
```

Al iniciar, la aplicación:

-   Limpia el archivo `cameras.json`, si existe.
-   Genera `cert.pem` y `key.pem` si todavía no existen.
-   Inicia el servicio HTTP para OBS/VLC en el puerto `5001`.
-   Inicia el panel HTTPS en el puerto `5000`.
-   Intenta abrir automáticamente el panel en el navegador
    predeterminado.

Direcciones habituales:

-   Panel en la computadora: `https://localhost:5000/`
-   Panel desde otro dispositivo de la red:
    `https://IP_LOCAL_DE_LA_PC:5000/`
-   Flujo para OBS/VLC: `http://IP_LOCAL_DE_LA_PC:5001/video_feed/cam01`

La dirección IP local se detecta automáticamente. Si la computadora
tiene varias interfaces de red, VPN o adaptadores virtuales, conviene
comprobar que la IP mostrada sea accesible desde el teléfono.

## Uso desde un teléfono

1.  En el panel de la computadora, crea una cámara.
2.  Haz clic en la tarjeta de esa cámara.
3.  Escanea el QR con el teléfono o abre la URL HTTPS que aparece en el
    panel.
4.  Si aparece una advertencia de seguridad, revisa el apartado
    [Certificado HTTPS autofirmado](#certificado-https-autofirmado).
5.  Autoriza el acceso a la cámara.
6.  Configura resolución, FPS, formato y rotación.
7.  Pulsa **Iniciar Transmisión**.

### Opciones de transmisión

  Opción       Valores disponibles
  ------------ --------------------------------------------------
  Resolución   Máxima detectada, 1080p, 720p, 540p, 480p y 360p
  FPS          20, 24, 25 y 30
  Formato      Automático, vertical (9:16) y horizontal (16:9)
  Rotación     0°, 90°, 180° y 270°

La resolución efectiva depende de las capacidades del dispositivo. El
valor `720p` aparece seleccionado inicialmente y el código intenta
detectar la resolución máxima disponible.

## Integración con OBS Studio

1.  Crea una cámara desde el panel.
2.  Selecciona su tarjeta para consultar la URL de OBS.
3.  En OBS, agrega una fuente **Media Source** (Fuente multimedia).
4.  Desactiva la opción de archivo local, si aparece.
5.  Introduce la URL con este formato:

``` text
http://IP_LOCAL_DE_LA_PC:5001/video_feed/cam01
```

6.  Reemplaza la IP y el identificador por los correspondientes a tu
    instalación.

El endpoint entrega un flujo `multipart/x-mixed-replace` con imágenes
JPEG (MJPEG). Si OBS no muestra la imagen, comprueba primero que el
teléfono esté transmitiendo y que puedas abrir la URL desde otro
navegador o reproductor.

### Uso con VLC

En VLC, abre **Medio → Abrir ubicación de red** e introduce la misma URL
MJPEG:

``` text
http://IP_LOCAL_DE_LA_PC:5001/video_feed/cam01
```

## API HTTP

La aplicación expone los siguientes endpoints:

  -------------------------------------------------------------------------------
  Método                  Ruta                            Descripción
  ----------------------- ------------------------------- -----------------------
  `GET`                   `/`                             Panel multi-cámara

  `GET`                   `/<cam_id>/transmitir`          Página transmisora para
                                                          el teléfono

  `GET`                   `/<cam_id>`                     Devuelve el panel
                                                          principal

  `GET`                   `/video_feed/<cam_id>`          Flujo MJPEG desde el
                                                          servicio HTTPS

  `GET`                   `/ws/<cam_id>`                  Conexión WebSocket para
                                                          recibir imágenes

  `GET`                   `/api/cameras`                  Lista las cámaras
                                                          existentes

  `POST`                  `/api/add_camera`               Crea una cámara

  `POST`                  `/api/delete_camera/<cam_id>`   Elimina una cámara

  `GET`                   `/api/status`                   Estado de conexión y
                                                          tamaño del último JPEG

  `GET`                   `/qr/<cam_id>`                  Código QR en PNG o SVG

  `GET`                   `/qr/<cam_id>/url`              URL del transmisor en
                                                          texto

  `GET`                   `/qr/<cam_id>/status`           Diagnóstico de la
                                                          generación del QR

  `GET`                   `/video_feed/<cam_id>`          Flujo MJPEG para
                                                          OBS/VLC en el puerto
                                                          `5001`
  -------------------------------------------------------------------------------

### Ejemplos de respuestas

Consultar cámaras:

``` http
GET /api/cameras
```

Crear una cámara:

``` http
POST /api/add_camera
```

Eliminar una cámara:

``` http
POST /api/delete_camera/cam01
```

Consultar el estado:

``` http
GET /api/status
```

El estado se considera conectado cuando se recibió al menos un fotograma
durante los últimos tres segundos.

## Archivos generados

  Archivo          Uso
  ---------------- ---------------------------------------------
  `cert.pem`       Certificado TLS autofirmado
  `key.pem`        Clave privada utilizada por el certificado
  `cameras.json`   Registro auxiliar del estado de las cámaras

**Importante sobre `cameras.json`:** no es una configuración persistente
ni una copia de las transmisiones. Se elimina al iniciar el programa y
se vuelve a generar con información auxiliar de las cámaras activas. Los
fotogramas JPEG no se guardan en ese archivo.

El certificado y la clave se conservan entre ejecuciones. Si cambia la
IP local, el certificado existente podría no incluir la nueva dirección;
en ese caso será necesario regenerarlo.

## Certificado HTTPS autofirmado

El navegador del teléfono requiere un contexto seguro para permitir el
acceso a la cámara. Por eso, el servidor principal utiliza HTTPS y
genera un certificado autofirmado.

Al conectarse desde el celular puede aparecer una advertencia indicando
que el certificado no es de confianza. Esto ocurre porque el certificado
fue creado localmente y no está firmado por una autoridad certificadora
reconocida.

-   Comprueba que estás accediendo a la IP local correcta de tu
    computadora.
-   No aceptes certificados inesperados en redes que no controles.
-   El certificado autofirmado no equivale a una configuración TLS
    confiable para publicar el servicio en Internet.

## Red y firewall

Los dos servicios escuchan en `0.0.0.0`, por lo que pueden aceptar
conexiones desde otras interfaces de red.

Para utilizar la aplicación en una red local:

-   Permite el tráfico TCP entrante al puerto `5000`.
-   Permite el tráfico TCP entrante al puerto `5001` si vas a utilizar
    OBS o VLC desde otro dispositivo.
-   Comprueba que el teléfono y la PC estén en la misma red y que el
    router no tenga activado el aislamiento entre clientes Wi-Fi.
-   Si utilizas una VPN, verifica que no esté alterando la ruta o la IP
    local detectada.

No es necesario abrir estos puertos en el router hacia Internet para el
uso habitual dentro de la red local.

## Seguridad: consideraciones importantes

Esta versión está pensada para pruebas y uso controlado en una red
local. Antes de utilizarla en una red compartida o exponerla a Internet,
hay que tener en cuenta:

-   **No hay autenticación:** cualquier dispositivo que pueda alcanzar
    el servidor puede consultar, crear o eliminar cámaras y acceder a
    los flujos.
-   **No hay autorización por cámara:** conocer el identificador de una
    cámara es suficiente para solicitar su transmisión.
-   **El puerto 5001 utiliza HTTP sin cifrado:** el flujo MJPEG de
    OBS/VLC viaja sin TLS.
-   **La clave privada no tiene contraseña:** `key.pem` debe mantenerse
    protegida y no debe publicarse en el repositorio.
-   **No debe exponerse directamente a Internet:** se recomienda
    incorporar autenticación, autorización, protección contra
    solicitudes no autorizadas y una configuración de servidor adecuada
    antes de hacerlo.
-   **El servidor integrado de Flask no está pensado como servidor de
    producción.**

No subas `key.pem`, certificados privados, datos de red sensibles ni
archivos temporales al repositorio.

## Solución de problemas

### El teléfono no permite abrir la cámara

-   Accede mediante `https://`, no mediante `http://`.
-   Comprueba que aceptaste la advertencia del certificado para la
    dirección correcta.
-   Verifica que el navegador tenga permiso para usar la cámara.
-   Prueba con un navegador actualizado que soporte `getUserMedia()` y
    WebSocket.
-   Comprueba que el puerto `5000` no esté bloqueado.

### El QR no se genera

Instala las dependencias:

``` bash
python -m pip install segno pillow
```

Si no quieres generar PNG, puedes instalar `segno` y permitir que la
aplicación utilice SVG como alternativa.

### La cámara aparece como OFFLINE

-   Comprueba que hayas pulsado **Iniciar Transmisión** en el teléfono.
-   Verifica que el navegador siga abierto y que la pantalla no haya
    suspendido la pestaña.
-   Comprueba que el WebSocket pueda conectarse al puerto `5000`.
-   Revisa la consola de Python para detectar errores de conexión.

### OBS o VLC no muestran imagen

-   Confirma que la cámara esté transmitiendo y aparezca como `LIVE` en
    el panel.
-   Comprueba que estás usando el puerto `5001`, no el `5000`.
-   Verifica la URL y el identificador de cámara.
-   Asegúrate de que el firewall permita el puerto `5001`.

### El teléfono no encuentra la computadora

-   Comprueba la IP local de la PC.
-   Verifica que ambos dispositivos estén conectados a la misma red.
-   Desactiva temporalmente VPN o adaptadores que puedan interferir con
    la detección de IP.
-   Revisa el firewall y el aislamiento de clientes Wi-Fi del router.

## Limitaciones conocidas del código actual

-   Las cámaras se crean en memoria y comienzan vacías en cada
    ejecución.
-   El archivo JSON es auxiliar y se borra al iniciar.
-   La aplicación no incorpora autenticación ni gestión de usuarios.
-   La calidad y fluidez dependen de la cámara, el navegador, la red
    Wi-Fi y los recursos de la computadora.
-   La IP local se detecta al solicitar determinadas páginas y puede no
    ser la interfaz de red deseada en equipos con varias conexiones.
-   El certificado se genera con la IP detectada en ese momento; una
    modificación de IP puede requerir regenerarlo.
-   El servicio de OBS/VLC utiliza HTTP sin cifrado.

## Tecnologías utilizadas

-   [Python](https://www.python.org/)
-   [Flask](https://flask.palletsprojects.com/)
-   [Flask-Sock](https://flask-sock.readthedocs.io/)
-   [cryptography](https://cryptography.io/)
-   [Segno](https://segno.readthedocs.io/)
-   [Pillow](https://python-pillow.org/) (opcional, para salida PNG)
-   HTML, CSS y JavaScript
-   WebSocket y MJPEG

## Licencia

No se especificó una licencia en el código compartido. Antes de publicar
el repositorio, agrega un archivo `LICENSE` con la licencia que hayas
elegido y actualiza esta sección.

------------------------------------------------------------------------

**CAM Multi-Cámara** --- convierte teléfonos móviles en cámaras
inalámbricas para una red local.
