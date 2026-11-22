"""Mega Autos - servicio que convierte una nota de la web en piezas para Instagram.
Pegás el link -> lee la nota -> la IA arma textos y copy -> genera feed, story y carrusel
-> (opcional) publica en Instagram. Con WATCH_FEED=1 detecta notas nuevas solo."""
import os, io, re, json, time, zipfile, threading, hmac, hashlib, secrets, xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont
from flask import Flask, request, jsonify, send_from_directory, send_file, Response, abort, g

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DATA_DIR", os.path.join(BASE, "data"))
OUT = os.path.join(DATA, "salida"); os.makedirs(OUT, exist_ok=True)
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or os.environ.get("APP_PASSWORD", "")
LIMITE_DEF = int(os.environ.get("DAILY_LIMIT_DEFAULT", "20"))
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
IG_ID, IG_TOKEN = os.environ.get("IG_USER_ID", ""), os.environ.get("IG_ACCESS_TOKEN", "")
TG_TOKEN, TG_CHAT = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
FEED_URL = os.environ.get("FEED_URL", "https://www.megautos.com/feed/")
UA = {"User-Agent": "Mozilla/5.0 (compatible; MegaAutosBot/1.0)"}

def _font(name, fallback):
    p = os.path.join(BASE, "fonts", name)
    return p if os.path.exists(p) else fallback
FONT_REG = _font("regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
FONT_BOLD = _font("bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
LOGO = Image.open(os.path.join(BASE, "logo.png")).convert("RGB")
RED = (228, 0, 15)
F = lambda p, s: ImageFont.truetype(p, s)

# ---------- 1) Leer la nota ----------
def descargar_foto(u):
    try:
        r = requests.get(u, headers=UA, timeout=30); r.raise_for_status()
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        return im if im.width >= 600 else None
    except Exception:
        return None

def leer_nota(url):
    r = requests.get(url, headers=UA, timeout=30); r.raise_for_status()
    s = BeautifulSoup(r.text, "html.parser")
    h1 = s.find("h1")
    if not h1: raise ValueError("No encontré el título de la nota")
    cont = h1
    while cont.parent and len(cont.find_all("p")) < 3: cont = cont.parent
    partes, bajada = [], ""
    sub = h1.find_next("h2")
    if sub: bajada = sub.get_text(" ", strip=True)
    for el in cont.find_all(["h2", "h3", "p"]):
        t = el.get_text(" ", strip=True)
        if re.match(r"^(COMENTARIOS|ULTIMAS NOTICIAS|ÚLTIMAS NOTICIAS)", t, re.I): break
        if t: partes.append(t)
    urls = []
    og = s.find("meta", property="og:image")
    if og and og.get("content"): urls.append(og["content"])
    for a in cont.find_all("a", href=True):
        if re.search(r"\.(jpe?g|png|webp)$", a["href"], re.I) and a.find("img"): urls.append(a["href"])
    vistos, fotos = set(), []
    for u in urls:
        k = re.sub(r"-\d+x\d+(?=\.\w+$)", "", u)
        if k in vistos: continue
        vistos.add(k)
        im = descargar_foto(u)
        if im: fotos.append(im)
        if len(fotos) >= 6: break
    if not fotos: raise ValueError("No pude descargar fotos de la nota")
    return {"titulo_web": h1.get_text(" ", strip=True), "bajada": bajada, "texto": "\n".join(partes)[:12000], "fotos": fotos}

# ---------- 2) IA ----------
PROMPT = """Sos editor de redes de Mega Autos, un medio automotriz argentino. A partir de la nota, devolvé SOLO un JSON con estas claves:
titulo (máximo 60 caracteres, noticioso, con mayúscula inicial y nombres propios; ej. Jeep lanzó la preventa del Avenger en Argentina),
bajada1 (segmento, posicionamiento o dato principal; ej. SUV de entrada de gama · primer Jeep electrificado),
bajada2 (motor · potencia · tracción o versiones; ej. 1.0 Turbo MHEV · 120 CV · caja automática CVT),
bajada3 (equipamiento o seguridad destacada),
cierre (precio, preventa, anticipo, garantía o disponibilidad),
mecanica (array de 4 a 6 strings de hasta 45 caracteres: motorización, potencia, torque, caja, tracción, versiones, dimensiones clave),
equipamiento (array de 4 a 6 strings de hasta 45 caracteres: equipamiento y seguridad),
precios (array de hasta 3 [etiqueta, valor] con versión y precio tal como figuran; vacío si no hay),
final (array de 1 a 3 strings cortos: preventa, anticipo, garantía o disponibilidad),
copy (descripción de Instagram en español rioplatense: gancho con emoji, 2 o 3 párrafos cortos, línea de precios con 💰 si hay, cierre "Todos los detalles en la nota completa, link en la bio", y 6 a 8 hashtags incluyendo #MegaAutos),
avisos (array de strings: cifras contradictorias en la nota indicando qué dato priorizaste, o datos importantes que faltan; vacío si no hay).
Reglas: resumí, no copies la nota; usá solo datos que estén en la nota, sin inventar precios, equipamiento ni prestaciones; cada bajada de hasta 60 caracteres; revisá ortografía, acentos, cifras, unidades (CV, Nm, mm, km) y nombres de versiones."""

def generar_textos(nota, url):
    import anthropic
    msg = anthropic.Anthropic().messages.create(model=MODEL, max_tokens=1800, messages=[{"role": "user",
        "content": f"{PROMPT}\n\nLink: {url}\nTítulo web: {nota['titulo_web']}\nBajada: {nota['bajada']}\n\nNOTA:\n{nota['texto']}"}])
    m = re.search(r"\{.*\}", msg.content[0].text, re.S)
    return json.loads(m.group(0))

# ---------- 3) Render (diseño editorial: foto hero, fondo carbón, tipografía blanca) ----------
GR, WHITE, SOFT = (20, 20, 20), (255, 255, 255), (230, 230, 230)
PH = 680
def font(bold, size): return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, int(size))

def cover(photo, w, h):
    r = max(w / photo.width, h / photo.height)
    p = photo.resize((int(photo.width * r) + 1, int(photo.height * r) + 1), Image.LANCZOS)
    x, y = (p.width - w) // 2, (p.height - h) // 2
    return p.crop((x, y, x + w, y + h))

def panel(im, photo, x, y, w, h): im.paste(cover(photo, int(w), int(h)), (int(x), int(y)))

def wrap(d, t, f, mw):
    L, c = [], ""
    for w in str(t).split():
        n = (c + " " + w).strip()
        if d.textlength(n, font=f) <= mw: c = n
        else: L.append(c); c = w
    return L + ([c] if c else [])

def txt(d, t, x, y, size, w, bold, col, lh):
    f = font(bold, size); L = wrap(d, t, f, w)
    for i, l in enumerate(L): d.text((x, y + i * lh), l, font=f, fill=col, anchor="ls")
    return y + len(L) * lh

def lienzo(w, h):
    im = Image.new("RGB", (w, h), GR); return im, ImageDraw.Draw(im)

def bullets(d, items, y0, y1):
    for z in (46, 42, 38, 34, 30, 26):
        f = font(False, z)
        if sum(len(wrap(d, b, f, 850)) * z * 1.3 + z * .5 for b in items) <= y1 - y0: break
    y = y0
    for b in items:
        d.rectangle((60, y - z * .6, 60 + z * .34, y - z * .26), fill=WHITE)
        y = txt(d, b, 60 + z * .34 + 22, y, z, 850, False, WHITE, z * 1.3) + z * .5
    return y

def story(P, j):
    im, d = lienzo(1080, 1920); p = P[0]
    H = round(min(860, max(640, 1080 * p.height / p.width))); panel(im, p, 0, 0, 1080, H)   # sin logo en la story
    y = txt(d, j["titulo"], 60, H + 96, 74, 960, True, WHITE, 84)
    if len(P) >= 4:
        y += 24
        for i in range(3): panel(im, P[i + 1], 60 + i * 328, y, 304, 203)
        y += 203 + 44
    else: y += 20
    B = [b for b in (j.get("bajada1"), j.get("bajada2"), j.get("bajada3")) if b]
    for z in (46, 42, 38, 34):
        f = font(False, z)
        if y + sum(len(wrap(d, b, f, 960)) * z * 1.3 + z * 1.7 for b in B) <= 1660: break
    for b in B: y = txt(d, b, 60, y + z * 1.2, z, 960, False, SOFT, z * 1.3) + z * .5
    return im

def placa(photo):
    im, d = lienzo(1080, 1350); panel(im, photo, 0, 0, 1080, PH)
    im.paste(LOGO.resize((220, 220), Image.LANCZOS), (0, 0)); return im, d

def placa_titular(p, j):
    im, d = placa(p); y = txt(d, j["titulo"], 60, PH + 96, 72, 960, True, WHITE, 82)
    txt(d, j.get("bajada1", ""), 60, y + 20, 42, 960, False, SOFT, 54); return im

def placa_lista(p, head, items):
    im, d = placa(p); txt(d, head, 60, PH + 86, 54, 960, True, WHITE, 62); bullets(d, items or [], PH + 170, 1290); return im

def placa_precio(p, j):
    im, d = placa(p); txt(d, "Precio y disponibilidad", 60, PH + 86, 54, 960, True, WHITE, 62); y = PH + 170
    for fila in (j.get("precios") or [])[:3]:
        et, val = fila[0], fila[1]
        d.text((60, y), str(et), font=font(False, 34), fill=(207, 207, 207), anchor="ls")
        d.text((60, y + 60), str(val), font=font(True, 56), fill=WHITE, anchor="ls"); y += 118
    bullets(d, j.get("final") or [], y + (14 if y > PH + 170 else 0), 1290); return im

# ---------- 4) Pipeline ----------
def slug_de(url): return (re.sub(r"[^a-z0-9-]", "", url.rstrip("/").split("/")[-1].lower()) or "nota")[:70]

def procesar(url):
    nota = leer_nota(url); t = generar_textos(nota, url)
    P = nota["fotos"]; pick = lambda i: P[i % len(P)]
    slug = slug_de(url); d = os.path.join(OUT, slug); os.makedirs(d, exist_ok=True)
    piezas = {"story_9x16": story(P, t), "placa_1": placa_titular(pick(0), t),
              "placa_2": placa_lista(pick(1), "Mecánica y versiones", t.get("mecanica")),
              "placa_3": placa_lista(pick(2), "Equipamiento y seguridad", t.get("equipamiento")),
              "placa_4": placa_precio(pick(3), t)}
    for n, im in piezas.items():
        im.save(os.path.join(d, n + ".png"))                 # para descargar
        im.save(os.path.join(d, n + ".jpg"), quality=95)     # Instagram exige JPEG
    open(os.path.join(d, "copy.txt"), "w", encoding="utf-8").write(t["copy"])
    meta = {"slug": slug, "url": url, "titulo": t["titulo"], "creado": datetime.now().isoformat(timespec="seconds"),
            "archivos": [n + ".png" for n in piezas], "copy": t["copy"], "avisos": t.get("avisos", []), "publicado": []}
    json.dump(meta, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
    return meta

def cargar(slug):
    p = os.path.join(OUT, slug, "meta.json")
    if not os.path.exists(p): abort(404)
    return json.load(open(p, encoding="utf-8"))

# ---------- 5) Instagram (Graph API) ----------
G = "https://graph.facebook.com/v21.0"
def ig_post(path, **p):
    r = requests.post(f"{G}/{path}", data={**p, "access_token": IG_TOKEN}, timeout=60); j = r.json()
    if r.status_code >= 400: raise RuntimeError(j.get("error", {}).get("message", str(j)))
    return j

def ig_esperar(cid):
    for _ in range(40):
        s = requests.get(f"{G}/{cid}", params={"fields": "status_code", "access_token": IG_TOKEN}, timeout=30).json().get("status_code")
        if s == "FINISHED": return
        if s == "ERROR": raise RuntimeError("Instagram rechazó la imagen")
        time.sleep(3)
    raise RuntimeError("Instagram tardó demasiado en procesar")

def publicar_ig(slug, destino):
    if not (IG_ID and IG_TOKEN and PUBLIC_URL): raise RuntimeError("Falta configurar IG_USER_ID, IG_ACCESS_TOKEN y PUBLIC_URL")
    m = cargar(slug); u = lambda n: f"{PUBLIC_URL}/salida/{slug}/{n}.jpg"
    if destino == "feed": c = ig_post(f"{IG_ID}/media", image_url=u("placa_1"), caption=m["copy"])
    elif destino == "story": c = ig_post(f"{IG_ID}/media", media_type="STORIES", image_url=u("story_9x16"))
    else:
        ids = []
        for n in ("placa_1", "placa_2", "placa_3", "placa_4"):
            h = ig_post(f"{IG_ID}/media", image_url=u(n), is_carousel_item="true"); ig_esperar(h["id"]); ids.append(h["id"])
        c = ig_post(f"{IG_ID}/media", media_type="CAROUSEL", children=",".join(ids), caption=m["copy"])
    ig_esperar(c["id"]); r = ig_post(f"{IG_ID}/media_publish", creation_id=c["id"])
    m["publicado"].append({"destino": destino, "cuando": datetime.now().isoformat(timespec="seconds"), "id": r.get("id")})
    json.dump(m, open(os.path.join(OUT, slug, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
    return r

# ---------- 6) Vigilante de notas nuevas (RSS) ----------
def avisar(texto):
    if TG_TOKEN and TG_CHAT:
        try: requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data={"chat_id": TG_CHAT, "text": texto}, timeout=20)
        except Exception: pass

def vigilar():
    vp = os.path.join(DATA, "vistos.json")
    vistos = set(json.load(open(vp))) if os.path.exists(vp) else None
    while True:
        try:
            root = ET.fromstring(requests.get(FEED_URL, headers=UA, timeout=30).content)
            links = [i.findtext("link") for i in root.iter("item") if i.findtext("link")]
            if vistos is None: vistos = set(links)   # primera vez: no procesar notas viejas
            for l in reversed(links):
                if l in vistos: continue
                vistos.add(l)
                try:
                    m = procesar(l); avisar(f"Piezas listas para revisar: {m['titulo']}\n{PUBLIC_URL}/")
                except Exception as e: avisar(f"Error procesando {l}: {e}")
            json.dump(sorted(vistos), open(vp, "w"))
        except Exception: pass
        time.sleep(int(os.environ.get("WATCH_MINUTES", "10")) * 60)

# ---------- Accesos por persona ----------
USERS_FILE, USOS_FILE, LOCK = os.path.join(DATA, "usuarios.json"), os.path.join(DATA, "usos.json"), threading.Lock()
def _leer(p): return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
def _guardar(p, d): json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
def hoy(): return datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).strftime("%Y-%m-%d")
def _hash(codigo, salt): return hashlib.sha256((salt + codigo).encode()).hexdigest()
def nombre_ok(n): return re.sub(r"[^a-z0-9._-]", "", n.lower())[:30]

def autenticar(nombre, codigo):
    if nombre.lower() == "admin":
        if ADMIN_PASSWORD and hmac.compare_digest(codigo, ADMIN_PASSWORD):
            return {"nombre": "admin", "admin": True, "puede_publicar": True, "limite": None}
        return None
    u = _leer(USERS_FILE).get(nombre.lower())
    if u and u.get("activo", True) and hmac.compare_digest(_hash(codigo, u["salt"]), u["hash"]):
        return {"nombre": u["nombre"], "admin": False, "puede_publicar": u.get("puede_publicar", False), "limite": u.get("limite", LIMITE_DEF)}
    return None

def usos_de(nombre): return _leer(USOS_FILE).get(hoy(), {}).get(nombre, 0)
def mover_uso(user, delta, tope=None):
    """Suma (o resta) un uso diario. Devuelve False si supera el límite."""
    with LOCK:
        d = _leer(USOS_FILE); dia = d.setdefault(hoy(), {}); n = dia.get(user["nombre"], 0)
        if delta > 0 and user["limite"] is not None and n >= user["limite"]: return False
        dia[user["nombre"]] = max(0, n + delta)
        for k in [k for k in d if k != hoy()][:-30]: d.pop(k, None)   # conserva ~30 días
        _guardar(USOS_FILE, d); return True

def nuevo_codigo(): return secrets.token_urlsafe(8)

# ---------- Web ----------
app = Flask(__name__, static_folder=None)

@app.before_request
def auth():
    if request.path.startswith("/salida/"): return   # las imágenes deben ser públicas para que Instagram las lea
    if not ADMIN_PASSWORD: return Response("Falta configurar ADMIN_PASSWORD", 503)
    a = request.authorization
    g.user = autenticar(a.username or "", a.password or "") if a else None
    if not g.user: return Response("Acceso restringido", 401, {"WWW-Authenticate": 'Basic realm="Mega Autos"'})
    if (request.path.startswith("/api/admin") or request.path == "/admin") and not g.user["admin"]:
        return jsonify(error="Solo para el administrador"), 403

@app.get("/")
def index(): return send_from_directory(os.path.join(BASE, "static"), "index.html")

@app.post("/api/generar")
def api_generar():
    url = (request.get_json(silent=True) or {}).get("url", "").strip()
    if not url.startswith("http"): return jsonify(error="Pegá un link válido"), 400
    if not mover_uso(g.user, +1): return jsonify(error="Alcanzaste el límite de generaciones de hoy. Probá mañana o pedile más cupo al administrador."), 429
    try: return jsonify(procesar(url))
    except Exception as e:
        mover_uso(g.user, -1); return jsonify(error=str(e)), 500

@app.get("/api/lista")
def api_lista():
    ms = [json.load(open(os.path.join(OUT, d, "meta.json"), encoding="utf-8")) for d in os.listdir(OUT) if os.path.exists(os.path.join(OUT, d, "meta.json"))]
    return jsonify(sorted(ms, key=lambda m: m["creado"], reverse=True)[:30])

@app.get("/api/nota/<slug>")
def api_nota(slug): return jsonify(cargar(slug))

@app.get("/api/zip/<slug>")
def api_zip(slug):
    m = cargar(slug); b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for f in m["archivos"] + ["copy.txt"]: z.write(os.path.join(OUT, slug, f), f)
    b.seek(0); return send_file(b, mimetype="application/zip", as_attachment=True, download_name=f"{slug}.zip")

@app.post("/api/publicar/<slug>")
def api_publicar(slug):
    if not g.user["puede_publicar"]: return jsonify(error="Tu usuario no tiene permiso para publicar en Instagram."), 403
    try: return jsonify(publicar_ig(slug, (request.get_json(silent=True) or {}).get("destino", "feed")))
    except Exception as e: return jsonify(error=str(e)), 500

@app.get("/api/me")
def api_me():
    u = dict(g.user); u["usos"] = usos_de(u["nombre"])
    u["restantes"] = None if u["limite"] is None else max(0, u["limite"] - u["usos"]); return jsonify(u)

@app.get("/admin")
def admin_page(): return send_from_directory(os.path.join(BASE, "static"), "admin.html")

@app.get("/api/admin/usuarios")
def adm_lista():
    us = _leer(USERS_FILE); usos = _leer(USOS_FILE).get(hoy(), {})
    return jsonify([{"nombre": k, "activo": v.get("activo", True), "limite": v.get("limite", LIMITE_DEF),
                     "puede_publicar": v.get("puede_publicar", False), "usos_hoy": usos.get(k, 0), "creado": v.get("creado")} for k, v in sorted(us.items())])

@app.post("/api/admin/usuarios")
def adm_crear():
    d = request.get_json(silent=True) or {}; n = nombre_ok(d.get("nombre", ""))
    if not n or n == "admin": return jsonify(error="Nombre inválido (usá letras y números, sin espacios)"), 400
    with LOCK:
        us = _leer(USERS_FILE)
        if n in us: return jsonify(error="Ese usuario ya existe"), 400
        c = nuevo_codigo(); salt = secrets.token_hex(8)
        us[n] = {"nombre": n, "salt": salt, "hash": _hash(c, salt), "activo": True, "limite": int(d.get("limite") or LIMITE_DEF),
                 "puede_publicar": bool(d.get("puede_publicar")), "creado": datetime.now().isoformat(timespec="seconds")}
        _guardar(USERS_FILE, us)
    return jsonify(nombre=n, codigo=c)   # el código se muestra una sola vez

@app.post("/api/admin/usuarios/<n>/codigo")
def adm_codigo(n):
    with LOCK:
        us = _leer(USERS_FILE)
        if n not in us: abort(404)
        c = nuevo_codigo(); us[n]["salt"] = secrets.token_hex(8); us[n]["hash"] = _hash(c, us[n]["salt"]); _guardar(USERS_FILE, us)
    return jsonify(nombre=n, codigo=c)

@app.patch("/api/admin/usuarios/<n>")
def adm_editar(n):
    d = request.get_json(silent=True) or {}
    with LOCK:
        us = _leer(USERS_FILE)
        if n not in us: abort(404)
        for k in ("activo", "puede_publicar"):
            if k in d: us[n][k] = bool(d[k])
        if "limite" in d: us[n]["limite"] = max(0, int(d["limite"]))
        _guardar(USERS_FILE, us)
    return jsonify(ok=True)

@app.delete("/api/admin/usuarios/<n>")
def adm_borrar(n):
    with LOCK:
        us = _leer(USERS_FILE); us.pop(n, None); _guardar(USERS_FILE, us)
    return jsonify(ok=True)

@app.get("/salida/<path:p>")
def salida(p): return send_from_directory(OUT, p)

if os.environ.get("WATCH_FEED") == "1": threading.Thread(target=vigilar, daemon=True).start()
if __name__ == "__main__": app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
