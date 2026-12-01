"""Owner-only RS Premium license administration via independent API."""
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

API="https://randy-rs-premium-api-h8ky.onrender.com"
API_TOKEN=os.getenv("RS_BOT_TOKEN","").strip()
LABELS.update({"extend":"📅 Renovar key","info":"🔎 Consultar key"})
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def api(path,payload):
    if len(API_TOKEN)<32: raise RuntimeError("Falta configurar RS_BOT_TOKEN en Render.")
    req=urllib.request.Request(API+"/admin/v1/keys"+path,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json","X-RS-Admin-Token":API_TOKEN},method="POST")
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=25) as res:
            result=json.load(res)
        if not isinstance(result,dict): raise RuntimeError("Respuesta inválida de la API.")
        return result
    except urllib.error.HTTPError as e:
        if e.code==401: raise RuntimeError("La API rechazó el token de Telegram.") from None
        if e.code==404: raise RuntimeError("Licencia o ruta no encontrada.") from None
        if e.code==400: raise RuntimeError("Datos inválidos.") from None
        raise RuntimeError("API HTTP "+str(e.code)+". Comprueba el panel antes de repetir.") from None
    except (urllib.error.URLError,TimeoutError):
        raise RuntimeError("API no disponible o resultado incierto. No repitas sin consultar el panel.") from None

def summary(row):
    expiry=time.strftime("%Y-%m-%d %H:%M UTC",time.gmtime(int(row["expires_at"])))
    return str(row.get("label") or "Sin nombre")+" · "+str(row.get("status",""))+"\nVence: "+expiry+"\nDispositivos: "+str(row.get("devices",0))+"/"+str(row.get("max_devices",1))+"\nID: "+str(row["id"])

def list_keys(search="",offset=0):
    try:
        data=api("/list",{"search":search,"offset":offset})
        rows=data.get("items",[])
        output=["🔑 Licencias RS Premium"]
        for row in rows[:10]: output.append(summary(row))
        if not rows: output.append("Sin resultados.")
        if len(rows)>10 or data.get("next_offset") is not None:
            output.append("Más: /keys "+str(offset+10)+" "+search)
        return "\n\n".join(output)[:4000]
    except RuntimeError as e: return "⚠ "+str(e)

def perform(uid,update,action,argument):
    try:
        if action=="create":
            row=api("",argument)
            if not isinstance(row.get("key"),str) or not row.get("id"): raise RuntimeError("Creación no confirmada. Consulta el panel antes de repetir.")
            return "✅ Licencia RS Premium creada\nNombre: "+argument["label"]+"\nKey: "+row["key"]+"\nDías: "+str(argument["duration_days"])+"\nID: "+row["id"]+"\nGuarda la key; no puede recuperarse desde el servidor."
        row=api("/manage",{"action":{"ban":"block","unban":"unblock"}.get(action,action),**argument})
        return "✅ "+LABELS[action]+"\n"+summary(row)+("\nDispositivos liberados: "+str(row.get("detached",0)) if action=="reset" else "")
    except RuntimeError as e: return "⚠ "+str(e)
    except Exception:
        logging.warning("RS Premium operation %s result unconfirmed",update)
        return "⚠ Resultado no confirmado. Consulta el panel antes de repetir."

def owner_action(uid,update,words):
    command=words[0].split("@")[0].lower()
    if command in ("/cancel","/confirm"):
        entry=pending.get(uid)
        if not entry or len(words)!=2 or not hmac.compare_digest(entry[0],words[1]) or time.monotonic()>entry[3]:
            return "Confirmación inválida o vencida."
        pending.pop(uid,None)
        if command=="/cancel": return "Operación cancelada."
        return perform(uid,update,entry[1],entry[2])
    action={"/create":"create","/reset":"reset","/ban":"ban","/unban":"unban","/extend":"extend","/info":"info"}.get(command)
    if not action: return None
    if action=="create":
        if len(words)<3 or not words[1].isdigit(): return "Usa /create DIAS NOMBRE o /create DIAS DISPOSITIVOS NOMBRE."
        days=int(words[1]); devices=1; start=2
        if len(words)>=4 and words[2].isdigit(): devices=int(words[2]); start=3
        name=" ".join(words[start:])
        if not 1<=days<=3650 or not 1<=devices<=10 or not 1<=len(name)<=120: return "Días 1–3650, dispositivos 1–10, nombre 1–120 caracteres."
        arg={"duration_days":days,"max_devices":devices,"label":name}
        target=name+" · "+str(days)+" días · "+str(devices)+" dispositivo(s)"
    else:
        if action=="extend":
            if len(words)!=3 or not words[1].isdigit() or not 1<=int(words[1])<=3650: return "Usa /extend DIAS KEY_O_ID."
            arg={"target":words[2],"days":int(words[1])}
        else:
            if len(words)!=2: return "Usa "+command+" KEY_O_ID."
            arg={"target":words[1]}
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,128}",arg["target"]): return "Formato de key o ID no válido."
        target="licencia terminada en "+arg["target"][-4:]
        if action=="extend": target+=" · "+str(arg["days"])+" días adicionales"
        if action=="info": return perform(uid,update,action,arg)
    if len(API_TOKEN)<32: return "⚠ Falta RS_BOT_TOKEN en Render."
    code=secrets.token_hex(4)
    pending[uid]=(code,action,arg,time.monotonic()+120)
    return LABELS[action]+" · "+target+"\nConfirma en los próximos 2 minutos.\nAlternativa manual: /confirm "+code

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
        self.reply(200,b"RS EXTERNAL IOS license administration")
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
                    command={"create":"/create 31 Nombre del cliente","extend":"/extend 31 KEY_O_ID","info":"/info KEY_O_ID"}.get(action,"/"+action+" KEY_O_ID")
                    message="Envía "+command+". Las modificaciones requieren confirmación."
                elif owner and cmd in ("/create","/reset","/ban","/unban","/extend","/info","/confirm","/cancel"):
                    message=owner_action(uid,update,m.get("text","").split())
                    entry=pending.get(uid)
                    if entry and ("/confirm "+entry[0]) in message: markup=confirmation_markup(entry[0])
                elif owner and cmd in ("/keys","/operations"):
                    words=raw.split(maxsplit=2)
                    offset=int(words[1]) if len(words)>1 and words[1].isdigit() else 0
                    search=words[2] if offset or (len(words)>1 and words[1]=="0") else raw.partition(" ")[2]
                    if len(words)<3 and len(words)>1 and words[1].isdigit(): search=""
                    message=list_keys(search,offset)
                elif cmd=="/id": message="Tu ID de Telegram: "+str(uid)
                elif cmd in ("/admin","/start","/menu","/help","/status"):
                    if not owner: message="🔒 Acceso restringido al propietario."
                    else:
                        markup={"keyboard":[[{"text":"🔑 Crear key"},{"text":"🔄 Reset HWID"}],[{"text":"🔒 Bloquear key"},{"text":"🔓 Desbloquear key"}],[{"text":"📅 Renovar key"},{"text":"🔎 Consultar key"}],[{"text":"/keys"},{"text":"/status"}]],"resize_keyboard":True}
                        message="◈ RS EXTERNAL IOS | OWNER\n━━━━━━━━━━━━━━\nAPI RS Premium independiente\n/create DIAS NOMBRE\n/create DIAS DISPOSITIVOS NOMBRE\n/keys [nombre]\n/info KEY_O_ID\n/reset KEY_O_ID\n/ban KEY_O_ID\n/unban KEY_O_ID\n/extend DIAS KEY_O_ID"
                        if cmd=="/status":
                            try:
                                api("/list",{"offset":0,"search":""})
                                message+="\n✅ API autenticada y base de datos accesible."
                            except RuntimeError as e: message+="\n⚠ "+str(e)
                else: message="Usa /start."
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
    server.serve_forever()
