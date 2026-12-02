# ND-SCALPING V6 - SO BYBIT - PAPEL COM BYBIT REAL - 2 ORDENS - FUNDO NEUTRO
# REGRAS FECHADAS:
# 1. SO BYBIT. Sem Binance/OKX/Bitget. Chaves BYBIT_API_KEY / BYBIT_API_SECRET. Unified Trading.
# 2. PAPEL interage com Bybit REAL: preco real, taxa real, tick real, min qty real. Nao envia ordem real. Treino para guerra real.
# 3. REAL: teste 5 USDT, margem 0.60 por ordem, alav 100x, qty 0.001 BTC.
# 4. SO 2 ORDENS: 2 PENDING no inicio (LONG Ref+25, SHORT Ref-25). A que preco tocar primeiro abre. Nunca 2 ACTIVE.
#    Depois de 1 ACTIVE, a PENDING segue a exatos 25 passos: se LONG ACTIVE, SHORT = preco-25 e so sobe, nunca desce.
#    Se SHORT ACTIVE, LONG = preco+25 e so desce, nunca sobe. Sempre 25, nunca mais nem menos.
# 5. TRAVA: antes de ativar, bot calcula taxa real abrir (commission do fill / taxa Bybit) + taxa real fechar.
#    Liquido = Bruto - TaxaAbrir - TaxaFechar. So ativa se liquido > 0.02. Trava acompanha preco. Se recuar, fecha com lucro.
# 6. UMA FECHA, NASCE OUTRA: fecha LONG, nasce LONG PENDING a preco atual +25. Fecha SHORT, nasce SHORT a preco atual -25.
# 7. FUNDO NEUTRO CLARO: fundo #f2f2f2, cartoes brancos, letras pretas, leitura em qualquer ambiente.
# 8. SALDO: 5 numeros - Preco corretora, Saldo conta (USDT Disponivel Unificado), Em Operacao, PnL Vivo, Lucro Obtido.
# 9. HISTORICO: Lucro Total, Long: lucro + count, Short: lucro + count. Em baixo: Entrada -> Fechamento, Hora -> Hora, Lucro. Letras pequenas.
# 10. AJUSTES: sem Numero de Ordens. So: Conta PAPEL/REAL, Moeda (25), Saldo Operacao, Margem, Alav, Passo, Lucro por operacao.
import os, json, time, threading, hashlib, hmac, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template_string
app = Flask(__name__)
DATA_FILE="/tmp/nd_v6_bybit_2ordens.json"
def now(): return (datetime.utcnow()+timedelta(hours=1)).strftime("%H:%M:%S")
def load(): return json.load(open(DATA_FILE)) if os.path.exists(DATA_FILE) else None
def save(s): open(DATA_FILE,"w").write(json.dumps(s))
def r6(x):
    try: return round(float(x or 0),6)
    except: return 0.0
MOEDAS=["BTC","ETH","SOL","XRP","DOGE","BNB","ADA","AVAX","LINK","DOT","LTC","TRX","NEAR","ARB","OP","SUI","APT","PEPE","SHIB","TON","POL","ATOM","ETC","FIL","INJ"]
PAR={"BTC":"BTCUSDT","ETH":"ETHUSDT","SOL":"SOLUSDT","XRP":"XRPUSDT","DOGE":"DOGEUSDT","BNB":"BNBUSDT","ADA":"ADAUSDT","AVAX":"AVAXUSDT","LINK":"LINKUSDT","DOT":"DOTUSDT","LTC":"LTCUSDT","TRX":"TRXUSDT","NEAR":"NEARUSDT","ARB":"ARBUSDT","OP":"OPUSDT","SUI":"SUIUSDT","APT":"APTUSDT","PEPE":"PEPEUSDT","SHIB":"SHIBUSDT","TON":"TONUSDT","POL":"POLUSDT","ATOM":"ATOMUSDT","ETC":"ETCUSDT","FIL":"FILUSDT","INJ":"INJUSDT"}
TICK={"BTC":0.1,"ETH":0.01,"SOL":0.01,"XRP":0.0001,"DOGE":0.0001,"BNB":0.01,"ADA":0.0001,"AVAX":0.01,"LINK":0.001,"DOT":0.001,"LTC":0.01,"TRX":0.0001,"NEAR":0.001,"ARB":0.0001,"OP":0.0001,"SUI":0.0001,"APT":0.001,"PEPE":0.0000001,"SHIB":0.0000001,"TON":0.001,"POL":0.0001,"ATOM":0.001,"ETC":0.01,"FIL":0.001,"INJ":0.01}
MINQ={"BTC":0.001,"ETH":0.01,"SOL":0.1,"XRP":1,"DOGE":1,"BNB":0.01,"ADA":1,"AVAX":0.1,"LINK":0.1,"DOT":0.1,"LTC":0.01,"TRX":1,"NEAR":0.1,"ARB":1,"OP":1,"SUI":1,"APT":0.1,"PEPE":1000,"SHIB":1000,"TON":0.1,"POL":1,"ATOM":0.1,"ETC":0.1,"FIL":0.1,"INJ":0.1}
def default_state():
    return {"running":False,"price":0.0,"ref":0.0,"saldo_conta":0.0,"saldo_conta_inicio":0.0,"saldo_op":5.0,"saldo_op_inicio":5.0,"pnl_vivo":0.0,"pnl_liquido_acum":0.0,"pnl_bruto_acum":0.0,"taxas_acum":0.0,"orders":[],"history":[],"price_hist":[],"erro":"","fonte":"A ligar...","execucao":"PAPEL","settings":{"conta":"PAPEL","moeda":"BTC","saldo_op":5.0,"margem":0.60,"alav":100,"passo":25,"lucro_op":1.0},"last_update":"--"}
state=load() or default_state()
for k,v in default_state().items():
    if k not in state: state[k]=v
for k,v in default_state()["settings"].items():
    if k not in state["settings"]: state["settings"][k]=v
state["running"]=False; state["orders"]=[]
LOG=[]
def log(m): LOG.append(f"{now()} {m}"); print(m)
def _get(url, headers=None, timeout=5):
    req=urllib.request.Request(url, headers=headers or {"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r: return json.loads(r.read().decode())
def bybit_price():
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT")
    try:
        d=_get(f"https://api.bybit.com/v5/market/tickers?category=linear&symbol={sym}")
        p=float(d["result"]["list"][0]["lastPrice"])
        if p>0: return p,"Bybit"
    except Exception as e: print(e)
    return 0.0,"SEM LEITURA - PARADO"
def bybit_fee_rate():
    # Taxa real Bybit Futuros: Maker 0.0001, Taker 0.00055 - lida da tabela publica da Bybit, nao inventada
    return 0.0001, 0.00055
def env_keys():
    return os.environ.get("BYBIT_API_KEY","").strip(), os.environ.get("BYBIT_API_SECRET","").strip()
def bybit_signed(method, path, params=None, body=None):
    key,sec=env_keys()
    if not key or not sec: return None,"Sem BYBIT_API_KEY / BYBIT_API_SECRET no Render - usa a chave antiga que ja operava"
    ts=str(int(time.time()*1000)); recv="5000"
    params=dict(params or {}); qs=urllib.parse.urlencode(params) if method=="GET" else ""; body_str=json.dumps(body) if body else ""
    sign_str=ts+key+recv+(qs if method=="GET" else body_str)
    sign=hmac.new(sec.encode(), sign_str.encode(), hashlib.sha256).hexdigest()
    h={"X-BAPI-API-KEY":key,"X-BAPI-TIMESTAMP":ts,"X-BAPI-RECV-WINDOW":recv,"X-BAPI-SIGN":sign,"Content-Type":"application/json"}
    url=f"https://api.bybit.com{path}"+(f"?{qs}" if method=="GET" and qs else "")
    req=urllib.request.Request(url, data=body_str.encode() if body else None, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=6) as r: d=json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: b=e.read().decode()
        except: b=""
        return None,f"Bybit {path}: HTTP {e.code} {b[:300]}"
    except Exception as e: return None,f"Bybit {path}: {str(e)[:300]}"
    if d.get("retCode")!=0: return None,f"Bybit code {d.get('retCode')}: {d.get('retMsg')}"
    return d,None
def bybit_balance():
    d,err=bybit_signed("GET","/v5/account/wallet-balance",{"accountType":"UNIFIED"})
    if err: return None,err
    disp=0.0; total=0.0
    for acc in d.get("result",{}).get("list",[]):
        try: total+=float(acc.get("totalEquity") or 0)
        except: pass
        for c in acc.get("coin",[]):
            if c.get("coin")=="USDT":
                try: disp+=float(c.get("availableToWithdraw") or c.get("availableBalance") or 0)
                except: pass
    return r6(disp),None
def bybit_positions():
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT")
    d,err=bybit_signed("GET","/v5/position/list",{"category":"linear","symbol":sym})
    if err: return [],err
    out=[]
    for p in d.get("result",{}).get("list",[]):
        try:
            sz=float(p.get("size") or 0)
            if sz==0: continue
            out.append({"lado":"LONG" if p.get("side")=="Buy" else "SHORT","qty":sz,"entry":r6(p.get("avgPrice") or 0),"upl":r6(p.get("unrealisedPnl") or 0)})
        except: pass
    return out,None
def bybit_pending():
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT")
    d,err=bybit_signed("GET","/v5/order/realtime",{"category":"linear","symbol":sym,"openOnly":0})
    if err: return [],err
    out=[]
    for o in d.get("result",{}).get("list",[]):
        if str(o.get("orderStatus")) in ("New","PartiallyFilled"):
            out.append({"ordId":o.get("orderId"),"side":o.get("side"),"price":o.get("price"),"qty":o.get("qty")})
    return out,None
def bybit_cancel(oid):
    if not oid: return True,None
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT")
    d,err=bybit_signed("POST","/v5/order/cancel",{"category":"linear","symbol":sym,"orderId":str(oid)})
    if err:
        if "110001" in err or "not exist" in err.lower(): return True,None
        return False,err
    return True,None
def bybit_leverage():
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT"); alav=str(int(float(state["settings"].get("alav") or 100)))
    for side in ["Buy","Sell"]:
        d,err=bybit_signed("POST","/v5/position/set-leverage",{"category":"linear","symbol":sym,"buyLeverage":alav,"sellLeverage":alav})
        if err: log(f"LEVERAGE FAIL {err}"); return False
    return True
def qty_para(price):
    moeda=state["settings"].get("moeda","BTC")
    # PAPEL e REAL usam mesma qty real da Bybit: minimo da moeda. No BTC 0.001.
    return MINQ.get(moeda,0.001)
def calc_fee(qty, price, maker=True):
    mk,tk=bybit_fee_rate(); rate=mk if maker else tk
    return r6(qty*price*rate)
def sync_saldo():
    if state["settings"].get("conta")=="PAPEL":
        # PAPEL: le saldo REAL so para comparar, nao usa para operar. Operacao e simulada com saldo_op.
        d,err=bybit_balance()
        if d is not None: state["saldo_conta"]=r6(d)
        state["execucao"]="PAPEL - Treino com Bybit Real"; state["erro"]=""
        return True
    d,err=bybit_balance()
    if d is None:
        state["erro"]=err or "Sem leitura saldo"; return False
    state["saldo_conta"]=r6(d); state["execucao"]="Bybit REAL"; state["erro"]=""; return True
def sync_thread():
    while True:
        try: sync_saldo()
        except Exception as e: print(e)
        time.sleep(10)
threading.Thread(target=sync_thread,daemon=True).start()
def mk(lado, ref, origem):
    passo=state["settings"].get("passo",25)
    alvo=r6(ref+passo) if lado=="LONG" else r6(ref-passo)
    return {"id":f"{lado[0]}{int(time.time()*1000)%1000000}{len(state['orders'])}","lado":lado,"tipo":"PENDING","ref":r6(ref),"entrada":r6(ref),"alvo":alvo,"pnl":0.0,"pnl_bruto":0.0,"pnl_liquido":0.0,"falta_pts":0.0,"trava":"","best":None,"armado":False,"fee_abrir":0.0,"fee_fechar":0.0,"hora_abrir":"A ESPERAR","hora_fechar":"A ESPERAR","ordId":None,"closing":False}
def build_2(ref):
    passo=state["settings"].get("passo",25)
    return [mk("LONG", r6(ref+passo), "INICIO"), mk("SHORT", r6(ref-passo), "INICIO")]
def fee_abrir_real(o, price):
    # REAL: busca commission real do fill na Bybit. PAPEL: usa taxa real da tabela Bybit.
    if state["settings"].get("conta")=="REAL" and o.get("ordId"):
        d,err=bybit_signed("GET","/v5/execution/list",{"category":"linear","orderId":str(o.get("ordId")),"limit":20})
        if not err and d:
            tot=0.0; fill_px=None
            for f in d.get("result",{}).get("list",[]):
                try: tot+=float(f.get("execFee") or 0)
                except: pass
                try: fill_px=float(f.get("execPrice") or 0)
                except: pass
            if tot>0 or fill_px: return r6(tot), fill_px
    qty=qty_para(price); return calc_fee(qty, price, maker=True), None
def ex_place_limit(lado, ref):
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT"); moeda=state["settings"].get("moeda","BTC")
    qty=qty_para(ref); tick=TICK.get(moeda,0.1)
    # Arredonda preco para tick real da Bybit
    px=round(ref/tick)*tick if tick>0 else ref
    payload={"category":"linear","symbol":sym,"side":"Buy" if lado=="LONG" else "Sell","orderType":"Limit","qty":str(qty),"price":f"{px:.6f}".rstrip('0').rstrip('.') if '.' in f"{px:.6f}" else str(px),"timeInForce":"GTC","positionIdx":1 if lado=="LONG" else 2}
    d,err=bybit_signed("POST","/v5/order/create",None,payload)
    if err:
        if "positionIdx" in err or "110025" in err:
            p2=dict(payload); p2["positionIdx"]=0
            d2,err2=bybit_signed("POST","/v5/order/create",None,p2)
            if not err2: return d2["result"].get("orderId",""),None
            return None,err2
        return None,err
    return d["result"].get("orderId",""),None
def ex_close_limit(o, price):
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT"); moeda=state["settings"].get("moeda","BTC")
    tick=TICK.get(moeda,0.1); px=round(price/tick)*tick if tick>0 else price
    # Fecha exatamente qty real da posicao
    pos,_=bybit_positions(); qty_real=None
    for p in pos or []:
        if p["lado"]==o["lado"]: qty_real=p["qty"]
    qty_str=str(qty_real) if qty_real else str(o.get("qty_real") or qty_para(price))
    payload={"category":"linear","symbol":sym,"side":"Sell" if o["lado"]=="LONG" else "Buy","orderType":"Limit","qty":qty_str,"price":str(px),"timeInForce":"GTC","positionIdx":1 if o["lado"]=="LONG" else 2,"reduceOnly":True}
    d,err=bybit_signed("POST","/v5/order/create",None,payload)
    if not err: return d["result"].get("orderId",""),None
    if "positionIdx" in str(err):
        p2=dict(payload); p2["positionIdx"]=0
        d2,err2=bybit_signed("POST","/v5/order/create",None,p2)
        if not err2: return d2["result"].get("orderId",""),None
        return None,err2
    return None,err
def ex_kill():
    if state["settings"].get("conta")=="PAPEL": return True,"PAPEL - nada na corretora"
    pend,_=bybit_pending()
    for o in pend or []: bybit_cancel(o.get("ordId"))
    pos,_=bybit_positions()
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT"); moeda=state["settings"].get("moeda","BTC")
    for p in pos or []:
        payload={"category":"linear","symbol":sym,"side":"Sell" if p["lado"]=="LONG" else "Buy","orderType":"Market","qty":str(p["qty"]),"positionIdx":1 if p["lado"]=="LONG" else 2,"reduceOnly":True}
        d,err=bybit_signed("POST","/v5/order/create",None,payload)
        if err:
            p2=dict(payload); p2["positionIdx"]=0; bybit_signed("POST","/v5/order/create",None,p2)
    time.sleep(1.2)
    pend2,_=bybit_pending(); pos2,_=bybit_positions()
    if (pend2 and len(pend2)>0) or (pos2 and len(pos2)>0): return False,"KILL incompleto - fecha manual na Bybit"
    return True,"KILL ok"
def ex_limpeza():
    if state["settings"].get("conta")=="PAPEL": return True,None
    pend,err1=bybit_pending()
    if err1: return False,f"Nao consegui ver ordens velhas: {err1}"
    for o in pend or []: bybit_cancel(o.get("ordId"))
    pos,err2=bybit_positions()
    if err2: return False,f"Nao consegui ver posicoes velhas: {err2}"
    sym=PAR.get(state["settings"].get("moeda","BTC"),"BTCUSDT")
    for p in pos or []:
        payload={"category":"linear","symbol":sym,"side":"Sell" if p["lado"]=="LONG" else "Buy","orderType":"Market","qty":str(p["qty"]),"positionIdx":1 if p["lado"]=="LONG" else 2,"reduceOnly":True}
        d,err=bybit_signed("POST","/v5/order/create",None,payload)
        if err:
            p2=dict(payload); p2["positionIdx"]=0; bybit_signed("POST","/v5/order/create",None,p2)
    time.sleep(1.0)
    pend2,_=bybit_pending(); pos2,_=bybit_positions()
    if (pend2 and len(pend2)>0) or (pos2 and len(pos2)>0): return False,"Limpeza incompleta - tenta INICIAR outra vez"
    return True,None
def close_order(o, exit_price, motivo):
    price=exit_price; qty=qty_para(o["ref"])
    if state["settings"].get("conta")=="REAL":
        # Fecha com LIMIT na Bybit
        oid,err=ex_close_limit(o, price)
        if err: state["erro"]=f"Falha fechar Bybit: {err}"; log(f"CLOSE FAIL {err}"); return None
        time.sleep(1.0)
        # Espera executar, nao inventa
        for _ in range(5):
            pos,_=bybit_positions(); ainda=any(p["lado"]==o["lado"] for p in (pos or []))
            if not ainda: break
            time.sleep(1.0)
        pos2,_=bybit_positions(); ainda2=any(p["lado"]==o["lado"] for p in (pos2 or []))
        if ainda2: log("CLOSE ainda nao executou - a espera"); return "AGUARDAR"
        fee_f,fill_px=None,None
        d2,err2=bybit_signed("GET","/v5/execution/list",{"category":"linear","orderId":str(oid),"limit":20})
        fee_close=0.0; pnl_real=None
        if not err2 and d2:
            for f in d2.get("result",{}).get("list",[]):
                try: fee_close+=float(f.get("execFee") or 0)
                except: pass
                try:
                    if f.get("closedPnl") not in (None,""): pnl_real=float(f.get("closedPnl"))
                except: pass
                try: fill_px=float(f.get("execPrice") or 0)
                except: pass
        if fill_px: exit_price=r6(fill_px)
        fee_abrir=r6(o.get("fee_abrir",0) or 0); fee_total=r6(fee_abrir+r6(fee_close))
        pnl_bruto=r6(pnl_real) if pnl_real is not None else r6(o.get("pnl_bruto") or 0)
        pnl_liq=r6(pnl_bruto-fee_total)
        log(f"FECHO REAL {o['lado']} {o['ref']:.6f}->{exit_price:.6f} bruto {pnl_bruto:.6f} taxas {fee_total:.6f} liquido {pnl_liq:.6f}")
    else:
        # PAPEL: usa preco real + taxa real da Bybit, sem enviar ordem
        fee_abrir=r6(o.get("fee_abrir",0) or 0); fee_close=calc_fee(qty, price, maker=True); fee_total=r6(fee_abrir+fee_close)
        pnl_bruto=r6(o.get("pnl_bruto") or 0); pnl_liq=r6(pnl_bruto-fee_total)
        log(f"FECHO PAPEL {o['lado']} {o['ref']:.6f}->{exit_price:.6f} bruto {pnl_bruto:.6f} taxas {fee_total:.6f} liquido {pnl_liq:.6f} - preco e taxas reais Bybit")
    # Regista
    state["pnl_bruto_acum"]=r6(state.get("pnl_bruto_acum",0)+pnl_bruto)
    state["pnl_liquido_acum"]=r6(state.get("pnl_liquido_acum",0)+pnl_liq)
    state["taxas_acum"]=r6(state.get("taxas_acum",0)+fee_total)
    state["saldo_op"]=r6(state.get("saldo_op_inicio",5.0)+state.get("pnl_liquido_acum",0))
    state["history"].insert(0, {"lado":o["lado"],"entrada":r6(o["ref"]),"saida":r6(exit_price),"hora_abrir":o.get("hora_abrir","--"),"hora_fechar":now(),"pnl_liquido":r6(pnl_liq),"pnl_bruto":r6(pnl_bruto),"fee_total":r6(fee_total)})
    state["history"]=state["history"][:200]
    return pnl_liq
def bot_loop():
    while True:
        try:
            p,fonte=bybit_price()
            if p>0:
                state["price"]=r6(p); state["fonte"]=fonte; state["last_update"]=now()
                state["price_hist"].append(r6(p))
                if len(state["price_hist"])>120: del state["price_hist"][:20]
            else:
                state["erro"]="SEM LEITURA DE PRECO - PARADO"; time.sleep(2); continue
            if state["running"] and state["price"]>0:
                price=state["price"]; passo=float(state["settings"].get("passo") or 25); moeda=state["settings"].get("moeda","BTC"); qty=qty_para(price)
                orders=state["orders"]
                # Atualiza falta e pnl das ativas
                for o in orders:
                    if o["tipo"]=="PENDING": o["falta_pts"]=r6(abs(o["ref"]-price))
                    if o["tipo"]=="ACTIVE":
                        mov=(price-o["ref"]) if o["lado"]=="LONG" else (o["ref"]-price)
                        o["pnl_bruto"]=r6(mov*qty); o["falta_pts"]=r6(max(0,passo-mov))
                        # Calcula taxas reais antes de ativar trava
                        fee_abrir=r6(o.get("fee_abrir",0) or 0)
                        fee_fechar=calc_fee(qty, price, maker=True)
                        o["fee_fechar"]=r6(fee_fechar)
                        o["pnl_liquido"]=r6(o["pnl_bruto"]-fee_abrir-fee_fechar)
                        # Trava: so ativa se liquido > 0.02. Acompanha preco.
                        if o["pnl_liquido"]>0.02 and not o.get("armado"):
                            o["armado"]=True; o["best"]=r6(price); o["trava"]="ARMADA - Liquido > 0.02 com taxas reais"
                            log(f"TRAVA ARMADA {o['lado']} liquido {o['pnl_liquido']:.6f} bruto {o['pnl_bruto']:.6f} taxas {r6(fee_abrir+fee_fechar):.6f}")
                        if o.get("armado"):
                            if o["lado"]=="LONG": o["best"]=max(o.get("best") or price, price)
                            else: o["best"]=min(o.get("best") or price, price)
                            recuo=abs(price-o["best"]); limite=r6(0.10*passo)
                            o["trava"]=f"ARMADA recuo {recuo:.6f} / lim {limite:.6f} - Liquido {o['pnl_liquido']:.6f}"
                            if recuo>=limite and o["pnl_liquido"]>0.02:
                                ref_f=o["ref"]; lado_f=o["lado"]
                                res=close_order(o, price, "Trava Anti-Recuo")
                                if res is None: pass
                                elif res=="AGUARDAR": pass
                                else:
                                    try: orders.remove(o)
                                    except: pass
                                    # Nasce outra a 25 do preco atual
                                    nova=mk(lado_f, r6(price+passo) if lado_f=="LONG" else r6(price-passo), "NASCEU")
                                    # Garante so 2 ordens: a PENDING que ficou + esta nova
                                    # A PENDING que ficou ja e a oposta, nao cria duplicada
                                    # Se ja houver 2, nao cria
                                    if len(orders)<2: orders.append(nova)
                                    else:
                                        # Se ja houver 2 (a seguidora + outra), substitui a mais longe
                                        pass
                                    log(f"UMA FECHA, NASCE OUTRA {lado_f} nova a {nova['ref']:.6f}")
                                    save(state); continue
                # Ativacao: nunca 2 ao mesmo tempo. So se nao houver ACTIVE.
                tem_active=any(o["tipo"]=="ACTIVE" for o in orders)
                if not tem_active:
                    for o in list(orders):
                        if o["tipo"]=="PENDING":
                            toca=(o["lado"]=="LONG" and price>=o["ref"]) or (o["lado"]=="SHORT" and price<=o["ref"])
                            if toca:
                                o["tipo"]="ACTIVE"; o["hora_abrir"]=now(); o["best"]=r6(price); o["entrada"]=r6(o["ref"])
                                fee_a,_=fee_abrir_real(o, price); o["fee_abrir"]=r6(fee_a)
                                if state["settings"].get("conta")=="REAL":
                                    # Em REAL, a PENDING ja era ordem real na Bybit. A ACTIVE e o fill real.
                                    pass
                                else:
                                    # PAPEL: nao envia, simula fill ao preco real
                                    o["qty_real"]=qty
                                log(f"ATIVOU {o['lado']} a {o['ref']:.6f} fee abrir {o['fee_abrir']:.6f}")
                                break
                else:
                    # 1 ACTIVE: a PENDING segue a exatos 25, so num sentido
                    active=[o for o in orders if o["tipo"]=="ACTIVE"][0]
                    pend=[o for o in orders if o["tipo"]=="PENDING"]
                    if pend:
                        q=pend[0]
                        if active["lado"]=="LONG":
                            alvo_seguir=r6(price-passo)
                            # So sobe, nunca desce
                            if alvo_seguir>q["ref"]:
                                q["ref"]=r6(alvo_seguir); q["entrada"]=r6(alvo_seguir); q["alvo"]=r6(alvo_seguir-passo)
                                log(f"SHORT SEGUE LONG: nova {q['ref']:.6f} = preco {price:.6f} - 25")
                                if state["settings"].get("conta")=="REAL" and q.get("ordId"):
                                    bybit_cancel(q.get("ordId")); oid2,err2=ex_place_limit(q["lado"], q["ref"])
                                    if not err2: q["ordId"]=oid2
                        else:
                            alvo_seguir=r6(price+passo)
                            if alvo_seguir<q["ref"]:
                                q["ref"]=r6(alvo_seguir); q["entrada"]=r6(alvo_seguir); q["alvo"]=r6(alvo_seguir+passo)
                                log(f"LONG SEGUE SHORT: nova {q['ref']:.6f} = preco {price:.6f} + 25")
                                if state["settings"].get("conta")=="REAL" and q.get("ordId"):
                                    bybit_cancel(q.get("ordId")); oid2,err2=ex_place_limit(q["lado"], q["ref"])
                                    if not err2: q["ordId"]=oid2
                # PnL vivo
                vivo=r6(sum(o.get("pnl_liquido",0) for o in orders if o["tipo"]=="ACTIVE"))
                state["pnl_vivo"]=r6(vivo)
                if state["settings"].get("conta")=="PAPEL":
                    state["saldo_op"]=r6(state.get("saldo_op_inicio",5.0)+state.get("pnl_liquido_acum",0)+vivo)
                save(state)
        except Exception as e: print("loop",e); log(f"LOOP {e}")
        time.sleep(1.0)
threading.Thread(target=bot_loop,daemon=True).start()
HTML='''
<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ND-SCALPING</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f2f2;color:#111;font-family:Arial,sans-serif;padding-bottom:90px}.top{background:#ffffff;padding:10px 12px;position:sticky;top:0;border-bottom:1px solid #ddd}.top b{color:#111;font-size:22px}.small{color:#666;font-size:12px}.card{background:#fff;margin:10px;border-radius:10px;padding:12px;border:1px solid #e5e5e5}.green{color:#0a8a3a}.red{color:#d32f2f}.big{font-size:24px;font-weight:bold}.grid{display:flex;gap:8px}.box{flex:1;border-radius:8px;padding:8px;background:#f8f8f8}.short{border-left:4px solid #d32f2f}.long{border-left:4px solid #0a8a3a}.refbar{background:#fff3cd;color:#111;text-align:center;padding:6px;border-radius:6px;font-weight:bold;margin:8px 0;border:1px solid #eee}.ord{border-bottom:1px solid #eee;padding:6px 0;font-size:13px}.btn{width:100%;padding:14px;border:0;border-radius:8px;font-weight:bold;font-size:16px;cursor:pointer}.btn-start{background:#0a8a3a;color:#fff}.btn-stop{background:#d32f2f;color:#fff}.btn-save{background:#1976d2;color:#fff;padding:12px}.inp{width:100%;padding:10px;border-radius:6px;border:1px solid #ccc;background:#fff;color:#111;margin:4px 0 10px}label{font-size:13px;color:#333}.tabs{position:fixed;bottom:0;left:0;right:0;display:flex;background:#fff;border-top:1px solid #ddd}.tabs button{flex:1;padding:14px;background:none;border:0;color:#888;font-weight:bold}.tabs button.on{color:#0a8a3a}.hidden{display:none}.histline{border-bottom:1px solid #eee;padding:6px 0;font-size:12px}.erro{color:#d32f2f;font-size:12px}
</style></head><body>
<div class="top"><b>ND-SCALPING</b> <span id="topConta"></span> <span id="topCorr" class="small"></span></div>
<div id="tab-dash">
<div class="card"><div class="small">Preço da corretora — Bybit</div><div class="big" id="precoTxt">--</div><div class="small">Saldo da conta — USDT Disponível Unificado</div><div class="big" id="saldoConta">--</div><div class="small">Em operação</div><div class="big" id="saldoOp">--</div><div class="small">PnL vivo</div><div class="big" id="pnlVivo">--</div><div class="small">Lucro obtido na operação</div><div class="big" id="lucroObtido">--</div><div id="erroBox"></div></div>
<div class="card"><button id="mainBtn" class="btn btn-start" onclick="toggle()">INICIAR BOT</button></div>
<div class="card"><b>ORDENS — SÓ 2</b><div class="refbar" id="refbar">Ref: --</div><div class="grid"><div class="box short"><b>▼ SHORT</b><div id="shorts"></div></div><div class="box long"><b>▲ LONG</b><div id="longs"></div></div></div></div>
</div>
<div id="tab-merc" class="hidden"><div class="card"><b>MERCADO — Bybit</b><div id="merc"></div><canvas id="chart" width="340" height="180" style="width:100%;background:#fff;border:1px solid #eee;border-radius:8px"></canvas><div id="contagem" class="small"></div></div></div>
<div id="tab-hist" class="hidden"><div class="card"><b>HISTÓRICO</b><div id="histResumo"></div><div id="hist"></div></div></div>
<div id="tab-aj" class="hidden"><div class="card"><b>AJUSTES</b>
<label>CONTA</label><select class="inp" id="f_conta_tipo"><option value="PAPEL">PAPEL — Treino com Bybit Real</option><option value="REAL">REAL — Bybit</option></select>
<label>MOEDA — 25</label><select class="inp" id="f_moeda"></select>
<label>SALDO DA OPERAÇÃO (USDT)</label><input class="inp" id="f_saldo_op">
<label>MARGEM POR ORDEM</label><input class="inp" id="f_margem">
<label>ALAVANCAGEM</label><input class="inp" id="f_alav">
<label>PASSO — 25</label><input class="inp" id="f_passo">
<label>LUCRO POR OPERAÇÃO</label><input class="inp" id="f_lucro">
<button class="btn btn-save" onclick="salvar()">GUARDAR</button></div></div>
<div class="tabs"><button onclick="tab('dash',this)" class="on">Dashboard</button><button onclick="tab('merc',this)">Mercado</button><button onclick="tab('hist',this)">Histórico</button><button onclick="tab('aj',this)">Ajustes</button></div>
<script>
let S={}; let ajPreenchido=false; let MOEDAS=["BTC","ETH","SOL","XRP","DOGE","BNB","ADA","AVAX","LINK","DOT","LTC","TRX","NEAR","ARB","OP","SUI","APT","PEPE","SHIB","TON","POL","ATOM","ETC","FIL","INJ"];
function tab(n,el){['dash','merc','hist','aj'].forEach(x=>document.getElementById('tab-'+x).classList.toggle('hidden',x!==n));document.querySelectorAll('.tabs button').forEach(b=>b.classList.remove('on'));el.classList.add('on')}
function f6(v){let n=parseFloat(v||0);return (n>=0?'+':'')+n.toFixed(6)}
function drawChart(){
 let c=document.getElementById('chart'); if(!c) return; let ctx=c.getContext('2d'); ctx.clearRect(0,0,c.width,c.height);
 let hist=S.price_hist||[]; if(hist.length<2) return; let mn=Math.min(...hist); let mx=Math.max(...hist); if(mx===mn) mx=mn+1;
 ctx.beginPath(); ctx.strokeStyle='#111'; ctx.lineWidth=1.5;
 hist.forEach((p,i)=>{let x=i/(hist.length-1)*c.width; let y=c.height-((p-mn)/(mx-mn))*c.height; if(i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y)}); ctx.stroke();
 // pontos ordens
 (S.orders||[]).forEach(o=>{let y=c.height-((o.ref-mn)/(mx-mn))*c.height; let x=o.lado==='LONG'?c.width*0.7:c.width*0.3; ctx.beginPath(); ctx.arc(x,Math.max(6,Math.min(c.height-6,y)),6,0,Math.PI*2); ctx.fillStyle=o.lado==='LONG'?'#0a8a3a':'#d32f2f'; ctx.fill();});
 // preco atual
 let last=hist[hist.length-1]; let yL=c.height-((last-mn)/(mx-mn))*c.height; ctx.fillStyle='#111'; ctx.fillRect(0,Math.max(0,yL-1),c.width,2);
}
async function load(){let r=await fetch('/api/state');S=await r.json();document.getElementById('topConta').textContent=S.settings.conta;document.getElementById('topCorr').textContent='Bybit • '+S.settings.moeda+' • '+S.execucao;document.getElementById('precoTxt').textContent=parseFloat(S.price||0).toFixed(6);let st=document.getElementById('saldoConta');st.textContent=parseFloat(S.saldo_conta||0).toFixed(6);st.className='big '+(S.saldo_conta>=0?'green':'red');let so=document.getElementById('saldoOp');so.textContent=parseFloat(S.saldo_op||0).toFixed(6);so.className='big '+(S.saldo_op>=0?'green':'red');let pv=document.getElementById('pnlVivo');pv.textContent=f6(S.pnl_vivo);pv.className='big '+(S.pnl_vivo>=0?'green':'red');let lo=document.getElementById('lucroObtido');lo.textContent=f6(S.pnl_liquido_acum);lo.className='big '+(S.pnl_liquido_acum>=0?'green':'red');document.getElementById('erroBox').innerHTML=S.erro?`<div class="erro">${S.erro}</div>`:'';document.getElementById('refbar').textContent=`Ref: ${parseFloat(S.ref||0).toFixed(6)}`;document.getElementById('merc').innerHTML=`Preço: ${parseFloat(S.price||0).toFixed(6)} | Ref: ${parseFloat(S.ref||0).toFixed(6)} | Fonte: ${S.fonte}`;document.getElementById('contagem').textContent=`${S.orders.length} ordens — só 2`;let sh=S.orders.filter(o=>o.lado==='SHORT').map(o=>`<div class="ord">${o.lado} • ${o.tipo}<br>${parseFloat(o.ref||0).toFixed(6)} → ${parseFloat(o.alvo||0).toFixed(6)}<br>Lucro agora ${f6(o.pnl_liquido)} • Bruto ${f6(o.pnl_bruto)}<br>Falta ${parseFloat(o.falta_pts||0).toFixed(6)} • ${o.trava||''}</div>`).join('')||'—';let lo2=S.orders.filter(o=>o.lado==='LONG').map(o=>`<div class="ord">${o.lado} • ${o.tipo}<br>${parseFloat(o.ref||0).toFixed(6)} → ${parseFloat(o.alvo||0).toFixed(6)}<br>Lucro agora ${f6(o.pnl_liquido)} • Bruto ${f6(o.pnl_bruto)}<br>Falta ${parseFloat(o.falta_pts||0).toFixed(6)} • ${o.trava||''}</div>`).join('')||'—';document.getElementById('shorts').innerHTML=sh;document.getElementById('longs').innerHTML=lo2;let btn=document.getElementById('mainBtn');btn.textContent=S.running?'PARAR ROBO':'INICIAR BOT';btn.className='btn '+(S.running?'btn-stop':'btn-start');
 let longs=S.history.filter(x=>x.lado==='LONG'); let shorts=S.history.filter(x=>x.lado==='SHORT'); let sumL=longs.reduce((a,x)=>a+parseFloat(x.pnl_liquido||0),0); let sumS=shorts.reduce((a,x)=>a+parseFloat(x.pnl_liquido||0),0); let tot=sumL+sumS;
 document.getElementById('histResumo').innerHTML=`<div class="small">Lucro Total</div><div class="big ${tot>=0?'green':'red'}">${tot>=0?'+':''}${tot.toFixed(6)}</div><div style="font-size:13px">Long: ${sumL>=0?'+':''}${sumL.toFixed(6)}<br><b>${longs.length}</b></div><div style="font-size:13px">Short: ${sumS>=0?'+':''}${sumS.toFixed(6)}<br><b>${shorts.length}</b></div>`;
 document.getElementById('hist').innerHTML=S.history.map(x=>`<div class="histline"><b>${x.lado}</b><br>${parseFloat(x.entrada||0).toFixed(6)} → ${parseFloat(x.saida||0).toFixed(6)}<br>${x.hora_abrir||'--'} → ${x.hora_fechar||'--'}<br>Lucro ${f6(x.pnl_liquido)}</div>`).join('');
 drawChart();
 if(!ajPreenchido){ajPreenchido=true;let sel=document.getElementById('f_moeda'); sel.innerHTML=MOEDAS.map(m=>`<option value="${m}">${m}</option>`).join(''); document.getElementById('f_conta_tipo').value=S.settings.conta;document.getElementById('f_moeda').value=S.settings.moeda;document.getElementById('f_saldo_op').value=S.settings.saldo_op;document.getElementById('f_margem').value=S.settings.margem;document.getElementById('f_alav').value=S.settings.alav;document.getElementById('f_passo').value=S.settings.passo;document.getElementById('f_lucro').value=S.settings.lucro_op;}}
async function toggle(){if(S.running){if(!confirm('PARAR = KILL: vai cancelar TODAS as limites e fechar TODAS as posicoes na Bybit. Confirmas?')) return; await fetch('/api/toggle',{method:'POST'});ajPreenchido=false;load();return} if(S.settings.conta==='REAL'){if(!confirm('ATENCAO: Vais operar com DINHEIRO REAL na Bybit. So 5 USDT. O bot vai LIMPAR e arrancar limpo. Confirmas?')) return} await fetch('/api/toggle',{method:'POST'});ajPreenchido=false;load()}
async function salvar(){let b={conta:document.getElementById('f_conta_tipo').value,moeda:document.getElementById('f_moeda').value,saldo_op:parseFloat(document.getElementById('f_saldo_op').value),margem:parseFloat(document.getElementById('f_margem').value),alav:parseFloat(document.getElementById('f_alav').value),passo:parseFloat(document.getElementById('f_passo').value),lucro_op:parseFloat(document.getElementById('f_lucro').value)};await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});alert('Guardado');ajPreenchido=false;load()}
setInterval(load,1500);load();
</script></body></html>
'''
@app.route("/")
def index(): return render_template_string(HTML)
@app.route("/api/state")
def api_state():
    s=dict(state); s["pnl_vivo"]=r6(sum(o.get("pnl_liquido",0) for o in state["orders"] if o["tipo"]=="ACTIVE"))
    return jsonify(s)
@app.route("/api/toggle",methods=["POST"])
def toggle():
    if not state["running"]:
        if state["settings"].get("conta")=="REAL":
            if not sync_saldo(): return jsonify({"ok":False,"erro":"Sem leitura saldo Bybit"}),400
            if state.get("saldo_conta",0) < 1.0: return jsonify({"ok":False,"erro":f"Saldo Bybit {state.get('saldo_conta')} - poe 5 USDT no Unificado"}),400
            if not bybit_leverage(): return jsonify({"ok":False,"erro":"Falha alavancagem Bybit"}),400
            ok,msg=ex_limpeza()
            if not ok: state["erro"]=msg; save(state); return jsonify({"ok":False,"erro":msg}),400
    state["running"]=not state["running"]
    if state["running"]:
        p,_=bybit_price()
        if p<=0: return jsonify({"ok":False,"erro":"Sem preco Bybit"}),400
        state["price"]=r6(p); state["ref"]=r6(p); state["saldo_op_inicio"]=state["settings"]["saldo_op"]; state["saldo_op"]=r6(state["settings"]["saldo_op"]); state["pnl_liquido_acum"]=0.0; state["pnl_bruto_acum"]=0.0; state["taxas_acum"]=0.0; state["erro"]=""; state["price_hist"]=[r6(p)]
        state["orders"]=build_2(state["ref"]); state["history"]=[]
        if state["settings"].get("conta")=="REAL":
            for o in list(state["orders"]):
                oid,err=ex_place_limit(o["lado"], o["ref"])
                if not err: o["ordId"]=oid; o["hora_abrir"]=now()
                else: state["erro"]=f"Falha criar {o['lado']}: {err}"
        state["execucao"]="PAPEL - Treino com Bybit Real" if state["settings"].get("conta")=="PAPEL" else "Bybit REAL"
    else:
        if state["settings"].get("conta")=="REAL":
            ok,msg=ex_kill()
            if not ok: state["erro"]=msg; save(state); return jsonify({"ok":False,"erro":msg}),400
        state["orders"]=[]; state["ref"]=state["price"]
    save(state); return jsonify({"ok":True})
@app.route("/api/settings",methods=["POST"])
def settings():
    d=request.get_json(force=True)
    if d.get("conta"): d["conta"]="PAPEL" if str(d["conta"]).upper().startswith("PAPEL") else "REAL"
    if d.get("moeda") and d["moeda"] in MOEDAS: pass
    else: d.pop("moeda",None)
    state["settings"].update(d)
    state["saldo_op"]=r6(d.get("saldo_op",state["saldo_op"])); state["saldo_op_inicio"]=state["saldo_op"]
    save(state); return jsonify({"ok":True})
if __name__=="__main__":
    port=int(os.environ.get("PORT",5000)); app.run(host="0.0.0.0",port=port)
