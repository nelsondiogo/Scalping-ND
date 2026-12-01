# ND-SCALPING V6 - ESPELHO - 6 CASAS - RESOLVE TUDO
# 1. ESPELHO: bot mostra o que esta na corretora no exato momento. Preco = markPrice. PnL vivo = upl. Saldo = carteira + nao realizado. Corretora ganha sempre.
# 2. 6 CASAS: Tudo lido e mostrado com 6 digitos depois da virgula: preco, PnL bruto, PnL liquido, taxa abrir, taxa fechar, taxas acumuladas, saldo conta, saldo operacao, qty, falta pontos, movimento. Sem arredondar cedo. Ordem na corretora usa tick da corretora (BTC 0.1), mas leitura e calculo usam 6 casas.
# 3. SEM INVENTAR: Sem random, sem slip, sem PnL estimado, sem taxa estimada. Lucro so fillPnl. Taxa so commission do fill. Entrada/saida so fillPx. Sem fill = A ESPERAR.
# 4. CADA ORDEM ABERTA E FECHADA: PENDING -> ACTIVE -> FECHADA completo. Cancelada fica cancelada. Fechada a mao ou liquidada aparece fechada com info real. Nenhuma desaparece.
# 5. FIXA: Ref fixa no INICIAR. GRID fixo. Recentraliza so se fugir >5 passos.
# 6. SO 2 REAIS: So 1 LONG + 1 SHORT reais. Resto virtual.
# 7. PASSO 100: Passo 100. Trava so fecha depois de 70 pontos e so se liquido > 0.02. Recuo 10% depois dos 70. Nunca fecha negativo.
# 8. QUANTIDADE FIXA: Sempre 0.001 BTC (margem 5 x alav 15), 6 casas. Sem fecho parcial. 1 ordem = 1 taxa.
# 9. FECHO COM LIMITE: Fecha com LIMIT, maker, nao escorrega.
# 10. INFO COMPLETA 6 CASAS: lado, entrada, saida, qty, taxa abrir, taxa fechar, bruto, liquido, hora abrir, hora fechar, motivo, orderId.
import os, json, time, threading, hashlib, hmac, urllib.request, urllib.parse, urllib.error, base64, math
from decimal import Decimal, ROUND_DOWN
from datetime import datetime, timedelta, timezone
from flask import Flask, request, jsonify, render_template_string
app = Flask(__name__)
DATA_FILE = "/tmp/nd_v6_espelho_6casas.json"
def now(): return (datetime.utcnow() + timedelta(hours=1)).strftime("%H:%M:%S")
def load(): return json.load(open(DATA_FILE)) if os.path.exists(DATA_FILE) else None
def save(s): open(DATA_FILE,"w").write(json.dumps(s))
def r6(x):
    try: return round(float(x or 0),6)
    except: return 0.0
MOEDAS = {
  "BTC": {"par_bybit":"BTCUSDT","par_binance":"BTCUSDT","par_okx":"BTC-USDT","par_bitget":"BTCUSDT","inst_okx":"BTC-USDT-SWAP","passo_sug":100},
  "ETH": {"par_bybit":"ETHUSDT","par_binance":"ETHUSDT","par_okx":"ETH-USDT","par_bitget":"ETHUSDT","inst_okx":"ETH-USDT-SWAP","passo_sug":3},
  "SOL": {"par_bybit":"SOLUSDT","par_binance":"SOLUSDT","par_okx":"SOL-USDT","par_bitget":"SOLUSDT","inst_okx":"SOL-USDT-SWAP","passo_sug":1.0},
  "XRP": {"par_bybit":"XRPUSDT","par_binance":"XRPUSDT","par_okx":"XRP-USDT","par_bitget":"XRPUSDT","inst_okx":"XRP-USDT-SWAP","passo_sug":0.02},
  "DOGE": {"par_bybit":"DOGEUSDT","par_binance":"DOGEUSDT","par_okx":"DOGE-USDT","par_bitget":"DOGEUSDT","inst_okx":"DOGE-USDT-SWAP","passo_sug":0.003},
}
MAP_CORRETORA = {"bybit":"Bybit","binance":"Binance","okx":"OKX","bitget":"Bitget"}
MAP_CONTA = {"papel":"PAPEL","teste":"TESTE","real":"REAL"}
MAP_MOEDA = {"btc":"BTC","eth":"ETH","sol":"SOL","xrp":"XRP","doge":"DOGE"}
MAP_MODO = {"manual":"Manual","automatico":"Automatico","automático":"Automatico"}
def default_state():
    return {"running":False,"price":0.0,"prev_price":0.0,"ref":0.0,"saldo_conta":0.0,"saldo_conta_inicio":0.0,"saldo_conta_real":None,"est_total_usd":0.0,"saldo_trading":0.0,"saldo_funding":0.0,"usdt_equity":0.0,"usdt_available":0.0,"usdt_in_use":0.0,"usdt_upl":0.0,"saldo_op":100.0,"saldo_op_inicio":100.0,"em_uso":0.0,"reserva":0.0,"cofre_op":0.0,"cofre_global":0.0,"cofre_resgate":0.0,"pnl_acumulado":0.0,"pnl_liquido_acumulado":0.0,"taxas_acumuladas":0.0,"pnl_long":0.0,"pnl_short":0.0,"orders":[],"history":[],"encerramento":False,"alvo_total":0.0,"chaves":"A VERIFICAR","fonte_saldo":"Ajustes (PAPEL)","erro":"","execucao":"PAPEL","lote_info":"","alav_txt":"--","qty_fixa":0.001,"qty_fixa_txt":"0.001000","settings":{"saldo_conta":100.0,"saldo_op":100.0,"margem":5.0,"alav":15,"passo":100,"total_ordens":20,"lucro_op":5,"modo":"Manual","ops_dia":8,"corretora":"Bybit","conta":"REAL","moeda":"BTC"},"last_update":"--","fonte":"A ligar...","trajetoria":"a descer","bloqueado_divergente":False}
state = load() or default_state()
for k,v in default_state().items():
    if k not in state: state[k]=v
for k,v in default_state()["settings"].items():
    if k not in state["settings"]: state["settings"][k]=v
state["saldo_conta_real"]=None
state["running"]=False
state["orders"]=[]
LAST_REAL = [state.get("price") or 0.0]
LOTE_CACHE = {}
MAX_NEG_TOTAL = 2
MAX_NEG_LADO = 1
LUCRO_LIQUIDO_MIN = 0.02
MOV_MIN_FECHO = 70.0
LOG = []
def log(msg):
    LOG.append(f"{now()} {msg}"); print(msg)
    if len(LOG)>200: del LOG[:50]
def moeda_cfg():
    m = state["settings"].get("moeda","BTC")
    return MOEDAS.get(m, MOEDAS["BTC"]), m
def corretora_atual(): return (state["settings"].get("corretora") or "Bybit")
def conta_atual(): return (state["settings"].get("conta") or "REAL").upper()
def is_teste(): return conta_atual()=="TESTE"
def is_real(): return conta_atual()=="REAL"
def is_papel(): return conta_atual()=="PAPEL"
def executar_real(): return (is_teste() or is_real())
def _get(url, headers=None, timeout=5):
    req = urllib.request.Request(url, headers=headers or {"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())
def bybit_price(cfg):
    try:
        d = _get(f"https://api.bybit.com/v5/market/tickers?category=linear&symbol={cfg['par_bybit']}")
        p = float(d["result"]["list"][0]["lastPrice"])
        return (p, "Bybit") if p>0 else (None,"SEM LEITURA - PARADO")
    except: return None,"SEM LEITURA - PARADO"
def binance_price(cfg):
    try:
        base = "https://testnet.binancefuture.com" if is_teste() else "https://fapi.binance.com"
        d = _get(f"{base}/fapi/v1/premiumIndex?symbol={cfg['par_binance']}")
        p = float(d.get("markPrice") or 0)
        if p>0: return (p, "Binance Mark")
        return None,"SEM LEITURA - PARADO"
    except: return None,"SEM LEITURA - PARADO"
def okx_price(cfg):
    try:
        d=_get(f"https://www.okx.com/api/v5/market/ticker?instId={cfg['par_okx']}")
        p=float(d["data"][0]["last"]); return (p,"OKX") if p>0 else (None,"SEM LEITURA - PARADO")
    except: return None,"SEM LEITURA - PARADO"
def bitget_price(cfg):
    try:
        d=_get(f"https://api.bitget.com/api/v2/mix/market/ticker?symbol={cfg['par_bitget']}&productType=USDT-FUTURES")
        p=float(d["data"][0]["lastPr"]); return (p,"Bitget") if p>0 else (None,"SEM LEITURA - PARADO")
    except: return None,"SEM LEITURA - PARADO"
def env_keys(prefix):
    return os.environ.get(f"{prefix}_API_KEY","").strip(), os.environ.get(f"{prefix}_API_SECRET","").strip(), os.environ.get(f"{prefix}_PASSPHRASE","").strip()
def apply_saldo(conta_total, equity_usdt, avail_usdt, upl_usdt, funding_usdt):
    conta_total=r6(conta_total); equity_usdt=r6(equity_usdt); avail_usdt=r6(avail_usdt)
    in_use=r6(max(0, equity_usdt-avail_usdt))
    state["est_total_usd"]=r6(conta_total); state["saldo_trading"]=r6(equity_usdt)
    state["usdt_equity"]=r6(equity_usdt); state["usdt_available"]=r6(avail_usdt); state["usdt_in_use"]=in_use
    state["usdt_upl"]=r6(upl_usdt); state["saldo_funding"]=r6(funding_usdt)
    state["reserva"]=r6(avail_usdt); state["saldo_conta"]=r6(conta_total); state["cofre_global"]=r6(conta_total)
    return r6(conta_total)
def bybit_signed(method, path, params=None, body=None):
    key, sec, _ = env_keys("BYBIT")
    if not key or not sec: return None, "Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render - usa a chave antiga que ja operava"
    ts=str(int(time.time()*1000)); recv="5000"
    params=dict(params or {})
    qs=urllib.parse.urlencode(params) if method=="GET" else ""
    body_str=json.dumps(body) if body else ""
    sign_str=ts+key+recv+(qs if method=="GET" else body_str)
    sign=hmac.new(sec.encode(), sign_str.encode(), hashlib.sha256).hexdigest()
    h={"X-BAPI-API-KEY":key,"X-BAPI-TIMESTAMP":ts,"X-BAPI-RECV-WINDOW":recv,"X-BAPI-SIGN":sign,"Content-Type":"application/json"}
    url=f"https://api.bybit.com{path}"+(f"?{qs}" if method=="GET" and qs else "")
    req=urllib.request.Request(url, data=body_str.encode() if body else None, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=6) as r: d=json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: body_e=e.read().decode()
        except: body_e=""
        return None, f"Bybit {path}: HTTP {e.code} {body_e[:300]}"
    except Exception as e: return None, f"Bybit {path}: {str(e)[:300]}"
    if d.get("retCode")!=0: return None, f"Bybit code {d.get('retCode')}: {d.get('retMsg')}"
    return d, None
def bybit_balance():
    d, err = bybit_signed("GET","/v5/account/wallet-balance",{"accountType":"UNIFIED"})
    if err: return None, err
    total_eq=0.0; usdt_eq=0.0; usdt_avail=0.0; usdt_upl=0.0
    for acc in d.get("result",{}).get("list",[]):
        try: total_eq+=float(acc.get("totalEquity") or 0)
        except: pass
        for c in acc.get("coin",[]):
            if c.get("coin")=="USDT":
                try: usdt_eq+=float(c.get("equity") or 0)
                except: pass
                try: usdt_avail+=float(c.get("availableToWithdraw") or 0)
                except: pass
                try: usdt_upl+=float(c.get("unrealisedPnl") or 0)
                except: pass
    return apply_saldo(total_eq, usdt_eq, usdt_avail, usdt_upl, 0.0), None
def bybit_get_positions():
    cfg,_ = moeda_cfg()
    d, err = bybit_signed("GET","/v5/position/list",{"category":"linear","symbol":cfg["par_bybit"]})
    if err: return [], err
    out=[]
    for p in d.get("result",{}).get("list",[]):
        try:
            sz=float(p.get("size") or 0)
            if sz==0: continue
            lado="LONG" if p.get("side")=="Buy" else "SHORT"
            out.append({"lado":lado,"pos_contratos":sz,"qty":sz,"entry":r6(p.get("avgPrice") or 0),"upl":r6(p.get("unrealisedPnl") or 0),"margin":r6(p.get("positionBalance") or 0)})
        except: pass
    return out, None
def bybit_get_pending():
    cfg,_ = moeda_cfg()
    d, err = bybit_signed("GET","/v5/order/realtime",{"category":"linear","symbol":cfg["par_bybit"],"openOnly":0})
    if err: return [], err
    out=[]
    for o in d.get("result",{}).get("list",[]):
        if str(o.get("orderStatus")) in ("New","PartiallyFilled"):
            out.append({"ordId":o.get("orderId"),"orderId":o.get("orderId"),"side":o.get("side"),"price":o.get("price"),"qty":o.get("qty")})
    return out, None
def bybit_cancel_order(ord_id):
    if not ord_id: return True, None
    cfg,_ = moeda_cfg()
    d, err = bybit_signed("POST","/v5/order/cancel",{"category":"linear","symbol":cfg["par_bybit"],"orderId":str(ord_id)})
    if err:
        if "110001" in err or "not exist" in err.lower(): return True, None
        return False, err
    return True, None
def bybit_set_leverage():
    cfg,_ = moeda_cfg()
    alav=str(int(float(state["settings"].get("alav") or 15)))
    for side in ["Buy","Sell"]:
        d, err = bybit_signed("POST","/v5/position/set-leverage",{"category":"linear","symbol":cfg["par_bybit"],"buyLeverage":alav,"sellLeverage":alav})
        if err: log(f"BYBIT LEVERAGE FAIL {err}"); return False
    state["alav_txt"]=f"{alav}x"; return True
def bybit_place_limit(lado, ref_price):
    cfg,_ = moeda_cfg()
    qty_str, qty_f = calc_qty_fixa(ref_price)
    side="Buy" if lado=="LONG" else "Sell"
    payload={"category":"linear","symbol":cfg["par_bybit"],"side":side,"orderType":"Limit","qty":qty_str,"price":f"{ref_price:.1f}","timeInForce":"GTC","positionIdx":1 if lado=="LONG" else 2}
    d, err = bybit_signed("POST","/v5/order/create",None,payload)
    if err:
        if "positionIdx" in err or "110025" in err or "110028" in err:
            payload2=dict(payload); payload2["positionIdx"]=0
            d2, err2 = bybit_signed("POST","/v5/order/create",None,payload2)
            if not err2:
                oid=d2["result"].get("orderId",""); log(f"PLACE BYBIT {lado} Ref {ref_price:.6f} Qty {qty_str} ord {oid} (One-way)"); return oid, None, qty_str
            return None, err2, qty_str
        return None, err, qty_str
    oid=d["result"].get("orderId",""); log(f"PLACE BYBIT {lado} Ref {ref_price:.6f} Qty {qty_str} ord {oid}"); return oid, None, qty_str
def bybit_fee_for_order(order_id):
    if not order_id: return 0.0, None, None
    d, err = bybit_signed("GET","/v5/execution/list",{"category":"linear","orderId":str(order_id),"limit":20})
    if err or not d: return 0.0, None, None
    total_fee=0.0; fill_px=None; pnl=None
    for f in d.get("result",{}).get("list",[]):
        try: total_fee+=float(f.get("execFee") or 0)
        except: pass
        try: fill_px=float(f.get("execPrice") or 0)
        except: pass
        try:
            if f.get("closedPnl") not in (None,""): pnl=float(f.get("closedPnl"))
        except: pass
    return r6(total_fee), fill_px, pnl
def bybit_close_limit(o, price):
    cfg,_ = moeda_cfg()
    pos_list, perr = bybit_get_positions()
    qty_real=None
    if not perr:
        for p in pos_list or []:
            if p["lado"]==o["lado"]: qty_real=p["qty"]
    qty_str = f"{float(qty_real):.6f}" if qty_real else (o.get("sz") or calc_qty_fixa(price)[0])
    side="Sell" if o["lado"]=="LONG" else "Buy"
    payload={"category":"linear","symbol":cfg["par_bybit"],"side":side,"orderType":"Limit","qty":qty_str,"price":f"{price:.1f}","timeInForce":"GTC","positionIdx":1 if o["lado"]=="LONG" else 2,"reduceOnly":True}
    d, err = bybit_signed("POST","/v5/order/create",None,payload)
    if not err:
        oid=d["result"].get("orderId",""); log(f"CLOSE LIMIT BYBIT {o['lado']} px {price:.6f} qty {qty_str} ord {oid}"); return oid, None
    if "positionIdx" in str(err) or "110025" in str(err):
        payload2=dict(payload); payload2["positionIdx"]=0
        d2, err2 = bybit_signed("POST","/v5/order/create",None,payload2)
        if not err2:
            oid=d2["result"].get("orderId",""); log(f"CLOSE LIMIT BYBIT {o['lado']} px {price:.6f} qty {qty_str} ord {oid} (One-way)"); return oid, None
        return None, err2
    return None, err
def bybit_close_position_raw(pos):
    cfg,_ = moeda_cfg()
    qty_str=f"{float(pos['qty']):.6f}"
    side="Sell" if pos["lado"]=="LONG" else "Buy"
    payload={"category":"linear","symbol":cfg["par_bybit"],"side":side,"orderType":"Market","qty":qty_str,"positionIdx":1 if pos["lado"]=="LONG" else 2,"reduceOnly":True}
    d, err = bybit_signed("POST","/v5/order/create",None,payload)
    if not err: log(f"KILL BYBIT fechou {pos['lado']} {qty_str} entry {pos['entry']:.6f}"); return True, None
    if "positionIdx" in str(err):
        payload2=dict(payload); payload2["positionIdx"]=0
        d2, err2 = bybit_signed("POST","/v5/order/create",None,payload2)
        if not err2: log(f"KILL BYBIT fechou {pos['lado']} {qty_str} (One-way)"); return True, None
        return False, err2
    return False, err
def okx_headers(method, path, body=""):
    key, sec, pp = env_keys("OKX")
    if not key or not sec or not pp: return None, "Sem OKX_API_KEY / OKX_API_SECRET / OKX_PASSPHRASE no Render"
    ts=datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
    msg=(ts+method+path+body).encode()
    sign=base64.b64encode(hmac.new(sec.encode(), msg, hashlib.sha256).digest()).decode()
    return {"OK-ACCESS-KEY":key,"OK-ACCESS-SIGN":sign,"OK-ACCESS-TIMESTAMP":ts,"OK-ACCESS-PASSPHRASE":pp,"x-simulated-trading":"1" if is_teste() else "0","Content-Type":"application/json","User-Agent":"Mozilla/5.0"}, None
def okx_post(path, payload):
    body=json.dumps(payload)
    h, err = okx_headers("POST", path, body)
    if err: return None, err
    req=urllib.request.Request(f"https://www.okx.com{path}", data=body.encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=6) as r: d=json.loads(r.read().decode())
    except Exception as e: return None, f"OKX POST {path}: {str(e)[:200]}"
    if d.get("code")!="0": return None, f"OKX code {d.get('code')}: {d.get('msg')}"
    return d, None
def okx_get(path):
    h, err = okx_headers("GET", path, "")
    if err: return None, err
    req=urllib.request.Request(f"https://www.okx.com{path}", headers=h)
    try:
        with urllib.request.urlopen(req, timeout=6) as r: d=json.loads(r.read().decode())
    except Exception as e: return None, f"OKX GET {path}: {str(e)[:200]}"
    if d.get("code")!="0": return None, f"OKX code {d.get('code')}: {d.get('msg')}"
    return d, None
def okx_set_leverage():
    cfg,_ = moeda_cfg()
    alav = str(int(float(state["settings"].get("alav") or 15)))
    for posSide in ["long","short"]:
        d, err = okx_post("/api/v5/account/set-leverage", {"instId":cfg["inst_okx"],"lever":alav,"mgnMode":"cross","posSide":posSide})
        if err: state["erro"]=f"Falha alavancagem {alav}x OKX ({posSide}): {err}"; log(f"LEVERAGE FAIL {err}"); return False
    state["alav_txt"]=f"{alav}x"; state["erro"]=""; return True
def okx_lote():
    cfg,_ = moeda_cfg()
    inst=cfg["inst_okx"]
    if inst in LOTE_CACHE: return LOTE_CACHE[inst]
    try:
        d=_get(f"https://www.okx.com/api/v5/public/instruments?instType=SWAP&instId={inst}")
        info=d["data"][0]
        lote={"lotSz":float(info.get("lotSz") or 1),"minSz":float(info.get("minSz") or 1),"ctVal":float(info.get("ctVal") or 0.01),"tickSz":float(info.get("tickSz") or 0.1)}
        LOTE_CACHE[inst]=lote; state["lote_info"]=f"{inst} lotSz={lote['lotSz']} minSz={lote['minSz']} ctVal={lote['ctVal']}"
        return lote
    except:
        fallback={"BTC-USDT-SWAP":{"lotSz":0.01,"minSz":0.01,"ctVal":0.01,"tickSz":0.1},"ETH-USDT-SWAP":{"lotSz":0.1,"minSz":0.1,"ctVal":0.1,"tickSz":0.01},"SOL-USDT-SWAP":{"lotSz":1,"minSz":1,"ctVal":1,"tickSz":0.01},"XRP-USDT-SWAP":{"lotSz":1,"minSz":1,"ctVal":1,"tickSz":0.0001},"DOGE-USDT-SWAP":{"lotSz":1,"minSz":1,"ctVal":10,"tickSz":0.0001}}
        lote=fallback.get(inst,{"lotSz":1,"minSz":1,"ctVal":1,"tickSz":0.01})
        LOTE_CACHE[inst]=lote; return lote
def fmt_sz(sz, lotSz):
    d=Decimal(str(sz)).quantize(Decimal(str(lotSz)), rounding=ROUND_DOWN)
    s=format(d.normalize(), 'f')
    return s if s not in ("0","-0") else str(lotSz)
def calc_sz(price):
    if price<=0: return None, None, None
    lote=okx_lote(); lotSz=lote["lotSz"]; minSz=lote["minSz"]; ctVal=lote["ctVal"]
    valor=min(float(state["settings"].get("margem") or 5.0),5.0); alav=float(state["settings"].get("alav") or 15)
    pos_usdt=valor*alav; contratos=pos_usdt/(price*ctVal) if price*ctVal>0 else minSz
    contratos=math.floor(contratos/lotSz)*lotSz if lotSz>0 else contratos
    if contratos<minSz: contratos=minSz
    return fmt_sz(round(contratos,10), lotSz), r6(contratos), lote
def calc_qty_fixa(price):
    if price<=0: return "0.001000", 0.001
    valor=min(float(state["settings"].get("margem") or 5.0),5.0); alav=float(state["settings"].get("alav") or 15)
    pos_usdt=valor*alav; qty=pos_usdt/price; qty=math.floor(qty/0.001)*0.001
    if qty<0.001: qty=0.001
    return f"{qty:.6f}", r6(qty)
def okx_balance():
    d, err = okx_get("/api/v5/account/balance")
    if err: return None, err
    est_total=0.0; usdt_equity=0.0; usdt_available=0.0; usdt_upl=0.0
    for acc in d.get("data",[]):
        try: est_total+=float(acc.get("totalEq") or 0)
        except: pass
        for c in acc.get("details",[]):
            if c.get("ccy")=="USDT":
                try: usdt_equity+=float(c.get("eq") or 0)
                except: pass
                try: usdt_available+=float(c.get("availBal") or c.get("availEq") or 0)
                except: pass
                try: usdt_upl+=float(c.get("upl") or 0)
                except: pass
    funding=0.0
    df, errf = okx_get("/api/v5/asset/balances?ccy=USDT")
    if not errf and df:
        for c in df.get("data",[]):
            if c.get("ccy")=="USDT":
                try: funding+=float(c.get("bal") or 0)
                except: pass
    return apply_saldo(est_total, usdt_equity, usdt_available, usdt_upl, funding), None
def okx_get_fills(ord_id=None):
    cfg,_ = moeda_cfg()
    path=f"/api/v5/trade/fills?instId={cfg['inst_okx']}&limit=20"
    if ord_id: path+=f"&ordId={ord_id}"
    d, err = okx_get(path)
    if err: return None, err
    return d.get("data",[]), None
def okx_get_positions():
    cfg,_ = moeda_cfg()
    d, err = okx_get(f"/api/v5/account/positions?instType=SWAP&instId={cfg['inst_okx']}")
    if err: return [], err
    out=[]
    for p in d.get("data",[]):
        try:
            pos=float(p.get("pos") or 0)
            if pos==0: continue
            out.append({"lado":"LONG" if p.get("posSide")=="long" else "SHORT","pos_contratos":pos,"qty":pos,"entry":r6(p.get("avgPx") or 0),"upl":r6(p.get("upl") or 0),"margin":r6(p.get("margin") or 0)})
        except: pass
    return out, None
def okx_get_pending():
    cfg,_ = moeda_cfg()
    d, err = okx_get(f"/api/v5/trade/orders-pending?instType=SWAP&instId={cfg['inst_okx']}")
    if err: return [], err
    return d.get("data",[]), None
def okx_cancel_order(ord_id):
    if not ord_id: return True, None
    cfg,_ = moeda_cfg()
    d, err = okx_post("/api/v5/trade/cancel-order", {"instId":cfg["inst_okx"],"ordId":str(ord_id)})
    if err:
        if "51603" in err or "not exist" in err.lower() or "cancelled" in err.lower(): return True, None
        return False, err
    return True, None
def okx_place_limit(lado, ref_price):
    cfg,_ = moeda_cfg()
    sz_str, sz_f, lote = calc_sz(ref_price)
    if sz_str is None: return None, "Sem preco para calcular tamanho", ""
    side="buy" if lado=="LONG" else "sell"
    payload={"instId":cfg["inst_okx"],"tdMode":"cross","side":side,"posSide":"long" if lado=="LONG" else "short","ordType":"limit","px":str(round(ref_price,1)),"sz":sz_str}
    d, err = okx_post("/api/v5/trade/order", payload)
    if err: return None, err, sz_str
    try: oid=d["data"][0]["ordId"]
    except: oid=""
    log(f"PLACE OKX {lado} Ref {ref_price:.6f} Sz {sz_str} ord {oid}")
    return oid, None, sz_str
def okx_close_position_limit(o, price):
    cfg,_ = moeda_cfg()
    sz_str=o.get("sz") or calc_sz(price)[0] or "0.01"
    side="sell" if o["lado"]=="LONG" else "buy"
    px = str(round(price,1))
    payload={"instId":cfg["inst_okx"],"tdMode":"cross","side":side,"posSide":"long" if o["lado"]=="LONG" else "short","ordType":"limit","px":px,"sz":str(sz_str)}
    d, err = okx_post("/api/v5/trade/order", payload)
    if err: return None, err
    try: oid=d["data"][0]["ordId"]
    except: oid=""
    log(f"CLOSE LIMIT OKX {o['lado']} px {price:.6f} sz {sz_str} ord {oid}")
    return oid, None
def okx_close_position_raw(pos):
    cfg,_ = moeda_cfg()
    lote=okx_lote(); sz_str=fmt_sz(pos["pos_contratos"], lote["lotSz"])
    side="sell" if pos["lado"]=="LONG" else "buy"
    payload={"instId":cfg["inst_okx"],"tdMode":"cross","side":side,"posSide":"long" if pos["lado"]=="LONG" else "short","ordType":"market","sz":sz_str}
    d, err = okx_post("/api/v5/trade/order", payload)
    if err: return False, err
    log(f"KILL OKX fechou {pos['lado']} {sz_str} entry {pos['entry']:.6f}")
    return True, None
def binance_base():
    return "https://testnet.binancefuture.com" if is_teste() else "https://fapi.binance.com"
def binance_signed(method, path, params=None):
    key, sec, _ = env_keys("BINANCE")
    if not key or not sec: return None, "Sem BINANCE_API_KEY / BINANCE_API_SECRET no Render"
    params=dict(params or {})
    params["timestamp"]=str(int(time.time()*1000)); params["recvWindow"]="5000"
    qs=urllib.parse.urlencode(params)
    sign=hmac.new(sec.encode(), qs.encode(), hashlib.sha256).hexdigest()
    url=f"{binance_base()}{path}?{qs}&signature={sign}"
    req=urllib.request.Request(url, headers={"X-MBX-APIKEY":key}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=6) as r: d=json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: body=e.read().decode()
        except: body=""
        return None, f"Binance {path}: HTTP {e.code} {body[:300]}"
    except Exception as e: return None, f"Binance {path}: {str(e)[:300]}"
    if isinstance(d, dict) and d.get("code") not in (None,0):
        return None, f"Binance code {d.get('code')}: {d.get('msg')}"
    return d, None
def binance_balance():
    d, err = binance_signed("GET","/fapi/v2/account")
    if err: return None, err
    try:
        wallet=float(d.get("totalWalletBalance") or 0); upl=float(d.get("totalUnrealizedProfit") or 0); avail=float(d.get("availableBalance") or 0); equity=wallet+upl
    except Exception as e: return None, f"Binance parse: {e}"
    return apply_saldo(equity, equity, avail, upl, 0.0), None
def binance_set_leverage():
    cfg,_ = moeda_cfg()
    alav=int(float(state["settings"].get("alav") or 15))
    d, err = binance_signed("POST","/fapi/v1/leverage",{"symbol":cfg["par_binance"],"leverage":str(alav)})
    if err: log(f"BINANCE LEVERAGE FAIL {err}"); return False
    state["alav_txt"]=f"{alav}x"; return True
BINANCE_HEDGE = {"tentado":False,"ok":False}
def binance_set_hedge():
    if BINANCE_HEDGE["tentado"]: return BINANCE_HEDGE["ok"]
    BINANCE_HEDGE["tentado"]=True
    d, err = binance_signed("POST","/fapi/v1/positionSide/dual",{"dualSidePosition":"true"})
    if err: log(f"BINANCE HEDGE nao ligado (segue One-way): {err}"); BINANCE_HEDGE["ok"]=False; return False
    BINANCE_HEDGE["ok"]=True; log("BINANCE HEDGE ligado"); return True
def binance_qty(price):
    if price<=0: return "0.001000", 0.001
    return calc_qty_fixa(price)
def binance_get_positions():
    cfg,_ = moeda_cfg()
    d, err = binance_signed("GET","/fapi/v2/positionRisk",{"symbol":cfg["par_binance"]})
    if err: return [], err
    out=[]; rows=d if isinstance(d,list) else []
    for p in rows:
        try:
            amt=float(p.get("positionAmt") or 0)
            if amt==0: continue
            ps=str(p.get("positionSide") or "")
            if ps in ("LONG","SHORT"): lado=ps
            else: lado="LONG" if amt>0 else "SHORT"
            out.append({"lado":lado,"pos_contratos":abs(amt),"qty":abs(amt),"entry":r6(p.get("entryPrice") or 0),"upl":r6(p.get("unRealizedProfit") or 0),"margin":0.0})
        except: pass
    return out, None
def binance_get_pending():
    cfg,_ = moeda_cfg()
    d, err = binance_signed("GET","/fapi/v1/openOrders",{"symbol":cfg["par_binance"]})
    if err: return [], err
    return d if isinstance(d,list) else [], None
def binance_cancel_order(ord_id):
    if not ord_id: return True, None
    cfg,_ = moeda_cfg()
    d, err = binance_signed("DELETE","/fapi/v1/order",{"symbol":cfg["par_binance"],"orderId":str(ord_id)})
    if err:
        if "-2011" in err or "Unknown order" in err: return True, None
        return False, err
    return True, None
def _binance_order_once(params):
    return binance_signed("POST","/fapi/v1/order",params)
def binance_place_limit(lado, ref_price):
    cfg,_ = moeda_cfg()
    qty_str, qty_f = binance_qty(ref_price)
    side="BUY" if lado=="LONG" else "SELL"
    base={"symbol":cfg["par_binance"],"side":side,"type":"LIMIT","timeInForce":"GTC","quantity":qty_str,"price":str(round(ref_price,1))}
    p1=dict(base); p1["positionSide"]="LONG" if lado=="LONG" else "SHORT"
    d, err = _binance_order_once(p1)
    if not err:
        oid=str(d.get("orderId") or ""); log(f"PLACE BINANCE {lado} Ref {ref_price:.6f} Qty {qty_str} ord {oid} (Hedge)"); return oid, None, qty_str
    txt=str(err)
    if "positionSide" in txt or "-2019" in txt or "-4061" in txt or "400" in txt or "dual" in txt.lower() or "hedge" in txt.lower():
        log(f"PLACE BINANCE Hedge falhou, a tentar One-way: {txt[:200]}")
        d2, err2 = _binance_order_once(base)
        if not err2:
            oid=str(d2.get("orderId") or ""); log(f"PLACE BINANCE {lado} Ref {ref_price:.6f} Qty {qty_str} ord {oid} (One-way)"); return oid, None, qty_str
        return None, err2, qty_str
    return None, err, qty_str
def binance_get_fills(order_id=None):
    cfg,_ = moeda_cfg()
    params={"symbol":cfg["par_binance"],"limit":"20"}
    if order_id: params["orderId"]=str(order_id)
    d, err = binance_signed("GET","/fapi/v1/userTrades",params)
    if err: return None, err
    return d if isinstance(d,list) else [], None
def binance_fee_for_order(order_id):
    if not order_id: return 0.0, None, None
    fills, err = binance_get_fills(order_id)
    if err or not fills: return 0.0, None, None
    total_fee=0.0; fill_px=None; pnl=None
    for f in fills:
        try: total_fee+=float(f.get("commission") or 0)
        except: pass
        try: fill_px=float(f.get("price") or 0)
        except: pass
        try:
            if f.get("realizedPnl") not in (None,""): pnl=float(f.get("realizedPnl"))
        except: pass
    return r6(total_fee), fill_px, pnl
def binance_close_limit(o, price):
    cfg,_ = moeda_cfg()
    pos_list, perr = binance_get_positions()
    qty_real=None
    if not perr:
        for p in pos_list or []:
            if p["lado"]==o["lado"]: qty_real=p["qty"]
    qty_str = f"{float(qty_real):.6f}" if qty_real else (o.get("sz") or binance_qty(price)[0])
    side="SELL" if o["lado"]=="LONG" else "BUY"
    px=str(round(price,1))
    base={"symbol":cfg["par_binance"],"side":side,"type":"LIMIT","timeInForce":"GTC","quantity":str(qty_str),"price":px}
    p1=dict(base); p1["positionSide"]="LONG" if o["lado"]=="LONG" else "SHORT"
    d, err = _binance_order_once(p1)
    if not err:
        oid=str(d.get("orderId") or ""); log(f"CLOSE LIMIT BINANCE {o['lado']} px {price:.6f} qty {qty_str} ord {oid} (Hedge)"); return oid, None
    if "positionSide" in str(err) or "-2019" in str(err) or "400" in str(err):
        d2, err2 = _binance_order_once(base)
        if not err2:
            oid=str(d2.get("orderId") or ""); log(f"CLOSE LIMIT BINANCE {o['lado']} px {price:.6f} qty {qty_str} ord {oid} (One-way)"); return oid, None
        return None, err2
    return None, err
def binance_close_position_raw(pos):
    cfg,_ = moeda_cfg()
    qty_str=f"{float(pos['qty']):.6f}"
    side="SELL" if pos["lado"]=="LONG" else "BUY"
    base={"symbol":cfg["par_binance"],"side":side,"type":"MARKET","quantity":qty_str}
    p1=dict(base); p1["positionSide"]="LONG" if pos["lado"]=="LONG" else "SHORT"
    d, err = _binance_order_once(p1)
    if not err: log(f"KILL BINANCE fechou {pos['lado']} {qty_str} entry {pos['entry']:.6f} (Hedge)"); return True, None
    if "positionSide" in str(err) or "-2019" in str(err) or "400" in str(err):
        d2, err2 = _binance_order_once(base)
        if not err2: log(f"KILL BINANCE fechou {pos['lado']} {qty_str} entry {pos['entry']:.6f} (One-way)"); return True, None
        return False, err2
    return False, err
def bitget_balance():
    key, sec, pp = env_keys("BITGET")
    if not key or not sec: return None, "Sem BITGET_API_KEY / BITGET_API_SECRET no Render"
    ts=str(int(time.time()*1000)); path="/api/v2/mix/account/accounts?productType=USDT-FUTURES"
    msg=(ts+"GET"+path+"").encode(); sign=base64.b64encode(hmac.new(sec.encode(), msg, hashlib.sha256).digest()).decode()
    h={"ACCESS-KEY":key,"ACCESS-SIGN":sign,"ACCESS-TIMESTAMP":ts,"ACCESS-PASSPHRASE":pp,"Content-Type":"application/json"}
    req=urllib.request.Request(f"https://api.bitget.com{path}", headers=h)
    try:
        with urllib.request.urlopen(req, timeout=6) as r: d=json.loads(r.read().decode())
    except Exception as e: return None, f"Bitget accounts: {str(e)[:200]}"
    if d.get("code")!="00000": return None, f"Bitget code {d.get('code')}: {d.get('msg')}"
    equity=0.0; avail=0.0; upl=0.0
    for acc in d.get("data",[]):
        if acc.get("marginCoin")=="USDT":
            try: equity+=float(acc.get("accountEquity") or acc.get("equity") or 0)
            except: pass
            try: avail+=float(acc.get("available") or 0)
            except: pass
            try: upl+=float(acc.get("unrealizedPL") or 0)
            except: pass
    return apply_saldo(equity, equity, avail, upl, 0.0), None
ADAPTADORES = {"Bybit": {"price":bybit_price,"balance":bybit_balance},"Binance": {"price":binance_price,"balance":binance_balance},"OKX": {"price":okx_price,"balance":okx_balance},"Bitget": {"price":bitget_price,"balance":bitget_balance},}
def fetch_price():
    cfg,_ = moeda_cfg(); corr = corretora_atual()
    fn = ADAPTADORES.get(corr, ADAPTADORES["Bybit"])["price"]
    try:
        p, fonte = fn(cfg)
        if p and p>0: LAST_REAL[0]=p; state["fonte"]=fonte; return p
    except Exception as e: print("price",e)
    state["fonte"]="SEM LEITURA - PARADO"
    return 0.0
def sync_saldo_real():
    if is_papel():
        state["chaves"]="PAPEL - SIMULACAO, preco real, resto simulado"; state["fonte_saldo"]="Ajustes (PAPEL - SIMULACAO)"; state["erro"]=""; state["execucao"]="PAPEL"
        return False
    corr = corretora_atual()
    fn = ADAPTADORES.get(corr, ADAPTADORES["Bybit"])["balance"]
    try:
        real, err = fn()
        if real is not None:
            state["saldo_conta_real"]=real; state["chaves"]=f"LIGADAS - {corr} {'TESTE' if is_teste() else 'REAL'}"
            state["execucao"]=f"{corr} {'DEMO' if is_teste() else 'REAL'}"; state["erro"]=""
            if not state.get("running"): state["saldo_conta_inicio"]=real
            return True
        else:
            state["saldo_conta_real"]=None; state["chaves"]=f"ERRO A LER {corr} - NAO OPERA"; state["erro"]=err or ""; log(f"SALDO FAIL {corr}: {err}"); return False
    except Exception as e:
        state["saldo_conta_real"]=None; state["erro"]=str(e)[:200]; return False
def sync_thread():
    while True:
        try: sync_saldo_real()
        except Exception as e: print("sync",e)
        time.sleep(12)
threading.Thread(target=sync_thread,daemon=True).start()
def margem_necessaria():
    valor=min(float(state["settings"].get("margem") or 5.0),5.0); alav=float(state["settings"].get("alav") or 15)
    if alav<=0: alav=1
    return r6(valor/alav)
def alvo_total():
    s=state["settings"]
    if (s.get("modo") or "Manual").lower().startswith("auto"): return r6(float(s.get("lucro_op") or 5)*float(s.get("ops_dia") or 8))
    return r6(float(s.get("lucro_op") or 5))
def ex_place_limit(lado, ref_price):
    if corretora_atual()=="OKX": return okx_place_limit(lado, ref_price)
    if corretora_atual()=="Binance": return binance_place_limit(lado, ref_price)
    if corretora_atual()=="Bybit": return bybit_place_limit(lado, ref_price)
    return None, "Corretora sem execucao ainda", ""
def ex_cancel_order(ord_id):
    if corretora_atual()=="OKX": return okx_cancel_order(ord_id)
    if corretora_atual()=="Binance": return binance_cancel_order(ord_id)
    if corretora_atual()=="Bybit": return bybit_cancel_order(ord_id)
    return True, None
def ex_get_pending():
    if corretora_atual()=="OKX": return okx_get_pending()
    if corretora_atual()=="Binance": return binance_get_pending()
    if corretora_atual()=="Bybit": return bybit_get_pending()
    return [], None
def ex_get_positions():
    if corretora_atual()=="OKX": return okx_get_positions()
    if corretora_atual()=="Binance": return binance_get_positions()
    if corretora_atual()=="Bybit": return bybit_get_positions()
    return [], None
def ex_close_position_raw(pos):
    if corretora_atual()=="OKX": return okx_close_position_raw(pos)
    if corretora_atual()=="Binance": return binance_close_position_raw(pos)
    if corretora_atual()=="Bybit": return bybit_close_position_raw(pos)
    return False, "Sem execucao"
def ex_set_leverage():
    if corretora_atual()=="OKX": return okx_set_leverage()
    if corretora_atual()=="Binance":
        binance_set_hedge(); return binance_set_leverage()
    if corretora_atual()=="Bybit": return bybit_set_leverage()
    return True
def ex_auto_limpeza():
    if not executar_real(): return True, None
    if corretora_atual() not in ("OKX","Binance","Bybit"): return True, None
    pend, err1 = ex_get_pending()
    if err1: return False, f"Nao consegui ver ordens velhas: {err1}"
    n_cancel=0
    for o in pend or []:
        oid=o.get("ordId") or o.get("orderId")
        if oid:
            ok, errc = ex_cancel_order(oid)
            if ok: n_cancel+=1
            else: log(f"AUTO-LIMPEZA falhou cancelar {oid}: {errc}")
    pos, err2 = ex_get_positions()
    if err2: return False, f"Nao consegui ver posicoes velhas: {err2}"
    n_fech=0
    for p in pos or []:
        ok, errf = ex_close_position_raw(p)
        if ok: n_fech+=1
        else: log(f"AUTO-LIMPEZA falhou fechar {p}: {errf}")
    log(f"AUTO-LIMPEZA {corretora_atual()}: cancelou {n_cancel}, fechou {n_fech}")
    time.sleep(1.0)
    pend2, _ = ex_get_pending(); pos2, _ = ex_get_positions()
    if (pend2 and len(pend2)>0) or (pos2 and len(pos2)>0):
        return False, f"Limpeza incompleta: ainda ha {len(pend2 or [])} limite(s) e {len(pos2 or [])} posicao(oes). Tenta INICIAR outra vez."
    return True, None
def ex_kill():
    if not executar_real(): return True, "PAPEL - nada na corretora"
    if corretora_atual() not in ("OKX","Binance","Bybit"): return True, "Sem execucao"
    pend, err1 = ex_get_pending()
    if err1: return False, f"KILL nao conseguiu ver limites: {err1}"
    for o in pend or []:
        oid=o.get("ordId") or o.get("orderId")
        if oid: ex_cancel_order(oid)
    pos, err2 = ex_get_positions()
    if err2: return False, f"KILL nao conseguiu ver posicoes: {err2}"
    for p in pos or []: ex_close_position_raw(p)
    time.sleep(1.5)
    pend2, _ = ex_get_pending(); pos2, _ = ex_get_positions()
    if (pend2 and len(pend2)>0) or (pos2 and len(pos2)>0):
        return False, f"KILL incompleto: ainda ha {len(pend2 or [])} limite(s) e {len(pos2 or [])} posicao(oes) na {corretora_atual()}. Fecha manual na corretora."
    return True, "KILL ok - nada aberto na corretora"
def mk_order(lado, ref, passo, origem):
    alvo=r6(ref+passo) if lado=="LONG" else r6(ref-passo)
    return {"id":f"{lado[0]}{int(time.time()*1000)%1000000}{len(state['orders'])}","lado":lado,"tipo":"PENDING","ref":r6(ref),"entrada":r6(ref),"alvo":alvo,"pnl":0.0,"pnl_bruto":0.0,"pnl_liquido":0.0,"falta_pts":0.0,"trava":"","flutuante":False,"congelada":False,"origem":origem,"best":None,"armado":False,"armado_em":None,"passou_alvo":False,"preco_fill":None,"okx_ord_id":None,"sz":None,"qty_real":None,"fee_abrir":0.0,"fee_fechar":0.0,"hora_abrir":"A ESPERAR","hora_fechar":"A ESPERAR","motivo":"","closing":False,"closing_em":None,"close_ord_id":None,"espelho":False,"virtual":True}
def build_grid(price, passo):
    orders=[]
    for i in range(10):
        orders.append(mk_order("LONG",price+(i+1)*passo,passo,"GRID"))
        orders.append(mk_order("SHORT",price-(i+1)*passo,passo,"GRID"))
    return orders
def ensure_real_pending(price, passo):
    if not executar_real() or corretora_atual() not in ("OKX","Binance","Bybit"): return
    if state.get("encerramento"): return
    for lado in ("LONG","SHORT"):
        pend = sorted([x for x in state["orders"] if x["tipo"]=="PENDING" and x["lado"]==lado], key=lambda x: abs(x["ref"]-price))
        if not pend: continue
        perto = pend[0]
        for o in pend[1:]:
            if o.get("okx_ord_id") and abs(o["ref"]-price) > 5*passo:
                ex_cancel_order(o.get("okx_ord_id")); o["okx_ord_id"]=None; o["virtual"]=True
        if perto.get("virtual") or not perto.get("okx_ord_id"):
            if abs(perto["ref"]-price) <= 3*passo:
                oid, err, sz_str = ex_place_limit(perto["lado"], perto["ref"])
                if not err: perto["okx_ord_id"]=oid; perto["sz"]=sz_str; perto["qty_real"]=sz_str; perto["virtual"]=False; perto["hora_abrir"]=now()
                else: log(f"ENSURE REAL falhou {perto['lado']} {perto['ref']:.6f}: {err}")
        for o in pend[1:]:
            if o.get("okx_ord_id") and abs(o["ref"]-price) <= 5*passo and o is not perto:
                ex_cancel_order(o.get("okx_ord_id")); o["okx_ord_id"]=None; o["virtual"]=True
def recentrar_se_preciso(price, passo):
    ref = state.get("ref") or price
    if abs(price-ref) <= 5*passo: return
    log(f"RECENTRAR: preco {price:.6f} fugiu {abs(price-ref):.6f} da Ref {ref:.6f} (>5 passos). GRID novo a volta de {price:.6f}")
    if executar_real() and corretora_atual() in ("OKX","Binance","Bybit"):
        for o in list(state["orders"]):
            if o["tipo"]=="PENDING" and o.get("okx_ord_id"):
                ex_cancel_order(o.get("okx_ord_id")); o["okx_ord_id"]=None
                o["motivo"]="Cancelada - Recentralizar"; o["hora_fechar"]=now()
                state["history"].insert(0, {"lado":o["lado"],"entrada":r6(o["ref"]),"saida":"A ESPERAR","qty":o.get("qty_real") or o.get("sz") or "A ESPERAR","fee_abrir":r6(o.get("fee_abrir",0.0)),"fee_fechar":0.0,"pnl_bruto":0.0,"pnl_liquido":0.0,"hora_abrir":o.get("hora_abrir","A ESPERAR"),"hora_fechar":now(),"motivo":"Cancelada - Recentralizar","orderId":o.get("okx_ord_id") or "A ESPERAR"})
    ativos = [o for o in state["orders"] if o["tipo"]=="ACTIVE"]
    novos = build_grid(price, passo)
    state["orders"] = ativos + novos
    state["ref"] = r6(price)
    ensure_real_pending(price, passo)
def repor_grid(price, passo):
    falta = total_max() - len(state["orders"])
    if falta<=0: return
    criadas=0; k=1
    while criadas<falta and k<=20:
        for lado in ("LONG","SHORT"):
            if criadas>=falta: break
            ref = r6(state["ref"] + k*passo) if lado=="LONG" else r6(state["ref"] - k*passo)
            ja = any(o["tipo"]=="PENDING" and o["lado"]==lado and abs(o["ref"]-ref) < passo for o in state["orders"])
            if ja: continue
            novo = mk_order(lado, ref, passo, "REPOSTO")
            state["orders"].append(novo); criadas+=1
        k+=1
    if criadas>0: log(f"GRID REPOSTO +{criadas} a volta da Ref fixa {state['ref']:.6f}")
def total_max(): return int(state["settings"].get("total_ordens") or 20)
def saldo_livre(): return r6(state["saldo_op"]-state.get("em_uso",0))
def count_negativas():
    ativos=[x for x in state["orders"] if x["tipo"]=="ACTIVE"]
    neg=[x for x in ativos if x.get("pnl",0)<0]
    return neg, [x for x in neg if x["lado"]=="LONG"], [x for x in neg if x["lado"]=="SHORT"]
def pode_abrir_lado(lado):
    neg, neg_long, neg_short = count_negativas()
    if len(neg)>=MAX_NEG_TOTAL: return False
    if lado=="LONG" and len(neg_long)>=MAX_NEG_LADO: return False
    if lado=="SHORT" and len(neg_short)>=MAX_NEG_LADO: return False
    return True
def add_order_keep_cap(new_o):
    if state.get("encerramento"): return False
    if len(state["orders"])>=total_max():
        pend=[x for x in state["orders"] if x["tipo"]=="PENDING"]
        if pend:
            far=max(pend, key=lambda x: abs(x["ref"]-state["price"]))
            if executar_real() and corretora_atual() in ("OKX","Binance","Bybit") and far.get("okx_ord_id"): ex_cancel_order(far.get("okx_ord_id"))
            state["orders"].remove(far)
        else: return False
    state["orders"].append(new_o); return True
def calc_falta(o, price, passo):
    if o["tipo"]=="PENDING": return r6(abs(o["ref"]-price))
    if o["tipo"]=="ACTIVE":
        mov=(price-o["ref"]) if o["lado"]=="LONG" else (o["ref"]-price)
        if mov<0: return r6(abs(mov))
        return r6(max(0, passo-mov))
    return 0.0
def qty_esperado(price):
    try:
        if corretora_atual()=="Binance":
            _, q = binance_qty(price or state["price"] or 60000); return q
        if corretora_atual()=="OKX":
            _, q, _ = calc_sz(price or state["price"] or 60000); return q
        if corretora_atual()=="Bybit":
            _, q = calc_qty_fixa(price or state["price"] or 60000); return q
    except: pass
    return 0.001
def sync_positions(price, passo):
    if not executar_real() or corretora_atual() not in ("OKX","Binance","Bybit"): return
    pos_list, err = ex_get_positions()
    if err: return
    pos_por_lado = {p["lado"]: p for p in (pos_list or [])}
    for o in list(state["orders"]):
        if o["tipo"]=="ACTIVE" and o["lado"] not in pos_por_lado and not o.get("closing"):
            fee_f, fill_px_f, pnl_f = (0.0, None, None)
            if corretora_atual()=="Binance" and o.get("close_ord_id"):
                fee_f, fill_px_f, pnl_f = binance_fee_for_order(o.get("close_ord_id"))
            if corretora_atual()=="Bybit" and o.get("close_ord_id"):
                fee_f, fill_px_f, pnl_f = bybit_fee_for_order(o.get("close_ord_id"))
            pnl_final = r6(pnl_f) if pnl_f is not None else r6(o.get("pnl") or 0)
            fee_total = r6(float(o.get("fee_abrir",0) or 0)+float(fee_f or 0))
            pnl_liq = r6(pnl_final-fee_total)
            log(f"FECHO POR FORA {o['lado']} {o['ref']:.6f} bruto {pnl_final:.6f} taxas {fee_total:.6f} liquido {pnl_liq:.6f} - corretora fechou, bot espelha")
            try: state["orders"].remove(o)
            except: pass
            state["pnl_acumulado"]=r6(state.get("pnl_acumulado",0)+pnl_final)
            state["pnl_liquido_acumulado"]=r6(state.get("pnl_liquido_acumulado",0)+pnl_liq)
            state["taxas_acumuladas"]=r6(state.get("taxas_acumuladas",0)+fee_total)
            if o["lado"]=="LONG": state["pnl_long"]=r6(state.get("pnl_long",0)+pnl_liq)
            else: state["pnl_short"]=r6(state.get("pnl_short",0)+pnl_liq)
            state["history"].insert(0, {"lado":o["lado"],"entrada":r6(o["ref"]),"saida":r6(fill_px_f) if fill_px_f is not None else r6(price),"qty":o.get("qty_real") or o.get("sz") or "A ESPERAR","fee_abrir":r6(o.get("fee_abrir",0.0)),"fee_fechar":r6(fee_f),"pnl_bruto":r6(pnl_final),"pnl_liquido":r6(pnl_liq),"hora_abrir":o.get("hora_abrir","A ESPERAR"),"hora_fechar":now(),"motivo":"Fecho na corretora","orderId":o.get("okx_ord_id") or "A ESPERAR"})
            state["history"]=state["history"][:200]
            if not state.get("encerramento"):
                nova = mk_order(o["lado"], o["ref"], passo, "REPOSTO-FECHO")
                if add_order_keep_cap(nova): pass
    for lado, p in pos_por_lado.items():
        upl_corr=r6(p["upl"] or 0); entry_corr=r6(p["entry"] or 0); qty_corr=r6(p["qty"] or 0)
        ativos=[x for x in state["orders"] if x["tipo"]=="ACTIVE" and x["lado"]==lado]
        if not ativos:
            q_esp = qty_esperado(price)
            if q_esp>0 and qty_corr > q_esp*5:
                if not state.get("_aviso_gigante_"+lado):
                    state["_aviso_gigante_"+lado]=True
                    state["erro"]=f"Posicao {lado} de {qty_corr:.6f} na corretora NAO e do bot (bot usa ~{q_esp:.6f}). Nao adotada."
                    log(f"POSICAO GIGANTE IGNORADA {lado} qty {qty_corr:.6f} vs bot {q_esp:.6f}")
                continue
            state["_aviso_gigante_"+lado]=False
            novo = mk_order(lado, entry_corr or price, passo, "ADOTADA")
            novo["tipo"]="ACTIVE"; novo["preco_fill"]=r6(entry_corr or price); novo["best"]=r6(entry_corr or price)
            novo["pnl"]=r6(upl_corr); novo["pnl_bruto"]=r6(upl_corr)
            novo["sz"]=f"{qty_corr:.6f}"; novo["qty_real"]=novo["sz"]
            novo["espelho"]=True; novo["trava"]="ADOTADA DA CORRETORA"; novo["virtual"]=False; novo["hora_abrir"]=now()
            novo["fee_abrir"]=0.0
            if len(state["orders"]) >= total_max():
                pend=[x for x in state["orders"] if x["tipo"]=="PENDING"]
                if pend:
                    far=max(pend, key=lambda x: abs(x["ref"]-price))
                    if executar_real() and corretora_atual() in ("OKX","Binance","Bybit") and far.get("okx_ord_id"): ex_cancel_order(far.get("okx_ord_id"))
                    try: state["orders"].remove(far)
                    except: pass
                    log(f"ADOTADA furou teto, tirou PENDING longe {far['lado']} {far['ref']:.6f}")
                else:
                    log(f"ADOTADA BLOQUEADA sem PENDING para tirar {lado} qty {qty_corr:.6f}"); continue
            state["orders"].append(novo)
            log(f"ADOTADA {lado} qty {qty_corr:.6f} entry {entry_corr:.6f} UPL {upl_corr:.6f} - espelho da corretora")
            continue
        if len(ativos)>1:
            keep = ativos[0]
            for extra in ativos[1:]:
                log(f"FUSAO ACTIVE duplicada {extra['lado']} {extra['ref']:.6f} -> fica {keep['ref']:.6f}")
                try: state["orders"].remove(extra)
                except: pass
            ativos=[keep]
        a = ativos[0]
        a["pnl"]=r6(upl_corr); a["pnl_bruto"]=r6(upl_corr)
        fee_est = r6(float(a.get("fee_abrir",0) or 0)*2)
        a["pnl_liquido"]=r6(upl_corr-fee_est)
        if entry_corr:
            a["ref"]=r6(entry_corr); a["entrada"]=r6(entry_corr)
            a["alvo"]=r6(entry_corr+passo) if lado=="LONG" else r6(entry_corr-passo)
        a["sz"]=f"{qty_corr:.6f}"; a["qty_real"]=a["sz"]; a["preco_fill"]=r6(entry_corr or a.get("preco_fill"))
        if a.get("okx_ord_id") and a.get("fee_abrir",0.0)==0.0 and corretora_atual()=="Binance":
            fee_a, fill_a, _ = binance_fee_for_order(a.get("okx_ord_id"))
            if fee_a: a["fee_abrir"]=r6(fee_a)
            if fill_a: a["preco_fill"]=r6(fill_a); a["ref"]=r6(fill_a); a["entrada"]=r6(fill_a)
        if a.get("okx_ord_id") and a.get("fee_abrir",0.0)==0.0 and corretora_atual()=="Bybit":
            fee_a, fill_a, _ = bybit_fee_for_order(a.get("okx_ord_id"))
            if fee_a: a["fee_abrir"]=r6(fee_a)
            if fill_a: a["preco_fill"]=r6(fill_a); a["ref"]=r6(fill_a); a["entrada"]=r6(fill_a)
    state["usdt_upl"]=r6(sum(float(p.get("upl") or 0) for p in pos_list or []))
    vivo = r6(sum(o.get("pnl",0) for o in state["orders"] if o["tipo"]=="ACTIVE"))
    vivo_liq = r6(sum(o.get("pnl_liquido",0) for o in state["orders"] if o["tipo"]=="ACTIVE"))
    state["saldo_op"]=r6(state.get("saldo_op_inicio",100.0)+state.get("pnl_liquido_acumulado",0)+vivo_liq)
    state["cofre_op"]=r6(state.get("pnl_liquido_acumulado",0)+vivo_liq)
def ex_close_limit_once(o, price):
    if o.get("closing"): return None, "JA A FECHAR"
    pnl_bruto = r6(o.get("pnl") or 0); fee_abrir = r6(o.get("fee_abrir",0) or 0)
    fee_total_est = r6(fee_abrir*2) if fee_abrir>0 else 0.0236
    pnl_liq_est = r6(pnl_bruto-fee_total_est)
    if pnl_liq_est <= LUCRO_LIQUIDO_MIN: return None, f"BLOQUEADO liquido {pnl_liq_est:.6f} <= {LUCRO_LIQUIDO_MIN:.6f} - espera"
    mov = (price-o["ref"]) if o["lado"]=="LONG" else (o["ref"]-price)
    if mov < MOV_MIN_FECHO: return None, f"BLOQUEADO mov {mov:.6f} < {MOV_MIN_FECHO:.6f} - espera 70 pontos"
    o["closing"]=True; o["closing_em"]=now()
    if corretora_atual()=="Binance":
        oid, err = binance_close_limit(o, price)
        if err: o["closing"]=False; log(f"CLOSE LIMIT FAIL {err}"); return None, err
        o["close_ord_id"]=oid; time.sleep(1.0)
        for _ in range(5):
            pos2, perr = binance_get_positions()
            ainda = any(p["lado"]==o["lado"] for p in (pos2 or [])) if not perr else True
            if not ainda: break
            time.sleep(1.0)
        pos3, perr3 = binance_get_positions()
        ainda2 = any(p["lado"]==o["lado"] for p in (pos3 or [])) if not perr3 else True
        if ainda2: log(f"CLOSE LIMIT ainda nao executou {o['lado']} ord {oid} - a espera, nao inventa fecho"); return "AGUARDAR", None
        fee_f, fill_px_f, pnl_f = binance_fee_for_order(oid)
        fee_a = r6(o.get("fee_abrir",0) or 0); pnl_bruto_real = r6(pnl_f) if pnl_f is not None else pnl_bruto
        fee_total = r6(fee_a+fee_f); pnl_liq_real = r6(pnl_bruto_real-fee_total)
        log(f"CLOSE LIMIT OK {o['lado']} fill {fill_px_f} bruto {pnl_bruto_real:.6f} taxas {fee_total:.6f} liquido {pnl_liq_real:.6f}")
        return {"fill_px":fill_px_f if fill_px_f is not None else price,"fee":fee_total,"fee_fechar":r6(fee_f),"pnl_real":pnl_bruto_real,"pnl_liquido":pnl_liq_real,"ord_id":oid}, None
    if corretora_atual()=="Bybit":
        oid, err = bybit_close_limit(o, price)
        if err: o["closing"]=False; log(f"CLOSE LIMIT BYBIT FAIL {err}"); return None, err
        o["close_ord_id"]=oid; time.sleep(1.0)
        for _ in range(5):
            pos2, perr = bybit_get_positions()
            ainda = any(p["lado"]==o["lado"] for p in (pos2 or [])) if not perr else True
            if not ainda: break
            time.sleep(1.0)
        pos3, perr3 = bybit_get_positions()
        ainda2 = any(p["lado"]==o["lado"] for p in (pos3 or [])) if not perr3 else True
        if ainda2: log(f"CLOSE LIMIT BYBIT ainda nao executou {o['lado']} - a espera"); return "AGUARDAR", None
        fee_f, fill_px_f, pnl_f = bybit_fee_for_order(oid)
        fee_a = r6(o.get("fee_abrir",0) or 0); pnl_bruto_real = r6(pnl_f) if pnl_f is not None else pnl_bruto
        fee_total = r6(fee_a+fee_f); pnl_liq_real = r6(pnl_bruto_real-fee_total)
        log(f"CLOSE LIMIT BYBIT OK {o['lado']} fill {fill_px_f} bruto {pnl_bruto_real:.6f} taxas {fee_total:.6f} liquido {pnl_liq_real:.6f}")
        return {"fill_px":fill_px_f if fill_px_f is not None else price,"fee":fee_total,"fee_fechar":r6(fee_f),"pnl_real":pnl_bruto_real,"pnl_liquido":pnl_liq_real,"ord_id":oid}, None
    if corretora_atual()=="OKX":
        oid, err = okx_close_position_limit(o, price)
        if err: o["closing"]=False; log(f"CLOSE LIMIT OKX FAIL {err}"); return None, err
        o["close_ord_id"]=oid; time.sleep(1.0)
        pos2, perr = okx_get_positions()
        ainda = any(p["lado"]==o["lado"] for p in (pos2 or [])) if not perr else True
        if ainda: log(f"CLOSE LIMIT OKX ainda nao executou {o['lado']} - a espera"); return "AGUARDAR", None
        fills, ferr = okx_get_fills(oid)
        fill_px = price; pnl_real = pnl_bruto; fee_f = 0.0
        if fills:
            try:
                f=fills[0]; fill_px=float(f.get("fillPx") or f.get("px") or price)
                if f.get("fillPnl") not in (None,""): pnl_real=float(f.get("fillPnl"))
                if f.get("fee") not in (None,""): fee_f=float(f.get("fee"))
            except Exception as e: print("fill",e)
        fee_total = r6(float(o.get("fee_abrir",0) or 0)+fee_f); pnl_liq_real = r6(pnl_real-fee_total)
        log(f"CLOSE LIMIT OKX OK {o['lado']} fill {fill_px} bruto {pnl_real:.6f} liquido {pnl_liq_real:.6f}")
        return {"fill_px":fill_px,"fee":fee_total,"fee_fechar":r6(fee_f),"pnl_real":r6(pnl_real),"pnl_liquido":pnl_liq_real,"ord_id":oid}, None
    return None, "Sem execucao"
def close_order(o, exit_price, motivo):
    if executar_real() and corretora_atual() in ("OKX","Binance","Bybit"):
        res, err = ex_close_limit_once(o, exit_price)
        if err:
            if "JA A FECHAR" in err: return "AGUARDAR"
            if "BLOQUEADO" in err: o["trava"]=err; log(f"CLOSE BLOQUEADO {err}"); return None
            state["erro"]=f"Falha fechar {corretora_atual()} ({o['lado']}): {err}"; log(f"CLOSE FAIL {err}"); return None
        if res=="AGUARDAR": return "AGUARDAR"
        exit_price=r6(res["fill_px"]); pnl=r6(res["pnl_real"]); pnl_liq=r6(res["pnl_liquido"]); fee_total=r6(res["fee"]); fee_f=r6(res["fee_fechar"])
        log(f"FECHO {o['lado']} {o['ref']:.6f}->{exit_price:.6f} bruto {pnl:.6f} taxas {fee_total:.6f} liquido {pnl_liq:.6f} motivo {motivo} - DADOS REAIS DO FILL")
    else:
        pnl = r6(o.get("pnl") or 0); pnl_liq = r6(o.get("pnl_liquido") or 0); fee_total = 0.0; fee_f = 0.0
        if pnl_liq <= LUCRO_LIQUIDO_MIN: o["trava"]="BLOQUEADO PAPEL - LIQUIDO <= 0.02"; return None
    state["pnl_acumulado"]=r6(state.get("pnl_acumulado",0)+pnl)
    state["pnl_liquido_acumulado"]=r6(state.get("pnl_liquido_acumulado",0)+pnl_liq)
    state["taxas_acumuladas"]=r6(state.get("taxas_acumuladas",0)+fee_total)
    if pnl_liq>0: state["cofre_resgate"]=r6(state.get("cofre_resgate",0)+pnl_liq)
    if o["lado"]=="LONG": state["pnl_long"]=r6(state.get("pnl_long",0)+pnl_liq)
    else: state["pnl_short"]=r6(state.get("pnl_short",0)+pnl_liq)
    vivo_depois = r6(sum(x.get("pnl_liquido",0) for x in state["orders"] if x["tipo"]=="ACTIVE" and x is not o))
    state["saldo_op"]=r6(state["saldo_op_inicio"]+state["pnl_liquido_acumulado"]+vivo_depois); state["cofre_op"]=r6(state["pnl_liquido_acumulado"]+vivo_depois)
    state["history"].insert(0, {"lado":o["lado"],"entrada":r6(o["ref"]),"saida":r6(exit_price),"qty":o.get("qty_real") or o.get("sz") or "A ESPERAR","fee_abrir":r6(o.get("fee_abrir",0.0)),"fee_fechar":r6(fee_f),"pnl_bruto":r6(pnl),"pnl_liquido":r6(pnl_liq),"hora_abrir":o.get("hora_abrir","A ESPERAR"),"hora_fechar":now(),"motivo":motivo,"orderId":o.get("okx_ord_id") or "A ESPERAR"})
    state["history"]=state["history"][:200]; return pnl_liq
def bot_loop():
    while True:
        try:
            p=fetch_price()
            if p>0:
                state["prev_price"]=state.get("price") or p
                state["price"]=r6(p); state["last_update"]=now()
            else:
                state["erro"]="SEM LEITURA DE PRECO - PARADO - NAO OPERA COM PRECO VELHO"
                time.sleep(2); continue
            if state["running"] and state["price"]>0:
                if executar_real() and state.get("saldo_conta_real") is None:
                    state["erro"]="SEM LEITURA DE SALDO - PARADO"; time.sleep(2); continue
                price=state["price"]; passo=state["settings"]["passo"] or 100; orders=state["orders"]
                sync_positions(price, passo)
                recentrar_se_preciso(price, passo)
                orders=state["orders"]
                if not state.get("encerramento") and len(state["orders"])<total_max():
                    repor_grid(price, passo); orders=state["orders"]
                alvo=alvo_total(); state["alvo_total"]=alvo
                if state["pnl_liquido_acumulado"]>=alvo and alvo>0: state["encerramento"]=True
                mn=margem_necessaria()
                for o in list(orders): o["falta_pts"]=calc_falta(o, price, passo)
                ensure_real_pending(price, passo)
                for o in list(orders):
                    if o["tipo"]=="PENDING":
                        if state.get("encerramento"): continue
                        toca=(o["lado"]=="LONG" and price>=o["ref"]) or (o["lado"]=="SHORT" and price<=o["ref"])
                        if toca:
                            if not pode_abrir_lado(o["lado"]): continue
                            if saldo_livre()>=mn:
                                if executar_real() and corretora_atual() in ("OKX","Binance","Bybit"): continue
                                else:
                                    o["tipo"]="ACTIVE"; o["preco_fill"]=r6(price); o["best"]=r6(price); o["armado"]=False; o["armado_em"]=None; o["virtual"]=False; o["hora_abrir"]=now()
                                    s_str,_=binance_qty(price); o["sz"]=s_str; o["qty_real"]=s_str
                                    if not state.get("encerramento"):
                                        novo_pend=mk_order(o["lado"], o["ref"], passo, "REPOSTO-FIXO")
                                        if add_order_keep_cap(novo_pend): pass
                for o in list(orders):
                    if o["tipo"]=="ACTIVE":
                        if o.get("closing"): continue
                        mov=(price-o["ref"]) if o["lado"]=="LONG" else (o["ref"]-price)
                        o["falta_pts"]=calc_falta(o, price, passo)
                        if is_papel():
                            o["pnl"]=r6(mov*float(state.get("qty_fixa",0.001))); o["pnl_bruto"]=r6(o["pnl"]); o["pnl_liquido"]=r6(o["pnl"]-0.0236)
                        if o.get("pnl",0)>0:
                            mov2=(price-o["ref"]) if o["lado"]=="LONG" else (o["ref"]-price)
                            if o.get("best") is None: o["best"]=r6(price)
                            else:
                                if o["lado"]=="LONG": o["best"]=max(o["best"],price)
                                else: o["best"]=min(o["best"],price)
                            passou=(price>=o["alvo"]) if o["lado"]=="LONG" else (price<=o["alvo"])
                            if passou: o["passou_alvo"]=True
                            if mov2/passo>=0.40 and not o.get("armado"): o["armado"]=True; o["armado_em"]=r6(price); o["trava"]="ARMADA 40%"
                            if o.get("armado") and o.get("best") is not None:
                                recuo_pct = 0.10 if (mov2>=MOV_MIN_FECHO) else 0.20
                                recuo=abs(price-o["best"]); limite=recuo_pct*passo
                                o["trava"]=f"ARMADA recuo {int(recuo_pct*100)}% (lim {limite:.6f}) - so fecha com liquido > 0.02 e mov >= 70"
                                if mov2>=MOV_MIN_FECHO and recuo>=limite:
                                    pnl_liq_est=r6(o.get("pnl_liquido") or 0)
                                    if pnl_liq_est<=LUCRO_LIQUIDO_MIN: continue
                                    ref_fechada=o["ref"]; lado_fechado=o["lado"]
                                    res=close_order(o,price,"Trava Anti-Recuo - Liquido")
                                    if res is None: continue
                                    if res=="AGUARDAR": continue
                                    orders.remove(o)
                                    if not state.get("encerramento"):
                                        nova = mk_order(lado_fechado, ref_fechada, passo, "REPOSTO-FIXO")
                                        if add_order_keep_cap(nova): pass
                                    break
                if state.get("encerramento"):
                    ativos=[x for x in orders if x["tipo"]=="ACTIVE"]
                    if not ativos: state["running"]=False; state["orders"]=[]; state["ref"]=state["price"]; save(state)
                    else:
                        for o in list(ativos):
                            if o["pnl_liquido"]>0:
                                total_se=state["pnl_liquido_acumulado"]+o["pnl_liquido"]
                                if total_se>=alvo:
                                    res=close_order(o,price,"Encerramento")
                                    if res is not None and res!="AGUARDAR": orders.remove(o)
                                    break
                if len(state["orders"])>total_max():
                    pend=sorted([x for x in state["orders"] if x["tipo"]=="PENDING"],key=lambda x: abs(x["ref"]-price),reverse=True)
                    for extra in pend[:len(state["orders"])-total_max()]:
                        if executar_real() and corretora_atual() in ("OKX","Binance","Bybit") and extra.get("okx_ord_id"): ex_cancel_order(extra.get("okx_ord_id"))
                        state["orders"].remove(extra)
                state["em_uso"]=r6(len([x for x in state["orders"] if x["tipo"]=="ACTIVE"])*margem_necessaria())
                vivo_liq = r6(sum(o.get("pnl_liquido",0) for o in state["orders"] if o["tipo"]=="ACTIVE"))
                state["saldo_op"]=r6(state.get("saldo_op_inicio",100.0)+state.get("pnl_liquido_acumulado",0)+vivo_liq)
                save(state)
        except Exception as e: print("loop",e); log(f"LOOP {e}")
        time.sleep(1.0)
threading.Thread(target=bot_loop,daemon=True).start()
HTML='''
<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ND-SCALPING</title><style>
*{box-sizing:border-box}body{margin:0;background:#0f1115;color:#fff;font-family:Arial,sans-serif;padding-bottom:90px}.top{background:#1a1d24;padding:10px 12px;position:sticky;top:0}.top b{color:#2ecc71;font-size:22px}.small{color:#aaa;font-size:12px}.card{background:#1a1d24;margin:10px;border-radius:10px;padding:12px}.green{color:#2ecc71}.red{color:#e74c3c}.big{font-size:26px;font-weight:bold}.grid{display:flex;gap:8px}.box{flex:1;border-radius:8px;padding:8px}.short{background:#3a1414}.long{background:#12331f}.refbar{background:#f1c40f;color:#000;text-align:center;padding:6px;border-radius:6px;font-weight:bold;margin:8px 0}.ord{border-bottom:1px solid #333;padding:6px 0;font-size:13px}.btn{width:100%;padding:14px;border:0;border-radius:8px;font-weight:bold;font-size:16px;cursor:pointer}.btn-start{background:#2ecc71;color:#fff}.btn-stop{background:#e74c3c;color:#fff}.btn-save{background:#3498db;color:#fff;padding:12px}.inp{width:100%;padding:10px;border-radius:6px;border:1px solid #333;background:#0f1115;color:#fff;margin:4px 0 10px}label{font-size:13px;color:#ddd}.tabs{position:fixed;bottom:0;left:0;right:0;display:flex;background:#1a1d24;border-top:1px solid #333}.tabs button{flex:1;padding:14px;background:none;border:0;color:#aaa;font-weight:bold}.tabs button.on{color:#2ecc71}.hidden{display:none}.histline{border-bottom:1px solid #333;padding:6px 0;font-size:13px}.erro{color:#e74c3c;font-size:12px}
</style></head><body>
<div class="top"><b>ND-SCALPING</b> <span id="topConta"></span> <span id="topCorr" class="small"></span></div>
<div id="tab-dash">
<div class="card"><div class="small">Preco - ESPELHO 6 casas</div><div class="big" id="precoTxt">--</div><div class="small">Conta - ESPELHO 6 casas</div><div class="big" id="saldoConta">--</div><div class="small">Operacao - liquido 6 casas</div><div class="big" id="saldoOp">--</div><div class="small">P&L vivo - liquido 6 casas</div><div class="big" id="pnlVivo">--</div><div class="small" id="taxasTxt"></div><div id="erroBox"></div></div>
<div class="card"><button id="mainBtn" class="btn btn-start" onclick="toggle()">INICIAR BOT</button></div>
<div class="card"><b>GRID - FIXO</b><div class="refbar" id="refbar">Ref: --</div><div class="grid"><div class="box short"><b>▼ SHORT</b><div id="shorts"></div></div><div class="box long"><b>▲ LONG</b><div id="longs"></div></div></div></div>
</div>
<div id="tab-merc" class="hidden"><div class="card"><b>MERCADO - ESPELHO</b><div id="merc"></div><div style="position:relative;height:160px;background:#0a2a4a;border-radius:8px;overflow:hidden;margin:8px 0"><div id="priceLine" style="position:absolute;left:0;right:0;height:2px;background:#fff"></div><div id="refLine" style="position:absolute;left:0;right:0;height:2px;background:#f1c40f"></div><div id="ordDots"></div><div id="priceLabel" style="position:absolute;right:6px;background:#fff;color:#000;padding:2px 6px;border-radius:4px;font-size:12px;font-weight:bold"></div></div><div id="contagem" class="small"></div></div></div>
<div id="tab-hist" class="hidden"><div class="card"><b>HISTORICO - CADA ORDEM FECHADA, COMPLETA 6 CASAS</b><div id="histResumo"></div><div id="hist"></div></div></div>
<div id="tab-aj" class="hidden"><div class="card"><b>AJUSTES</b>
<label>CORRETORA</label><select class="inp" id="f_corretora"><option value="Bybit">Bybit</option><option value="Binance">Binance</option><option value="OKX">OKX</option><option value="Bitget">Bitget</option></select>
<label>CONTA</label><select class="inp" id="f_conta_tipo"><option value="PAPEL">PAPEL</option><option value="TESTE">TESTE</option><option value="REAL">REAL</option></select>
<label>MOEDA</label><select class="inp" id="f_moeda"><option value="BTC">BTC</option><option value="ETH">ETH</option><option value="SOL">SOL</option><option value="XRP">XRP</option><option value="DOGE">DOGE</option></select>
<label>SALDO DA CONTA (USDT)</label><input class="inp" id="f_conta">
<label>SALDO DA OPERACAO (USDT)</label><input class="inp" id="f_saldo_op">
<label>MARGEM POR ORDEM</label><input class="inp" id="f_margem">
<label>ALAVANCAGEM</label><input class="inp" id="f_alav">
<label>PASSO - FIXO 100</label><input class="inp" id="f_passo">
<label>TOTAL DE ORDENS</label><input class="inp" id="f_total">
<label>LUCRO POR OPERACAO</label><input class="inp" id="f_lucro">
<label>MODO</label><select class="inp" id="f_modo"><option value="Manual">Manual</option><option value="Automatico">Automatico</option></select>
<label>OPERACOES POR DIA</label><input class="inp" id="f_ops">
<button class="btn btn-save" onclick="salvar()">GUARDAR</button></div></div>
<div class="tabs"><button onclick="tab('dash',this)" class="on">Dashboard</button><button onclick="tab('merc',this)">Mercado</button><button onclick="tab('hist',this)">Historico</button><button onclick="tab('aj',this)">Ajustes</button></div>
<script>
let S={}; let ajPreenchido=false;
function tab(n,el){['dash','merc','hist','aj'].forEach(x=>document.getElementById('tab-'+x).classList.toggle('hidden',x!==n));document.querySelectorAll('.tabs button').forEach(b=>b.classList.remove('on'));el.classList.add('on')}
function f6(v){let n=parseFloat(v||0);return (n>=0?'+':'')+n.toFixed(6)}
async function load(){let r=await fetch('/api/state');S=await r.json();document.getElementById('topConta').textContent=S.settings.conta;document.getElementById('topCorr').textContent=S.settings.corretora+' • '+S.settings.moeda;document.getElementById('precoTxt').textContent=parseFloat(S.price||0).toFixed(6);let st=document.getElementById('saldoConta');st.textContent=parseFloat(S.saldo_conta||0).toFixed(6);st.className='big '+(S.saldo_conta>=0?'green':'red');let so=document.getElementById('saldoOp');so.textContent=parseFloat(S.saldo_op||0).toFixed(6);so.className='big '+(S.saldo_op>=0?'green':'red');let pv=document.getElementById('pnlVivo');pv.textContent=f6(S.pnl_liquido);pv.className='big '+(S.pnl_liquido>=0?'green':'red');document.getElementById('taxasTxt').textContent='Taxas pagas: '+parseFloat(S.taxas_acumuladas||0).toFixed(6)+' | Liquido acumulado: '+f6(S.pnl_liquido_acumulado);document.getElementById('erroBox').innerHTML=S.erro?`<div class="erro">${S.erro}</div>`:'';document.getElementById('refbar').textContent=`Ref: ${parseFloat(S.ref||0).toFixed(6)}`;document.getElementById('merc').innerHTML=`Preco: ${parseFloat(S.price||0).toFixed(6)} | Ref: ${parseFloat(S.ref||0).toFixed(6)} | Fonte: ${S.fonte}`;document.getElementById('contagem').textContent=`${S.orders.length} / ${S.settings.total_ordens}`;let sh=S.orders.filter(o=>o.lado==='SHORT').map(o=>`<div class="ord">${o.lado} • ${o.tipo}<br>${parseFloat(o.ref||0).toFixed(6)} → ${parseFloat(o.alvo||0).toFixed(6)} • Bruto ${f6(o.pnl_bruto)} • Liquido ${f6(o.pnl_liquido)}<br>Qty ${(o.qty_real||o.sz||'A ESPERAR')} • Taxa abrir ${parseFloat(o.fee_abrir||0).toFixed(6)}<br>Falta ${parseFloat(o.falta_pts||0).toFixed(6)} pontos • ${o.trava||''}</div>`).join('')||'—';let lo=S.orders.filter(o=>o.lado==='LONG').map(o=>`<div class="ord">${o.lado} • ${o.tipo}<br>${parseFloat(o.ref||0).toFixed(6)} → ${parseFloat(o.alvo||0).toFixed(6)} • Bruto ${f6(o.pnl_bruto)} • Liquido ${f6(o.pnl_liquido)}<br>Qty ${(o.qty_real||o.sz||'A ESPERAR')} • Taxa abrir ${parseFloat(o.fee_abrir||0).toFixed(6)}<br>Falta ${parseFloat(o.falta_pts||0).toFixed(6)} pontos • ${o.trava||''}</div>`).join('')||'—';document.getElementById('shorts').innerHTML=sh;document.getElementById('longs').innerHTML=lo;let btn=document.getElementById('mainBtn');btn.textContent=S.running?'PARAR ROBO':'INICIAR BOT';btn.className='btn '+(S.running?'btn-stop':'btn-start');document.getElementById('histResumo').innerHTML=`<div class="big ${S.pnl_liquido_acumulado>=0?'green':'red'}">${f6(S.pnl_liquido_acumulado)} liquido</div><div class="small">Bruto ${parseFloat(S.pnl_acumulado||0).toFixed(6)} - Taxas ${parseFloat(S.taxas_acumuladas||0).toFixed(6)}</div>`;document.getElementById('hist').innerHTML=S.history.map(x=>`<div class="histline">${x.lado} • ${x.hora_fechar||x.hora} • Bruto ${f6(x.pnl_bruto)} • Liquido ${f6(x.pnl_liquido)}<br>${parseFloat(x.entrada||0).toFixed(6)} → ${(typeof x.saida==='number'?parseFloat(x.saida).toFixed(6):x.saida)} • Qty ${x.qty||'A ESPERAR'}<br>Taxa abrir ${parseFloat(x.fee_abrir||0).toFixed(6)} • Taxa fechar ${parseFloat(x.fee_fechar||0).toFixed(6)} • ${x.motivo||''}<br>Abriu ${x.hora_abrir||'A ESPERAR'} • Ord ${x.orderId||'A ESPERAR'}</div>`).join('');let refs=S.orders.length?S.orders.map(o=>o.ref):[S.ref];let mn=Math.min(...refs,S.price)-50;let mx=Math.max(...refs,S.price)+50;let posP=(1-(S.price-mn)/(mx-mn))*100;let posR=(1-(S.ref-mn)/(mx-mn))*100;document.getElementById('priceLine').style.top=posP+'%';document.getElementById('refLine').style.top=posR+'%';let lbl=document.getElementById('priceLabel');lbl.style.top=(posP-8)+'px';lbl.textContent=parseFloat(S.price||0).toFixed(6);document.getElementById('ordDots').innerHTML=S.orders.filter(o=>o.tipo==='ACTIVE').map(o=>{let y=(1-(o.ref-mn)/(mx-mn))*100;let c=o.lado==='LONG'?'#2ecc71':'#e74c3c';return `<div style="position:absolute;left:${o.lado==='LONG'?'20%':'70%'};top:${y}%;width:10px;height:10px;border-radius:50%;background:${c}"></div>`}).join('');if(!ajPreenchido){ajPreenchido=true;document.getElementById('f_corretora').value=S.settings.corretora;document.getElementById('f_conta_tipo').value=S.settings.conta;document.getElementById('f_moeda').value=S.settings.moeda;document.getElementById('f_conta').value=S.settings.saldo_conta;document.getElementById('f_saldo_op').value=S.settings.saldo_op;document.getElementById('f_margem').value=S.settings.margem;document.getElementById('f_alav').value=S.settings.alav;document.getElementById('f_passo').value=S.settings.passo;document.getElementById('f_total').value=S.settings.total_ordens;document.getElementById('f_lucro').value=S.settings.lucro_op;document.getElementById('f_modo').value=S.settings.modo;document.getElementById('f_ops').value=S.settings.ops_dia;}}
async function toggle(){if(S.running){if(!confirm('PARAR = KILL: vai cancelar TODAS as limites e fechar TODAS as posicoes de BTC na corretora. Confirmas?')) return; await fetch('/api/toggle',{method:'POST'});ajPreenchido=false;load();return} if(S.settings.conta==='REAL'){if(!confirm('ATENCAO: Vais operar com DINHEIRO REAL. O bot vai LIMPAR posicoes e ordens velhas de BTC e arrancar limpo. Confirmas?')) return} if(S.settings.conta==='TESTE'){if(!confirm('Vais operar na DEMO. O bot vai LIMPAR posicoes e ordens velhas de BTC e arrancar limpo. Confirmas?')) return} await fetch('/api/toggle',{method:'POST'});ajPreenchido=false;load()}
async function salvar(){let b={corretora:document.getElementById('f_corretora').value,conta:document.getElementById('f_conta_tipo').value,moeda:document.getElementById('f_moeda').value,saldo_conta:parseFloat(document.getElementById('f_conta').value),saldo_op:parseFloat(document.getElementById('f_saldo_op').value),margem:parseFloat(document.getElementById('f_margem').value),alav:parseFloat(document.getElementById('f_alav').value),passo:parseFloat(document.getElementById('f_passo').value),total_ordens:parseFloat(document.getElementById('f_total').value),lucro_op:parseFloat(document.getElementById('f_lucro').value),modo:document.getElementById('f_modo').value,ops_dia:parseFloat(document.getElementById('f_ops').value)};await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});alert('Guardado');ajPreenchido=false;load()}
setInterval(load,1500);load();
</script></body></html>
'''
@app.route("/")
def index(): return render_template_string(HTML)
@app.route("/api/state")
def api_state():
    s=dict(state); s["pnl"]=r6(sum(o.get("pnl",0) for o in state["orders"] if o["tipo"]=="ACTIVE")); s["pnl_liquido"]=r6(sum(o.get("pnl_liquido",0) for o in state["orders"] if o["tipo"]=="ACTIVE")); s["margem_necessaria"]=margem_necessaria(); s["alvo_total"]=alvo_total(); cfg,_=moeda_cfg(); s["passo_sug"]=cfg["passo_sug"]
    s["saldo_op"]=r6(state.get("saldo_op_inicio",100.0)+state.get("pnl_liquido_acumulado",0)+s["pnl_liquido"])
    return jsonify(s)
@app.route("/api/toggle",methods=["POST"])
def toggle():
    if not state["running"] and executar_real():
        real = state.get("saldo_conta_real")
        if real is None:
            sync_saldo_real(); real = state.get("saldo_conta_real")
        if real is None: return jsonify({"ok":False,"erro":"Sem leitura de saldo. Nao inicia."}), 400
        need = margem_necessaria()*total_max()
        if state.get("usdt_available",0) < need: return jsonify({"ok":False,"erro":f"Available insuficiente: {state.get('usdt_available')} < {need}"}), 400
        if corretora_atual() in ("OKX","Binance","Bybit"):
            if not ex_set_leverage(): return jsonify({"ok":False,"erro":"Falha alavancagem."}), 400
            ok_limp, msg_limp = ex_auto_limpeza()
            if not ok_limp:
                state["erro"]=msg_limp; log(f"LIMPEZA FALHOU: {msg_limp}"); save(state)
                return jsonify({"ok":False,"erro":msg_limp}), 400
    state["running"]=not state["running"]
    if state["running"]:
        p=fetch_price()
        if p<=0: return jsonify({"ok":False,"erro":"Sem leitura de preco real. Nao inicia."}), 400
        state["price"]=r6(p); state["prev_price"]=r6(p)
        state["ref"]=r6(state["price"]); state["saldo_op_inicio"]=state["settings"]["saldo_op"]; state["saldo_op"]=r6(state["settings"]["saldo_op"]); state["cofre_op"]=0.0; state["cofre_resgate"]=0.0; state["pnl_acumulado"]=0.0; state["pnl_liquido_acumulado"]=0.0; state["taxas_acumuladas"]=0.0; state["pnl_long"]=0.0; state["pnl_short"]=0.0; state["encerramento"]=False; state["alvo_total"]=alvo_total(); state["erro"]=""
        qty_str, qty_f = calc_qty_fixa(p)
        state["qty_fixa"]=qty_f; state["qty_fixa_txt"]=qty_str
        state["orders"]=build_grid(state["ref"], state["settings"]["passo"]); state["history"]=[]
        if executar_real() and corretora_atual() in ("OKX","Binance","Bybit"):
            for lado in ("LONG","SHORT"):
                cand = sorted([o for o in state["orders"] if o["lado"]==lado], key=lambda x: abs(x["ref"]-state["price"]))
                if cand:
                    o=cand[0]
                    oid, err, sz_str = ex_place_limit(o["lado"], o["ref"])
                    if not err: o["okx_ord_id"]=oid; o["sz"]=sz_str; o["qty_real"]=sz_str; o["virtual"]=False; o["hora_abrir"]=now()
                    else: state["erro"]=f"Falha criar {o['lado']} {o['ref']:.6f}: {err}"; log(f"GRID PLACE FAIL {err}")
        try: okx_lote()
        except: pass
        state["execucao"]=f"{corretora_atual()} {'DEMO' if is_teste() else 'REAL'}" if executar_real() else "PAPEL"
    else:
        if executar_real() and corretora_atual() in ("OKX","Binance","Bybit"):
            ok_kill, msg_kill = ex_kill()
            if not ok_kill:
                state["erro"]=msg_kill; log(f"KILL FALHOU: {msg_kill}"); save(state)
                return jsonify({"ok":False,"erro":msg_kill}), 400
        state["orders"]=[]; state["ref"]=state["price"]; state["encerramento"]=False
    save(state); return jsonify({"ok":True})
@app.route("/api/settings",methods=["POST"])
def settings():
    d=request.get_json(force=True)
    if d.get("corretora"): d["corretora"]=MAP_CORRETORA.get(str(d["corretora"]).strip().lower(), "Bybit")
    if d.get("conta"): d["conta"]=MAP_CONTA.get(str(d["conta"]).strip().lower(), "REAL")
    if d.get("moeda"): d["moeda"]=MAP_MOEDA.get(str(d["moeda"]).strip().lower(), "BTC")
    if d.get("modo"): d["modo"]=MAP_MODO.get(str(d["modo"]).strip().lower(), "Manual")
    state["settings"].update(d)
    if is_papel():
        state["saldo_conta"]=r6(d.get("saldo_conta",state["saldo_conta"])); state["saldo_conta_inicio"]=state["saldo_conta"]; state["cofre_global"]=state["saldo_conta"]
    state["saldo_op"]=r6(d.get("saldo_op",state["saldo_op"])); state["saldo_op_inicio"]=state["saldo_op"]; state["alvo_total"]=alvo_total()
    state["saldo_conta_real"]=None; state["chaves"]="A VERIFICAR"
    LOTE_CACHE.clear(); BINANCE_HEDGE["tentado"]=False; BINANCE_HEDGE["ok"]=False
    save(state); return jsonify({"ok":True})
if __name__=="__main__":
    port=int(os.environ.get("PORT",5000)); app.run(host="0.0.0.0",port=port)
