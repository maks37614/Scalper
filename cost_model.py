"""Conditional full-size price hurdles and observed net return bands."""
import math

TARGETS=(0,10,25,50,100)


def finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def required_moves(sign,entry,exit_fill,fee):
    """Uniform proportional shift of the current modeled exit fill; fixed fee/slip.

    Not an estimate of future depth, probability, or achievable return.
    All returns are in bps of entry notional; moves are relative to current exit fill.
    """
    if sign not in (-1,1) or not all(finite(x) for x in (entry,exit_fill,fee)):return None
    if entry<=0 or exit_fill<=0 or not 0<=fee<.01:return None
    moves={}
    for target in TARGETS:
        target_fill=entry*(sign+fee+target/10000)/(sign-fee)
        move=sign*(target_fill/exit_fill-1)*10000
        if not math.isfinite(move):return None
        moves[str(target)]=max(0.,move)
    return moves


def net_band(bps):
    if not finite(bps):return 'missing'
    if bps<0:return 'negative'
    if bps<10:return '0_10'
    if bps<25:return '10_25'
    if bps<50:return '25_50'
    if bps<100:return '50_100'
    return '100_plus'
