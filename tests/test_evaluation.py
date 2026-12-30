import unittest
from gmlq.evaluation import Family,statistical_probes,event_attribution,staged_scores

class Contracts(unittest.TestCase):
    def test_rare_and_inactive(self):
        s=statistical_probes()
        i=s['fixture']['intervals']
        self.assertFalse(i['inactive']['actionable'])
        self.assertEqual([i['small']['direction'],i['small']['value']],['positive','insufficient'])
        self.assertEqual(i['harm']['direction'],'harm')
        self.assertEqual(i['missing']['direction'],'unknown')
        self.assertFalse(s['release'])
        self.assertLess(s['diagnostic']['hits']['rare_detection'],s['diagnostic']['hits']['strong_action'])

    def test_family_rejects_lost_and_duplicated_roots(self):
        a=Family(('a','b'),('one',),-1,1,.05,1)
        pin=a.freeze();records=[('a','one',.3,True),('b','one',None,True)]
        y=a.read(records,pin)
        self.assertEqual(y['intervals']['one']['missing'],1)
        for x in (records[1:],records*2,[*records[:1],('b','one',3,True)], [('a','one',float('nan'),True),records[1]]):
            with self.assertRaises(ValueError):a.read(x,pin)
        with self.assertRaises(ValueError):a.read(records,'other')
        with self.assertRaises(ValueError):Family(('a','a'),('one',),-1,1,.05,1).freeze()

    def test_complete_attribution(self):
        def path(g):
            return dict(gross=g,fee=2,slippage=-3,funding=5,dividend=1,nav=g-3,acted=g!=0,
                        occupied_ms=200,missed=12)
        for a in (-15,-5,0,1,7):
            for b in (-15,-5,0,1,7):
                x=event_attribution(path(a),path(b))
                self.assertEqual(x['net'],b-a)
                self.assertEqual(x['idle'],a==b==0)
        with self.assertRaises(ValueError):event_attribution(path(0),dict(path(1),fee=4))

    def test_minimal_late_label(self):
        start=dict(prefix='x',t=0,day=1,horizon=10,p=[500])
        old=dict(origin=0,target=10,released=9,start_prefix='x',rows=[dict(reason='OK',delta_mid_x2=1)])
        with self.assertRaises(ValueError):staged_scores([start],[old],1)
        self.assertEqual(staged_scores([start],[],1)[0]['valid'],0)
