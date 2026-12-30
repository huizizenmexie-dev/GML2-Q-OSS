"""Research gates and engineering meters. No API in this file can authorize a strategy."""
from dataclasses import asdict,dataclass
from math import fsum,log,sqrt,isfinite
from collections import Counter
import random
from ._common import check,digest

def finite(x):
    return type(x) in (int,float) and abs(x)<1e100 and isfinite(x)

@dataclass(frozen=True)
class Family:
    roots: tuple
    endpoints: tuple
    low: float
    high: float
    delta: float
    minimum_actions: int

    def freeze(self):
        for field in (self.roots,self.endpoints):
            check(type(field) is tuple and len(field)>0 and len(set(field))==len(field) and
                  all(type(k) is str and k for k in field),'duplicate or missing block')
        check(all(map(finite,(self.low,self.high,self.delta))) and
              self.low<0<=self.delta<self.high and type(self.minimum_actions) is int and
              0<self.minimum_actions<=len(self.roots),'fixed design')
        return digest(dict(design=asdict(self),alpha=0.05,tail='simultaneous',fit=False))

    def read(self,records,pin):
        check(self.freeze()==pin,'family altered')
        n=len(self.roots);k=len(self.endpoints)
        # Missing random outcomes are allowed to be as bad/good as the design permits.
        # Only use independent exogenous roots, not orders or repeated ETF slots.
        radius=(self.high-self.low)*sqrt(log(2*k/0.05)/(2*n))
        cells={};counts=Counter()
        for root,endpoint,v,action in records:
            check(root in self.roots and endpoint in self.endpoints and (root,endpoint) not in cells,
                  'unplanned, dropped or duplicated')
            check((v is None or finite(v) and self.low<=v<=self.high) and type(action) is bool,
                  'not a bounded root')
            cells[root,endpoint]=v
            counts[endpoint]+=int(action and v is not None)
        check(len(cells)==k*n,'missing raw root, use explicit unavailable instead')
        summary={}
        for endpoint in self.endpoints:
            x=[cells[r,endpoint] for r in self.roots]
            missing=x.count(None);total=fsum(y for y in x if y is not None)
            lo=max(self.low,(total+missing*self.low)/n-radius)
            hi=min(self.high,(total+missing*self.high)/n+radius)
            summary[endpoint]=dict(planned=n,missing=missing,effective_actions=counts[endpoint],
                actionable=counts[endpoint]>=self.minimum_actions,lower=lo,upper=hi,
                direction='positive' if lo>0 else 'harm' if hi<0 else 'unknown',
                value='sufficient' if lo>self.delta else 'insufficient' if hi<self.delta else 'unknown')
        return dict(pin=pin,alpha=0.05,coverage_assumption='independent bounded root means',methods='two-sided simultaneous Hoeffding',
            intervals=summary,risk_noninferiority=None,adequate_power=None,promotion=False)

def statistical_probes():
    """No thresholds for the GML account are set here. Artificial unit tests only."""
    n=256
    cases=('small','gain','harm','missing','inactive')
    p=Family(tuple(f's{i}' for i in range(n)),cases,-1,1,0.50,100)
    vals=[.25,.9,-.6,.9,.99]
    rows=[(k,label,val if label!='missing' or j%2 else None,label!='inactive')
               for j,k in enumerate(p.roots) for label,val in zip(cases,vals)]
    grid=p.read(rows,p.freeze())
    check([v['direction'] for v in grid['intervals'].values()]==['positive','positive','harm','unknown','positive'],'directional contract')
    check(grid['intervals']['small']['value']=='insufficient' and
        not grid['intervals']['inactive']['actionable'],'orthogonal gates')
    # Stress an intentionally difficult artificial null and a strong bounded
    # effect. These draws illustrate the method's blind spots, not A12 admission.
    rnd=random.Random(20261219)
    count=2000;size=128;hits=Counter()
    radius=2*sqrt(log(2*4/.05)/(2*size))
    for _ in range(count):
        common=[rnd.random() for j in range(size)]
        rootmean=fsum(1 if x<.5 else -1 for x in common)/size
        # Worst hit of -1 at .003, positive value .003/.997 otherwise, exact null.
        rare=fsum(-1 if x<.003 else .003/.997 for x in common)/size
        large=fsum(1 if x<.9 else -1 for x in common)/size
        extra=fsum(1 if x<.501 else -1 for x in common)/size
        diffs=[abs(x-v) for x,v in zip([rootmean,rare,large,extra],[0,0,.8,.002])]
        hits['false_direction']+=int(max(abs(rootmean),abs(rare))>radius)
        hits['joint_coverage']+=int(max(diffs)<=radius)
        hits['strong_action']+=int(large-radius>.25 and sum(x<.9 for x in common)>=100)
        hits['rare_detection']+=int(extra-radius>0)
    return dict(fixture=grid,diagnostic=dict(count=count,size=size,hits=dict(hits),
                note='four fixtures share each exogenous root; illustrative only, not calibration of actual research power'),
                release=False)

def confusion(author):
    """One per controlled engineering case, never one per share."""
    scores=dict(v1=0,v2=0)
    cases=[]
    for x in author:
        label=x['scenario']
        want=label in (1000,1500)
        acted={}
        for name,run in x['trials'].items():
            intent=run['decisions'][-1]['raw']
            acted[name]=bool(intent['orders'])
            scores[name]+=int(acted[name]==want)
        cases.append(dict(scenario=label,kind=x['kind'],target=want,observed=acted))
    return dict(scores=scores,cases=cases,n=len(cases))

def funding(nav):
    h,s,i,r=[nav[k] for k in ('hold','sell_a','idle_b','rotate')]
    return dict(sell=s-h,buy_after_sale=r-s,total=r-h,rather_than_idle=r-i,
                funding_interaction=(r-s)-(i-h))

def event_attribution(base,candidate):
    """Pathwise signed gross result is evaluated before costs.
    Split a cross-zero transition once into its positive and negative pieces.
    Financing, slip and fees each appear exactly once. Idle time and missed
    notional are diagnostics; neither is booked as a second realized loss.
    """
    required={'gross','fee','slippage','funding','dividend','nav','acted','occupied_ms','missed'}
    for x in [base,candidate]:
        check(type(x) is dict and set(x)==required and type(x['acted']) is bool and
              all(type(x[k]) is int for k in required-{'acted'}),'bad attribution')
        check(min(x['fee'],x['occupied_ms'],x['missed'])>=0 and
              x['nav']==x['gross']-x['fee']-x['slippage']-x['funding']+x['dividend'],'unbalanced path')
    a,b=base['gross'],candidate['gross']
    pieces=dict(avoided=0,new_loss=0,mitigated=0,worse_loss=0,upside=0,opportunity=0)
    if a<0<=b:pieces['avoided']=-a
    elif b<0<=a:pieces['new_loss']=b
    elif a<0 and b<0:pieces['mitigated' if b>=a else 'worse_loss']=b-a
    diff=max(b,0)-max(a,0)
    pieces['upside' if diff>=0 else 'opportunity']=diff
    pieces.update({k:base[k]-candidate[k] for k in ('fee','slippage','funding')})
    pieces['dividend']=candidate['dividend']-base['dividend']
    check(sum(pieces.values())==candidate['nav']-base['nav'],'account residual')
    return dict(components=pieces,net=sum(pieces.values()),both_positive=min(a,b)>0,both_loss=max(a,b)<0,
                idle=not base['acted'] and not candidate['acted'],extra_ms=candidate['occupied_ms']-base['occupied_ms'],
                extra_missed=candidate['missed']-base['missed'])

def staged_scores(predictions,labels,universe=22,*,pending=None):
    """Evaluate frozen observations, including the incomplete right edge.
    Economic and risk qualification may not be inferred from a forecast score.
    """
    check(type(universe) is int and universe>0,'invalid scope')
    slots={};seen=set()
    for r in labels:
        k=(r['origin'],r['target'])
        check(k not in slots and len(r['rows'])==universe,'duplicate or incomplete endpoint')
        slots[k]=r
    late={}
    if pending is not None:
        for r in pending:
            k=(r['origin'],r['target'])
            check(k not in slots and k not in late and k[0]<=r['as_of']<k[1],'censoring clock')
            late[k]=r
    groups={}
    for row in predictions:
        t=row['t'];h=row['horizon']
        k=(t,t+h)
        check(type(t) is int and t>=0 and type(h) is int and h>0 and k not in seen,'duplicate decision slot')
        seen.add(k)
        if 'seal' in row:
            check(digest({u:v for u,v in row.items() if u!='seal'})==row['seal'],'prediction changed')
        check(all(p is None or type(p) is int and 0<=p<=1000 for p in row['p']),'out of bounds')
        result=slots.get(k)
        if result:
            check(result['released']>=t+h and result['start_prefix']==row['prefix'],'maturity')
            for item in result['rows']:
                ok=item['reason']=='OK'
                check(item['reason'] in ('OK','NO_END','NO_START','NO_ENDPOINT','SESSION_CROSS')
                      and (type(item['delta_mid_x2']) is int and result['released']==t+h if ok
                           else item['delta_mid_x2'] is None),'unexpected label')
        elif pending is not None:
            check(k in late and late[k]['start_prefix']==row['prefix'],'no right-censoring record')
        day=str(row['day'])
        a=groups.setdefault((day,h),dict(plan=0,valid=0,loss_sum=0.,null_loss=0.,
                                           reasons=Counter(),by_asset=[[0,0] for i in range(universe)],
                                           bins=[[0,0.,0] for i in range(5)]))
        check(len(row['p'])==universe,'universe')
        for i,p in enumerate(row['p']):
            a['plan']+=1;a['by_asset'][i][0]+=1
            if not result:
                a['reasons']['RIGHT_CENSORED']+=1;continue
            x=result['rows'][i]
            if x['reason']!='OK' or p is None:
                a['reasons'][x['reason'] if x['reason']!='OK' else 'ABSTAIN']+=1;continue
            check(type(p) is int and 0<=p<=1000,'probability')
            y=int(x['delta_mid_x2']>0)
            a['valid']+=1;a['by_asset'][i][1]+=1
            a['loss_sum']+=(p/1000-y)**2;a['null_loss']+=.25
            b=a['bins'][min(4,p//200)]
            b[0]+=1;b[1]+=p/1000;b[2]+=y
    check(set(slots)|set(late)<=seen,'endpoint without a prediction')
    out=[]
    for (day,h),v in sorted(groups.items()):
        v=dict(v);n=v['valid']
        check(n+sum(v['reasons'].values())==v['plan'],'denominator')
        out.append(dict(day=int(day),artificial_role='dev' if day=='1' else 'later_replay',
                 horizon=h,brier=None if not n else v['loss_sum']/n,
                 ece=None if not n else sum(abs(s-y) for _,s,y in v['bins'])/n,**v))
    return out

