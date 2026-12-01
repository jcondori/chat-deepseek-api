# Uso de chat-deepseek-api (cliente con navegador)

Cliente no oficial de **chat.deepseek.com** (la web gratuita, no la API de pago `api.deepseek.com`). Maneja un Chrome real, así que la web resuelve el login, el antibots y la prueba de trabajo. Usar `DeepseekBrowserAPI`; el cliente HTTP `DeepseekAPI` ya no funciona (el antibots lo bloquea en el login).

- Repo: `E:\Documents\otherprojects\chat-deepseek-api`
- Python: `E:\Documents\otherprojects\chat-deepseek-api\.venv\Scripts\python.exe` (ya tiene todo instalado)
- Perfil de Chrome con la sesión iniciada: `<repo>\.chrome-profile\` (ignorado por git; no copiarlo ni compartirlo)

## Desde la línea de comandos

```powershell
cd E:\Documents\otherprojects\chat-deepseek-api
.venv\Scripts\python examples\browser_app.py --headless "tu pregunta"
```

- Imprime la respuesta en streaming por stdout y `(chat id: <uuid>)` por stderr.
- `--think`: activa DeepThink; el razonamiento sale con el prefijo `[thinking]` y la respuesta con `[answer]`.
- `--search`: activa la búsqueda web.
- `--image RUTA` (alias `--file`): adjunta una imagen o archivo (PDF, docx, txt...) al primer mensaje; repetible para varios. Espera a que DeepSeek termine de procesarlos antes de enviar.
- Sin pregunta: abre un chat interactivo (`> `) que mantiene el contexto entre mensajes.
- Sin `--headless`: se ve la ventana de Chrome.
- `--list-chats`: lista los chats guardados (`id  título`, con `*` los fijados).
- `--delete-chat <id> [<id>...]`: borra esos chats.
- `--delete-all-chats`: borra **todos** los chats de la cuenta; pide escribir `yes` (o `--yes` para no preguntar). Es irreversible: no ejecutarlo sin que el usuario lo pida expresamente.
- Para preguntas con tildes o ñ, usar `$env:PYTHONIOENCODING='utf-8'` (PowerShell) o `PYTHONIOENCODING=utf-8` (Git Bash).

## Desde Python

```python
import asyncio
from chat_deepseek_api.browser_api import DeepseekBrowserAPI
from chat_deepseek_api.stream_parser import THINKING

PROFILE = r"E:\Documents\otherprojects\chat-deepseek-api\.chrome-profile"

async def main():
    app = await DeepseekBrowserAPI.create(profile_dir=PROFILE, headless=True)
    try:
        await app.new_chat()                       # chat vacío
        respuesta = ""
        async for chunk in app.chat("¿Cuánto es 17*23?", thinking_enabled=True):
            delta = chunk.choices[0].delta         # delta.type: "thinking" o "text"
            if delta.type != THINKING:
                respuesta += delta.content
        print(respuesta, "| chat:", app.chat_id)

        # Otra pregunta en el mismo chat (conserva el contexto):
        async for chunk in app.chat("¿Y por 2?"):
            print(chunk.choices[0].delta.content, end="")
    finally:
        await app.close()

asyncio.run(main())
```

Ejecutar con el Python del `.venv`, o desde otro entorno con `pip install -e "E:\Documents\otherprojects\chat-deepseek-api[browser]"`.

Siempre pasar `profile_dir=PROFILE`: si se omite, la librería usa `~/.chat-deepseek-api/chrome-profile`, que no tiene sesión.

### Referencia

| Función | Qué hace |
|---|---|
| `await DeepseekBrowserAPI.create(profile_dir=..., headless=True)` | Abre Chrome y comprueba la sesión. También sirve `async with DeepseekBrowserAPI(...) as app:` |
| `await app.new_chat()` | Abre un chat vacío. El id se conoce después del primer mensaje, en `app.chat_id` |
| `await app.open_chat(chat_id)` | Abre un chat existente |
| `app.chat(msg, id=None, thinking_enabled=None, search_enabled=None, files=None)` | Generador async de `MessageData`. `id` abre ese chat antes de enviar; `None` sigue el chat abierto. `None` en las opciones deja lo que tenga la interfaz. `files`: ruta o lista de rutas a adjuntar (imágenes, PDF, docs) |
| `await app.list_chats(limit=None)` | Lista de chats guardados (dicts con `id`, `title`, `pinned`, `updated_at`), los más recientes primero |
| `await app.delete_chat(id_o_lista)` | Borra uno o varios chats (irreversible) |
| `await app.delete_all_chats()` | Borra todos los chats de la cuenta, incluidos los fijados (irreversible) |
| `await app.close()` | Cierra Chrome (con `keep_open=True` lo deja abierto para que la siguiente ejecución se conecte por el puerto 9333) |

Otros parámetros de `create`: `response_timeout` (s, por defecto 300), `dump_dir` (guarda el stream crudo), `verbose_level`, `keep_open`, `cdp_port`, `extra_args` (más flags de Chrome).

## API HTTP en Docker

Contenedor con Google Chrome + la API (`chat_deepseek_api/server.py`), publicada solo en `127.0.0.1:8788`. El perfil vive en el volumen `profile`.

1. `cp .env.docker.example .env.docker` y llenar `DEEPSEEK_API_TOKEN` (`openssl rand -hex 32`) y `VNC_PASSWORD`.
2. `docker compose build`
3. Login (una vez, o cuando venza la sesión): `docker compose stop api`, luego `docker compose run --rm --service-ports login`, abrir `http://localhost:6080/vnc.html`, iniciar sesión en DeepSeek (con usuario y contraseña pide además un código MFA por correo la primera vez). Al ver el chat, Chrome se cierra solo y guarda las cookies; el comando termina con `Logged in; profile saved.`
4. `docker compose up -d api` y revisar `docker compose logs api` (debe decir `DeepSeek browser ready.`).

El login no sirve copiado desde Windows: las cookies del perfil de Windows están cifradas con DPAPI. `api` y `login` usan el mismo perfil: nunca a la vez.

Todas las rutas salvo `/health` piden `Authorization: Bearer <DEEPSEEK_API_TOKEN>`:

| Ruta | Qué hace |
|---|---|
| `GET /health` | `{"ok": true}` |
| `POST /chat` | JSON `{"message", "chat_id"?, "think"?, "search"?, "stream"?}` o multipart con los mismos campos y uno o más `file`. Sin `chat_id` abre un chat nuevo. Responde `{"chat_id", "thinking", "text"}`; con `stream` true, NDJSON (`{"type": "thinking"/"text", "content"}` y al final `{"type": "done", "chat_id"}` o `{"type": "error"}`) |
| `GET /chats?limit=N` | `{"chats": [...]}` |
| `DELETE /chats/{id}` | Borra ese chat |

```powershell
curl.exe -H "Authorization: Bearer $env:DS_TOKEN" -F "message=<prompt.txt" -F "file=@foto.png" http://127.0.0.1:8788/chat
```

En Windows, `curl` manda los argumentos con tildes o `ñ` en la página de códigos de la consola, no en UTF-8, y la API responde `400 form fields must be UTF-8`. Por eso el mensaje va en un archivo UTF-8 (`message=<prompt.txt`); con texto ASCII basta `-F "message=..."`.

Atiende un chat a la vez (las demás peticiones esperan). Errores: `400` con el motivo, `401` sin token, `413` si pasa `MAX_UPLOAD_MB`, `502` con solo el tipo de error (el detalle queda en `docker compose logs api`). Autoprueba sin navegador: `docker compose run --rm api test`.

## Límites

- **Una pregunta a la vez** por instancia (una pestaña); las llamadas a `chat()` concurrentes esperan en cola.
- Cada ejecución del CLI abre y cierra Chrome (unos segundos). Para muchas preguntas, reutilizar una instancia desde Python.
- `parent_message_id` se ignora: la web siempre continúa desde el último mensaje del chat abierto.
- No usar el mismo perfil desde dos procesos a la vez: Chrome no lo permite.
- Es la web gratuita: puede haber límites de uso, y automatizarla va contra los términos de DeepSeek. Usarlo con moderación.

## Problemas comunes

| Error | Solución |
|---|---|
| `Not logged in and Chrome is headless...` | La sesión venció. El usuario debe ejecutar `.venv\Scripts\python examples\browser_app.py --login`, iniciar sesión en la ventana y cerrarla (requiere a una persona: no hacerlo en automático). |
| API: `docker compose logs api` con `Not logged in and Chrome is headless` | Sesión vencida en el volumen: repetir el paso de login de "API HTTP en Docker". |
| `Chrome exited at startup...` | Hay otro Chrome usando `.chrome-profile`: cerrarlo y reintentar. |
| `TimeoutError: No response from DeepSeek` | La web no respondió o cambió. Repetir sin `--headless` para ver la página, y con `--dump <carpeta>` para revisar el stream. |
| Respuesta vacía o texto raro | Probablemente cambió el formato del stream: revisar con `--dump` y ajustar `chat_deepseek_api/stream_parser.py`. |
