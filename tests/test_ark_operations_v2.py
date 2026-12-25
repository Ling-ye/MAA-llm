import json,sys,tempfile,unittest,subprocess,time
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'scripts'))
import ark_operations_v2 as a
class OpsTests(unittest.TestCase):
 def test_ready_category_requires_matching_caption_and_count(self):
  def row(t,x,y):return dict(text=t,center=(x,y),score=.99)
  rows=[row("待办事项",142,1041),row("订单交付",378,1042),row("2点击全部交付",375,998),
        row("干员信赖",620,1043),row("10点击全部收取",623,998),row("线索搜集",859,1043)]
  self.assertEqual(a.ready_category(rows,"orders"),(378,1042,"2点击全部交付"))
  self.assertEqual(a.ready_category(rows,"trust"),(620,1043,"10点击全部收取"))
  for bad in (rows[1:],rows[:2]+rows[3:],rows+[rows[1]],rows+[rows[2]]):
   with self.assertRaises(RuntimeError):a.ready_category(bad,"orders")
  with self.assertRaises(RuntimeError):a.ready_category(rows,"materials")
 def setUp(self):
  self.c=a.base.read_json(Path(__file__).resolve().parents[1]/'config.example'/'ark-operations-v2.json');self.c['ready']=True;self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'state').mkdir();self.cfg=self.root/'cfg.json';self.cfg.write_text(json.dumps(self.c));self.png=self.root/'home.png';self.png.write_bytes(b'\x89PNG\r\n\x1a\n');self.p=patch.object(a,'ROOT',self.root);self.p.start()
 def tearDown(self):self.p.stop();self.tmp.cleanup()
 def test_safe_tasks(self):
  plan=a.make_plan(self.c);self.assertEqual([t['type'] for t in plan],['Recruit','Infrast','Mall','Award']);r,i,m,award=[t['params'] for t in plan]
  self.assertEqual(r['times'],4);self.assertTrue(r['refresh']);self.assertFalse(r['expedite']);self.assertEqual(r['recruitment_time'],{'3':540,'4':540,'5':540});self.assertEqual(len(r['preserve_tags']),1)
  self.assertEqual(i['mode'],0);self.assertEqual(i['drones'],'Money');self.assertFalse(i['replenish']);self.assertFalse(i['reception_send_clue']);self.assertTrue(i['reception_clue_exchange']);self.assertFalse(set(i['facility'])&{'Training','Processing','AssistantChange'});self.assertFalse(m['force_shopping_if_credit_full']);self.assertEqual(len(m['blacklist']),3)
 def test_reception_exchange_scoped_and_old_receipts_remain_compatible(self):
  self.c['operations_stage']='infrast'
  task,=a.make_plan(self.c)
  self.assertIn('Reception',task['params']['facility'])
  self.assertTrue(task['params']['reception_clue_exchange'])
  self.assertFalse(task['params']['reception_send_clue'])
  del self.c['infrast']['clue_exchange']
  historical,=a.make_plan(self.c)
  self.assertFalse(historical['params']['reception_clue_exchange'])
  self.c['infrast']['clue_exchange']='false'
  with self.assertRaises(ValueError):a.make_plan(self.c)
 def test_award_checks_daily_weekly_mail_without_other_claims(self):
  plan=a.make_plan(self.c);award=plan[-1];self.assertEqual(award['type'],'Award');self.assertTrue(award['params']['award']);self.assertTrue(award['params']['mail']);self.assertFalse(any(v for k,v in award['params'].items() if k not in ('award','mail')));self.assertNotIn('Fight',[t['type'] for t in plan])
 def test_recruit_selection_vs_confirmation(self):
  r=a.make_plan(self.c)[0]['params'];self.assertEqual(r['select'],[4,5]);self.assertEqual(r['confirm'],[3,4,5]);self.assertEqual(r['recruitment_time']['3'],540);self.assertFalse(r['force_refresh'])
 def test_plan_does_not_preflight(self):
  with patch.object(a.base,'preflight',side_effect=AssertionError('No game')):out,code=a.run(self.cfg)
  self.assertEqual(code,0);self.assertEqual(out['mode'],'plan_only')
 def test_home_gate(self):
  with self.assertRaises(RuntimeError):a.run(self.cfg,True)
 def test_final_awards_require_task_page_before_any_worker_or_attempt(self):
  with patch.object(a.base,'preflight',side_effect=AssertionError('No live calls')):
   for options in (dict(native_home=True),dict(home_reviewed=True,home_evidence=self.png)):
    with self.assertRaisesRegex(RuntimeError,'page-probe'):
     a.run(self.cfg,True,stage_name='final-awards',**options)
  self.assertFalse(a.ledger_path('final-awards').exists())
 def test_infrast_never_starts_from_homepage_or_rewrites_attempt(self):
  with patch.object(a.base,'preflight',side_effect=AssertionError('No live calls')):
   with self.assertRaisesRegex(RuntimeError,'overview-probe'):
    a.run(self.cfg,True,stage_name='infrast',native_home=True)
   with self.assertRaisesRegex(RuntimeError,'standalone'):
    a.run(self.cfg,True,True,home_evidence=self.png)
   ledger=a.guard('infrast');ledger.write_text('existing attempt')
   with self.assertRaisesRegex(RuntimeError,'never replay'):
    a.run(self.cfg,True,stage_name='infrast',infrast_overview_probe='reviewed')
   self.assertEqual(ledger.read_text(),'existing attempt')
 def test_infrast_dispatch_with_live_overview_disables_both_clue_actions(self):
  with patch.object(a.base,'preflight'),patch.object(a,'verify_infrast_overview',return_value=({'observed_epoch':time.time()},b'live')),patch.object(a,'execute_child',return_value=2) as child,patch.object(a.base,'screenshot'):
   out,code=a.run(self.cfg,True,stage_name='infrast',infrast_overview_probe='reviewed')
  self.assertEqual(code,2);child.assert_called_once()
  folder=Path(out['run_dir']);plan=a.base.read_json(folder/'0-Infrast'/'task.json')['params']
  self.assertEqual(plan['drones'],'Money');self.assertFalse(plan['replenish'])
  self.assertFalse(plan['reception_clue_exchange']);self.assertFalse(plan['reception_send_clue'])
  self.assertEqual((folder/'before.png').read_bytes(),b'live')
  self.assertIn('infrast_overview_review',out)
 def test_infrast_failed_overview_never_reserves_or_submits(self):
  with patch.object(a.base,'preflight'),patch.object(a,'verify_infrast_overview',side_effect=RuntimeError('changed')),patch.object(a,'execute_child') as child:
   with self.assertRaisesRegex(RuntimeError,'changed'):
    a.run(self.cfg,True,stage_name='infrast',infrast_overview_probe='reviewed')
  child.assert_not_called();self.assertFalse(a.ledger_path('infrast').exists())
 def test_infrast_overview_rechecks_guest_and_control(self):
  import datetime as dt,hashlib,mumu_guest
  pin={'game':'arknights'}
  probe={'identity':pin,'frame':{'path':'home.png','sha256':hashlib.sha256(self.png.read_bytes()).hexdigest(),'raw_size':[1920,1080]}}
  latest=(pin,b'fresh',dt.datetime.now(dt.timezone.utc),(1920,1080))
  with patch.object(mumu_guest,'proof',return_value=probe),patch.object(mumu_guest,'Guest') as guest,patch.object(a,'overview_markers',side_effect=[({1},{2}),({1},{2}),({1},{2}),({3},{2})]):
   guest.return_value.capture.return_value=latest
   self.assertEqual(a.verify_infrast_overview(self.c,'reviewed')[1],b'fresh')
   with self.assertRaisesRegex(RuntimeError,'control changed'):a.verify_infrast_overview(self.c,'reviewed')
   guest.return_value.capture.return_value=({'game':'arknights','pid':2},*latest[1:])
   with self.assertRaisesRegex(RuntimeError,'identity'):a.verify_infrast_overview(self.c,'reviewed')
 def test_stop_before_preflight(self):
  (self.root/'STOP').write_text('stop')
  with patch.object(a.base,'preflight',side_effect=AssertionError('No game')),patch.object(a,'require_scoped_execution'):
   with self.assertRaises(RuntimeError):a.run(self.cfg,True,True,home_evidence=self.png)
 def test_replay_rejected(self):
  a.guard().write_text('{}')
  with self.assertRaises(RuntimeError):a.guard()
 def test_accelerated_attempt_blocks_operations(self):
  (self.root/'state'/f'arknights-{a.base.game_day()}.accelerated-recovery-predll.attempt.json').write_text('{}')
  with self.assertRaises(RuntimeError):a.guard()
 def test_real_worker_plan_before_dll(self):
  bad=self.root/'bad.json';bad.write_text('{}')
  script=Path(__file__).resolve().parents[1]/'scripts'/'ark_operations_v2.py'
  done=subprocess.run([sys.executable,str(script),'--worker','--config',str(self.cfg),'--taskfile',str(bad),'--directory',str(self.root)],capture_output=True)
  self.assertEqual(done.returncode,2);self.assertEqual(json.loads(done.stdout.decode())['error'],'Worker readiness or task allowlist rejected')
 def test_bad_policy_rejected(self):
  self.c['supplement_policy']='other'
  with self.assertRaises(ValueError):a.make_plan(self.c)
 def fake(self,failed=False,stage=None):
  old=self.root/'state'/f'arknights-{a.base.game_day()}.json';old.write_text('old primary')
  def shot(c,p):Path(p).write_bytes(b'png')
  def worker(argv,log,timeout,on_pid):
   on_pid(12345);folder=Path(argv[argv.index('--directory')+1]);task=a.base.read_json(folder/'task.json');cfg=argv[argv.index('--config')+1]
   (folder/'result.json').write_text(json.dumps({'ok':not failed,'version':self.c['expected_version'],'task':task['type']}))
   events=[{'msg':msg,'details':dict(taskchain=task['type'],taskid=1,uuid='test',**({'finished_tasks':[1]} if msg==3 else {}))} for msg in [10001,10002,3]]
   (folder/'events.jsonl').write_text('\n'.join(json.dumps(x) for x in events))
   if not failed:a.base.atomic_json(folder/'worker-state.json',{'status':'complete','evidence':a.evidence.validate(folder,cfg,task,self.c['expected_version'])})
   return 2 if failed else 0
  # Construct historical bundled fixtures without re-enabling that legacy live route.
  with patch.object(a,'require_scoped_execution'),patch.object(a,'verify_infrast_dispatch'),patch.object(a.base,'preflight'),patch.object(a.base,'screenshot',side_effect=shot),patch.object(a,'execute_child',side_effect=worker):
   a.verify_infrast_dispatch.return_value=None
   if stage=='final-awards':
    with patch.object(a,'reviewed_page',return_value=({'observed_epoch':time.time()},b'live')):
     out,code=a.run(self.cfg,True,page_probe='reviewed-tasks',stage_name=stage)
   elif stage=='infrast':
    a.verify_infrast_dispatch.return_value=({'observed_epoch':time.time()},b'overview')
    out,code=a.run(self.cfg,True,infrast_overview_probe='base',stage_name=stage)
   elif stage in a.FOLLOWUPS:
    proof=dict(observed_epoch=time.time(),source='operator_reviewed_'+stage,probe='guest')
    with patch.object(a,'reviewed_page',return_value=(proof,b'live')):
     out,code=a.run(self.cfg,True,page_probe='guest',stage_name=stage)
   else:
    out,code=a.run(self.cfg,True,True,home_evidence=self.png,stage_name=stage)
  self.assertEqual(old.read_text(),'old primary');return out,code
 def test_base_followups_use_only_stock_nodes_once_without_another_shift(self):
  out,code=self.fake(stage='infrast')
  self.assertEqual(code,0)
  self.assertFalse(out['base_review']['harvest_verified'])
  ledger=a.ledger_path('infrast').read_bytes()
  for stage,node in [('infrast-collect','InfrastNotification'),('infrast-drones','DroneAssistTrade')]:
   preview,_=a.run(self.cfg,stage_name=stage)
   self.assertEqual(preview['tasks'],[dict(type='Custom',params={'task_names':[node]})])
   result,code=self.fake(stage=stage)
   self.assertEqual(code,0)
   self.assertFalse(result['base_review']['drone_spent_verified'])
   self.assertEqual(result['base_review'],a.native_report(stage=stage)['tasks']['Custom'])
   with self.assertRaisesRegex(RuntimeError,'never replay'):self.fake(stage=stage)
   self.assertEqual(ledger,a.ledger_path('infrast').read_bytes())
 def test_followup_requires_completed_bound_base_and_fresh_page(self):
  with patch.object(a.base,'preflight',side_effect=AssertionError('no game')):
   for stage in a.FOLLOWUPS:
    with self.assertRaisesRegex(RuntimeError,'page-probe'):a.run(self.cfg,True,stage_name=stage,native_home=True)
    with self.assertRaisesRegex(RuntimeError,'completed full'):a.run(self.cfg,True,stage_name=stage,page_probe='guest')
  out,_=self.fake(stage='infrast')
  (Path(out['run_dir'])/'0-Infrast'/'events.jsonl').write_text('')
  with self.assertRaises(ValueError):self.fake(stage='infrast-drones')
  self.assertFalse(a.ledger_path('infrast-drones').exists())
 def test_unknown_or_stopped_base_never_gets_a_new_collection(self):
  self.fake(failed=True,stage='infrast')
  with self.assertRaisesRegex(RuntimeError,'prior Infrast'):self.fake(stage='infrast-collect')
  (self.root/'STOP').touch()
  with self.assertRaisesRegex(RuntimeError,'STOP'):self.fake(stage='infrast-drones')
 def test_existing_manual_collection_blocks_alternate_path(self):
  self.fake(stage='infrast')
  (self.root/'state'/f'ark-harvest-{a.base.game_day()}-orders.json').touch()
  with self.assertRaisesRegex(RuntimeError,'panel collection'):self.fake(stage='infrast-collect')
 def test_failed_collection_blocks_drone_and_replay(self):
  self.fake(stage='infrast')
  self.fake(failed=True,stage='infrast-collect')
  with self.assertRaisesRegex(RuntimeError,'prior Infrast'):self.fake(stage='infrast-drones')
  with self.assertRaisesRegex(RuntimeError,'never replay'):self.fake(stage='infrast-collect')
 def test_followup_worker_rechecks_page_and_latches_before_native_call(self):
  self.fake(stage='infrast')
  original=a.base.worker
  def launch(argv,log,timeout,on_pid):
   on_pid(123)
   args=[argv[argv.index(k)+1] for k in ('--config','--taskfile','--directory')]
   with patch.object(a,'require_execution'),patch.object(a.base,'make_plan'),patch.object(a.base,'worker',return_value=2) as worker:
    with patch.object(a,'reviewed_page',side_effect=RuntimeError('page changed')):
     with self.assertRaisesRegex(RuntimeError,'page changed'):a.bound_worker(*args)
    worker.assert_not_called()
    self.assertEqual(a.bound_worker(*args),2)
    with self.assertRaisesRegex(RuntimeError,'already submitted'):a.bound_worker(*args)
    worker.assert_called_once()
   return 2
  proof=dict(observed_epoch=time.time(),source='operator_reviewed_infrast-drones',probe='guest')
  with patch.object(a,'reviewed_page',return_value=(proof,b'live')),patch.object(a.base,'preflight'),patch.object(a.base,'screenshot'),patch.object(a,'execute_child',side_effect=launch):
   rec,code=a.run(self.cfg,True,page_probe='guest',stage_name='infrast-drones')
  self.assertEqual(code,2)
  self.assertIn('worker failed',rec['error'])
  self.assertIs(a.base.worker,original)
 def test_mock_success_preserves_primary_unverified(self):
  out,code=self.fake();self.assertEqual(code,0);self.assertEqual(out['status'],'automation_completed_unverified');self.assertFalse(out['daily_reward_verified'])
 def test_failure_stops_sequence_and_retains_attempt(self):
  out,code=self.fake(True);self.assertEqual(code,2);self.assertEqual(out['tasks'][0]['status'],'unknown');self.assertTrue(all(t['status']=='planned' for t in out['tasks'][1:]))
  with self.assertRaises(RuntimeError):a.guard()
 def test_missing_fresh_evidence_blocks_execute(self):
  with self.assertRaisesRegex(RuntimeError,'evidence'):a.run(self.cfg,True,True,stage_name='mall')
 def test_stale_home_proof(self):
  import os,time
  os.utime(self.png,(time.time()-301,time.time()-301))
  with self.assertRaises(RuntimeError):a.home_proof(self.png)
 def test_unknown_never_resumes(self):
  out,_=self.fake(True)
  with self.assertRaises(RuntimeError):a.resume_check(Path(out['run_dir'])/'summary.json')
 def test_complete_never_replays(self):
  out,_=self.fake()
  with self.assertRaisesRegex(RuntimeError,'Nothing'):a.resume_check(Path(out['run_dir'])/'summary.json')
 def test_resume_planned_suffix_after_verified_prefix(self):
  out,_=self.fake();folder=Path(out['run_dir']);doc=a.base.read_json(folder/'summary.json')
  # Synthetic interruption before later stages were submitted; test data only.
  for i,item in enumerate(doc['tasks'][1:],1):
   item['status']='planned';item.pop('evidence',None)
   for p in (folder/(str(i)+'-'+item['type'])).iterdir():
    if p.name!='task.json':p.unlink()
  a.base.atomic_json(folder/'summary.json',doc)
  self.assertEqual(a.resume_check(folder/'summary.json')[3],1)
  with (folder/'0-Recruit/events.jsonl').open('a') as f:f.write('\n{}')
  with self.assertRaises(ValueError):a.resume_check(folder/'summary.json')
 def test_status_readonly(self):
  with patch.object(a.base,'preflight',side_effect=AssertionError('No game')):self.assertEqual(a.status()['status'],'not_attempted')
 def test_timeout_only_exact_child(self):
  ids=[]
  with (self.root/'timeout.log').open('wb') as log:
   # Windows venv launchers can leave a second interpreter holding timeout.log.
   interpreter = getattr(sys, "_base_executable", None) or sys.executable
   with self.assertRaisesRegex(RuntimeError,'timeout'):a.execute_child([interpreter,'-c','import time;time.sleep(10)'],log,.01,ids.append)
  self.assertEqual(len(ids),1);self.assertIsInstance(ids[0],int)
 def test_stop_only_exact_child(self):
  (self.root/'STOP').write_text('test')
  ids=[]
  with (self.root/'stop.log').open('wb') as log:
   with self.assertRaisesRegex(RuntimeError,'STOP'):a.execute_child([sys.executable,'-c','pass'],log,10,ids.append)
  self.assertEqual(ids,[]);self.assertTrue((self.root/'STOP').exists())
 def test_false_ok_without_task_events_rejected(self):
  out,_=self.fake();folder=Path(out['run_dir']);stage=folder/'0-Recruit';(stage/'events.jsonl').write_text('')
  with self.assertRaises(ValueError):a.evidence.validate(stage,folder/'config.json',a.make_plan(self.c)[0],self.c['expected_version'])
 def test_task_chain_error_rejected(self):
  out,_=self.fake();folder=Path(out['run_dir']);stage=folder/'0-Recruit'
  with (stage/'events.jsonl').open('a') as f:f.write('\n'+json.dumps({'msg':10000,'details':{}}))
  with self.assertRaises(ValueError):a.evidence.validate(stage,folder/'config.json',a.make_plan(self.c)[0],self.c['expected_version'])
 def test_status_rejects_outside_and_wrong_day(self):
  out,_=self.fake();folder=Path(out['run_dir']);outside=self.root/'summary.json';outside.write_text(json.dumps(out))
  with self.assertRaises(RuntimeError):a.status(outside)
  out['day']='1999-01-01';a.base.atomic_json(folder/'summary.json',out)
  with self.assertRaises(RuntimeError):a.status(folder/'summary.json')
 def test_status_rejects_unbound_run(self):
  out,_=self.fake();other=self.root/'runs'/'other';other.mkdir();a.base.atomic_json(other/'summary.json',out)
  with self.assertRaises(RuntimeError):a.status(other/'summary.json')
 def test_close_requires_visual_and_full_bound_evidence(self):
  out,_=self.fake();path=Path(out['run_dir'])/'summary.json'
  with self.assertRaises(RuntimeError):a.resume_check(path,require_complete=True)
  out['daily_reward_verified']=True;a.base.atomic_json(path,out)
  with self.assertRaisesRegex(RuntimeError,'mailbox'):a.resume_check(path,require_complete=True)
  a.record_final_review(path,None,self.review_pngs())
  self.assertEqual(a.resume_check(path,require_complete=True)[3],4)
  (path.parent/'3-Award/result.json').write_text('{"ok":true}')
  with self.assertRaises(ValueError):a.resume_check(path,require_complete=True)
 def test_close_rejects_planned_even_with_visual_true(self):
  out,_=self.fake();path=Path(out['run_dir'])/'summary.json';out['daily_reward_verified']=True;out['tasks'][-1]['status']='planned';a.base.atomic_json(path,out)
  with self.assertRaises(RuntimeError):a.resume_check(path,require_complete=True)
 def test_finish_guard_verifies_schema2_before_process_access(self):
  script=(Path(__file__).resolve().parents[1]/'scripts'/'finish-game.ps1').read_text(encoding='utf-8-sig')
  self.assertIn('--verify-complete --summary $Receipt',script);self.assertIn("$_.status -ne 'maa_completed'",script)
  self.assertLess(script.index('--verify-complete'),script.index('Get-CimInstance'))

 def test_resume_archives_old_error_and_allows_current_success(self):
  out,_=self.fake();folder=Path(out['run_dir']);path=folder/'summary.json';stage=folder/'3-Award'
  artifacts={p.name:p.read_bytes() for p in stage.iterdir() if p.name!='task.json'}
  for name in artifacts:(stage/name).unlink()
  out['tasks'][-1]['status']='planned';out['tasks'][-1].pop('evidence',None);out.update(status='paused',error='old screenshot failure')
  a.base.atomic_json(path,out)
  def worker(argv,log,timeout,on_pid):
   on_pid(123)
   for name,data in artifacts.items():(stage/name).write_bytes(data)
   return 0
  with patch.object(a.base,'preflight'),patch.object(a.base,'screenshot'),patch.object(a,'execute_child',side_effect=worker):
   resumed,code=a.run(self.cfg,True,True,resume=path,home_evidence=self.png)
  self.assertEqual(code,0);self.assertNotIn('error',resumed)
  previous=Path(resumed['recovery_history'][-1]['path'])
  self.assertEqual(a.base.read_json(previous)['error'],'old screenshot failure')
  self.assertEqual(a.evidence.sha(previous),resumed['recovery_history'][-1]['sha256'])


 def review_pngs(self):
  result={}
  for name in a.FINAL_REWARD_SCREENS:
   path=self.root/(name+'.png')
   path.write_bytes(self.png.read_bytes()+name.encode())
   result[name]=path
  return result

 def test_legacy_plan_is_unchanged_for_historical_results(self):
  self.c.pop('reward_review_policy')
  plan=a.make_plan(self.c)
  self.assertFalse(plan[-1]['params']['mail'])
  self.assertTrue(plan[0]['params']['expedite'])
  self.assertEqual(plan[0]['params']['select'],[4])

 def test_standalone_plans_use_exact_native_scope(self):
  for stage,kind in a.STAGES.items():
   with self.subTest(stage=stage):
    out,code=a.run(self.cfg,stage_name=stage)
    self.assertEqual(code,0)
    self.assertEqual([t['type'] for t in out['tasks']],[kind])

 def test_standalone_conflicts_with_batch_but_not_other_stages(self):
  a.guard('recruit').write_text('{}')
  with self.assertRaises(RuntimeError):a.guard('recruit')
  with self.assertRaises(RuntimeError):a.guard()
  self.assertEqual(a.guard('infrast'),a.ledger_path('infrast'))

 def test_batch_conflicts_with_standalone_stages(self):
  a.guard().write_text('{}')
  with self.assertRaises(RuntimeError):a.guard('final-awards')

 def test_standalone_award_review_requires_distinct_fresh_post_award_screens(self):
  out,code=self.fake(stage='final-awards')
  self.assertEqual(code,0)
  path=Path(out['run_dir'])/'summary.json'
  self.assertEqual(a.status(stage='final-awards')['status'],'automation_completed_unverified')
  pngs=self.review_pngs()
  with self.assertRaisesRegex(RuntimeError,'distinct'):
   a.record_final_review(path,'final-awards',dict(pngs,weekly=pngs['daily']))
  import os,time
  past=time.time()-60
  os.utime(pngs['weekly'],(past,past))
  with self.assertRaisesRegex(RuntimeError,'follow the Award run'):
   a.record_final_review(path,'final-awards',pngs)
  pngs=self.review_pngs()
  review=a.record_final_review(path,'final-awards',pngs)
  self.assertEqual(set(review),set(a.FINAL_REWARD_SCREENS))
  self.assertTrue(a.status(stage='final-awards')['daily_reward_verified'])
  self.assertEqual(a.resume_check(path,require_complete=True,stage='final-awards')[3],1)
  (path.parent/'verified-weekly.png').write_bytes(b'tampered')
  with self.assertRaisesRegex(RuntimeError,'changed: weekly'):
   a.resume_check(path,require_complete=True,stage='final-awards')

if __name__=='__main__':unittest.main()
