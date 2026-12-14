'use strict';
// Bench-only flex follow; the existing firmware heartbeat remains mandatory.
let benchToken=null, benchTimer=null, benchEpoch=0, benchStopping=false;
const benchRows=$('bench-practice-rows');
names.forEach((name,i)=>{
  const row=document.createElement('div'); row.className='servo-row';
  row.innerHTML=`<label><input type="checkbox" id="bench-select-${i}"> ${name}</label><label>Zero (°)<input type="number" id="bench-rest-${i}" min="0" max="180" step="1" value="0"></label><label>Travel (°)<input type="number" id="bench-travel-${i}" min="-180" max="180" step="1" value="10"></label><span id="bench-command-${i}">Command: —</span>`;
  benchRows.append(row);
});
function benchSettings() {
  return names.map((_,i)=>{
    const a=$(`bench-rest-${i}`).value.trim(), b=$(`bench-travel-${i}`).value.trim();
    const rest=Number(a), travel=Number(b);
    if (!a || !b || !Number.isInteger(rest) || !Number.isInteger(travel) || rest<0 || rest>180 || Math.abs(travel)<1 || Math.abs(travel)>180 || rest+travel<0 || rest+travel>180)
      throw new Error('For each finger use zero 0–180°, travel ±1–180°, and an end position within 0–180°.');
    return {rest,travel};
  });
}
async function stopBenchFollow() {
  const wasActive=!!benchToken || practice.starting || practice.running;
  benchEpoch++; benchToken=null; clearTimeout(benchTimer);
  $('bench-practice-start').disabled=true;
  if (!wasActive) { $('bench-practice-start').disabled=false; return true; }
  benchStopping=true;
  try {
    await api('stop',{});
    $('bench-practice-status').textContent='Stop sent. PWM detachment does not guarantee release; cut servo power and release the mechanism as needed.';
    return true;
  } catch (error) {
    $('bench-practice-status').textContent='Stop could not be confirmed. Cut servo power and release the mechanism.';
    notify('Stop could not be confirmed. Cut servo power and release the mechanism.',true);
    return false;
  } finally { benchStopping=false; $('bench-practice-start').disabled=false; }
}
async function renewBenchFollow(token) {
  if (token!==benchToken) return;
  if (document.hidden || location.hash!=='#practice' || !practice.running || practice.mode!=='bench_follow') {
    if (practice.mode==='bench_follow') finishPractice('Bench follow stopped because the page was hidden or left.');
    return;
  }
  try {
    await api('servos/heartbeat',{token});
    if (token===benchToken) benchTimer=setTimeout(()=>renewBenchFollow(token),180);
  } catch(error) {
    if (token!==benchToken) return;
    if (error.code==='servo_session_replaced') {
      benchEpoch++; benchToken=null; clearTimeout(benchTimer); practice.mode='passive';
      finishPractice('This bench session was replaced by another window. Check the rig and its current controller.');
    } else finishPractice('Bench follow stopped: heartbeat failed. Cut power if movement continues.');
  }
}
async function startBenchFollow() {
  requireIdle(); requireLive(); const profile=requireProfile();
  if (benchStopping) throw new Error('Wait for the previous stop to finish.');
  if (state.mode==='Demo') throw new Error('Demo does not drive servos. Connect a dummy rig over USB or Wi-Fi.');
  if (!$('bench-practice-confirm').checked) throw new Error('Confirm the rig is an unloaded dummy bench with no person connected.');
  const selected=names.map((_,i)=>i).filter(i=>$(`bench-select-${i}`).checked);
  if (!selected.length) throw new Error('Select at least one servo.');
  if (selected.some(i=>!state.current?.curl?.[i])) throw new Error('Calibrate each selected finger first.');
  const settings=benchSettings();
  const epoch=++benchEpoch;
  practice.starting=true; practice.mode='bench_follow'; $('bench-practice-start').disabled=true; $('practice-start').disabled=true; syncLocks();
  try {
    const live=await api(`live?profile_id=${profile}`);
    if (epoch!==benchEpoch || document.hidden || location.hash!=='#practice' || profile!==state.profile) return;
    const issue=practiceSampleIssue(live); if(issue) throw new Error(issue);
    if (live.sample.armed) throw new Error('Stop existing assistance before starting bench follow.');
    const result=await api('servos/start',{mode:'follow',selected,settings,profile_id:profile,bench_confirmed:true});
    if (epoch!==benchEpoch || document.hidden || location.hash!=='#practice' || profile!==state.profile) {
      await api('stop',{}).catch(()=>{}); return;
    }
    benchToken=result.token;
    practice.min=names.map(()=>null); practice.max=names.map(()=>null);
    practice.profile=profile; practice.boot=live.sample.boot; practice.lastMs=null; practice.sampleCount=0;
    practice.source=state.mode; practice.calibration=JSON.parse(JSON.stringify(state.current.curl));
    practice.benchMask=selected.reduce((mask,i)=>mask|(1<<i),0); practice.sawArmed=false; practice.startedAt=performance.now();
    practice.running=true; practice.starting=false;
    $('practice-mode-label').textContent='Dummy bench · servo following';
    $('practice-finish').disabled=false; $('bench-practice-status').textContent='Command sent. Waiting for armed telemetry; use Stop servos or the independent power cutoff to stop.';
    $('practice-status').textContent='Dummy bench follow in progress. Observed ranges include servo-driven movement.';
    syncLocks(); renewBenchFollow(benchToken);
  } catch(error) {
    if (epoch===benchEpoch) finishPractice('Bench follow did not start. '+error.message);
    throw error;
  }
}
$('bench-practice-start').addEventListener('click',safe(startBenchFollow));
$('bench-practice-stop').addEventListener('click',()=>{
  if (practice.mode==='bench_follow') finishPractice('Bench follow stopped. The observed range was not saved.');
  else api('stop',{}).catch(()=>notify('Stop could not be confirmed. Cut servo power.',true));
});
$('bench-practice-confirm').addEventListener('change',()=>{
  if (!$('bench-practice-confirm').checked && practice.mode==='bench_follow') finishPractice('Bench confirmation removed; servo stop sent.');
});
benchRows.addEventListener('change',()=>{
  if (practice.mode==='bench_follow' && (practice.running || practice.starting)) finishPractice('Bench settings changed; servo stop sent.');
});
window.addEventListener('pagehide',()=>{
  const active=!!benchToken || benchStopping || practice.mode==='bench_follow';
  benchEpoch++; benchToken=null; clearTimeout(benchTimer);
  if (active) navigator.sendBeacon('/api/stop',new Blob(['{}'],{type:'application/json'}));
});
document.addEventListener('visibilitychange',()=>{
  if (document.hidden && practice.mode==='bench_follow') finishPractice('Bench follow stopped because the page was hidden.');
});
for (const id of ['stop','disconnect','shutdown-confirm']) $(id).addEventListener('click',()=>{
  if (practice.mode==='bench_follow') finishPractice('Bench follow stopped.');
});
api('servos/settings').then(result=>result.settings.forEach((row,i)=>{
  $(`bench-rest-${i}`).value=row.rest; $(`bench-travel-${i}`).value=row.travel;
})).catch(error=>notify(error.message,true));

setInterval(()=>{
  const sample=state.servoSample;
  names.forEach((_,i)=>{
    const value=practice.mode==='bench_follow' && sample?.armed && (sample.servo_mask & (1<<i)) ? sample.servo_command_deg?.[i] : null;
    $(`bench-command-${i}`).textContent=`Command: ${value==null?'—':value+'°'}`;
  });
},300);
