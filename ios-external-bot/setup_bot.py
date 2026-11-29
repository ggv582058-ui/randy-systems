"""Temporary Telegram setup service. No orders or license calls in setup mode."""
import os, json, hashlib, hmac, urllib.request, urllib.error, threading, time, logging, re, secrets
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

TOKEN=os.getenv("TELEGRAM_BOT_TOKEN","")
EXPECTED="ios_externalabot"
ADMINS={int(x.strip()) for x in os.getenv("ADMIN_IDS","").split(",") if x.strip().isdigit()}
SECRET=hmac.new(TOKEN.encode(),b"rs-external-webhook-v1",hashlib.sha256).hexdigest()
BASE=os.getenv("RENDER_EXTERNAL_URL","").rstrip("/")
ready=False
seen=set()
pending={}
DAYS=(1,5,7,31,365)
LABELS={"create":"🔑 Crear key","reset":"🔄 Reset HWID","ban":"🔒 Bloquear key","unban":"🔓 Desbloquear key"}
lock=threading.Lock()
logging.basicConfig(level=logging.INFO)

def tg(method, **data):
    req=urllib.request.Request("https://api.telegram.org/bot"+TOKEN+"/"+method,
        data=json.dumps(data).encode(),headers={"Content-Type":"application/json"},method="POST")
    with urllib.request.urlopen(req,timeout=10) as res: result=json.load(res)
    if not result.get("ok"): raise RuntimeError("Telegram API rejected request")
    return result["result"]

def register():
    global ready
    if not TOKEN or not BASE:
        logging.info("Waiting for Telegram configuration")
        return
    while not ready:
        try:
            bot=tg("getMe")
            if bot.get("username","").lower()!=EXPECTED:
                logging.error("Unexpected bot identity; refusing to register webhook")
                return
            tg("setWebhook",url=BASE+"/telegram",secret_token=SECRET,allowed_updates=["message","callback_query"])
            ready=True
            logging.info("Verified Telegram bot identity and registered webhook")
        except Exception:
            logging.warning("Telegram setup failed; retrying")
            time.sleep(10)

def database_probe():
    url=os.getenv("DATABASE_URL","").strip()
    if not url:
        return "DATABASE_URL pendiente"
    if not url.startswith(("postgresql://","postgres://")):
        return "DATABASE_URL no es una URL PostgreSQL"
    try:
        import psycopg
    except ImportError:
        return "dependencia psycopg no instalada"
    try:
        with psycopg.connect(url,connect_timeout=5) as conn:
            conn.execute("SELECT 1").fetchone()
        return "conexión PostgreSQL verificada"
    except Exception as exc:
        return "conexión PostgreSQL fallida ("+type(exc).__name__+")"

def prepare_database():
    if not os.getenv("DATABASE_URL"):
        logging.info("Database configuration pending")
        return
    try:
        import psycopg
    except ImportError:
        # Compatibility fallback until the Render build command installs requirements.
        import subprocess, sys
        from pathlib import Path
        try:
            subprocess.run([sys.executable,"-m","pip","install","--disable-pip-version-check","-r",str(Path(__file__).with_name("requirements.txt"))],check=True,timeout=90,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except Exception:
            logging.warning("Database driver installation failed; configure build command")
            return
    try:
        import psycopg
        logging.info("PostgreSQL driver import verified")
    except ImportError:
        logging.warning("PostgreSQL driver import failed")
    logging.info("Database check: %s",database_probe())

def available(action):
    if not (os.getenv("ZENTRY_SELLER_KEY") and os.getenv("ZENTRY_SELLER_SECRET")):
        return "Faltan credenciales de ZentryAuth en Render."
    if not os.getenv("DATABASE_URL"):
        return "Falta configurar una base de datos persistente para registrar operaciones."
    if os.getenv("OWNER_LICENSE_ACTIONS")!="enabled":
        return "Las operaciones reales todavía no están habilitadas."
    if action in ("ban","unban") and os.getenv("ZENTRY_"+action.upper()+"_PATH","") not in ("/api/seller/v1/licenses/"+action,"/seller/v1/licenses/"+action):
        return "Falta verificar la ruta de esta operación en ZentryAuth."
    check=database_probe()
    if check!="conexión PostgreSQL verificada": return check
    return None

KNOWN_CODES={"INVALID_SELLER_KEY","INVALID_SELLER_SECRET","INVALID_LICENSE","HWID_MISMATCH","EXPIRED","MAINTENANCE","VERSION_BLOCKED","AUTH_MODE_MISMATCH","OK","CLAIMED"}
def api_code(data):
    if not isinstance(data,dict): return "NO_JSON_OBJECT"
    value=data.get("code")
    if not isinstance(value,str) and isinstance(data.get("error"),dict): value=data["error"].get("code")
    return value if isinstance(value,str) and value in KNOWN_CODES else "UNRECOGNIZED_CODE"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def pending_operations(uid):
    if database_probe()!="conexión PostgreSQL verificada": return "PostgreSQL no disponible."
    import psycopg
    try:
        with psycopg.connect(os.environ["DATABASE_URL"].strip(),connect_timeout=5) as conn:
            if conn.execute("SELECT to_regclass('rs_owner_license_actions')").fetchone()[0] is None:
                return "No hay operaciones registradas."
            rows=conn.execute("SELECT update_id,action,status FROM rs_owner_license_actions WHERE actor=%s ORDER BY created_at DESC LIMIT 10",(uid,)).fetchall()
        return "📋 Últimas operaciones\n"+("\n".join(str(i)+" · "+a+" · "+s for i,a,s in rows) if rows else "Sin operaciones.")
    except Exception:
        return "No se pudo consultar el historial."

def perform(uid,update,action,argument):
    blocked=available(action)
    if blocked: return "⚠ "+blocked
    import psycopg
    try:
        with psycopg.connect(os.environ["DATABASE_URL"].strip(),connect_timeout=5) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS rs_owner_license_actions(
                update_id bigint PRIMARY KEY, actor bigint NOT NULL,
                action text NOT NULL, status text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now())""")
            if not conn.execute("INSERT INTO rs_owner_license_actions(update_id,actor,action,status) VALUES(%s,%s,%s,'pending') ON CONFLICT DO NOTHING RETURNING update_id",(update,uid,action)).fetchone():
                return "Operación ya registrada. No se repetirá."
    except Exception:
        return "⚠ No se pudo registrar la operación. No se envió a ZentryAuth."
    payload={"duration_type":"days","duration_value":int(argument),"key_prefix":os.getenv("LICENSE_PREFIX","RSIOS")} if action=="create" else {"license_key":argument}
    path="/api/seller/v1/licenses/"+action if action in ("create","reset") else os.environ["ZENTRY_"+action.upper()+"_PATH"]
    if not path.startswith("/api/"): path="/api"+path
    try:
        req=urllib.request.Request("https://zentryauth.com"+path,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json","X-Seller-Key":os.environ["ZENTRY_SELLER_KEY"],"X-Seller-Secret":os.environ["ZENTRY_SELLER_SECRET"]},method="POST")
        # Do not follow redirects carrying seller credentials; never retry a mutation automatically.
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=15) as res:
            http_status=res.status
            data=json.loads(res.read(262144))
        code=api_code(data)
        logging.info("ZentryAuth operation %s action=%s HTTP=%s code=%s success=%s",update,action,http_status,code,isinstance(data,dict) and data.get("success") is True)
        if not isinstance(data,dict) or data.get("success") is not True:
            raise RuntimeError("API_SUCCESS_NOT_CONFIRMED")
        details=data.get("data")
        key=details.get("license_key") if action=="create" and isinstance(details,dict) else None
        if action=="create" and (not isinstance(key,str) or not key.strip()):
            logging.warning("ZentryAuth operation %s success response lacks documented license_key",update)
            raise RuntimeError("MISSING_LICENSE_KEY")
        with psycopg.connect(os.environ["DATABASE_URL"].strip(),connect_timeout=5) as conn:
            conn.execute("UPDATE rs_owner_license_actions SET status='completed' WHERE update_id=%s",(update,))
        return "✅ "+LABELS[action]+": completado por ZentryAuth."+(("\nKey: "+key+"\nDuración: "+argument+" días") if key else "")
    except urllib.error.HTTPError as exc:
        try: code=api_code(json.loads(exc.read(16384)))
        except Exception: code="NO_JSON_OBJECT"
        logging.warning("ZentryAuth operation %s HTTP=%s code=%s",update,exc.code,code)
        if exc.code==401 and code in ("INVALID_SELLER_KEY","INVALID_SELLER_SECRET"):
            return "⚠ ZentryAuth rechazó la autenticación: "+code+". Revisa las credenciales en Render. Operación: "+str(update)
        return "⚠ ZentryAuth HTTP "+str(exc.code)+" · "+code+". Revisa el panel antes de repetir. Operación: "+str(update)
    except Exception as exc:
        logging.warning("Owner license operation %s needs review; exception=%s",update,type(exc).__name__)
        return "⚠ Resultado no confirmado. Revisa ZentryAuth antes de repetir. Operación: "+str(update)

def owner_action(uid,update,words):
    command=words[0].split("@")[0].lower()
    if command=="/cancel":
        if len(words)>1 and (not pending.get(uid) or not hmac.compare_digest(pending[uid][0],words[1])):
            return "Esta confirmación ya no está vigente."
        pending.pop(uid,None)
        return "Operación cancelada."
    if command=="/confirm":
        entry=pending.get(uid)
        if len(words)==1 and entry and time.monotonic()<=entry[3]:
            return "Pulsa el botón Confirmar del mensaje anterior o escribe /confirm "+entry[0]+". No se ha generado ninguna key."
        if len(words)!=2 or not entry or not hmac.compare_digest(entry[0],words[1]) or time.monotonic()>entry[3]:
            return "Confirmación inválida o vencida. Inicia otra operación."
        pending.pop(uid,None)
        return perform(uid,update,entry[1],entry[2])
    action={"/create":"create","/reset":"reset","/ban":"ban","/unban":"unban"}.get(command)
    if not action: return None
    if len(words)!=2:
        return "Selecciona duración con /create 1, 5, 7, 31 o 365." if action=="create" else "Usa "+command+" KEY (sin compartirla en grupos)."
    arg=words[1]
    if action=="create" and (not arg.isdigit() or int(arg) not in DAYS): return "Duración no válida."
    if action!="create" and not re.fullmatch(r"[A-Za-z0-9_-]{4,128}",arg): return "Formato de key no válido."
    blocked=available(action)
    if blocked: return "⚠ "+blocked
    code=secrets.token_hex(4)
    pending[uid]=(code,action,arg,time.monotonic()+120)
    target=arg+" días" if action=="create" else "key terminada en "+arg[-4:]
    return LABELS[action]+" · "+target+"\nConfirma con el botón en los próximos 2 minutos.\nAlternativa manual: /confirm "+code

def confirmation_markup(code):
    return {"inline_keyboard":[[{"text":"✅ Confirmar","callback_data":"confirm:"+code},{"text":"❌ Cancelar","callback_data":"cancel:"+code}]]}

def process_callback(u):
    q=u["callback_query"]
    m=q.get("message",{})
    uid=q.get("from",{}).get("id")
    if uid not in ADMINS or m.get("chat",{}).get("type")!="private" or m.get("chat",{}).get("id")!=uid:
        tg("answerCallbackQuery",callback_query_id=q["id"],text="Acceso restringido.")
        return
    match=re.fullmatch(r"(confirm|cancel):([0-9a-f]{8})",q.get("data",""))
    if not match:
        tg("answerCallbackQuery",callback_query_id=q["id"],text="Acción inválida.")
        return
    with lock:
        entry=pending.get(uid)
        if not entry or time.monotonic()>entry[3] or not hmac.compare_digest(entry[0],match[2]):
            tg("answerCallbackQuery",callback_query_id=q["id"],text="Confirmación vencida o utilizada.",show_alert=True)
            return
        tg("answerCallbackQuery",callback_query_id=q["id"],text="Procesando…")
        result=owner_action(uid,u["update_id"],["/"+match[1],match[2]])
        try:
            tg("editMessageReplyMarkup",chat_id=uid,message_id=m["message_id"],reply_markup={"inline_keyboard":[]})
        except Exception:
            logging.warning("Could not clear confirmation buttons")
        tg("sendMessage",chat_id=uid,text=result,protect_content=True)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def reply(self,status,body=b""):
        self.send_response(status);self.end_headers();self.wfile.write(body)
    def do_GET(self):
        if self.path=="/ready": return self.reply(200 if ready else 503,b"setup-ready" if ready else b"not-configured")
        self.reply(200,b"RS EXTERNAL IOS setup service")
    def do_POST(self):
        if not ready or not TOKEN or self.path!="/telegram" or not hmac.compare_digest(self.headers.get("X-Telegram-Bot-Api-Secret-Token",""),SECRET):
            return self.reply(403)
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=262144: return self.reply(400)
            u=json.loads(self.rfile.read(n))
            if "callback_query" in u:
                process_callback(u)
                return self.reply(200)
            m=u.get("message",{})
            if m.get("chat",{}).get("type")!="private": return self.reply(200)
            uid=m["chat"]["id"]
            if m.get("from",{}).get("id")!=uid: return self.reply(200)
            cmd=m.get("text","").split()
            if not cmd: return self.reply(200)
            with lock:
                update=u["update_id"]
                if update in seen: return self.reply(200)
                cmd=cmd[0].split("@")[0].lower()
                owner=uid in ADMINS
                markup={"keyboard":[[{"text":"/status"},{"text":"/id"}]],"resize_keyboard":True}
                if owner: markup["keyboard"] += [[{"text":"🔑 Crear key"},{"text":"🔄 Reset HWID"}],[{"text":"🔒 Bloquear key"},{"text":"🔓 Desbloquear key"}],[{"text":"/admin"},{"text":"/operations"}]]
                raw=m.get("text","").strip()
                shortcuts={v:k for k,v in LABELS.items()}
                if owner and raw in shortcuts:
                    action=shortcuts[raw]
                    if action=="create":
                        message="🔑 Selecciona duración. La creación requiere confirmación."
                        markup={"keyboard":[[{"text":"/create 1"},{"text":"/create 5"},{"text":"/create 7"}],[{"text":"/create 31"},{"text":"/create 365"}],[{"text":"/admin"}]],"resize_keyboard":True}
                    else:
                        message="Envía /"+action+" KEY para "+LABELS[action].split(" ",1)[1]+". Se solicitará confirmación."
                elif owner and cmd in ("/create","/reset","/ban","/unban","/confirm","/cancel"):
                    message=owner_action(uid,update,m.get("text","").split())
                    entry=pending.get(uid)
                    if entry and time.monotonic()<=entry[3] and (cmd in ("/create","/reset","/ban","/unban","/confirm")) and ("/confirm "+entry[0]) in message:
                        markup=confirmation_markup(entry[0])
                elif cmd=="/operations" and owner: message=pending_operations(uid)
                elif cmd=="/id": message="Tu ID de Telegram: "+str(uid)
                elif cmd=="/admin":
                    if not owner: message="🔒 Acceso restringido al propietario."
                    else:
                        message="👑 RS EXTERNAL IOS | OWNER\n━━━━━━━━━━━━━━\nAcceso de propietario autorizado.\nTelegram: conectado.\nZentryAuth: "+("credenciales presentes (sin verificar)" if os.getenv("ZENTRY_SELLER_KEY") and os.getenv("ZENTRY_SELLER_SECRET") else "pendiente")+"\nBase de datos: "+("configurada (sin verificar)" if os.getenv("DATABASE_URL") else "pendiente")+"\nVentas: desactivadas.\nOperaciones de propietario: "+("habilitadas para verificar" if os.getenv("OWNER_LICENSE_ACTIONS")=="enabled" else "pendientes de configuración")+"\nUsa los botones para crear, resetear, bloquear o desbloquear.\n/status — Estado del servicio."
                elif cmd=="/status":
                    message="◈ Estado del sistema\nTelegram: conectado.\nCompras de socios: desactivadas."
                    if owner:
                        missing=[k for k in ("ZENTRY_SELLER_KEY","ZENTRY_SELLER_SECRET","DATABASE_URL") if not os.getenv(k)]
                        message+="\nConfiguración: "+(", ".join(missing) if missing else "credenciales presentes (sin verificar)")
                        message+="\nPostgreSQL: "+database_probe()
                        message+="\nCrear / Reset: "+(available("create") or "listo para solicitar confirmación; API sin probar")
                        message+="\nBloqueo / Desbloqueo: rutas pendientes de verificar."
                elif cmd in ("/start","/menu","/help"):
                    message="◈ RS EXTERNAL IOS\nLICENSE SYSTEM · RS SYSTEMS\n━━━━━━━━━━━━━━\n"+("👑 Bienvenido, propietario.\n/admin — Panel de configuración.\n" if owner else "Bienvenido.\n")+"Servicio en configuración.\nLas compras y la generación de keys todavía están desactivadas."
                else: message="Sistema en configuración. Usa /start."
                tg("sendMessage",chat_id=uid,text=message,reply_markup=markup,protect_content=True)
                if len(seen)>=4096: seen.clear()
                seen.add(update)
            return self.reply(200)
        except Exception:
            logging.warning("Webhook processing failed")
            return self.reply(503)

if __name__=="__main__":
    server=ThreadingHTTPServer(("0.0.0.0",int(os.getenv("PORT","10000"))),Handler)
    threading.Thread(target=register,daemon=True).start()
    threading.Thread(target=prepare_database,daemon=True).start()
    server.serve_forever()
