"""Cost hurdle and observed price progress, not a forecast or entry gate."""
import math
from cost_model import required_moves


def evaluate(sign,entry,quote,fee,slip,context=None,position=None,book=None):
    if sign not in (-1,1) or not all(math.isfinite(x) for x in (entry,fee,slip)) or entry<=0 or not 0<=fee<.01 or not 0<=slip<.01:return None
    _,bid,ask,bqty,aqty,_=quote
    exit_quote=bid if sign==1 else ask
    # Fees apply to both modeled fills; exit slippage is not yet in the quote.
    breakeven_fill=entry*(1+sign*fee)/(1-sign*fee)
    breakeven_quote=breakeven_fill/(1-sign*slip)
    hurdle=max(0.,sign*(breakeven_quote/exit_quote-1)*10000)
    out=dict(version=1,breakeven_quote=breakeven_quote,hurdle_bps=hurdle,
             label='missing',recent_progress_bps=None,progress_to_hurdle=None,
             current_net_bps=None,current_fill_status='size_unknown',
             hurdle_source='top_of_book',full_size_hurdle_bps=None,
             target_moves_bps=required_moves(sign,entry,exit_quote*(1-sign*slip),fee))
    if isinstance(context,dict) and context.get('coverage')==6:
        move=context.get('move_recent_pct')
        if type(move) in (int,float) and math.isfinite(move):
            progress=move*100
            out['recent_progress_bps']=progress
            out['progress_to_hurdle']=progress/hurdle if hurdle>0 else None
            out['label']='already_at_hurdle' if hurdle==0 else 'covers_hurdle' if progress>=hurdle else 'below_hurdle'
    if position is not None:
        qty=position['qty'];fill=None
        if book is not None:
            if book.at==quote[0] and book.seq==quote[5]:
                fill=book.fill(sign==-1,qty,slip)
        elif qty<=(bqty if sign==1 else aqty):
            fill={'price':exit_quote*(1-sign*slip)}
        out.update(current_fill_status='unavailable',hurdle_source='full_size_unavailable',target_moves_bps=None)
        if fill is not None:
            px=fill['price']
            net=(sign*(px-entry)-fee*(px+entry))/entry*10000
            if math.isfinite(net):
                moves=required_moves(sign,entry,px,fee)
                if moves is not None:
                    out.update(current_fill_status='modeled',current_net_bps=net,
                               hurdle_source='depth' if book is not None else 'bbo_size_checked',
                               full_size_hurdle_bps=moves['0'],target_moves_bps=moves)
    return out
