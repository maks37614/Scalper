"""Causal fast impulse evidence from the current observed second."""

DECISION_TTL=1000
ACTIVITY_TTL=2500


def shock_window(row,previous,at):
    # Current-second volume only; preceding quote may anchor a boundary jump.
    usd=row[5]+row[6]
    if row[7]<3 or usd<5000:return None
    delta=100*(row[5]-row[6])/usd
    if abs(delta)<20:return None
    move=100*(row[2]/row[1]-1)
    if previous is not None and previous[0]==row[0]-1 and 0<=at-previous[8]<=1000:
        boundary=100*(row[2]/previous[2]-1)
        if abs(boundary)>abs(move):move=boundary
    if abs(move)<.5 or move*delta<=0:return None
    return dict(usd=usd,events=row[7],deltaPct=delta,movePct=move)


def live_candidate(signal,now):
    decision=signal.get('decision_at');activity=signal.get('signal_at')
    return (type(decision) is int and type(activity) is int and
            0<activity<=decision<=now and now-decision<=DECISION_TTL and now-activity<=ACTIVITY_TTL)
