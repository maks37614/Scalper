"""Paper entry diagnostics. No predictive score or change to trading gates."""
import math
from impulse_entry import assess_flow
from impulse_context import at_entry
from entry_book_context import evaluate as book_context
from entry_potential import evaluate as cost_hurdle
from continuation import evaluate as continuation_context

def positive(x):
    try:
        return type(x) in (int,float) and math.isfinite(x) and x>0
    except OverflowError:
        return False

def assess(signal, quote, now, slip=.0005, position=None, book=None, fee=.0006, reverse=False):
    if not isinstance(signal,dict) or signal.get('direction') not in ('up','down') or not positive(signal.get('price')):
        return None
    if not isinstance(quote,(tuple,list)) or len(quote)!=6:
        return None
    at,bid,ask,bqty,aqty,_=quote
    if not all(positive(x) for x in (bid,ask,bqty,aqty)) or ask<=bid:
        return None
    if any(type(x) is not int for x in (now,at,signal.get('decision_at'),signal.get('signal_at'))):
        return None
    signal_sign=1 if signal['direction']=='up' else -1
    sign=-signal_sign if reverse else signal_sign
    mid=(bid+ask)/2
    price=(ask if sign==1 else bid)*(1+sign*slip)
    if position is not None:
        price=position['entry']
    ref=signal['price']
    signed=sign*(price/ref-1)*10000
    mid_move=sign*(mid/ref-1)*10000
    spread=(ask-bid)/mid*10000
    if not all(math.isfinite(x) for x in (signed,mid_move,spread,price)):
        return None
    synthetic=position is not None and position.get('entry_model')=='synthetic_same_entry'
    age=now-signal['decision_at']
    impulse=assess_flow(signal,signal_sign*(mid/ref-1)*10000)
    ctx=at_entry(signal,now,signal_sign*(mid/ref-1)*10000)
    trade_signal=dict(signal,direction='up' if sign==1 else 'down')
    potential=cost_hurdle(sign,price,quote,fee,slip,None if reverse else ctx,position if position is not None and positive(position.get('qty')) else None,book) if 0<=now-at<=1000 and at>=signal['signal_at'] else None
    bk=book_context(trade_signal,quote,now,book,None if reverse else ctx)
    continuation=None if reverse else continuation_context(signal,potential,ctx,bk)
    return dict(reverse=reverse,trade_direction=trade_signal['direction'],continuation=continuation,potential=potential,impulse=impulse,impulse_context=ctx,book_context=bk,scanner_route=signal.get('scanner_route','legacy'),decision_age_ms=age,activity_age_ms=now-signal['signal_at'],quote_age_ms=now-at,
                hunter_delay_ms=signal['decision_at']-signal['signal_at'],
                signed_entry_bps=signed,mid_move_bps=mid_move,spread_bps=spread,
                execution_cost_bps=None if synthetic else signed-mid_move,
                age_band='0-249' if age<250 else '250-499' if age<500 else '500-749' if age<750 else '750+',
                drift_band='adverse' if mid_move < -3 else 'extended' if mid_move > 3 else 'near_reference',
                price_source='synthetic_same_entry' if synthetic else 'modeled_fill' if position is not None else 'bbo_estimate')
