# ND-SCALPING V6 - app.py - um unico ficheiro
# Flask + ccxt + frontend no mesmo ficheiro. Pronto para o Render.
# Start command no Render: python app.py
# So 3 funcoes mexem nas ordens: nascer_atras, mover_pendentes, ativar_fechar.
# O resto e o loop (engine_tick) + as rotas. Nada mais.
# 1. Simbolo BTC/USDT:USDT, futuros, nunca spot. Tick 0,1.
#    Entrada = preco atual no INICIAR. Passo, Qtd por lado, Qty, Lucro meta
#    e Leverage vem de Ajustes. Exemplos 60500 / passo 50 sao so exemplos, nunca no codigo.
#    Ciclo infinito ate a meta. Depois FECHAR SO, nao abre nem ativa mais,
#    espera as ativas fecharem com lucro e para sozinho.
# 2. Um so preco: lido 1 vez por volta, usado para tudo. Ref = mesmo preco.
#    Preco vivo mesmo parado, nunca 0. Saldo PAPEL = 1000 + P&L, nunca reseta a 0.
#    Saldo vermelho so se < 0. Sem BYBIT_API_KEY / BYBIT_API_SECRET e modo REAL,
#    fica em PAPEL por seguranca e mostra aviso. PARAR nao fecha posicoes na Bybit.
# 3. Grid flutuante a volta do preco. Todas PENDING, fora da Bybit. So a ativa entra,
#    a limite IOC. Fecha a mercado reduceOnly. Total por lado = PENDING + ACTIVE = Qtd por lado.
#    Qtd por lado so inteiro, min 1: se vier 0.6 forca para 3. LONG so acima do preco.
#    SHORT so abaixo. Nunca mesmo preco, nunca se cruzam. Sem duplicado.
# 4. LONG e SHORT sempre a 1 passo entre si. Nunca menos de 1 passo. Nunca se misturam.
#    Ex. (nunca no codigo): LONG 60600, SHORT 60550, distancia 50, preco no intervalo.
#    Se subir LONG lucra, se descer SHORT lucra. Por isso nunca ha 2 ativas ao mesmo tempo.
# 5. Pendentes SO movem se o preco andar 1 passo inteiro contra elas. Nunca a cada tick.
#    Se o preco ficar ao meio, nao movem. Sobe: LONG espera, SHORT segue para cima.
#    Desce: SHORT espera, LONG segue para baixo. Quem segue nunca fica a menos de 1 passo da oposta.
#    Ex. (nunca no codigo): preco 60500, LONG 60550, desce a 60480 nao movem, desce a 60450 movem a 60500.
# 6. Ativar e fechar por atravessamento. LONG: preco >= inicio ativa, preco >= fechamento fecha.
#    SHORT: preco <= inicio ativa, preco <= fechamento fecha. Fim de uma e principio da outra.
#    Ordem em cada volta: 1) ler preco, 2) fechar depois ativar, 3) fechar e nascer substituta,
#    4) so depois mover pendentes.
# 7. Quando uma fecha, nasce 1 atras da fila, a passo da ultima. So 1.
#    Ex. (nunca no codigo): LONG 60550 fecha a 60600, nasce nova LONG longe a 60700.
#    Depois SHORT 60500 pode subir para 60550, porque LONG ja nao esta ativa.
# 8. Se LONG ativa e nao fecha, SHORT fica parada. Quando LONG fecha, SHORT assume. E ao contrario.
# 9. Ativa que nao fecha fica parada a sangrar, sozinha. Nao move, nao fecha no negativo,
#    nao arrasta a grid. A mais distante so fecha quando a oposta fechar.
#    Nasce exatamente onde a oposta ativou. Fica sempre a 1 passo da sangrar e da ativa oposta.
#    Se ficaria no mesmo ponto ou a menos de 1 passo, nasce a 1 passo da ativa.
# 10. Taxas: ao ativar paga taxa, ja foi paga, nao desconta outra vez. Ao fechar paga taxa,
#     fecha com lucro, nao faz calculo de nada, apenas paga taxa e fecha com lucro. Ponto.
#     Taxas Bybit futuros 0,02% maker, 0,055% taker. Em REAL le as taxas reais.
#     Ao ativar: taxa_abertura = preco_entrada * qty * taxa_maker, marca paga.
#     Lucro vivo e trava: lucro_passos - taxa_fechamento, taxa_fechamento = preco_atual * qty * taxa_taker.
#     Nunca lucro - (abertura + fechamento). Ao fechar: deduct taxa_fechamento_real.
# 11. Trava: arma quando lucro >= 0. Calcula passos a favor menos taxa de fechamento.
#     Assim que >= 0 arma na hora, sem esperar 70%. Depois guarda o melhor preco.
#     Reverteu 1 tick do melhor, fecha a mercado. So fica a sangrar quem nunca chegou a >= 0.
#     No vai e vem fecha no primeiro recuo depois da trava armar. Nao espera o alvo de 50.
import math
import os
import threading
import time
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


def get_exchange():
    # Uma so ligacao a Bybit, criada uma vez e reutilizada.
    global _EXCHANGE
    if _EXCHANGE is not None:
        return _EXCHANGE
    if ccxt is None:
        return None
    _EXCHANGE = ccxt.bybit({"apiKey": os.environ.get("BYBIT_API_KEY", ""), "secret": os.environ.get("BYBIT_API_SECRET", ""), "enableRateLimit": True, "options": {"defaultType": "swap"}})
    try:
        _EXCHANGE.load_markets()
    except Exception:
        pass
    return _EXCHANGE


def nascer_atras(lado):
    # Nasce 1 atras da fila, a passo da ultima. So 1. So se total (PENDING + ACTIVE) < Qtd por lado.
    # Quando uma ACTIVE esta aberta, total = Qtd, logo nao nasce nada.
    # Se o oposto ja esta nesse preco, nasce 1 passo para longe: LONG +passo, SHORT -passo. Sem duplicado.
    s = state["settings"]
    passo = s["step"]
    rows = [o for o in state["orders"] if o["side"] == lado]
    if len(rows) >= s["orders_per_side"]:
        return
    if not rows:
        base = state["entry_price"] if state["entry_price"] is not None else state["price"]
        if base is None:
            return
        preco = round(base + passo, 1) if lado == "LONG" else round(base - passo, 1)
    else:
        def preco_da(o):
            return o["entry"] if o["status"] == "ACTIVE" and o.get("entry") is not None else o["price"]
        preco = round(max(preco_da(o) for o in rows) + passo, 1) if lado == "LONG" else round(min(preco_da(o) for o in rows) - passo, 1)
    oposto = "SHORT" if lado == "LONG" else "LONG"
    for _ in range(20):
        mesmo = False
        outro = False
        for o in state["orders"]:
            alvo = o["entry"] if o["status"] == "ACTIVE" and o.get("entry") is not None else o["price"]
            if o["side"] == lado and round(alvo, 1) == preco:
                mesmo = True
            if o["side"] == oposto and round(alvo, 1) == preco:
                outro = True
        if not mesmo and not outro:
            break
        preco = round(preco + passo, 1) if lado == "LONG" else round(preco - passo, 1)
    else:
        return
    for o in state["orders"]:
        alvo = o["entry"] if o["status"] == "ACTIVE" and o.get("entry") is not None else o["price"]
        if round(alvo, 1) == preco:
            return
    state["next_id"] += 1
    state["orders"].append({"id": state["next_id"], "side": lado, "price": preco, "qty": s["qty"], "status": "PENDING", "entry": None, "trailing_armed": False, "best_price": None, "target_price": None, "trailing_price": None, "taxa_abertura": 0.0, "taxa_abertura_paga": False})


def mover_pendentes(preco):
    # So move 1 passo inteiro por volta, e so o lado contra o qual o preco andou.
    # Se o preco andou menos de 1 passo ou ficou ao meio, nao move nada e a referencia nao muda.
    # Quem segue nunca fica a menos de 1 passo da oposta, nunca no mesmo preco, nunca cruza.
    if preco is None:
        return
    passo = state["settings"]["step"]
    if passo <= 0:
        return
    ref = state["last_reference_price"]
    if ref is None:
        state["last_reference_price"] = round(preco, 1)
        return
    diff = preco - ref
    if abs(diff) < passo:
        return
    if diff < 0:
        lado = "LONG"
        delta = -passo
        state["last_reference_price"] = round(ref - passo, 1)
    else:
        lado = "SHORT"
        delta = passo
        state["last_reference_price"] = round(ref + passo, 1)
    oposto = "SHORT" if lado == "LONG" else "LONG"
    pend = [o for o in state["orders"] if o["side"] == lado and o["status"] == "PENDING"]
    pend.sort(key=lambda o: o["price"] if lado == "LONG" else -o["price"])
    for o in pend:
        novo = round(o["price"] + delta, 1)
        colide = False
        for x in state["orders"]:
            alvo = x["entry"] if x["status"] == "ACTIVE" and x.get("entry") is not None else x["price"]
            if round(alvo, 1) == novo:
                colide = True
        if colide:
            continue
        ativa = None
        ativa_oposta = None
        for x in state["orders"]:
            if x["side"] == lado and x["status"] == "ACTIVE":
                ativa = x
            if x["side"] == oposto and x["status"] == "ACTIVE":
                ativa_oposta = x
        if ativa is not None and ativa.get("entry") is not None:
            if lado == "LONG" and novo < round(ativa["entry"] + passo, 1):
                continue
            if lado == "SHORT" and novo > round(ativa["entry"] - passo, 1):
                continue
        if ativa_oposta is not None and ativa_oposta.get("entry") is not None:
            if lado == "LONG" and novo <= ativa_oposta["entry"]:
                continue
            if lado == "SHORT" and novo >= ativa_oposta["entry"]:
                continue
        opostas = [x["price"] for x in state["orders"] if x["side"] == oposto]
        if lado == "LONG" and opostas and novo <= max(opostas):
            continue
        if lado == "SHORT" and opostas and novo >= min(opostas):
            continue
        o["price"] = novo


def ativar_fechar(preco):
    # Primeiro fecha, depois ativa, na mesma volta, com o mesmo preco. Repete ate estabilizar.
    s = state["settings"]
    passo = s["step"]
    tem_chaves = bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))
    efetivo = "PAPEL" if s["mode"] == "REAL" and not tem_chaves else s["mode"]
    for _ in range(10):
        mudou = False
        fechada = None
        for o in list(state["orders"]):
            if o["status"] != "ACTIVE" or o.get("entry") is None:
                continue
            entry = o["entry"]
            q = o["qty"]
            lucro_passos = (preco - entry) * q if o["side"] == "LONG" else (entry - preco) * q
            taxa_fecho = abs(preco) * q * _FEES["taker"]
            lucro = lucro_passos - taxa_fecho
            alvo = round(entry + passo, 1) if o["side"] == "LONG" else round(entry - passo, 1)
            o["target_price"] = alvo
            if lucro >= 0:
                o["trailing_armed"] = True
                if o.get("best_price") is None:
                    o["best_price"] = preco
                elif o["side"] == "LONG":
                    o["best_price"] = max(o["best_price"], preco)
                else:
                    o["best_price"] = min(o["best_price"], preco)
            trava = None
            if o["trailing_armed"] and o.get("best_price") is not None:
                trava = round(o["best_price"] - TICK, 1) if o["side"] == "LONG" else round(o["best_price"] + TICK, 1)
                o["trailing_price"] = trava
            deve = trava is not None and lucro > 0 and ((o["side"] == "LONG" and preco <= trava) or (o["side"] == "SHORT" and preco >= trava))
            if not deve:
                continue
            if efetivo == "REAL":
                ex = get_exchange()
                ok = False
                if ex is not None:
                    try:
                        ex.create_market_order(s["symbol"], "sell" if o["side"] == "LONG" else "buy", q, {"reduceOnly": True})
                        ok = True
                    except Exception:
                        ok = False
                if not ok:
                    continue
            fechada = (o, lucro, taxa_fecho, alvo, trava)
            break
        if fechada is not None:
            o, lucro, taxa_fecho, alvo, trava = fechada
            lado_fechado = o["side"]
            entrada_fechada = o["entry"]
            state["orders"] = [x for x in state["orders"] if x["id"] != o["id"]]
            state["realized_profit"] = round(state["realized_profit"] + lucro, 6)
            if efetivo in ("PAPEL", "TESTE"):
                state["paper_balance"] = round(s["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
            state["history"].insert(0, {"id": o["id"], "side": o["side"], "entry": o["entry"], "exit": round(preco, 1), "qty": o["qty"], "profit": round(lucro, 6), "taxa_abertura": round(o.get("taxa_abertura", 0.0), 6), "taxa_fechamento": round(taxa_fecho, 6), "target": alvo, "trailing": trava, "reason": "Trava", "closed_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())})
            nascer_atras(lado_fechado)
            oposto = "SHORT" if lado_fechado == "LONG" else "LONG"
            pend_op = [x for x in state["orders"] if x["side"] == oposto and x["status"] == "PENDING"]
            if pend_op:
                distante = max(pend_op, key=lambda x: x["price"]) if oposto == "LONG" else min(pend_op, key=lambda x: x["price"])
                state["orders"] = [x for x in state["orders"] if x["id"] != distante["id"]]
                novo = round(entrada_fechada, 1)
                ativa_op = None
                for x in state["orders"]:
                    if x["side"] == oposto and x["status"] == "ACTIVE":
                        ativa_op = x
                if ativa_op is not None and ativa_op.get("entry") is not None:
                    if oposto == "LONG":
                        novo = max(novo, round(ativa_op["entry"] + passo, 1))
                    else:
                        novo = min(novo, round(ativa_op["entry"] - passo, 1))
                colocado = False
                for _i in range(20):
                    colide = False
                    for x in state["orders"]:
                        alvo2 = x["entry"] if x["status"] == "ACTIVE" and x.get("entry") is not None else x["price"]
                        if round(alvo2, 1) == novo:
                            colide = True
                    if not colide:
                        colocado = True
                        break
                    novo = round(novo + passo, 1) if oposto == "LONG" else round(novo - passo, 1)
                if colocado:
                    state["next_id"] += 1
                    state["orders"].append({"id": state["next_id"], "side": oposto, "price": novo, "qty": s["qty"], "status": "PENDING", "entry": None, "trailing_armed": False, "best_price": None, "target_price": None, "trailing_price": None, "taxa_abertura": 0.0, "taxa_abertura_paga": False})
                else:
                    state["orders"].append(distante)
            state["message"] = lado_fechado + " fechada a mercado: Trava"
            mudou = True
        if not state["closing_only"]:
            for lado in ("LONG", "SHORT"):
                ja_ativa = False
                total_ativas = 0
                for x in state["orders"]:
                    if x["status"] == "ACTIVE":
                        total_ativas += 1
                        if x["side"] == lado:
                            ja_ativa = True
                if ja_ativa or total_ativas >= 3:
                    continue
                pend = [x for x in state["orders"] if x["side"] == lado and x["status"] == "PENDING"]
                if not pend:
                    continue
                pend.sort(key=lambda x: x["price"] if lado == "LONG" else -x["price"])
                perto = pend[0]
                atravessou = preco >= perto["price"] if lado == "LONG" else preco <= perto["price"]
                if not atravessou:
                    continue
                if efetivo == "REAL":
                    ex = get_exchange()
                    ok = False
                    if ex is not None:
                        try:
                            ex.create_limit_order(s["symbol"], "buy" if lado == "LONG" else "sell", perto["qty"], round(perto["price"], 1), {"timeInForce": "IOC", "reduceOnly": False})
                            ok = True
                        except Exception:
                            ok = False
                    if not ok:
                        continue
                perto["status"] = "ACTIVE"
                perto["entry"] = perto["price"]
                perto["best_price"] = perto["price"]
                perto["taxa_abertura"] = abs(perto["entry"]) * perto["qty"] * _FEES["maker"]
                perto["taxa_abertura_paga"] = True
                if efetivo in ("PAPEL", "TESTE"):
                    state["taxas_abertura_pagas"] = round(state["taxas_abertura_pagas"] + perto["taxa_abertura"], 6)
                    state["paper_balance"] = round(s["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
                mudou = True
        if not mudou:
            return


def engine_tick():
    with state_lock:
        preco = state["price"]
        ex = get_exchange()
        if ex is not None:
            try:
                t = ex.fetch_ticker(state["settings"]["symbol"])
                v = float(t.get("last") or 0)
                if v > 0:
                    preco = v
            except Exception:
                pass
        if preco is None:
            return
        state["price"] = preco
        state["preco_atual"] = preco
        state["last_price_at"] = time.strftime("%H:%M:%S", time.localtime())
        state["price_history"].append({"t": state["last_price_at"], "price": preco})
        state["price_history"] = state["price_history"][-240:]
        s = state["settings"]
        tem_chaves = bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))
        efetivo = "PAPEL" if s["mode"] == "REAL" and not tem_chaves else s["mode"]
        if efetivo == "REAL" and time.time() - _FEES["at"] >= 60.0 and ex is not None:
            try:
                d = ex.fetch_trading_fee(s["symbol"])
                if float(d.get("maker") or 0) > 0:
                    _FEES["maker"] = float(d.get("maker"))
                if float(d.get("taker") or 0) > 0:
                    _FEES["taker"] = float(d.get("taker"))
                _FEES["at"] = time.time()
            except Exception:
                pass
        vivo = 0.0
        for o in state["orders"]:
            if o["status"] == "ACTIVE" and o.get("entry") is not None:
                passos = (preco - o["entry"]) * o["qty"] if o["side"] == "LONG" else (o["entry"] - preco) * o["qty"]
                vivo += passos - abs(preco) * o["qty"] * _FEES["taker"]
        state["live_profit"] = round(vivo, 6)
        if not state["running"]:
            return
        vistos = set()
        limpos = []
        for o in state["orders"]:
            chave = (o["side"], round(o["entry"], 1) if o["status"] == "ACTIVE" and o.get("entry") is not None else round(o["price"], 1))
            if chave in vistos:
                continue
            vistos.add(chave)
            limpos.append(o)
        state["orders"] = limpos
        ativar_fechar(preco)
        if not state["closing_only"]:
            mover_pendentes(preco)
        for lado in ("LONG", "SHORT"):
            while len([x for x in state["orders"] if x["side"] == lado]) > s["orders_per_side"]:
                pend = [x for x in state["orders"] if x["side"] == lado and x["status"] == "PENDING"]
                if not pend:
                    break
                longe = max(pend, key=lambda x: x["price"]) if lado == "LONG" else min(pend, key=lambda x: x["price"])
                state["orders"] = [x for x in state["orders"] if x["id"] != longe["id"]]
        vivo = 0.0
        for o in state["orders"]:
            if o["status"] == "ACTIVE" and o.get("entry") is not None:
                passos = (preco - o["entry"]) * o["qty"] if o["side"] == "LONG" else (o["entry"] - preco) * o["qty"]
                vivo += passos - abs(preco) * o["qty"] * _FEES["taker"]
        state["live_profit"] = round(vivo, 6)
        total = state["realized_profit"] + state["live_profit"] - state["taxas_abertura_pagas"]
        if total >= s["target_profit"] and s["target_profit"] > 0 and not state["closing_only"]:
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


@app.route("/")
def index():
    return render_template_string(PAGE)


@app.route("/api/state")
def api_state():
    s = state["settings"]
    tem_chaves = bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))
    efetivo = "PAPEL" if s["mode"] == "REAL" and not tem_chaves else s["mode"]
    aviso = "Modo guardado: REAL. Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render, a operar em PAPEL por seguranca." if s["mode"] == "REAL" and not tem_chaves else ""
    if efetivo == "REAL":
        saldo = state["paper_balance"]
        if time.time() - _BALANCE["at"] >= 5.0:
            ex = get_exchange()
            if ex is not None:
                try:
                    b = ex.fetch_balance()
                    usdt = b.get("USDT", {})
                    saldo = float(usdt.get("free") or 0)
                    _BALANCE["value"] = saldo
                    _BALANCE["at"] = time.time()
                except Exception:
                    pass
        if _BALANCE["value"] is not None:
            saldo = _BALANCE["value"]
    else:
        saldo = round(s["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
    total = round(state["realized_profit"] + state["live_profit"] - state["taxas_abertura_pagas"], 6)
    data = {"running": state["running"], "closing_only": state["closing_only"], "price": state["price"], "preco_atual": state["price"], "entry_price": state["entry_price"], "last_reference_price": state["last_reference_price"], "reference_price": state["price"], "last_price_at": state["last_price_at"], "message": state["message"], "settings": s, "saved_mode": s["mode"], "effective_mode": efetivo, "mode_warning": aviso, "maker_fee": _FEES["maker"], "taker_fee": _FEES["taker"], "balance": saldo, "realized_profit": state["realized_profit"], "live_profit": state["live_profit"], "taxas_abertura_pagas": state["taxas_abertura_pagas"], "total_profit": total, "orders": state["orders"], "open": [o for o in state["orders"] if o["status"] == "ACTIVE"], "history": state["history"], "price_history": state["price_history"]}
    r = jsonify(data)
    r.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return r


@app.route("/api/start", methods=["POST"])
def api_start():
    with state_lock:
        if state["running"]:
            return jsonify({"ok": True, "message": "Ja esta a operar."})
        preco = None
        ex = get_exchange()
        for _ in range(3):
            if ex is not None:
                try:
                    t = ex.fetch_ticker(state["settings"]["symbol"])
                    v = float(t.get("last") or 0)
                    if v > 0:
                        preco = v
                        break
                except Exception:
                    pass
            time.sleep(1.0)
        if preco is None or preco <= 0:
            return jsonify({"ok": False, "message": "Sem preco da Bybit. Tenta outra vez."}), 503
        s = state["settings"]
        tem_chaves = bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))
        efetivo = "PAPEL" if s["mode"] == "REAL" and not tem_chaves else s["mode"]
        if efetivo == "REAL" and ex is not None:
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
            state["orders"].append({"id": state["next_id"], "side": "LONG", "price": round(preco + s["step"] * i, 1), "qty": s["qty"], "status": "PENDING", "entry": None, "trailing_armed": False, "best_price": None, "target_price": None, "trailing_price": None, "taxa_abertura": 0.0, "taxa_abertura_paga": False})
            state["next_id"] += 1
            state["orders"].append({"id": state["next_id"], "side": "SHORT", "price": round(preco - s["step"] * i, 1), "qty": s["qty"], "status": "PENDING", "entry": None, "trailing_armed": False, "best_price": None, "target_price": None, "trailing_price": None, "taxa_abertura": 0.0, "taxa_abertura_paga": False})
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
    s = state["settings"]
    tem_chaves = bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))
    efetivo = "PAPEL" if s["mode"] == "REAL" and not tem_chaves else s["mode"]
    aviso = "Modo guardado: REAL. Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render, a operar em PAPEL por seguranca." if s["mode"] == "REAL" and not tem_chaves else ""
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        with state_lock:
            try:
                novo_passo = float(data.get("step", s["step"]))
                if math.isfinite(novo_passo):
                    s["step"] = max(novo_passo, 0.1)
            except Exception:
                pass
            try:
                qtd = int(float(data.get("orders_per_side", s["orders_per_side"])))
                s["orders_per_side"] = qtd if qtd >= 1 else 3
            except Exception:
                s["orders_per_side"] = 3
            try:
                q = float(data.get("qty", s["qty"]))
                if math.isfinite(q):
                    s["qty"] = max(q, 0.0)
            except Exception:
                pass
            try:
                meta = float(data.get("target_profit", s["target_profit"]))
                if math.isfinite(meta):
                    s["target_profit"] = max(meta, 0.0)
            except Exception:
                pass
            try:
                lev = int(float(data.get("leverage", s["leverage"])))
                s["leverage"] = max(lev, 1)
            except Exception:
                pass
            modo = str(data.get("mode", s["mode"])).upper()
            s["mode"] = modo if modo in ("PAPEL", "REAL", "TESTE") else "PAPEL"
            s["symbol"] = "BTC/USDT:USDT"
            tem_chaves = bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))
            efetivo = "PAPEL" if s["mode"] == "REAL" and not tem_chaves else s["mode"]
            aviso = "Modo guardado: REAL. Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render, a operar em PAPEL por seguranca." if s["mode"] == "REAL" and not tem_chaves else ""
            return jsonify({"ok": True, "settings": s, "saved_mode": s["mode"], "effective_mode": efetivo, "mode_warning": aviso})
    return jsonify({"settings": s, "saved_mode": s["mode"], "effective_mode": efetivo, "mode_warning": aviso})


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
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 10px 6px; border-bottom: 1px solid #262626; font-size: 14px; }
  @media (max-width: 700px) { .grid { grid-template-columns: 1fr; } .market { grid-template-columns: 1fr; } .big { font-size: 26px; } }
</style>
</head>
<body>
<header><h1>ND-SCALPING</h1><div class="pills"><span class="pill" id="pillMode">Modo: PAPEL</span><span class="pill">Exchange: Bybit</span><span class="pill">BTC</span></div></header>
<div class="status" id="statusLine">A ligar ao preco vivo...</div>
<main>
  <div class="message" id="message">Pronto.</div>
  <div class="warning" id="modeWarning"></div>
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
      <div class="card"><div class="label">Preco vivo</div><div class="big" id="livePrice">--</div></div>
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
  document.getElementById("statusLine").innerHTML = "<span>Hora: <b>" + (current.last_price_at || "--") + "</b></span><span>Preco: <b>" + fmt(current.price) + "</b></span><span>Conta: <b>" + money(current.balance) + "</b></span><span>Operacao: <b>" + (current.running ? "A operar" : "Parado") + (current.closing_only ? " - FECHAR SO" : "") + "</b></span><span>P&amp;L vivo: <b class='live " + liveCls + "'>" + money(current.live_profit) + "</b></span>";
  document.getElementById("pillMode").textContent = "Modo: " + (current.effective_mode || current.settings.mode);
  var btn = document.getElementById("mainBtn");
  if (btn) { btn.textContent = current.running ? "PARAR ROBO" : "INICIAR BOT"; btn.className = "bigbtn " + (current.running ? "stop" : "start"); }
  document.getElementById("balance").textContent = money(current.balance);
  document.getElementById("balance").className = "big " + (Number(current.balance) < 0 ? "negative" : "");
  document.getElementById("totalProfit").textContent = money(current.total_profit);
  document.getElementById("totalProfit").className = "big " + (Number(current.total_profit) < 0 ? "negative" : "positive");
  document.getElementById("livePrice").textContent = current.price ? Number(current.price).toFixed(2) : "--";
  document.getElementById("realized").textContent = money(current.realized_profit);
  document.getElementById("realized").className = "big " + profitClass(current.realized_profit);
  document.getElementById("liveProfit").textContent = money(current.live_profit);
  document.getElementById("liveProfit").className = "big " + profitClass(current.live_profit);
  document.getElementById("modeLabel").textContent = current.effective_mode || current.settings.mode;
  document.getElementById("savedModeLabel").textContent = "Guardado: " + (current.saved_mode || current.settings.mode);
  document.getElementById("modeWarning").textContent = current.mode_warning || "";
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
async function startBot() { await fetch("/api/start", { method: "POST" }); await loadState(); }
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
