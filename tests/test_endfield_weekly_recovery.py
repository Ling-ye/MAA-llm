import copy
import sys
import unittest
from datetime import datetime
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from endfield_weekly_recovery import validate_trace,ENTRY,PICK_ONE

class WeeklyRecoveryTest(unittest.TestCase):
    def fixture(self):
        t='2026-12-27 13:28:24.582'; tm=datetime.fromisoformat(t).timestamp()
        def task(i): return dict(task_id=i,uuid=str(i),hash='a',entry=ENTRY)
        def pair(i,n,action,aid):
            a=dict(task_id=i,name=n,action_id=aid,parent_task_id=0,task_parent=None,context_id=1,parent={'id':aid,'kind':'node'},reco_id=aid)
            d=dict(action=action,success=True,action_id=aid,name=n,box=[0,0,0,0],detail={} if action=='DoNothing' else {'point':[1166,242]})
            return [('Node.Action.Starting',a),('Node.Action.Succeeded',dict(a,reason='completed',action_details=d))]
        trace=[('Tasker.Task.Starting',task(11)),*pair(11,ENTRY,'DoNothing',1),*pair(11,PICK_ONE,'Click',2),('Tasker.Task.Succeeded',dict(task(11),reason='completed')),('Tasker.Task.Starting',task(12)),*pair(12,ENTRY,'DoNothing',3),('Node.PipelineNode.Failed',dict(task_id=12,name=ENTRY,reason='recognition_timeout')),('Tasker.Task.Failed',dict(task(12),reason='recognition_timeout'))]
        return [[t,100,k,v] for k,v in trace],tm-2,tm+2
    def test_cap_stop_accepts_only_one_points_job(self):
        events,b,e=self.fixture()
        events[4][3]['action_details']['detail']['point']=[1180,314]
        validate_trace(events[:6],b,e,11,cap_stop=True)
        for variant in (events,events[:5],events[:7]):
            with self.assertRaises(ValueError):
                validate_trace(variant,b,e,11,cap_stop=True)
        with self.assertRaises(ValueError):
            validate_trace(events[:6],b,e,11)

    def test_exact_partial_chain(self):
        events,b,e=self.fixture(); validate_trace(events,b,e,11)
        variants=[events[:-1],events[:8]+events[9:]]
        for idx,k,value in ((10,'reason','action_failed'),(10,'uuid','x'),(8,'task_id',99),(9,'name',PICK_ONE)):
            v=copy.deepcopy(events);v[idx][3][k]=value;variants.append(v)
        v=copy.deepcopy(events);v[8][3]['action_details']['action']='Click';variants.append(v)
        v=copy.deepcopy(events);v[4][3]['action_details']['detail']['point']=[600,200];variants.append(v)
        for v in variants:
            with self.assertRaises(ValueError): validate_trace(v,b,e,11)

if __name__=='__main__': unittest.main()
