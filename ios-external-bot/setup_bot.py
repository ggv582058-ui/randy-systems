"""Temporary Telegram setup service. No orders or license calls in setup mode."""
import os, json, hashlib, hmac, urllib.request, threading, time, logging
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

TOKEN=os.getenv("TELEGRAM_BOT_TOKEN","")
EXPECTED="ios_externalabot"
SECRET=hmac.new(TOKEN.encode(),b"rs-external-webhook-v1",hashlib.sha256).hexdigest()
BASE=os.getenv("RENDER_EXTERNAL_URL","").rstrip("/")
ready=False
seen=set()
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
            tg("setWebhook",url=BASE+"/telegram",secret_token=SECRET,allowed_updates=["message"])
            ready=True
            logging.info("Verified Telegram bot identity and registered webhook")
        except Exception:
            logging.warning("Telegram setup failed; retrying")
            time.sleep(10)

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
            u=json.loads(self.rfile.read(n));m=u.get("message",{})
            if m.get("chat",{}).get("type")!="private": return self.reply(200)
            uid=m["chat"]["id"]
            cmd=m.get("text","").split()
            if not cmd: return self.reply(200)
            with lock:
                update=u["update_id"]
                if update in seen: return self.reply(200)
                cmd=cmd[0].split("@")[0].lower()
                if cmd=="/id": message="Tu ID de Telegram: "+str(uid)
                elif cmd in ("/start","/menu","/help"):
                    message="◈ RS EXTERNAL IOS\nLICENSE SYSTEM · RS SYSTEMS\n━━━━━━━━━━━━━━\nServicio en configuración.\nLas compras y la generación de keys todavía están desactivadas.\n/id — Ver tu ID de Telegram."
                else: message="Sistema en configuración. Usa /start o /id."
                tg("sendMessage",chat_id=uid,text=message)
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
