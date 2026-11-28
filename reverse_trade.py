"""Synthetic paper comparison: reuse a normally admitted entry, swap exact levels."""
import math


def reverse_plan(original,signal,q,equity,budget,fee,slip,book=None):
    # The original plan has already passed every ordinary entry gate. Never
    # acquire or claim an opposite-side fill at this synthetic entry price.
    sign=-original['sign']
    entry=original['entry'];stop=original['target'];target=original['stop']
    if sign*(entry-stop)<=0 or sign*(target-entry)<=0:return None,'reverse_levels'
    stopfill=stop*(1-sign*slip)
    unit=sign*(entry-stopfill)+fee*(entry+stopfill)
    if not math.isfinite(unit) or unit<=0:return None,'reverse_risk'
    qty=min(equity/entry,budget/unit)
    if not math.isfinite(qty) or qty<=0:return None,'reverse_risk'
    return dict(original,entry=entry,stop=stop,target=target,qty=qty,sign=sign,
                strategy='reverse_same_'+original['strategy'],stop_distance=abs(stop/entry-1),
                stop_source='swapped_original_target',entry_fill=None,reverse=True,
                entry_model='synthetic_same_entry',
                original_plan={k:original[k] for k in ('entry','stop','target','sign','qty','entry_fill') if k in original},
                planned_risk=qty*unit),None
