import unittest
from impulse_context import context,at_entry

N=1800000000000
END=N//1000

def rows(prices,volumes,delta,sign=1):
    result=[]
    for i,(a,b) in enumerate(zip(prices,prices[1:])):
        a,b=100+sign*a,100+sign*b
        v=volumes[i//3];d=delta[i//3]*sign
        sec=END-6+i
        result.append([sec,a,b,min(a,b),max(a,b),v*(1+d/100)/2,v*(1-d/100)/2,5,sec*1000+900])
    return result

class Tests(unittest.TestCase):
    def test_continuation(self):
        for sign,direction in ((1,'up'),(-1,'down')):
            r=rows([0,.04,.08,.12,.17,.22,.27],[1000,2000],[60,60],sign)
            self.assertEqual(context(r,N,100+sign*.27,direction)['label'],'continuing')
    def test_retrace(self):
        for sign,direction in ((1,'up'),(-1,'down')):
            r=rows([0,.1,.2,.3,.4,.3,.2],[1000,2000],[60,60],sign)
            self.assertEqual(context(r,N,100+sign*.2,direction)['label'],'retracing')
    def test_weakening(self):
        r=rows([0,.04,.08,.12,.13,.14,.15],[2000,1000],[80,20])
        self.assertEqual(context(r,N,100.15,'up')['label'],'weakening')
    def test_stall(self):
        r=rows([0,.04,.08,.12,.125,.13,.135],[1000,2000],[60,60])
        self.assertEqual(context(r,N,100.135,'up')['label'],'stall_candidate')
    def test_gap(self):
        r=rows([0,.04,.08,.12,.17,.22,.27],[1000,2000],[60,60])
        self.assertEqual(context(r[:-1],N,100.27,'up')['label'],'missing')
    def test_current_extreme(self):
        r=rows([0,.04,.08,.12,.17,.22,.27],[1000,2000],[60,60])
        r.append([END,100.27,100.27,100.27,101,1000,0,4,N+100])
        self.assertEqual(context(r,N+100,100.27,'up')['label'],'retracing')
    def test_entry_age_and_drift(self):
        s=dict(signal_at=N-100,decision_at=N,impulse_context=dict(version=1,label='weakening',at=N,coverage=6))
        self.assertEqual(at_entry(s,N+100,-4)['quote_drift_bps'],-4)
        self.assertIsNone(at_entry(s,N+2501,0))
        s['impulse_context']['at']=N+1
        self.assertIsNone(at_entry(s,N+100,0))
if __name__=='__main__':unittest.main()
