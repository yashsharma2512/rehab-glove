'use strict';
let servoToken=null, servoTimer=null, servoStarting=false, servoEpoch=0;
names.forEach((name,i)=>{
  const row=document.createElement('div');row.className='servo-row';
  row.innerHTML=`<label><input type="checkbox" id="servo-select-${i}"> ${name}</label><label>Zero (°)<input id="servo-rest-${i}" type="number" min="0" max="180" step="1" value="0"></label><label>Travel (°)<input id="servo-travel-${i}" type="number" min="-180" max="180" step="1" value="10"></label><button class="button" id="servo-zero-${i}">Move ${name} to zero</button><span id="servo-angle-${i}">Command: —</span>`;
  $('servo-rows').append(row);
  $('servo-zero-'+i).addEventListener('click',safe(()=>startServos('zero',[i])));
});
function readServos() {
  return names.map((_,i)=>{
    const rest=Number($('servo-rest-'+i).value), travel=Number($('servo-travel-'+i).value);
    if(!Number.isInteger(rest)||!Number.isInteger(travel)||rest<0||rest>180||Math.abs(travel)<1||Math.abs(travel)>180||rest+travel<0||rest+travel>180)throw new Error('Use zero 0–180°, travel ±1–180°, with end angle inside 0–180°.');
    return {rest,travel};
  });
}
async function stopServos() {
  servoEpoch++;
  servoToken=null;clearTimeout(servoTimer);
  await api('stop',{});
}
async function renewServos(token) {
  if(token!==servoToken)return;
  if(document.hidden || location.hash!=='#assistance') {await stopServos();return;}
  try {
    await api('servos/heartbeat',{token});
    if(token===servoToken)servoTimer=setTimeout(()=>renewServos(token),180);
  } catch(error) {if(token!==servoToken)return;servoToken=null;clearTimeout(servoTimer);if(error.code!=='servo_session_replaced')api('stop',{}).catch(()=>{});notify(error.message,true);}
}
async function startServos(mode, selected) {
  requireLive();requireIdle();
  if(servoStarting)throw new Error('Wait for the current servo command.');
  const settings=readServos();
  if(!$('servo-bench').checked)throw new Error('Remove the glove from the hand and confirm the bench setup.');
  const profile_id=mode==='follow'?requireProfile():null;
  servoStarting=true;
  try {
    await stopServos();
    const epoch=servoEpoch;
    const result=await api('servos/start',{mode,selected,settings,profile_id,bench_confirmed:true});
    // A tab hidden or left while a command was in flight must not renew it.
    if(epoch!==servoEpoch || document.hidden || location.hash!=='#assistance' || (mode==='follow' && profile_id!==state.profile)){await stopServos();return;}
    servoToken=result.token;renewServos(result.token);notify(result.status);
  } finally {servoStarting=false;}
}
$('servo-follow').addEventListener('click',safe(()=>startServos('follow',names.map((_,i)=>i).filter(i=>$('servo-select-'+i).checked))));
$('servo-save').addEventListener('click',safe(async()=>{const settings=readServos();if(servoToken || servoStarting || state.connected)await stopServos();await api('servos/settings',{settings});notify('Servo zero and travel settings saved on this computer.');}));
$('servo-stop').addEventListener('click',safe(stopServos));
for(const id of ['stop','disconnect','shutdown-confirm','profile-select'])$(id).addEventListener(id==='profile-select'?'change':'click',()=>{servoEpoch++;servoToken=null;clearTimeout(servoTimer);if(id==='profile-select')api('stop',{}).catch(()=>{});});
$('servo-rows').addEventListener('change',()=>{if(servoToken)stopServos().catch(error=>notify(error.message,true));});
$('servo-bench').addEventListener('change',()=>{if(!$('servo-bench').checked && servoToken)stopServos().catch(()=>{});});
window.addEventListener('hashchange',()=>{if(location.hash!=='#assistance' && (servoToken || servoStarting))stopServos().catch(()=>{});});
document.addEventListener('visibilitychange',()=>{if(document.hidden && (servoToken || servoStarting))stopServos().catch(()=>{});});
window.addEventListener('pagehide',()=>{const active=!!servoToken || servoStarting;servoToken=null;clearTimeout(servoTimer);if(active)navigator.sendBeacon('/api/stop',new Blob(['{}'],{type:'application/json'}));});
setInterval(()=>{
  const sample=state.servoSample;
  const connected=state.connected;
  $('servo-status').textContent=state.mode==='Demo'?'Demo shows synthetic sensor readings and does not drive servos.':!connected?'Connect the glove first.':sample?.servo_control_version!==1?'Upload the new servo-control firmware to enable these controls.':!sample.assist_allowed?'Firmware assistance is disabled. Bench setup and ALLOW_ASSISTANCE=true in config.h are required before uploading.':sample.fault==='physical_stop'?'Physical stop open: close the normally-closed GPIO23-to-GND stop loop.':sample.armed?`PWM active · ${sample.servo_mode===1?'following calibrated curl':'holding commanded zero'}`:(sample.servo_max_travel_deg || 30)<180?'PWM stopped. This firmware supports 30-degree travel; upload the updated firmware for up to 180 degrees.':'PWM stopped. Travel up to 180 degrees is available within the 0-180 degree shaft range.';
  names.forEach((_,i)=>{$('servo-angle-'+i).textContent=`Command: ${connected && sample?.servo_command_deg?.[i]!=null?sample.servo_command_deg[i]+'°':'—'}`;});
},300);
api('servos/settings').then(result=>result.settings.forEach((row,i)=>{$('servo-rest-'+i).value=row.rest;$('servo-travel-'+i).value=row.travel;})).catch(error=>notify(error.message,true));
