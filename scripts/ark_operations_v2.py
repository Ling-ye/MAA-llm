"""Explicit approved recruitment/base/credit supplement. No startup or DLL at import."""

import argparse,hashlib,json,os,subprocess,sys,time,uuid

from pathlib import Path

import runner as base
from project_paths import config_path, require_execution

import ark_v2_evidence as evidence
from ark_infrast import FOLLOWUPS, check_page

import ark_plan as original # Import before isolated child patches runner plan.

from project_paths import runtime_root
ROOT = runtime_root()
REWARD_REVIEW_POLICY = 'daily-weekly-mail-v1'
STAGES = {'recruit': 'Recruit', 'infrast': 'Infrast', 'mall': 'Mall', 'final-awards': 'Award'}
STAGES.update(dict.fromkeys(FOLLOWUPS, 'Custom'))
FINAL_REWARD_SCREENS = ('daily', 'weekly', 'mail')
INFRAST_ENTRY_POLICY = 'verified-mumu-overview-v1'


def make_plan(c):

 if c.get('supplement_policy')!='approved-ark-operations-v2':raise ValueError('Operations v2 policy mismatch')

 tasks=original.make_plan(dict(c,supplement_policy='approved-ark-operations-v1'))

 # Historical receipts require their original plan. Both execution paths reject expedited tasks.
 if c.get('reward_review_policy') is None:
  tasks[0]['params'].update(refresh=True,force_refresh=False,expedite=True,expedite_times=4)

 clue_exchange=c.get('infrast',{}).get('clue_exchange',False)
 if type(clue_exchange) is not bool:raise ValueError('infrast.clue_exchange must be a boolean')
 tasks[1]['params'].update(drones='Money',replenish=False,
                           reception_clue_exchange=clue_exchange,reception_send_clue=False)
 if c.get('infrast_entry_policy')==INFRAST_ENTRY_POLICY:
  # v6.22's full clue inventory path can quick-send even with send_clue=false.
  tasks[1]['params']['reception_clue_exchange']=False

 stage=c.get('operations_stage')
 if stage=='mall' and c.get('direct_credit_shelf'):tasks[2]['params']['visit_friends']=False
 if stage is not None and stage not in STAGES:raise ValueError('Unknown operations stage')
 policy=c.get('reward_review_policy')
 if policy not in (None,REWARD_REVIEW_POLICY):raise ValueError('Unsupported reward review policy')
 if policy==REWARD_REVIEW_POLICY:
  # Native Award processes both DailyTask and WeeklyTask, then MailBegin.
  # The other switches are never enabled by a profile.
  tasks[-1]['params']['mail']=True
  from ark_recruit_refill import POLICY, maa_recruit_task
  tasks[0]=maa_recruit_task(c.get('recruitment_policy',POLICY))
 elif stage is not None:
  raise ValueError('Standalone stages require the current operations contract')
 if stage in FOLLOWUPS:
  return [{'type':'Custom','params':{'task_names':[FOLLOWUPS[stage]]}}]
 return [t for t in tasks if stage is None or t['type']==STAGES[stage]]

ORIGINAL_MAKE_PLAN=base.make_plan



def stop_check():

 if (ROOT/'STOP').exists():raise RuntimeError('STOP requested')

def ledger_path(stage=None):
 if stage is not None and stage not in STAGES:raise ValueError('Unknown operations stage')
 suffix=f'.{stage}' if stage else ''
 return ROOT/'state'/f'arknights-{base.game_day()}.operations{suffix}.attempt.json'


def guard(stage=None):
 own=ledger_path(stage)
 # Never replay a stage even with an unknown or incomplete receipt. The
 # original bundled entry and standalone entry must not submit the same task.
 conflicts=(own,ledger_path()) if stage else (own,*(ledger_path(key) for key in STAGES))
 if any(list(p.parent.glob(p.name+'*')) for p in conflicts) or list(own.parent.glob(f'arknights-{base.game_day()}.accelerated-*.attempt.json*')):
  raise RuntimeError('Operations already attempted; inspect evidence, never replay')
 return own


def bound_summary(summary=None,stage=None):

 ledger=ledger_path(stage)

 if summary is None and not ledger.exists():return None

 bound=Path(base.read_json(ledger)['run_dir']).resolve()/'summary.json'

 path=Path(summary).resolve() if summary is not None else bound

 if path.name!='summary.json' or path.parent.parent!=(ROOT/'runs').resolve() or path!=bound:raise RuntimeError('Summary outside current operations ledger scope')

 record=base.read_json(path)

 if record.get('game')!='arknights' or record.get('day')!=base.game_day() or record.get('stage')!=stage or Path(record.get('run_dir','')).resolve()!=path.parent:raise RuntimeError('Summary game/day/run binding mismatch')

 return path,record



def status(summary=None,stage=None):

 loaded=bound_summary(summary,stage)

 if stage == 'recruit' and summary is None and Path(str(ledger_path(stage))+'.reviewed-page').exists():
  if not loaded:raise RuntimeError('Original Recruit attempt missing')
  return {**loaded[1], 'reviewed_page': native_report(stage=stage)}
 return loaded[1] if loaded else {'status':'not_attempted'}



def resume_check(summary,require_complete=False,stage=None,require_reward_review=False):

 path,record=bound_summary(summary,stage);folder=path.parent

 if path.name!='summary.json' or folder.parent!=(ROOT/'runs').resolve() or record.get('schema')!=2 or record.get('day')!=base.game_day():raise RuntimeError('Not a current v2 receipt')

 ledger=ledger_path(stage)

 if Path(base.read_json(ledger)['run_dir']).resolve()!=folder:raise RuntimeError('Attempt binding mismatch')

 if list(ledger.parent.glob(f'arknights-{base.game_day()}.accelerated-*.attempt.json*')):raise RuntimeError('Additional accelerated attempt exists')

 cfg=folder/'config.json';c=base.read_json(cfg);plan=make_plan(c)

 if evidence.sha(cfg)!=record.get('config_sha256') or len(record.get('tasks',[]))!=len(plan):raise RuntimeError('Config or task list changed')

 pending=False;completed=0

 for i,(item,task) in enumerate(zip(record['tasks'],plan)):

  stage=folder/(str(i)+'-'+task['type'])

  if item.get('type')!=task['type'] or item.get('task_sha256')!=evidence.sha(stage/'task.json') or base.read_json(stage/'task.json')!=task:raise RuntimeError('Stage binding mismatch')

  if item.get('status')=='complete' and not pending:

   evidence.validate(stage,cfg,task,c['expected_version'],item.get('evidence'))

   ws=base.read_json(stage/'worker-state.json')

   if ws.get('status')!='complete' or ws.get('evidence')!=item.get('evidence'):raise RuntimeError('Worker receipt changed')

   completed+=1

  elif item.get('status')=='planned':

   pending=True

   if set(x.name for x in stage.iterdir())!={'task.json'}:raise RuntimeError('Planned stage has execution artifacts')

  else:raise RuntimeError('Running/submitting/unknown or non-prefix completion: never replay')

 if require_reward_review:
  if pending or completed!=len(plan) or plan[-1]['type']!='Award' or record.get('status') not in ('automation_completed_unverified','visual_verified','verified','verified_closed'):
   raise RuntimeError('Award callback chain has not been verified')
 elif require_complete:

  if pending or completed!=len(plan) or record.get('daily_reward_verified') is not True or record.get('status') not in ('automation_completed_unverified','visual_verified','verified','verified_closed'):raise RuntimeError('Not fully completed and visually verified')

  if c.get('reward_review_policy')==REWARD_REVIEW_POLICY:validated_final_review(record,folder)
 elif not pending:raise RuntimeError('Nothing to resume')

 return record,c,plan,completed



def home_proof(path):

 if not path:raise RuntimeError('Fresh home PNG evidence required: --home-evidence')

 p=Path(path).resolve();data=p.read_bytes();age=time.time()-p.stat().st_mtime

 if data[:8]!=b'\x89PNG\r\n\x1a\n' or not 0<=age<=300:raise RuntimeError('Home evidence must be PNG and no older than 5 minutes')

 return {'path':str(p),'sha256':hashlib.sha256(data).hexdigest(),'mtime':p.stat().st_mtime,'reviewed_at':base.now()}



def execute_child(argv,log,timeout,on_pid):

 stop_check()

 child=subprocess.Popen(argv,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

 deadline=time.monotonic()+timeout

 try:

  on_pid(child.pid)

  while child.poll() is None:

   stopped=(ROOT/'STOP').exists()

   if stopped or time.monotonic()>deadline:

    # STOP is also observed by the worker's own loop, which invokes Asst.stop in finally.

    # Never stop another Python process or remove STOP. On timeout the exact child alone is terminated.

    if stopped:

     try:child.wait(timeout=5)

     except subprocess.TimeoutExpired:pass

    if child.poll() is None:child.terminate()

    try:child.wait(timeout=5)

    except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)

    raise RuntimeError('STOP requested' if stopped else 'Worker timeout; side effects unknown')

   time.sleep(.2)

  return child.returncode

 except BaseException:

  if child.poll() is None:

   child.terminate()

   try:child.wait(timeout=5)

   except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)

  raise



def overview_markers(png):
    """Two fixed UI foregrounds, independent of room-map pan and animation."""
    from io import BytesIO
    from PIL import Image
    with Image.open(BytesIO(png)) as image:
        frame = image.convert('RGB').resize((960,540),Image.Resampling.BOX)
    label = list(frame.crop((23,78,106,104)).getdata())
    switch = list(frame.crop((132,146,160,166)).getdata())
    white = lambda crop: {i for i,c in enumerate(crop) if min(c)>=205 and max(c)-min(c)<=40}
    title, off = white(label), white(switch)
    blue = sum(r+35<g<=b and 55<=g<=190 for r,g,b in label)
    dark = sum(max(c)<=115 for c in switch)
    if not (120<=len(title)<=230 and blue>=1450 and 12<=len(off)<=48 and dark>=355):
        raise RuntimeError('Expected base overview labels not visible (overview control and build mode OFF)')
    return title, off


def verify_infrast_overview(config, probe):
    """Bind an operator-reviewed base overview to the currently focused MuMu guest."""
    from mumu_guest import Guest, proof, utcnow
    from supervised_evidence import contained

    reviewed = proof(ROOT, probe, 'arknights', config, utcnow())
    reviewed_raw = contained(ROOT, reviewed['frame']['path']).read_bytes()
    if hashlib.sha256(reviewed_raw).hexdigest() != reviewed['frame']['sha256']:
        raise RuntimeError('Reviewed base overview frame changed')
    identity, fresh, observed, size = Guest(ROOT, 'arknights', config).capture()
    if identity != reviewed['identity'] or list(size) != list(reviewed['frame']['raw_size']):
        raise RuntimeError('Guest identity or resolution changed after base overview review')
    old, new = overview_markers(reviewed_raw), overview_markers(fresh)
    if any(len(a & b)*100 < threshold*len(a | b)
           for a,b,threshold in zip(old,new,(82,90))):
        raise RuntimeError('Base overview control changed; re-open and review the base overview')
    return {'source':'reviewed_mumu_base_overview','guest_probe':str(probe),
            'reviewed_sha256':reviewed['frame']['sha256'],'live_sha256':hashlib.sha256(fresh).hexdigest(),
            'control_sha256':hashlib.sha256(repr([sorted(s) for s in new]).encode('ascii')).hexdigest(),
            'observed_epoch':observed.timestamp()}, fresh


def require_scoped_execution(stage_name, resume):
    if stage_name is None and not resume:
        raise RuntimeError('Execute standalone stages; Infrast now requires a verified base overview')


def verify_infrast_dispatch(c, plan, start, probe):
    if not any(t['type']=='Infrast' for t in plan[start:]):
        return None
    if not probe or c.get('infrast_entry_policy')!=INFRAST_ENTRY_POLICY:
        raise RuntimeError('Legacy planned Infrast cannot resume through the misrecognized homepage path')
    base.preflight(c,False)
    return verify_infrast_overview(c,probe)


def reviewed_page(config, probe, stage):
    from mumu_guest import Guest, proof, utcnow
    from supervised_evidence import contained
    from PIL import Image, ImageChops, ImageStat
    from io import BytesIO
    if stage not in ('recruit','mall','final-awards','collect-ready',*FOLLOWUPS):
        raise RuntimeError('Unsupported page')
    old=proof(ROOT,probe,'arknights',config,utcnow())
    raw=contained(ROOT,old['frame']['path']).read_bytes()
    identity, live, observed, size=Guest(ROOT,'arknights',config).capture()
    if identity!=old['identity'] or list(size)!=old['frame']['raw_size'] or hashlib.sha256(raw).hexdigest()!=old['frame']['sha256']:
        raise RuntimeError('Guest or reviewed frame changed')
    def thumb(data):
        return Image.open(BytesIO(data)).convert('RGB').resize((160,90))
    if max(ImageStat.Stat(ImageChops.difference(thumb(raw),thumb(live))).mean)>10:
        raise RuntimeError('Recheck the business page')
    if stage in FOLLOWUPS:
        if stage == 'infrast-collect':
            overview_markers(raw)
            overview_markers(live)
        check_page(config['maa_dir'], stage, raw, live)
    return {'source':'operator_reviewed_'+stage,'probe':str(probe),'observed_epoch':observed.timestamp(),
            'live_sha256':hashlib.sha256(live).hexdigest()},live


def navigation_only(rows):
    completed=['RecruitBegin','Recruit-Entry','ToggleSettingsMenu']
    expected=completed+['RecruitBegin','ReturnButton','Recruit-Entry','ToggleSettingsMenu']*3
    sequence = []
    for name in expected:
        if name == 'Recruit-Entry':
            sequence.append((20001, 'Recruit'))
        sequence.extend(((20001, name), (20002, name)))
    actual = [(row['msg'], row['details']['details'].get('task')) for row in rows
              if row['msg'] in (20001, 20002) and row['details']['details'].get('task')]
    if actual != sequence:
        return False
    # v6.22 may emit TaskChainStopped during teardown after AllTasksCompleted.
    # It is only evidence of a failed entry, never a successful task.
    messages = [r['msg'] for r in rows if r['msg'] != 2]
    tail = [10000, 3, 10004, 5] if 10004 in messages else [10000, 3, 5]
    if [m for m in messages if m not in (20000, 20001, 20002)] != [10001, *tail]:
        return False
    if messages[-len(tail):] != tail or messages[0] != 10001 or rows[-1]['msg'] != 5:
        return False
    start = next(r['details'] for r in rows if r['msg'] == 10001)
    task_id, uid = start.get('taskid'), start.get('uuid')
    if type(task_id) is not int or task_id <= 0 or not uid:
        return False
    for row in rows:
        msg, d = row['msg'], row['details']
        if msg in (2, 5):
            continue
        if (d.get('taskchain'), d.get('taskid'), d.get('uuid')) != ('Recruit', task_id, uid):
            return False
        if msg in (3, 10004) and d.get('finished_tasks') != [task_id]:
            return False
        if msg in (20000, 20001, 20002):
            task = d['details'].get('task')
            if task and (msg == 20000 or d.get('subtask') != 'ProcessTask'):
                return False
            if not task and not (d.get('subtask') == 'AutoRecruitTask' and msg in (20000, 20001)
                                 or d.get('subtask') == 'ProcessTask' and msg == 20000):
                return False
    return True


def reviewed_guard(stage, reviewed_sha=None):
    own=ledger_path(stage)
    if stage!='recruit' or not own.exists():
        if reviewed_sha is not None:
            raise RuntimeError('Navigation review requires the original failed Recruit attempt')
        return guard(stage)
    folder, rec=bound_summary(stage=stage)
    d=folder.parent/'0-Recruit'
    events=d/'events.jsonl'
    review = own.with_suffix('.navigation-review')
    raw = events.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    cfg = folder.parent/'config.json'
    config = base.read_json(cfg)
    if (base.read_json(own)['status'] != 'unknown' or not rec.get('ended')
        or config.get('operations_stage') != 'recruit'
        or rec['status']!='unknown' or len(rec['tasks']) != 1 or rec['tasks'][0]['status']!='unknown'
        or evidence.sha(cfg) != rec['config_sha256']
        or make_plan(config) != [base.read_json(d/'task.json')]
        or rec['tasks'][0]['type'] != 'Recruit'
        or (d/'result.json').exists()
        or base.read_json(d/'worker-state.json')['status']!='unknown'
        or evidence.sha(d/'task.json')!=rec['tasks'][0]['task_sha256']
        or (reviewed_sha is not None and reviewed_sha != digest)
        or (review.exists() and review.read_text().strip() != digest)
        or not navigation_only([json.loads(line) for line in raw.decode('utf8').splitlines()])
        or list(own.parent.glob(ledger_path().name+'*'))
        or list(own.parent.glob(own.name+'?*'))
        or list(own.parent.glob(f'arknights-{base.game_day()}.accelerated-*.attempt.json*'))):
        raise RuntimeError('No proven pre-entry failure')
    if not review.exists():
        if reviewed_sha is None:
            raise RuntimeError('Review navigation events and exited worker first, then supply --review-navigation-sha256')
        with review.open('x', encoding='ascii') as out:
            out.write(digest)
    return own.with_name(own.name+'.reviewed-page')


def check_previous_base(c, action):
    day = base.game_day()
    if action == 'infrast-collect' and any((ROOT/'state').glob(f'ark-harvest-{day}*.json')):
        raise RuntimeError('Existing panel collection; do not repeat via MAA')
    for previous in ('infrast', *FOLLOWUPS):
        if previous == action or (previous != 'infrast' and not ledger_path(previous).exists()):
            continue
        loaded = bound_summary(stage=previous)
        if not loaded:
            raise RuntimeError('A completed full Infrast is required first')
        path, rec = loaded
        saved = base.read_json(path.parent/'config.json')
        if (rec.get('status') != 'automation_completed_unverified' or not rec.get('ended')
                or base.read_json(ledger_path(previous)).get('status') != rec['status']
                or saved.get('operations_stage') != previous
                or any(saved[k] != c[k] for k in ('serial','vm_index','expected_version'))
                or len(rec['tasks']) != 1 or rec['tasks'][0]['status'] != 'complete'):
            raise RuntimeError('Check prior Infrast worker and device first')
        report = native_report(path, previous)  # Also validates worker and event hashes.
        if report['tasks'][STAGES[previous]].get('facility_errors'):
            raise RuntimeError('Infrast facility error; review original worker before further input')
    if day != base.game_day():
        raise RuntimeError('Game day changed during base review')
    return day


def run(config,execute=False,home_reviewed=False,resume=None,home_evidence=None,stage_name=None,*,native_home=False,infrast_overview_probe=None,page_probe=None,reviewed_sha=None):

 c=base.load_config(config)
 from ark_recruit_refill import read_policy
 c.update(reward_review_policy=REWARD_REVIEW_POLICY,operations_stage=stage_name,
          recruitment_policy=read_policy())
 if stage_name=='mall' and page_probe:c['direct_credit_shelf']=True
 if stage_name=='infrast':
  c['infrast_entry_policy']=INFRAST_ENTRY_POLICY
 plan=make_plan(c)

 for task in plan:
  if task['type']=='Recruit' and (task['params'].get('expedite') is not False or task['params'].get('expedite_times')):raise RuntimeError('Expedited recruitment forbidden')
 if reviewed_sha is not None and not (execute and page_probe and stage_name == 'recruit'):
  raise RuntimeError('Navigation review requires --stage recruit --execute --page-probe')
 if not execute:return {'mode':'plan_only','tasks':plan},0

 if stage_name in FOLLOWUPS and (not page_probe or resume):
  raise RuntimeError('Base follow-up requires a fresh --page-probe and cannot resume')

 if stage_name=='final-awards' and not page_probe and not resume:
  raise RuntimeError('Final awards require --page-probe from the reviewed daily tasks page; the theme homepage can open Settings')
 if (stage_name=='infrast') != bool(infrast_overview_probe):
  raise RuntimeError('Infrast requires --infrast-overview-probe from its current reviewed base overview')
 if infrast_overview_probe and (native_home or home_reviewed or home_evidence):
  raise RuntimeError('Use the base overview proof alone for Infrast, not homepage proof')
 if page_probe and (resume or native_home or infrast_overview_probe or home_reviewed or home_evidence):raise RuntimeError("Use page probe alone")
 if not infrast_overview_probe and not page_probe:
  if native_home and (home_reviewed or home_evidence):raise RuntimeError('Choose native Home or manual evidence, not both')
  if not native_home and not home_reviewed:raise RuntimeError('Verify current Arknights home before --home-reviewed')
 require_scoped_execution(stage_name,resume)

 if c.get('ready') is not True:raise RuntimeError('Config not ready')

 proof=None if native_home or infrast_overview_probe or page_probe else home_proof(home_evidence)
 overview_frame=None

 with base.game_lock(ROOT, "arknights"):

  stop_check()
  if stage_name in FOLLOWUPS:
   guard(stage_name)
   c['followup_day']=check_previous_base(c,stage_name)
   c['task_timeout_seconds']=min(c['task_timeout_seconds'],300)
  if native_home:
   if not resume:guard(stage_name)
   base.preflight(c,False)
   proof=check_native_home(c)
  elif page_probe:
   base.preflight(c,False)
   proof,overview_frame=reviewed_page(c,page_probe,stage_name)
  elif not infrast_overview_probe:proof=home_proof(home_evidence)

  if resume:

   record,c,plan,start=resume_check(resume,stage=stage_name);folder=Path(resume).resolve().parent;cfg=folder/'config.json';ledger=ledger_path(stage_name)

  else:
   ledger=reviewed_guard(stage_name,reviewed_sha) if page_probe else guard(stage_name);start=0

  overview=verify_infrast_dispatch(c,plan,start,infrast_overview_probe)
  if overview is not None:proof,overview_frame=overview

  if not resume:

   if stage_name in FOLLOWUPS and c['followup_day']!=base.game_day():
    raise RuntimeError('Game day changed before base reservation')
   folder=ROOT/'runs'/('ark-operations-v2-'+base.dt.datetime.now(base.TZ).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]);folder.mkdir(parents=True)

   cfg=folder/'config.json';base.atomic_json(cfg,c)

   primary=ROOT/'state'/f'arknights-{base.game_day()}.json'

   record={'schema':2,'game':'arknights','day':base.game_day(),'stage':stage_name,'status':'planned','run_dir':str(folder),'plan_version':'approved-ark-operations-v2','config_sha256':evidence.sha(cfg),'tasks':[],'daily_reward_verified':False,'primary_receipt':str(primary),'primary_sha256':evidence.sha(primary) if primary.exists() else None}

   for i,task in enumerate(plan):

    stage=folder/(str(i)+'-'+task['type']);stage.mkdir();base.atomic_json(stage/'task.json',task)

    record['tasks'].append({'type':task['type'],'status':'planned','task_sha256':evidence.sha(stage/'task.json')})

   with ledger.open('x',encoding='utf8') as f:json.dump({'run_dir':str(folder),'status':'planned'},f)

  if resume:
   previous=Path(resume).read_bytes();archive=folder/('resume-before-'+uuid.uuid4().hex+'.json');archive.write_bytes(previous)
   record.setdefault('recovery_history',[]).append({'path':str(archive),'sha256':evidence.sha(archive),'at':base.now(),'previous_status':record.get('status')})
   record.pop('error',None);record.pop('capture_error',None)
  def save():

   base.atomic_json(folder/'summary.json',record);base.atomic_json(ledger,{'run_dir':str(folder),'status':record['status']})

  record["page_review" if page_probe else "infrast_overview_review" if overview_frame is not None else "home_review"]=proof;save();active=None

  try:

   before=folder/('resume-before.png' if resume else 'before.png')
   if overview_frame is not None:
    before.write_bytes(overview_frame)
   else:
    if not native_home:base.preflight(c,False)
    base.screenshot(c,before)

   for i in range(start,len(plan)):

    if i==start:
     if native_home or overview_frame is not None:
      if not 0<=time.time()-proof["observed_epoch"]<=45:
       raise RuntimeError("Live entry verification expired before submission")
     else:home_proof(home_evidence)

    stop_check();task=plan[i];stage=folder/(str(i)+'-'+task['type']);active=record['tasks'][i]
    if stage_name in FOLLOWUPS and c['followup_day']!=base.game_day():
     raise RuntimeError('Game day changed before base follow-up')

    active['status']='submitting';record['status']='submitting';save()

    with (stage/'worker.log').open('wb') as log:

     # The child publishes its running handshake before touching DLL/ADB; submission is already durably uncertain.

     def pid_started(pid):active.update(child_pid=pid,status='running');record.update(status='running');save()

     code=execute_child([sys.executable,str(Path(__file__).resolve()),'--worker','--config',str(cfg),'--taskfile',str(stage/'task.json'),'--directory',str(stage)],log,c['task_timeout_seconds'],pid_started)

    if code!=0:raise RuntimeError(task['type']+' worker failed; never replay')

    active['evidence']=evidence.validate(stage,cfg,task,c['expected_version'])

    ws=base.read_json(stage/'worker-state.json')

    if ws.get('status')!='complete' or ws.get('evidence')!=active['evidence']:raise RuntimeError('Worker evidence binding missing or changed')

    active['status']='complete';record['status']='running';save();active=None

    base.screenshot(c,stage/'after.png')
    if task['type'] in ('Infrast','Custom'):
     from ark_native_evidence import summarize
     record['base_review']=summarize(task['type'],stage/'events.jsonl',record['tasks'][i]['evidence'],task)

   record['status']='automation_completed_unverified';code=0

  except Exception as exc:

   if active is not None:active['status']='unknown'

   record.update(status='unknown' if active is not None else 'paused',error=str(exc));code=2

   try:base.screenshot(c,folder/'blocked.png')

   except Exception as capture:record['capture_error']=str(capture)

  finally:record['ended']=base.now();save()

  return record,code



NATIVE_HOME_TASK={"type":"Custom","params":{"task_names":["Home"]}}


def native_home_worker(config,taskfile,directory):
    c=base.load_config(config)
    if (base.read_json(taskfile)!=NATIVE_HOME_TASK or c.get("ready") is not True
            or c.get("expected_version")!="v6.22.0"):
        raise RuntimeError("Only the fixed pinned native Home recognizer is allowed")
    stop_check()
    # Refuse resources that could turn the read-only stock Home node into an action.
    from ark_native_evidence import validate_home_resources
    validate_home_resources(Path(c["maa_dir"]))
    base.make_plan=lambda _: [NATIVE_HOME_TASK]
    return base.worker(config,taskfile,directory)


def check_native_home(c):
    from ark_native_evidence import home_terminal
    directory=ROOT/"runs"/("ark-home-native-"+uuid.uuid4().hex)
    directory.mkdir(parents=True)
    cfg=directory/"config.json"
    # Establish a tight worker deadline without changing the gameplay config.
    base.atomic_json(cfg,dict(c,task_timeout_seconds=45))
    base.atomic_json(directory/"task.json",NATIVE_HOME_TASK)
    with (directory/"worker.log").open("xb") as out:
        code=execute_child([sys.executable,str(Path(__file__).resolve()),"--native-home-worker",
              "--config",str(cfg),"--taskfile",str(directory/"task.json"),"--directory",str(directory)],
              out,45,lambda _:None)
    if code!=0:
        raise RuntimeError("MAA could not positively recognize an Arknights homepage, no operation submitted")
    proof=evidence.validate(directory,cfg,NATIVE_HOME_TASK,c["expected_version"])
    recog=home_terminal(directory/"events.jsonl",proof)
    return {"source":"maa_native_home_template","path":str(directory),
            "proof":proof,"home_match":recog,"observed_epoch":time.time(),"reviewed_at":base.now()}


def native_report(summary=None,stage=None):
    from ark_native_evidence import summarize
    loaded=bound_summary(summary,stage)
    if loaded and stage=='recruit' and summary is None:
        retry=Path(str(ledger_path(stage))+'.reviewed-page')
        if retry.exists():
            folder=Path(base.read_json(retry)['run_dir']).resolve()
            record=base.read_json(folder/'summary.json')
            if (folder.parent!=(ROOT/'runs').resolve() or record['day']!=base.game_day()
                    or record['stage']!=stage or record['game']!='arknights'
                    or Path(record['run_dir']).resolve()!=folder or record['page_review']['source']!='operator_reviewed_recruit'):
                raise RuntimeError('Reviewed-page recovery identity changed')
            loaded=folder/'summary.json',record
    if loaded is None:
        return {"status":"not_attempted","stage":stage,"game_action_performed":False}
    path,record=loaded
    folder=path.parent
    cfg=folder/"config.json"
    if evidence.sha(cfg)!=record.get("config_sha256"):
        raise RuntimeError("Config receipt changed")
    config=base.read_json(cfg)
    if stage=='mall' and record.get('page_review',{}).get('source')=='operator_reviewed_mall':
        config['direct_credit_shelf']=True
    plan=make_plan(config)
    if len(plan)!=len(record.get("tasks",[])):
        raise RuntimeError("Plan/receipt length mismatch")
    results={}
    for idx,(task,item) in enumerate(zip(plan,record["tasks"])):
        kind=task["type"]
        evidence_dir=folder/f"{idx}-{kind}"
        if item.get("type")!=kind or evidence.sha(evidence_dir/"task.json")!=item.get("task_sha256"):
            raise RuntimeError("Task receipt changed")
        if item.get("status")!="complete":
            results[kind]={"status":item.get("status","unknown")}
            continue
        stored=base.read_json(evidence_dir/"worker-state.json")
        if stored.get("status")!="complete" or stored.get("evidence")!=item.get("evidence") or not stored.get("evidence"):
            raise RuntimeError("Worker receipt missing or changed")
        proof=evidence.validate(evidence_dir,cfg,task,config["expected_version"],item["evidence"])
        results[kind]=summarize(kind,evidence_dir/"events.jsonl",proof,task)
    return {"status":"native_evidence_report","stage":stage,"summary":str(path),"tasks":results,
            "game_action_performed":False}


def bound_worker(config,taskfile,directory):

 c=base.load_config(config);task=base.read_json(taskfile)

 if task.get('type')=='Recruit' and (task['params'].get('expedite') is not False or task['params'].get('expedite_times')):
  raise RuntimeError('Expedited recruitment forbidden')
 if c.get('ready') is not True or task not in make_plan(c):raise RuntimeError('Worker readiness or task allowlist rejected')

 stop_check();folder=Path(directory).resolve()
 if task['type']=='Custom':
  require_execution('arknights')
  name=c['operations_stage']
  path,rec=bound_summary(stage=name)
  if (folder!=path.parent/'0-Custom' or Path(config).resolve()!=path.parent/'config.json'
      or Path(taskfile).resolve()!=folder/'task.json' or rec['status'] not in ('submitting','running')
      or c['followup_day']!=base.game_day() or rec['config_sha256']!=evidence.sha(config)
      or rec['tasks'][0]['task_sha256']!=evidence.sha(taskfile)
      or rec['page_review']['source']!='operator_reviewed_'+name):
   raise RuntimeError('Unbound base follow-up')
  if (folder/'submission.lock').exists():raise RuntimeError('Base follow-up already submitted')
  check_previous_base(c,name)
  reviewed_page(c,rec['page_review']['probe'],name)
  stop_check()
  if c['followup_day']!=base.game_day():raise RuntimeError('Game day changed')
  with (folder/'submission.lock').open('x'):pass

 base.atomic_json(folder/'worker-state.json',{'status':'running','pid':os.getpid(),'task_sha256':evidence.sha(taskfile),'config_sha256':evidence.sha(config),'at':base.now()})

 base.make_plan=make_plan

 try:

  code=base.worker(config,taskfile,directory)

  proof=evidence.validate(folder,config,task,c['expected_version']) if code==0 else None

  base.atomic_json(folder/'worker-state.json',{'status':'complete' if code==0 else 'unknown','evidence':proof,'at':base.now()});return code

 except Exception:

  base.atomic_json(folder/'worker-state.json',{'status':'unknown','at':base.now()});raise



def validated_final_review(record,folder):
    review=record.get('final_reward_review')
    if not isinstance(review,dict) or set(review)!=set(FINAL_REWARD_SCREENS):
        raise RuntimeError('Daily, weekly and mailbox visual review all required')
    for name in FINAL_REWARD_SCREENS:
        item=review[name]
        path=folder/f'verified-{name}.png'
        if (item.get('status')!='no_claimable_remaining' or not path.is_file()
                or item.get('sha256')!=evidence.sha(path)):
            raise RuntimeError('Final reward review proof missing or changed: '+name)
    if len({item['sha256'] for item in review.values()})!=len(FINAL_REWARD_SCREENS):
        raise RuntimeError('Final reward review requires three distinct screens')
    return review


def record_final_review(summary,stage,paths):
    if stage not in (None,'final-awards'):
        raise RuntimeError('Final reward review requires the Award run')
    with base.game_lock(ROOT, "arknights"):
        stop_check()
        path,record=bound_summary(summary,stage)
        saved,config,plan,_=resume_check(path,stage=stage,require_reward_review=True)
        if config.get('reward_review_policy')!=REWARD_REVIEW_POLICY:
            raise RuntimeError('Award run did not enable the full reward scope')
        folder=path.parent
        if 'final_reward_review' in saved:
            return validated_final_review(saved,folder)
        award_frame=folder/f'{len(plan)-1}-Award'/'after.png'
        if not award_frame.is_file():
            raise RuntimeError('Post-Award capture missing')
        completed_mtime=award_frame.stat().st_mtime
        proofs={}
        for name in FINAL_REWARD_SCREENS:
            proof=home_proof(paths[name])
            if proof['mtime']<completed_mtime:
                raise RuntimeError('Visual review must follow the Award run: '+name)
            data=Path(proof['path']).read_bytes()
            if hashlib.sha256(data).hexdigest()!=proof['sha256']:
                raise RuntimeError('Review screenshot changed during upload')
            proofs[name]=(proof,data)
        if len({p['sha256'] for p,_ in proofs.values()})!=len(FINAL_REWARD_SCREENS):
            raise RuntimeError('Final reward review requires three distinct screens')
        if record['day']!=base.game_day():
            raise RuntimeError('Game day changed during review')
        review={}
        for name,(proof,data) in proofs.items():
            with (folder/f'verified-{name}.png').open('xb') as out:out.write(data)
            review[name]={'status':'no_claimable_remaining','sha256':proof['sha256'],
                          'reviewed_at':proof['reviewed_at']}
        record.update(final_reward_review=review,daily_reward_verified=True,
                      status='visual_verified')
        base.atomic_json(path,record)
        return validated_final_review(record,folder)


FOLLOW_UP = {"orders": ("订单交付","点击全部交付"),
             "trust": ("干员信赖","点击全部收取"),
             "materials": ("材料产出","点击全部收取")}


def ready_category(rows,category):
    import re
    caption,action=FOLLOW_UP[category]
    labels=[(r["text"].strip(),r["center"]) for r in rows if r["score"]>=.90]
    if not any(t=="待办事项" and x<230 and 1015<=y<=1065 for t,(x,y) in labels):
        raise RuntimeError("Review the open task panel")
    hits=[xy for t,xy in labels if t==caption]
    if len(hits)!=1:
        raise RuntimeError("No unique task category")
    x,y=hits[0]
    badges=[t for t,(bx,by) in labels if abs(bx-x)<=22 and 982<=by<=1011
            and re.fullmatch(r"[1-9][0-9]{0,2}"+action,t)]
    if not (290<=x<=1530 and 1020<=y<=1060 and len(badges)==1):
        raise RuntimeError("No aligned collect-all badge")
    return round(x),round(y),badges[0]


def collect_ready(config,probe,category=None):
    from mumu_guest import Guest
    from PIL import Image
    from io import BytesIO
    c=base.load_config(config)
    if c.get('ready') is not True:
        raise RuntimeError('Config not ready')
    with base.game_lock(ROOT, "arknights"):
        stop_check()
        if ledger_path('infrast-collect').exists():
            raise RuntimeError('Native collection already attempted; inspect its receipt')
        check_previous_base(c,'collect-ready')
        base.preflight(c,False)
        review,live=reviewed_page(c,probe,'collect-ready')
        frame=Image.open(BytesIO(live)).convert('RGB')
        if frame.size!=(1920,1080):
            raise RuntimeError('Unexpected display')
        x,y=354,1042
        if category:
            from azp.ocr_engine import ocr_roi
            from supervised_evidence import contained
            def identify(picture):
                return ready_category(ocr_roi(picture,roi=(0,954,1620,1080),min_score=.9)["items"],category)
            x,y,badge=identify(frame)
            snapshot=base.read_json(contained(ROOT,probe))
            raw=contained(ROOT,snapshot["frame"]["path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=snapshot["frame"]["sha256"]:
                raise RuntimeError("Reviewed category image changed")
            if identify(Image.open(BytesIO(raw)).convert("RGB"))!=(x,y,badge):
                raise RuntimeError("Task moved after review")
            review.update(category=category,badge=badge)
        band=frame.crop((x-54,980,x+101,1014))
        if sum(b>160 and g>100 and r<95 for r,g,b in (band.get_flattened_data() if hasattr(band,'get_flattened_data') else band.getdata()))<800:
            raise RuntimeError('Missing blue collect-all hint')
        suffix='-'+category if category else ''
        day=base.game_day()
        path=ROOT/'state'/f'ark-harvest-{day}{suffix}.json'
        guest=Guest(ROOT,'arknights',c)
        if category:
            current=guest.capture()
            target=(x-90,980,x+85,1063)
            fresh=Image.open(BytesIO(current[1])).convert("RGB")
            if (current[0]!=snapshot["identity"] or fresh.size!=frame.size or
                fresh.crop(target).tobytes()!=frame.crop(target).tobytes() or
                not 0<=time.time()-review["observed_epoch"]<=45):
                raise RuntimeError("Live task button changed")
        stop_check()
        if day!=base.game_day():
            raise RuntimeError("Day changed before collection")
        with path.open('x') as out:json.dump(review,out)
        guest.adb('shell','input','tap',str(x),str(y))
        return {'status':'review_required','receipt':str(path)}


def weekly_action(config, action, probe, execute):
    """Only the verified current stage. No last-battle, retry or refill branches."""
    import ark_weekly as weekly
    import mumu_guest as mg
    from daily_vision import guest_frame, Frame
    from mumu_daily import load_record
    from supervised_evidence import need, save
    now=mg.utcnow()
    day=base.game_day(now)
    period=weekly.week(now) if action=="annihilation" else day
    policy=weekly.settings()
    inspect=weekly.commission if action=="annihilation" else weekly.reception
    folder,old=weekly.history(ROOT,now,action)
    report=dict(action=action,period=period,completed=len([r for r in old if r["status"]=="verified"]),
                game_action_performed=False)
    if any(row["status"]!="verified" for row in old):
        return dict(report,status="unresolved_no_replay")
    if not probe:
        need(not execute,"Provide a fresh full stage probe")
        return dict(report,status="plan_only",policy=policy)
    approved,frame=guest_frame(ROOT,probe,"arknights",now)
    reviewed=inspect(frame)
    report.update(observed=reviewed,status=reviewed["status"])
    if action=="annihilation":
        report["status"]=weekly.allowance(reviewed,policy,len(old))
    if not execute or report["status"] not in ("ready","can_insert","select_prts"):
        return report
    require_execution("arknights")
    c=base.load_config(config)
    need(c.get("ready") is True and c["expected_version"]=="v6.22.0","Unreviewed Arknights version")
    with base.game_lock(ROOT,"arknights"):
        stop_check()
        base.check_ark_instance(c)
        other="annihilation" if action=="reception" else "reception"
        need(all(r["status"]=="verified" for r in weekly.history(ROOT,mg.utcnow(),other)[1]),
             "Review the unresolved Arknights submission before any new action")
        if action=="reception":
            need(policy.get("reception") is True and not old,"Reception disabled or already attempted")
            check_previous_base(c,action)
        for item in ("sanity-event-stage","sanity-tl9","reception"):
            entry=load_record(ROOT,"arknights",item,mg.utcnow())
            need(not entry or entry.get("status") in ("verified","observed_already_done","observed_ineligible"),
                 "Unsettled Arknights operation")
            if item==action and entry and entry["status"]!="observed_ineligible":
                raise RuntimeError("This reception already has a terminal receipt")
        need(weekly.history(ROOT,mg.utcnow(),action)==(folder,old),"Journal changed")
        guest=mg.Guest(ROOT,"arknights",mg.config("arknights"))
        identity=approved["identity"]

        def check():
            stop_check()
            need(base.game_day()==day and guest.identity()==identity and weekly.settings()==policy,
                 "Instance, day or approved policy changed")

        def capture():
            check()
            shot=guest.capture()
            need(shot[0]==identity,"Session changed")
            return shot,Frame(shot[1],"arknights")

        def tap(point,shot):
            check()
            need(0 <= (mg.utcnow()-shot[2]).total_seconds()<15,"Refresh the current capture")
            guest.adb("shell","input","tap",*(str(round(p*1.5)) for p in point))

        def wait_for(node,seconds):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                time.sleep(1)
                shot,pic=capture()
                pos=weekly.template(pic,node)
                if pos:
                    pic.reject_prompt()
                    return shot,pic,pos
            raise RuntimeError("Missing MAA node "+node+"; do not replay")

        first=True
        while True:
            shot,pic=capture()
            observed=inspect(pic)
            if first:
                need((mg.utcnow()-now).total_seconds()<mg.TTL and observed==reviewed,
                     "Reviewed weekly screen changed")
                need(mg.proof(ROOT,probe,"arknights",guest.cfg,mg.utcnow())==approved,"Changed stage probe")
                first=False
            if action=="annihilation":
                if old and report["game_action_performed"]:
                    need(all(reviewed[key]==observed.get(key) for key in
                             ("stage","cap","earned","tickets","sanity","sanity_max")),
                         "Commission state changed after settlement")
                state=weekly.allowance(observed,policy,len(old))
                if state not in ("ready","select_prts"):
                    return dict(report,status=state,observed=observed)
                if old:
                    need(old[-1]["after"]["earned"]==observed["earned"]
                         and old[-1]["after"]["cap"]==observed["cap"],"Weekly balance changed")
            index=len(old)+1
            folder.mkdir(parents=True,exist_ok=True)
            path=folder/f"{index:02}.json"
            row=dict(index=index,action=action,period=period,day=day,status="reserved_no_replay",
                     before=observed,frames=[],session=identity)

            def record(captured):
                proof=mg.record_frame(ROOT,captured)
                row["frames"].append(dict(proof["frame"],captured_at=proof["captured_at"],probe=proof["probe"]))

            record(shot)
            save(path,row,exclusive=True)
            if observed["status"]=="select_prts":
                tap(observed["target"],shot)
                time.sleep(1)
                shot,pic=capture()
                armed=weekly.commission(pic)
                need(armed["status"]=="ready" and all(armed[k]==observed[k] for k in
                     ("stage","cap","earned","tickets","sanity","sanity_max")),"PRTS selection changed")
                row.update(selection=observed,before=armed)
                observed=armed
                record(shot)
                save(path,row)
            tap(observed["target"],shot)
            if action=="annihilation":
                confirm,dialog,point=wait_for("AnnihilationConfirm",15)
                dialog.one("确认使用",(991,580,1280,720))
                record(confirm)
                save(path,row)
                tap(point,confirm)
                result,_,_=wait_for("EndOfActionAnnihilation",90)
                record(result)
                save(path,row)
                x,y,w,h=weekly.definitions(Path(c["maa_dir"])/"resource")["ClickCorner"]["specificRect"]
                tap((x+w//2,y+h//2),result)
                time.sleep(3)
                shot,pic=capture()
                after=weekly.commission(pic,settlement=True)
                outcome=weekly.settle(observed,after)
            else:
                if observed["status"]=="can_insert":
                    time.sleep(2)
                    inserted,img=capture()
                    state=weekly.reception(img)
                    record(inserted)
                    save(path,row)
                    need(state["status"]=="ready" and state["placed"]==7,
                         "Not all seven clues placed; no exchange or gift")
                    tap(state["target"],inserted)
                time.sleep(5)
                shot,pic=capture()
                after=weekly.reception(pic)
                need(after["status"]=="exchange_active","Exchange countdown missing")
                outcome=dict(exchange_remaining_seconds=after["seconds"])
            record(shot)
            check()
            need(len({f["sha256"] for f in row["frames"]})==len(row["frames"]),"Duplicated evidence")
            row.update(status="verified",after=after,result=outcome)
            save(path,row)
            old.append(row)
            report.update(status="verified",game_action_performed=True,completed=index,observed=after,
                          result=outcome,receipt=path.relative_to(ROOT).as_posix())
            if action=="reception" or after["status"] not in ("ready","select_prts"):
                return report
            reviewed=after


def main():

 p=argparse.ArgumentParser();p.add_argument('--config',default=str(config_path('ark-operations-v2.json')));p.add_argument('--execute',action='store_true');p.add_argument('--home-reviewed',action='store_true');p.add_argument('--worker',action='store_true');p.add_argument('--taskfile');p.add_argument('--directory');p.add_argument('--verify-complete',action='store_true');p.add_argument('--status',action='store_true');p.add_argument('--summary');p.add_argument('--home-evidence');p.add_argument('--resume')
 p.add_argument('--stage',choices=STAGES)
 p.add_argument('--native-home',action='store_true',help='Verify a current logged-in homepage using native Maa Home template, no navigation')
 p.add_argument('--page-probe')
 p.add_argument('--weekly-action',choices=('annihilation','reception'))
 p.add_argument('--review-navigation-sha256', type=str.lower, help='Reviewed failed Recruit navigation log digest, after confirming worker exit')
 p.add_argument('--infrast-overview-probe',help='Fresh MuMu probe of the operator-reviewed base overview (build mode OFF)')
 p.add_argument('--native-home-worker',action='store_true',help=argparse.SUPPRESS)
 p.add_argument('--native-report',action='store_true',help='Read verified native callbacks; no game input or recognition run')
 p.add_argument('--record-final-review',action='store_true',help='Operator attests daily, weekly and mail screens show no claimable rewards')
 for name in FINAL_REWARD_SCREENS:p.add_argument(f'--{name}-evidence')
 p.add_argument('--collect-ready',action='store_true')
 p.add_argument('--category',choices=tuple(FOLLOW_UP),help='One reviewed post-shift category only, with --collect-ready')
 a=p.parse_args()

 try:

  if a.execute:require_execution('arknights')
  if a.weekly_action:
   if a.stage or a.worker or a.resume or a.collect_ready or a.native_home or a.native_report or a.record_final_review:
    raise ValueError("Weekly action requires its own command")
   result=weekly_action(a.config,a.weekly_action,a.page_probe,a.execute)
   print(json.dumps(result,ensure_ascii=False))
   return 2 if result["status"]=="unresolved_no_replay" else 0
  if a.category and not a.collect_ready:raise RuntimeError('Category requires --collect-ready')
  if a.collect_ready:
   if not a.execute or not a.page_probe or a.stage!='infrast':raise RuntimeError('Reviewed harvest panel required')
   print(collect_ready(a.config,a.page_probe,a.category));return 0
  if a.native_home_worker:
   return native_home_worker(a.config,a.taskfile,a.directory)
  if a.native_report:
   print(json.dumps(native_report(a.summary,a.stage),ensure_ascii=False));return 0
  if a.worker:

   # Isolated child uses this fixed approved allowlist; base worker still enforces membership,

   # exact MAA version, STOP, timeouts and callback success. No arbitrary caller task is accepted.

   return bound_worker(a.config,a.taskfile,a.directory)

  if a.record_final_review:
   if not a.summary:raise RuntimeError('--summary required')
   paths={name:getattr(a,f'{name}_evidence') for name in FINAL_REWARD_SCREENS}
   print(json.dumps(record_final_review(a.summary,a.stage,paths),ensure_ascii=False));return 0
  if a.verify_complete:

   if not a.summary:raise RuntimeError('--summary required')

   resume_check(a.summary,require_complete=True,stage=a.stage)
   print(json.dumps({'verified_complete':True,'day':base.game_day(),'scope':a.stage or 'operations'}));return 0

  if a.status:print(json.dumps(status(a.summary,a.stage),ensure_ascii=False));return 0

  out,code=run(a.config,a.execute,a.home_reviewed,a.resume,a.home_evidence,a.stage,native_home=a.native_home,infrast_overview_probe=a.infrast_overview_probe,page_probe=a.page_probe,reviewed_sha=a.review_navigation_sha256);print(json.dumps(out,ensure_ascii=False));return code

 except Exception as e:print(json.dumps({'status':'blocked','error':str(e)},ensure_ascii=False));return 2

if __name__=='__main__':raise SystemExit(main())
