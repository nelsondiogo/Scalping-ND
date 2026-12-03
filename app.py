# ND-SCALPING V6 - HEDGE SEMPRE
# REGRA: HEDGE NASCE SEMPRE QUE SITUACAO ACONTECE, NAO SO NO PRINCIPIO
# 10:15 PROVA: SHORT 55633.7, preco 55945.0, distancia 311.3, 5x os 60, sem hedge viva, devia nascer hedge agora. Antes nao nascia porque hedge_criado ficou True no principio e nunca voltou a False.
# CORRECAO: SEM hedge_criado PERMANENTE. A cada ciclo pergunta: mae sangra 60+ E NAO HA HEDGE VIVA PARA ESTA MAE? Entao nasce agora. Pode ser 2a, 3a, 4a hedge da mesma mae, mas nunca 2 ao mesmo tempo.
# MAX 1 HEDGE VIVA POR MAE: hedge viva = hedge PENDING com mother_id = esta mae OU hedge ACTIVE com mother_id = esta mae. Se ja ha 1 viva, nao nasce outra. Nunca 3 SHORT vivas (10:05: SHORT 55674 + SHORT HEDGE 55711 + SHORT HEDGE DA HEDGE 55742).
# HEDGE NAO CRIA HEDGE: so NORMAL e mae. HEDGE ACTIVE nunca e mae. Assim nao ha cadeia.
# HEDGE MESMO LADO DA MAE: LONG sangrando = LONG hedge, SHORT sangrando = SHORT hedge. Nasce a 40 do preco no instante dos 60, entre mae e preco: LONG hedge = preco + 40, SHORT hedge = preco - 40.
# SEGUE PRECO SO PARA UM LADO, SO 60 DO NASCIMENTO, DEPOIS FIXA: LONG hedge so desce, nunca sobe. SHORT hedge so sobe, nunca desce. Segue ate 60 do nascimento, depois para e fica fixa. Nao deixa recuo infinito. Ex: LONG hedge nasce 56100.9, desce no maximo ate 56040.9, depois fixa.
# LUCRA NO CAMINHO DE VOLTA: LONG hedge so ativa se preco esta a subir de volta para a mae. SHORT hedge so ativa se preco esta a descer de volta para a mae. Tocar no caminho de volta = ativa, mesmo com 2 ativas, pode virar 3a.
# HEDGE MORRE SO SE A SUA MAE FECHAR: hedge ligada por mother_id, so essa hedge morre quando essa mae fechar. Hedge da outra mae fica.
import os, json, time, threading, hashlib, hmac, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template_string, make_response
app = Flask(__name__)
DATA_FILE = "/tmp/nd_v6_hedge_sempre.json"
def now(): return (datetime.utcnow() + timedelta(hours=1)).strftime("%H:%M:%S")
def load():
    if os.path.exists(DATA_FILE):
        return json.load(open(DATA_FILE))
    return None
def save(s):
    open(DATA_FILE, "w").write(json.dumps(s))
def r6(x):
    try:
        return round(float(x or 0), 6)
    except Exception:
        return 0.0
MOEDAS = ["BTC","ETH","SOL","XRP","DOGE","BNB","ADA","AVAX","LINK","DOT","LTC","TRX","NEAR","ARB","OP","SUI","APT","PEPE","SHIB","TON","POL","ATOM","ETC","FIL","INJ"]
PAR = {"BTC":"BTCUSDT","ETH":"ETHUSDT","SOL":"SOLUSDT","XRP":"XRPUSDT","DOGE":"DOGEUSDT","BNB":"BNBUSDT","ADA":"ADAUSDT","AVAX":"AVAXUSDT","LINK":"LINKUSDT","DOT":"DOTUSDT","LTC":"LTCUSDT","TRX":"TRXUSDT","NEAR":"NEARUSDT","ARB":"ARBUSDT","OP":"OPUSDT","SUI":"SUIUSDT","APT":"APTUSDT","PEPE":"PEPEUSDT","SHIB":"SHIBUSDT","TON":"TONUSDT","POL":"POLUSDT","ATOM":"ATOMUSDT","ETC":"ETCUSDT","FIL":"FILUSDT","INJ":"INJUSDT"}
TICK = {"BTC":0.1,"ETH":0.01,"SOL":0.01,"XRP":0.0001,"DOGE":0.0001,"BNB":0.01,"ADA":0.0001,"AVAX":0.01,"LINK":0.001,"DOT":0.001,"LTC":0.01,"TRX":0.0001,"NEAR":0.001,"ARB":0.0001,"OP":0.0001,"SUI":0.0001,"APT":0.001,"PEPE":0.0000001,"SHIB":0.0000001,"TON":0.001,"POL":0.0001,"ATOM":0.001,"ETC":0.01,"FIL":0.001,"INJ":0.01}
MINQ = {"BTC":0.001,"ETH":0.01,"SOL":0.1,"XRP":1,"DOGE":1,"BNB":0.01,"ADA":1,"AVAX":0.1,"LINK":0.1,"DOT":0.1,"LTC":0.01,"TRX":1,"NEAR":0.1,"ARB":1,"OP":1,"SUI":1,"APT":0.1,"PEPE":1000,"SHIB":1000,"TON":0.1,"POL":1,"ATOM":0.1,"ETC":0.1,"FIL":0.1,"INJ":0.1}
MAKER_EST = 0.0001
TAKER_EST = 0.00055
MIN_LUCRO = 0.001
PASSO_NORMAL = 40.0
DIST_HEDGE = 60.0
MAX_ACTIVE_NORMAL = 2
MAX_ACTIVE_COM_HEDGE = 3
MAX_TOTAL = 4
MAX_SEGUIR_HEDGE = 60.0
def get_passo():
    try:
        return float(state["settings"].get("passo") or 0)
    except Exception:
        return 0
def get_tick():
    return TICK.get(state["settings"].get("moeda", "BTC"), 0.1)
def qty_para(price):
    try:
        q = float(state["settings"].get("qty") or 0)
        if q > 0:
            return q
    except Exception:
        pass
    return MINQ.get(state["settings"].get("moeda", "BTC"), 0.001)
def default_state():
    return {"running": False,"price": 0.0,"prev_price": 0.0,"ref": 0.0,"saldo_conta": 0.0,"saldo_op": 0.0,"saldo_op_inicio": 0.0,"saldo_op_simulado": 0.0,"pnl_vivo": 0.0,"pnl_liquido_acum": 0.0,"pnl_bruto_acum": 0.0,"taxas_acum": 0.0,"orders": [],"history": [],"price_hist": [],"erro": "","fonte": "A ligar...","execucao": "PAPEL","settings": {"conta": "PAPEL","moeda": "BTC","saldo_op": 0.0,"saldo_op_limite": 0.0,"margem": 0.60,"alav": 50,"passo": 40.0,"lucro_op": 1.0,"qty": 0.001},"last_update": "--"}
state = load() or default_state()
for k, v in default_state().items():
    if k not in state:
        state[k] = v
for k, v in default_state()["settings"].items():
    if k not in state["settings"]:
        state["settings"][k] = v
state["running"] = False
state["orders"] = []
def log(m):
    print(now() + " " + m)
def _get(url, headers=None, timeout=5):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())
def bybit_price():
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    try:
        d = _get("https://api.bybit.com/v5/market/tickers?category=linear&symbol=" + sym)
        p = float(d["result"]["list"][0]["lastPrice"])
        if p > 0:
            return p, "Bybit"
    except Exception as e:
        print(e)
    return 0.0, "SEM LEITURA - PARADO"
def env_keys():
    return os.environ.get("BYBIT_API_KEY", "").strip(), os.environ.get("BYBIT_API_SECRET", "").strip()
def bybit_signed(method, path, params=None, body=None):
    key, sec = env_keys()
    if not key or not sec:
        return None, "Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render"
    ts = str(int(time.time() * 1000))
    recv = "5000"
    params = dict(params or {})
    qs = urllib.parse.urlencode(params) if method == "GET" else ""
    body_str = json.dumps(body) if body else ""
    sign_str = ts + key + recv + (qs if method == "GET" else body_str)
    sign = hmac.new(sec.encode(), sign_str.encode(), hashlib.sha256).hexdigest()
    h = {"X-BAPI-API-KEY": key,"X-BAPI-TIMESTAMP": ts,"X-BAPI-RECV-WINDOW": recv,"X-BAPI-SIGN": sign,"Content-Type": "application/json"}
    url = "https://api.bybit.com" + path + ("?" + qs if method == "GET" and qs else "")
    req = urllib.request.Request(url, data=body_str.encode() if body else None, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            d = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            b = e.read().decode()
        except Exception:
            b = ""
        return None, "Bybit " + path + ": HTTP " + str(e.code) + " " + b[:300]
    except Exception as e:
        return None, "Bybit " + path + ": " + str(e)[:300]
    if d.get("retCode") != 0:
        return None, "Bybit code " + str(d.get("retCode")) + ": " + str(d.get("retMsg"))
    return d, None
def bybit_balance_real():
    d, err = bybit_signed("GET", "/v5/account/wallet-balance", {"accountType": "UNIFIED"})
    if err:
        return None, err
    eq = 0.0
    for acc in d.get("result", {}).get("list", []):
        for c in acc.get("coin", []):
            if c.get("coin") == "USDT":
                try:
                    eq += float(c.get("equity") or 0)
                except Exception:
                    pass
    return r6(eq), None
def bybit_positions():
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    d, err = bybit_signed("GET", "/v5/position/list", {"category": "linear","symbol": sym})
    if err:
        return [], err
    out = []
    for p in d.get("result", {}).get("list", []):
        try:
            sz = float(p.get("size") or 0)
            if sz == 0:
                continue
            out.append({"lado": "LONG" if p.get("side") == "Buy" else "SHORT","qty": sz,"entry": r6(p.get("avgPrice") or 0),"upl": r6(p.get("unrealisedPnl") or 0)})
        except Exception:
            pass
    return out, None
def bybit_has_position(lado):
    if state["settings"].get("conta") != "REAL":
        return True
    pos, err = bybit_positions()
    if err:
        return False
    for p in pos or []:
        if p["lado"] == lado and p["qty"] > 0:
            return True
    return False
def bybit_position_qty(lado):
    pos, _ = bybit_positions()
    for p in pos or []:
        if p["lado"] == lado:
            return p["qty"], p["entry"]
    return 0.0, 0.0
def bybit_pending():
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    d, err = bybit_signed("GET", "/v5/order/realtime", {"category": "linear","symbol": sym,"openOnly": 0})
    if err:
        return [], err
    out = []
    for o in d.get("result", {}).get("list", []):
        if str(o.get("orderStatus")) in ("New", "PartiallyFilled"):
            out.append({"ordId": o.get("orderId"),"side": o.get("side"),"price": o.get("price"),"qty": o.get("qty")})
    return out, None
def bybit_cancel(oid):
    if not oid:
        return True, None
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    d, err = bybit_signed("POST", "/v5/order/cancel", {"category": "linear","symbol": sym,"orderId": str(oid)})
    if err:
        if "110001" in err or "not exist" in err.lower():
            return True, None
        return False, err
    return True, None
def bybit_order_status(oid):
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    d, err = bybit_signed("GET", "/v5/order/realtime", {"category": "linear","symbol": sym,"orderId": str(oid)})
    if err:
        return None, err
    lst = d.get("result", {}).get("list", [])
    if not lst:
        return None, "Ordem nao encontrada"
    return lst[0], None
def bybit_exec_for_order(oid):
    d, err = bybit_signed("GET", "/v5/execution/list", {"category": "linear","orderId": str(oid),"limit": 20})
    if err:
        return None, 0.0, None
    fill_px = None
    fee = 0.0
    closed = None
    for f in d.get("result", {}).get("list", []):
        try:
            fill_px = float(f.get("execPrice") or 0)
        except Exception:
            pass
        try:
            fee += float(f.get("execFee") or 0)
        except Exception:
            pass
        try:
            if f.get("closedPnl") not in (None, ""):
                closed = float(f.get("closedPnl"))
        except Exception:
            pass
    return fill_px, r6(fee), closed
def calc_fee_est(qty, price, is_taker):
    return r6(qty * price * (TAKER_EST if is_taker else MAKER_EST))
def fee_total_est(qty, price):
    return r6(calc_fee_est(qty, price, False) + calc_fee_est(qty, price, True))
def sync_saldo():
    d, err = bybit_balance_real()
    if d is not None:
        state["saldo_conta"] = r6(d)
        if state["settings"].get("conta") == "REAL":
            limite = float(state["settings"].get("saldo_op_limite") or 0.0)
            if state.get("running"):
                state["saldo_op"] = r6(state.get("saldo_op_inicio", 0) + state.get("pnl_liquido_acum", 0) + state.get("pnl_vivo", 0))
            else:
                state["saldo_op"] = r6(min(r6(d), r6(limite)))
        else:
            state["saldo_op"] = r6(state.get("saldo_op_simulado", 0.0))
        state["execucao"] = "PAPEL - Treino com Bybit Real" if state["settings"].get("conta") == "PAPEL" else "Bybit REAL"
        return True
    else:
        state["erro"] = err or ""
        return False
def sync_thread():
    while True:
        try:
            sync_saldo()
        except Exception as e:
            print(e)
        time.sleep(10)
threading.Thread(target=sync_thread, daemon=True).start()
def price_loop():
    while True:
        try:
            p, fonte = bybit_price()
            if p > 0:
                state["prev_price"] = state["price"] if state["price"] > 0 else p
                state["price"] = r6(p)
                state["fonte"] = fonte
                state["last_update"] = now()
                state["price_hist"].append(r6(p))
                if len(state["price_hist"]) > 150:
                    del state["price_hist"][:30]
            else:
                state["fonte"] = "SEM LEITURA - PARADO"
        except Exception as e:
            print("price_loop", e)
        time.sleep(0.5)
threading.Thread(target=price_loop, daemon=True).start()
def mk_virtual(lado, ref, qty=None, papel="NORMAL", mother_id=None, mother_ref=None):
    q = qty if qty is not None else qty_para(ref)
    passo = get_passo()
    if passo <= 0:
        passo = PASSO_NORMAL
    return {"id": lado[0] + str(int(time.time() * 1000) % 1000000) + str(len(state["orders"])) + str(int(time.time()*100)%100),"lado": lado,"tipo": "PENDING","virtual": True,"papel": papel,"ref": r6(ref),"entrada": r6(ref),"alvo": r6(ref),"qty": r6(q),"pnl": 0.0,"pnl_bruto": 0.0,"pnl_liquido": 0.0,"falta_pts": 0.0,"trava": "VIRTUAL - " + papel + ", segue PRECO, nao oposta","best": None,"armado": False,"hedge_criado": False,"mother_id": mother_id,"mother_ref": mother_ref,"hedge_birth_ref": r6(ref) if papel == "HEDGE" else None,"hedge_birth_price": None,"fee_abrir": 0.0,"fee_fechar": 0.0,"hora_abrir": "A ESPERAR","hora_fechar": "A ESPERAR","ordId": None,"criado_em": time.time()}
def build_2_virtual(ref):
    passo = get_passo()
    if passo <= 0:
        passo = PASSO_NORMAL
    return [mk_virtual("LONG", r6(ref + passo), None, "NORMAL"), mk_virtual("SHORT", r6(ref - passo), None, "NORMAL")]
def hedge_viva_para_mae(mae_id):
    # HEDGE VIVA = hedge PENDING OU hedge ACTIVE com mother_id = esta mae. Se ha 1 viva, nao nasce outra. Se nao ha nenhuma, nasce agora, mesmo que seja 2a, 3a, 4a vez.
    for o in state["orders"]:
        if o.get("papel") == "HEDGE" and o.get("mother_id") == mae_id:
            return True
    return False
def ex_open_limit_then_market(lado, qty=None, limit_price=None):
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    q = qty if qty is not None else qty_para(state["price"])
    px = r6(limit_price) if limit_price else r6(state["price"])
    if state["settings"].get("conta") != "REAL":
        return "PAPEL-" + str(int(time.time() * 1000)), None, r6(px), "LIMIT-PAPEL"
    payload = {"category": "linear","symbol": sym,"side": "Buy" if lado == "LONG" else "Sell","orderType": "Limit","qty": str(q),"price": str(px),"positionIdx": 1 if lado == "LONG" else 2,"timeInForce": "PostOnly"}
    d, err = bybit_signed("POST", "/v5/order/create", None, payload)
    if err and "positionIdx" in str(err):
        p2 = dict(payload)
        p2["positionIdx"] = 0
        d2, err2 = bybit_signed("POST", "/v5/order/create", None, p2)
        if not err2:
            d = d2
            err = None
        else:
            return None, err2, None, None
    if err:
        return None, err, None, None
    oid = d["result"].get("orderId", "")
    time.sleep(0.3)
    st, err2 = bybit_order_status(oid)
    filled = False
    if st and str(st.get("orderStatus")) in ("Filled", "PartiallyFilled"):
        filled = True
    if not filled:
        bybit_cancel(oid)
        time.sleep(0.1)
        payload2 = {"category": "linear","symbol": sym,"side": "Buy" if lado == "LONG" else "Sell","orderType": "Market","qty": str(q),"positionIdx": 1 if lado == "LONG" else 2}
        d3, err3 = bybit_signed("POST", "/v5/order/create", None, payload2)
        if err3 and "positionIdx" in str(err3):
            p3 = dict(payload2)
            p3["positionIdx"] = 0
            d4, err4 = bybit_signed("POST", "/v5/order/create", None, p3)
            if not err4:
                d3 = d4
                err3 = None
            else:
                return None, err4, None, None
        if err3:
            return None, err3, None, None
        oid2 = d3["result"].get("orderId", "")
        time.sleep(0.2)
        fill_px, fee, _ = bybit_exec_for_order(oid2)
        if not fill_px:
            fill_px = r6(state["price"])
        return oid2, None, r6(fill_px), "MARKET-FALLBACK"
    fill_px, fee, _ = bybit_exec_for_order(oid)
    if not fill_px:
        fill_px = r6(px)
    return oid, None, r6(fill_px), "LIMIT"
def ex_close_market(o):
    if state["settings"].get("conta") == "REAL":
        if not bybit_has_position(o["lado"]):
            return None, "POSICAO_ZERO", None, 0.0
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    qty_real = o.get("qty") or qty_para(o["ref"])
    if state["settings"].get("conta") == "REAL":
        q_real, _ = bybit_position_qty(o["lado"])
        if q_real > 0:
            qty_real = q_real
    if state["settings"].get("conta") != "REAL":
        return "PAPEL-CLOSE", None, r6(state["price"]), calc_fee_est(qty_real, state["price"], True)
    payload = {"category": "linear","symbol": sym,"side": "Sell" if o["lado"] == "LONG" else "Buy","orderType": "Market","qty": str(qty_real),"positionIdx": 1 if o["lado"] == "LONG" else 2,"reduceOnly": True}
    d, err = bybit_signed("POST", "/v5/order/create", None, payload)
    if not err:
        oid = d["result"].get("orderId", "")
        time.sleep(0.3)
        fill_px, fee, _ = bybit_exec_for_order(oid)
        if not fill_px:
            fill_px = r6(state["price"])
        return oid, None, r6(fill_px), r6(fee)
    if "110017" in str(err) or "position is zero" in str(err).lower():
        return None, "POSICAO_ZERO", None, 0.0
    if "positionIdx" in str(err):
        p2 = dict(payload)
        p2["positionIdx"] = 0
        d2, err2 = bybit_signed("POST", "/v5/order/create", None, p2)
        if not err2:
            oid2 = d2["result"].get("orderId", "")
            time.sleep(0.2)
            fill_px, fee, _ = bybit_exec_for_order(oid2)
            if not fill_px:
                fill_px = r6(state["price"])
            return oid2, None, r6(fill_px), r6(fee)
        return None, err2, None, 0.0
    return None, err, None, 0.0
def ex_kill():
    if state["settings"].get("conta") == "PAPEL":
        return True, "PAPEL - nada na corretora"
    pend, _ = bybit_pending()
    for o in pend or []:
        bybit_cancel(o.get("ordId"))
    pos, _ = bybit_positions()
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    for p in pos or []:
        payload = {"category": "linear","symbol": sym,"side": "Sell" if p["lado"] == "LONG" else "Buy","orderType": "Market","qty": str(p["qty"]),"positionIdx": 1 if p["lado"] == "LONG" else 2,"reduceOnly": True}
        d, err = bybit_signed("POST", "/v5/order/create", None, payload)
        if err:
            p2 = dict(payload)
            p2["positionIdx"] = 0
            bybit_signed("POST", "/v5/order/create", None, p2)
    time.sleep(1.0)
    pend2, _ = bybit_pending()
    pos2, _ = bybit_positions()
    if (pend2 and len(pend2) > 0) or (pos2 and len(pos2) > 0):
        return False, "KILL incompleto - fecha manual na Bybit. Posicoes restantes: " + str(pos2)
    return True, "KILL ok"
def ativar_virtual(o, price):
    qty = o.get("qty") or qty_para(price)
    oid, err, fill_px, modo = ex_open_limit_then_market(o["lado"], qty, o["ref"])
    if err:
        state["erro"] = "Falha abrir " + o["lado"] + ": " + str(err)
        log("ABRIR FAIL " + o["lado"] + " " + str(err))
        return False
    if state["settings"].get("conta") == "REAL":
        q_real, e_real = bybit_position_qty(o["lado"])
        if q_real > 0:
            qty = q_real
        if e_real > 0:
            fill_px = e_real
        _, fee_abrir_real, _ = bybit_exec_for_order(oid)
        fee_abrir = r6(fee_abrir_real)
    else:
        fee_abrir = calc_fee_est(qty, r6(fill_px), modo == "MARKET-FALLBACK")
    o["tipo"] = "ACTIVE"
    o["virtual"] = False
    o["ordId"] = oid
    o["ref"] = r6(fill_px)
    o["entrada"] = r6(fill_px)
    o["qty"] = r6(qty)
    o["hora_abrir"] = now()
    o["best"] = r6(fill_px)
    o["armado"] = False
    o["trava"] = ""
    o["fee_abrir"] = r6(fee_abrir)
    o["pnl_bruto"] = 0.0
    o["pnl_liquido"] = 0.0
    # HEDGE ao ativar vira ACTIVE mas NUNCA vira mae. Mantem mother_id para saber de quem e, mas nao cria hedge. So NORMAL cria hedge.
    log("ATIVOU " + str(modo) + " " + o["lado"] + " papel " + str(o.get("papel")) + " mae " + str(o.get("mother_id")) + " a " + str(r6(fill_px)) + " qty " + str(qty))
    return True
def close_active(o, exit_price):
    qty = o.get("qty") or qty_para(o["ref"])
    fee_est_total = fee_total_est(qty, exit_price)
    if r6(o.get("pnl_bruto", 0)) <= r6(fee_est_total + MIN_LUCRO) and not o.get("armado"):
        state["erro"] = "Fecho seria negativo, bloqueado - mantem " + o["lado"]
        return "NEGATIVO"
    if not o.get("armado"):
        return "NEGATIVO"
    oid, err, fill_px, fee_close = ex_close_market(o)
    if err == "POSICAO_ZERO":
        log("FANTASMA LIMPO " + o["lado"])
        state["erro"] = "Posicao zero na Bybit - fantasma limpo"
        return "FANTASMA"
    if err:
        state["erro"] = "Falha fechar: " + str(err)
        log("CLOSE FAIL " + str(err))
        return None
    if fill_px:
        exit_price = r6(fill_px)
    if state["settings"].get("conta") == "REAL":
        fee_abrir = r6(o.get("fee_abrir", 0) or 0)
        fee_total = r6(fee_abrir + r6(fee_close))
        _, _, closed_real = bybit_exec_for_order(oid) if oid and not str(oid).startswith("PAPEL") else (None, 0.0, None)
        if closed_real is not None:
            pnl_bruto = r6(closed_real)
        else:
            pnl_bruto = r6(o.get("pnl_bruto") or 0)
        pnl_liq = r6(pnl_bruto - fee_total)
        log("FECHO REAL MERCADO " + o["lado"] + " bruto " + str(pnl_bruto) + " taxas reais " + str(fee_total) + " liquido " + str(pnl_liq))
    else:
        fee_abrir = r6(o.get("fee_abrir", 0) or 0)
        fee_total = r6(fee_abrir + r6(fee_close))
        pnl_bruto = r6(o.get("pnl_bruto") or 0)
        pnl_liq = r6(pnl_bruto - fee_total)
        log("FECHO PAPEL " + o["lado"] + " bruto " + str(pnl_bruto) + " taxas est " + str(fee_total) + " liquido " + str(pnl_liq))
    if pnl_liq <= 0:
        state["erro"] = "Fecho seria negativo, bloqueado - mantem " + o["lado"]
        return "NEGATIVO"
    state["pnl_bruto_acum"] = r6(state.get("pnl_bruto_acum", 0) + pnl_bruto)
    state["pnl_liquido_acum"] = r6(state.get("pnl_liquido_acum", 0) + pnl_liq)
    state["taxas_acum"] = r6(state.get("taxas_acum", 0) + fee_total)
    state["history"].insert(0, {"lado": o["lado"],"qty": r6(qty),"entrada": r6(o["ref"]),"saida": r6(exit_price),"hora_abrir": o.get("hora_abrir", "--"),"hora_fechar": now(),"pnl_liquido": r6(pnl_liq),"pnl_bruto": r6(pnl_bruto),"fee_total": r6(fee_total)})
    state["history"] = state["history"][:200]
    return pnl_liq
def tem_ativa(lado):
    return any(o["tipo"] == "ACTIVE" and o["lado"] == lado for o in state["orders"])
def tem_pendente(lado):
    return any(o["tipo"] == "PENDING" and o["lado"] == lado for o in state["orders"])
def bot_loop():
    while True:
        try:
            price = state["price"]
            if price <= 0:
                time.sleep(0.2)
                continue
            if state["running"] and price > 0:
                passo = get_passo()
                if passo <= 0:
                    state["erro"] = "Define PASSO nos Ajustes - BTC 40 | XRP 0.0020 - BOT PARADO"
                    time.sleep(0.5)
                    continue
                tick = get_tick()
                prev = state.get("prev_price") or price
                a_descer = price < prev
                a_subir = price > prev
                orders = state["orders"]
                # 0) LIMPEZA HEDGE ORFA POR MAE: hedge so vive se a SUA mae existir e for ACTIVE NORMAL. Se mae fechou, SO essa hedge morre. Hedge da outra mae fica.
                for hh in list(orders):
                    if hh.get("papel") == "HEDGE":
                        mae_existe = any(o["tipo"] == "ACTIVE" and o.get("id") == hh.get("mother_id") and o.get("papel") == "NORMAL" for o in orders)
                        if not mae_existe:
                            if hh.get("mother_id"):
                                log("HEDGE ORFA REMOVIDA " + hh["lado"] + " mae " + str(hh.get("mother_id")) + " ref " + str(hh["ref"]) + " - sua mae fechou, outra mae fica. Proxima vez que mae sangrar 60 sem hedge viva, nasce outra.")
                                try:
                                    orders.remove(hh)
                                except Exception:
                                    pass
                            else:
                                mae_lado = any(o["tipo"] == "ACTIVE" and o["lado"] == hh["lado"] and o.get("papel") == "NORMAL" for o in orders)
                                if not mae_lado:
                                    try:
                                        orders.remove(hh)
                                    except Exception:
                                        pass
                # 1) ACTIVE: PnL + travao so com equilibrio
                for o in list(orders):
                    if o["tipo"] != "ACTIVE":
                        continue
                    qty = o.get("qty") or qty_para(price)
                    if o["lado"] == "LONG":
                        mov = price - o["ref"]
                    else:
                        mov = o["ref"] - price
                    o["pnl_bruto"] = r6(mov * qty)
                    fee_abrir = r6(o.get("fee_abrir", 0) or 0)
                    fee_fechar_est = calc_fee_est(qty, price, True)
                    o["fee_fechar"] = r6(fee_fechar_est)
                    o["pnl_liquido"] = r6(o["pnl_bruto"] - fee_abrir - fee_fechar_est)
                    o["falta_pts"] = r6(max(0, passo - mov))
                    limiar = r6(fee_total_est(qty, price) + MIN_LUCRO)
                    if o["pnl_bruto"] > limiar and not o.get("armado"):
                        o["armado"] = True
                        o["best"] = r6(price)
                        o["trava"] = "TRAVADO - equilibrio, 1 tick fecha com lucro"
                        log("TRAVADO " + o["lado"] + " bruto " + str(o["pnl_bruto"]) + " limiar " + str(limiar) + " best " + str(r6(price)))
                    if o.get("armado"):
                        if o["lado"] == "LONG":
                            if o.get("best") is None or price > o["best"]:
                                o["best"] = r6(price)
                        else:
                            if o.get("best") is None or price < o["best"]:
                                o["best"] = r6(price)
                        if o["lado"] == "LONG":
                            recuo = r6(o["best"] - price)
                        else:
                            recuo = r6(price - o["best"])
                        o["trava"] = "TRAVADO - recuo " + str(r6(recuo)) + " / 1 tick " + str(tick) + " - fecha com lucro"
                        if recuo >= tick:
                            lado_f = o["lado"]
                            id_f = o.get("id")
                            papel_f = o.get("papel")
                            res = close_active(o, price)
                            if res == "FANTASMA":
                                try:
                                    orders.remove(o)
                                except Exception:
                                    pass
                            elif res == "NEGATIVO":
                                o["armado"] = False
                                o["trava"] = "FECHO SEM LUCRO BLOQUEADO - mantem, espera voltar"
                            elif res not in (None, "AGUARDAR"):
                                try:
                                    orders.remove(o)
                                except Exception:
                                    pass
                                log("FECHOU COM LUCRO " + lado_f + " papel " + str(papel_f) + " liquido " + str(res))
                                # Se fechou NORMAL, SO morre hedge com mother_id == id da mae que fechou. Hedge da outra mae FICA.
                                # Se fechou HEDGE, a mae NORMAL continua viva, sem hedge viva, na proxima vez que sangrar 60 nasce outra hedge. SEMPRE.
                                if papel_f == "NORMAL":
                                    for hh in list(orders):
                                        if hh.get("papel") == "HEDGE" and hh.get("mother_id") == id_f:
                                            try:
                                                orders.remove(hh)
                                                log("HEDGE MORREU - sua mae " + lado_f + " " + str(id_f) + " fechou, outra mae fica")
                                            except Exception:
                                                pass
                                if not tem_ativa(lado_f) and not tem_pendente(lado_f):
                                    if lado_f == "LONG":
                                        orders.append(mk_virtual("LONG", r6(price + passo), qty_para(price), "NORMAL"))
                                    else:
                                        orders.append(mk_virtual("SHORT", r6(price - passo), qty_para(price), "NORMAL"))
                # 2) LONG SO DESCE, NUNCA SOBE. SHORT SO SOBE, NUNCA DESCE. HEDGE SEGUE PRECO SO PARA UM LADO, SO 60 DO NASCIMENTO, DEPOIS FIXA.
                for vir in list(orders):
                    if vir["tipo"] != "PENDING":
                        continue
                    if vir.get("papel") == "HEDGE":
                        birth = vir.get("hedge_birth_ref")
                        if birth is None:
                            birth = vir["ref"]
                            vir["hedge_birth_ref"] = r6(birth)
                        if vir["lado"] == "LONG":
                            novo = r6(price + passo)
                            min_ref = r6(birth - MAX_SEGUIR_HEDGE)
                            # LONG HEDGE: SO DESCE, e no maximo 60 do nascimento. Se novo menor que ref e maior ou igual ao minimo, desce. Se menor que minimo, fixa no minimo.
                            if novo < vir["ref"]:
                                if novo < min_ref:
                                    novo = min_ref
                                vir["ref"] = novo
                                vir["entrada"] = novo
                        else:
                            novo = r6(price - passo)
                            max_ref = r6(birth + MAX_SEGUIR_HEDGE)
                            # SHORT HEDGE: SO SOBE, e no maximo 60 do nascimento. Se novo maior que ref e menor ou igual ao maximo, sobe. Se maior que maximo, fixa no maximo.
                            if novo > vir["ref"]:
                                if novo > max_ref:
                                    novo = max_ref
                                vir["ref"] = novo
                                vir["entrada"] = novo
                        vir["alvo"] = r6(vir["ref"] + passo) if vir["lado"] == "LONG" else r6(vir["ref"] - passo)
                        vir["trava"] = "HEDGE SEMPRE - mae " + str(vir.get("mother_ref")) + " - segue PRECO so para um lado, so 60 do nascimento, depois fixa, lucra no caminho de volta"
                    else:
                        if vir["lado"] == "LONG":
                            novo = r6(price + passo)
                            if novo < vir["ref"]:
                                vir["ref"] = novo
                                vir["entrada"] = novo
                            vir["alvo"] = r6(vir["ref"] + passo)
                        else:
                            novo = r6(price - passo)
                            if novo > vir["ref"]:
                                vir["ref"] = novo
                                vir["entrada"] = novo
                            vir["alvo"] = r6(vir["ref"] - passo)
                        vir["trava"] = "VIRTUAL - " + str(vir.get("papel", "NORMAL")) + ", segue PRECO, para se reverter - LONG so desce, SHORT so sobe"
                    vir["falta_pts"] = r6(abs(vir["ref"] - price))
                # 3) HEDGE SEMPRE: SEM FLAG PERMANENTE. A cada ciclo: mae NORMAL sangra 60+ E NAO HA HEDGE VIVA PARA ESTA MAE = NASCE AGORA. Pode ser 2a, 3a, 4a vez, mas nunca 2 ao mesmo tempo. Ordena por quem sangrou mais primeiro.
                maes = []
                for mae in list(orders):
                    if mae["tipo"] != "ACTIVE":
                        continue
                    if mae.get("papel") != "NORMAL":
                        continue
                    if mae.get("pnl_bruto", 0) >= 0:
                        continue
                    if mae["lado"] == "LONG":
                        dist = r6(mae["ref"] - price)
                    else:
                        dist = r6(price - mae["ref"])
                    if dist >= DIST_HEDGE:
                        # JA HA HEDGE VIVA PARA ESTA MAE? Se sim, nao nasce outra agora. Se nao ha, nasce agora, SEMPRE.
                        if hedge_viva_para_mae(mae.get("id")):
                            continue
                        maes.append((dist, mae))
                maes.sort(key=lambda x: x[0], reverse=True)
                for dist, mae in maes:
                    if len(orders) >= MAX_TOTAL:
                        continue
                    # Dupla verificacao: outra mae pode ter criado hedge neste mesmo ciclo para esta mae? Nao, mother_id e unico.
                    if hedge_viva_para_mae(mae.get("id")):
                        continue
                    qty_m = mae.get("qty") or qty_para(price)
                    if mae["lado"] == "LONG":
                        ref_h = r6(price + passo)
                    else:
                        ref_h = r6(price - passo)
                    nova = mk_virtual(mae["lado"], ref_h, qty_m, "HEDGE", mother_id=mae.get("id"), mother_ref=mae.get("ref"))
                    nova["hedge_birth_ref"] = r6(ref_h)
                    nova["hedge_birth_price"] = r6(price)
                    orders.append(nova)
                    log("HEDGE SEMPRE CRIADO " + mae["lado"] + " mae " + str(mae.get("id")) + " ref mae " + str(mae.get("ref")) + " distancia " + str(dist) + " a 60+, hedge ref " + str(ref_h) + " = preco +/- 40, MESMO LADO, segue preco so 60, lucra no caminho de volta. Se esta hedge morrer e mae continuar a sangrar, nasce outra.")
                # 4) ATIVACAO: NORMAL por toque + direcao, max 2 ativas. HEDGE por toque NO CAMINHO DE VOLTA, pode virar 3a ativa.
                for o in list(orders):
                    if o["tipo"] != "PENDING":
                        continue
                    if o.get("papel") == "HEDGE":
                        mae_ok = any(x["tipo"] == "ACTIVE" and x.get("id") == o.get("mother_id") and x.get("papel") == "NORMAL" for x in orders)
                        if not mae_ok:
                            continue
                        actives_now = [x for x in orders if x["tipo"] == "ACTIVE"]
                        if len(actives_now) >= MAX_ACTIVE_COM_HEDGE:
                            continue
                        if o["lado"] == "LONG":
                            if price >= o["ref"] and a_subir:
                                ativar_virtual(o, price)
                                break
                        else:
                            if price <= o["ref"] and a_descer:
                                ativar_virtual(o, price)
                                break
                actives_now = [o for o in orders if o["tipo"] == "ACTIVE"]
                if len(actives_now) < MAX_ACTIVE_NORMAL:
                    for o in list(orders):
                        if o["tipo"] != "PENDING":
                            continue
                        if o.get("papel") == "HEDGE":
                            continue
                        toca = (o["lado"] == "LONG" and price >= o["ref"]) or (o["lado"] == "SHORT" and price <= o["ref"])
                        if not toca:
                            continue
                        if a_descer and o["lado"] == "LONG":
                            continue
                        if a_subir and o["lado"] == "SHORT":
                            continue
                        ativar_virtual(o, price)
                        break
                # 5) SO 2 BASE: garante 2 SEM criar pendente do mesmo lado da ativa. So cria SE NAO houver ativa NEM pendente desse lado. Hedge nao conta como pendente normal.
                for lado in ["LONG", "SHORT"]:
                    if tem_ativa(lado):
                        continue
                    if tem_pendente(lado):
                        continue
                    if len(orders) >= MAX_TOTAL:
                        continue
                    if lado == "LONG":
                        orders.append(mk_virtual("LONG", r6(price + passo), qty_para(price), "NORMAL"))
                    else:
                        orders.append(mk_virtual("SHORT", r6(price - passo), qty_para(price), "NORMAL"))
                for o in orders:
                    if o["tipo"] == "PENDING":
                        o["falta_pts"] = r6(abs(o["ref"] - price))
                vivo = r6(sum(o.get("pnl_liquido", 0) for o in orders if o["tipo"] == "ACTIVE"))
                state["pnl_vivo"] = r6(vivo)
                state["saldo_op"] = r6(state.get("saldo_op_inicio", 0) + state.get("pnl_liquido_acum", 0) + vivo)
                save(state)
        except Exception as e:
            print("loop", e)
            log("LOOP " + str(e))
        time.sleep(0.2)
threading.Thread(target=bot_loop, daemon=True).start()
HTML = '''
<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ND-SCALPING</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f2f2;color:#111;font-family:Arial,sans-serif;padding-bottom:90px}.top{background:#fff;padding:10px 12px;position:sticky;top:0;border-bottom:1px solid #ddd}.top b{color:#111;font-size:22px}.small{color:#666;font-size:12px}.card{background:#fff;margin:10px;border-radius:10px;padding:12px;border:1px solid #e5e5e5}.green{color:#0a8a3a}.red{color:#d32f2f}.big{font-size:24px;font-weight:bold}.grid{display:flex;gap:8px}.box{flex:1;border-radius:8px;padding:8px;background:#f8f8f8}.short{border-left:4px solid #d32f2f}.long{border-left:4px solid #0a8a3a}.refbar{background:#fff3cd;color:#111;text-align:center;padding:6px;border-radius:6px;font-weight:bold;margin:8px 0;border:1px solid #eee}.ord{border-bottom:1px solid #eee;padding:6px 0;font-size:13px}.btn{width:100%;padding:14px;border:0;border-radius:8px;font-weight:bold;font-size:16px;cursor:pointer}.btn-start{background:#0a8a3a;color:#fff}.btn-stop{background:#d32f2f;color:#fff}.btn-save{background:#1976d2;color:#fff;padding:12px}.inp{width:100%;padding:10px;border-radius:6px;border:1px solid #ccc;background:#fff;color:#111;margin:4px 0 10px}label{font-size:13px;color:#333}.tabs{position:fixed;bottom:0;left:0;right:0;display:flex;background:#fff;border-top:1px solid #ddd}.tabs button{flex:1;padding:14px;background:none;border:0;color:#888;font-weight:bold}.tabs button.on{color:#0a8a3a}.hidden{display:none}.histline{border-bottom:1px solid #eee;padding:6px 0;font-size:12px}.erro{color:#d32f2f;font-size:13px;font-weight:bold;background:#ffe5e5;border:1px solid #f5b5b5;border-radius:6px;padding:8px;margin-top:8px}.vivo{font-size:12px;font-weight:bold}
</style></head><body>
<div class="top"><b>ND-SCALPING</b> <span id="topConta"></span> <span id="topCorr" class="small"></span> <span id="vivoDot" class="vivo"></span></div>
<div id="tab-dash">
<div class="card"><div class="small">Preco da corretora - Bybit - vivo sozinho, sem refresh</div><div class="big" id="precoTxt">--</div><div class="small" id="ultLeitura">Ultima leitura: --</div><div class="small">Saldo da conta - USDT Total Bybit (Equity)</div><div class="big" id="saldoConta">--</div><div class="small">Em operacao</div><div class="big" id="saldoOp">--</div><div class="small">PnL vivo</div><div class="big" id="pnlVivo">--</div><div class="small">Lucro obtido na operacao</div><div class="big" id="lucroObtido">--</div><div id="erroBox"></div></div>
<div class="card"><button id="mainBtn" class="btn btn-start" onclick="toggle()">INICIAR BOT</button></div>
<div class="card"><b>ORDENS - HEDGE SEMPRE - NASCE SEMPRE QUE MAE SANGRA 60 SEM HEDGE VIVA</b><div class="refbar" id="refbar">Ref: --</div><div class="grid"><div class="box short"><b>SHORT</b><div id="shorts"></div></div><div class="box long"><b>LONG</b><div id="longs"></div></div></div></div>
</div>
<div id="tab-merc" class="hidden"><div class="card"><b>MERCADO - Bybit - ACTIVE = fixa, VIRTUAL = pendente, HEDGE = por mae, sempre</b><div id="merc"></div><canvas id="chart" width="340" height="180" style="width:100%;background:#fff;border:1px solid #eee;border-radius:8px"></canvas><div id="contagem" class="small"></div></div></div>
<div id="tab-hist" class="hidden"><div class="card"><b>HISTORICO</b><div id="histResumo"></div><div id="hist"></div></div></div>
<div id="tab-aj" class="hidden"><div class="card"><b>AJUSTES</b>
<label>CONTA</label><select class="inp" id="f_conta_tipo"><option value="PAPEL">PAPEL</option><option value="REAL">REAL - Bybit</option></select>
<label>MOEDA - 25</label><select class="inp" id="f_moeda"></select>
<label>SALDO DA OPERACAO (USDT)</label><input class="inp" id="f_saldo_op">
<label>MARGEM POR ORDEM</label><input class="inp" id="f_margem">
<label>ALAVANCAGEM - so informativa, poe a mao na Bybit. BTC 50x, XRP 5x</label><input class="inp" id="f_alav">
<label>PASSO - distancia normal - BTC 40 | XRP 0.0020 - NAO PODE SER 0</label><input class="inp" id="f_passo">
<label>QUANTIDADE POR ORDEM - BTC 0.001 | XRP 1 - NAO PODE SER 0</label><input class="inp" id="f_qty">
<label>LUCRO POR OPERACAO</label><input class="inp" id="f_lucro">
<button class="btn btn-save" onclick="salvar()">GUARDAR</button></div></div>
<div class="tabs"><button onclick="tab('dash',this)" class="on">Dashboard</button><button onclick="tab('merc',this)">Mercado</button><button onclick="tab('hist',this)">Historico</button><button onclick="tab('aj',this)">Ajustes</button></div>
<script>
let S={}; let ajPreenchido=false; let MOEDAS=["BTC","ETH","SOL","XRP","DOGE","BNB","ADA","AVAX","LINK","DOT","LTC","TRX","NEAR","ARB","OP","SUI","APT","PEPE","SHIB","TON","POL","ATOM","ETC","FIL","INJ"];
function tab(n,el){['dash','merc','hist','aj'].forEach(x=>document.getElementById('tab-'+x).classList.toggle('hidden',x!==n));document.querySelectorAll('.tabs button').forEach(b=>b.classList.remove('on'));el.classList.add('on')}
function f6(v){let n=parseFloat(v||0);return (n>=0?'+':'')+n.toFixed(6)}
function drawChart(){let c=document.getElementById('chart'); if(!c) return; let ctx=c.getContext('2d'); ctx.clearRect(0,0,c.width,c.height); let hist=S.price_hist||[]; if(hist.length<2) return; let all=[...hist, ...(S.orders||[]).map(o=>o.ref), S.price||0]; let mn=Math.min(...all); let mx=Math.max(...all); if(mx===mn) mx=mn+1; let Y=p=>c.height-((p-mn)/(mx-mn))*(c.height-20)-10; ctx.beginPath(); ctx.strokeStyle='#111'; ctx.lineWidth=1.5; hist.forEach((p,i)=>{let x=i/(hist.length-1)*c.width; if(i===0) ctx.moveTo(x,Y(p)); else ctx.lineTo(x,Y(p))}); ctx.stroke(); let ords=S.orders||[]; let perto = ords.length===2 && Math.abs(ords[0].ref-ords[1].ref) < ((mx-mn)*0.08); (ords).forEach(o=>{let y=Y(o.ref); ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(c.width,y); ctx.strokeStyle=o.lado==='LONG'?'#0a8a3a':'#d32f2f'; ctx.lineWidth=1.5; ctx.setLineDash([6,4]); ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle=o.lado==='LONG'?'#0a8a3a':'#d32f2f'; ctx.font='bold 11px Arial'; let txt=o.lado+' '+parseFloat(o.ref||0).toFixed(4)+' ['+o.tipo+'] '+(o.papel||'')+(o.papel==='HEDGE'?' mae '+String(o.mother_ref||'' ):''); let ty; if(perto){ ty = o.lado==='LONG' ? y+13 : y-5; if(ty> c.height-4) ty=y-5; if(ty<11) ty=y+13; } else { if(o.lado==='LONG'){ ty = (y-5 < 11) ? y+13 : y-5; } else { ty = (y+13 > c.height-4) ? y-5 : y+13; } } ctx.fillText(txt, 4, ty);});}
function ordHtml(o){return '<div class="ord"><b>'+o.lado+' - '+o.tipo+'</b> '+(o.tipo==='PENDING'?'<b>(VIRTUAL '+(o.papel||'')+')</b>':'<b>(FIXA - ACTIVE)</b>')+' '+(o.papel==='HEDGE'?'<b>HEDGE SEMPRE - mae '+parseFloat(o.mother_ref||0).toFixed(4)+' - segue preco so 60, lucra no caminho de volta</b>':'')+'<br>Qty '+parseFloat(o.qty||0)+' | '+parseFloat(o.ref||0).toFixed(6)+'<br>Lucro agora '+f6(o.pnl_liquido)+' - Bruto '+f6(o.pnl_bruto)+'<br>Falta '+parseFloat(o.falta_pts||0).toFixed(6)+' - '+(o.trava||'')+'</div>';}
async function load(){try{let r=await fetch('/api/state?t='+Date.now(),{cache:'no-store'});S=await r.json();}catch(e){document.getElementById('vivoDot').textContent=' ● SEM LIGACAO';document.getElementById('vivoDot').style.color='#d32f2f';return}document.getElementById('topConta').textContent=S.settings.conta;document.getElementById('topCorr').textContent='Bybit - '+S.settings.moeda+' - '+S.execucao;document.getElementById('vivoDot').textContent=' ● VIVO '+ (S.last_update||'');document.getElementById('vivoDot').style.color='#0a8a3a';document.getElementById('precoTxt').textContent=parseFloat(S.price||0).toFixed(6);document.getElementById('ultLeitura').textContent='Ultima leitura: '+(S.last_update||'--')+' | Fonte: '+S.fonte;let st=document.getElementById('saldoConta');st.textContent=parseFloat(S.saldo_conta||0).toFixed(6);st.className='big '+(S.saldo_conta>=0?'green':'red');let so=document.getElementById('saldoOp');so.textContent=parseFloat(S.saldo_op||0).toFixed(6);so.className='big '+(S.saldo_op>=0?'green':'red');let pv=document.getElementById('pnlVivo');pv.textContent=f6(S.pnl_vivo);pv.className='big '+(S.pnl_vivo>=0?'green':'red');let lo=document.getElementById('lucroObtido');lo.textContent=f6(S.pnl_liquido_acum);lo.className='big '+(S.pnl_liquido_acum>=0?'green':'red');document.getElementById('erroBox').innerHTML=S.erro?'<div class="erro">ERRO: '+S.erro+'</div>':'';document.getElementById('refbar').textContent='Ref: '+parseFloat(S.ref||0).toFixed(6)+' | Passo Ajustes: '+(S.settings.passo||0)+' | Qty: '+(S.settings.qty||0);document.getElementById('merc').innerHTML='Preco: '+parseFloat(S.price||0).toFixed(6)+' | Ref: '+parseFloat(S.ref||0).toFixed(6)+' | Fonte: '+S.fonte+' | ACTIVE = fixa, VIRTUAL = pendente, HEDGE = por mae, sempre';document.getElementById('contagem').textContent=S.orders.length+' ordens - base 2, hedge por mae, sempre, max 4';let sh=S.orders.filter(o=>o.lado==='SHORT').map(o=>ordHtml(o)).join('')||'-';let lo2=S.orders.filter(o=>o.lado==='LONG').map(o=>ordHtml(o)).join('')||'-';document.getElementById('shorts').innerHTML=sh;document.getElementById('longs').innerHTML=lo2;let btn=document.getElementById('mainBtn');btn.textContent=S.running?'PARAR ROBO':'INICIAR BOT';btn.className='btn '+(S.running?'btn-stop':'btn-start'); let longs=S.history.filter(x=>x.lado==='LONG'); let shorts=S.history.filter(x=>x.lado==='SHORT'); let sumL=longs.reduce((a,x)=>a+parseFloat(x.pnl_liquido||0),0); let sumS=shorts.reduce((a,x)=>a+parseFloat(x.pnl_liquido||0),0); let tot=sumL+sumS; document.getElementById('histResumo').innerHTML='<div class="small">Lucro Total</div><div class="big '+(tot>=0?'green':'red')+'">'+(tot>=0?'+':'')+tot.toFixed(6)+'</div><div style="font-size:13px">Long: '+(sumL>=0?'+':'')+sumL.toFixed(6)+'<br><b>'+longs.length+'</b></div><div style="font-size:13px">Short: '+(sumS>=0?'+':'')+sumS.toFixed(6)+'<br><b>'+shorts.length+'</b></div>'; document.getElementById('hist').innerHTML=S.history.map(x=>'<div class="histline"><b>'+x.lado+'</b> Qty '+parseFloat(x.qty||0)+'<br>'+parseFloat(x.entrada||0).toFixed(6)+' -> '+parseFloat(x.saida||0).toFixed(6)+'<br>'+(x.hora_abrir||'--')+' -> '+(x.hora_fechar||'--')+'<br>Lucro '+f6(x.pnl_liquido)+'</div>').join(''); drawChart(); if(!ajPreenchido){ajPreenchido=true;let sel=document.getElementById('f_moeda'); sel.innerHTML=MOEDAS.map(m=>'<option value="'+m+'">'+m+'</option>').join(''); document.getElementById('f_conta_tipo').value=S.settings.conta;document.getElementById('f_moeda').value=S.settings.moeda;document.getElementById('f_saldo_op').value=S.settings.saldo_op;document.getElementById('f_margem').value=S.settings.margem;document.getElementById('f_alav').value=S.settings.alav;document.getElementById('f_passo').value=S.settings.passo;document.getElementById('f_qty').value=S.settings.qty;document.getElementById('f_lucro').value=S.settings.lucro_op;}}
async function toggle(){if(S.running){if(!confirm('PARAR = KILL: vai cancelar TODAS as limites e fechar TODAS as posicoes na Bybit. Confirmas?')) return; let r=await fetch('/api/toggle',{method:'POST'}); let d={}; try{d=await r.json();}catch(e){} if(!r.ok){alert('NAO PAROU - KILL incompleto: '+(d.erro||'erro')+' - Fecha manual na Bybit'); } ajPreenchido=false;load();return} if(!S.settings.passo || S.settings.passo<=0){alert('Define PASSO nos Ajustes antes de iniciar. BTC 40 | XRP 0.0020 - NAO PODE SER 0'); return} if(!S.settings.qty || S.settings.qty<=0){alert('Define QTY nos Ajustes antes de iniciar. BTC 0.001 | XRP 1 - NAO PODE SER 0'); return} if(S.settings.conta==='REAL'){if(!confirm('ATENCAO: Vais operar com DINHEIRO REAL na Bybit. O bot vai LIMPAR e arrancar limpo. Confirmas?')) return} let r=await fetch('/api/toggle',{method:'POST'}); let d={}; try{d=await r.json();}catch(e){} if(!r.ok){alert('NAO INICIOU: '+(d.erro||'erro desconhecido')); } ajPreenchido=false;load()}
async function salvar(){let b={conta:document.getElementById('f_conta_tipo').value,moeda:document.getElementById('f_moeda').value,saldo_op:parseFloat(document.getElementById('f_saldo_op').value),saldo_op_limite:parseFloat(document.getElementById('f_saldo_op').value),margem:parseFloat(document.getElementById('f_margem').value),alav:parseFloat(document.getElementById('f_alav').value),passo:parseFloat(document.getElementById('f_passo').value),qty:parseFloat(document.getElementById('f_qty').value),lucro_op:parseFloat(document.getElementById('f_lucro').value)};if(!b.passo || b.passo<=0){alert('PASSO NAO PODE SER 0 - BTC 40 | XRP 0.0020');return} if(!b.qty || b.qty<=0){alert('QTY NAO PODE SER 0 - BTC 0.001 | XRP 1');return}await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});alert('Guardado');ajPreenchido=false;load()}
setInterval(load,500);load();
</script></body></html>
'''
@app.route("/")
def index():
    return render_template_string(HTML)
@app.route("/api/state")
def api_state():
    s = dict(state)
    s["pnl_vivo"] = r6(sum(o.get("pnl_liquido", 0) for o in state["orders"] if o["tipo"] == "ACTIVE"))
    resp = make_response(jsonify(s))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp
@app.route("/api/toggle", methods=["POST"])
def toggle():
    if not state["running"]:
        if get_passo() <= 0:
            state["erro"] = "Define PASSO nos Ajustes - BTC 40 | XRP 0.0020 - NAO PODE SER 0"
            save(state)
            return jsonify({"ok": False,"erro": "Define PASSO nos Ajustes - NAO PODE SER 0"}), 400
        if qty_para(state["price"]) <= 0:
            state["erro"] = "Define QTY nos Ajustes - BTC 0.001 | XRP 1 - NAO PODE SER 0"
            save(state)
            return jsonify({"ok": False,"erro": "Define QTY nos Ajustes - NAO PODE SER 0"}), 400
        if state["settings"].get("conta") == "REAL":
            d, err = bybit_balance_real()
            if d is None:
                state["erro"] = "Sem leitura saldo Bybit: " + str(err)
                save(state)
                return jsonify({"ok": False,"erro": "Sem leitura saldo Bybit: " + str(err)}), 400
            if d <= 0:
                state["erro"] = "Saldo Bybit 0 - poe USDT no Unificado"
                save(state)
                return jsonify({"ok": False,"erro": "Saldo Bybit 0 - poe USDT no Unificado"}), 400
    state["running"] = not state["running"]
    if state["running"]:
        p, _ = bybit_price()
        if p <= 0:
            p = state["price"]
        if p <= 0:
            state["running"] = False
            state["erro"] = "Sem preco Bybit - nao iniciou"
            save(state)
            return jsonify({"ok": False,"erro": "Sem preco Bybit - nao iniciou"}), 400
        state["price"] = r6(p)
        state["prev_price"] = r6(p)
        state["ref"] = r6(p)
        if state["settings"].get("conta") == "PAPEL":
            state["saldo_op_inicio"] = r6(state["settings"]["saldo_op"])
            state["saldo_op"] = r6(state["settings"]["saldo_op"])
            state["saldo_op_simulado"] = r6(state["settings"]["saldo_op"])
        else:
            real, _ = bybit_balance_real()
            limite = float(state["settings"].get("saldo_op_limite") or 0.0)
            if real is None:
                real = 0.0
            state["saldo_op_inicio"] = r6(min(r6(real), r6(limite)))
            state["saldo_op"] = state["saldo_op_inicio"]
        state["pnl_liquido_acum"] = 0.0
        state["pnl_bruto_acum"] = 0.0
        state["taxas_acum"] = 0.0
        state["erro"] = ""
        state["price_hist"] = [r6(p)]
        state["orders"] = build_2_virtual(state["ref"])
        state["history"] = []
        state["execucao"] = "PAPEL - Treino com Bybit Real" if state["settings"].get("conta") == "PAPEL" else "Bybit REAL"
    else:
        if state["settings"].get("conta") == "REAL":
            ok, msg = ex_kill()
            if not ok:
                state["erro"] = msg
                save(state)
                state["running"] = True
                return jsonify({"ok": False,"erro": msg}), 400
        state["orders"] = []
        state["ref"] = state["price"]
    save(state)
    return jsonify({"ok": True})
@app.route("/api/settings", methods=["POST"])
def settings():
    d = request.get_json(force=True)
    if d.get("conta"):
        if str(d["conta"]).upper().startswith("PAPEL"):
            d["conta"] = "PAPEL"
        else:
            d["conta"] = "REAL"
    if d.get("moeda") and d["moeda"] in MOEDAS:
        pass
    else:
        d.pop("moeda", None)
    if d.get("passo") is not None and float(d.get("passo") or 0) <= 0:
        return jsonify({"ok": False,"erro": "PASSO NAO PODE SER 0"}), 400
    if d.get("qty") is not None and float(d.get("qty") or 0) <= 0:
        return jsonify({"ok": False,"erro": "QTY NAO PODE SER 0"}), 400
    state["settings"].update(d)
    if state["settings"].get("conta") == "PAPEL":
        state["saldo_op_simulado"] = r6(d.get("saldo_op", state["saldo_op"]))
        state["saldo_op"] = state["saldo_op_simulado"]
        state["saldo_op_inicio"] = state["saldo_op"]
    save(state)
    return jsonify({"ok": True})
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
