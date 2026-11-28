"""Compare observed in-position liquidation PnL with realized paper PnL."""
import math

def finite(v):
    try:
        return type(v) in (int,float) and math.isfinite(v)
    except OverflowError:
        return False

def compare(best,net):
    if not finite(net):return dict(status='unknown_exit',gap=None,ratio=None)
    if not finite(best):return dict(status='missing_peak',gap=None,ratio=None)
    tolerance=max(1e-9,abs(best)*1e-9,abs(net)*1e-9)
    if net-best>tolerance:return dict(status='inconsistent',gap=None,ratio=None)
    peak=max(best,net)
    gap=peak-net
    if peak<=0:return dict(status='no_positive_peak',gap=gap,ratio=None)
    ratio=100*net/peak
    if not finite(ratio):ratio=None
    return dict(status='profit_to_loss' if net<0 else 'positive_peak',gap=gap,ratio=ratio)

def aggregate(rows):
    groups={}
    for row in rows:
        key=(row['strategy'],row['model'],row['reason'])
        g=groups.setdefault(key,dict(strategy=key[0],model=key[1],reason=key[2],n=0,comparable=0,positive=0,profit_to_loss=0,no_positive=0,missing=0,unknown=0,inconsistent=0,partial=0,peak_sum=0.,net_sum=0.,giveback_sum=0.))
        g['n']+=1
        best,net=row['best'],row['net']
        a=compare(best,net)
        status=a['status']
        if status=='unknown_exit':g['unknown']+=1;continue
        if status=='missing_peak':g['missing']+=1;continue
        if status=='inconsistent':g['inconsistent']+=1;continue
        g['comparable']+=1
        if row['missing_samples'] is None or row['missing_samples']>0:g['partial']+=1
        if status=='no_positive_peak':g['no_positive']+=1;continue
        g['positive']+=1
        g['profit_to_loss']+=int(status=='profit_to_loss')
        g['peak_sum']+=max(best,net)
        g['net_sum']+=net
        g['giveback_sum']+=a['gap']
    for g in groups.values():
        g['capture_pct']=100*g['net_sum']/g['peak_sum'] if g['peak_sum']>0 else None
        g['mean_giveback']=g['giveback_sum']/g['positive'] if g['positive'] else None
    return sorted(groups.values(),key=lambda g:(g['strategy'],g['model'],g['reason']))
