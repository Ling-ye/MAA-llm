"""One supervised native free-mail attachment collection, never delete or answer mail."""
from contextlib import ExitStack
from pathlib import Path
import time,uuid
from daily_vision import Frame
from supervised_evidence import contained,save
from endfield_cloud_navigation import digest

STEP='mail-free-attachments'
CLAIM='DailyEmailReceiveEmail'
CLOSE='DailyEmailConfirmEmail'


def nodes(src):
    from maa_source import definition
    file=src/'assets/resource/pipeline/DailyRewards/Emails.json'
    if digest(file)!='32d9282d5d51374966c850d592af0224900fbc2dc87d82bbf043ee0f5c0384c0':
        raise ValueError('Pinned free mail source changed')
    source=definition(file)
    graph={CLAIM:dict(recognition='And',all_of=[dict(recognition='OCR',roi=[0,40,197,46],expected=['^收件箱$']),
                 dict(recognition='OCR',roi=[7,630,165,61],expected=['^全部收取$'])],box_index=1,
                 action=source[CLAIM]['action'],max_hit=1,timeout=2500,next=[],on_error=[],post_delay=1500),
           CLOSE:{**source[CLOSE],'max_hit':1,'next':[],'on_error':[],'timeout':2300,'post_delay':1500}}
    return graph


def review_mail(f):
    f.reject_prompt(); f.one('收件箱',(0,40,197,86)); f.one('全部收取',(7,630,172,691));
    return True


def run(root,src,reference):
    from endfield_cloud import attempt_file,prior_attempts,capture,bind_source_tasker,window,window_pid,game_day
    from endfield_extras import native_step
    from endfield_mxu_basic import match_review
    from daily_coverage import profile
    from maa_source import catalog,PINS
    day=game_day(); commit=PINS['endfield'][2]; path=attempt_file(root,day,STEP)
    if (path.exists() or prior_attempts(root,day,STEP) or profile('endfield').get('signin_mail') is not True):
        raise ValueError('Free mail scope or unresolved prior action')
    reference=contained(root,reference)
    if not 0<=time.time()-reference.stat().st_mtime<120: raise ValueError('Fresh mailbox review required')
    def v(p): return Frame(p.read_bytes(),'endfield')
    review_mail(v(reference)); hwnd=window(src); owner=(hwnd,window_pid(hwnd)); graph=nodes(src)
    run=root/'runs'/('endfield-mail-free-'+uuid.uuid4().hex);run.mkdir()
    row=dict(step=STEP,game_day=day,controller='CloudWeb',commit=commit,pid=owner[1],run=str(run),status='reserved_no_replay',frames={},actions=[])
    def check():
        if game_day()!=day or (root/'STOP').exists() or window(src)!=hwnd or window_pid(hwnd)!=owner[1] or profile('endfield').get('signin_mail') is not True: raise RuntimeError('Mailbox session changed')
    with ExitStack() as stack:
        ctl,res,tasker=bind_source_tasker(src,root,run,catalog('endfield')['controller'],stack,use_agents=False,expected_window=owner)
        check(); f=capture(ctl,run/'before.png'); match_review(f,reference); review_mail(v(f)); row['frames']['before']=digest(f)
        save(path,row,exclusive=True)
        try:
            job=native_step(tasker,CLAIM,{CLAIM:graph[CLAIM]},check); row['actions'].append(dict(node=CLAIM,id=job)); save(path,row)
            f=capture(ctl,run/'reward.png'); v(f).one('邮箱奖励',(480,64,808,136)); row['frames']['reward']=digest(f); save(path,row)
            time.sleep(.6); check(); match_review(capture(ctl,run/'reward-check.png'),f)
            job=native_step(tasker,CLOSE,{CLOSE:graph[CLOSE]},check); row['actions'].append(dict(node=CLOSE,id=job))
            f=capture(ctl,run/'after.png'); v(f).one('收件箱',(0,40,197,86)); row['frames']['after']=digest(f)
            row['status']='awaiting_visual_verification'
        except BaseException:
            row.update(status='unknown',do_not_retry=True); raise
        finally:save(path,row)
    return row


def verify(root,src,day,reviewed_reward,reviewed_return,observation):
    from endfield_cloud import attempt_file
    from supervised_evidence import seal
    from maa_source import PINS
    path=attempt_file(root,day,STEP); row=__import__('json').loads(path.read_bytes()); run=contained(root/'runs',row['run'])
    if row!=seal(row) or row.get('status')!='awaiting_visual_verification' or row.get('step')!=STEP or row.get('controller')!='CloudWeb' or row.get('game_day')!=day or row.get('commit')!=PINS['endfield'][2] or [a['node'] for a in row['actions']]!=[CLAIM,CLOSE] or not observation:
        raise ValueError('Missing completed native free mail transaction')
    nodes(src)
    for k in ('before','reward','after'):
        if digest(run/(k+'.png'))!=row['frames'][k]: raise ValueError('Mail frame changed')
    if (contained(root,reviewed_reward)!=run/'reward.png' or contained(root,reviewed_return)!=run/'after.png'):
        raise ValueError('Review exact original reward and return frames')
    Frame((run/'reward.png').read_bytes(),'endfield').one('邮箱奖励',(480,64,808,136)); Frame((run/'after.png').read_bytes(),'endfield').one('收件箱',(0,40,197,86))
    row.update(status='visually_verified',observation=observation); save(path,row); return row

CLOSE_STEP='mail-free-dismissal'

def pending(root,day,commit):
    import json
    from supervised_evidence import seal
    from endfield_cloud_navigation import tracked_log
    path=root/'state'/f'endfield-cloud-{day}-{STEP}.attempt.json'; row=json.loads(path.read_bytes())
    if row!=seal(row) or row.get('status')!='unknown' or row.get('step')!=STEP or row.get('game_day')!=day or row.get('controller')!='CloudWeb' or row.get('commit')!=commit or [a['node'] for a in row.get('actions',[])]!=[CLAIM] or set(row.get('frames',{}))!={'before','reward'}:
        raise ValueError('No single received free mail reward pending dismissal')
    run=contained(root/'runs',row['run'])
    for k,v in row['frames'].items():
        if digest(run/(k+'.png'))!=v: raise ValueError('Original mail evidence changed')
    events=tracked_log(root/'cache/endfield-cloud/debug',(run/'before.png').stat().st_mtime,(run/'reward-check.png').stat().st_mtime+1)
    validate_claim(events,row['actions'][0]['id'])
    return path,row,run,events


def validate_claim(events,job):
    if [v[2] for v in events]!=['Tasker.Task.Starting','Node.Action.Starting','Node.Action.Succeeded','Node.Action.Starting','Node.Action.Succeeded','Tasker.Task.Succeeded'] or len({v[1] for v in events})!=1:
        raise ValueError('No isolated successful mail claim')
    a=[v[3] for v in events]
    if any(not a[0].get(k) or a[0][k]!=a[-1].get(k) for k in ('uuid','hash','entry','task_id')) or a[0]['task_id']!=job or a[0]['entry']!='DotReviewedExtra' or a[-1].get('reason')!='completed': raise ValueError('Mail task identity changed')
    for i,j,node,kind in ((1,2,'DotReviewedExtra','DoNothing'),(3,4,CLAIM,'Click')):
        x,y=a[i],a[j]
        if any(x.get(k)!=y.get(k) for k in ('action_id','task_id','name','context_id','parent','reco_id')) or x.get('task_id')!=job or x.get('name')!=node or y.get('reason')!='completed': raise ValueError('Mail action changed')
        d=y.get('action_details',{})
        if d.get('action')!=kind or d.get('success') is not True: raise ValueError('Unexpected mail input')
        if kind=='DoNothing' and (d.get('box')!=[0,0,0,0] or d.get('detail')!={}): raise ValueError('Unexpected mail start input')
        if kind=='Click':
            px,py=d['detail']['point']
            if not 7<=px<=172 or not 630<=py<=691: raise ValueError('Mail click outside reviewed claim control')


def dismissed(root,day,commit):
    import json
    from supervised_evidence import seal
    path=root/'state'/f'endfield-cloud-{day}-{CLOSE_STEP}.attempt.json'
    if not path.is_file(): return False
    row=json.loads(path.read_bytes()); parent=root/'state'/f'endfield-cloud-{day}-{STEP}.attempt.json'; original=json.loads(parent.read_bytes())
    if (row!=seal(row) or original!=seal(original) or row.get('step')!=CLOSE_STEP or row.get('game_day')!=day or row.get('controller')!='CloudWeb' or row.get('commit')!=commit or row.get('parent_sha256')!=digest(parent) or row.get('pid')!=original.get('pid')):
        raise ValueError('Mail dismissal identity changed')
    validate_claim(row['trace'],original['actions'][0]['id'])
    if row.get('status')!='visually_verified': return False
    d=contained(root/'runs',row['run']); p=contained(root/'runs',original['run'])
    if [a['node'] for a in row['actions']]!=[CLOSE] or set(row['frames'])!={'before','after'} or not row.get('observation'):
        raise ValueError('Missing verified mail dismissal')
    for folder,record in ((d,row),(p,original)):
        for k,v in record['frames'].items():
            if digest(folder/(k+'.png'))!=v: raise ValueError('Mail receipt artifact changed')
    return True


def finish(root,src,reference):
    from endfield_cloud import attempt_file,prior_attempts,capture,bind_source_tasker,window,window_pid,game_day
    from endfield_extras import native_step
    from endfield_mxu_basic import match_review
    from maa_source import catalog,PINS
    from daily_coverage import profile
    day=game_day(); commit=PINS['endfield'][2]; parent,original,prior,trace=pending(root,day,commit); out=attempt_file(root,day,CLOSE_STEP)
    if out.exists() or prior_attempts(root,day,CLOSE_STEP)!=[parent] or profile('endfield').get('signin_mail') is not True: raise ValueError('Other unsettled state or no mail scope')
    def v(p): return Frame(p.read_bytes(),'endfield')
    def reward(p): v(p).one('邮箱奖励',(480,64,808,136))
    reference=contained(root,reference); reward(reference); reward(prior/'reward.png')
    hwnd=window(src); owner=(hwnd,window_pid(hwnd)); graph=nodes(src)
    if owner[1]!=original['pid']: raise ValueError('Mail CloudWeb process changed')
    run=root/'runs'/('endfield-mail-dismiss-'+uuid.uuid4().hex); run.mkdir()
    row=dict(step=CLOSE_STEP,game_day=day,controller='CloudWeb',commit=commit,pid=owner[1],run=str(run),status='reserved_no_replay',frames={},actions=[],parent_sha256=digest(parent),trace=trace)
    def check():
        if game_day()!=day or (root/'STOP').exists() or window(src)!=hwnd or window_pid(hwnd)!=owner[1] or profile('endfield').get('signin_mail') is not True: raise RuntimeError('Mail session changed')
    with ExitStack() as stack:
        ctl,res,tasker=bind_source_tasker(src,root,run,catalog('endfield')['controller'],stack,use_agents=False,expected_window=owner)
        check(); f=capture(ctl,run/'before.png'); match_review(f,reference); reward(f); row['frames']['before']=digest(f);save(out,row,exclusive=True)
        try:
            job=native_step(tasker,CLOSE,{CLOSE:graph[CLOSE]},check); row['actions'].append(dict(node=CLOSE,id=job))
            f=capture(ctl,run/'after.png'); v(f).one('收件箱',(0,40,197,86)); row['frames']['after']=digest(f); row['status']='awaiting_visual_verification'
        except BaseException:
            row.update(status='unknown',do_not_retry=True);raise
        finally:save(out,row)
    return row


def verify_dismissal(root,day,commit,return_frame,observation):
    import json
    from supervised_evidence import seal
    out=root/'state'/f'endfield-cloud-{day}-{CLOSE_STEP}.attempt.json'; row=json.loads(out.read_bytes())
    if row!=seal(row) or row['status']!='awaiting_visual_verification' or not observation: raise ValueError('No completed dismissal awaiting review')
    if contained(root,return_frame)!=contained(root/'runs',row['run'])/'after.png': raise ValueError('Review exact original return frame')
    row.update(status='visually_verified',observation=observation)
    save(out,row); assert dismissed(root,day,commit); return row
