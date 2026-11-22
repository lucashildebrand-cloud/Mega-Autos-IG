# Mega Autos · Generador automático para Instagram

Pegás solo el link de la nota → el servicio lee la nota y baja sus fotos → la IA arma titular, bajadas, mecánica, equipamiento, precios y copy →
genera la story 9:16 (sin logo) y el carrusel de 4 placas 4:5 (con logo) en PNG, con el diseño editorial del brief →
vos revisás (incluye avisos de cifras contradictorias) y publicás o descargás el zip.
Con `WATCH_FEED=1` detecta solo las notas nuevas del sitio y te avisa por Telegram cuando las piezas están listas.

## Poner en línea (ej. Render, Railway o Fly.io)
1. Subí esta carpeta a un repositorio de GitHub.
2. Creá un servicio web desde el Dockerfile. Agregá un disco persistente montado en `/data`.
3. Cargá estas variables de entorno:

| Variable | Para qué |
|---|---|
| `ANTHROPIC_API_KEY` | Clave de la API de Claude (console.anthropic.com). Obligatoria. |
| `ADMIN_PASSWORD` | Tu contraseña de administrador (usuario: `admin`). **Obligatoria**: sin ella el servicio no abre. |
| `DAILY_LIMIT_DEFAULT` | Opcional. Generaciones por día para cada persona nueva (por defecto 20). |
| `PUBLIC_URL` | Dirección pública del servicio, sin barra final (ej. https://megautos-ig.onrender.com). |
| `WATCH_FEED` | `1` para detectar notas nuevas solas (consulta https://www.megautos.com/feed/). |
| `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` | Opcional: aviso al celular cuando hay piezas nuevas. |
| `IG_USER_ID`, `IG_ACCESS_TOKEN` | Opcional: para publicar en Instagram desde el panel. |

## Publicar en Instagram (opcional)
Requiere una cuenta de Instagram Profesional vinculada a una página de Facebook y una app en developers.facebook.com
con el permiso `instagram_content_publish`. De ahí salen el `IG_USER_ID` y el token de larga duración (se renueva cada ~60 días).
Mientras no lo configures, usás "Descargar todo (.zip)" y subís a mano.

## Ajustes de diseño
- Tipografía real: copiá los archivos como `fonts/regular.ttf` y `fonts/bold.ttf`.
- Logo: reemplazá `logo.png` (cuadrado).
- Textos y tono del copy: editá `PROMPT` en `app.py`.
- Piezas: funciones `portada`, `slide_puntos`, `slide_precios`, `slide_cierre`.

## Accesos por persona
Solo entra quien vos autorices. Nadie puede usar el servicio sin usuario y código.

1. Entrá con usuario `admin` y tu `ADMIN_PASSWORD`, y abrí **Accesos** (arriba a la derecha, o `/admin`).
2. Escribí el nombre de la persona (ej. `ana`), el límite de notas por día y si puede publicar en Instagram. Tocá **Crear acceso**.
3. Se muestra su código personal **una sola vez**. Pasáselo: entra con su nombre como usuario y ese código como contraseña.
4. Desde la misma pantalla podés **pausar** o **eliminar** a cualquiera (deja de entrar al instante), **cambiar su límite diario**, **generar un código nuevo** si lo pierde, y ver cuántas notas generó hoy.

Notas:
- Los códigos se guardan cifrados (hash); ni vos ni yo podemos leerlos, solo regenerarlos.
- El límite por persona protege el crédito de tu cuenta de la API.
- Por defecto, las personas con acceso pueden generar y descargar, pero **no publicar** en Instagram: ese permiso lo das vos.
- Las imágenes ya generadas tienen una dirección pública (la necesita Instagram para publicarlas), aunque difícil de adivinar si no conocés el nombre de la nota.
- Todos los usuarios ven la lista de notas ya procesadas.
