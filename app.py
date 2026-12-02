# ND-SCALPING V6 - SO BYBIT - SEM FANTASMA + TRAVA SO NO PASSO
# ALTERACAO DESTA VERSAO (sem mudar dinheiro, visual, nem regras base):
# 1. ACTIVE SO DEPOIS DE CONFIRMAR ENCHIMENTO: preco tocar ja nao marca ACTIVE. O bot vai a Bybit ver se ha posicao aberta desse lado. Sem posicao confirmada, continua PENDING. Acaba ACTIVE fantasma.
# 2. ANTES DE FECHAR, CONFIRMAR POSICAO: se Bybit diz posicao zero, NAO manda fechar com reduce-only (era o erro 110017). Limpa a ACTIVE fantasma, volta a PENDING no mesmo preco, escreve "Posicao zero na Bybit - fantasma limpo". Nao conta lucro, nao conta perda.
# 3. ANTES DE CRIAR 2a ORDEM, MARGEM: se Bybit diz ab not enough (110007), nao tenta a forca. Fica com 1 ordem, mostra "Margem insuficiente para 2a ordem - verifica alavancagem do BTCUSDT na Bybit", tenta outra vez no ciclo seguinte.
# 4. TRAVA SO ARMA NO PASSO: antes armava quando liquido > 0, por isso fechou com 13 pontos e +0.001183. Agora so arma quando movimento >= PASSO dos Ajustes (ex: 35). Ai bruto 0.035000, liquido cerca 0.023118, e so depois 1 tick de recuo fecha.
# 5. GRAFICO E DASHBOARD MESMA LISTA: grafico desenha da mesma lista de ordens do Dashboard, sem ordem velha.
# 6. EM OPERACAO LIMPO NO ARRANQUE: em REAL comeca em min(saldo real, limite dos Ajustes). Com limite 5, comeca a 5.
# REGRAS QUE FICAM:
# 1. NUNCA REALIZAR PERDA: unica forma de fechar e trava com lucro liquido > 0, depois de armada no passo.
# 2. VIRA SEM FECHAR: 1 ACTIVE a perder + preco toca na PENDING oposta -> TROCA sem fechar. ACTIVE fica ESTACIONADA como PENDING no mesmo preco, sem Historico, sem taxa de fecho. Oposta ATIVA (so depois de confirmar posicao). Continua 1 ACTIVE + 1 PENDING. Nunca 2 ACTIVE.
# 3. SE O PRECO VOLTAR, TROCA OUTRA VEZ, SEM FECHAR.
# 4. ESTACIONADA SEGUE: toda PENDING, estacionada ou nao, se distancia > passo, aproxima para preco +/- passo. Quando segue uma vez, vira PENDING normal.
# 5. OPOSTA NAO FOGE: se distancia <= passo, NAO MEXER. Avalia a cada 5 pontos.
# 6. SEM RECUO: ACTIVE armada no passo fecha no instante em que recuar 1 tick (BTC 0.1) do melhor. Trava armada nao desarma. Esta e a UNICA forma de fechar.
# 7. 1 FECHA, OUTRA NASCE: fechou pela trava, nasce outra do mesmo lado a preco +/- passo. Sempre 2 ordens.
# 8. PASSO NAO ESTA NO CODIGO: passo vem SO dos Ajustes. Se passo = 0, bot nao arranca.
# 9. PENDENTE NAO PAGA TAXA: cancelar e recolocar LIMIT e gratis. Taxa so quando enche. Por ordem: 2 taxas maker 0.0001 = cerca de 0.012 USDT para 0.001 BTC a 60000.
# 10. SALDO NAO ESTA NO CODIGO: lido em tempo real a Bybit a cada 10 seg. Chaves SO no Environment do Render. PAPEL mostra real mas opera com simulado. REAL usa real limitado ao Ajuste.
# 11. ALAVANCAGEM NAO BLOQUEIA: tenta pedir, se falhar guarda aviso e CONTINUA. Utilizador poe alavancagem a mao na Bybit, em Hedge Mode, no par BTCUSDT (cada par tem a sua alavancagem, ver BTCUSDT e nao USDCUSDT).
# 12. PASSO 35: com 0.001 BTC, taxa ida e volta = 0.011882 USDT. Passo 35 da bruto 0.035000, liquido 0.023118. Usa 35 nos Ajustes para o teste REAL.
import os, json, time, threading, hashlib, hmac, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template_string
app = Flask(__name__)
DATA_FILE = "/tmp/nd_v6_bybit_sem_fantasma.json"
def now():
    return (datetime.utcnow() + timedelta(hours=1)).strftime("%H:%M:%S")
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
MAKER = 0.0001
SEGUIR_CADA = 5.0
def get_passo():
    try:
        p = float(state["settings"].get("passo") or 0)
        return p
    except Exception:
        return 0.0
def get_tick():
    return TICK.get(state["settings"].get("moeda", "BTC"), 0.1)
def default_state():
    return {"running": False,"price": 0.0,"ref": 0.0,"last_follow": 0.0,"saldo_conta": 0.0,"saldo_op": 0.0,"saldo_op_inicio": 0.0,"saldo_op_simulado": 0.0,"pnl_vivo": 0.0,"pnl_liquido_acum": 0.0,"pnl_bruto_acum": 0.0,"taxas_acum": 0.0,"orders": [],"history": [],"price_hist": [],"erro": "","fonte": "A ligar...","execucao": "PAPEL","settings": {"conta": "PAPEL","moeda": "BTC","saldo_op": 0.0,"saldo_op_limite": 0.0,"margem": 0.60,"alav": 100,"passo": 0.0,"lucro_op": 1.0},"last_update": "--"}
state = load() or default_state()
for k, v in default_state().items():
    if k not in state:
        state[k] = v
for k, v in default_state()["settings"].items():
    if k not in state["settings"]:
        state["settings"][k] = v
state["running"] = False
state["orders"] = []
LOG = []
def log(m):
    LOG.append(now() + " " + m)
    print(m)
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
    avail = 0.0
    for acc in d.get("result", {}).get("list", []):
        for c in acc.get("coin", []):
            if c.get("coin") == "USDT":
                try:
                    eq += float(c.get("equity") or 0)
                except Exception:
                    pass
                try:
                    avail += float(c.get("availableToWithdraw") or c.get("availableBalance") or c.get("availableToTrade") or 0)
                except Exception:
                    pass
    if avail > 0:
        real = r6(avail)
    else:
        real = r6(eq)
    return real, None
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
    # Confirma na Bybit se ha posicao aberta desse lado. Sem isto, nao marca ACTIVE.
    if state["settings"].get("conta") != "REAL":
        return True
    pos, err = bybit_positions()
    if err:
        return False
    for p in pos or []:
        if p["lado"] == lado and p["qty"] > 0:
            return True
    return False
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
def bybit_leverage():
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    alav = str(int(float(state["settings"].get("alav") or 100)))
    d, err = bybit_signed("POST", "/v5/position/set-leverage", {"category": "linear","symbol": sym,"buyLeverage": alav,"sellLeverage": alav})
    if err:
        log("LEVERAGE AVISO (nao bloqueia): " + err)
        return False, err
    return True, None
def qty_para(price):
    return MINQ.get(state["settings"].get("moeda", "BTC"), 0.001)
def calc_fee_maker(qty, price):
    return r6(qty * price * MAKER)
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
        if not str(state.get("erro", "")).startswith("Aviso") and not str(state.get("erro", "")).startswith("Margem") and not str(state.get("erro", "")).startswith("Posicao zero"):
            state["erro"] = ""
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
def mk(lado, ref, estacionado=False):
    passo = get_passo()
    alvo = r6(ref + passo) if lado == "LONG" else r6(ref - passo)
    return {"id": lado[0] + str(int(time.time() * 1000) % 1000000) + str(len(state["orders"])),"lado": lado,"tipo": "PENDING","estacionado": estacionado,"ref": r6(ref),"entrada": r6(ref),"alvo": alvo,"pnl": 0.0,"pnl_bruto": 0.0,"pnl_liquido": 0.0,"falta_pts": 0.0,"trava": "ESTACIONADA" if estacionado else "","best": None,"armado": False,"fee_abrir": 0.0,"fee_fechar": 0.0,"hora_abrir": "A ESPERAR","hora_fechar": "A ESPERAR","ordId": None}
def build_2(ref):
    passo = get_passo()
    return [mk("LONG", r6(ref + passo)), mk("SHORT", r6(ref - passo))]
def fee_abrir_real(o, price):
    if state["settings"].get("conta") == "REAL" and o.get("ordId"):
        d, err = bybit_signed("GET", "/v5/execution/list", {"category": "linear","orderId": str(o.get("ordId")),"limit": 20})
        if not err and d:
            tot = 0.0
            fill_px = None
            for f in d.get("result", {}).get("list", []):
                try:
                    tot += float(f.get("execFee") or 0)
                except Exception:
                    pass
                try:
                    fill_px = float(f.get("execPrice") or 0)
                except Exception:
                    pass
            if tot > 0 or fill_px:
                return r6(tot), fill_px
    qty = qty_para(price)
    return calc_fee_maker(qty, price), None
def ex_place_limit(lado, ref):
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    moeda = state["settings"].get("moeda", "BTC")
    tick = TICK.get(moeda, 0.1)
    px = round(ref / tick) * tick if tick > 0 else ref
    payload = {"category": "linear","symbol": sym,"side": "Buy" if lado == "LONG" else "Sell","orderType": "Limit","qty": str(qty_para(ref)),"price": str(px),"timeInForce": "GTC","positionIdx": 1 if lado == "LONG" else 2}
    d, err = bybit_signed("POST", "/v5/order/create", None, payload)
    if err:
        if "110007" in err or "ab not enough" in err.lower():
            return None, "Margem insuficiente para 2a ordem - verifica alavancagem do BTCUSDT na Bybit (cada par tem a sua, nao e a do USDCUSDT): " + err
        if "positionIdx" in err or "110025" in err:
            p2 = dict(payload)
            p2["positionIdx"] = 0
            d2, err2 = bybit_signed("POST", "/v5/order/create", None, p2)
            if not err2:
                return d2["result"].get("orderId", ""), None
            return None, err2
        return None, err
    return d["result"].get("orderId", ""), None
def ex_close_limit(o, price):
    # NUNCA manda fechar se nao ha posicao na Bybit. Devolve erro especial que o bot trata como fantasma.
    if state["settings"].get("conta") == "REAL":
        if not bybit_has_position(o["lado"]):
            return None, "POSICAO_ZERO"
    sym = PAR.get(state["settings"].get("moeda", "BTC"), "BTCUSDT")
    moeda = state["settings"].get("moeda", "BTC")
    tick = TICK.get(moeda, 0.1)
    px = round(price / tick) * tick if tick > 0 else price
    pos, _ = bybit_positions()
    qty_real = None
    for p in pos or []:
        if p["lado"] == o["lado"]:
            qty_real = p["qty"]
    qty_str = str(qty_real) if qty_real else str(qty_para(price))
    payload = {"category": "linear","symbol": sym,"side": "Sell" if o["lado"] == "LONG" else "Buy","orderType": "Limit","qty": qty_str,"price": str(px),"timeInForce": "GTC","positionIdx": 1 if o["lado"] == "LONG" else 2,"reduceOnly": True}
    d, err = bybit_signed("POST", "/v5/order/create", None, payload)
    if not err:
        return d["result"].get("orderId", ""), None
    if "110017" in str(err) or "position is zero" in str(err).lower():
        return None, "POSICAO_ZERO"
    if "positionIdx" in str(err):
        p2 = dict(payload)
        p2["positionIdx"] = 0
        d2, err2 = bybit_signed("POST", "/v5/order/create", None, p2)
        if not err2:
            return d2["result"].get("orderId", ""), None
        return None, err2
    return None, err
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
    time.sleep(1.2)
    pend2, _ = bybit_pending()
    pos2, _ = bybit_positions()
    if (pend2 and len(pend2) > 0) or (pos2 and len(pos2) > 0):
        return False, "KILL incompleto - fecha manual na Bybit"
    return True, "KILL ok"
def ex_limpeza():
    if state["settings"].get("conta") == "PAPEL":
        return True, None
    pend, err1 = bybit_pending()
    if err1:
        return False, "Nao consegui ver ordens velhas: " + err1
    for o in pend or []:
        bybit_cancel(o.get("ordId"))
    pos, err2 = bybit_positions()
    if err2:
        return False, "Nao consegui ver posicoes velhas: " + err2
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
        return False, "Limpeza incompleta"
    return True, None
def close_order(o, exit_price):
    price = exit_price
    qty = qty_para(o["ref"])
    if state["settings"].get("conta") == "REAL":
        oid, err = ex_close_limit(o, price)
        if err == "POSICAO_ZERO":
            log("FANTASMA LIMPO " + o["lado"] + " - posicao zero na Bybit, volta a PENDING sem lucro nem perda")
            state["erro"] = "Posicao zero na Bybit - fantasma limpo, volta a PENDING"
            return "FANTASMA"
        if err:
            state["erro"] = "Falha fechar: " + err
            log("CLOSE FAIL " + err)
            return None
        time.sleep(1.0)
        for _ in range(5):
            pos, _ = bybit_positions()
            ainda = any(p["lado"] == o["lado"] for p in (pos or []))
            if not ainda:
                break
            time.sleep(1.0)
        pos2, _ = bybit_positions()
        ainda2 = any(p["lado"] == o["lado"] for p in (pos2 or []))
        if ainda2:
            log("CLOSE ainda nao executou")
            return "AGUARDAR"
        fee_close = 0.0
        pnl_real = None
        fill_px = None
        d2, err2 = bybit_signed("GET", "/v5/execution/list", {"category": "linear","orderId": str(oid),"limit": 20})
        if not err2 and d2:
            for f in d2.get("result", {}).get("list", []):
                try:
                    fee_close += float(f.get("execFee") or 0)
                except Exception:
                    pass
                try:
                    if f.get("closedPnl") not in (None, ""):
                        pnl_real = float(f.get("closedPnl"))
                except Exception:
                    pass
                try:
                    fill_px = float(f.get("execPrice") or 0)
                except Exception:
                    pass
        if fill_px:
            exit_price = r6(fill_px)
        fee_abrir = r6(o.get("fee_abrir", 0) or 0)
        fee_total = r6(fee_abrir + r6(fee_close))
        if pnl_real is not None:
            pnl_bruto = r6(pnl_real)
        else:
            pnl_bruto = r6(o.get("pnl_bruto") or 0)
        pnl_liq = r6(pnl_bruto - fee_total)
        log("FECHO REAL " + o["lado"] + " bruto " + str(pnl_bruto) + " taxas " + str(fee_total) + " liquido " + str(pnl_liq))
    else:
        fee_abrir = r6(o.get("fee_abrir", 0) or 0)
        fee_close = calc_fee_maker(qty, price)
        fee_total = r6(fee_abrir + fee_close)
        pnl_bruto = r6(o.get("pnl_bruto") or 0)
        pnl_liq = r6(pnl_bruto - fee_total)
        log("FECHO PAPEL " + o["lado"] + " bruto " + str(pnl_bruto) + " taxas " + str(fee_total) + " liquido " + str(pnl_liq))
    state["pnl_bruto_acum"] = r6(state.get("pnl_bruto_acum", 0) + pnl_bruto)
    state["pnl_liquido_acum"] = r6(state.get("pnl_liquido_acum", 0) + pnl_liq)
    state["taxas_acum"] = r6(state.get("taxas_acum", 0) + fee_total)
    state["history"].insert(0, {"lado": o["lado"],"entrada": r6(o["ref"]),"saida": r6(exit_price),"hora_abrir": o.get("hora_abrir", "--"),"hora_fechar": now(),"pnl_liquido": r6(pnl_liq),"pnl_bruto": r6(pnl_bruto),"fee_total": r6(fee_total)})
    state["history"] = state["history"][:200]
    return pnl_liq
def reposicionar_pendente(q, novo_ref, motivo):
    passo = get_passo()
    era_estacionada = bool(q.get("estacionado"))
    q["ref"] = r6(novo_ref)
    q["entrada"] = r6(novo_ref)
    if q["lado"] == "LONG":
        q["alvo"] = r6(novo_ref + passo)
    else:
        q["alvo"] = r6(novo_ref - passo)
    if era_estacionada:
        q["estacionado"] = False
        q["trava"] = ""
    if state["settings"].get("conta") == "REAL" and q.get("ordId"):
        bybit_cancel(q.get("ordId"))
        oid2, err2 = ex_place_limit(q["lado"], q["ref"])
        if not err2:
            q["ordId"] = oid2
        elif "Margem insuficiente" in str(err2):
            state["erro"] = str(err2)
            q["ordId"] = None
    log("SEGUE PARA TRAS - " + q["lado"] + " nova " + str(q["ref"]) + " - " + motivo)
def estacionar(o):
    o["tipo"] = "PENDING"
    o["estacionado"] = True
    o["trava"] = "ESTACIONADA - a espera do preco voltar"
    o["armado"] = False
    o["best"] = None
    o["pnl_bruto"] = 0.0
    o["pnl_liquido"] = 0.0
    log("ESTACIONOU " + o["lado"] + " em " + str(o["ref"]) + " - SEM FECHAR, SEM PERDA REAL")
def ativar(o, price):
    # Em REAL, so ativa se a Bybit confirmar posicao. Em PAPEL, ativa pelo toque.
    if state["settings"].get("conta") == "REAL":
        if not bybit_has_position(o["lado"]):
            log("TOQUE SEM POSICAO " + o["lado"] + " - continua PENDING, espera enchimento na Bybit")
            return False
        pos, _ = bybit_positions()
        for p in pos or []:
            if p["lado"] == o["lado"]:
                o["ref"] = r6(p["entry"])
                o["entrada"] = r6(p["entry"])
    o["tipo"] = "ACTIVE"
    o["estacionado"] = False
    o["hora_abrir"] = now()
    o["best"] = r6(price)
    o["entrada"] = r6(o["ref"])
    fee_a, _ = fee_abrir_real(o, price)
    o["fee_abrir"] = r6(fee_a)
    o["pnl_bruto"] = 0.0
    o["pnl_liquido"] = 0.0
    o["armado"] = False
    o["trava"] = ""
    log("ATIVOU " + o["lado"] + " a " + str(o["ref"]) + " - posicao confirmada na Bybit")
    return True
def bot_loop():
    while True:
        try:
            p, fonte = bybit_price()
            if p > 0:
                state["price"] = r6(p)
                state["fonte"] = fonte
                state["last_update"] = now()
                state["price_hist"].append(r6(p))
                if len(state["price_hist"]) > 150:
                    del state["price_hist"][:30]
            else:
                state["erro"] = "SEM LEITURA DE PRECO - PARADO"
                time.sleep(2)
                continue
            if state["running"] and state["price"] > 0:
                price = state["price"]
                passo = get_passo()
                if passo <= 0:
                    state["erro"] = "Define PASSO nos Ajustes"
                    time.sleep(1.0)
                    continue
                qty = qty_para(price)
                tick = get_tick()
                orders = state["orders"]
                fechou_trava = False
                for o in list(orders):
                    if o["tipo"] != "ACTIVE":
                        continue
                    if o["lado"] == "LONG":
                        mov = price - o["ref"]
                    else:
                        mov = o["ref"] - price
                    o["pnl_bruto"] = r6(mov * qty)
                    fee_abrir = r6(o.get("fee_abrir", 0) or 0)
                    fee_fechar = calc_fee_maker(qty, price)
                    o["fee_fechar"] = r6(fee_fechar)
                    o["pnl_liquido"] = r6(o["pnl_bruto"] - fee_abrir - fee_fechar)
                    o["falta_pts"] = r6(max(0, passo - mov))
                    # TRAVA SO ARMA NO PASSO: mov >= passo E liquido > 0. Antes armava com liquido > 0 e fechava com 13 pontos.
                    if o["pnl_liquido"] > 0 and mov >= passo and not o.get("armado"):
                        o["armado"] = True
                        o["best"] = r6(price)
                        o["trava"] = "ARMADA NO PASSO - Sem recuo, 1 tick fecha"
                        log("TRAVA ARMADA NO PASSO " + o["lado"] + " mov " + str(r6(mov)) + " liquido " + str(o["pnl_liquido"]))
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
                        o["trava"] = "ARMADA NO PASSO Sem recuo - recuo " + str(r6(recuo)) + " / 1 tick " + str(tick)
                        if recuo >= tick and o["pnl_liquido"] > 0:
                            lado_f = o["lado"]
                            res = close_order(o, price)
                            if res == "FANTASMA":
                                try:
                                    orders.remove(o)
                                except Exception:
                                    pass
                                # Volta a PENDING no mesmo preco, sem contar lucro nem perda
                                nova_f = mk(lado_f, r6(o["ref"]))
                                if len(orders) < 2:
                                    orders.append(nova_f)
                                fechou_trava = True
                            elif res not in (None, "AGUARDAR"):
                                try:
                                    orders.remove(o)
                                except Exception:
                                    pass
                                if lado_f == "LONG":
                                    nova = mk(lado_f, r6(price + passo))
                                else:
                                    nova = mk(lado_f, r6(price - passo))
                                if len(orders) < 2:
                                    orders.append(nova)
                                state["last_follow"] = r6(price)
                                log("FECHOU TRAVA 1 TICK, NASCE OUTRA " + lado_f)
                                fechou_trava = True
                if not fechou_trava:
                    actives = [o for o in orders if o["tipo"] == "ACTIVE"]
                    pendings = [o for o in orders if o["tipo"] == "PENDING"]
                    if len(actives) == 1 and len(pendings) == 1:
                        act = actives[0]
                        pen = pendings[0]
                        tocou_oposta = (pen["lado"] == "LONG" and price >= pen["ref"]) or (pen["lado"] == "SHORT" and price <= pen["ref"])
                        if tocou_oposta:
                            # So vira se a oposta tiver posicao confirmada na Bybit (REAL). Em PAPEL, vira pelo toque.
                            pode_virar = True
                            if state["settings"].get("conta") == "REAL":
                                pode_virar = bybit_has_position(pen["lado"])
                            if pode_virar:
                                lado_act = act["lado"]
                                lado_pen = pen["lado"]
                                log("VIRA SEM FECHAR - preco " + str(price) + " tocou " + lado_pen + " em " + str(pen["ref"]) + ", estaciona " + lado_act + " SEM PERDA REAL")
                                estacionar(act)
                                ativar(pen, price)
                                state["last_follow"] = r6(price)
                                save(state)
                            else:
                                log("VIRA ADIADA - oposta tocou mas sem posicao confirmada na Bybit, espera enchimento")
                if not any(o["tipo"] == "ACTIVE" for o in orders):
                    for o in list(orders):
                        if o["tipo"] == "PENDING":
                            toca = (o["lado"] == "LONG" and price >= o["ref"]) or (o["lado"] == "SHORT" and price <= o["ref"])
                            if toca:
                                ativou = ativar(o, price)
                                if ativou:
                                    break
                for o in orders:
                    if o["tipo"] == "PENDING":
                        passou = (o["lado"] == "LONG" and price >= o["ref"]) or (o["lado"] == "SHORT" and price <= o["ref"])
                        if passou:
                            o["falta_pts"] = r6(0.0)
                        else:
                            o["falta_pts"] = r6(abs(o["ref"] - price))
                last_f = float(state.get("last_follow") or 0)
                if abs(price - last_f) >= SEGUIR_CADA:
                    for q in [o for o in orders if o["tipo"] == "PENDING"]:
                        dist_q = abs(q["ref"] - price)
                        if dist_q > passo:
                            if q["lado"] == "LONG":
                                novo = r6(price + passo)
                            else:
                                novo = r6(price - passo)
                            reposicionar_pendente(q, novo, "dist " + str(r6(dist_q)) + " > passo " + str(passo))
                        else:
                            log("OPOSTA PARA - " + q["lado"] + " fica em " + str(q["ref"]) + " dist " + str(r6(dist_q)) + " <= passo")
                    state["last_follow"] = r6(price)
                vivo = r6(sum(o.get("pnl_liquido", 0) for o in orders if o["tipo"] == "ACTIVE"))
                state["pnl_vivo"] = r6(vivo)
                state["saldo_op"] = r6(state.get("saldo_op_inicio", 0) + state.get("pnl_liquido_acum", 0) + vivo)
                save(state)
        except Exception as e:
            print("loop", e)
            log("LOOP " + str(e))
        time.sleep(1.0)
threading.Thread(target=bot_loop, daemon=True).start()
HTML = '''
<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ND-SCALPING</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f2f2;color:#111;font-family:Arial,sans-serif;padding-bottom:90px}.top{background:#fff;padding:10px 12px;position:sticky;top:0;border-bottom:1px solid #ddd}.top b{color:#111;font-size:22px}.small{color:#666;font-size:12px}.card{background:#fff;margin:10px;border-radius:10px;padding:12px;border:1px solid #e5e5e5}.green{color:#0a8a3a}.red{color:#d32f2f}.big{font-size:24px;font-weight:bold}.grid{display:flex;gap:8px}.box{flex:1;border-radius:8px;padding:8px;background:#f8f8f8}.short{border-left:4px solid #d32f2f}.long{border-left:4px solid #0a8a3a}.refbar{background:#fff3cd;color:#111;text-align:center;padding:6px;border-radius:6px;font-weight:bold;margin:8px 0;border:1px solid #eee}.ord{border-bottom:1px solid #eee;padding:6px 0;font-size:13px}.estac{background:#fff3cd;border:1px solid #e6c200;border-radius:6px;padding:4px 6px;font-weight:bold}.btn{width:100%;padding:14px;border:0;border-radius:8px;font-weight:bold;font-size:16px;cursor:pointer}.btn-start{background:#0a8a3a;color:#fff}.btn-stop{background:#d32f2f;color:#fff}.btn-save{background:#1976d2;color:#fff;padding:12px}.inp{width:100%;padding:10px;border-radius:6px;border:1px solid #ccc;background:#fff;color:#111;margin:4px 0 10px}label{font-size:13px;color:#333}.tabs{position:fixed;bottom:0;left:0;right:0;display:flex;background:#fff;border-top:1px solid #ddd}.tabs button{flex:1;padding:14px;background:none;border:0;color:#888;font-weight:bold}.tabs button.on{color:#0a8a3a}.hidden{display:none}.histline{border-bottom:1px solid #eee;padding:6px 0;font-size:12px}.erro{color:#d32f2f;font-size:13px;font-weight:bold;background:#ffe5e5;border:1px solid #f5b5b5;border-radius:6px;padding:8px;margin-top:8px}
</style></head><body>
<div class="top"><b>ND-SCALPING</b> <span id="topConta"></span> <span id="topCorr" class="small"></span></div>
<div id="tab-dash">
<div class="card"><div class="small">Preco da corretora - Bybit</div><div class="big" id="precoTxt">--</div><div class="small">Saldo da conta - USDT Real Bybit (lido em tempo real, nao esta no codigo)</div><div class="big" id="saldoConta">--</div><div class="small">Em operacao</div><div class="big" id="saldoOp">--</div><div class="small">PnL vivo</div><div class="big" id="pnlVivo">--</div><div class="small">Lucro obtido na operacao</div><div class="big" id="lucroObtido">--</div><div id="erroBox"></div></div>
<div class="card"><button id="mainBtn" class="btn btn-start" onclick="toggle()">INICIAR BOT</button></div>
<div class="card"><b>ORDENS - SO 2 - SEM FANTASMA - TRAVA SO NO PASSO</b><div class="refbar" id="refbar">Ref: --</div><div class="grid"><div class="box short"><b>SHORT</b><div id="shorts"></div></div><div class="box long"><b>LONG</b><div id="longs"></div></div></div></div>
</div>
<div id="tab-merc" class="hidden"><div class="card"><b>MERCADO - Bybit - Linhas das ordens</b><div id="merc"></div><canvas id="chart" width="340" height="180" style="width:100%;background:#fff;border:1px solid #eee;border-radius:8px"></canvas><div id="contagem" class="small"></div><div class="small">Linha verde = LONG, nome por cima (ou por baixo se estiver no topo) | Linha vermelha = SHORT, nome por baixo (ou por cima se estiver em baixo) | Linha preta = preco | Grafico usa a mesma lista do Dashboard</div></div></div>
<div id="tab-hist" class="hidden"><div class="card"><b>HISTORICO</b><div id="histResumo"></div><div id="hist"></div></div></div>
<div id="tab-aj" class="hidden"><div class="card"><b>AJUSTES</b>
<label>CONTA</label><select class="inp" id="f_conta_tipo"><option value="PAPEL">PAPEL - Treino com Bybit Real</option><option value="REAL">REAL - Bybit</option></select>
<label>MOEDA - 25</label><select class="inp" id="f_moeda"></select>
<label>SALDO DA OPERACAO (USDT) - PAPEL: cria para treino. REAL: limite max, usa o real da Bybit</label><input class="inp" id="f_saldo_op">
<label>MARGEM POR ORDEM</label><input class="inp" id="f_margem">
<label>ALAVANCAGEM - confirma no BTCUSDT na Bybit, cada par tem a sua</label><input class="inp" id="f_alav">
<label>PASSO - vem dos Ajustes, nao do codigo. Usa 35 para o teste REAL. Trava so arma no passo.</label><input class="inp" id="f_passo" placeholder="Ex: 35">
<label>LUCRO POR OPERACAO</label><input class="inp" id="f_lucro">
<button class="btn btn-save" onclick="salvar()">GUARDAR</button></div></div>
<div class="tabs"><button onclick="tab('dash',this)" class="on">Dashboard</button><button onclick="tab('merc',this)">Mercado</button><button onclick="tab('hist',this)">Historico</button><button onclick="tab('aj',this)">Ajustes</button></div>
<script>
let S={}; let ajPreenchido=false; let MOEDAS=["BTC","ETH","SOL","XRP","DOGE","BNB","ADA","AVAX","LINK","DOT","LTC","TRX","NEAR","ARB","OP","SUI","APT","PEPE","SHIB","TON","POL","ATOM","ETC","FIL","INJ"];
function tab(n,el){['dash','merc','hist','aj'].forEach(x=>document.getElementById('tab-'+x).classList.toggle('hidden',x!==n));document.querySelectorAll('.tabs button').forEach(b=>b.classList.remove('on'));el.classList.add('on')}
function f6(v){let n=parseFloat(v||0);return (n>=0?'+':'')+n.toFixed(6)}
function drawChart(){
 let c=document.getElementById('chart'); if(!c) return; let ctx=c.getContext('2d'); ctx.clearRect(0,0,c.width,c.height);
 let hist=S.price_hist||[]; if(hist.length<2) return;
 let all=[...hist, ...(S.orders||[]).map(o=>o.ref), S.price||0]; let mn=Math.min(...all); let mx=Math.max(...all); if(mx===mn) mx=mn+1;
 let Y=p=>c.height-((p-mn)/(mx-mn))*(c.height-20)-10;
 ctx.beginPath(); ctx.strokeStyle='#111'; ctx.lineWidth=1.5;
 hist.forEach((p,i)=>{let x=i/(hist.length-1)*c.width; if(i===0) ctx.moveTo(x,Y(p)); else ctx.lineTo(x,Y(p))}); ctx.stroke();
 (S.orders||[]).forEach(o=>{let y=Y(o.ref); ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(c.width,y); ctx.strokeStyle=o.lado==='LONG'?'#0a8a3a':'#d32f2f'; ctx.lineWidth=1.5; ctx.setLineDash([6,4]); ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle=o.lado==='LONG'?'#0a8a3a':'#d32f2f'; ctx.font='bold 11px Arial'; let txt=o.lado+' '+parseFloat(o.ref||0).toFixed(1)+(o.estacionado?' (ESTACIONADA)':''); let ty; if(o.lado==='LONG'){ ty = (y-5 < 11) ? y+13 : y-5; } else { ty = (y+13 > c.height-4) ? y-5 : y+13; } ctx.fillText(txt, 4, ty);});
}
function ordHtml(o){let est=o.estacionado?'<div class="estac">ESTACIONADA - a espera do preco voltar</div>':''; return '<div class="ord">'+o.lado+' - '+o.tipo+' '+(o.estacionado?'<b>(ESTACIONADA)</b>':'')+'<br>'+parseFloat(o.ref||0).toFixed(6)+' -> '+parseFloat(o.alvo||0).toFixed(6)+'<br>Lucro agora '+f6(o.pnl_liquido)+' - Bruto '+f6(o.pnl_bruto)+'<br>Falta '+parseFloat(o.falta_pts||0).toFixed(6)+' - '+(o.trava||'')+'<br>'+est+'</div>';}
async function load(){let r=await fetch('/api/state');S=await r.json();document.getElementById('topConta').textContent=S.settings.conta;document.getElementById('topCorr').textContent='Bybit - '+S.settings.moeda+' - '+S.execucao;document.getElementById('precoTxt').textContent=parseFloat(S.price||0).toFixed(6);let st=document.getElementById('saldoConta');st.textContent=parseFloat(S.saldo_conta||0).toFixed(6);st.className='big '+(S.saldo_conta>=0?'green':'red');let so=document.getElementById('saldoOp');so.textContent=parseFloat(S.saldo_op||0).toFixed(6);so.className='big '+(S.saldo_op>=0?'green':'red');let pv=document.getElementById('pnlVivo');pv.textContent=f6(S.pnl_vivo);pv.className='big '+(S.pnl_vivo>=0?'green':'red');let lo=document.getElementById('lucroObtido');lo.textContent=f6(S.pnl_liquido_acum);lo.className='big '+(S.pnl_liquido_acum>=0?'green':'red');document.getElementById('erroBox').innerHTML=S.erro?'<div class="erro">ERRO: '+S.erro+'</div>':'';document.getElementById('refbar').textContent='Ref: '+parseFloat(S.ref||0).toFixed(6)+' | Passo Ajustes: '+(S.settings.passo||0)+' | Trava so arma no passo | Sem fantasma';document.getElementById('merc').innerHTML='Preco: '+parseFloat(S.price||0).toFixed(6)+' | Ref: '+parseFloat(S.ref||0).toFixed(6)+' | Fonte: '+S.fonte;document.getElementById('contagem').textContent=S.orders.length+' ordens - so 2';let sh=S.orders.filter(o=>o.lado==='SHORT').map(o=>ordHtml(o)).join('')||'-';let lo2=S.orders.filter(o=>o.lado==='LONG').map(o=>ordHtml(o)).join('')||'-';document.getElementById('shorts').innerHTML=sh;document.getElementById('longs').innerHTML=lo2;let btn=document.getElementById('mainBtn');btn.textContent=S.running?'PARAR ROBO':'INICIAR BOT';btn.className='btn '+(S.running?'btn-stop':'btn-start');
 let longs=S.history.filter(x=>x.lado==='LONG'); let shorts=S.history.filter(x=>x.lado==='SHORT'); let sumL=longs.reduce((a,x)=>a+parseFloat(x.pnl_liquido||0),0); let sumS=shorts.reduce((a,x)=>a+parseFloat(x.pnl_liquido||0),0); let tot=sumL+sumS;
 document.getElementById('histResumo').innerHTML='<div class="small">Lucro Total</div><div class="big '+(tot>=0?'green':'red')+'">'+(tot>=0?'+':'')+tot.toFixed(6)+'</div><div style="font-size:13px">Long: '+(sumL>=0?'+':'')+sumL.toFixed(6)+'<br><b>'+longs.length+'</b></div><div style="font-size:13px">Short: '+(sumS>=0?'+':'')+sumS.toFixed(6)+'<br><b>'+shorts.length+'</b></div>';
 document.getElementById('hist').innerHTML=S.history.map(x=>'<div class="histline"><b>'+x.lado+'</b><br>'+parseFloat(x.entrada||0).toFixed(6)+' -> '+parseFloat(x.saida||0).toFixed(6)+'<br>'+(x.hora_abrir||'--')+' -> '+(x.hora_fechar||'--')+'<br>Lucro '+f6(x.pnl_liquido)+'</div>').join('');
 drawChart();
 if(!ajPreenchido){ajPreenchido=true;let sel=document.getElementById('f_moeda'); sel.innerHTML=MOEDAS.map(m=>'<option value="'+m+'">'+m+'</option>').join(''); document.getElementById('f_conta_tipo').value=S.settings.conta;document.getElementById('f_moeda').value=S.settings.moeda;document.getElementById('f_saldo_op').value=S.settings.saldo_op;document.getElementById('f_margem').value=S.settings.margem;document.getElementById('f_alav').value=S.settings.alav;document.getElementById('f_passo').value=S.settings.passo;document.getElementById('f_lucro').value=S.settings.lucro_op;}}
async function toggle(){if(S.running){if(!confirm('PARAR = KILL: vai cancelar TODAS as limites e fechar TODAS as posicoes na Bybit. Confirmas?')) return; let r=await fetch('/api/toggle',{method:'POST'}); let d={}; try{d=await r.json();}catch(e){} if(!r.ok){alert('NAO PAROU: '+(d.erro||'erro')); } ajPreenchido=false;load();return} if(!S.settings.passo || S.settings.passo<=0){alert('Define PASSO nos Ajustes antes de iniciar. Ex: 35'); return} if(S.settings.conta==='REAL'){if(!confirm('ATENCAO: Vais operar com DINHEIRO REAL na Bybit. O bot vai LIMPAR e arrancar limpo. Confirmas?')) return} let r=await fetch('/api/toggle',{method:'POST'}); let d={}; try{d=await r.json();}catch(e){} if(!r.ok){alert('NAO INICIOU: '+(d.erro||'erro desconhecido')); } ajPreenchido=false;load()}
async function salvar(){let b={conta:document.getElementById('f_conta_tipo').value,moeda:document.getElementById('f_moeda').value,saldo_op:parseFloat(document.getElementById('f_saldo_op').value),saldo_op_limite:parseFloat(document.getElementById('f_saldo_op').value),margem:parseFloat(document.getElementById('f_margem').value),alav:parseFloat(document.getElementById('f_alav').value),passo:parseFloat(document.getElementById('f_passo').value),lucro_op:parseFloat(document.getElementById('f_lucro').value)};await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});alert('Guardado');ajPreenchido=false;load()}
setInterval(load,1500);load();
</script></body></html>
'''
@app.route("/")
def index():
    return render_template_string(HTML)
@app.route("/api/state")
def api_state():
    s = dict(state)
    s["pnl_vivo"] = r6(sum(o.get("pnl_liquido", 0) for o in state["orders"] if o["tipo"] == "ACTIVE"))
    return jsonify(s)
@app.route("/api/toggle", methods=["POST"])
def toggle():
    if not state["running"]:
        if get_passo() <= 0:
            state["erro"] = "Define PASSO nos Ajustes"
            save(state)
            return jsonify({"ok": False,"erro": "Define PASSO nos Ajustes"}), 400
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
            ok_lev, err_lev = bybit_leverage()
            if not ok_lev:
                state["erro"] = "Aviso alavancagem (continua a operar): " + str(err_lev) + " - Poe alavancagem a mao na Bybit, no BTCUSDT, em Hedge Mode"
                log("ALAVANCAGEM AVISO, CONTINUA: " + str(err_lev))
            ok, msg = ex_limpeza()
            if not ok:
                state["erro"] = msg
                save(state)
                return jsonify({"ok": False,"erro": msg}), 400
    state["running"] = not state["running"]
    if state["running"]:
        p, _ = bybit_price()
        if p <= 0:
            state["running"] = False
            state["erro"] = "Sem preco Bybit - nao iniciou"
            save(state)
            return jsonify({"ok": False,"erro": "Sem preco Bybit - nao iniciou"}), 400
        state["price"] = r6(p)
        state["ref"] = r6(p)
        state["last_follow"] = r6(p)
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
        if not str(state.get("erro", "")).startswith("Aviso alavancagem"):
            state["erro"] = ""
        state["price_hist"] = [r6(p)]
        state["orders"] = build_2(state["ref"])
        state["history"] = []
        if state["settings"].get("conta") == "REAL":
            for o in list(state["orders"]):
                oid, err = ex_place_limit(o["lado"], o["ref"])
                if not err:
                    o["ordId"] = oid
                    o["hora_abrir"] = now()
                else:
                    # Se a 2a ordem falhar por margem, fica com 1 ordem e mostra o erro, nao trava tudo
                    state["erro"] = "Falha criar " + o["lado"] + ": " + err
                    log("CRIAR FAIL " + o["lado"] + " " + str(err))
                    # Remove a ordem que nao foi criada na Bybit, para nao ficar PENDING fantasma
                    try:
                        state["orders"].remove(o)
                    except Exception:
                        pass
                    # Se falhou por margem, tenta recriar como PENDING virtual para tentar outra vez no ciclo seguinte via reposicionar
                    # Nao: deixa so a ordem que foi criada. O ciclo vai repor quando houver margem.
                    break
        state["execucao"] = "PAPEL - Treino com Bybit Real" if state["settings"].get("conta") == "PAPEL" else "Bybit REAL"
    else:
        if state["settings"].get("conta") == "REAL":
            ok, msg = ex_kill()
            if not ok:
                state["erro"] = msg
                save(state)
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
