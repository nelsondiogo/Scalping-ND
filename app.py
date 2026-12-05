# ND-SCALPING V6 - app.py - um unico ficheiro
# Flask + ccxt + frontend no mesmo ficheiro. Pronto para o Render.
# Start command no Render: python app.py
# CORRECAO BYBIT - PORQUE NAO LIA O PRECO:
# 1. Antes so tentava ccxt. Se o ccxt falhasse a carregar mercados, ou se
#    faltasse a biblioteca no Render, o preco ficava a None para sempre.
# 2. Agora tenta PRIMEIRO a API publica REST da Bybit, sem chaves, sem ccxt:
#    GET https://api.bybit.com/v5/market/tickers?category=linear&symbol=BTCUSDT
#    e le result.list[0].lastPrice. Isto funciona mesmo sem BYBIT_API_KEY.
# 3. Se a REST falhar, tenta ccxt fetch_ticker(BTC/USDT:USDT).
# 4. Se as duas falharem, mantem o ultimo preco valido e mostra o erro em
#    /api/state (bybit_error) e no ecra. Nunca fica a 0 em silencio.
# 5. So 3 funcoes mexem nas ordens: nascer_atras, mover_pendentes, ativar_fechar.
# REGRAS:
# 1. Um so preco, lido 1 vez por volta, usado para tudo. Preco vivo mesmo parado, nunca 0.
#    Saldo real da Bybit. Em PAPEL, 1000 + P&L.
# 2. Grid sempre existe, flutuante, a volta do preco. LONG so acima, SHORT so abaixo.
#    Total por lado = PENDING + ACTIVE = Qtd por lado. Nunca duplicado, nunca mesmo preco, nunca se cruzam.
# 3. Distancia a passos, nunca ignorada. LONG e SHORT sempre a 1 passo entre si.
#    Preco sempre no intervalo entre LONG e SHORT. Se subir LONG lucra, se descer SHORT lucra.
#    A ordem que segue nunca fica a menos de 1 passo da oposta.
# 4. PENDING so para se o preco vier na sua direcao. Caso contrario segue, sem parar, ao passo.
#    Preco sobe: LONG para, SHORT segue para cima. Preco desce: SHORT para, LONG segue para baixo.
#    Preco ao meio: ficam paradas, a espera de ativar. Preco anda 1 passo, PENDING anda 1 passo.
# 5. Ativar e fechar por atravessamento. LONG: preco >= inicio ativa, preco >= fechamento fecha com lucro.
#    SHORT: preco <= inicio ativa, preco <= fechamento fecha com lucro. Fim de uma e principio da outra.
#    Ordem: 1) ler preco, 2) fechar depois ativar, 3) fechar e nascer substituta, 4) so depois mover pendentes.
#    Nunca duas ativas em simultaneo.
# 6. Quando uma fecha, nasce 1 atras da fila, a passo da ultima. So 1.
#    Se LONG fecha, SHORT pode assumir o lugar dela, porque o lugar ficou livre. E ao contrario.
# 7. Ativa que nao fecha fica parada a sangrar, sozinha. Nao move, nao fecha no negativo, nao arrasta a grid.
# 8. Taxas: ao ativar paga taxa, ja foi paga. Ao fechar paga taxa, fecha com lucro. Ponto.
#    Taxas Bybit futuros 0,02% maker, 0,055% taker. Em REAL le as taxas reais.
#    Ao ativar: taxa_abertura = preco_entrada * qty * taxa_maker.
#    Lucro vivo e trava: lucro_passos - taxa_fechamento, taxa_fechamento = preco_atual * qty * taxa_taker.
#    Nunca lucro - (abertura + fechamento). Ao fechar: deduct taxa_fechamento_real.
# 9. Trava: arma quando lucro >= 0. Passos a favor menos taxa de fechamento.
#    Assim que >= 0 arma na hora. Guarda melhor preco. Reverteu 1 tick do melhor, fecha a mercado.
#    No vai e vem fecha no primeiro recuo. Nao espera o alvo.
# 10. Ciclo infinito ate a meta. Depois FECHAR SO, espera ativas fechar, para sozinho.
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from flask import Flask, jsonify, render_template_string, request

try:
    import ccxt
except Exception:
    ccxt = None

app = Flask(__name__)
TICK = 0.1
_EXCHANGE = None
_FEES = {"maker": 0.0002, "taker": 0.00055, "at": 0.0}
_BALANCE = {"value": None, "at": 0.0}

state = {
    "running": False,
    "closing_only": False,
    "entry_price": None,
    "price": None,
    "preco_atual": None,
    "last_reference_price": None,
    "last_price_at": None,
    "price_source": "",
    "bybit_error": "",
    "message": "Pronto. Carrega INICIAR para construir o grid ao preco atual.",
    "settings": {"step": 40.0, "orders_per_side": 3, "qty": 0.001, "target_profit": 10.0, "leverage": 10, "mode": "PAPEL", "symbol": "BTC/USDT:USDT", "initial_paper_balance": 1000.0},
    "paper_balance": 1000.0,
    "realized_profit": 0.0,
    "live_profit": 0.0,
    "taxas_abertura_pagas": 0.0,
    "history": [],
    "orders": [],
    "price_history": [],
    "next_id": 0,
}
state_lock = threading.Lock()


def clean_float(v, fallback):
    try:
        n = float(v)
    except Exception:
        return fallback
    return n if math.isfinite(n) else fallback


def qtd_por_lado(v):
    # Qtd por lado so inteiro, min 1. Se vier 0.6, forca para 3.
    try:
        n = float(v)
    except Exception:
        return 3
    if not math.isfinite(n) or n < 1:
        return 3
    return int(n)


def normalize_settings(raw):
    raw = raw or {}
    s = dict(state["settings"])
    s["step"] = max(clean_float(raw.get("step"), s["step"]), 0.1)
    s["orders_per_side"] = qtd_por_lado(raw.get("orders_per_side", s["orders_per_side"]))
    s["qty"] = max(clean_float(raw.get("qty"), s["qty"]), 0.0)
    s["target_profit"] = max(clean_float(raw.get("target_profit"), s["target_profit"]), 0.0)
    s["leverage"] = max(int(clean_float(raw.get("leverage"), s["leverage"])), 1)
    modo = str(raw.get("mode", s["mode"])).upper()
    s["mode"] = modo if modo in ("PAPEL", "REAL", "TESTE") else "PAPEL"
    s["symbol"] = "BTC/USDT:USDT"
    return s


def has_keys():
    return bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))


def effective_mode():
    saved = state["settings"]["mode"]
    if saved == "REAL" and not has_keys():
        return "PAPEL"
    return saved


def mode_warning():
    if state["settings"]["mode"] == "REAL" and not has_keys():
        return "Modo guardado: REAL. Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render, a operar em PAPEL por seguranca."
    return ""


def get_exchange():
    global _EXCHANGE
    if _EXCHANGE is not None:
        return _EXCHANGE
    if ccxt is None:
        return None
    try:
        _EXCHANGE = ccxt.bybit({"apiKey": os.environ.get("BYBIT_API_KEY", ""), "secret": os.environ.get("BYBIT_API_SECRET", ""), "enableRateLimit": True, "options": {"defaultType": "swap"}})
        try:
            _EXCHANGE.load_markets()
        except Exception:
            pass
    except Exception as e:
        state["bybit_error"] = "ccxt: " + str(e)[:200]
        return None
    return _EXCHANGE


def fetch_bybit_rest():
    # API publica da Bybit. Sem chaves, sem ccxt. A forma mais fiavel de ler o preco.
    try:
        req = urllib.request.Request("https://api.bybit.com/v5/market/tickers?category=linear&symbol=BTCUSDT", headers={"User-Agent": "ND-SCALPING-V6"})
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        rows = (data.get("result") or {}).get("list") or []
        if rows:
            v = clean_float(rows[0].get("lastPrice"), 0.0)
            if v > 0:
                return v
    except Exception as e:
        state["bybit_error"] = "REST Bybit: " + str(e)[:200]
    return None


def fetch_bybit_ccxt():
    ex = get_exchange()
    if ex is None:
        return None
    try:
        t = ex.fetch_ticker(state["settings"]["symbol"])
        v = clean_float(t.get("last"), 0.0)
        if v > 0:
            return v
    except Exception as e:
        state["bybit_error"] = "ccxt ticker: " + str(e)[:200]
    return None


def get_price():
    # UMA leitura por volta: REST primeiro, ccxt depois, ultimo valido se falharem.
    v = fetch_bybit_rest()
    if v:
        state["price_source"] = "Bybit REST"
        state["bybit_error"] = ""
        return v
    v = fetch_bybit_ccxt()
    if v:
        state["price_source"] = "Bybit ccxt"
        state["bybit_error"] = ""
        return v
    state["price_source"] = "ultimo preco valido"
    return state["price"]


def current_fees():
    if effective_mode() != "REAL":
        return 0.0002, 0.00055
    if time.time() - _FEES["at"] >= 60.0:
        ex = get_exchange()
        if ex is not None:
            try:
                d = ex.fetch_trading_fee(state["settings"]["symbol"])
                if clean_float(d.get("maker"), 0) > 0:
                    _FEES["maker"] = clean_float(d.get("maker"), _FEES["maker"])
                if clean_float(d.get("taker"), 0) > 0:
                    _FEES["taker"] = clean_float(d.get("taker"), _FEES["taker"])
                _FEES["at"] = time.time()
            except Exception:
                pass
    return _FEES["maker"], _FEES["taker"]


def round_price(p):
    return round(round(float(p) / TICK) * TICK, 1)


def lucro_passos(entry, preco, lado, qty):
    return (preco - entry) * qty if lado == "LONG" else (entry - preco) * qty


def taxa_fechamento(preco, qty):
    _m, taker = current_fees()
    return abs(preco) * qty * taker


def net_profit(entry, preco, lado, qty):
    # Lucro vivo / trava = lucro_passos - taxa_fechamento. Nunca - (abertura + fechamento).
    return lucro_passos(entry, preco, lado, qty) - taxa_fechamento(preco, qty)


def preco_da(o):
    return o["entry"] if o["status"] == "ACTIVE" and o.get("entry") is not None else o["price"]


def existe(lado, preco):
    for o in state["orders"]:
        if o["side"] == lado and round_price(preco_da(o)) == round_price(preco):
            return True
    return False


def existe_oposto(lado, preco):
    oposto = "SHORT" if lado == "LONG" else "LONG"
    for o in state["orders"]:
        if o["side"] == oposto and round_price(preco_da(o)) == round_price(preco):
            return True
    return False


def afasta(lado, preco):
    # Se o oposto ou o proprio lado ja esta la, afasta 1 passo. Nunca mesmo preco, nunca cruza.
    passo = state["settings"]["step"]
    novo = round_price(preco)
    for _ in range(20):
        if not existe(lado, novo) and not existe_oposto(lado, novo):
            return novo
        novo = round_price(novo + passo) if lado == "LONG" else round_price(novo - passo)
    return novo


def nova_pendente(lado, preco):
    state["next_id"] += 1
    state["orders"].append({"id": state["next_id"], "side": lado, "price": round_price(preco), "qty": state["settings"]["qty"], "status": "PENDING", "entry": None, "trailing_armed": False, "best_price": None, "target_price": None, "trailing_price": None, "taxa_abertura": 0.0, "taxa_abertura_paga": False})


def nascer_atras(lado):
    # Nasce 1 atras da fila, a passo da ultima. So 1. So se total < Qtd por lado.
    s = state["settings"]
    rows = [o for o in state["orders"] if o["side"] == lado]
    if len(rows) >= s["orders_per_side"]:
        return
    if not rows:
        base = state["entry_price"] if state["entry_price"] is not None else state["price"]
        if base is None:
            return
        nova_pendente(lado, afasta(lado, base + s["step"] if lado == "LONG" else base - s["step"]))
        return
    ultimo = max(preco_da(o) for o in rows) if lado == "LONG" else min(preco_da(o) for o in rows)
    nova_pendente(lado, afasta(lado, ultimo + s["step"] if lado == "LONG" else ultimo - s["step"]))


def mover_pendentes(preco):
    # PENDING so para se o preco vier na sua direcao, caso contrario segue, sem parar, ao passo.
    # Recalcula o lado que SEGUE a partir de preco_atual, a cada volta, independente da ACTIVE.
    # ACTIVE fica fixa sozinha, PENDING flutua. Nunca prender PENDING a ACTIVE.
    # Nunca bloquear mover quando ha 2 ACTIVEs: primeiro fecha-se a que esta em lucro
    # em ativar_fechar(), depois move-se. Aqui nao ha nenhum return por causa de ACTIVE.
    # Preco sobe: LONG para (fica a espera de ativar), SHORT segue para cima.
    # Preco desce: SHORT para, LONG segue para baixo.
    # Preco ao meio / andou menos de 1 passo: ficam paradas, a espera de ativar.
    if preco is None:
        return
    passo = state["settings"]["step"]
    if passo <= 0:
        return
    ref = state["last_reference_price"]
    if ref is None:
        state["last_reference_price"] = round_price(preco)
        return
    diff = preco - ref
    if abs(diff) < passo:
        return
    if diff > 0:
        lado = "SHORT"
        state["last_reference_price"] = round_price(ref + passo)
        # SHORT segue para cima: fica a preco - passo, preco - 2*passo, ...
        alvos = [round_price(preco - passo * (i + 1)) for i in range(state["settings"]["orders_per_side"])]
    else:
        lado = "LONG"
        state["last_reference_price"] = round_price(ref - passo)
        # LONG segue para baixo: fica a preco + passo, preco + 2*passo, ...
        alvos = [round_price(preco + passo * (i + 1)) for i in range(state["settings"]["orders_per_side"])]
    pend = [o for o in state["orders"] if o["side"] == lado and o["status"] == "PENDING"]
    pend.sort(key=lambda o: o["price"] if lado == "LONG" else -o["price"])
    for i, o in enumerate(pend):
        if i >= len(alvos):
            break
        novo = alvos[i]
        # Nunca a menos de 1 passo da oposta, nunca no mesmo preco.
        for _ in range(20):
            if not existe(lado, novo) or round_price(preco_da(o)) == novo:
                if not existe_oposto(lado, novo):
                    break
            novo = round_price(novo - passo) if lado == "SHORT" else round_price(novo + passo)
        o["price"] = novo


def fechar_ativa(o, preco, motivo):
    # Ao fechar paga taxa, fecha com lucro. Ponto. taxa_fechamento_real ja esta dentro de net_profit().
    lucro = net_profit(o["entry"], preco, o["side"], o["qty"])
    taxa_fecho = taxa_fechamento(preco, o["qty"])
    alvo = round_price(o["entry"] + state["settings"]["step"]) if o["side"] == "LONG" else round_price(o["entry"] - state["settings"]["step"])
    trava = o.get("trailing_price")
    state["orders"] = [x for x in state["orders"] if x["id"] != o["id"]]
    state["realized_profit"] = round(state["realized_profit"] + lucro, 6)
    if effective_mode() in ("PAPEL", "TESTE"):
        state["paper_balance"] = round(state["settings"]["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
    state["history"].insert(0, {"id": o["id"], "side": o["side"], "entry": o["entry"], "exit": round_price(preco), "qty": o["qty"], "profit": round(lucro, 6), "taxa_abertura": round(o.get("taxa_abertura", 0.0), 6), "taxa_fechamento": round(taxa_fecho, 6), "target": alvo, "trailing": trava, "reason": motivo, "closed_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())})
    state["message"] = o["side"] + " fechada a mercado: " + motivo
    nascer_atras(o["side"])


def ativar_fechar(preco):
    # Primeiro fecha, depois ativa, na mesma volta, com o mesmo preco. Repete ate estabilizar.
    # Se ha 2 ACTIVEs (caso antigo), fecha primeiro a que esta em lucro, depois move-se.
    s = state["settings"]
    for _ in range(10):
        mudou = False
        # 1) FECHAR por trava.
        for o in list(state["orders"]):
            if o["status"] != "ACTIVE" or o.get("entry") is None:
                continue
            lucro = net_profit(o["entry"], preco, o["side"], o["qty"])
            alvo = round_price(o["entry"] + s["step"]) if o["side"] == "LONG" else round_price(o["entry"] - s["step"])
            o["target_price"] = alvo
            if lucro >= 0:
                o["trailing_armed"] = True
                o["best_price"] = preco if o.get("best_price") is None else (max(o["best_price"], preco) if o["side"] == "LONG" else min(o["best_price"], preco))
            trava = None
            if o["trailing_armed"] and o.get("best_price") is not None:
                trava = round_price(o["best_price"] - TICK) if o["side"] == "LONG" else round_price(o["best_price"] + TICK)
                o["trailing_price"] = trava
            deve = trava is not None and lucro > 0 and ((o["side"] == "LONG" and preco <= trava) or (o["side"] == "SHORT" and preco >= trava))
            if not deve:
                continue
            if effective_mode() == "REAL":
                ex = get_exchange()
                ok = False
                if ex is not None:
                    try:
                        ex.create_market_order(s["symbol"], "sell" if o["side"] == "LONG" else "buy", o["qty"], {"reduceOnly": True})
                        ok = True
                    except Exception:
                        ok = False
                if not ok:
                    continue
            fechar_ativa(o, preco, "Trava")
            mudou = True
            break
        if mudou:
            continue
        # 2) ATIVAR por atravessamento. Nunca duas ativas em simultaneo.
        if not state["closing_only"] and not any(x["status"] == "ACTIVE" for x in state["orders"]):
            for lado in ("LONG", "SHORT"):
                pend = [x for x in state["orders"] if x["side"] == lado and x["status"] == "PENDING"]
                if not pend:
                    continue
                pend.sort(key=lambda x: x["price"] if lado == "LONG" else -x["price"])
                perto = pend[0]
                atravessou = preco >= perto["price"] if lado == "LONG" else preco <= perto["price"]
                if not atravessou:
                    continue
                if effective_mode() == "REAL":
                    ex = get_exchange()
                    ok = False
                    if ex is not None:
                        try:
                            ex.create_limit_order(s["symbol"], "buy" if lado == "LONG" else "sell", perto["qty"], round_price(perto["price"]), {"timeInForce": "IOC", "reduceOnly": False})
                            ok = True
                        except Exception:
                            ok = False
                    if not ok:
                        continue
                perto["status"] = "ACTIVE"
                perto["entry"] = perto["price"]
                perto["best_price"] = perto["price"]
                maker, _t = current_fees()
                perto["taxa_abertura"] = abs(perto["entry"]) * perto["qty"] * maker
                perto["taxa_abertura_paga"] = True
                if effective_mode() in ("PAPEL", "TESTE"):
                    state["taxas_abertura_pagas"] = round(state["taxas_abertura_pagas"] + perto["taxa_abertura"], 6)
                    state["paper_balance"] = round(s["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
                mudou = True
                break
        if not mudou:
            return


def engine_tick():
    with state_lock:
        # 1) Ler preco UMA vez. Mesmo parado, tenta sempre. Nunca 0.
        preco = get_price()
        if preco is None:
            return
        state["price"] = preco
        state["preco_atual"] = preco
        state["last_price_at"] = time.strftime("%H:%M:%S", time.localtime())
        state["price_history"].append({"t": state["last_price_at"], "price": preco})
        state["price_history"] = state["price_history"][-240:]
        vivo = 0.0
        for o in state["orders"]:
            if o["status"] == "ACTIVE" and o.get("entry") is not None:
                vivo += net_profit(o["entry"], preco, o["side"], o["qty"])
        state["live_profit"] = round(vivo, 6)
        if not state["running"]:
            return
        # 2) Fechar depois ativar. 3) Fechar e nascer substituta (dentro de fechar_ativa).
        ativar_fechar(preco)
        # 4) So depois mover pendentes. Se closing_only, nao move nem ativa: so fecha.
        if not state["closing_only"]:
            mover_pendentes(preco)
        # Teto: nunca mais que Qtd por lado, contando PENDING + ACTIVE.
        for lado in ("LONG", "SHORT"):
            while len([x for x in state["orders"] if x["side"] == lado]) > state["settings"]["orders_per_side"]:
                pend = [x for x in state["orders"] if x["side"] == lado and x["status"] == "PENDING"]
                if not pend:
                    break
                longe = max(pend, key=lambda x: x["price"]) if lado == "LONG" else min(pend, key=lambda x: x["price"])
                state["orders"] = [x for x in state["orders"] if x["id"] != longe["id"]]
        vivo = 0.0
        for o in state["orders"]:
            if o["status"] == "ACTIVE" and o.get("entry") is not None:
                vivo += net_profit(o["entry"], preco, o["side"], o["qty"])
        state["live_profit"] = round(vivo, 6)
        total = state["realized_profit"] + state["live_profit"] - state["taxas_abertura_pagas"]
        if total >= state["settings"]["target_profit"] and state["settings"]["target_profit"] > 0 and not state["closing_only"]:
            state["closing_only"] = True
            state["message"] = "Meta atingida. Modo FECHAR SO: nao abre mais, nao ativa mais."
        if state["closing_only"] and not any(o["status"] == "ACTIVE" for o in state["orders"]):
            state["running"] = False
            state["closing_only"] = False
            state["message"] = "Meta atingida. Ciclo parado sozinho."


def engine_loop():
    while True:
        try:
            engine_tick()
        except Exception:
            pass
        time.sleep(1.0)


def public_state():
    s = state["settings"]
    if effective_mode() == "REAL":
        saldo = state["paper_balance"]
        if time.time() - _BALANCE["at"] >= 5.0:
            ex = get_exchange()
            if ex is not None:
                try:
                    b = ex.fetch_balance()
                    saldo = float((b.get("USDT") or {}).get("free") or 0)
                    _BALANCE["value"] = saldo
                    _BALANCE["at"] = time.time()
                except Exception:
                    pass
        if _BALANCE["value"] is not None:
            saldo = _BALANCE["value"]
    else:
        saldo = round(s["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
    total = round(state["realized_profit"] + state["live_profit"] - state["taxas_abertura_pagas"], 6)
    maker, taker = current_fees()
    return {"running": state["running"], "closing_only": state["closing_only"], "price": state["price"], "preco_atual": state["price"], "entry_price": state["entry_price"], "last_reference_price": state["last_reference_price"], "reference_price": state["price"], "last_price_at": state["last_price_at"], "price_source": state["price_source"], "bybit_error": state["bybit_error"], "bybit_ok": state["price"] is not None, "message": state["message"], "settings": s, "saved_mode": s["mode"], "effective_mode": effective_mode(), "mode_warning": mode_warning(), "maker_fee": maker, "taker_fee": taker, "balance": saldo, "realized_profit": state["realized_profit"], "live_profit": state["live_profit"], "taxas_abertura_pagas": state["taxas_abertura_pagas"], "total_profit": total, "orders": state["orders"], "open": [o for o in state["orders"] if o["status"] == "ACTIVE"], "history": state["history"], "price_history": state["price_history"]}


@app.route("/")
def index():
    return render_template_string(PAGE)


@app.route("/api/state")
def api_state():
    r = jsonify(public_state())
    r.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return r


@app.route("/api/start", methods=["POST"])
def api_start():
    with state_lock:
        if state["running"]:
            return jsonify({"ok": True, "message": "Ja esta a operar."})
        preco = None
        for _ in range(3):
            preco = get_price()
            if preco is not None and preco > 0:
                break
            time.sleep(1.0)
        if preco is None or preco <= 0:
            return jsonify({"ok": False, "message": "Sem preco da Bybit. Verifica a net / Render. Erro: " + (state["bybit_error"] or "sem resposta"), "bybit_error": state["bybit_error"]}), 503
        s = state["settings"]
        if effective_mode() == "REAL":
            ex = get_exchange()
            if ex is not None:
                try:
                    try:
                        ex.set_position_mode(True, s["symbol"])
                    except Exception:
                        pass
                    try:
                        ex.set_leverage(s["leverage"], s["symbol"])
                    except Exception:
                        pass
                    ex.cancel_all_orders(s["symbol"])
                except Exception:
                    pass
        state["entry_price"] = preco
        state["price"] = preco
        state["preco_atual"] = preco
        state["last_reference_price"] = preco
        state["orders"] = []
        for i in range(1, s["orders_per_side"] + 1):
            state["next_id"] += 1
            state["orders"].append({"id": state["next_id"], "side": "LONG", "price": round_price(preco + s["step"] * i), "qty": s["qty"], "status": "PENDING", "entry": None, "trailing_armed": False, "best_price": None, "target_price": None, "trailing_price": None, "taxa_abertura": 0.0, "taxa_abertura_paga": False})
            state["next_id"] += 1
            state["orders"].append({"id": state["next_id"], "side": "SHORT", "price": round_price(preco - s["step"] * i), "qty": s["qty"], "status": "PENDING", "entry": None, "trailing_armed": False, "best_price": None, "target_price": None, "trailing_price": None, "taxa_abertura": 0.0, "taxa_abertura_paga": False})
        state["history"] = []
        state["realized_profit"] = 0.0
        state["live_profit"] = 0.0
        state["taxas_abertura_pagas"] = 0.0
        state["paper_balance"] = s["initial_paper_balance"]
        state["running"] = True
        state["closing_only"] = False
        state["message"] = "Grid construido a entrada = preco atual. A operar."
        return jsonify({"ok": True, "message": state["message"]})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    with state_lock:
        state["running"] = False
        state["closing_only"] = False
        state["message"] = "Parado. Ativas na Bybit ficam como estao."
        return jsonify({"ok": True, "message": "Parado."})


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        with state_lock:
            merged = dict(state["settings"])
            merged.update(data)
            state["settings"] = normalize_settings(merged)
            return jsonify({"ok": True, "settings": state["settings"], "saved_mode": state["settings"]["mode"], "effective_mode": effective_mode(), "mode_warning": mode_warning()})
    return jsonify({"settings": state["settings"], "saved_mode": state["settings"]["mode"], "effective_mode": effective_mode(), "mode_warning": mode_warning()})


PAGE = r"""
<!doctype html>
<html lang="pt">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ND-SCALPING V6</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #0a0a0a; color: #fff; font-family: Arial, sans-serif; }
  header { background: #0a0a0a; border-bottom: 1px solid #262626; padding: 16px 18px 12px; display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; position: sticky; top: 0; z-index: 10; }
  h1 { margin: 0; font-size: 26px; color: #00e676; letter-spacing: .02em; }
  .pills { display: flex; gap: 8px; flex-wrap: wrap; }
  .pill { border: 1px solid #333; border-radius: 999px; padding: 7px 12px; font-size: 13px; font-weight: 800; color: #e5e5e5; background: #141414; }
  .status { display: flex; gap: 18px; flex-wrap: wrap; padding: 12px 18px; border-bottom: 1px solid #262626; font-size: 14px; color: #cfcfcf; background: #0a0a0a; }
  .status b { color: #fff; }
  .status .live { font-weight: 800; }
  main { max-width: 1180px; margin: 0 auto; padding: 16px 18px 110px; }
  .tabs { position: fixed; left: 0; right: 0; bottom: 0; display: flex; gap: 6px; padding: 10px 12px calc(10px + env(safe-area-inset-bottom)); background: #0a0a0a; border-top: 1px solid #262626; z-index: 20; }
  .tab { border: 1px solid #2a2a2a; background: #141414; color: #cfcfcf; padding: 13px 10px; border-radius: 12px; cursor: pointer; font-weight: 800; flex: 1; font-size: 14px; }
  .tab.active { background: #00e676; color: #000; border-color: #00e676; }
  .panel { display: none; }
  .panel.active { display: block; }
  .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
  .card { background: #141414; border: 1px solid #262626; border-radius: 16px; padding: 16px; }
  .warning { background: #2a2100; border: 1px solid #f2d49b; color: #ffe08a; padding: 10px 14px; border-radius: 12px; margin-bottom: 14px; font-weight: 700; }
  .warning:empty { display: none; }
  .label { color: #a8adb4; font-size: 13px; }
  .big { font-size: 30px; font-weight: 800; margin-top: 6px; overflow-wrap: anywhere; }
  .positive { color: #00e676; }
  .negative { color: #ff5252; }
  .actions { display: flex; gap: 10px; margin: 16px 0; }
  button { border: 0; border-radius: 12px; padding: 13px 18px; font-weight: 800; cursor: pointer; }
  .bigbtn { width: 100%; min-height: 72px; font-size: 22px; letter-spacing: .06em; }
  .start { background: #00e676; color: #000; }
  .stop { background: #ff1744; color: #fff; }
  .save { background: #00e676; color: #000; width: 100%; min-height: 54px; font-size: 17px; }
  canvas { width: 100%; height: 380px; background: #0f0f0f; border: 1px solid #262626; border-radius: 16px; }
  .market { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 14px; }
  .market h2 { margin-top: 0; }
  .short h2 { color: #ff5252; }
  .long h2 { color: #00e676; }
  .order { display: flex; justify-content: space-between; gap: 10px; padding: 12px 0; border-bottom: 1px solid #262626; overflow-wrap: anywhere; }
  .order small { color: #a8adb4; }
  .order .profit { font-weight: 800; white-space: nowrap; }
  .refbar { background: #ffd600; color: #000; border-radius: 10px; padding: 10px 12px; font-weight: 900; display: flex; justify-content: space-between; gap: 10px; margin: 6px 0; overflow-wrap: anywhere; }
  .histrow { padding: 12px 0; border-bottom: 1px solid #262626; overflow-wrap: anywhere; }
  .histrow small { color: #a8adb4; }
  .field { display: grid; gap: 6px; margin-bottom: 12px; }
  .field label { font-weight: 700; }
  input, select { padding: 12px; border: 1px solid #333; border-radius: 10px; font-size: 16px; width: 100%; background: #0a0a0a; color: #fff; }
  .message { background: #141414; border: 1px solid #262626; padding: 12px 14px; border-radius: 12px; margin-bottom: 14px; color: #e5e5e5; overflow-wrap: anywhere; }
  @media (max-width: 700px) { .grid { grid-template-columns: 1fr; } .market { grid-template-columns: 1fr; } .big { font-size: 26px; } }
</style>
</head>
<body>
<header><h1>ND-SCALPING</h1><div class="pills"><span class="pill" id="pillMode">Modo: PAPEL</span><span class="pill">Exchange: Bybit</span><span class="pill">BTC</span></div></header>
<div class="status" id="statusLine">A ligar ao preco vivo...</div>
<main>
  <div class="message" id="message">Pronto.</div>
  <div class="warning" id="modeWarning"></div>
  <div class="warning" id="bybitError"></div>
  <div class="tabs">
    <button class="tab active" data-tab="dashboard">Dashboard</button>
    <button class="tab" data-tab="mercado">Mercado</button>
    <button class="tab" data-tab="historico">Historico</button>
    <button class="tab" data-tab="ajustes">Ajustes</button>
  </div>
  <section class="panel active" id="panel-dashboard">
    <div class="actions"><button class="bigbtn start" id="mainBtn" onclick="toggleBot()">INICIAR BOT</button></div>
    <div class="grid">
      <div class="card"><div class="label">Saldo</div><div class="big" id="balance">--</div></div>
      <div class="card"><div class="label">Lucro total</div><div class="big" id="totalProfit">--</div></div>
      <div class="card"><div class="label">Preco vivo</div><div class="big" id="livePrice">--</div><div class="label" id="priceSource"></div></div>
      <div class="card"><div class="label">Lucro obtido</div><div class="big" id="realized">--</div></div>
      <div class="card"><div class="label">Lucro vivo</div><div class="big" id="liveProfit">--</div></div>
      <div class="card"><div class="label">Modo</div><div class="big" id="modeLabel">PAPEL</div><div class="label" id="savedModeLabel"></div></div>
    </div>
    <h2>GRID</h2>
    <div class="card" id="gridList">Sem ordens. Carrega INICIAR BOT.</div>
    <h2>Abertas</h2>
    <div class="card" id="openList">Sem ordens ACTIVE.</div>
  </section>
  <section class="panel" id="panel-mercado">
    <canvas id="chart" width="1100" height="380"></canvas>
    <div class="market">
      <div class="card short"><h2>SHORT &#9660;</h2><div id="shortList"></div></div>
      <div class="card long"><h2>LONG &#9650;</h2><div id="longList"></div></div>
    </div>
  </section>
  <section class="panel" id="panel-historico">
    <div class="card">
      <div class="field"><label>Filtrar por dia</label><input type="date" id="filterDay"></div>
      <div class="field"><label>Filtrar por mes</label><input type="month" id="filterMonth"></div>
      <div id="historyTotals"></div>
      <div id="historyRows"></div>
    </div>
  </section>
  <section class="panel" id="panel-ajustes">
    <div class="card">
      <div class="field"><label>Passo</label><input id="setStep" type="number" step="any"></div>
      <div class="field"><label>Qtd por lado</label><input id="setCount" type="number" step="1" min="1"></div>
      <div class="field"><label>Qty</label><input id="setQty" type="number" step="any"></div>
      <div class="field"><label>Lucro meta (USDT)</label><input id="setTarget" type="number" step="any"></div>
      <div class="field"><label>Leverage</label><input id="setLeverage" type="number" step="1"></div>
      <div class="field"><label>Modo</label><select id="setMode"><option value="PAPEL">PAPEL</option><option value="REAL">REAL</option><option value="TESTE">TESTE</option></select></div>
      <div class="label" id="saveResult"></div>
      <button class="save" onclick="saveSettings()">Guardar Ajustes</button>
    </div>
  </section>
</main>
<script>
let current = null;
function money(v) { return Number(v || 0).toFixed(2) + " USDT"; }
function fmt(v) { return Number(v || 0).toFixed(2); }
function profitClass(v) { return Number(v) < 0 ? "negative" : "positive"; }
function showTab(name) {
  document.querySelectorAll(".tab").forEach(function(b) { b.classList.toggle("active", b.dataset.tab === name); });
  document.querySelectorAll(".panel").forEach(function(p) { p.classList.toggle("active", p.id === "panel-" + name); });
  if (name === "mercado") drawChart();
}
document.querySelectorAll(".tab").forEach(function(b) { b.addEventListener("click", function() { showTab(b.dataset.tab); }); });
async function loadState() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    current = await r.json();
    render();
  } catch (e) {}
}
function render() {
  if (!current) return;
  current.price = current.preco_atual != null ? current.preco_atual : current.price;
  document.getElementById("message").textContent = current.message || "";
  var liveCls = profitClass(current.live_profit);
  document.getElementById("statusLine").innerHTML = "<span>Hora: <b>" + (current.last_price_at || "--") + "</b></span><span>Preco: <b>" + fmt(current.price) + "</b></span><span>Conta: <b>" + money(current.balance) + "</b></span><span>Operacao: <b>" + (current.running ? "A operar" : "Parado") + (current.closing_only ? " - FECHAR SO" : "") + "</b></span><span>P&amp;L vivo: <b class='live " + liveCls + "'>" + money(current.live_profit) + "</b></span><span>Fonte: <b>" + (current.price_source || "--") + "</b></span>";
  document.getElementById("pillMode").textContent = "Modo: " + (current.effective_mode || current.settings.mode);
  var btn = document.getElementById("mainBtn");
  if (btn) { btn.textContent = current.running ? "PARAR ROBO" : "INICIAR BOT"; btn.className = "bigbtn " + (current.running ? "stop" : "start"); }
  document.getElementById("balance").textContent = money(current.balance);
  document.getElementById("balance").className = "big " + (Number(current.balance) < 0 ? "negative" : "");
  document.getElementById("totalProfit").textContent = money(current.total_profit);
  document.getElementById("totalProfit").className = "big " + (Number(current.total_profit) < 0 ? "negative" : "positive");
  document.getElementById("livePrice").textContent = current.price ? Number(current.price).toFixed(2) : "--";
  document.getElementById("priceSource").textContent = "Fonte: " + (current.price_source || "--");
  document.getElementById("realized").textContent = money(current.realized_profit);
  document.getElementById("realized").className = "big " + profitClass(current.realized_profit);
  document.getElementById("liveProfit").textContent = money(current.live_profit);
  document.getElementById("liveProfit").className = "big " + profitClass(current.live_profit);
  document.getElementById("modeLabel").textContent = current.effective_mode || current.settings.mode;
  document.getElementById("savedModeLabel").textContent = "Guardado: " + (current.saved_mode || current.settings.mode);
  document.getElementById("modeWarning").textContent = current.mode_warning || "";
  document.getElementById("bybitError").textContent = current.bybit_error ? ("Sem leitura Bybit: " + current.bybit_error + " - a tentar outra vez a cada segundo.") : "";
  document.getElementById("openList").innerHTML = current.open.length ? current.open.map(function(o) { var t = o.side === "LONG" ? Number(o.entry) + Number(current.settings.step) : Number(o.entry) - Number(current.settings.step); return "<div class=order><span>" + o.side + " · " + o.status + "</span><span>" + fmt(o.entry) + " &#8594; " + fmt(t) + "</span><span class='profit " + profitClass(netLive(o)) + "'>" + money(netLive(o)) + "</span></div>"; }).join("") : "Sem ordens ACTIVE.";
  renderGrid();
  document.getElementById("longList").innerHTML = listSide("LONG");
  document.getElementById("shortList").innerHTML = listSide("SHORT");
  fillSettings();
  renderHistory();
  drawChart();
}
function netLive(o) {
  if (o.status !== "ACTIVE" || o.entry === null || !current) return 0;
  var p = Number(current.price || 0);
  var gross = o.side === "LONG" ? (p - Number(o.entry)) * Number(o.qty) : (Number(o.entry) - p) * Number(o.qty);
  var taxaFechamento = Math.abs(p) * Number(o.qty) * Number(current.taker_fee || 0.00055);
  return gross - taxaFechamento;
}
function orderRow(o) {
  var base = o.status === "ACTIVE" ? Number(o.entry) : Number(o.price);
  var target = o.side === "LONG" ? base + Number(current.settings.step) : base - Number(current.settings.step);
  var profit = o.status === "ACTIVE" ? netLive(o) : 0;
  var arrow = o.side === "LONG" ? "&#9650;" : "&#9660;";
  return "<div class=order><span>" + arrow + " " + o.side + " · " + o.status + "</span><span>" + fmt(base) + " &#8594; " + fmt(target) + "</span><span class='profit " + profitClass(profit) + "'>" + money(profit) + "</span></div>";
}
function renderGrid() {
  var el = document.getElementById("gridList");
  if (!el) return;
  if (!current.orders.length) { el.textContent = "Sem ordens. Carrega INICIAR BOT."; return; }
  var rows = current.orders.slice().sort(function(a, b) { return Number(b.price) - Number(a.price); });
  var html = "";
  var refInserted = false;
  var price = Number(current.price || 0);
  rows.forEach(function(o) {
    if (!refInserted && price >= Number(o.price)) { html += "<div class=refbar><span>Ref: preco atual</span><span>" + fmt(price) + "</span></div>"; refInserted = true; }
    html += orderRow(o);
  });
  if (!refInserted) html += "<div class=refbar><span>Ref: preco atual</span><span>" + fmt(price) + "</span></div>";
  el.innerHTML = html;
}
function listSide(side) {
  const rows = current.orders.filter(function(o) { return o.side === side; });
  if (!rows.length) return "Sem ordens.";
  rows.sort(function(a, b) { return side === "LONG" ? Number(a.price) - Number(b.price) : Number(b.price) - Number(a.price); });
  return rows.map(function(o) { return orderRow(o); }).join("");
}
function fillSettings() {
  const s = current.settings;
  if (document.activeElement && (document.activeElement.tagName === "INPUT" || document.activeElement.tagName === "SELECT")) return;
  document.getElementById("setStep").value = s.step;
  document.getElementById("setCount").value = s.orders_per_side;
  document.getElementById("setQty").value = s.qty;
  document.getElementById("setTarget").value = s.target_profit;
  document.getElementById("setLeverage").value = s.leverage;
  document.getElementById("setMode").value = current.saved_mode || s.mode;
}
async function saveSettings() {
  const body = { step: document.getElementById("setStep").value, orders_per_side: document.getElementById("setCount").value, qty: document.getElementById("setQty").value, target_profit: document.getElementById("setTarget").value, leverage: document.getElementById("setLeverage").value, mode: document.getElementById("setMode").value };
  const r = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let saved = body.mode;
  try { const d = await r.json(); if (d && (d.saved_mode || (d.settings && d.settings.mode))) saved = d.saved_mode || d.settings.mode; } catch (e) {}
  const el = document.getElementById("saveResult");
  if (el) el.textContent = "Guardado: " + saved;
  await loadState();
}
async function startBot() { const r = await fetch("/api/start", { method: "POST" }); if (!r.ok) { try { const d = await r.json(); document.getElementById("message").textContent = d.message || "Sem preco da Bybit."; } catch (e) {} } await loadState(); }
async function stopBot() { await fetch("/api/stop", { method: "POST" }); await loadState(); }
async function toggleBot() { if (current && current.running) { await stopBot(); } else { await startBot(); } }
function renderHistory() {
  const day = document.getElementById("filterDay").value;
  const month = document.getElementById("filterMonth").value;
  const rows = current.history.filter(function(h) {
    if (day && !String(h.closed_at).startsWith(day)) return false;
    if (month && !String(h.closed_at).startsWith(month)) return false;
    return true;
  });
  let longTotal = 0, shortTotal = 0;
  rows.forEach(function(h) { if (h.side === "LONG") longTotal += Number(h.profit); else shortTotal += Number(h.profit); });
  const total = longTotal + shortTotal;
  const base = Number(current.settings.initial_paper_balance) || 1;
  document.getElementById("historyTotals").innerHTML = "<p>LONG: " + money(longTotal) + " | SHORT: " + money(shortTotal) + " | Total: " + money(total) + " (" + (total / base * 100).toFixed(2) + "% sobre saldo da operacao)</p>";
  document.getElementById("historyRows").innerHTML = rows.length ? rows.map(function(h) { var hora = String(h.closed_at || "").slice(11) || String(h.closed_at || ""); return "<div class=histrow><div><b>" + h.side + "</b> · " + hora + " · <span class='" + profitClass(h.profit) + "'>" + money(h.profit) + "</span></div><div><small>" + fmt(h.entry) + " &#8594; " + fmt(h.exit) + " · Alvo real / Trava real: " + (h.target === null ? "--" : fmt(h.target)) + " / " + (h.trailing === null ? "--" : fmt(h.trailing)) + "</small></div></div>"; }).join("") : "Sem historico.";
}
document.getElementById("filterDay").addEventListener("change", renderHistory);
document.getElementById("filterMonth").addEventListener("change", renderHistory);
function drawChart() {
  const canvas = document.getElementById("chart");
  if (!canvas || !current) return;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const points = current.price_history.map(function(p) { return p.price; });
  ctx.fillStyle = "#fff";
  if (points.length < 2) { ctx.fillText("A aguardar preco vivo...", 20, 40); return; }
  let min = Math.min.apply(null, points);
  let max = Math.max.apply(null, points);
  const pad = Math.max((max - min) * 0.2, Number(current.settings.step) || 1);
  min -= pad; max += pad;
  const labels = [];
  current.orders.forEach(function(o) { labels.push({ price: o.price, text: o.side + " " + Number(o.price).toFixed(0) }); });
  labels.sort(function(a, b) { return b.price - a.price; });
  const y = function(p) { return 20 + (max - p) / (max - min) * 330; };
  ctx.strokeStyle = "#333";
  let lastLabelY = -999;
  labels.forEach(function(item) {
    const yy = y(item.price);
    ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(canvas.width, yy); ctx.stroke();
    if (Math.abs(yy - lastLabelY) >= 18) { ctx.fillStyle = "#fff"; ctx.fillText(item.text, 10, yy - 5); lastLabelY = yy; }
  });
  ctx.strokeStyle = "#00e676"; ctx.lineWidth = 2; ctx.beginPath();
  points.forEach(function(p, i) { const x = i / Math.max(points.length - 1, 1) * canvas.width; if (i === 0) ctx.moveTo(x, y(p)); else ctx.lineTo(x, y(p)); });
  ctx.stroke();
}
setInterval(loadState, 500);
loadState();
</script>
</body>
</html>
""";


if __name__ == "__main__":
    threading.Thread(target=engine_loop, daemon=True).start()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
