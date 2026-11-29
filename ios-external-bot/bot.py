import os, json, time, threading, logging, urllib.request, urllib.error, re
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import psycopg
from psycopg.rows import dict_row

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
DAYS=(1,5,7,31,365)
TOKEN=os.environ["TELEGRAM_BOT_TOKEN"]
SELLER_KEY=os.environ["ZENTRY_SELLER_KEY"]
SELLER_SECRET=os.environ["ZENTRY_SELLER_SECRET"]
DB=os.environ["DATABASE_URL"]
ADMINS={int(x.strip()) for x in os.environ["ADMIN_IDS"].split(",") if x.strip()}
if not ADMINS: raise RuntimeError("ADMIN_IDS is required")
PREFIX=os.getenv("LICENSE_PREFIX","RSIOS")
ENDPOINT="https://zentryauth.com/api/seller/v1/licenses/create"
ready=False

def db():
    return psycopg.connect(DB,row_factory=dict_row)

def init():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS rs_members(
            id bigint PRIMARY KEY, role text NOT NULL DEFAULT 'pending',
            balance bigint NOT NULL DEFAULT 0 CHECK(balance>=0),
            lang text NOT NULL DEFAULT 'es');
        CREATE TABLE IF NOT EXISTS rs_prices(
            member bigint NOT NULL, days int NOT NULL, cents bigint NOT NULL CHECK(cents>0),
            PRIMARY KEY(member,days));
        CREATE TABLE IF NOT EXISTS rs_orders(
            id bigint PRIMARY KEY, member bigint NOT NULL, days int NOT NULL,
            cents bigint NOT NULL, status text NOT NULL, license text,
            created timestamptz NOT NULL DEFAULT now());
        CREATE TABLE IF NOT EXISTS rs_ledger(
            id bigserial PRIMARY KEY, member bigint NOT NULL, cents bigint NOT NULL,
            actor bigint NOT NULL, note text NOT NULL, created timestamptz NOT NULL DEFAULT now());
        CREATE TABLE IF NOT EXISTS rs_state(key text PRIMARY KEY,value bigint NOT NULL);
        CREATE TABLE IF NOT EXISTS rs_actions(id bigint PRIMARY KEY);
        """)
        for a in ADMINS:
            c.execute("INSERT INTO rs_members(id,role) VALUES(%s,'admin') ON CONFLICT(id) DO UPDATE SET role='admin'",(a,))

def request(url,payload,headers=None,timeout=20):
    req=urllib.request.Request(url,data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json",**(headers or {})},method="POST")
    with urllib.request.urlopen(req,timeout=timeout) as r:
        return json.load(r)

def telegram(method,**kwargs):
    result=request("https://api.telegram.org/bot"+TOKEN+"/"+method,kwargs,timeout=40)
    if not result.get("ok"): raise RuntimeError("Telegram API failure")
    return result["result"]

def send(uid,text,buttons=None):
    data={"chat_id":uid,"text":text,"protect_content":True}
    if buttons: data["reply_markup"]={"inline_keyboard":buttons}
    telegram("sendMessage",**data)

def member(uid):
    with db() as c:
        c.execute("INSERT INTO rs_members(id) VALUES(%s) ON CONFLICT DO NOTHING",(uid,))
        return c.execute("SELECT * FROM rs_members WHERE id=%s",(uid,)).fetchone()

def price(c,uid,days):
    p=c.execute("SELECT cents FROM rs_prices WHERE days=%s AND member IN(%s,0) ORDER BY member DESC LIMIT 1",(days,uid)).fetchone()
    return p["cents"] if p else None

def money(n): return "$"+format(Decimal(n)/100,".2f")

def amount(s):
    v=Decimal(s)
    if not v.is_finite() or v<=0 or v>100000 or v*100!=(v*100).to_integral_value(): raise ValueError()
    return int(v*100)

def menu(uid):
    m=member(uid)
    en=m["lang"]=="en"
    text="◈ RS EXTERNAL IOS\nLICENSE SYSTEM\n━━━━━━━━━━━━━━\n"
    text+=("Account: " if en else "Cuenta: ")+str(uid)+"\n"
    text+=("Balance: " if en else "Saldo: ")+money(m["balance"])+"\n"
    text+=("Role: " if en else "Rango: ")+("admin" if uid in ADMINS else m["role"])
    buttons=[[{"text":"🔑 Licenses" if en else "🔑 Comprar keys","callback_data":"plans"}],
             [{"text":"📜 History" if en else "📜 Historial","callback_data":"history"}],
             [{"text":"ES / EN","callback_data":"lang"}]]
    if uid in ADMINS: buttons.append([{"text":"⚙ Admin","callback_data":"admin"}])
    send(uid,text,buttons)

def plans(uid):
    m=member(uid); en=m["lang"]=="en"
    if uid not in ADMINS and m["role"] not in ("regular","vip","dev"):
        return send(uid,"Access pending." if en else "Solicita acceso al administrador.")
    buttons=[]
    with db() as c:
        for d in DAYS:
            p=0 if uid in ADMINS else price(c,uid,d)
            if p is not None: buttons.append([{"text":str(d)+(" days" if en else " días")+" · "+("ADMIN" if uid in ADMINS else money(p)),"callback_data":"quote:"+str(d)}])
    if not buttons: return send(uid,"No prices configured." if en else "Precios aún no configurados.")
    send(uid,"Select a license." if en else "Selecciona una licencia.",buttons)

def history(uid):
    with db() as c:
        rows=c.execute("SELECT id,days,cents,status,license FROM rs_orders WHERE member=%s ORDER BY created DESC LIMIT 10",(uid,)).fetchall()
    send(uid,"📜 Historial / History\n"+("\n\n".join(str(r["id"])+" · "+str(r["days"])+"d · "+money(r["cents"])+" · "+r["status"]+("\n"+r["license"] if r["license"] else "") for r in rows) or "Sin movimientos / No orders"))

def quote(uid,d,quoteid):
    m=member(uid)
    if d not in DAYS or (uid not in ADMINS and m["role"] not in ("regular","vip","dev")): return
    with db() as c: p=0 if uid in ADMINS else price(c,uid,d)
    if p is None: return send(uid,"Precio no configurado / Price unavailable")
    send(uid,"🔑 "+str(d)+" días / days\nTotal: "+money(p),
         [[{"text":"Confirmar / Confirm","callback_data":f"buy:{d}:{p}:{quoteid}"}]])

def buy(uid,d,p,orderid):
    if d not in DAYS or p<0: return
    with db() as c:
        m=c.execute("SELECT * FROM rs_members WHERE id=%s FOR UPDATE",(uid,)).fetchone()
        existing=c.execute("SELECT * FROM rs_orders WHERE id=%s",(orderid,)).fetchone()
        if existing:
            return send(uid,"Pedido ya registrado / Order already registered.")
        if not m or (uid not in ADMINS and m["role"] not in ("regular","vip","dev")):
            return send(uid,"Acceso denegado / Access denied.")
        current=0 if uid in ADMINS else price(c,uid,d)
        if current is None or p!=current: return send(uid,"Precio cambió / Price changed.")
        if m["balance"]<p: return send(uid,"Saldo insuficiente / Insufficient balance.")
        c.execute("UPDATE rs_members SET balance=balance-%s WHERE id=%s",(p,uid))
        c.execute("INSERT INTO rs_orders(id,member,days,cents,status) VALUES(%s,%s,%s,%s,'pending')",(orderid,uid,d,p))
        c.execute("INSERT INTO rs_ledger(member,cents,actor,note) VALUES(%s,%s,%s,%s)",(uid,-p,uid,"order:"+str(orderid)))
    # No automatic retry: a timeout can occur after the remote license was created.
    try:
        data=request(ENDPOINT,{"key_prefix":PREFIX,"duration_type":"days","duration_value":d},
                     {"X-Seller-Key":SELLER_KEY,"X-Seller-Secret":SELLER_SECRET})
        key=data.get("data",{}).get("license_key")
        if data.get("success") is not True or not isinstance(key,str) or not key: raise RuntimeError("Unconfirmed license")
        with db() as c:
            c.execute("UPDATE rs_orders SET status='completed',license=%s WHERE id=%s AND status='pending'",(key,orderid))
    except Exception:
        logging.warning("Order %s requires reconciliation",orderid)
        send(uid,"⚠ Pedido en revisión / Order under review: "+str(orderid))
        for a in ADMINS:
            try: send(a,"Revisar pedido ZentryAuth: "+str(orderid))
            except Exception: pass
        return
    send(uid,"✅ RS EXTERNAL IOS\nKey: "+key+"\nDuración / Duration: "+str(d)+" días / days")

ADMIN_HELP="""⚙ RS ADMIN
/allow ID regular|vip|dev
/block ID
/credit ID USD
/price ID DIAS USD
/price 0 DIAS USD (global)
/pending
/refund PEDIDO
/resolve PEDIDO KEY
/members
Confirma en ZentryAuth antes de resolver/reembolsar.
"""
def admin(uid,parts,updateid):
    if uid not in ADMINS: return
    cmd=parts[0]
    if cmd=="/admin": return send(uid,ADMIN_HELP)
    with db() as c:
        if cmd=="/pending":
            rows=c.execute("SELECT id,member,days,cents FROM rs_orders WHERE status='pending' ORDER BY created LIMIT 30").fetchall()
            return send(uid,"Pendientes:\n"+("\n".join(str(r) for r in rows) or "0"))
        if cmd=="/members":
            rows=c.execute("SELECT id,role,balance FROM rs_members ORDER BY id LIMIT 50").fetchall()
            return send(uid,"Socios:\n"+("\n".join(str(r["id"])+" "+r["role"]+" "+money(r["balance"]) for r in rows) or "0"))
        if cmd not in ("/allow","/block","/credit","/price","/refund","/resolve"): return
        if not c.execute("INSERT INTO rs_actions(id) VALUES(%s) ON CONFLICT DO NOTHING RETURNING id",(updateid,)).fetchone(): return
        target=int(parts[1])
        if target<0: raise ValueError()
        if cmd in ("/allow","/block"):
            if not target or target in ADMINS: raise ValueError()
            role=parts[2] if cmd=="/allow" else "blocked"
            if role not in ("regular","vip","dev","blocked"): raise ValueError()
            c.execute("INSERT INTO rs_members(id,role) VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET role=excluded.role",(target,role))
        elif cmd=="/credit":
            n=amount(parts[2])
            if not c.execute("UPDATE rs_members SET balance=balance+%s WHERE id=%s RETURNING id",(n,target)).fetchone(): raise ValueError()
            c.execute("INSERT INTO rs_ledger(member,cents,actor,note) VALUES(%s,%s,%s,'credit')",(target,n,uid))
        elif cmd=="/price":
            d=int(parts[2]); n=amount(parts[3])
            if d not in DAYS: raise ValueError()
            c.execute("INSERT INTO rs_prices(member,days,cents) VALUES(%s,%s,%s) ON CONFLICT(member,days) DO UPDATE SET cents=excluded.cents",(target,d,n))
        else:
            r=c.execute("SELECT * FROM rs_orders WHERE id=%s AND status='pending' FOR UPDATE",(target,)).fetchone()
            if not r: raise ValueError()
            if cmd=="/refund":
                c.execute("UPDATE rs_orders SET status='refunded' WHERE id=%s",(target,))
                c.execute("UPDATE rs_members SET balance=balance+%s WHERE id=%s",(r["cents"],r["member"]))
                c.execute("INSERT INTO rs_ledger(member,cents,actor,note) VALUES(%s,%s,%s,%s)",(r["member"],r["cents"],uid,"refund:"+str(target)))
            else:
                key=parts[2]
                if not re.fullmatch(r"[A-Za-z0-9_-]{4,128}",key): raise ValueError()
                c.execute("UPDATE rs_orders SET status='completed',license=%s WHERE id=%s",(key,target))
    send(uid,"✅ Guardado / Saved")
    if cmd in ("/resolve","/refund"):
        send(r["member"],"Pedido / Order "+str(target)+" actualizado. Consulta /history.")

def handle(u):
    q=u.get("callback_query")
    m=q.get("message",{}) if q else u.get("message",{})
    if m.get("chat",{}).get("type")!="private": return
    uid=(q or m).get("from",{}).get("id")
    if not uid or m["chat"]["id"]!=uid: return
    member(uid)
    if q:
        telegram("answerCallbackQuery",callback_query_id=q["id"])
        parts=q.get("data","").split(":")
        if parts[0]=="plans": plans(uid)
        elif parts[0]=="history": history(uid)
        elif parts[0]=="admin": admin(uid,["/admin"],u["update_id"])
        elif parts[0]=="lang":
            with db() as c: c.execute("UPDATE rs_members SET lang=CASE WHEN lang='es' THEN 'en' ELSE 'es' END WHERE id=%s",(uid,))
            menu(uid)
        elif parts[0]=="quote" and len(parts)==2: quote(uid,int(parts[1]),u["update_id"])
        elif parts[0]=="buy" and len(parts)==4: buy(uid,*map(int,parts[1:]))
        return
    parts=m.get("text","").split()
    if not parts: return
    cmd=parts[0].split("@")[0].lower(); parts[0]=cmd
    if cmd in ("/start","/menu","/help"): menu(uid)
    elif cmd=="/id": send(uid,str(uid))
    elif cmd=="/history": history(uid)
    elif cmd=="/buy": plans(uid)
    elif uid in ADMINS: admin(uid,parts,u["update_id"])

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if ready else 503)
        self.end_headers()
        self.wfile.write(b"ok" if ready else b"starting")
    def log_message(self,*args): pass

def main():
    global ready
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0",int(os.getenv("PORT","10000"))),Health).serve_forever,daemon=True).start()
    init()
    telegram("getMe")
    telegram("deleteWebhook",drop_pending_updates=False)
    with db() as c:
        row=c.execute("SELECT value FROM rs_state WHERE key='offset'").fetchone()
    offset=row["value"] if row else 0
    while True:
        try:
            updates=telegram("getUpdates",offset=offset,timeout=25,allowed_updates=["message","callback_query"])
            ready=True
            for u in updates:
                try: handle(u)
                except (ValueError,IndexError,InvalidOperation):
                    uid=(u.get("callback_query") or u.get("message") or {}).get("from",{}).get("id")
                    if uid:
                        try: send(uid,"Datos inválidos / Invalid input")
                        except Exception: pass
                except Exception:
                    logging.warning("Update %s failed",u["update_id"])
                offset=u["update_id"]+1
                with db() as c:
                    c.execute("INSERT INTO rs_state(key,value) VALUES('offset',%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(offset,))
        except Exception:
            ready=False
            logging.warning("Polling unavailable; retrying without printing secrets")
            time.sleep(5)

if __name__=="__main__": main()
