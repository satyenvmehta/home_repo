import pandas as pd
import common_include as C
from base_lib.core.base_classes import BaseObject


def Dbg_save_file():
    b = BaseObject()
    listOfInterest = {'Results': []}
    b._saveResults(listOfInterest=listOfInterest, fileName=C.output_file)
    return

Dbg_save_file()

from tp.init_refs import initRefData
from tp.market.get_price import get_market_price

Debug_Ticker = "MXLL"
# from inteli_scan import InteliScans, InteliScan

from tp.all_history import Historys
from tp.order import Orders, Order
from tp.position import Position


tooFar2TradeThreshold = 5
BT = 12
thresholdP = {'B': BT, 'S': BT + 1}

@C.dataclass
class Exception(C.BaseObject):
    Symbol: C.BaseObject
    reason: C.BaseObject
    action: C.BaseObject

from tp_include import *

@C.dataclass
class Result(C.BaseObject):
    curr_ticker : C.BaseTradeSymbol = None
    bs:C.BaseString = None

    reccomnd:C.BaseString = None
    # action  :C.BaseString = None
    Qty: C.BaseInt = None
    PercDiff: C.BaseFloat = None
    PerGnL: C.BaseFloat = None
    ActToSell :C.BaseString = None
    VPScore:C.BaseString = None
    IdleSecurity :C.BaseString = None
    # PerGnL:C.BaseString = None
    Yield : C.BaseFloat = None

    earningAlert: C.BaseInt = None
    price :C.BaseString = None
    lastP : C.BaseTradePrice = None
    TSML :C.BaseString = None
    category: C.BaseString = None
    mcap:C.BaseString = None
    STRecomm:C.BaseString = None
    STDeltaP: C.BaseFloat = None

from TradeUtil import BaseTrades


@C.dataclass
class Results(BaseTrades):
    def __post_init__(self):
        super().__post_init__()
        return
@C.dataclass
class tkr_acct(C.BaseObject):
    tkr : C.BaseTradeSymbol
    acct :C.BaseString

    def isValidTicker(self):
        if isinstance(self.tkr, C.BaseObject):
            return self.tkr.getBase() not in C.exclude_tickers
        return self.tkr not in C.exclude_tickers

    def getTicker(self):
        if isinstance(self.tkr, C.BaseObject):
            return self.tkr.getBase()
        return self.tkr
    def getAcct(self):
        return self.acct.getBase()

@C.dataclass
class tkr_action(C.BaseObject):
    curr_ticker  : C.BaseTradeSymbol
    action  :C.BaseString
    # bs_ext :C.BaseString


def apply_formatter(excel, df, sheet_name):
    apply_number_format_by_header(excel, df, sheet_name)
    if sheet_name == 'Results':
        excel.bs_formatter(df, sheet_name, 'B')
        excel.bs_formatter(df, sheet_name, 'C')
        excel.bs_formatter(df, sheet_name, 'Q')
    return


def apply_number_format_by_header(
    excel, df,
    sheet: str
):
    """
    Apply numeric format to columns whose header matches any value in 'headers'.
    """
    ws = excel.get_sheet(sheet)
    headers = ['lastP', 'Last', 'Amount', 'CloseValue', 'Change', 'TrplXVal', 'VolumePecAvg']
    fmt_string="0.00"

    # cache format
    key = f"numfmt:{fmt_string}"
    if key not in excel._formats:
        excel._formats[key] = excel.workbook.add_format({"num_format": fmt_string})

    num_fmt = excel._formats[key]

    headers_upper = {h.upper() for h in headers}
    for col_idx, col_name in enumerate(df.columns):
        if col_name.upper() in headers_upper:
            # print(col_name)
            ws.set_column(col_idx, col_idx, None, num_fmt)

from tp.security_trade_pnl import calculate_security_pnl

@C.dataclass
class TradeProcessing(C.BaseObject):
    orders: Orders = None
    historys: Historys = None

    def __post_init__(self):
        self.historys, self.positions, self.orders = initRefData()
        self.hist_summ = self.historys
        self.positions.setHistorys(self.historys)
        self.inteli_scans = None #InteliScans()
        self.results = Results()
        self.bs_hist = ""
        self.marketPrices = None
        self.pnl = calculate_security_pnl(self.historys)

        self.sep = ":"
        self.results.setUnitClass(Result)  # Soecial Class - not reading files but preparing here..
        earning = 'earningAlert' # + "ED as of " + str(Today('%b-%d'))
        self.header = ["Symbol" , "LastH_Qty_PriceAction@Price" , "Recommend",  "Qty", "PercDiff" ,  "PerGnL",
                       "ActToSell", "VPScore","IdleSecurity",  "Yield",
                         earning,  "Limit Price/Ref Hist Prc" , "lastP"  , "VP_Ind(T|S|M|L)",
                        "Category", "MrkCap", "STRecomm", "STDeltaP"]
        self.tkr_set = C.BaseSet()
        self.getVantageMissingPos()
        self.deltaP = 0
        return

    def printDuplicateOrders(self):
        self.orders.printDuplicateOrders()
        return

    def getLastSTPrice(self):
        if not self.tickerHasHistory():
            return 0
        if self.hist_summ.getNoOfBusDaysSinceLastTrade(self.curr_ticker) > ShortTermDays:
            return 0
        last_hist_price, bp, sp = self.lastHistPrice, self.lastBuyPrice, self.lastSellPrice
        if not last_hist_price:
            return 0
        if isinstance(last_hist_price, C.BaseTradePrice):
            last_hist_price = last_hist_price.getBase()
        return last_hist_price

    def getBSRecomm(self, last_hist_price):
        recomm = HOLD
        # deltaBuy, deltaSell = 0, 0
        if not self.lastP:
            return recomm
        if isinstance(self.lastP, C.BaseTradePrice):
            lastP = self.lastP.getBase()
        else:
            lastP = self.lastP

        group = "2"
        delta = round(C.getDeltaPercentage(lastP, self.lastBuyPrice), 2)
        if delta < -GnLPercentageBuy:
            if delta < -GnLPercentageBuy - 5:
                group = "1"
            if delta < -GnLPercentageBuy - 10:
                group = ""
            recomm = ShortTermBuy + group + self.buy_exist
            return recomm, delta
        if delta > GnLPercentageSell:
            if delta > GnLPercentageSell + 5:
                group = "1"
            if delta > GnLPercentageSell + 10:
                group = ""
            recomm = ShortTermSell + group + self.sell_exist
            return recomm, delta
        if delta < -STLPerc:
            recomm = STBuyLimit + self.buy_exist
            return recomm, delta
        if delta > STLPerc:
            recomm = STSellLimit + self.sell_exist
            return recomm, delta

        return recomm, delta

    def determineShortTermRecommend(self):
        self._debug()
        tkr = self.curr_ticker
        self.STRecomm = HOLD
        stDeltaBuy, stDeltaSell = 0, 0
        if not self.lastP:
            return
        last_hist_price = self.getLastSTPrice()
        if not last_hist_price:
            return
        if isinstance(self.lastP, C.BaseTradePrice):
            lastP = self.lastP.getBase()
        else:
            lastP = self.lastP

        self.STDeltaP = round(C.getDeltaPercentage(lastP, last_hist_price), 2)

        group = "2"
        if self.lastBuyPrice:
            stDeltaBuy = round(C.getDeltaPercentage(lastP, self.lastBuyPrice), 2)
            if stDeltaBuy < -ShortTermGnLPercentageBuy:
                if stDeltaBuy < -ShortTermGnLPercentageBuy - 5:
                    group = "1"
                if stDeltaBuy < -ShortTermGnLPercentageBuy - 10:
                    group = ""
                self.STRecomm = ShortTermBuy + group + self.buy_exist
                self.curr_vant_obj = round(stDeltaBuy)
                return

        if stDeltaBuy < -STLPerc:
            self.STRecomm = STBuyLimit + self.buy_exist
            return

        if self.lastSellPrice:
            stDeltaSell = round(C.getDeltaPercentage(lastP, self.lastSellPrice), 2)

        if self.positions.existsForSym(self.curr_ticker):
            if stDeltaSell > ShortTermGnLPercentageSell:
                if stDeltaSell > ShortTermGnLPercentageSell+5:
                    group = "1"
                self.STRecomm = ShortTermSell + group + self.sell_exist
                self.curr_vant_obj = round(stDeltaSell)
                return
            if stDeltaSell > STLPerc:
                self.STRecomm = STSellLimit + self.sell_exist
        return

    def getPositionNotTradedInLast(self, days=60):
        uni_pos = self.positions.all_symbols
        idle_hist_syms = self.historys.idle_trade_qry(days)
        list(filter(lambda x: x in uni_pos.tolist(), idle_hist_syms))
        return

    def saveResults(self, empty_test=False):

        if empty_test:
            listOfInterest = {}
            self._saveResults(listOfInterest=listOfInterest, fileName=C.output_file,
                              custom_formatter_method=None)
            return

        if len(self.results.export_df) <= 0:
            print("No Results(self.results.export_df) to print")
            return
        self.results.assignFormats()
        listOfInterest = {'Results':self.results.getSelf(), 'Orders':self.orders.getSelf(),
                          'Postions': self.positions,
                          'HistorySummary': self.hist_summ.summary_df
                          , 'PnL' : self.pnl
                          }

        self._saveResults(listOfInterest=listOfInterest, fileName=C.output_file, custom_formatter_method=apply_formatter)
        self.printDuplicateOrders()
        return

    def dupAction(self, action):
        self._debug()
        tkr_act = tkr_action(self.curr_ticker, action)
        rc = self.tkr_set.append(tkr_act)
        return rc

    def str2Numueric(self, s, exCh=None):
        if isinstance(s, C.BaseObject):
            s = s.getBase()
        if not isinstance(s, str):
            return s
        if exCh and  s and s.endswith(exCh):
            s = s.replace(exCh, "")
        if exCh and  s and s.startswith(exCh):
            s = s.replace(exCh, "")
        try:
            val = float(s)
        except:
            val = None
        return val

    def getSuggestedPrice(self, bs):
        self._debug()
        delta = 0.1
        rounding = 2
        if not bs:
            return 0
        if (bs.startswith("Buy") or bs.startswith("Adjust Buy")) and self.bs_hist.startswith('B'):
            delta = -.06
        elif (bs.startswith("Sell") or bs.startswith("Adjust Sell"))  and self.bs_hist.startswith('S'):
            delta = .05
        elif (bs.startswith("Buy") or bs.startswith("Adjust Buy")) and self.bs_hist.startswith('S'):
            delta = -delta
        elif (bs.startswith("Sell") or bs.startswith("Adjust Sell"))  and self.bs_hist.startswith('B'):
            delta = delta
        sugP = self.lastP
        suggested_price = 0
        if sugP:
            suggested_price = sugP*(1+delta)
            # suggested_price = round(suggested_price, 2)
        return suggested_price

    def printAction(self, bs, qty, price):
        self._debug()
        # if qty.startswith("None"):
        #     qty = None
        if (qty is None) and bs.startswith('Sell'):
            print( {"No Posn: Cant sell " : self.curr_ticker } )
            return None

        if self.curr_vant_obj:
            score = str(self.curr_vant_obj)
        else:
            score = 0
        # score = 'NA'
        if not self.dupAction(bs):
            return None

        if not price:
            suggested_price = self.getSuggestedPrice(bs)
        else:
            if isinstance(price, C.BaseMoney):
                price = price.getBase()
            if isinstance(price, str):
                price = price.replace('$', '')
                try:
                    price = float(price)
                except:
                    price = 0

            suggested_price = price  #.replace('$',  '')
        suggested_price = round(suggested_price, 2)
        same_day = ""
        if self.tickerHasHistory():
            hp, bp, sp = self.lastHistPrice, self.lastBuyPrice, self.lastSellPrice
            bs_hist = self.bs_hist
            if bp != sp:
                same_day = "_"
                if bs.startswith("Buy"):
                    hp = bp
                    bs_hist = "B"
                else:
                    hp = sp
                    bs_hist = "S"
            last_hist_qty = str(int(self.getLastHistQuantity()))
            if bs_hist == "B":
                if bs.find("Buy")> -1:
                    suf = "B"
                else:
                    suf = "_"
                bs_hist = bs_hist + suf  # This is to support Excel Bold behavior
            bsm_1 = bs_hist +  "_" + last_hist_qty + "_" + str(hp).strip()
            bsm_2 = bs + "@" + str(suggested_price).strip()
            if bs.startswith("Sell"):
                if isinstance(qty, C.BaseInt):
                    qty = qty.getBase()
                bsm_1 = bsm_1 + "_R" + str(int(qty))
            bs = (  bsm_1 + same_day +"_"+ bsm_2)
        else:
            if self.bs_hist:
                bs = bs + "_" + self.bs_hist

        qty = self.str2Numueric(self.total_pos.toInt())
        deltaP = 0
        if self.deltaP != "NA":
            deltaP = round(self.str2Numueric(self.deltaP, "%"), 3)
        PerGnL = self.str2Numueric(self.PerGnL, "%")
        yieldVal = self.str2Numueric(self.yieldVal, "%")
        score = self.str2Numueric(score)
        # lastP = self.str2Numueric(self.lastP, "$")
        self.earningAlert = self.str2Numueric(self.earningAlert)

        if self.rec_ext:
            if isinstance(self.bsh, str):
                if not self.bsh.endswith(self.rec_ext):
                    self.bsh = self.bsh + self.rec_ext

        acts, ActToSell = self.historys.getActListToSell(self.curr_ticker, self.positions)
        # self.earningAlert.
        result = Result(self.curr_ticker ,bs,  self.bsh , qty, deltaP, PerGnL, \
            ActToSell, score, self.IdleSecurity,  yieldVal, \
            self.earningAlert, price ,self.lastP,  "NA",   self.category, self.mcap, self.STRecomm, self.STDeltaP)

        bdf, bs_msg = result.toDF(sep=self.sep, header=self.header)
        if not bdf.empty:
            self.results.export_df = pd.concat([self.results.export_df, bdf], ignore_index=True)
        return bs_msg

    def setReccomdExt(self):
        self.rec_ext = None
        if self.isAnOption:
            self.rec_ext = "_O"
            return
        if self.positions.isPennyStock(self.curr_ticker):
            self.rec_ext = "_P"
        return

    def print(self, msg):
        print(msg)
        return

    def initDefaults(self):
        self.earningAlert = None
        self.lastP = 0
        self.lastBuyPrice = None
        self.lastSellPrice = None
        self.lastHistPrice = None
        self.yieldVal = 0
        self.IdleSecurity = "NA"
        self.PerGnL = 0
        self.mcap = None
        self.curr_vant_obj = None
        self.bs_hist = ""
        self.total_pos = C.BaseFloat(0)
        self.curr_hist_obj = None
        self.curr_pos_obj = None
        self.nextBuyPrice = 0
        self.nextSellPrice = 0
        self.category = 'NA'
        return

    def initRowLevel(self, tkr_act):
        self.initDefaults()
        self.curr_ticker = tkr_act.getTicker()
        self.isAnIdleSecurity()
        # self.curr_tkr_obj = tkr_act.tkr
        self.bsh = None
        self.curr_buy_order, self.curr_sell_order = None, None
        self.buy_exist , self.sell_exist  = "", ""
        self.STDeltaP, self.STRecomm = 0, HOLD
        self.isAnOption = self.curr_tkr_obj.isOpt()
        self.setCurrentPosOrderVantage(acct=tkr_act.acct)
        self.lastHistPrice, self.lastBuyPrice, self.lastSellPrice = self.getLastHistPrices()
        return

    def getBestPriceForSymbols(self, symbols):
        # symbols = ['DUFRY', 'MSFT', 'CSCO', 'TESTSYM']
        print("Getting Latest Prices for " + str(len(symbols)) + " symbols from Yahoo Finance")
        self.marketPrices = C.MarketPrice(symbols)
        return self.marketPrices

    def getBestPriceForSymbol(self):
        symbol = self.curr_ticker
        if self.lastP:
            return
        if self.curr_pos_obj:
            lastP = self.curr_pos_obj.Last.getBase()
            if lastP:
                self.lastP = lastP
                return
        lastP = get_market_price(symbol)
        if lastP:
            self.lastP = lastP
            print({"Found Price from MarketPrice for ": symbol, "Prices = ": self.lastP})
            return
        ord_based_lastP = self.orders.getLastPrice(symbol)
        if ord_based_lastP:
            self.lastP = ord_based_lastP.getBase()
            return

        self.lastP = self.lastHistPrice

        return
    def setActionParams(self):
        self.getBestPriceForSymbol()
        if isinstance(self.curr_pos_obj, Position):
            self.earningAlert = self.curr_pos_obj.earningAlert
            self.mcap = self.curr_pos_obj.MarketCap
        return

    def debug(self, str_val):
        if str_val == Debug_Ticker:
            print("Debug")
        return
    def _debug(self):
        self.debug(self.curr_ticker)
        return

    def tickerHasHistory(self):
        if not self.hist_summ.hasHistory(self.curr_ticker):
            return False
        return True

    def getLastHistPrices(self):
        if not self.tickerHasHistory():
            return None, None, None
        hp = self.hist_summ.getLastPrice(self.curr_ticker)
        bsp = self.hist_summ.getBSPricesForSym(self.curr_ticker)
        if not bsp:
            bp, sp = 0, 0
        else:
            bp, sp = bsp[0], bsp[1]
        return hp, bp, sp
    def getLastHistQuantity(self):
        if not self.tickerHasHistory():
            return 0
        h_qty = self.hist_summ.getLastQuantity(self.curr_ticker)
        return h_qty
    def getLastHistAction(self):
        if not self.tickerHasHistory():
            return None
        h_act = self.hist_summ.getLastAction(self.curr_ticker)
        return h_act

    def getBuyNEWParams(self):
        self.bsh = "NEW"
        if self.lastP:
            bp = self.lastBuyPrice
            if bp:
                percDiff = 100 * (bp - self.lastP) / self.lastP
            else:
                percDiff = 0
        else:
            percDiff = 0
            self.bsh = "NA"
        if percDiff > 15:
            self.bsh = SB
        elif percDiff > 10:
            self.bsh = BB
        elif percDiff > 1:
            self.bsh = HOLD
        message = "BuyNEW"

        self.getBestPriceForSymbol()
        currP = self.lastP
        if not currP:
            return None, None, None
        if self.tickerHasHistory():
            h_qty = self.getLastHistQuantity()
        else:
            h_qty = 1000 / currP   # Lets try for $1000 worth of shares
        qty = int(h_qty)
        bp = currP * 0.9  # 10% below last price
        bp = round(bp, 2)
        return bp, qty, message

    def Action(self, actionFlag, message, tradePrice=None, qty=None):
        self._debug()
        self.setActionParams()

        if actionFlag in ['BO']:
            if not self.positions.existsForSym(self.curr_ticker):
                tradePrice, qty, message = self.getBuyNEWParams()
                if not tradePrice:
                    return
            else:
                if not tradePrice:
                    bp, bq = self.getBuyParams()
                    tradePrice = bp
                    qty = bq
        if actionFlag in ['SO']:
            if not self.positions.existsForSym(self.curr_ticker):
                return
            if self.positions.isSmallCap(self.curr_ticker):
                self.bsh = "SMMrkCap"
            if not tradePrice:
                sp, sq = self.getSellParams()
                tradePrice = sp
                qty = sq

        if actionFlag in ['BM', 'SM']:
            tradePrice = None
            # qty = sq
        self.setCurrOrdObjs()
        if self.bs_hint != "":
            if self.bsh:
                if self.bsh.find('(') < 0:
                    self.bsh = self.bsh + self.bs_hint
            else:
                self.bsh = "Hold*"
        msg = self.printAction( message, qty, tradePrice)
        if msg:
            self.print(msg)
        return

    def orderExists(self, sym, bs):
        return self.orders.exists(sym, bs)

    def retVals(self, lp,qty):
        return str(C.BaseMoney(lp)), C.BaseInt(qty)

    def _setNextBuySellRefPrices(self):
        lhp, bp, sp = self.lastP, self.lastBuyPrice, self.lastSellPrice
        if not lhp:
            return
        if not bp:
            bp = lhp * (1 - .05)
        if not sp:
            sp = lhp * (1 + .05)
        self.lastAction = self.getLastHistAction()
        self._setNextBuyPrice(bp)
        self._setNextSellPrice(sp)
        return
    def _setNextSellPrice(self, lp):
        if self.lastAction == 'B':
            np = lp * (1 + .1)
        else:
            np = lp * (1 + .05)
        self.nextSellPrice = round(np, 2)
        return
    def _setNextBuyPrice(self, lp):
        if self.lastAction == 'S':
            np = lp * (1 - .1)
        else:
            np = lp * (1 - .05)
        self.nextBuyPrice = round(np, 2)
        return

    def getBuyParams(self):
        if self.orderExists(self.curr_ticker, 'B'):   # No action required  -- Needs to validate Price
            return None, None
        if self.tickerHasHistory():
            lp = self.getNextBuyPrice()
            qty = self.getLastHistQuantity()  * 1.1
            self._debug()
            return self.retVals(lp,  qty)
        return None, None

    def getSellParams(self):
        lp = self.nextSellPrice
        qty = self.getLastHistQuantity() * 1.1
        if isinstance(self.curr_pos_obj, Position):
            self._debug()
            if self.total_pos.isPositive():
                qty = self.total_pos.getBase()
        return self.retVals(lp, qty)

    def getNextBuyPrice(self):
        return self.nextBuyPrice
    def getNextSellPrice(self):
        return self.nextSellPrice

    def print_recs(self, obj="ALL"):
        if (obj == 'Orders' or obj == 'ALL'):
            self.orders.print()
        if (obj == 'Position' or obj == 'ALL'):
            self.positions.print()
        if (obj == 'History' or obj == 'ALL'):
            self.historys.print()
        # if (obj == 'IntelliScan' or obj == 'ALL'):
        #     self.inteli_scans.print()
        return

    def ValidateOrderLimitPrices(self):
        # if self.ifDeltaGTThreashold():
        self.Action("V", "Validate Buy/Sell Prices")
        return

    def isAnIdleSecurity(self):
        if not self.positions.existsForSym(self.curr_ticker):
            self.IdleSecurity = "NEW"
        else:
            self.IdleSecurity = str(self.historys.isAnIdleSymbol(self.curr_ticker))
            if self.IdleSecurity == "True":
                noOfMonths = self.historys.getNoOfMonthsSinceLastTrade(self.curr_ticker)
                if noOfMonths > 1:
                    self.IdleSecurity = str(noOfMonths) + "+M"

        return self.IdleSecurity


    def get_curr_tkr_str(self):
        if isinstance(self.curr_ticker, C.BaseObject):
            tkr = self.curr_ticker.getBase()
        else:
            tkr = self.curr_ticker
        return tkr
    def getApproved2BuySuf(self):
        if self.historys.isApproved2Buy(self.get_curr_tkr_str()):
            self.suf = ""
        else:
            self.suf = "*"
        return self.suf

    def getApproved2SellSuf(self):
        if self.historys.isApproved2Sell(self.get_curr_tkr_str()):
            self.suf = ""
        else:
            self.suf = "*"
        return self.suf

    def setBuySellRec(self):
        self.bsh = "NA"
        self.delta = "NA"
        self.deltaP = "NA"
        if not self.hist_summ:
            return
        self.bs_hist = self.getLastHistAction()
        if not self.bs_hist:
            self.bs_hist = ""
            return

        hp, bp, sp = self.lastP, self.lastBuyPrice, self.lastSellPrice
        if not hp:
            return

        if isinstance(self.lastP, float):
            cp = float(self.lastP)
        else:   # comeback str value
            return

        self.delta = (cp-hp)/hp
        self.deltaP = C.BasePercentage(self.delta*100)
        if self.delta > 2 * SellTh and self.total_pos.isPositive():
            self.bsh = SS + self.getApproved2SellSuf()
            return
        if self.delta > SellTh and self.total_pos.isPositive():
            self.bsh = SELL
            if self.bs_hist == 'S':
                self.bsh = SS
            self.bsh = self.bsh  + self.getApproved2SellSuf()
            return

        if self.delta < - 2 * BuyTh:
            self.bsh = SB + self.getApproved2BuySuf()
            return

        if self.delta < - BuyTh:
            self.bsh = BB
            if self.bs_hist == 'B':
                self.bsh = SB
            self.bsh = self.bsh + self.getApproved2BuySuf()
            return

        self.bsh = HOLD
        return

    def setCurrentPosOrderVantage(self, acct=None):
        self.setCurrPosObj(acct)
        self.setCurrOrdObjs()
        return

    def setCurrOrdObjs(self):
        self.curr_buy_order, self.curr_sell_order = self.orders.get_bs_orders(self.curr_ticker)
        self.bs_hint = ""
        if self.curr_buy_order:
            self.bs_hint = B
            self.buy_exist = OrderExistSign
        if self.curr_sell_order:
            self.bs_hint = S
            self.sell_exist = OrderExistSign
        if self.curr_buy_order and self.curr_sell_order:
            self.bs_hint = BS
        if self.bs_hint != "":
            self.bs_hint = "(" +  self.bs_hint + ")"
        return

    def setCurrPosObj(self, acct=None):
        self.curr_pos_obj = self.positions.getCurrentObj(self.curr_ticker, acct)
        self.setReccomdExt()
        return


    def setAnayzeParams(self):
        self._debug()
        self.total_pos = C.BaseFloat(self.positions.getTotalQty(self.curr_ticker))
        self.getBestPriceForSymbol()
        # self.analyzeSectorDistribution()
        self._setHistBasedParams()
        return

    def _setHistBasedParams(self):
        self.setBuySellRec()
        self._setNextBuySellRefPrices()
        self.determineShortTermRecommend()
        return

    def appendToTkrSet(self, ts, tkr):
        if tkr.startswith("adj "):
            return
        if tkr[0].isdigit():
            return
        ts.append(tkr)
        return

    def prepareListToOperate(self):
        self.accounts = self.positions.getHoldingAccounts()
        self.uniqPosList = self.positions.getUniqueSymbols()
        uords_tkr = self.orders.getUniqueSymbols()
        uhist_tkr = self.historys.getUniqueSymbols()
        tksSet = C.BaseSet()
        # all_tickers = TickersSet()
        import itertools
        for tkr in itertools.chain(uhist_tkr, uords_tkr):
            self.appendToTkrSet(tksSet, tkr)
        for tkr in self.uniqPosList:
            self.appendToTkrSet(tksSet, tkr)
        # tkrs = create_ticker_list()
        tkrs = tksSet.sort(key=None, reverse=False)
        tksSet.saveToCSV(C.ticker_file, header=["Symbol"])

        self.idlePos_tkrs = sorted(list(set([x for x in self.uniqPosList if x not in uords_tkr])))
        self.tkr_acts = C.BaseList()
        print("Processing..", len(tkrs), " tickers")
        for tkr in tkrs:
            tobj = C.BaseTradeSymbol(tkr)
            if not tobj.validate():
                skip = "Skipped " + tkr
                print(skip)
                continue
            if tkr == Debug_Ticker:
                print("Debug break 1")
            posS = self.positions.getRecordsForSym(sym=tkr)
            if posS.notEmpty():
                for p in posS.getBase():
                    if isinstance(p, Position):
                        t = tkr_acct(p.Symbol, p.Account)
                        self.tkr_acts.append(t)
            else:
                t = tkr_acct(tkr, None)
                t.tkr = tkr
                self.tkr_acts.append(t)

        if self.tkr_acts.notEmpty():
            return self.tkr_acts
        else:
            return None

    def validateTicker(self, tkr_act):
        if isinstance(tkr_act.tkr, C.BaseObject):
            self.curr_tkr_obj = tkr_act.tkr #.getBase()
        else:
            self.curr_tkr_obj = C.BaseTradeSymbol(tkr_act.tkr)
        if not self.curr_tkr_obj.validate():
            return False
        print({"Current Ticker ": self.curr_tkr_obj})
        if self.curr_tkr_obj == Debug_Ticker:
            print("Debug break 2")
        return True
    def analyzeBuySellAction(self):
        tkrActsList = self.prepareListToOperate()
        if not tkrActsList:
            return
        for tkr_act in self.tkr_acts.getBase(): #tkrActsList.getBase():
            if not isinstance(tkr_act, tkr_acct):
                continue
            if not self.validateTicker(tkr_act):
                continue
            self.initRowLevel(tkr_act)
            self.setAnayzeParams()
            if not self.tickerHasHistory() and not self.curr_pos_obj:
                self.Action("N", "Please investigate ticker - Never Traded this security")
                continue
            # if self.isAnIdleSecurity() == "True":
            #     if self.tickerHasHistory():
            #         self.Action(BS, "v  Buy/sell")
            #         continue
            oobjs = self.orders.findOpenOrdersForSymbol(self.curr_ticker)
            if not oobjs:
                self.Action("BO", "Buy")
                self.Action("SO", "Sell")
                continue
            l = len(oobjs.getBase())
            if l > 0:
                print("Debug")
                self.orderBuySellAnalysis(oobjs)
        return

    def getLastHistPriceForOrder(self, oobj):
        if isinstance(oobj, Order):
            hp = self.hist_summ.getLastPrice(oobj.Symbol.getBase())
            if hp:
                return hp
            else:
                return None
        return None

    def bidTooFarFromHistory(self, oobj):
        if not self.tickerHasHistory():
            return False, ""
        hp = self.getLastHistPriceForOrder(oobj)
        if not hp:
            return False, ""
        delatP = abs(C.getDeltaPercentage(hp, oobj.orderLimitPrice.getBase()))
        if thresholdP[oobj.buySell.getBase()] < delatP:
            return True, str(C.BasePercentage(delatP))
        return False, ""

    def bidTooFarFromLast(self, oobj):
        # if not hp:
        delatP = abs(C.getDeltaPercentage(oobj.Last.getBase(), oobj.orderLimitPrice.getBase()))
        if thresholdP[oobj.buySell.getBase()] < delatP:
            return True, str(C.BasePercentage(delatP))
        return False, ""

    def historyBasedPricing(self, oobj):
        if not self.tickerHasHistory():
            return False, None, None
        # sym = oobj.Symbol.getBase()
        if not self.hist_summ:
            return False, None, None

        tooFar, delata = self.bidTooFarFromHistory(oobj)
        if not tooFar:
            return False, None, None

        if oobj.isBuy():
            p = self.getNextBuyPrice()
        else:
            p = self.getNextSellPrice()

        if not p:
            p = oobj.orderLimitPrice.getBase()
        return "HP", delata, p

    def lastPriceBasedPricing(self, oobj):
        tooFar, delata = self.bidTooFarFromLast(oobj)
        if not tooFar:
            return False, None, None
        nextPriceDiff = 0.1 # 10 %
        if not self.lastP:
            self.lastP = 0
            print({"current symbol has issue" : self.curr_ticker})
        if oobj.isBuy():
            p = self.lastP - (self.lastP * nextPriceDiff)
        else:
            p = self.lastP + (self.lastP * nextPriceDiff)
        return "LP", delata, p

    def priceCalculator(self, oobj):
        p,  delata, price = self.lastPriceBasedPricing(oobj)
        if p:
            return p,  delata, price
        p, delata, price = self.historyBasedPricing(oobj)
        return p,  delata, price #price

    def orderBuySellAnalysis(self, oobjs):
        buy_sell = C.BuySellSet()
        for oobj in oobjs.getBase():
            # For a symbol
            if isinstance(oobj, Order):
                if not oobj.isOpen():
                    continue
            # if not oobj.isGTC():
            #     continue
            # sym = oobj.Symbol.getBase()
            # print(oobj.buySell)
            buy_sell.append(oobj.buySell)
            farFrom, delata, price = self.priceCalculator(oobj)
            if farFrom:
                if oobj.buySell.getBase() == 'S':
                    bs = 'Sell'
                else:
                    bs = 'Buy'
                price = round(price, 2)
                msg = "Adjust " + bs + "(" + delata.lstrip() + farFrom + ")"
                self.Action("PC", msg, price, oobj.orderQty)
        if buy_sell.isBuyOnly():
            self.Action("SO", "Sell")  # same for Buy
        if buy_sell.isSellOnly():
            self.Action("BO", "Buy")  # same for Buy
        if buy_sell.isBuyAndSellSet():
            self.ValidateOrderLimitPrices()
        return

    def getVantageMissingPos(self):
        return
        upos = self.positions.getUniqueSymbols()
        u_van = self.inteli_scans.getUniqueSymbols()
        self.pos_not_in_vant = list(set([x for x in upos if x not in u_van]))
        self.pos_in_vant = list(set([x for x in upos if x in u_van]))
        # print(self.pos_not_in_vant)
        return

    def identifyOrdersTooFarFromCurrentPrice(self):
        # MODV Sell 70    At   34.95
        for order in self.orders.getBase():
            if order.isFilled():
                continue
            pos = self.positions.getBase().findSymbol(order.Symbol)
            if isinstance(pos, Position):
                perDiff = 100* (order.orderLimitPrice - pos.Last)/pos.Last
                if abs(perDiff) > tooFar2TradeThreshold:
                    exception = "Order Price Too (H|L) to Sell/Buy"
    def securityToBeSold(self):
        print("securityToBeSold .. Pending")
        return

def tp():

    b = TradeProcessing()
    b.saveResults(empty_test=True)
    b.resetDebug()
    b.analyzeBuySellAction()
    # b.analyzeSectorDistribution()
    b.saveResults()
    b.securityToBeSold()
    print(C.date_now("%Y-%m-%d %H:%M"))
    print("Done..")

    # b.report()

if __name__ == '__main__':
    # print(get_market_price("AAPL"))
    print(C.date_now())
    tp()


