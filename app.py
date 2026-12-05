# ND-SCALPING V6 - Codigo completo
# Um unico ficheiro: app.py
# Flask + ccxt + frontend no mesmo ficheiro. Pronto para o Render.
# Start command no Render: python app.py
# Regra central: nenhum preco fixo no codigo.
# A entrada e o preco atual quando se carrega INICIAR.
# Passo, numero de ordens por lado, qty, lucro meta e leverage vem de Ajustes.
# Simbolo: BTC/USDT:USDT, futuros, nunca spot. Tick 0,1.
# Grid flutuante. Todas PENDING, nao entram na Bybit.
# So a ativa entra, a limite IOC, no milissegundo em que ativar, sem ordem esquecida.
# Fecha a mercado reduceOnly, para nunca abrir posicao contraria por engano.
# No INICIAR, em REAL, aplica modo hedge e leverage.
# Taxas por defeito: maker 0,02% e taker 0,055%. Em REAL le as taxas reais da conta.
# CORRECAO DAS TAXAS - PONTO, SEM DUPLA CONTAGEM:
# Ao ativar, paga taxa. Ja foi paga. Nao desconta outra vez.
# Ao fechar, paga taxa. Fecha com lucro. Nao faz calculo de nada,
# apenas paga taxa e fecha com lucro. Ponto.
# Se passou o alvo, fecha. Nao calcula abertura + fechamento.
# Apenas paga taxa de fechamento e fecha com lucro.
# Trava arma quando lucro >= 0. Ela calcula: passos a favor
# MENOS taxas de fechamento a mercado. Porque so fechamento?
# Porque taxa de abertura ja foi paga ao ativar a ordem.
# Implementacao: ao ativar, deduct taxa_abertura =
# preco_entrada * qty * taxa_maker (0,02%) do saldo, marca
# taxa_abertura_paga = True. No calculo da trava e do lucro vivo,
# usa lucro_passos - taxa_fechamento_estimada, onde
# taxa_fechamento_estimada = preco_atual * qty * taxa_taker (0,055%).
# Nunca lucro_passos - (taxa_abertura + taxa_fechamento).
# Ao fechar, deduct taxa_fechamento_real =
# preco_fecho * qty * taxa_taker do saldo (via lucro liquido).
# Exemplo: LONG 48365.40 -> 48415.40, preco 48401.20,
# passos a favor 35.80, lucro passos 0.0358,
# taxa fechamento 0.0266, trava = 0.0358 - 0.0266 = +0.0092 >= 0, arma.
# Nunca 0.0358 - 0.036.
# Em REAL le taxas reais da conta, mas mantem a logica:
# abertura ja paga, trava so desconta fechamento.
# CORRECAO PRINCIPAL - A SOLUCAO PARA OS 4 ERROS:
# 1. UM SO PRECO: uma so variavel preco_atual. get_preco() e chamada
#    UMA VEZ por volta do loop, o resultado e guardado em
#    state["price"] / state["preco_atual"] e reutilizado em TUDO nessa
#    volta: Dashboard, Mercado, ativar, fechar, trava. Ref = preco_atual.
#    Nunca ler preco 2 vezes no mesmo loop. Nunca preco do Dashboard
#    separado do Ref. Nunca verificar com preco atrasado.
# 2. SEM DUPLICADO: antes de nascer, existe_ordem(lado, preco_entrada)
#    verifica PENDING + ACTIVE do mesmo lado no mesmo preco. Se ja ha,
#    nao nasce. limpa_duplicados() corre a cada volta: por lado + preco,
#    mantem so uma e apaga as outras. Contagem = PENDING + ACTIVE.
# 3. NUNCA LONG E SHORT NA MESMA ENTRADA: antes de nascer,
#    existe_ordem_oposta(preco) verifica PENDING + ACTIVE do lado oposto
#    naquele preco. Se tem, a nova nasce a 1 passo para longe:
#    LONG nasce +passo, SHORT nasce -passo. Nunca cruzam, nunca mesmo preco.
# 4. VERIFICAR ANTES DE MOVER - ordem exata em cada volta:
#    1. Le preco_atual uma vez.
#    2. Verifica ativar / fechar por atravessamento. Primeiro fecha,
#       depois ativa, na mesma volta.
#    3. Fecha e nasce a substituta, sem duplicado, sem mesmo preco do oposto.
#    4. So depois move as pendentes, se o preco andou 1 passo inteiro
#       contra elas. Se ficou ao meio, nao move.
#    Nunca move antes de verificar.
# REGRA NOVA - COMO ELAS ANDAM (ultimo_preco_referencia):
# As ordens LONG e SHORT nunca se encontram no mesmo preco, nunca se cruzam.
# As pendentes SO se movem se o preco andar 1 passo inteiro definido em Ajustes,
# contra elas. Nunca a cada tick, nunca por movimento parcial.
# Explicacao com exemplos (nunca no codigo): preco na referencia, LONG acima.
# Preco desce menos de 1 passo -> LONG nao movem. Preco desce 1 passo inteiro
# -> LONG movem 1 passo inteiro, ponto. Se subir, a LONG espera ser ativa
# nesse preco, a SHORT espera. Se o preco ficar ao meio das duas, nao movem.
# Implementacao: guarda ultimo_preco_referencia. So move pendentes quando
# abs(preco - ultimo_preco_referencia) >= passo. Quando move, move 1 passo
# inteiro e atualiza referencia += passo ou referencia -= passo. Se o preco
# ficou no meio, nao move. Se andou menos que 1 passo, nao move. Depois
# desse movimento, as pendentes seguem passo a passo, alinhadas a sangrar,
# sem pular. Depois de uma ordem ativar, a oposta fica sempre a 1 passo
# da ativa oposta.
# Trava: bot calcula lucro_passos - taxa_fechamento. Se >= 0, trava arma. Ordem permanece
# nesse preco. Depois guarda melhor preco, reverteu 1 tick (0,1) do melhor,
# fecha a mercado. So fica a sangrar a ordem que nunca chegou a
# lucro_passos - taxa_fechamento >= 0 antes de reverter.
# ATIVAR E FECHAR POR ATRAVESSAMENTO, NAO POR IGUALDADE EXATA:
# LONG ativa se preco >= preco da ordem; fecha se preco >= alvo.
# SHORT ativa se preco <= preco da ordem; fecha se preco <= alvo.
# Primeiro verifica ativar/fechar por atravessamento, so depois move o
# que sobrou. Nunca move antes de verificar. Nunca duplica: quando ativa,
# a pendente passa a ativa, nao nasce outra igual. Antes de nascer,
# verifica se ja existe ordem naquele preco.
# TRAVA RIGIDA: assim que lucro_passos - taxa_fechamento >= 0, arma na hora. Depois de
# armada, segue o preco: atualiza melhor_preco a cada tick em lucro
# liquido e fecha a mercado quando preco <= melhor - tick (LONG) ou
# preco >= melhor + tick (SHORT). So sangra quem nunca chegou a >= 0.
# CICLO: infinito ate a meta; na meta, FECHAR SO, sem ativar, ate as
# ativas fecharem, e ai para sozinho.

import json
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

MAKER_FEE_DEFAULT = 0.0002
TAKER_FEE_DEFAULT = 0.00055
TICK = 0.1
PRICE_POLL_SECONDS = 1.0
BALANCE_CACHE_SECONDS = 5.0
FEES_CACHE_SECONDS = 60.0
MAX_ACTIVE_TOTAL = 3


DEFAULT_SETTINGS = {
    "step": 40.0,
    "orders_per_side": 3,
    "qty": 0.001,
    "target_profit": 10.0,
    "leverage": 10,
    "mode": "PAPEL",
    "symbol": "BTC/USDT:USDT",
    "initial_paper_balance": 1000.0,
}


def clean_int(value, fallback):
    try:
        number = float(value)
    except Exception:
        return fallback
    if not math.isfinite(number):
        return fallback
    return int(number)


def clean_float(value, fallback):
    try:
        number = float(value)
    except Exception:
        return fallback
    if not math.isfinite(number):
        return fallback
    return number


def normalize_orders_per_side(value):
    # A quantidade por lado e sempre um inteiro.
    # Se vier 0.6, 0 ou outro valor invalido, forca para 3.
    try:
        number = float(value)
    except Exception:
        return 3
    if not math.isfinite(number) or number < 1:
        return 3
    return int(number)


def normalize_settings(raw):
    raw = raw or {}
    settings = dict(DEFAULT_SETTINGS)
    settings["step"] = max(clean_float(raw.get("step"), settings["step"]), 0.1)
    settings["orders_per_side"] = normalize_orders_per_side(raw.get("orders_per_side"))
    settings["qty"] = max(clean_float(raw.get("qty"), settings["qty"]), 0.0)
    settings["target_profit"] = max(clean_float(raw.get("target_profit"), settings["target_profit"]), 0.0)
    settings["leverage"] = max(clean_int(raw.get("leverage"), settings["leverage"]), 1)
    mode = str(raw.get("mode", settings["mode"])).upper()
    # O modo guardado e exatamente o modo recebido em Ajustes.
    # Nunca e reescrito aqui nem noutro sitio sem passar por Guardar.
    # PAPEL / REAL / TESTE. TESTE comporta-se como PAPEL (simulado).
    settings["mode"] = mode if mode in ("PAPEL", "REAL", "TESTE") else "PAPEL"
    # Simbolo fixo: futuros BTC/USDT:USDT, nunca spot.
    settings["symbol"] = DEFAULT_SETTINGS["symbol"]
    settings["initial_paper_balance"] = max(
        clean_float(raw.get("initial_paper_balance"), settings["initial_paper_balance"]), 0.0
    )
    return settings


def has_bybit_keys():
    return bool(os.environ.get("BYBIT_API_KEY") and os.environ.get("BYBIT_API_SECRET"))


def effective_mode():
    # Modo efetivo: a escolha guardada em Ajustes, exceto quando e REAL
    # sem chaves no Render. Nesse caso opera em PAPEL por seguranca,
    # mas a escolha guardada (settings["mode"]) nao e apagada nem alterada.
    saved = state["settings"]["mode"]
    if saved == "REAL" and not has_bybit_keys():
        return "PAPEL"
    return saved


def mode_warning():
    if state["settings"]["mode"] == "REAL" and not has_bybit_keys():
        return "Modo guardado: REAL. Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render, a operar em PAPEL por seguranca."
    return ""


# Uma so ligacao a Bybit, criada uma vez e reutilizada.
# Nunca recarregar mercados a cada segundo.
_EXCHANGE = None
_BALANCE_CACHE = {"value": None, "at": 0.0}
_FEES_CACHE = {"maker": MAKER_FEE_DEFAULT, "taker": TAKER_FEE_DEFAULT, "at": 0.0}


def make_exchange():
    global _EXCHANGE
    if _EXCHANGE is not None:
        return _EXCHANGE
    if ccxt is None:
        return None
    _EXCHANGE = ccxt.bybit({
        "apiKey": os.environ.get("BYBIT_API_KEY", ""),
        "secret": os.environ.get("BYBIT_API_SECRET", ""),
        "enableRateLimit": True,
        "options": {"defaultType": "swap"},
    })
    try:
        _EXCHANGE.load_markets()
    except Exception:
        pass
    return _EXCHANGE


def get_exchange():
    return make_exchange()


def refresh_real_fees():
    # Em REAL le as taxas reais da conta. Em PAPEL / TESTE usa o defeito.
    # Nunca inventa taxas em REAL: se a leitura falhar, mantem o ultimo valor lido.
    if effective_mode() != "REAL":
        return _FEES_CACHE["maker"], _FEES_CACHE["taker"]
    now = time.time()
    if now - _FEES_CACHE["at"] < FEES_CACHE_SECONDS:
        return _FEES_CACHE["maker"], _FEES_CACHE["taker"]
    exchange = get_exchange()
    if exchange is None:
        return _FEES_CACHE["maker"], _FEES_CACHE["taker"]
    try:
        data = exchange.fetch_trading_fee(state["settings"]["symbol"])
        maker = clean_float(data.get("maker"), _FEES_CACHE["maker"])
        taker = clean_float(data.get("taker"), _FEES_CACHE["taker"])
        if maker > 0:
            _FEES_CACHE["maker"] = maker
        if taker > 0:
            _FEES_CACHE["taker"] = taker
        _FEES_CACHE["at"] = now
    except Exception:
        try:
            fees = exchange.fetch_trading_fees()
            item = fees.get(state["settings"]["symbol"], {}) if isinstance(fees, dict) else {}
            maker = clean_float(item.get("maker"), _FEES_CACHE["maker"])
            taker = clean_float(item.get("taker"), _FEES_CACHE["taker"])
            if maker > 0:
                _FEES_CACHE["maker"] = maker
            if taker > 0:
                _FEES_CACHE["taker"] = taker
            _FEES_CACHE["at"] = now
        except Exception:
            pass
    return _FEES_CACHE["maker"], _FEES_CACHE["taker"]


def current_fees():
    if effective_mode() == "REAL":
        return refresh_real_fees()
    return MAKER_FEE_DEFAULT, TAKER_FEE_DEFAULT


state = {
    "running": False,
    "closing_only": False,
    "entry_price": None,
    "price": None,
    "preco_atual": None,
    "previous_price": None,
    "last_reference_price": None,
    "last_price_at": None,
    "message": "Pronto. Carrega INICIAR para construir o grid ao preco atual.",
    "settings": normalize_settings({}),
    "paper_balance": DEFAULT_SETTINGS["initial_paper_balance"],
    "realized_profit": 0.0,
    "live_profit": 0.0,
    "taxas_abertura_pagas": 0.0,
    "history": [],
    "orders": [],
    "price_history": [],
}

state_lock = threading.Lock()
order_counter = [0]


def next_order_id():
    order_counter[0] += 1
    return order_counter[0]


def public_price(symbol):
    exchange = get_exchange()
    if exchange is None:
        return None
    try:
        ticker = exchange.fetch_ticker(symbol)
        price = clean_float(ticker.get("last"), 0.0)
        if price > 0:
            return price
    except Exception:
        pass
    return None


def get_price():
    # CORRECAO 1 - UM SO PRECO: get_preco() e a unica leitura do ticker.
    # Chamada UMA VEZ por volta do loop (engine_tick). O valor devolvido
    # e guardado como preco_atual e reutilizado em toda a volta.
    # Tenta sempre, mesmo parado. Nunca fica a 0.
    # Se a Bybit falhar, mantem o ultimo preco valido.
    price = public_price(state["settings"]["symbol"])
    if price is None:
        return state["price"]
    return price


def get_preco():
    # Nome usado no loop principal. Alias de get_price(): a mesma,
    # unica leitura do ticker por volta. Nunca duas leituras no mesmo loop.
    return get_price()


def real_available_balance(symbol):
    # Saldo REAL em cache 5s.
    now = time.time()
    if _BALANCE_CACHE["value"] is not None and now - _BALANCE_CACHE["at"] < BALANCE_CACHE_SECONDS:
        return _BALANCE_CACHE["value"]
    exchange = get_exchange()
    if exchange is None:
        return None
    try:
        balance = exchange.fetch_balance()
        usdt = balance.get("USDT", {})
        free = clean_float(usdt.get("free"), 0.0)
        _BALANCE_CACHE["value"] = free
        _BALANCE_CACHE["at"] = now
        return free
    except Exception:
        return None


def round_price(price):
    # Tick 0,1.
    return round(round(float(price) / TICK) * TICK, 1)


def lucro_passos(entry, exit_price, side, qty):
    # Lucro bruto dos passos a favor, sem taxa nenhuma.
    return (exit_price - entry) * qty if side == "LONG" else (entry - exit_price) * qty


def taxa_fechamento_estimada(exit_price, qty):
    # Taxa de fechamento a mercado, estimada ao preco atual.
    _maker_fee, taker_fee = current_fees()
    return abs(exit_price) * qty * taker_fee


def taxa_abertura_para(entry, qty):
    maker_fee, _taker_fee = current_fees()
    return abs(entry) * qty * maker_fee


def net_profit(entry, exit_price, side, qty):
    # CORRECAO DAS TAXAS: lucro liquido = lucro_passos - taxa_fechamento.
    # NUNCA lucro_passos - (taxa_abertura + taxa_fechamento).
    # A taxa de abertura ja foi paga ao ativar e ja saiu do saldo em
    # try_activate(); desconta-la aqui seria pagar duas vezes.
    # Exemplo: LONG 48365.40 -> 48415.40, preco 48401.20,
    # passos a favor 35.80, lucro passos 0.0358, taxa fechamento 0.0266,
    # trava = 0.0358 - 0.0266 = +0.0092 >= 0, arma. Nunca 0.0358 - 0.036.
    return lucro_passos(entry, exit_price, side, qty) - taxa_fechamento_estimada(exit_price, qty)


def breakeven_move(entry, qty):
    # Ponto de equilibrio: so falta pagar a taxa de fechamento.
    # A taxa de abertura ja foi paga ao ativar, nao entra aqui.
    # Serve so para explicar porque e que a trava espera: nunca fecha no negativo.
    _maker_fee, taker_fee = current_fees()
    if qty <= 0:
        return 0.0
    return abs(entry) * taker_fee


def active_order(side):
    for order in state["orders"]:
        if order["side"] == side and order["status"] == "ACTIVE":
            return order
    return None


def pending_orders(side):
    rows = [o for o in state["orders"] if o["side"] == side and o["status"] == "PENDING"]
    if side == "LONG":
        rows.sort(key=lambda o: o["price"])
    else:
        rows.sort(key=lambda o: o["price"], reverse=True)
    return rows


def conta_por_lado(side):
    # BUG 1: total por lado = PENDING + ACTIVE. Nunca so PENDING.
    return len([o for o in state["orders"] if o["side"] == side])


def count_side(side):
    return conta_por_lado(side)


def exists_at_price(side, price):
    # Alias: delega para existe_ordem(), que verifica PENDING + ACTIVE.
    return existe_ordem(side, price)


def existe_ordem(lado, preco_entrada):
    # CORRECAO 2 - SEM DUPLICADO: verifica PENDING + ACTIVE do mesmo lado.
    # Uma ACTIVE guarda a entrada em entry e o preco original em price,
    # por isso compara os dois campos. Se ja ha uma ordem nesse preco,
    # a nova NAO nasce. Impede LONG 48276.30 3 vezes, SHORT 48076.30 3 vezes.
    wanted = round_price(preco_entrada)
    for o in state["orders"]:
        if o["side"] != lado:
            continue
        if round_price(o["price"]) == wanted:
            return True
        if o.get("entry") is not None and round_price(o["entry"]) == wanted:
            return True
    return False


def existe_ordem_oposta(preco):
    # CORRECAO 3 - NUNCA LONG E SHORT NA MESMA ENTRADA: verifica se o
    # lado oposto tem PENDING ou ACTIVE naquele preco (price ou entry).
    wanted = round_price(preco)
    for o in state["orders"]:
        if round_price(o["price"]) == wanted:
            return True
        if o.get("entry") is not None and round_price(o["entry"]) == wanted:
            return True
    return False


def existe_ordem_oposta_de_lado(lado, preco):
    # Variante explicita: oposto de lado naquele preco.
    oposto = "SHORT" if lado == "LONG" else "LONG"
    wanted = round_price(preco)
    for o in state["orders"]:
        if o["side"] != oposto:
            continue
        if round_price(o["price"]) == wanted:
            return True
        if o.get("entry") is not None and round_price(o["entry"]) == wanted:
            return True
    return False


def afasta_do_oposto(lado, preco):
    # CORRECAO 3: se o oposto ja esta nesse preco, afasta 1 passo.
    # LONG nasce +passo, SHORT nasce -passo. Repete ate nao colidir
    # com o oposto nem com uma ordem do proprio lado. Nunca cruza.
    step = state["settings"]["step"]
    novo = round_price(preco)
    for _ in range(20):
        if not existe_ordem_oposta_de_lado(lado, novo) and not existe_ordem(lado, novo):
            return novo
        novo = round_price(novo + step) if lado == "LONG" else round_price(novo - step)
    return novo


def limpa_duplicados():
    # CORRECAO 2: corre a cada volta do loop. Por lado + preco (PENDING
    # usa price, ACTIVE usa entry), mantem so a primeira e apaga as outras.
    # Depois, se LONG e SHORT ficarem no mesmo preco, afasta a SHORT
    # 1 passo para baixo, para nunca haver mesma entrada nos dois lados.
    vistos = set()
    limpos = []
    for o in state["orders"]:
        chave = (o["side"], round_price(o["entry"]) if o["status"] == "ACTIVE" and o.get("entry") is not None else round_price(o["price"]))
        if chave in vistos:
            continue
        vistos.add(chave)
        limpos.append(o)
    state["orders"] = limpos
    step = state["settings"]["step"]
    long_precos = {round_price(o["entry"]) if o["status"] == "ACTIVE" and o.get("entry") is not None else round_price(o["price"]) for o in state["orders"] if o["side"] == "LONG"}
    for o in state["orders"]:
        if o["side"] != "SHORT" or o["status"] != "PENDING":
            continue
        while round_price(o["price"]) in long_precos and not existe_ordem("SHORT", round_price(o["price"] - step)):
            o["price"] = round_price(o["price"] - step)


def crossed_activation(order, price):
    # Ativacao por atravessamento, nao por igualdade exata.
    if order["side"] == "LONG":
        return price >= order["price"]
    return price <= order["price"]


def crossed_target(order, price):
    # Fecho por atravessamento do alvo: LONG >= entrada + passo,
    # SHORT <= entrada - passo. O alvo vem de Ajustes (passo), nunca fixo.
    if order["entry"] is None:
        return False
    step = state["settings"]["step"]
    if order["side"] == "LONG":
        return price >= round_price(order["entry"] + step)
    return price <= round_price(order["entry"] - step)


def build_grid(entry_price):
    settings = state["settings"]
    step = settings["step"]
    count = settings["orders_per_side"]
    orders = []
    for index in range(1, count + 1):
        orders.append(new_pending("LONG", entry_price + step * index))
        orders.append(new_pending("SHORT", entry_price - step * index))
    return orders


def new_pending(side, price):
    order = {
        "id": next_order_id(),
        "side": side,
        "price": round_price(price),
        "qty": state["settings"]["qty"],
        "status": "PENDING",
        "entry": None,
        "trailing_armed": False,
        "best_price": None,
        "target_price": None,
        "trailing_price": None,
        "taxa_abertura": 0.0,
        "taxa_abertura_paga": False,
    }
    return order


def nasce_nova(side):
    # So nasce 1, e so se total (PENDING + ACTIVE) < QTD_POR_LADO.
    # Quando uma ACTIVE esta aberta, total = QTD, logo nao nasce nada:
    # fica 1 ACTIVE + (QTD - 1) PENDING. So nasce 1 quando a ACTIVE
    # fechar, para voltar a ter QTD PENDING. Nunca 4 quando QTD = 3.
    settings = state["settings"]
    step = settings["step"]
    if conta_por_lado(side) >= settings["orders_per_side"]:
        return
    rows = [o for o in state["orders"] if o["side"] == side]
    if not rows:
        base = state["entry_price"] if state["entry_price"] is not None else state["price"]
        if base is None:
            return
        price = base + step if side == "LONG" else base - step
        # CORRECAO 2 + 3: sem duplicado, sem mesmo preco do oposto.
        price = afasta_do_oposto(side, price)
        if existe_ordem(side, price):
            return
        state["orders"].append(new_pending(side, price))
        return
    # Nasce 1 atras da ultima da fila, a passo da ultima, para repor.
    if side == "LONG":
        last = max(o["price"] for o in rows)
        price = round_price(last + step)
    else:
        last = min(o["price"] for o in rows)
        price = round_price(last - step)
    # CORRECAO 2 + 3: se o oposto esta nesse preco, nasce 1 passo para
    # longe (LONG +passo, SHORT -passo). Se o proprio lado ja tem, nao nasce.
    price = afasta_do_oposto(side, price)
    if existe_ordem(side, price):
        return
    state["orders"].append(new_pending(side, price))


def spawn_replacement(side):
    nasce_nova(side)


def follow_pending(price):
    # REGRA NOVA - ultimo_preco_referencia. So move 1 passo inteiro por tick.
    # Se abs(preco - referencia) < passo: preco ficou no meio / andou menos
    # que 1 passo -> NADA se move, referencia nao muda. O parcial acumula:
    # so quando o total desde a referencia chega a 1 passo e que move.
    # Se preco desceu >= 1 passo desde a referencia: LONG seguem 1 passo
    # para baixo, SHORT esperam paradas. Referencia -= passo.
    # Se preco subiu >= 1 passo desde a referencia: SHORT seguem 1 passo
    # para cima, LONG esperam paradas. Referencia += passo.
    # Depois desse movimento, no proximo tick volta a comparar com a nova
    # referencia: pendentes seguem passo a passo, alinhadas a sangrar,
    # sem pular varios passos de uma vez.
    # Nunca a menos de 1 passo da ativa do mesmo lado, nunca no mesmo ponto
    # da ativa, nunca no mesmo preco que qualquer ordem oposta, nunca a
    # cruzar a linha da oposta: LONG fica sempre acima de todas as SHORT,
    # SHORT fica sempre abaixo de todas as LONG.
    if price is None:
        return
    settings = state["settings"]
    step = settings["step"]
    if step <= 0:
        return
    reference = state.get("last_reference_price")
    if reference is None:
        state["last_reference_price"] = round_price(price)
        return
    diff = price - reference
    if abs(diff) < step:
        return
    if diff < 0:
        side = "LONG"
        delta = -step
        state["last_reference_price"] = round_price(reference - step)
    else:
        side = "SHORT"
        delta = step
        state["last_reference_price"] = round_price(reference + step)
    pendings = pending_orders(side)
    if not pendings:
        return
    active = active_order(side)
    opposite_prices = [o["price"] for o in state["orders"] if o["side"] != side]
    opposite_active = active_order("SHORT" if side == "LONG" else "LONG")
    for order in pendings:
        new_price = round_price(order["price"] + delta)
        # CORRECAO 2 + 3, no movimento: nunca mover para um preco onde
        # ja existe ordem do mesmo lado, nem para o preco do oposto.
        if existe_ordem(side, new_price):
            continue
        if existe_ordem_oposta_de_lado(side, new_price):
            continue
        # Nunca a menos de 1 passo da ativa do mesmo lado.
        if active is not None and active["entry"] is not None:
            if side == "LONG" and new_price < round_price(active["entry"] + step):
                continue
            if side == "SHORT" and new_price > round_price(active["entry"] - step):
                continue
        # Depois de uma ativar, a oposta fica sempre a 1 passo da ativa
        # oposta: nao deixa a pendente cruzar nem igualar a ativa oposta.
        if opposite_active is not None and opposite_active["entry"] is not None:
            if side == "LONG" and new_price <= opposite_active["entry"]:
                continue
            if side == "SHORT" and new_price >= opposite_active["entry"]:
                continue
        # Nunca no mesmo preco que a oposta, nunca a cruzar a oposta.
        if new_price in opposite_prices:
            continue
        if side == "LONG" and opposite_prices and new_price <= max(opposite_prices):
            continue
        if side == "SHORT" and opposite_prices and new_price >= min(opposite_prices):
            continue
        order["price"] = new_price


def farthest_pending_close_on_opposite_close(closed_side, closed_activation_price):
    # Quando a SHORT fecha, a LONG mais distante fecha e nasce onde a SHORT ativou.
    # Enquanto a SHORT esta ativa e nao fechou, a LONG distante espera, nao fecha.
    # O mesmo ao contrario para a SHORT distante quando a LONG fecha.
    # Se o ponto onde nasceu ficaria no mesmo ponto da ativa ou a menos de
    # 1 passo dela, nasce a 1 passo da ativa, nunca no mesmo ponto.
    # Fica sempre a passo da sangrar e a passo da ativa oposta.
    opposite = "LONG" if closed_side == "SHORT" else "SHORT"
    pendings = pending_orders(opposite)
    if not pendings:
        return
    farthest = pendings[-1]
    state["orders"] = [o for o in state["orders"] if o["id"] != farthest["id"]]
    new_price = round_price(closed_activation_price)
    active = active_order(opposite)
    if active is not None and active["entry"] is not None:
        if opposite == "LONG":
            new_price = max(new_price, round_price(active["entry"] + state["settings"]["step"]))
        else:
            new_price = min(new_price, round_price(active["entry"] - state["settings"]["step"]))
    # CORRECAO 2 + 3: nasce exatamente onde a oposta ativou, mas se o
    # oposto ou o proprio lado ja estiver la, afasta 1 passo para longe.
    new_price = afasta_do_oposto(opposite, new_price)
    if existe_ordem(opposite, new_price):
        return
    state["orders"].append(new_pending(opposite, new_price))


def trailing_prices(order, price):
    settings = state["settings"]
    step = settings["step"]
    entry = order["entry"]
    if entry is None:
        return None, None
    if order["side"] == "LONG":
        target = entry + step
        # Trava arma quando lucro_passos - taxa_fechamento >= 0, nao a uma percentagem fixa
        # do passo. Ordem permanece nesse preco ate armar.
        # A taxa de abertura ja foi paga ao ativar: nao entra aqui.
        if net_profit(entry, price, order["side"], order["qty"]) >= 0:
            order["trailing_armed"] = True
            order["best_price"] = price if order["best_price"] is None else max(order["best_price"], price)
        if order["trailing_armed"] and order["best_price"] is not None:
            trailing = round_price(order["best_price"] - TICK)
            return target, trailing
    else:
        target = entry - step
        if net_profit(entry, price, order["side"], order["qty"]) >= 0:
            order["trailing_armed"] = True
            order["best_price"] = price if order["best_price"] is None else min(order["best_price"], price)
        if order["trailing_armed"] and order["best_price"] is not None:
            trailing = round_price(order["best_price"] + TICK)
            return target, trailing
    return target, None


def close_active(order, price, reason):
    settings = state["settings"]
    qty = order["qty"]
    # Ao fechar, paga taxa. Fecha com lucro. Nao faz calculo de nada,
    # apenas paga taxa e fecha com lucro. Ponto.
    # taxa_fechamento_real = preco_fecho * qty * taxa_taker.
    # Ja esta descontada dentro de net_profit() (lucro_passos - taxa_fechamento).
    # Nao descontar a taxa de abertura outra vez: ela ja saiu do saldo ao ativar.
    profit = net_profit(order["entry"], price, order["side"], qty)
    taxa_fechamento_real = taxa_fechamento_estimada(price, qty)
    target, trailing = trailing_prices(order, price)
    state["orders"] = [o for o in state["orders"] if o["id"] != order["id"]]
    state["realized_profit"] = round(state["realized_profit"] + profit, 6)
    if effective_mode() in ("PAPEL", "TESTE"):
        # Saldo PAPEL = inicial + lucro liquido (ja com taxa de fecho)
        # - taxas de abertura ja pagas ao ativar. Nunca reseta a 0.
        state["paper_balance"] = round(settings["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
    state["history"].insert(0, {
        "id": order["id"],
        "side": order["side"],
        "entry": order["entry"],
        "exit": round_price(price),
        "qty": qty,
        "profit": round(profit, 6),
        "taxa_abertura": round(order.get("taxa_abertura", 0.0), 6),
        "taxa_fechamento": round(taxa_fechamento_real, 6),
        "target": None if target is None else round_price(target),
        "trailing": None if trailing is None else round_price(trailing),
        "reason": reason,
        "closed_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
    })
    # A ACTIVE fechou: repoe 1 do mesmo lado para voltar a QTD PENDING.
    # A troca da mais distante do lado oposto (abaixo) nao aumenta o total:
    # fecha 1 e nasce 1 no lugar.
    nasce_nova(order["side"])
    farthest_pending_close_on_opposite_close(order["side"], order["entry"])
    state["message"] = order["side"] + " fechada a mercado: " + reason


def close_in_real(order, price):
    # Em REAL fecha a mercado reduceOnly. Em PAPEL / TESTE simula.
    if effective_mode() != "REAL":
        return True
    exchange = get_exchange()
    if exchange is None:
        return False
    try:
        side = "sell" if order["side"] == "LONG" else "buy"
        exchange.create_market_order(state["settings"]["symbol"], side, order["qty"], {"reduceOnly": True})
        return True
    except Exception:
        return False


def open_in_real(order, price):
    # So a ativa entra, a limite IOC, no milissegundo em que ativar, sem ordem esquecida.
    # Em PAPEL / TESTE simula a entrada.
    if effective_mode() != "REAL":
        return True
    exchange = get_exchange()
    if exchange is None:
        return False
    try:
        side = "buy" if order["side"] == "LONG" else "sell"
        exchange.create_limit_order(state["settings"]["symbol"], side, order["qty"], round_price(price), {"timeInForce": "IOC", "reduceOnly": False})
        return True
    except Exception:
        return False


def try_activate(price):
    if state["closing_only"]:
        return False
    settings = state["settings"]
    # Maximo 3 ativas no total. Na pratica, nunca duas na mesma direcao,
    # logo o teto de 3 nunca e ultrapassado por duplicado.
    total_active = len([o for o in state["orders"] if o["status"] == "ACTIVE"])
    if total_active >= MAX_ACTIVE_TOTAL:
        return False
    activated_any = False
    for side in ("LONG", "SHORT"):
        pendings = pending_orders(side)
        if not pendings:
            continue
        nearest = pendings[0]
        # Ativar por atravessamento: LONG preco >= ordem, SHORT preco <= ordem.
        reached = crossed_activation(nearest, price)
        if not reached:
            continue
        existing = active_order(side)
        if existing is not None:
            # Nunca duas ativas na mesma direcao. Se ha uma ativa a sangrar,
            # nenhuma outra dessa direcao ativa ao toque: fica pendente a seguir
            # o preco em saltos ate a sangrar fechar.
            continue
        if not open_in_real(nearest, price):
            continue
        nearest["status"] = "ACTIVE"
        nearest["entry"] = nearest["price"]
        nearest["best_price"] = nearest["price"]
        # CORRECAO DAS TAXAS - AO ATIVAR, PAGA TAXA. JA FOI PAGA.
        # taxa_abertura = preco_entrada * qty * taxa_maker (0,02%).
        # Deduct do saldo agora, marca taxa_abertura_paga = True.
        # Em REAL a Bybit cobra; em PAPEL / TESTE abate-se do saldo PAPEL.
        # Nunca descontar outra vez na trava, no lucro vivo ou ao fechar.
        nearest["taxa_abertura"] = taxa_abertura_para(nearest["entry"], nearest["qty"])
        nearest["taxa_abertura_paga"] = True
        if effective_mode() in ("PAPEL", "TESTE"):
            state["taxas_abertura_pagas"] = round(state["taxas_abertura_pagas"] + nearest["taxa_abertura"], 6)
            state["paper_balance"] = round(state["settings"]["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
        activated_any = True
        # Quando uma ativa, nao nasce nada. Fica 1 ACTIVE + (QTD-1) PENDING.
        # So nasce 1 quando a ACTIVE fechar (em close_active).
    return activated_any


def update_trailing_and_close(price):
    # PRIMEIRO: verificar fechar por atravessamento / trava, antes de mover.
    # Trava: arma quando lucro_passos - taxa_fechamento >= 0. Depois de armada, guarda melhor preco,
    # segue o preco a cada tick em lucro liquido, e se recuou 1 tick do melhor,
    # fecha a mercado no milissegundo. Se atravessou o alvo, a trava ja esta
    # armada e segue o preco; o fecho acontece na reversao de 1 tick, com lucro.
    # So fecha se lucro liquido > 0 depois da taxa de fechamento. Nunca fecha no negativo.
    changed = False
    for side in ("LONG", "SHORT"):
        order = active_order(side)
        if order is None:
            continue
        target, trailing = trailing_prices(order, price)
        order["target_price"] = target
        order["trailing_price"] = trailing
        should_close = False
        if trailing is not None:
            if side == "LONG" and price <= trailing:
                should_close = True
            if side == "SHORT" and price >= trailing:
                should_close = True
        if should_close:
            profit = net_profit(order["entry"], price, side, order["qty"])
            if profit > 0:
                if close_in_real(order, price):
                    close_active(order, price, "Trava")
                    changed = True
    return changed


def check_crossing_cycle(price):
    # CORRECAO 4 - PASSO 2 e 3: primeiro fecha, depois ativa, na mesma
    # volta, com o MESMO preco_atual. So depois (em engine_tick, passo 4)
    # e que as pendentes movem. Nunca move antes de verificar.
    # Repete ate estabilizar, para um salto grande ativar, fechar e ativar
    # a seguinte nas mesmas circunstancias, sem duplicar e sem mover antes.
    for _ in range(10):
        closed = update_trailing_and_close(price)
        activated = try_activate(price)
        if not closed and not activated:
            return
        # Se fechou, a proxima volta ja pode ativar a seguinte atravessada.


def refresh_live_profit(price):
    live = 0.0
    for order in state["orders"]:
        if order["status"] == "ACTIVE" and order["entry"] is not None:
            # Lucro vivo = lucro_passos - taxa_fechamento_estimada.
            # A taxa de abertura ja foi paga ao ativar, nao desconta outra vez.
            live += net_profit(order["entry"], price, order["side"], order["qty"])
    state["live_profit"] = round(live, 6)


def check_target(price):
    settings = state["settings"]
    # Total liquido = realizado + vivo - taxas de abertura ja pagas.
    total = state["realized_profit"] + state["live_profit"] - state["taxas_abertura_pagas"]
    if total >= settings["target_profit"] and settings["target_profit"] > 0:
        if not state["closing_only"]:
            state["closing_only"] = True
            state["message"] = "Meta atingida. Modo FECHAR SO: nao abre mais, nao ativa mais."
    if state["closing_only"] and active_order("LONG") is None and active_order("SHORT") is None:
        state["running"] = False
        state["closing_only"] = False
        state["message"] = "Meta atingida. Ciclo parado sozinho."


def enforce_hard_cap():
    # Teto duro: nunca mais que QTD_POR_LADO por lado, contando PENDING + ACTIVE.
    settings = state["settings"]
    for side in ("LONG", "SHORT"):
        rows = [o for o in state["orders"] if o["side"] == side]
        if len(rows) <= settings["orders_per_side"]:
            continue
        pendings = pending_orders(side)
        while len(rows) > settings["orders_per_side"] and pendings:
            farthest = pendings.pop()
            state["orders"] = [o for o in state["orders"] if o["id"] != farthest["id"]]
            rows = [o for o in state["orders"] if o["side"] == side]


def engine_tick():
    with state_lock:
        # CORRECAO 4 - ORDEM EXATA, UMA SO LEITURA:
        # 1. Le preco_atual UMA VEZ. Este valor e guardado e reutilizado
        #    em toda a volta: Dashboard, Mercado, ativar, fechar, trava.
        #    Ref = preco_atual. Nunca outra leitura nesta volta.
        preco_atual = get_preco()
        if preco_atual is None:
            return
        price = preco_atual
        previous = state["price"]
        state["previous_price"] = previous
        state["price"] = price
        state["preco_atual"] = preco_atual
        state["last_price_at"] = time.strftime("%H:%M:%S", time.localtime())
        state["price_history"].append({"t": state["last_price_at"], "price": price})
        state["price_history"] = state["price_history"][-240:]
        refresh_live_profit(price)
        if not state["running"]:
            return
        if state["closing_only"]:
            update_trailing_and_close(price)
            refresh_live_profit(price)
            check_target(price)
            return
        # 2. Verifica fechar primeiro, depois ativar, por atravessamento,
        #    com o mesmo preco_atual. 3. Fecha e nasce a substituta, sem
        #    duplicado, sem mesmo preco do oposto (dentro de close_active /
        #    nasce_nova / farthest...). 4. SO DEPOIS move as pendentes,
        #    se o preco andou 1 passo inteiro contra elas.
        limpa_duplicados()
        check_crossing_cycle(preco_atual)
        follow_pending(preco_atual)
        refresh_live_profit(price)
        enforce_hard_cap()
        limpa_duplicados()
        check_target(price)


def engine_loop():
    while True:
        try:
            engine_tick()
        except Exception:
            pass
        time.sleep(PRICE_POLL_SECONDS)


def public_state():
    settings = state["settings"]
    balance = state["paper_balance"]
    if effective_mode() == "REAL":
        real = real_available_balance(settings["symbol"])
        if real is not None:
            balance = real
    if effective_mode() in ("PAPEL", "TESTE"):
        # Saldo PAPEL = inicial + realizado (ja com taxa de fecho) - aberturas ja pagas.
        balance = round(settings["initial_paper_balance"] + state["realized_profit"] - state["taxas_abertura_pagas"], 6)
    # Total liquido = realizado + vivo - taxas de abertura ja pagas.
    total = round(state["realized_profit"] + state["live_profit"] - state["taxas_abertura_pagas"], 6)
    maker_fee, taker_fee = current_fees()
    return {
        "running": state["running"],
        "closing_only": state["closing_only"],
        "price": state["price"],
        "preco_atual": state["price"],
        "entry_price": state["entry_price"],
        "last_reference_price": state.get("last_reference_price"),
        # Ref = preco_atual: Dashboard e Mercado usam o mesmo valor.
        "reference_price": state["price"],
        "last_price_at": state["last_price_at"],
        "message": state["message"],
        "settings": settings,
        "saved_mode": settings["mode"],
        "effective_mode": effective_mode(),
        "mode_warning": mode_warning(),
        "maker_fee": maker_fee,
        "taker_fee": taker_fee,
        "balance": balance,
        "realized_profit": state["realized_profit"],
        "live_profit": state["live_profit"],
        "taxas_abertura_pagas": state["taxas_abertura_pagas"],
        "total_profit": total,
        "orders": state["orders"],
        "open": [o for o in state["orders"] if o["status"] == "ACTIVE"],
        "history": state["history"],
        "price_history": state["price_history"],
    }


@app.route("/")
def index():
    return render_template_string(PAGE)


@app.route("/api/state")
def api_state():
    response = jsonify(public_state())
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@app.route("/api/start", methods=["POST"])
def api_start():
    with state_lock:
        if state["running"]:
            return jsonify({"ok": True, "message": "Ja esta a operar."})
        # Primeiro vai buscar preco, tenta 3 vezes, depois constroi grid.
        price = None
        for _ in range(3):
            price = get_preco()
            if price is not None and price > 0:
                break
            time.sleep(PRICE_POLL_SECONDS)
        if price is None or price <= 0:
            return jsonify({"ok": False, "message": "Sem preco da Bybit. Tenta outra vez."}), 503
        if effective_mode() == "REAL":
            # No INICIAR, em REAL: aplica modo hedge e leverage, cancela limites BTC.
            try:
                exchange = get_exchange()
                if exchange is not None:
                    try:
                        exchange.set_position_mode(True, state["settings"]["symbol"])
                    except Exception:
                        pass
                    try:
                        exchange.set_leverage(state["settings"]["leverage"], state["settings"]["symbol"])
                    except Exception:
                        pass
                    exchange.cancel_all_orders(state["settings"]["symbol"])
            except Exception:
                pass
        state["entry_price"] = price
        state["price"] = price
        state["previous_price"] = price
        state["last_reference_price"] = price
        state["orders"] = build_grid(price)
        state["history"] = []
        state["realized_profit"] = 0.0
        state["live_profit"] = 0.0
        state["taxas_abertura_pagas"] = 0.0
        state["paper_balance"] = state["settings"]["initial_paper_balance"]
        state["running"] = True
        state["closing_only"] = False
        state["message"] = "Grid construido a entrada = preco atual. A operar."
        return jsonify({"ok": True, "message": state["message"]})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    with state_lock:
        state["running"] = False
        state["closing_only"] = False
        # PARAR nao fecha posicoes abertas na Bybit: deixa as ativas como estao,
        # para nao fechar no negativo.
        state["message"] = "Parado. Ativas na Bybit ficam como estao."
        return jsonify({"ok": True, "message": "Parado."})


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        with state_lock:
            merged = dict(state["settings"])
            merged.update(data)
            # Guarda exatamente o modo recebido em Ajustes.
            # /api/state devolve esse modo guardado (settings.mode / saved_mode)
            # e o modo efetivo. Nunca muda de modo sozinho sem Guardar.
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
  // CORRECAO 1 no frontend: um so preco. preco_atual do /api/state
  // e o mesmo valor do loop. Ref = preco_atual, em todo o lado.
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
  // CORRECAO DAS TAXAS: lucro vivo = lucro_passos - taxa_fechamento.
  // A taxa de abertura ja foi paga ao ativar, nao desconta outra vez.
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
"""


if __name__ == "__main__":
    threading.Thread(target=engine_loop, daemon=True).start()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
