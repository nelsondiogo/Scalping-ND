# ND-SCALPING V6 - app.py (PARA O GITHUB)
# Um unico ficheiro Flask, pronto para Render.
# Regras exatas: grid, follow, ativacao, reciclagem 40+20=60, trava 70%, fecho so com lucro liquido, meta / FECHAR SO.
# Correcoes: teto duro QTD_POR_LADO por lado (PENDING + ACTIVE), reciclagem reusa a mesma ordem (mesmo id),
# trava so arma com 70% do passo E lucro liquido > 0, fecho so com net > 0, historico com alvo/trava reais.
# Nao existem funcoes antigas nem placeholders. Em PAPEL usa preco real Bybit para simular. Em REAL usa Bybit.
import os
import time
import threading
import math
import json
from datetime import datetime, timezone
from flask import Flask, jsonify, request, render_template_string

try:
    import ccxt
except Exception:
    ccxt = None

app = Flask(__name__)

# ---------------------------------------------------------------------------
# CONFIG - valores iniciais vindos de variaveis de ambiente.
# Ajustes na interface gravam em SETTINGS em memoria e sao usados pelo loop.
# TRAVA FIXA NO CODIGO, NUNCA EM AJUSTES.
# ---------------------------------------------------------------------------
def normalize_qtd(v, default=3):
    # QTD POR LADO e numero de ordens: inteiro. 0.6 -> int(0.6)=0 -> 3. 0 -> 3. <1 -> 3.
    try:
        q = int(float(v))
    except Exception:
        return default
    return q if q >= 1 else default

SETTINGS = {
    "SYMBOL": os.environ.get("SYMBOL", "BTC/USDT:USDT"),
    "PASSO": float(os.environ.get("PASSO", "40")),
    "QTD_POR_LADO": normalize_qtd(os.environ.get("QTD_POR_LADO", "3")),
    "QTY": float(os.environ.get("QTY", "0.001")),
    "LUCRO_META": float(os.environ.get("LUCRO_META", "10")),
    "LEVERAGE": int(os.environ.get("LEVERAGE", "10")),
    "MODO": os.environ.get("MODO", "PAPEL").upper(),
}
TRAVA_PCT = 0.70
TICK = 1.0
RECICLAGEM_DISTANCIA = 60.0
RECICLAGEM_DO_PRECO = 20.0
MAKER_FEE = 0.0001
TAKER_FEE = 0.00055

LOCK = threading.RLock()

STATE = {
    "balance": 1000.0,
    "initial": 1000.0,
    "price": 0.0,
    "ref": 0.0,
    "orders": [],
    "history": [],
    "operation_profit": 0.0,
    "operation_active": False,
    "close_only": False,
    "running": False,
    "last_update": "",
    "message": "Parado. Prime INICIAR para construir o grid.",
}

_exchange = None

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def safe_float(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default

def get_exchange():
    global _exchange
    if _exchange is not None:
        return _exchange
    if ccxt is None:
        return None
    try:
        # Sem chave em PAPEL: o ticker publico nao precisa de chave.
        # Timeout para o fetch_ticker nao ficar pendurado.
        cfg = {"enableRateLimit": True, "timeout": 10000, "options": {"defaultType": "swap"}}
        if SETTINGS["MODO"] == "REAL":
            cfg["apiKey"] = os.environ.get("BYBIT_API_KEY", "")
            cfg["secret"] = os.environ.get("BYBIT_API_SECRET", "")
        _exchange = ccxt.bybit(cfg)
        if SETTINGS["MODO"] == "REAL":
            try:
                _exchange.set_leverage(SETTINGS["LEVERAGE"], SETTINGS["SYMBOL"])
            except Exception:
                pass
            try:
                _exchange.set_position_mode(True, SETTINGS["SYMBOL"])
            except Exception:
                pass
        return _exchange
    except Exception:
        return None

def get_price():
    # Preco vivo: sempre do ticker PUBLICO da Bybit, mesmo com o bot Parado.
    # Sem chave. Se falhar, devolve o ultimo preco conhecido e o loop tenta
    # de novo a cada 1s — nunca fica parado a espera de uma acao do utilizador.
    ex = get_exchange()
    if ex is not None:
        try:
            t = ex.fetch_ticker(SETTINGS["SYMBOL"])
            p = safe_float((t or {}).get("last"), 0.0)
            if p > 0:
                with LOCK:
                    STATE["price"] = p
                    STATE["last_update"] = now_iso()
                return p
        except Exception:
            pass
    with LOCK:
        return STATE["price"]

def get_real_balance():
    # So em REAL se le o disponivel da Bybit. Em PAPEL nunca se le saldo da Bybit.
    if SETTINGS["MODO"] != "REAL":
        return None
    ex = get_exchange()
    if ex is None:
        return None
    try:
        bal = ex.fetch_balance() or {}
        usdt = bal.get("USDT")
        if isinstance(usdt, dict):
            free = safe_float(usdt.get("free"), 0.0)
            if free > 0:
                return free
        total = bal.get("total") or {}
        if isinstance(total, dict):
            free = safe_float(total.get("USDT"), 0.0)
            if free > 0:
                return free
    except Exception:
        return None
    return None

def paper_balance():
    # Saldo PAPEL: comeca a 1000 e fica 1000 + P&L. Nunca 0.00 por reset.
    if SETTINGS["MODO"] == "PAPEL":
        if safe_float(STATE.get("initial"), 0.0) <= 0:
            STATE["initial"] = 1000.0
        STATE["balance"] = round(safe_float(STATE.get("initial"), 1000.0) + safe_float(STATE.get("operation_profit"), 0.0), 4)
    return STATE["balance"]

def fee_for(price, qty, is_taker):
    rate = TAKER_FEE if is_taker else MAKER_FEE
    return price * qty * rate

def net_profit(order, exit_price):
    qty = SETTINGS["QTY"]
    if order["side"] == "LONG":
        gross = (exit_price - order["entry"]) * qty
    else:
        gross = (order["entry"] - exit_price) * qty
    fee_in = fee_for(order["entry"], qty, False)
    fee_out = fee_for(exit_price, qty, True)
    return gross - fee_in - fee_out

def new_order(side, price, kind):
    return {
        "id": int(time.time() * 1000) + len(STATE["orders"]) + int(price),
        "side": side,
        "price": float(price),
        "entry": float(price),
        "status": "PENDING",
        "kind": kind,
        "created": now_iso(),
        "best": float(price),
        "armed": False,
        "trail_target": None,
    }

def conta_por_lado(side):
    # TETO DURO (erro 1): conta PENDING + ACTIVE do lado. Nunca mais que QTD_POR_LADO.
    return sum(1 for o in STATE["orders"] if o["side"] == side and o["status"] in ("PENDING", "ACTIVE"))

def nasce_nova(side, price, kind):
    # So nasce se count < QTD_POR_LADO. Para nascer 1, tem de ter fechado 1.
    # Nao ha nascimento em cima de nascimento: quem chama tem de garantir a vaga.
    if conta_por_lado(side) >= normalize_qtd(SETTINGS["QTD_POR_LADO"]):
        return None
    if has_same_house(side, price):
        return None
    if too_close_to_active(side, price):
        return None
    order = new_order(side, price, kind)
    STATE["orders"].append(order)
    return order

def has_same_house(side, price):
    for o in STATE["orders"]:
        if o["side"] == side and abs(o["price"] - price) < 0.001:
            return True
    return False

def too_close_to_active(side, price):
    passo = SETTINGS["PASSO"]
    for o in STATE["orders"]:
        if o["side"] == side and o["status"] == "ACTIVE":
            if abs(price - o["price"]) < passo - 0.001:
                return True
    return False

def build_grid(ref):
    passo = SETTINGS["PASSO"]
    qtd = normalize_qtd(SETTINGS["QTD_POR_LADO"])
    if qtd == 0:
        qtd = 3
    SETTINGS["QTD_POR_LADO"] = qtd
    orders = []
    for i in range(1, qtd + 1):
        orders.append(new_order("LONG", ref + passo * i, "grid"))
    for i in range(1, qtd + 1):
        orders.append(new_order("SHORT", ref - passo * i, "grid"))
    STATE["orders"] = orders
    STATE["ref"] = ref

def sorted_side(side):
    rows = [o for o in STATE["orders"] if o["side"] == side]
    if side == "LONG":
        return sorted(rows, key=lambda x: x["price"])
    return sorted(rows, key=lambda x: x["price"], reverse=True)

def follow_orders(price):
    # REGRA 2 + REGRA 7: sem ACTIVE, LONG segue para baixo e SHORT segue para cima.
    # Com ACTIVE, PENDING nao duplica e so o preco muda. Nunca cruzam.
    if STATE["close_only"]:
        return
    passo = SETTINGS["PASSO"]
    for o in list(STATE["orders"]):
        if o["status"] != "PENDING":
            continue
        if o["side"] == "LONG":
            target = price + passo
            # LONG so acima do preco. Se o preco desceu, a PENDING desce com ele.
            if o["price"] > target:
                cand = target
                if cand > price and not has_same_house("LONG", cand) and not too_close_to_active("LONG", cand):
                    o["price"] = cand
        else:
            target = price - passo
            # SHORT so abaixo do preco. Se o preco subiu, a PENDING sobe com ele.
            if o["price"] < target:
                cand = target
                if cand < price and not has_same_house("SHORT", cand) and not too_close_to_active("SHORT", cand):
                    o["price"] = cand
    # Garante a distancia minima entre PENDING da mesma direcao.
    for side in ["LONG", "SHORT"]:
        rows = sorted_side(side)
        pend = [o for o in rows if o["status"] == "PENDING"]
        for idx in range(1, len(pend)):
            prev = pend[idx - 1]
            cur = pend[idx]
            if side == "LONG":
                want = prev["price"] + passo
                if cur["price"] < want:
                    cur["price"] = want
            else:
                want = prev["price"] - passo
                if cur["price"] > want:
                    cur["price"] = want

def check_activation(price):
    # REGRA 3: preco tocou na PENDING, ela congela e vira ACTIVE. So a tocada congela.
    if STATE["close_only"]:
        return
    for o in list(STATE["orders"]):
        if o["status"] != "PENDING":
            continue
        touched = False
        if o["side"] == "LONG" and price >= o["price"]:
            touched = True
        if o["side"] == "SHORT" and price <= o["price"]:
            touched = True
        if touched:
            o["status"] = "ACTIVE"
            o["entry"] = float(o["price"])
            o["best"] = float(o["price"])
            o["armed"] = False
            if SETTINGS["MODO"] == "REAL":
                ex = get_exchange()
                if ex is not None:
                    try:
                        side = "buy" if o["side"] == "LONG" else "sell"
                        ex.create_order(SETTINGS["SYMBOL"], "limit", side, SETTINGS["QTY"], float(o["price"]), {"positionIdx": 1 if o["side"] == "LONG" else 2})
                    except Exception as e:
                        STATE["message"] = "Falha ao enviar limite REAL: " + str(e)

def check_trailing(price):
    # REGRA 9 CORRIGIDA (erro 3): trava SO arma quando distancia a favor >= 70% do passo
    # (passo 40 -> 28) E lucro liquido depois das taxas maker 0,01% / taker 0,055% > 0.
    # Antes disso armed=False. Guarda best_price SO depois de armada.
    # Recuo de 1 tick do melhor fecha a MARKET, mas close_order() so fecha se net > 0.
    passo = SETTINGS["PASSO"]
    arm = passo * TRAVA_PCT
    for o in list(STATE["orders"]):
        if o["status"] != "ACTIVE":
            continue
        if o["side"] == "LONG":
            move = price - o["entry"]
            if not o["armed"]:
                # Ex.: LONG 51341.70 com preco 51348.30 tem move 6.6 e net < 0 -> NAO arma.
                if move >= arm and net_profit(o, price) > 0:
                    o["armed"] = True
                    o["best"] = price
                    o["trail_target"] = price - TICK
            else:
                if price > o["best"]:
                    o["best"] = price
                    o["trail_target"] = price - TICK
                if price <= o["best"] - TICK:
                    close_order(o, price, "trava")
        else:
            move = o["entry"] - price
            if not o["armed"]:
                # Ex.: SHORT 51350.80 com lucro bruto 2.5 e net < 0 -> NAO arma.
                if move >= arm and net_profit(o, price) > 0:
                    o["armed"] = True
                    o["best"] = price
                    o["trail_target"] = price + TICK
            else:
                if price < o["best"]:
                    o["best"] = price
                    o["trail_target"] = price + TICK
                if price >= o["best"] + TICK:
                    close_order(o, price, "trava")

def check_recycling(price):
    # Compatibilidade: o nome usado no loop e reciclar(). Esta funcao so delega.
    return reciclar(price)

def reciclar(price):
    # REGRA 6 CORRIGIDA (erro 2): reciclagem NAO cria ordem nova em cima.
    # Reposiciona a PENDING mais distante do preco e reabre A MESMA ordem,
    # com o MESMO id, so a mudar o preco de entrada: 40 da ordem a sangrar + 20 do preco = 60.
    # Ex.: LONG a sangrar 60500, preco 60440, reabre a 60460. Nunca aumenta a contagem.
    # Se o preco continuar a descer, na volta seguinte recicla a seguinte, igual.
    # Sempre a perseguir o preco, nunca a fugir para cima (LONG) / para baixo (SHORT).
    if STATE["close_only"]:
        return
    usados = set()
    for sangrar in list(STATE["orders"]):
        if sangrar["status"] != "ACTIVE":
            continue
        if sangrar["side"] == "LONG":
            if not (price < sangrar["price"] and abs(price - sangrar["price"]) >= RECICLAGEM_DISTANCIA - 0.001):
                continue
            cand = price + RECICLAGEM_DO_PRECO
            if cand >= sangrar["price"]:
                continue
        else:
            if not (price > sangrar["price"] and abs(price - sangrar["price"]) >= RECICLAGEM_DISTANCIA - 0.001):
                continue
            cand = price - RECICLAGEM_DO_PRECO
            if cand <= sangrar["price"]:
                continue
        pend = [o for o in STATE["orders"] if o["side"] == sangrar["side"] and o["status"] == "PENDING" and o["id"] not in usados]
        if not pend:
            continue
        alvo = max(pend, key=lambda x: abs(x["price"] - price))
        if any(o["id"] != alvo["id"] and o["side"] == alvo["side"] and abs(o["price"] - cand) < 0.001 for o in STATE["orders"]):
            continue
        if too_close_to_active(alvo["side"], cand):
            continue
        alvo["price"] = float(cand)
        alvo["entry"] = float(cand)
        alvo["kind"] = "reciclagem"
        alvo["best"] = float(cand)
        alvo["armed"] = False
        alvo["trail_target"] = None
        usados.add(alvo["id"])

def birth_after_close(closed):
    # REGRA 4 + REGRA 8: quando fecha com lucro, nasce 1 no fim da fila, a 1 passo da ultima.
    # Na reversao, nao nasce onde esta a ordem a sangrar. Nasce a 40 da proxima que ativa.
    # TETO DURO (erro 1): nasce_nova() so nasce se conta_por_lado() < QTD_POR_LADO.
    # close_order() ja removeu a ordem fechada, por isso a vaga existe para nascer exatamente 1.
    if STATE["close_only"]:
        return
    passo = SETTINGS["PASSO"]
    side = closed["side"]
    rows = [o for o in STATE["orders"] if o["side"] == side and o["status"] in ("PENDING", "ACTIVE")]
    if not rows:
        return
    bleeding = [o for o in rows if o["status"] == "ACTIVE"]
    if side == "LONG":
        last = max(rows, key=lambda x: x["price"])
        cand = last["price"] + passo
        if bleeding:
            bleed = min(bleeding, key=lambda x: x["price"])
            if abs(cand - bleed["price"]) < 0.001:
                cand = bleed["price"] + passo
    else:
        last = min(rows, key=lambda x: x["price"])
        cand = last["price"] - passo
        if bleeding:
            bleed = max(bleeding, key=lambda x: x["price"])
            if abs(cand - bleed["price"]) < 0.001:
                cand = bleed["price"] - passo
    nasce_nova(side, cand, "reposicao")

def close_order(order, exit_price, reason):
    # FECHO CORRIGIDO (erro 4): so fecha por trava se net_profit > 0.
    # Se net <= 0, NAO fecha, mantem ACTIVE e NUNCA regista 0.00 ou negativo no historico.
    net = net_profit(order, exit_price)
    if net <= 0:
        return False
    if SETTINGS["MODO"] == "REAL":
        ex = get_exchange()
        if ex is not None:
            try:
                side = "sell" if order["side"] == "LONG" else "buy"
                ex.create_order(SETTINGS["SYMBOL"], "market", side, SETTINGS["QTY"], None, {"positionIdx": 1 if order["side"] == "LONG" else 2})
            except Exception as e:
                STATE["message"] = "Falha no fecho REAL: " + str(e)
                return False
    # Alvo real e trava real no momento do fecho, para o Historico mostrar valores reais.
    passo = SETTINGS["PASSO"]
    if order["side"] == "LONG":
        alvo = float(order["entry"] + passo)
        trava = float(order["best"] - TICK) if order.get("armed") else None
    else:
        alvo = float(order["entry"] - passo)
        trava = float(order["best"] + TICK) if order.get("armed") else None
    best_no_fecho = float(order.get("best", order["entry"]))
    STATE["orders"] = [o for o in STATE["orders"] if o["id"] != order["id"]]
    item = {
        "side": order["side"],
        "entry": order["entry"],
        "exit": float(exit_price),
        "net": round(net, 4),
        "gross": round((exit_price - order["entry"]) * SETTINGS["QTY"] if order["side"] == "LONG" else (order["entry"] - exit_price) * SETTINGS["QTY"], 4),
        "reason": reason,
        "alvo": round(alvo, 2),
        "trava": round(trava, 2) if trava is not None else None,
        "best": round(best_no_fecho, 2),
        "date": now_iso(),
        "day": now_iso()[:10],
        "month": now_iso()[:7],
    }
    STATE["history"].append(item)
    STATE["operation_profit"] = round(STATE["operation_profit"] + net, 4)
    # PAPEL: saldo = 1000 + P&L. REAL: tenta o disponivel da Bybit, senao  initial + P&L.
    if SETTINGS["MODO"] == "PAPEL":
        STATE["balance"] = round(STATE["initial"] + STATE["operation_profit"], 4)
    else:
        real = get_real_balance()
        STATE["balance"] = round(real, 4) if real is not None and real > 0 else round(STATE["initial"] + STATE["operation_profit"], 4)
    birth_after_close(order)
    return True

def check_meta():
    # REGRA 11: lucro obtido + vivo chegou a meta -> FECHAR SO. Sem ACTIVE, para sozinho.
    live = 0.0
    price = STATE["price"]
    for o in STATE["orders"]:
        if o["status"] == "ACTIVE":
            live += net_profit(o, price)
    total = STATE["operation_profit"] + live
    if STATE["operation_active"] and total >= SETTINGS["LUCRO_META"]:
        STATE["close_only"] = True
        STATE["message"] = "Meta atingida. Modo FECHAR SO."
        if not any(o["status"] == "ACTIVE" for o in STATE["orders"]):
            STATE["operation_active"] = False
            STATE["running"] = False

def loop():
    while True:
        try:
            # O loop de preco corre SEMPRE, mesmo Parado: get_price() tenta o
            # ticker publico e, se falhar, volta a tentar na proxima volta (1s).
            price = get_price()
            if STATE["running"] and STATE["operation_active"] and price > 0:
                with LOCK:
                    follow_orders(price)
                    check_activation(price)
                    check_trailing(price)
                    reciclar(price)
                    check_meta()
                    if STATE["close_only"] and not any(o["status"] == "ACTIVE" for o in STATE["orders"]):
                        STATE["operation_active"] = False
                        STATE["running"] = False
                        STATE["message"] = "Operacao terminada em FECHAR SO."
            time.sleep(1.0)
        except Exception as e:
            with LOCK:
                STATE["message"] = "Erro no loop: " + str(e)
            time.sleep(1.0)

threading.Thread(target=loop, daemon=True).start()

# ---------------------------------------------------------------------------
# ROTAS
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template_string(HTML)

@app.route("/api/state")
def api_state():
    with LOCK:
        # Em PAPEL o saldo nunca e 0.00 por reset: 1000 + P&L.
        if SETTINGS["MODO"] == "PAPEL":
            if safe_float(STATE.get("initial"), 0.0) <= 0:
                STATE["initial"] = 1000.0
            STATE["balance"] = round(safe_float(STATE.get("initial"), 1000.0) + safe_float(STATE.get("operation_profit"), 0.0), 4)
        payload = {
            "balance": STATE["balance"],
            "initial": STATE["initial"],
            "price": STATE["price"],
            "ref": STATE["ref"],
            "orders": STATE["orders"],
            "history": STATE["history"],
            "operation_profit": STATE["operation_profit"],
            "operation_active": STATE["operation_active"],
            "close_only": STATE["close_only"],
            "running": STATE["running"],
            "message": STATE["message"],
            "settings": SETTINGS,
            "trail_pct": TRAVA_PCT,
            "last_update": STATE["last_update"],
        }
    resp = jsonify(payload)
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

@app.route("/api/start", methods=["POST"])
def api_start():
    global _exchange
    _exchange = None
    # INICIAR: primeiro vai buscar o preco atual. Se vier None/0, tenta 3 vezes.
    # So depois de ter preco se constroi o grid e se ativa a operacao.
    price = 0.0
    for _attempt in range(3):
        price = get_price()
        if price and price > 0:
            break
        time.sleep(1.0)
    if not price or price <= 0:
        with LOCK:
            STATE["message"] = "Sem preco Bybit apos 3 tentativas. Tenta INICIAR outra vez."
        return jsonify({"ok": False, "error": "Sem preco Bybit"}), 400
    with LOCK:
        if SETTINGS["MODO"] == "REAL":
            ex = get_exchange()
            if ex is not None:
                try:
                    ex.cancel_all_orders(SETTINGS["SYMBOL"])
                except Exception:
                    pass
        STATE["orders"] = []
        STATE["history"] = []
        STATE["operation_profit"] = 0.0
        # Saldo: PAPEL comeca a 1000 (1000 + P&L, P&L=0 aqui). Nunca zera.
        # REAL: le o disponivel da Bybit; se falhar, mantem o initial anterior.
        if SETTINGS["MODO"] == "PAPEL":
            STATE["initial"] = 1000.0
            STATE["balance"] = 1000.0
        else:
            real = get_real_balance()
            if real is not None and real > 0:
                STATE["initial"] = round(real, 4)
                STATE["balance"] = round(real, 4)
            elif safe_float(STATE.get("initial"), 0.0) <= 0:
                STATE["initial"] = 1000.0
                STATE["balance"] = 1000.0
            else:
                STATE["balance"] = round(safe_float(STATE.get("initial"), 0.0), 4)
        STATE["close_only"] = False
        STATE["operation_active"] = False
        STATE["running"] = False
        STATE["message"] = "A construir o grid..."
        # Grid primeiro, com o preco ja confirmado.
        build_grid(price)
        STATE["ref"] = price
        # So depois do grid construido e que a operacao fica ativa.
        STATE["operation_active"] = True
        STATE["running"] = True
        STATE["message"] = "Operacao iniciada. Grid construido."
    return jsonify({"ok": True, "ref": price})

@app.route("/api/stop", methods=["POST"])
def api_stop():
    with LOCK:
        STATE["running"] = False
        STATE["operation_active"] = False
        STATE["close_only"] = False
        STATE["message"] = "Parado pelo utilizador."
    return jsonify({"ok": True})

@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "GET":
        return jsonify(SETTINGS)
    data = request.get_json(force=True, silent=True) or {}
    with LOCK:
        if "PASSO" in data:
            SETTINGS["PASSO"] = max(1.0, safe_float(data.get("PASSO"), SETTINGS["PASSO"]))
        if "QTD_POR_LADO" in data:
            # Qtd por lado e numero de ordens, inteiro: int(float(valor)); <1 -> 3.
            # Ex.: 0.6 -> int(0.6)=0 -> 3. 0 -> 3.
            SETTINGS["QTD_POR_LADO"] = normalize_qtd(data.get("QTD_POR_LADO"))
        if "QTY" in data:
            SETTINGS["QTY"] = safe_float(data.get("QTY"), SETTINGS["QTY"])
        if "LUCRO_META" in data:
            SETTINGS["LUCRO_META"] = safe_float(data.get("LUCRO_META"), SETTINGS["LUCRO_META"])
        if "LEVERAGE" in data:
            SETTINGS["LEVERAGE"] = int(safe_float(data.get("LEVERAGE"), SETTINGS["LEVERAGE"]))
        if "MODO" in data and str(data.get("MODO")).upper() in ("PAPEL", "REAL"):
            SETTINGS["MODO"] = str(data.get("MODO")).upper()
        if "SYMBOL" in data and str(data.get("SYMBOL")).strip():
            SETTINGS["SYMBOL"] = str(data.get("SYMBOL")).strip()
    return jsonify({"ok": True, "settings": SETTINGS})

# ---------------------------------------------------------------------------
# FRONTEND - mesmo ficheiro, fundo claro, sem fundo escuro
# ---------------------------------------------------------------------------
HTML = """<!doctype html><html lang="pt"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ND-SCALPING V6</title><style>body{margin:0;background:#f6f7f9;color:#16191d;font-family:Inter,system-ui,sans-serif}.wrap{max-width:1180px;margin:0 auto;padding:18px}.top{display:flex;justify-content:space-between;align-items:center;gap:12px}.card{background:#fff;border:1px solid #dfe3e8;border-radius:14px;padding:16px;margin-top:14px}.tabs{display:flex;gap:8px;flex-wrap:wrap}.tab{border:1px solid #dfe3e8;background:#fff;border-radius:999px;padding:9px 14px;cursor:pointer}.tab.on{background:#0f6b4a;color:#fff;border-color:#0f6b4a}button.big{background:#0f6b4a;color:#fff;border:0;border-radius:10px;padding:12px 18px;cursor:pointer;font-weight:800}button.ghost{background:#fff;border:1px solid #dfe3e8;border-radius:10px;padding:11px 14px;cursor:pointer}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.num{font-size:28px;font-weight:800}canvas{width:100%;height:380px;background:#fff;border:1px solid #e5e8ec;border-radius:10px}.row{display:flex;justify-content:space-between;gap:10px;padding:9px 0;border-bottom:1px solid #eef0f3}.neg{color:#b42318}.pos{color:#0f6b4a}label{display:block;font-size:13px;color:#5b636e;margin:12px 0 5px}input,select{width:100%;padding:11px;border:1px solid #dfe3e8;border-radius:10px;background:#fff}.small{font-size:13px;color:#5b636e}@media(max-width:760px){.grid{grid-template-columns:1fr 1fr}.num{font-size:22px}}</style></head><body><div class="wrap"><div class="top"><div><h1 style="margin:0">ND-SCALPING V6</h1><div class="small">BTC / USDT - PAPEL / REAL - Trava fixa no codigo</div></div><div><span id="modo">PAPEL</span> <span id="live">--</span></div></div><div class="tabs"><button class="tab on" onclick="showTab('dash',this)">Dashboard</button><button class="tab" onclick="showTab('mercado',this)">Mercado</button><button class="tab" onclick="showTab('hist',this)">Historico</button><button class="tab" onclick="showTab('ajustes',this)">Ajustes</button></div><div id="dash" class="panel"><div class="card"><div style="display:flex;gap:10px;flex-wrap:wrap"><button class="big" onclick="startOp()">INICIAR</button><button class="ghost" onclick="stopOp()">PARAR</button><span class="small" id="msg">Parado.</span></div><div class="grid" style="margin-top:14px"><div><div class="small">Saldo - Total = operacao</div><div class="num" id="saldo">1000.00</div></div><div><div class="small">Lucro da operacao</div><div class="num" id="lucro">0.00</div></div><div><div class="small">Preco vivo</div><div class="num" id="preco">A ligar...</div></div><div><div class="small">Meta / Fechar so</div><div class="num" id="meta">--</div></div></div></div><div class="card"><h3 style="margin:0 0 8px">Abertas</h3><div id="abertas"></div><div class="small">Fechadas so no Historico. Abertas aqui no Dashboard.</div></div></div><div id="mercado" class="panel" style="display:none"><div class="card"><h3 style="margin:0 0 10px">Mercado</h3><canvas id="chart" width="1000" height="380"></canvas><div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:12px"><div><h4 style="color:#0f6b4a">LONG</h4><div id="longList"></div></div><div><h4 style="color:#b42318">SHORT</h4><div id="shortList"></div></div></div></div></div><div id="hist" class="panel" style="display:none"><div class="card"><h3 style="margin:0 0 10px">Historico</h3><div style="display:flex;gap:10px;flex-wrap:wrap"><label style="margin:0">Dia<input type="date" id="fDia"></label><label style="margin:0">Mes<input type="month" id="fMes"></label><button class="ghost" onclick="load()">Filtrar</button></div><div style="margin-top:12px"><b>LONG</b> <span id="tLong">0.00 USDT</span> | <b>SHORT</b> <span id="tShort">0.00 USDT</span> | <b>Total</b> <span id="tTotal">0.00 USDT</span> (<span id="tPct">0.00%</span> sobre saldo da operacao)</div><div id="histList" style="margin-top:10px"></div></div></div><div id="ajustes" class="panel" style="display:none"><div class="card"><h3 style="margin:0">Ajustes</h3><p class="small">Trava fixa no codigo, nunca em Ajustes. Arma a 70% do passo.</p><label>Passo<input id="aPasso" type="number" step="1"></label><label>Qtd por lado<input id="aQtd" type="number" step="1" min="1"></label><label>Qty<input id="aQty" type="number" step="0.001"></label><label>Lucro meta (USDT)<input id="aMeta" type="number" step="0.1"></label><label>Leverage<input id="aLev" type="number" step="1"></label><label>Modo<select id="aModo"><option>PAPEL</option><option>REAL</option></select></label><button class="big" style="margin-top:14px" onclick="saveSettings()">Guardar Ajustes</button><p class="small" id="saveMsg"></p></div></div></div><script>let S=null;function showTab(id,btn){document.querySelectorAll('.panel').forEach(function(p){p.style.display='none'});document.getElementById(id).style.display='block';document.querySelectorAll('.tab').forEach(function(t){t.classList.remove('on')});btn.classList.add('on');draw()}async function load(){let r=await fetch('/api/state',{headers:{'Cache-Control':'no-cache'}});S=await r.json();document.getElementById('saldo').textContent=Number(S.balance).toFixed(2)+' USDT';document.getElementById('lucro').textContent=Number(S.operation_profit).toFixed(2)+' USDT';document.getElementById('preco').textContent=S.price>0?Number(S.price).toFixed(2):'A ligar...';document.getElementById('modo').textContent=S.settings.MODO;document.getElementById('meta').textContent=S.settings.LUCRO_META+' USDT'+(S.close_only?' - FECHAR SO':'');document.getElementById('msg').textContent=S.message;document.getElementById('live').textContent=S.running?'ATIVO':'PARADO';let ab=S.orders.filter(function(o){return o.status==='ACTIVE'});document.getElementById('abertas').innerHTML=ab.length?ab.map(function(o){var q=Number(S.settings.QTY||0.001);var gross=(o.side==='LONG'?(S.price-o.entry):(o.entry-S.price))*q;var net=gross-(o.entry*q*0.0001+S.price*q*0.00055);var st=net<0?'A SANGRAR':(o.armed?'TRAVA ARMADA':'A LUCRO');return '<div class="row"><span>'+o.side+' '+Number(o.entry).toFixed(2)+'</span><span>'+st+'</span><span>'+Number(o.best).toFixed(2)+'</span></div>'}).join(''):'<div class="small">Sem abertas.</div>';let lg=S.orders.filter(function(o){return o.side==='LONG'}).sort(function(a,b){return a.price-b.price});let sh=S.orders.filter(function(o){return o.side==='SHORT'}).sort(function(a,b){return b.price-a.price});document.getElementById('longList').innerHTML=lg.map(function(o){return '<div class="row"><span>'+Number(o.price).toFixed(2)+'</span><span>'+o.status+'</span></div>'}).join('');document.getElementById('shortList').innerHTML=sh.map(function(o){return '<div class="row"><span>'+Number(o.price).toFixed(2)+'</span><span>'+o.status+'</span></div>'}).join('');let dia=document.getElementById('fDia').value;let mes=document.getElementById('fMes').value;let h=S.history.slice();if(dia){h=h.filter(function(x){return x.day===dia})}if(mes){h=h.filter(function(x){return x.month===mes})}let tl=0,ts=0;h.forEach(function(x){if(x.side==='LONG'){tl+=x.net}else{ts+=x.net}});let tot=tl+ts;document.getElementById('tLong').textContent=tl.toFixed(2)+' USDT';document.getElementById('tShort').textContent=ts.toFixed(2)+' USDT';document.getElementById('tTotal').textContent=tot.toFixed(2)+' USDT';document.getElementById('tPct').textContent=(S.initial?tot/S.initial*100:0).toFixed(2)+'%';document.getElementById('histList').innerHTML=h.length?h.map(function(x){var av=x.alvo!=null?Number(x.alvo).toFixed(2):Number(x.exit).toFixed(2);var tv=x.trava!=null?Number(x.trava).toFixed(2):'--';return '<div class="row"><span>'+x.side+' '+Number(x.entry).toFixed(2)+' - '+Number(x.exit).toFixed(2)+'</span><span>'+Number(x.net).toFixed(2)+' USDT</span></div><div class="small">Alvo: '+av+' | Trava: '+tv+' | Fecho: '+x.reason+'</div>'}).join(''):'<div class="small">Sem fechadas no filtro.</div>';draw()}function draw(){if(!S){return}let c=document.getElementById('chart');let ctx=c.getContext('2d');ctx.clearRect(0,0,c.width,c.height);let pts=S.orders.map(function(o){return o.price});pts.push(S.price);if(!pts.length){return}let lo=Math.min.apply(null,pts)-40,hi=Math.max.apply(null,pts)+40;let y=function(v){return 350-(v-lo)/(hi-lo)*320};ctx.strokeStyle='#16191d';ctx.beginPath();ctx.moveTo(0,y(S.price));ctx.lineTo(c.width,y(S.price));ctx.stroke();ctx.fillStyle='#16191d';ctx.fillText('Preco '+Number(S.price).toFixed(2),10,y(S.price)-6);S.orders.forEach(function(o,i){let yy=y(o.price);ctx.fillStyle=o.side==='LONG'?'#0f6b4a':'#b42318';ctx.beginPath();ctx.arc(60+i*18,yy,5,0,Math.PI*2);ctx.fill();ctx.fillStyle='#16191d';ctx.fillText(o.side+' '+Number(o.price).toFixed(2),90+i*18,yy+4)})}async function startOp(){await fetch('/api/start',{method:'POST'});load()}async function stopOp(){await fetch('/api/stop',{method:'POST'});load()}async function saveSettings(){let qtd=parseInt(document.getElementById('aQtd').value,10);if(!Number.isFinite(qtd)||qtd<1){qtd=3;document.getElementById('aQtd').value=qtd}let body={PASSO:Number(document.getElementById('aPasso').value),QTD_POR_LADO:qtd,QTY:Number(document.getElementById('aQty').value),LUCRO_META:Number(document.getElementById('aMeta').value),LEVERAGE:Number(document.getElementById('aLev').value),MODO:document.getElementById('aModo').value};await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});document.getElementById('saveMsg').textContent='Ajustes guardados.';load()}async function init(){let r=await fetch('/api/state',{headers:{'Cache-Control':'no-cache'}});let s=await r.json();document.getElementById('aPasso').value=s.settings.PASSO;let q=Math.trunc(Number(s.settings.QTD_POR_LADO));if(!Number.isFinite(q)||q<1){q=3}document.getElementById('aQtd').value=q;document.getElementById('aQty').value=s.settings.QTY;document.getElementById('aMeta').value=s.settings.LUCRO_META;document.getElementById('aLev').value=s.settings.LEVERAGE;document.getElementById('aModo').value=s.settings.MODO;load()}init();setInterval(load,1000);</script></body></html>"""

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
