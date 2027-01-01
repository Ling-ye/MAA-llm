"""Recover only a proven zero-input weekly milestone miss; never replay points."""
import json
import time
import uuid
from contextlib import ExitStack
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from endfield_cloud_navigation import digest, tracked_log
from supervised_evidence import contained, seal, save

STEP = "weekly-rewards"
CHILD = "weekly-milestone-recovery"
ENTRY = "DotReviewedExtra"
PICK_ONE = "DailyEventUnreadWeeklyRoutinePickOne"
PICK_ALL = "DailyEventUnreadWeeklyRoutinePickAll"


def validate_trace(events, before, end, point_job, *, cap_stop=False):
    expected = ["Tasker.Task.Starting", "Node.Action.Starting", "Node.Action.Succeeded",
                "Node.Action.Starting", "Node.Action.Succeeded", "Tasker.Task.Succeeded",
                "Tasker.Task.Starting", "Node.Action.Starting", "Node.Action.Succeeded",
                "Node.PipelineNode.Failed", "Tasker.Task.Failed"]
    if cap_stop:
        expected = expected[:6]
    if [v[2] for v in events] != expected or not 0 < end-before < 60:
        raise ValueError("Incomplete or additional weekly framework action")
    times = [datetime.fromisoformat(v[0]).timestamp() for v in events]
    if (times != sorted(times) or any(not before-2 <= t <= end+.5 for t in times)
            or len({v[1] for v in events}) != 1):
        raise ValueError("Weekly action bounds or process changed")
    a = [v[3] for v in events]
    bounds = [(0,5)] if cap_stop else [(0,5),(6,10)]
    for i,j in bounds:
        first,last=a[i],a[j]
        if any(not first.get(k) or first[k]!=last.get(k) for k in ("uuid","hash","entry","task_id")) or first["entry"] != ENTRY:
            raise ValueError("Different weekly task identity")
    if a[0]["task_id"] != point_job or a[5].get("reason")!="completed":
        raise ValueError("Original point claim not completed")
    if not cap_stop and (a[6]["task_id"] == point_job
            or a[10].get("reason")!="recognition_timeout" or a[9].get("reason")!="recognition_timeout"
            or a[9].get("name")!=ENTRY or a[9].get("task_id")!=a[6]["task_id"]):
        raise ValueError("Weekly milestone failure not isolated")
    actions = [(1,2,point_job,ENTRY,"DoNothing"),(3,4,point_job,PICK_ONE,"Click")]
    if not cap_stop:
        actions.append((7,8,a[6]["task_id"],ENTRY,"DoNothing"))
    for i,j,task,node,kind in actions:
        start,done=a[i],a[j]
        if (any(start.get(k)!=done.get(k) for k in ("action_id","task_id","name","context_id","parent","reco_id"))
                or start.get("task_id")!=task or start.get("name")!=node
                or any(row.get("parent_task_id")!=0 or row.get("task_parent") is not None for row in (start,done))
                or done.get("reason")!="completed"):
            raise ValueError("Weekly action linkage changed")
        detail=done.get("action_details",{})
        if detail.get("action") != kind or detail.get("success") is not True or detail.get("action_id")!=start.get("action_id") or detail.get("name")!=node:
            raise ValueError("Unexpected weekly input")
        if kind == "DoNothing" and (detail.get("box") != [0,0,0,0] or detail.get("detail")!={}):
            raise ValueError("Weekly milestone may have sent input")
        if kind == "Click":
            x,y=detail["detail"]["point"]
            if not 1130 <= x <= 1246 or not (197 <= y <= 272 or cap_stop and 277 <= y <= 346):
                raise ValueError("Unexpected weekly row click")


def milestone_check(run, row):
    return run / ("points-check.png" if "points" in row["frames"] else "points.png")


def original(root, day, commit):
    path=root/'state'/f'endfield-cloud-{day}-{STEP}.attempt.json'
    row=json.loads(path.read_bytes())
    if (row!=seal(row) or row.get('status')!='unknown' or row.get('do_not_retry') is not True
            or row.get('step')!=STEP or row.get('controller')!='CloudWeb' or row.get('game_day')!=day
            or row.get('commit')!=commit or set(row.get('frames',{})) not in ({'before','points'},{'before'})
            or len(row.get('actions',[]))!=1 or row['actions'][0].get('node')!=PICK_ONE):
        raise ValueError('Not the isolated partly completed weekly receipt')
    run=contained(root/'runs',row['run'])
    for name,value in row['frames'].items():
        if digest(run/(name+'.png'))!=value:
            raise ValueError('Original weekly frame changed')
    before=run/'before.png'; check=milestone_check(run,row)
    if 'points' not in row['frames']:
        if any((run/name).exists() for name in ('points-check.png','reward.png','after.png')):
            raise ValueError('Possible milestone action already issued')
        points=weekly_view(check.read_bytes())
        start=weekly_view(before.read_bytes())
        if not points.get("capped") or not points["milestone"] or start["claimable"]!=2:
            raise ValueError('Require two finished rows and an unclaimed capped milestone')
        from endfield_coverage import weekly_change
        weekly_change(start,points,'points')
    if not before.stat().st_mtime < (run/'points.png').stat().st_mtime <= check.stat().st_mtime:
        raise ValueError('Weekly frame ordering changed')
    return path,row,run,before.stat().st_mtime,check.stat().st_mtime+8


def validate_child(root,day,commit,child,*,check_pixels=False):
    path,row,run,before,end=original(root,day,commit)
    if (child!=seal(child) or child.get('step')!=CHILD or child.get('controller')!='CloudWeb'
            or child.get('commit')!=commit or child.get('game_day')!=day or child.get('pid')!=row['pid']
            or child.get('original_sha256')!=digest(path) or child.get('check_sha256')!=digest(milestone_check(run,row))):
        raise ValueError('Weekly recovery identity changed')
    validate_trace(child['trace'],before,end,row['actions'][0]['id'],cap_stop='points' not in row['frames'])
    if child.get('status')!='visually_verified':
        return False
    directory=contained(root/'runs',child['run'])
    if set(child['frames'])!={'before','reward','after'} or [v['node'] for v in child['actions']] != [PICK_ALL,'SceneNoticeRewardsConfirmClick']:
        raise ValueError('Incomplete milestone recovery')
    for name,value in child['frames'].items():
        if digest(directory/(name+'.png'))!=value:
            raise ValueError('Recovery evidence changed')
    if check_pixels:
        from daily_vision import Frame
        from endfield_coverage import weekly, weekly_change, weekly_reward
        def view(p): return Frame(p.read_bytes(),'endfield')
        start,points=weekly(view(run/'before.png')),weekly(view(run/'points.png'))
        initial=weekly_change(start,points,'points')
        weekly_reward(view(directory/'reward.png'))
        new=weekly(view(directory/'before.png'))
        if new != points:
            raise ValueError('Weekly point/page changed')
        result=initial|weekly_change(new,weekly(view(directory/'after.png')),'milestone')
        if result!=child['result']:
            raise ValueError('Milestone result changed')
    return True


@lru_cache(maxsize=2)
def weekly_view(raw):
    from daily_vision import Frame
    from endfield_coverage import weekly
    return weekly(Frame(raw,"endfield"))


def points_only(root,day,commit):
    """Re-read a completed point claim, without replaying it or certifying a milestone."""
    from endfield_extras import weekly_effect
    from supervised_evidence import sha
    path = root/"state"/f"endfield-cloud-{day}-{STEP}.attempt.json"
    if not path.exists():
        return None
    row = json.loads(path.read_bytes())
    if (row.get("status") != "unknown" or row.get("do_not_retry") is not True
            or row != seal(row) or row.get("commit") != commit or row.get("controller") != "CloudWeb"
            or row.get("game_day") != day or row.get("step") != STEP
            or set(row.get("frames", {})) != {"before","points"}
            or [a["node"] for a in row.get("actions", [])] != [PICK_ONE]):
        return None
    run = contained(root/"runs",row["run"])
    views = {}
    for key in ("before","points"):
        image = contained(run,key+".png")
        raw = image.read_bytes()
        if sha(raw) != row["frames"][key]:
            return None
        views[key] = weekly_view(raw)
    if (views["before"]["claimable"] != 1 or views["points"]["milestone"]
            or views["before"]["milestone"] or views["points"]["claimable"]
            or views["points"]["points"] is None):
        return None
    return weekly_effect(views, row["actions"])


def settled(root,day,commit):
    child=root/'state'/f'endfield-cloud-{day}-{CHILD}.attempt.json'
    if not child.is_file():
        try:
            return bool(points_only(root,day,commit))
        except (ValueError, OSError, KeyError, RuntimeError, TypeError):
            return False
    if validate_child(root,day,commit,json.loads(child.read_bytes())): return True
    close=root/'state'/f'endfield-cloud-{day}-{CLOSE}.attempt.json'
    return close.is_file() and verify_close(root,day,commit,json.loads(close.read_bytes()))


def recover(root,src,reference):
    from daily_coverage import profile
    from daily_vision import Frame
    from endfield_coverage import weekly, weekly_change, weekly_reward
    from endfield_cloud import attempt_file, prior_attempts, capture, bind_source_tasker, window, window_pid, game_day
    from endfield_extras import weekly_nodes,native_step,CLOSE_REWARDS
    from endfield_mxu_basic import match_review
    from maa_source import catalog,PINS
    day=game_day(); commit=PINS['endfield'][2]
    path,row,prior,before,end=original(root,day,commit)
    child=attempt_file(root,day,CHILD)
    if (child.exists() or prior_attempts(root,day,STEP)!=[path] or profile('endfield').get('weekly_rewards') is not True):
        raise ValueError('Another unresolved action or weekly recovery exists')
    trace=tracked_log(root/'cache/endfield-cloud/debug',before,end)
    validate_trace(trace,before,end,row['actions'][0]['id'],cap_stop='points' not in row['frames'])
    def view(p): return Frame(p.read_bytes(),'endfield')
    points=weekly(view(prior/'points.png'))
    initial=weekly_change(weekly(view(prior/'before.png')),points,'points')
    reference=contained(root,reference)
    if not 0<=time.time()-reference.stat().st_mtime<120 or weekly(view(reference))!=points or not points['milestone']:
        raise ValueError('Fresh unchanged weekly milestone page required')
    hwnd=window(src); owner=(hwnd,window_pid(hwnd))
    if owner[1]!=row['pid']:
        raise ValueError('Weekly CloudWeb process changed')
    nodes=weekly_nodes(src)
    # Current stable bottom-right button contains a small two-line OCR label;
    # retain weekly title, require the exact claim suffix in the calibrated box.
    graph=nodes[PICK_ALL]
    graph['all_of'][1]={'recognition':'OCR','roi':[1153,638,96,45],'expected':['^(?:一)?键领取$']}
    run=root/'runs'/('endfield-weekly-milestone-'+uuid.uuid4().hex); run.mkdir()
    record=dict(step=CHILD,game_day=day,controller='CloudWeb',commit=commit,pid=owner[1],run=str(run),
                status='reserved_no_replay',original_sha256=digest(path),check_sha256=digest(milestone_check(prior,row)),trace=trace,frames={},actions=[])
    def check():
        if (game_day()!=day or (root/'STOP').exists() or window(src)!=hwnd or window_pid(hwnd)!=owner[1]
                or profile('endfield').get('weekly_rewards') is not True):
            raise RuntimeError('Weekly session changed')
    with ExitStack() as stack:
        ctl,res,tasker=bind_source_tasker(src,root,run,catalog('endfield')['controller'],stack,use_agents=False,expected_window=owner)
        check()
        f=capture(ctl,run/'before.png'); match_review(f,reference)
        if weekly(view(f))!=points: raise ValueError('Weekly milestone no longer matches original points')
        record['frames']['before']=digest(f)
        save(child,record,exclusive=True)
        try:
            job=native_step(tasker,PICK_ALL,{PICK_ALL:graph},check)
            record['actions'].append(dict(node=PICK_ALL,id=job)); save(child,record)
            f=capture(ctl,run/'reward.png'); weekly_reward(view(f)); record['frames']['reward']=digest(f)
            match_review(capture(ctl,run/'reward-check.png'),f)
            job=native_step(tasker,CLOSE_REWARDS,{CLOSE_REWARDS:nodes[CLOSE_REWARDS]},check)
            record['actions'].append(dict(node=CLOSE_REWARDS,id=job))
            f=capture(ctl,run/'after.png'); record['frames']['after']=digest(f)
            record['result']=initial|weekly_change(points,weekly(view(f)),'milestone')
            record['status']='visually_verified'
            validate_child(root,day,commit,seal(record),check_pixels=False)
        except BaseException:
            record.update(status='unknown',do_not_retry=True); raise
        finally:
            save(child,record)
    return record

def verify_pickall_trace(events,job):
    if [v[2] for v in events] != ['Tasker.Task.Starting','Node.Action.Starting','Node.Action.Succeeded','Node.Action.Starting','Node.Action.Succeeded','Tasker.Task.Succeeded'] or len({v[1] for v in events})!=1:
        raise ValueError('No isolated successful PickAll chain')
    a=[v[3] for v in events]
    if any(not a[0].get(k) or a[0][k]!=a[-1].get(k) for k in ('uuid','hash','entry','task_id')) or a[0]['task_id']!=job or a[0]['entry']!=ENTRY or a[-1].get('reason')!='completed':
        raise ValueError('PickAll task identity changed')
    for i,j,node,kind in ((1,2,ENTRY,'DoNothing'),(3,4,PICK_ALL,'Click')):
        x,y=a[i],a[j]
        if any(x.get(k)!=y.get(k) for k in ('action_id','task_id','name','context_id','parent','reco_id')) or x.get('task_id')!=job or x.get('name')!=node or y.get('reason')!='completed':
            raise ValueError('Unexpected PickAll action')
        detail=y.get('action_details',{})
        if detail.get('action')!=kind or detail.get('success') is not True: raise ValueError('Unexpected PickAll input')
        if kind=='DoNothing' and (detail.get('box')!=[0,0,0,0] or detail.get('detail')!={}): raise ValueError('Unexpected start input')
        if kind=='Click':
            px,py=detail['detail']['point']
            if not 1153<=px<=1249 or not 638<=py<=683: raise ValueError('PickAll click outside approved control')


CLOSE='weekly-milestone-close'

def pending_close(root,day,commit):
    child=root/'state'/f'endfield-cloud-{day}-{CHILD}.attempt.json'
    data=json.loads(child.read_bytes()); validate_child(root,day,commit,data)
    if data.get('status')!='unknown' or data.get('do_not_retry') is not True or set(data.get('frames',{}))!={'before','reward'} or len(data.get('actions',[]))!=1 or data['actions'][0].get('node')!=PICK_ALL:
        raise ValueError('No single proven milestone claim pending dismissal')
    run=contained(root/'runs',data['run'])
    for name,value in data['frames'].items():
        if digest(run/(name+'.png'))!=value: raise ValueError('Original milestone frame changed')
    return child,data,run


def verify_close(root,day,commit,row,*,check_pixels=False):
    child,data,run=pending_close(root,day,commit)
    if row!=seal(row) or row.get('step')!=CLOSE or row.get('game_day')!=day or row.get('commit')!=commit or row.get('controller')!='CloudWeb' or row.get('pid')!=data['pid'] or row.get('child_sha256')!=digest(child):
        raise ValueError('Dismissal receipt does not match original milestone claim')
    verify_pickall_trace(row['pickall_trace'],data['actions'][0]['id'])
    if row.get('status')!='visually_verified': return False
    folder=contained(root/'runs',row['run'])
    if set(row.get('frames',{}))!={'before','after'} or len(row.get('actions',[]))!=1 or row['actions'][0].get('node')!='SceneNoticeRewardsConfirmClick': raise ValueError('Incomplete reward dismissal')
    for k,v in row['frames'].items():
        if digest(folder/(k+'.png'))!=v: raise ValueError('Dismissal frame changed')
    if check_pixels:
        from daily_vision import Frame
        from endfield_coverage import weekly,weekly_change,weekly_reward
        def v(p): return Frame(p.read_bytes(),'endfield')
        _,_,original_run,*_=original(root,day,commit)
        before=weekly(v(original_run/'before.png')); points=weekly(v(original_run/'points.png'))
        weekly_reward(v(run/'reward.png')); weekly_reward(v(folder/'before.png'))
        if row.get('result')!=weekly_change(before,points,'points')|weekly_change(points,weekly(v(folder/'after.png')),'milestone'):
            raise ValueError('Dismissal proof changed')
    return True


def finish_dismissal(root,src,reference):
    from daily_coverage import profile
    from daily_vision import Frame
    from endfield_coverage import weekly, weekly_change, weekly_reward
    from endfield_cloud import attempt_file,prior_attempts,capture,bind_source_tasker,window,window_pid,game_day
    from endfield_extras import weekly_nodes,native_step,CLOSE_REWARDS
    from endfield_mxu_basic import match_review
    from maa_source import catalog,PINS
    day=game_day(); commit=PINS['endfield'][2]; original_path,_,original_run,*_=original(root,day,commit)
    child,data,prior=pending_close(root,day,commit); out=attempt_file(root,day,CLOSE)
    if out.exists() or set(prior_attempts(root,day,STEP))!={original_path,child} or profile('endfield').get('weekly_rewards') is not True:
        raise ValueError('Weekly dismissal only after proven claim and no other unresolved task')
    trace=tracked_log(root/'cache/endfield-cloud/debug',(prior/'before.png').stat().st_mtime,(prior/'reward-check.png').stat().st_mtime+1)
    verify_pickall_trace(trace,data['actions'][0]['id'])
    def v(p): return Frame(p.read_bytes(),'endfield')
    weekly_reward(v(prior/'reward.png')); reference=contained(root,reference); weekly_reward(v(reference))
    points=weekly(v(original_run/'points.png')); initial=weekly_change(weekly(v(original_run/'before.png')),points,'points')
    hwnd=window(src); owner=(hwnd,window_pid(hwnd))
    if owner[1]!=data['pid']: raise ValueError('Weekly CloudShell process changed')
    nodes=weekly_nodes(src); run=root/'runs'/('endfield-weekly-close-'+uuid.uuid4().hex); run.mkdir()
    record=dict(step=CLOSE,game_day=day,controller='CloudWeb',commit=commit,pid=owner[1],run=str(run),status='reserved_no_replay',child_sha256=digest(child),pickall_trace=trace,frames={},actions=[])
    def check():
        if game_day()!=day or (root/'STOP').exists() or window(src)!=hwnd or window_pid(hwnd)!=owner[1] or profile('endfield').get('weekly_rewards') is not True: raise RuntimeError('Weekly session changed')
    with ExitStack() as stack:
        ctl,res,tasker=bind_source_tasker(src,root,run,catalog('endfield')['controller'],stack,use_agents=False,expected_window=owner)
        check(); f=capture(ctl,run/'before.png'); match_review(f,reference); weekly_reward(v(f))
        record['frames']['before']=digest(f); save(out,record,exclusive=True)
        try:
            job=native_step(tasker,CLOSE_REWARDS,{CLOSE_REWARDS:nodes[CLOSE_REWARDS]},check)
            record['actions'].append(dict(node=CLOSE_REWARDS,id=job))
            f=capture(ctl,run/'after.png'); record['frames']['after']=digest(f)
            record['result']=initial|weekly_change(points,weekly(v(f)),'milestone'); record['status']='visually_verified'
            verify_close(root,day,commit,seal(record))
        except BaseException:
            record.update(status='unknown',do_not_retry=True); raise
        finally: save(out,record)
    return record
