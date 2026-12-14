'use strict';
const $ = id => document.getElementById(id);
const names = ['Index', 'Middle', 'Ring', 'Pinky'];
const state = {profile:null, profiles:[], current:null, mode:null, connected:false, calibration:false, recording:false, updating:false, recordId:0, noticeTimer:null, stopped:false};
const targetCurl = [0,0,0,0], drawnCurl = [0,0,0,0];
const practice = {running:false, starting:false, profile:null, min:[], max:[], boot:null, lastMs:null, sampleCount:0, source:null, calibration:null, mode:'passive', benchMask:0, sawArmed:false, startedAt:0};
state.minZeroRevision=0;

async function api(path, data, method) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 40000);
  try {
    const response = await fetch('/api/' + path, {method:method || (data === undefined ? 'GET' : 'POST'),
      headers:data === undefined ? {} : {'Content-Type':'application/json'}, body:data === undefined ? undefined : JSON.stringify(data), signal:controller.signal});
    const result = await response.json().catch(() => ({error:'The local server could not complete this request.'}));
    if (!response.ok) { const error=new Error(result.error || 'Request failed.'); error.code=result.code; throw error; }
    return result;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('Connection timed out. Check the glove is powered on.');
    if (error instanceof TypeError) throw new Error('The local glove server is unavailable. Reopen the NeuroGrip website from your local launcher.');
    throw error;
  } finally { clearTimeout(timeout); }
}
function notify(message, error=false) {
  clearTimeout(state.noticeTimer);
  $('notice').textContent = message;
  $('notice').classList.toggle('error', error);
  $('notice').hidden = false;
  if(error) $('notice').scrollIntoView({block:'nearest',behavior:'smooth'});
  if (!error) state.noticeTimer = setTimeout(() => {$('notice').hidden=true;}, 8000);
}
function safe(action) { return async event => { try { await action(event); } catch(error) { notify(error.message, true); } }; }
function requireProfile() { if (!state.profile) throw new Error('Create or choose a user first.'); return state.profile; }
function requireLive() { if (!state.connected) throw new Error('Connect your glove first, or try Demo.'); }
function requireIdle() { if(state.recording || state.calibration || state.updating || practice.running || practice.starting) throw new Error('Finish the current recording, calibration or firmware update first.'); }
function syncLocks() { $('profile-select').disabled = state.calibration || state.recording || state.updating || practice.running || practice.starting; }
function navigate() {
  const page = ['dashboard','calibration','practice','sessions','profiles','firmware','assistance'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'dashboard';
  if (page !== 'practice' && (practice.running || practice.starting)) finishPractice('Practice ended because you left the page.');
  for(const item of document.querySelectorAll('.page')) item.hidden = item.id !== 'page-' + page;
  for(const item of document.querySelectorAll('[data-page]')) { item.classList.toggle('active', item.dataset.page === page); if(item.dataset.page===page) item.setAttribute('aria-current','page'); else item.removeAttribute('aria-current'); }
  $('page-title').textContent = {dashboard:'Small movements. New possibilities.', calibration:'A baseline that belongs to you.',practice:'Practice at your own pace.',sessions:'Make room for a little progress.',profiles:'Every hand has its own story.',firmware:'A fresh start for your glove.',assistance:'Zero your servos. Follow your movement.'}[page];
}
window.addEventListener('hashchange',navigate);
function buildCards() {
  names.forEach((name,i) => {
    const card = document.createElement('article'); card.className='finger-card';
    card.innerHTML=`<h3><span class="finger-dot"></span>${name}</h3><div class="angle-value" id="value-${i}">—</div><div class="angle-label" id="unit-${i}">awaiting calibration</div><progress id="curl-${i}" max="100" value="0" aria-label="${name} curl"></progress><div class="finger-meta"><span id="raw-${i}">Raw ADC —</span><span id="delta-${i}">Change —</span><span id="percent-${i}">Curl —</span></div><p class="sensor-warning" id="health-${i}"></p>`;
    $('finger-cards').append(card);
    const practiceCard=document.createElement('article'); practiceCard.className='finger-card';
    practiceCard.innerHTML=`<h3><span class="finger-dot"></span>${name}</h3><div class="angle-value" id="practice-current-${i}">—</div><div class="angle-label">calibrated curl</div><progress id="practice-curl-${i}" max="100" value="0" aria-label="${name} calibrated curl"></progress><div class="finger-meta"><span id="practice-range-${i}">Observed: —</span></div><p class="fine-print" id="practice-band-${i}">Reference band: not set</p>`;
    $('practice-cards').append(practiceCard);
    const bandLabel=document.createElement('label'); bandLabel.textContent=`${name} reference band (%)`;
    const bandMin=document.createElement('input'); bandMin.type='number'; bandMin.min='0'; bandMin.max='100'; bandMin.step='1'; bandMin.id=`practice-min-${i}`; bandMin.placeholder='Minimum (optional)'; bandMin.setAttribute('aria-label',`${name} reference minimum percent`);
    const bandMax=document.createElement('input'); bandMax.type='number'; bandMax.min='0'; bandMax.max='100'; bandMax.step='1'; bandMax.id=`practice-max-${i}`; bandMax.placeholder='Maximum (optional)'; bandMax.setAttribute('aria-label',`${name} reference maximum percent`);
    bandLabel.append(bandMin,bandMax); $('practice-band-fields').append(bandLabel);
    const diagnostic=document.createElement('div');diagnostic.id=`cal-reading-${i}`;diagnostic.textContent=name+': waiting for data';$('cal-readings').append(diagnostic);
    const individual=document.createElement('div');individual.className='individual-row';
    const label=document.createElement('strong');label.textContent=name;individual.append(label);
    for(const [text,pose] of [['Capture straight','open'],['Capture curl','bent'],['Save finger','save']]) {
      const button=document.createElement('button');button.type='button';button.className='button';button.textContent=text;button.setAttribute('aria-label',`${text} ${name}`);
      button.addEventListener('click',safe(()=>individualCapture(i,pose)));individual.append(button);
    }
    const status=document.createElement('span');status.id=`individual-status-${i}`;status.className='muted';individual.append(status);
    $('individual-fingers').append(individual);
    for(const [parent,prefix] of [['angle-fields','reference'],['limit-fields','limit']]) {
      const label=document.createElement('label'); label.textContent=name;
      const input=document.createElement('input'); input.id=`${prefix}-${i}`; input.type='number';input.min='0'; input.max='180'; input.step='0.1';input.placeholder=prefix==='limit'?'Approved degrees':'Optional degrees';
      label.append(input); $(parent).append(label);
    }
  });
}
async function loadProfiles(preferred) {
  state.profiles = await api('profiles');
  const chosen = preferred || state.profile;
  $('profile-select').replaceChildren(); $('profile-list').replaceChildren();
  if (!state.profiles.length) {
    const option=document.createElement('option');option.value='';option.textContent='Choose a user';$('profile-select').append(option);
    const p=document.createElement('p');p.textContent='Create a user to save a personal baseline.';$('profile-list').append(p);
    state.profile=null; state.current=null; renderUser(); return;
  }
  for(const user of state.profiles) {
    const option=document.createElement('option');option.value=user.id;option.textContent=user.name;$('profile-select').append(option);
    const row=document.createElement('button');row.className='profile-row';row.type='button';row.dataset.user=user.id;
    const name=document.createElement('span');name.textContent=user.name;const label=document.createElement('span');label.textContent='Select';row.append(name,label);
    row.addEventListener('click',safe(async()=>{requireIdle();await selectProfile(user.id);}));$('profile-list').append(row);
  }
  await selectProfile(state.profiles.some(p=>p.id===Number(chosen)) ? Number(chosen) : state.profiles[0].id);
}
async function selectProfile(id) {
  if (Number(id)!==state.profile) {
    names.forEach((_,i)=>{ $(`practice-current-${i}`).textContent='—'; $(`practice-range-${i}`).textContent='Observed: —'; $(`practice-curl-${i}`).value=0; $(`practice-min-${i}`).value=''; $(`practice-max-${i}`).value=''; $(`practice-band-${i}`).textContent='Reference band: not set'; });
    $('practice-status').textContent='Connect your glove and select a calibrated user to begin.';
  }
  state.profile=Number(id);state.current=await api('profiles/'+state.profile);
  $('profile-select').value=state.profile;
  document.querySelectorAll('[data-user]').forEach(row=>row.classList.toggle('selected',Number(row.dataset.user)===state.profile));
  for(let i=0;i<4;i++) $(`limit-${i}`).value=state.current.limits ? state.current.limits[i] : '';
  renderUser();await loadModel();await loadPracticeHistory();
}
function renderUser() {
  const user=state.current, calibrated=!!user?.curl?.some(Boolean), ready=user?.curl?.filter(Boolean).length || 0;
  $('user-name').textContent=user?.name || 'Make it yours';
  $('user-initial').textContent=user?.name?.slice(0,1).toUpperCase() || '?';
  $('user-detail').textContent=user ? (calibrated?`${ready} of 4 fingers calibrated. ${ready<4?'Review the flagged sensors in Calibration.':'Each reading uses your personal baseline.'}`:'Your profile is ready. Capture a baseline to personalize your glove.') : 'Choose a profile to keep your calibration and movement recordings together.';
  $('new-user-card').textContent=user?'Create another user':'Create a user';
  $('next-title').textContent=calibrated?'Ready for a little movement':'Start with a baseline';
  $('next-copy').textContent=calibrated?'Open a short session to record how your fingers move today.':'A straight-hand and comfortable-curl capture make these readings personal to you.';
  $('go-calibration').textContent=calibrated?'Open movement sessions':'Open calibration';
}
async function loadModel() {
  const model=await api('model');const count=model.sessions_per_profile?.[state.profile] || 0;
  $('session-count').textContent=count===1?'1 saved session':`${count} saved sessions`;
}
async function loadConnection() {
  const settings=await api('connection');state.mode=settings.mode;
  $('address').value=settings.address;$('ssid').value=settings.ssid;$('autojoin').checked=settings.autojoin;
  $('device-key').placeholder=settings.has_key?'Saved · leave blank to keep it':'Enter the firmware device key';
  $('wifi-password').placeholder=settings.has_password?'Saved · leave blank to keep it':'Enter the glove Wi-Fi password';
  const old=$('usb-port').value;$('usb-port').replaceChildren();
  const blank=document.createElement('option');blank.value='';blank.textContent='Select your ESP32';$('usb-port').append(blank);
  for(const port of settings.ports) {const option=document.createElement('option');option.value=port.device;option.textContent=port.label;$('usb-port').append(option);}
  if(settings.ports.some(p=>p.device===old)) $('usb-port').value=old;
  else { const likely=settings.ports.filter(p=>p.likely_esp32);if(likely.length===1) $('usb-port').value=likely[0].device; }
  return settings;
}
function connectionFields() { $('wifi-fields').hidden=$('mode').value!=='Wi-Fi';$('usb-fields').hidden=$('mode').value!=='USB'; }
async function openConnection(advanced=false) {requireIdle();await loadConnection();$('mode').value=state.mode || 'Wi-Fi';connectionFields();$('advanced-settings').open=advanced;$('connection-error').textContent='';$('connection-dialog').showModal();}
async function connect(mode,custom={}) {
  requireIdle();
  $('connect-open').disabled=true;$('demo-connect').disabled=true;$('connection-submit').disabled=true;
  $('connection-title').textContent='Connecting to your glove…';
  try {
    await api('connection/connect',{mode,...custom});state.mode=mode;
    $('connection-dialog').close();$('device-key').value='';$('wifi-password').value='';
    notify(mode==='Demo'?'Demo is running with synthetic readings. Try calibration or create a user.':'Connection started. Waiting for fresh readings from your glove.');
  } finally { $('connect-open').disabled=false;$('demo-connect').disabled=false;$('connection-submit').disabled=false; }
}
async function setDemoPose(pose) { if(state.mode==='Demo') await api('demo/pose',{pose}); }
function calibrationState(step) {
  document.querySelector('.steps').hidden=false;
  state.calibration=step==='straight'||step==='curl';syncLocks();
  for(const s of ['straight','curl','save']) $('step-'+s).classList.toggle('active',s===step);
  $('cal-start').hidden=state.calibration;$('cal-cancel').hidden=!state.calibration;
  $('cal-baseline').hidden=step!=='straight';$('cal-curl').hidden=step!=='curl';
  const text={straight:['Keep your hand straight','Use your comfortable starting pose. Hold still for two seconds, then capture your baseline.'],curl:['Curl at your own pace','Bend only to a comfortable position. Hold still, then capture and save.'],save:['Your baseline is saved','Open Overview to watch your hand move. Recalibrate whenever glove placement changes.'],idle:['Begin with your hand at rest','Keep your hand straight, or use your comfortable starting pose. We’ll make this your personal baseline.']}[step];
  $('cal-title').textContent=text[0];$('cal-description').textContent=text[1];
  if(state.calibration) {
    const button=$(step==='straight'?'cal-baseline':'cal-curl');button.disabled=true;
    $('cal-wait').textContent='Hold steady…';
    setTimeout(()=>{if(state.calibration && !button.hidden){button.disabled=false;$('cal-wait').textContent='Ready to capture when you are.';}},2000);
  } else $('cal-wait').textContent='';
}
async function startCalibration() { requireLive();requireIdle();const pid=requireProfile();$('cal-message').textContent='';await api(`profiles/${pid}/calibration/start`,{});await setDemoPose('straight');calibrationState('straight'); }
async function captureBaseline() {
  $('cal-baseline').disabled=true;
  try { await api('calibration/baseline',{});await setDemoPose('curl');calibrationState('curl'); }
  catch(error){$('cal-baseline').disabled=false;$('cal-message').textContent=error.message;throw error;}
}
async function captureCurl() {
  const values=names.map((_,i)=>$(`reference-${i}`).value.trim());
  const angles=values.map(value=>value===''?null:Number(value));
  if(angles.some(value=>value!==null && (!Number.isFinite(value)||value<=0||value>180))) throw new Error('Enter measured angles between 0 and 180°, or leave blank.');
  $('cal-curl').disabled=true;
  try {
    await api('calibration/curl',angles.every(v=>v===null)?{}:{angles_deg:angles});const result=await api('calibration/finish',{});
    await setDemoPose('move');calibrationState('save');await selectProfile(state.profile);
    const ready=result.quality.filter(q=>q.usable).length;
    $('cal-title').textContent=`${ready} of 4 fingers calibrated`;
    $('cal-message').textContent=result.quality.map(q=>`${q.finger[0].toUpperCase()+q.finger.slice(1)}: ${q.span_adc} ADC change · ${q.reason}`).join('\n');
    notify(`Saved calibration for ${ready} of 4 fingers. Working sensors update independently.`);
  } catch(error){$('cal-curl').disabled=false;$('cal-message').textContent=error.message;throw error;}
}
async function cancelCalibration() {await api('calibration/cancel',{});await setDemoPose('move');calibrationState('idle');notify('Calibration cancelled. Your saved baseline is unchanged.');}
async function individualCapture(finger,pose) {
  requireLive();const pid=requireProfile();
  if(state.recording || state.updating || state.fingerBusy)throw new Error('Wait for the current operation to finish.');
  state.fingerBusy=true;
  document.querySelectorAll('.individual-row button').forEach(b=>b.disabled=true);
  try {
    if(!state.calibration) {
      await api(`profiles/${pid}/calibration/start`,{});calibrationState('straight');
    }
    document.querySelector('.steps').hidden=true;
    $('cal-title').textContent='One finger, its own range';
    $('cal-description').textContent='Capture straight and curl for the finger you choose, then save it. Repeat for other fingers, or finish when ready.';
    $('cal-baseline').hidden=true;$('cal-curl').hidden=true;$('cal-wait').textContent='';
    if(pose==='save') {
      const result=await api('calibration/save-finger',{finger});
      await selectProfile(pid);
      const item=result.quality[finger];
      $(`individual-status-${finger}`).textContent=`Saved: ${item.open_raw} to ${item.curl_raw} · ${item.span_adc} ADC range`;
      $('cal-message').textContent=`${names[finger]} calibrated using its own range. ${item.reason}`;
      notify(`${names[finger]} saved. Other fingers are unchanged.`);
    } else {
      await setDemoPose(pose==='open'?'straight':'curl');
      $(`individual-status-${finger}`).textContent=`Hold ${names[finger].toLowerCase()} ${pose==='open'?'straight':'curled'} and steady…`;
      await new Promise(resolve=>setTimeout(resolve,1500));
      const entered=$(`reference-${finger}`).value.trim();
      const result=await api('calibration/capture',{finger,pose,angle_deg:pose==='bent' && entered?Number(entered):null});
      $(`individual-status-${finger}`).textContent=`${pose==='open'?'Straight':'Curl'} captured: ${result.capture[0]} ADC`;
    }
  } catch(error) {$(`individual-status-${finger}`).textContent=error.message;throw error;}
  finally {state.fingerBusy=false;document.querySelectorAll('.individual-row button').forEach(b=>b.disabled=false);}
}
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function record(kind) {
  requireIdle();requireLive();const pid=requireProfile();const id=++state.recordId;
  state.recording=true;syncLocks();$('record-progress').hidden=false;$('record-cancel').hidden=false;$('session-result').textContent='';
  document.querySelectorAll('[data-record]').forEach(b=>b.disabled=true);
  try {
    await api('stop',{});
    for(let i=0;i<40;i++) {
      if(id!==state.recordId) return;
      $('record-progress').value=i/4;$('record-title').textContent=`Move comfortably · ${Math.ceil(10-i/4)} seconds left`;
      $('record-description').textContent='Slowly flex and release your fingers within your comfortable range.';
      await wait(250);
    }
    if(id!==state.recordId) return;
    const path={record:`profiles/${pid}/sessions`,identify:'identify',suggest:`profiles/${pid}/suggestions`}[kind];
    const result=await api(path,{seconds:10});
    if(id!==state.recordId) return;
    $('record-progress').value=10;$('record-title').textContent='Recording complete';
    $('record-description').textContent='Your observations are ready below.';
    if(kind==='record') { $('session-result').textContent=`Session ${result.session_id} saved for ${state.current.name}.`+(result.note ? `\n\n${result.note}` : '')+(result.warning ? `\n\nWarning: ${result.warning}` : '');await loadModel(); }
    else if(kind==='identify') {
      const name=state.profiles.find(p=>p.id===result.match)?.name;
      $('session-result').textContent=`Candidate: ${name || 'Unknown or ambiguous'}\n${result.reason}${result.note ? `\n\n${result.note}` : ''}\n\nConfirm the user manually. This does not change your selected profile or assistance settings.`;
    } else if(!result.fingers) $('session-result').textContent=result.message;
    else $('session-result').textContent='Practice candidates for clinician review. No assistance is started.\n\n'+result.fingers.map(f=>`${f.finger[0].toUpperCase()+f.finger.slice(1)}: ${f.observed_min_deg.toFixed(1)}–${f.observed_max_deg.toFixed(1)}° observed · Target ${f.candidate_target_deg===null?'withheld':f.candidate_target_deg+'°'}\n${f.quality}`).join('\n\n');
  } finally {
    if(id===state.recordId) { state.recording=false;syncLocks();$('record-cancel').hidden=true;document.querySelectorAll('[data-record]').forEach(b=>b.disabled=false); }
  }
}
function cancelRecord() {++state.recordId;state.recording=false;syncLocks();$('record-cancel').hidden=true;$('record-progress').hidden=true;$('record-title').textContent='Recording cancelled';$('record-description').textContent='Collection stopped. Any recording already saved is kept.';document.querySelectorAll('[data-record]').forEach(b=>b.disabled=false);}
async function loadPracticeHistory() {
  const node=$('practice-history');
  if (!state.profile) { node.textContent='Select a user to see practice history.'; return; }
  const result=await api(`profiles/${state.profile}/range-practices`);
  if (!result.practices.length) { node.textContent='No saved practices yet.'; return; }
  node.replaceChildren();
  for (const row of result.practices) {
    const line=document.createElement('p');
    const ranges=names.map((name,i)=>Number.isFinite(row.minimums[i]) ? `${name} ${Math.round(row.minimums[i])}–${Math.round(row.maximums[i])}%` : `${name} not calibrated`).join(' · ');
    line.textContent=`${new Date(row.created*1000).toLocaleString()} · ${row.source==='Demo'?'Demo (synthetic)':row.source} · ${row.exercise_mode==='bench_follow'?'Dummy bench follow':'Passive'} · ${ranges}${row.same_calibration?'':' · Calibration changed; do not compare directly'}`;
    node.append(line);
  }
}
async function savePractice() {
  if (!practice.running) return;
  const record={minimums:practice.min.slice(),maximums:practice.max.slice(),source:practice.source,sample_count:practice.sampleCount,calibration:practice.calibration,exercise_mode:practice.mode};
  const pid=practice.profile;
  const stopPromise=finishPractice('Saving practice…');
  try {
    if (await stopPromise === false) throw new Error('Servo stop could not be confirmed. Cut power; practice was not saved.');
    await api(`profiles/${pid}/range-practices`,record);
    $('practice-status').textContent='Practice saved to this user on this computer.';
    await loadPracticeHistory();
  } catch(error) {
    $('practice-status').textContent='Practice was not saved. '+error.message;
    throw error;
  }
}
function finishPractice(message='Practice finished. The displayed range is from this practice only.') {
  const wasBench=practice.mode==='bench_follow';
  const stopPromise=wasBench ? stopBenchFollow() : Promise.resolve(true);
  if (wasBench) $('practice-mode-label').textContent='Stop requested · confirm release';
  practice.running=false; practice.starting=false; practice.profile=null; practice.mode='passive';
  $('practice-start').disabled=false; $('practice-finish').disabled=true;
  $('practice-status').textContent=message; syncLocks();
  return stopPromise;
}
function practiceSampleIssue(live) {
  if (!live?.connected || !live.sample) return 'Practice stopped: sensor readings are unavailable.';
  const sample=live.sample;
  if (sample.armed && practice.mode!=='bench_follow') return 'Practice stopped: servo assistance is active.';
  if (practice.mode==='bench_follow' && sample.fault==='physical_stop') return 'Bench follow stopped: the physical stop loop is open.';
  if (!['', 'physical_stop', 'sensor_rail'].includes(sample.fault || '')) return 'Practice stopped: the glove reported a fault.';
  const low=sample.sensor_low_mask, high=sample.sensor_high_mask;
  if ((Number.isInteger(low) && (low & ~10)) || (Number.isInteger(high) && high)) return 'Practice stopped: a sensor is near an ADC limit. Check its wiring.';
  if (sample.fault==='sensor_rail' && (!Number.isInteger(low) || !Number.isInteger(high) || !(low || high))) return 'Practice stopped: the sensor fault cannot be identified. Check the glove firmware and wiring.';
  if (sample.raw?.some((value,i)=>value>4075 || (![1,3].includes(i) && value<20))) return 'Practice stopped: a sensor is near an ADC limit. Check its wiring.';
  return '';
}
function updatePractice(live) {
  if (!practice.running) return;
  const issue=practiceSampleIssue(live);
  if (issue) {finishPractice(issue); return;}
  const sample=live.sample;
  if (practice.mode==='bench_follow') {
    if (!sample.armed) {
      if (practice.sawArmed || performance.now()-practice.startedAt>2000) finishPractice('Bench follow stopped or did not arm. Check the rig and connection.');
      return;
    }
    if (sample.servo_mode!==1 || (sample.servo_mask & practice.benchMask)!==practice.benchMask) {finishPractice('Bench follow stopped: servo status changed.');return;}
    if (!practice.sawArmed) $('bench-practice-status').textContent='Bench follow active. Use Stop servos or the independent power cutoff to stop.';
    practice.sawArmed=true;
  }
  if (practice.profile!==state.profile || sample.boot!==practice.boot) {finishPractice('Practice stopped because the user or glove changed.');return;}
  if (!Number.isFinite(sample.device_ms)) {finishPractice('Practice stopped: sensor timing is unavailable.');return;}
  if (practice.lastMs!==null && sample.device_ms===practice.lastMs) return;
  if (practice.lastMs!==null && (sample.device_ms<practice.lastMs || sample.device_ms-practice.lastMs>500)) {finishPractice('Practice stopped: sensor readings were interrupted. Start again when the connection is stable.');return;}
  practice.lastMs=sample.device_ms; practice.sampleCount++;
  names.forEach((name,i)=>{
    const value=live.curl_percent?.[i];
    if (!Number.isFinite(value)) { $(`practice-current-${i}`).textContent='—'; $(`practice-range-${i}`).textContent='Not calibrated'; return; }
    const percent=Math.max(0,Math.min(100,value));
    practice.min[i]=practice.min[i]===null?percent:Math.min(practice.min[i],percent);
    practice.max[i]=practice.max[i]===null?percent:Math.max(practice.max[i],percent);
    $(`practice-current-${i}`).textContent=`${Math.round(percent)}%`;
    $(`practice-curl-${i}`).value=percent;
    $(`practice-range-${i}`).textContent=`Observed: ${Math.round(practice.min[i])}–${Math.round(practice.max[i])}%`;
  });
}
async function startPractice() {
  requireIdle(); requireLive(); const profile=requireProfile();
  if (benchStopping) throw new Error('Wait for the servo stop to finish.');
  if (!state.current?.curl?.some(Boolean)) throw new Error('Calibrate at least one finger before starting practice.');
  practice.starting=true; $('practice-start').disabled=true; syncLocks();
  try {
    await api('stop',{});
    const live=await api(`live?profile_id=${profile}`);
    if (!practice.starting || location.hash!=='#practice' || profile!==state.profile) return;
    const issue=practiceSampleIssue(live); if (issue) throw new Error(issue);
    if (!live.curl_percent?.some(Number.isFinite)) throw new Error('No calibrated finger readings are available.');
    practice.min=names.map(()=>null); practice.max=names.map(()=>null);
    practice.mode='passive'; $('practice-mode-label').textContent='Passive · no servo movement'; practice.profile=profile; practice.boot=live.sample.boot; practice.lastMs=null; practice.sampleCount=0;
    practice.source=state.mode; practice.calibration=JSON.parse(JSON.stringify(state.current.curl));
    practice.running=true; practice.starting=false;
    $('practice-finish').disabled=false;
    $('practice-status').textContent='Practice in progress. Move comfortably; the cards show the range observed so far.';
    updatePractice(live); syncLocks();
  } catch(error) {finishPractice('Practice did not start. '+error.message); throw error;}
}

async function poll() {
  if(state.stopped) return;
  try {
    const live=await api('live'+(state.profile?`?profile_id=${state.profile}`:''));
    if(state.stopped) return;
    if((live.zero_revision || 0)<state.minZeroRevision) {setTimeout(poll,125);return;}
    state.connected=live.connected;
    state.servoSample=live.sample;
    updatePractice(live);
    $('status-dot').classList.toggle('connected',live.connected);
    $('connection-title').textContent=live.connected?(state.mode==='Demo'?'Demo glove connected':'Your glove is connected'):(state.mode?'Waiting for your glove':'Your glove is waiting');
    $('connection-subtitle').textContent=live.connected?(live.sample.fault?'Input status: '+live.sample.fault.replaceAll('_',' '):'Fresh sensor readings · Assistance '+(live.sample.armed?'active':'stopped')):(state.mode==='USB' && live.error && /could not open port|FileNotFoundError/i.test(live.error)?'USB port unavailable. Reconnect the glove, then choose its current port in Connection settings.':state.mode && live.error && !['Not connected','Disconnected'].includes(live.error)?live.error:state.mode?'No fresh sensor readings. Check glove power and connection.':'Power it on, then choose how to connect.');
    $('mode-pill').hidden=!state.mode;$('mode-pill').textContent=state.mode;
    $('disconnect').hidden=!state.mode;$('connect-open').textContent=state.mode?'Change connection':'Connect glove';
    $('demo-connect').hidden=!!state.mode;
    const calibratedFingers=live.connected ? (live.relative_curl_percent || []).filter(Number.isFinite).length : 0;
    const preview=live.connected && state.mode==='Demo' && !calibratedFingers;
    $('hand-tag').textContent=!live.connected?'No sensor signal':preview?'Demo preview':calibratedFingers?`${calibratedFingers}/4 fingers tracking`:'Calibration needed';
    $('hand-caption').textContent=!live.connected?'Tracking paused - no live sensor readings':preview?'Synthetic demo preview - not your hardware':calibratedFingers?'Following your calibrated finger curl':'Sensors online - calibrate to animate your hand';
    $('tracking-status').textContent=!live.connected?(state.mode==='USB'?'No USB sensor data. Reconnect the glove and select its current USB port in Connection settings.':'Connect the glove to start finger tracking.'):preview?'This is synthetic movement. Connect your USB glove to track your real hand.':!calibratedFingers?'Your sensors are connected. Capture a straight-hand pose and a comfortable curl in Calibration to enable finger tracking.':calibratedFingers<4?`${calibratedFingers} of 4 fingers have a saved range. Calibrate the remaining fingers to enable their animation.`:'Finger tracking is using your saved calibration. The number cards show changes from your starting pose.';
    $('tracking-calibrate').hidden=!live.connected || preview || calibratedFingers===4;
    for(let i=0;i<4;i++) {
      const degrees=live.connected?live.relative_angles_deg?.[i]:null;
      const percent=live.connected?live.relative_curl_percent?.[i]:null;
      const delta=live.connected?live.zeroed_raw?.[i]:null;
      const display=value=>(Math.abs(value)<.5?0:value).toFixed(0);
      $(`value-${i}`).textContent=degrees!==null && degrees!==undefined?display(degrees)+'°':percent!==null && percent!==undefined?display(percent)+'%':delta!==null && delta!==undefined?display(delta):'—';
      $(`unit-${i}`).textContent=degrees!==null && degrees!==undefined?'bend change from startup':percent!==null && percent!==undefined?'curl change from startup':delta!==null && delta!==undefined?'sensor change · ADC':(live.connected?'calibration needed':'no sensor signal');
      $(`raw-${i}`).textContent='Raw ADC '+(live.connected?live.sample.raw[i]:'—');
      $(`delta-${i}`).textContent='Change '+(delta!==null && delta!==undefined?display(delta)+' ADC':'—');
      const sensorRaw = live.sensor_health?.[i]?.raw;
      $(`health-${i}`).textContent=live.sensor_health?.[i]?.near_rail
        ? ([1,3].includes(i) && sensorRaw<20 ? 'Low relaxed baseline accepted · verify wiring' : 'Near ADC limit · check sensor wiring') : '';
      const reading=live.calibration_readings?.[i];
      $(`cal-reading-${i}`).textContent=reading?`${names[i]} · raw ${reading.raw} · straight ${reading.open_raw ?? 'not captured'} · change ${reading.change_adc ?? '—'}`:`${names[i]} · waiting for data`;
      $(`percent-${i}`).textContent='Curl '+(percent!==null && percent!==undefined?display(percent)+'%':'—');
      $(`curl-${i}`).value=Math.max(0,Math.min(100,percent || 0));
      targetCurl[i]=Math.max(0,Math.min(100,percent ?? (preview && delta!==null && delta!==undefined?delta/8:0)));
    }
  } catch(error) {if(practice.running)finishPractice('Practice stopped: the local server is unavailable.');if(state.stopped)return;state.connected=false;$('connection-title').textContent='Local server unavailable';$('connection-subtitle').textContent='Reopen the NeuroGrip website from your local launcher.';$('status-dot').classList.remove('connected');targetCurl.fill(0);}
  setTimeout(poll,125);
}

let lastHandFrame = null;
function drawHand(timestamp = performance.now()) {
  const frameMs = lastHandFrame === null ? 16.67 : Math.min(Math.max(timestamp - lastHandFrame, 0), 100);
  lastHandFrame = timestamp;
  const blend = 1 - Math.exp(-frameMs / 130);
  const canvas=$('hand'), ctx=canvas.getContext('2d');
  const width=canvas.clientWidth || 680,height=canvas.clientHeight || 400,dpr=window.devicePixelRatio || 1;
  if(canvas.width!==Math.round(width*dpr)||canvas.height!==Math.round(height*dpr)){canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);}
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,width,height);
  const scale=Math.min(width/475,height/435),cx=width*.51,cy=height*.48;
  ctx.save();ctx.translate(cx,cy);ctx.scale(scale,scale);
  // Reference rings and shadow ground the illustration without implying measured joints.
  ctx.save();ctx.scale(1,.32);ctx.strokeStyle='#7ee4d51c';ctx.lineWidth=1;
  for(const radius of [120,160,200]){ctx.beginPath();ctx.arc(0,265,radius,0,Math.PI*2);ctx.stroke();}ctx.restore();
  const shadow=ctx.createRadialGradient(0,132,4,0,132,140);shadow.addColorStop(0,'#020a1490');shadow.addColorStop(1,'#020a1400');ctx.fillStyle=shadow;ctx.fillRect(-150,80,300,100);
  const skin=ctx.createLinearGradient(-110,-40,95,130);skin.addColorStop(0,'#e4eef0');skin.addColorStop(.28,'#aebfc9');skin.addColorStop(.6,'#718a9d');skin.addColorStop(1,'#354d65');
  ctx.fillStyle=skin;ctx.strokeStyle='#c2e2e75c';ctx.lineWidth=1.2;
  ctx.beginPath();ctx.moveTo(-90,-4);ctx.bezierCurveTo(-118,35,-104,87,-63,108);ctx.lineTo(-58,151);ctx.quadraticCurveTo(-3,164,51,147);ctx.lineTo(55,106);ctx.bezierCurveTo(101,87,102,45,88,-2);ctx.quadraticCurveTo(0,-26,-90,-4);ctx.fill();ctx.stroke();
  ctx.lineCap='round';ctx.lineJoin='round';ctx.strokeStyle='#435d74';ctx.lineWidth=34;ctx.beginPath();ctx.moveTo(-79,61);ctx.quadraticCurveTo(-131,40,-145,-7);ctx.stroke();ctx.strokeStyle=skin;ctx.lineWidth=29;ctx.stroke();
  const xs=[-68,-20,28,72],lengths=[119,140,128,99],colors=['#69e6c5','#a7a0ff','#66c9f1','#f4c78c'];
  for(let i=0;i<4;i++) {
    drawnCurl[i]+=(targetCurl[i]-drawnCurl[i])*blend;
    const t=drawnCurl[i]/100,baseX=xs[i];let x=baseX,y=-2;
    const points=[[x,y]],parts=[.43,.33,.24];
    for(let j=0;j<3;j++){const bend=t*(.4+j*.55);x+=Math.sin(bend)*lengths[i]*parts[j]*.38;y-=Math.cos(bend)*lengths[i]*parts[j];points.push([x,y]);}
    ctx.strokeStyle='#3a5268';ctx.lineWidth=i===3?29:35;ctx.beginPath();ctx.moveTo(...points[0]);for(const point of points.slice(1))ctx.lineTo(...point);ctx.stroke();
    const fill=ctx.createLinearGradient(baseX-17,0,baseX+18,0);fill.addColorStop(0,'#70899b');fill.addColorStop(.28,'#d4e0e4');fill.addColorStop(.55,'#a8bec9');fill.addColorStop(1,'#4a657c');ctx.strokeStyle=fill;ctx.lineWidth=i===3?26:32;ctx.stroke();
    ctx.strokeStyle='#31495c70';ctx.lineWidth=1;
    for(const [px,py] of points.slice(1,3)){ctx.beginPath();ctx.moveTo(px-9,py+2);ctx.quadraticCurveTo(px,py+6,px+9,py+2);ctx.stroke();}
    const tip=points[3];ctx.fillStyle='#d4e2e5aa';ctx.beginPath();ctx.ellipse(tip[0],tip[1]+5,6,i===3?8:10,0,0,Math.PI*2);ctx.fill();
    ctx.save();ctx.strokeStyle=colors[i];ctx.shadowColor=colors[i];ctx.shadowBlur=state.connected?9:3;ctx.globalAlpha=state.connected ? .85 : .4;ctx.lineWidth=2;
    ctx.beginPath();ctx.moveTo(baseX*.5,112);ctx.bezierCurveTo(baseX*.6,70,baseX,38,...points[0]);for(const point of points.slice(1))ctx.lineTo(...point);ctx.stroke();
    for(const [px,py] of [points[1],points[3]]){ctx.fillStyle=colors[i];ctx.beginPath();ctx.arc(px,py,3,0,Math.PI*2);ctx.fill();}ctx.restore();
    ctx.fillStyle='#bbd1df';ctx.font='10px Segoe UI';ctx.textAlign='center';ctx.fillText(names[i].toUpperCase(),baseX,-lengths[i]-23);
  }
  ctx.fillStyle='#162b40';ctx.beginPath();ctx.roundRect(-57,115,109,24,7);ctx.fill();ctx.strokeStyle='#73dfc580';ctx.lineWidth=1;ctx.stroke();
  ctx.fillStyle='#b6e8df';ctx.font='bold 9px Segoe UI';ctx.textAlign='center';ctx.fillText('N E U R O G R I P',-3,131);
  ctx.restore();requestAnimationFrame(drawHand);
}

for(const button of document.querySelectorAll('[data-close]')) button.addEventListener('click',()=>$(button.dataset.close).close());
$('connect-open').addEventListener('click',safe(()=>openConnection()));
$('settings-open').addEventListener('click',safe(()=>openConnection(true)));
$('mode').addEventListener('change',connectionFields);
$('refresh-ports').addEventListener('click',safe(loadConnection));
$('demo-connect').addEventListener('click',safe(()=>connect('Demo')));
$('connection-form').addEventListener('submit',async event=>{
  event.preventDefault();$('connection-error').textContent='';
  try {await connect($('mode').value,{address:$('address').value.trim(),ssid:$('ssid').value.trim(),key:$('device-key').value,password:$('wifi-password').value,autojoin:$('autojoin').checked,port:$('usb-port').value});}
  catch(error){$('connection-error').textContent=error.message;}
});
$('disconnect').addEventListener('click',safe(async()=>{requireIdle();await api('connection/disconnect',{});state.mode=null;notify('Glove disconnected.');}));
$('stop').addEventListener('click',safe(async()=>{if(state.recording)cancelRecord();await api('stop',{});notify('Stop command sent. Use the physical release if tension remains.');}));
$('zero-sensors').addEventListener('click',safe(async()=>{
  try {
    if(state.updating)throw new Error('Wait for the firmware update to finish.');requireLive();
    const result=await api('zero',{});state.minZeroRevision=result.zero_revision;
    targetCurl.fill(0);drawnCurl.fill(0);
    for(let i=0;i<4;i++) {
      const hasDegrees=!!state.current?.calibration?.[i],hasCurl=!!state.current?.curl?.[i];
      $(`value-${i}`).textContent=hasDegrees?'0°':hasCurl?'0%':'0';$(`delta-${i}`).textContent='Change 0 ADC';$(`curl-${i}`).value=0;
    }
    $('zero-message').textContent='Zero set for all four displays. Raw ADC values stay unchanged; changes now start from this pose. Small sensor jitter may remain.';
    notify('All four sensors zeroed at your current pose. Calibration captures are unchanged.');
  } catch(error) {$('zero-message').textContent=error.message;throw error;}
}));
for(const id of ['new-profile-open','new-user-card','profile-create']) $(id).addEventListener('click',safe(async()=>{requireIdle();$('user-dialog').showModal();}));
$('user-form').addEventListener('submit',safe(async event=>{event.preventDefault();requireIdle();const result=await api('profiles',{name:$('new-name').value.trim()});await loadProfiles(result.id);$('user-dialog').close();$('new-name').value='';notify('User created. You can now capture a baseline.');}));
$('profile-select').addEventListener('change',safe(async()=>{requireIdle();await selectProfile($('profile-select').value);}));
$('practice-band-form').addEventListener('submit',safe(event=>{
  event.preventDefault();
  const bands=names.map((name,i)=>{
    const a=$(`practice-min-${i}`).value.trim(), b=$(`practice-max-${i}`).value.trim();
    if (!a && !b) return null;
    const low=Number(a), high=Number(b);
    if (!a || !b || !Number.isFinite(low) || !Number.isFinite(high) || low<0 || high>100 || low>high) throw new Error(`Enter a valid 0–100% minimum and maximum for ${name}.`);
    return [low,high];
  });
  bands.forEach((band,i)=>{ $(`practice-band-${i}`).textContent=band ? `Reference band: ${band[0]}–${band[1]}%` : 'Reference band: not set'; });
  notify('Reference bands updated for display only.');
}));
$('practice-start').addEventListener('click',safe(startPractice));
$('practice-finish').addEventListener('click',safe(savePractice));
$('go-calibration').addEventListener('click',()=>location.hash=state.current?.curl?.some(Boolean)?'sessions':'calibration');
$('cal-start').addEventListener('click',safe(startCalibration));$('cal-baseline').addEventListener('click',safe(captureBaseline));$('cal-curl').addEventListener('click',safe(captureCurl));$('cal-cancel').addEventListener('click',safe(cancelCalibration));
$('individual-done').addEventListener('click',safe(async()=>{if(state.fingerBusy)throw new Error('Wait for the capture to finish.');await api('calibration/cancel',{});await setDemoPose('move');calibrationState('save');await selectProfile(requireProfile());notify('Individual calibration finished. Saved finger ranges are kept.');}));
document.querySelectorAll('[data-record]').forEach(button=>button.addEventListener('click',safe(()=>record(button.dataset.record))));
$('record-cancel').addEventListener('click',cancelRecord);
$('limits-form').addEventListener('submit',safe(async event=>{event.preventDefault();const pid=requireProfile();const values=names.map((_,i)=>$(`limit-${i}`).value.trim());if(values.some(v=>v===''))throw new Error('Enter all four approved limits.');await api('profiles/'+pid,{limits:values.map(Number)},'PATCH');await selectProfile(pid);notify('Approved practice limits saved.');}));
$('export').addEventListener('click',safe(async()=>{const pid=requireProfile(),data=await api(`profiles/${pid}/export`),blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`glove-user-${pid}-recordings.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}));
async function checkFirmware() {
  requireIdle();
  const info=await api('firmware/status');
  $('firmware-status').textContent=`Version ${info.version || 'unknown'} · OTA available · Maximum application size ${(info.max_size/1024).toFixed(0)} KB`;
}
$('firmware-check').addEventListener('click',safe(checkFirmware));
$('firmware-form').addEventListener('submit',safe(async event=>{
  event.preventDefault();requireIdle();requireLive();
  if(state.mode!=='Wi-Fi') throw new Error('Connect over Wi-Fi to update firmware. USB and Demo do not support OTA.');
  const file=$('firmware-file').files[0];
  if(!file || !file.name.toLowerCase().endsWith('.bin') || file.size<256 || file.size>2*1024*1024) throw new Error('Choose an ESP32 application .bin smaller than 2 MB.');
  if(!$('firmware-ready').checked) throw new Error('Confirm the glove is off the hand and has stable power.');
  state.updating=true;syncLocks();$('firmware-upload').disabled=true;$('firmware-check').disabled=true;
  $('firmware-progress').hidden=false;$('firmware-progress').removeAttribute('value');
  $('firmware-result').textContent='Checking and uploading firmware. Keep Wi-Fi and power connected…';
  try {
    const body=new FormData();body.append('firmware',file);
    const response=await fetch('/api/firmware/update',{method:'POST',body,signal:AbortSignal.timeout(120000)});
    const result=await response.json().catch(()=>({error:'The update result was not confirmed. Check firmware status before retrying.'}));
    if(!response.ok) throw new Error(result.error || 'Firmware update failed.');
    $('firmware-result').textContent=result.message;
    $('firmware-progress').value=100;
    notify('Firmware accepted. Wait for the glove to reconnect, then check its firmware version.');
    let verified=false;
    for(let attempt=0;attempt<40;attempt++) {
      await wait(500);
      try {
        const live=await api('live');
        if(live.connected && live.sample.boot!==result.previous_boot) {
          const info=await api('firmware/status');
          if(info.sketch_md5 && info.sketch_md5!==result.md5) throw new Error('The glove rebooted, but its firmware checksum differs. Check the selected image before trying again.');
          $('firmware-status').textContent=`Version ${info.version || 'unknown'} · OTA available`;
          $('firmware-result').textContent=info.sketch_md5?'Update verified. The glove rebooted and its firmware checksum matches the uploaded image.':'The glove rebooted and OTA is responding. This firmware does not report a checksum for verification.';
          verified=true;break;
        }
      } catch(error) {if(error.message.includes('checksum differs'))throw error;}
    }
    if(!verified)$('firmware-result').textContent='Firmware was accepted, but reconnection was not confirmed yet. Check power, Wi-Fi and firmware status before retrying.';
  } catch(error) { $('firmware-result').textContent=error.message;throw error; }
  finally {state.updating=false;syncLocks();$('firmware-upload').disabled=false;$('firmware-check').disabled=false;$('firmware-progress').hidden=true;}
}));
$('shutdown-open').addEventListener('click',()=>$('shutdown-dialog').showModal());
$('shutdown-footer').addEventListener('click',()=>$('shutdown-dialog').showModal());
$('shutdown-confirm').addEventListener('click',safe(async()=>{if(state.updating)throw new Error('Wait for the firmware update to finish before closing the application.');if(state.recording)cancelRecord();await api('server/shutdown',{});state.stopped=true;state.connected=false;targetCurl.fill(0);$('status-dot').classList.remove('connected');$('shutdown-dialog').close();notify('Glove application closed. You can close this tab.');$('connection-title').textContent='Application closed';$('connection-subtitle').textContent='Reopen NeuroGrip from your local launcher to start again.';}));
async function init() {
  buildCards();navigate();drawHand();
  try {
    await loadProfiles();await loadConnection();
    const calibration=await api('calibration/status');
    if(calibration.mode==='calibration') {await selectProfile(calibration.profile_id);calibrationState(calibration.step==='finish'?'curl':calibration.step==='straight'?'straight':'curl');}
    else calibrationState('idle');
  } catch(error) {notify(error.message,true);}
  poll();
}
init();
