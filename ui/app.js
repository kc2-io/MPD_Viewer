import { playbackLabel, rescanLabel, secondsAgo, viewerCountLabel, timerLabel } from './view-model.js';
const $ = id => document.getElementById(id);
let state, listKey = '', playersKey = '', dragging = null, moving = false, rankRecovery = null, refreshTask = null, audioTimer, localError = null;
const native = () => window.__TAURI__?.core;
let streamMonitorOptionsKey = '';
let savingStreamMonitor = false;
function showError(error) { localError = String(error); $('error-text').textContent = localError; $('error').hidden = false; }
async function act(action) {
  try {
    if (!native()) throw new Error('Open MPD Tabber as the native application. A browser-only preview cannot run the Rust controller.');
    await native().invoke('dispatch', { action });
    localError = null;
    return await refresh(true);
  } catch (error) { showError(error); return false; }
}
function button(text, label, action, className='icon-button') {
  const b = document.createElement('button'); b.type='button'; b.textContent=text; b.className=className;
  b.setAttribute('aria-label',label); b.title=label; b.addEventListener('click',()=>typeof action==='function'?action():act(action)); return b;
}
function node(tag, text='', className='') {
  const e=document.createElement(tag); e.textContent=text; e.className=className; return e;
}
const rankStatus = text => { $('rank-status').textContent=text; };
const favoriteOrder = () => state?.favorites.map(f=>f.login).join('\0');
function clearDropMarker() {
  $('favorites').querySelectorAll('.drop-before,.drop-after').forEach(row=>row.classList.remove('drop-before','drop-after'));
}
function endDrag() {
  clearDropMarker();
  $('favorites').querySelectorAll('.drag-source').forEach(row=>row.classList.remove('drag-source'));
  dragging=null; listKey='';
}
function cancelDrag(message='Reordering cancelled.') {
  if(!dragging)return;
  endDrag(); rankStatus(message); if(state)favorites(state);
}
function finishRankMove(login) {
  moving=false; rankRecovery=null; listKey=''; $('favorites').removeAttribute('aria-busy');
  if(state)favorites(state);
  const index=state.favorites.findIndex(f=>f.login===login);
  rankStatus(index<0?'Channel list refreshed.':`Moved ${login} to rank ${index+1}.`);
}
async function moveFavorite(login, position) {
  if(moving)return;
  const current=state.favorites.findIndex(f=>f.login===login);
  if(current<0)return;
  position=Math.max(0,Math.min(position,state.favorites.length-1));
  if(position===current){rankStatus(`${login} stays at rank ${current+1}.`);if(state)favorites(state);return;}
  moving=true; $('favorites').setAttribute('aria-busy','true'); rankStatus(`Saving rank for ${login}…`);
  // Keep the current DOM in place until Rust returns the saved ordering.
  try {
    if(!native())throw new Error('Open the native application to change channel ranks.');
    await native().invoke('dispatch',{action:{type:'move',login,position}});
    localError=null;
  } catch(error) {
    showError(error); moving=false; listKey=''; $('favorites').removeAttribute('aria-busy');
    if(state)favorites(state);
    rankStatus(`Could not save the rank for ${login}. Check the error and try again.`); return;
  }
  if(await refresh(true))finishRankMove(login);
  else {
    // Rust saved the move. Do not submit another rank based on our stale view.
    rankRecovery={login};
    rankStatus(`Saved rank for ${login}. Waiting to refresh the channel order before reordering again.`);
  }
}
function dropPosition(event) {
  if(!dragging||moving)return null;
  const rows=Array.from($('favorites').children);
  let row=event.target.closest?.('.favorite');
  if(!row||row.parentElement!==$('favorites')) {
    row=rows.at(-1);
    if(!row)return null;
  }
  const rect=row.getBoundingClientRect();
  const before=event.clientY<rect.top+rect.height/2;
  const source=rows.findIndex(row=>row.dataset.login===dragging.login);
  const slot=rows.indexOf(row)+(before?0:1);
  return {row,before,position:slot-(source<slot?1:0)};
}
$('favorites').addEventListener('dragover',event=>{
  const target=dropPosition(event); if(!target)return;
  event.preventDefault(); event.dataTransfer.dropEffect='move'; clearDropMarker();
  target.row.classList.add(target.before?'drop-before':'drop-after');
});
$('favorites').addEventListener('dragleave',event=>{
  if(!$('favorites').contains(event.relatedTarget))clearDropMarker();
});
$('favorites').addEventListener('drop',event=>{
  event.preventDefault();
  const target=dropPosition(event); if(!target)return;
  if(event.dataTransfer.getData('application/x-mpd-channel')!==dragging.login) {
    cancelDrag(); return;
  }
  if(favoriteOrder()!==dragging.order) {
    cancelDrag('Channel order changed during the drag. Please try again.'); return;
  }
  const login=dragging.login; endDrag();
  void moveFavorite(login,target.position);
});
// File/URL drops must never navigate the manager away from its local UI.
document.addEventListener('dragover',event=>{
  event.preventDefault();
  if(!dragging&&event.dataTransfer)event.dataTransfer.dropEffect='none';
});
document.addEventListener('drop',event=>{event.preventDefault();cancelDrag();});
document.addEventListener('keydown',event=>{if(event.key==='Escape')cancelDrag();});
document.addEventListener('visibilitychange',()=>{if(document.hidden)cancelDrag();});
function favorites(s) {
  const key=JSON.stringify([s.favorites,s.players.map(p=>[p.login,p.closing]),s.settings.demo]);
  if (key===listKey || dragging || moving || $('favorites').contains(document.activeElement) && document.activeElement.closest('.timer-editor')) return;
  listKey=key; const assigned=new Set(s.players.filter(p=>!p.closing).map(p=>p.login));
  $('favorites').replaceChildren(...s.favorites.map((f,i)=>{
    const li=node('li','','favorite'); li.draggable=true; li.dataset.login=f.login; li.setAttribute('aria-disabled',String(!f.enabled));
    const rank=node('span','','rank');
    const grip=node('span','⠿','drag-grip'); grip.setAttribute('aria-hidden','true');
    rank.append(grip,node('span',String(i+1).padStart(2,'0'))); li.append(rank);
    li.title=`Drag ${f.login} to change rank`;
    const info=node('div','','channel-info'); info.append(node('strong',f.login));
    const sub=node('div','','channel-sub'); sub.append(node('span',f.presence==='live'?'● LIVE':f.presence.toUpperCase(),f.presence==='live'?'live':''));
    const audience = s.settings.demo ? '' : viewerCountLabel(f.viewer_count);
    if (audience) sub.append(node('span',audience,'viewer-count'));
    if (assigned.has(f.login)) sub.append(node('span','SELECTED','selected-label'));
    if (f.skipped) sub.append(node('span','SKIPPED'));
    if (f.open_error) { const e=node('span','OPEN FAILED'); e.title=f.open_error; sub.append(e); }
    sub.append(node('span',f.watch_minutes == null ? 'Always' : `${f.watch_minutes} min assigned time`));
    info.append(sub); li.append(info);
    const timer=node('form','','timer-editor'); timer.addEventListener('submit',event=>{
      event.preventDefault();
      if(saveTimer.disabled)return;
      const raw=minutes.value.trim(), value=raw===''?null:Number(raw);
      if(value!==null && (!Number.isSafeInteger(value)||value<1||value>1440)) { showError('Set 1–1440 whole minutes, or leave blank for Always.'); return; }
      saveTimer.disabled=true;
      act({type:'set_timer',login:f.login,minutes:value}).then(ok=>{
        saveTimer.disabled=false;
        if(ok){document.activeElement?.blur();listKey='';favorites(state);}
      });
    });
    const minutes=document.createElement('input'); minutes.type='number';minutes.min='1';minutes.max='1440';minutes.step='1';
    minutes.value=f.watch_minutes??''; minutes.placeholder='Always'; minutes.setAttribute('aria-label',`Assignment timer minutes for ${f.login}`);
    const saveTimer=button('Save',`Save timer for ${f.login}`,()=>timer.requestSubmit());
    timer.append(minutes,node('span','min'),saveTimer,
      button('10 min',`Set ${f.login} timer to 10 minutes`,()=>{minutes.value='10';timer.requestSubmit();}),
      button('Always',`Remove timer for ${f.login}`,()=>{minutes.value='';timer.requestSubmit();}));
    li.append(timer);
    const controls=node('div','','row-controls');
    if (s.settings.demo) controls.append(button(f.demo_live?'Go offline':'Go live',`Simulate ${f.login} ${f.demo_live?'offline':'live'}`,{type:'demo_live',login:f.login,live:!f.demo_live},'toggle-live'));
    const enabled=document.createElement('input'); enabled.type='checkbox'; enabled.checked=f.enabled; enabled.title=`Enable ${f.login}`; enabled.setAttribute('aria-label',enabled.title); enabled.addEventListener('change',()=>act({type:'enable',login:f.login,enabled:enabled.checked})); controls.append(enabled);
    if (f.skipped) controls.append(button('Undo',`Undo skip for ${f.login}`,{type:'undo_skip',login:f.login}));
    if (f.open_error) controls.append(button('Retry',`Retry ${f.login}`,{type:'retry',login:f.login}));
    controls.append(button('×',`Remove ${f.login}`,{type:'remove',login:f.login})); li.append(controls);
    li.addEventListener('pointerdown',event=>{
      li.draggable=!moving&&!event.target.closest?.('button,input,select,a');
    });
    li.addEventListener('dragstart',event=>{
      if(moving||event.target.closest?.('button,input,select,a')){event.preventDefault();return;}
      dragging={login:f.login,order:favoriteOrder()}; li.classList.add('drag-source');
      event.dataTransfer.setData('application/x-mpd-channel',f.login);
      event.dataTransfer.setData('text/plain',f.login); event.dataTransfer.effectAllowed='move';
      rankStatus(`Moving ${f.login}. Drop at the line to set its rank, or press Escape to cancel.`);
    });
    li.addEventListener('dragend',()=>cancelDrag()); return li;
  }));
}
function players(s) {
  const telemetry=s.settings.demo||s.viewer?.telemetry!==false;
  const key=JSON.stringify([s.players,s.settings.demo,s.settings.muted,s.viewer]); if(key===playersKey)return; playersKey=key;
  const active=document.activeElement;
  const focusKey=$('players').contains(active)&&active.dataset.playerAction
    ? [active.dataset.playerAction,active.dataset.session] : null;
  $('players').replaceChildren(...s.players.map(p=>{
    const card=node('article','','player-card'); card.append(node('strong',p.login));
    card.append(node('span',playbackLabel(p,s.settings.demo,telemetry),'player-state'));
    if(telemetry) {
      const volume=p.volume==null?'unknown':`${Math.round(p.volume*100)}%`;
      const muted=p.muted==null?'unknown':p.muted?'yes':'no';
      const visibility=p.visible==null?'unknown':p.visible?'visible':'hidden';
      card.append(node('div',`Session ${p.session} · Document ${visibility}\nObserved volume ${volume} · Muted ${muted}`,'player-meta'));
    } else {
      card.append(node('div',`Session ${p.session}\nPoints, streaks, and playback state are reported only inside Twitch.`,'player-meta'));
    }
    card.append(node('div',timerLabel(p.timer),'player-timer'));
    const actions=node('div','','button-row');
    if(s.viewer?.window_mute_controls===true&&p.window_muted!=null) {
      const globallyMuted=!!s.settings.muted;
      const muteText=globallyMuted?(p.window_muted?'Muted globally':'Unmuted · retry global mute'):p.window_muted?'Unmute page':'Mute page';
      const muteLabel=globallyMuted?`${p.login} page window is ${p.window_muted?'muted':'unmuted'}; global mute control is on`
        :`${p.window_muted?'Unmute':'Mute'} ${p.login} page window`;
      const mute=button(muteText,muteLabel,
        {type:'set_window_mute',session:p.session,muted:!p.window_muted},'');
      mute.dataset.playerAction='window-mute'; mute.dataset.session=String(p.session);
      mute.disabled=globallyMuted||p.closing; actions.append(mute);
    }
    actions.append(button('Focus player',`Focus ${p.login}`,{type:'focus',login:p.login},''),button('Skip',`Skip ${p.login}`,{type:'skip',login:p.login},''),button('Retry',`Retry ${p.login}`,{type:'retry',login:p.login},'')); card.append(actions); return card;
  }));
  if(focusKey) Array.from($('players').querySelectorAll('[data-player-action][data-session]'))
    .find(control=>control.dataset.playerAction===focusKey[0]&&control.dataset.session===focusKey[1])?.focus();
}
function renderStreamMonitor(s) {
  if (savingStreamMonitor) return;
  const control = $('stream-monitor');
  const monitors = s.stream_monitors ?? [];
  const saved = s.settings.stream_monitor ?? '';
  const unavailable = saved !== '' && !monitors.some(monitor => monitor.id === saved);
  const key = JSON.stringify([monitors, unavailable ? saved : null]);
  if (key !== streamMonitorOptionsKey) {
    streamMonitorOptionsKey = key;
    control.replaceChildren(new Option('Same as main app', ''),
      ...monitors.map(monitor => new Option(monitor.label, monitor.id)));
    if (unavailable) {
      const disconnected = new Option('Saved display unavailable', saved);
      disconnected.disabled = true;
      control.append(disconnected);
    }
  }
  if (control.value !== saved) control.value = saved;
  $('stream-monitor-hint').textContent = unavailable
    ? 'New windows use the main app’s display while the saved display is unavailable.'
    : 'Applies when a new stream window opens.';
}

function render(s) {
  state=s;
  $('app-version').textContent=s.app_version?`v${s.app_version}`:''; $('app-version').hidden=!s.app_version;
  if(document.activeElement!==$('layout'))$('layout').value=s.layout_pending??s.settings.viewer_layout??'standalone';
  $('layout').disabled=s.players.some(p=>p.closing)||Boolean(s.layout_pending&&s.mode==='stopped');
  $('layout-description').textContent=s.settings.viewer_layout==='grid'?'One grid window in priority order. Focus a player to interact with it.':'Separate native viewer windows. Focus a player to watch or interact with it.';
  $('layout-status').textContent=s.layout_pending?'Changing layout… Stop remains available.':'Layout changes retain viewers. If selected viewers cannot fit, resize or use Standalone. Closing the grid stops monitoring.';
  $('run-status').textContent=s.mode==='running'?'Running':s.mode==='paused'?'Automation paused':'Stopped';
  $('run-status').className=`pill ${s.mode}`;
  $('start').textContent=s.mode==='paused'?'Resume':'Start'; $('start').disabled=s.mode==='running';
  $('pause').disabled=s.mode!=='running'; $('stop').disabled=s.mode==='stopped'&&s.players.length===0;
  $('refresh').disabled=s.polling||s.mode==='stopped';
  $('session-count').replaceChildren(document.createTextNode(`${s.players.length} `),node('small',`/ ${s.settings.limit}`));
  $('monitor-heading').textContent=s.mode==='stopped'?'Not running':s.settings.demo?'Demo source':s.polling?'Checking…':s.mode==='paused'?'Selection paused':rescanLabel(s.settings.rescan_minutes);
  $('monitor-detail').textContent=secondsAgo(s.last_check_seconds);
  $('favorite-count').textContent=String(s.favorites.length);
  $('empty-favorites').hidden=s.favorites.length>0; $('load-demo').hidden=!s.settings.demo;
  $('demo-note').textContent=s.settings.demo?'Demo switches simulate live status. No Twitch streams or viewers are created.':'Unknown or stale channels are not opened. Existing players survive temporary API failures.';
  if(document.activeElement!==$('source'))$('source').value=s.settings.demo?'demo':'twitch';
  if(document.activeElement!==$('quality'))$('quality').value=s.settings.preferred_quality??'auto';
  renderStreamMonitor(s);
  if(document.activeElement!==$('limit'))$('limit').value=s.settings.limit;
  if(document.activeElement!==$('rescan'))$('rescan').value=s.settings.rescan_minutes;
  if(document.activeElement!==$('volume')){$('volume').value=s.settings.volume;$('volume-value').textContent=`${s.settings.volume}%`;}
  if(document.activeElement!==$('muted'))$('muted').checked=s.settings.muted;
  $('window-muted').checked=s.settings.muted;
  const mediaControls=s.settings.demo||s.viewer?.media_controls!==false;
  const fullPage=!s.settings.demo&&s.viewer?.twitch_channel_page===true;
  const windowMute=fullPage&&s.viewer?.window_mute_controls===true;
  $('media-controls').hidden=!mediaControls;
  $('window-mute-controls').hidden=!windowMute;
  $('twitch-page-note').hidden=!fullPage;
  if(fullPage) $('twitch-page-note').textContent=windowMute
    ? 'Volume and preferred quality remain inside each Twitch page. MPD Viewer can only mute the whole native viewer window. For dark mode, use Twitch’s remembered Dark Theme setting.'
    : 'Use each Twitch page for volume and quality. Native whole-window mute is unavailable on this platform. For dark mode, use Twitch’s remembered Dark Theme setting.';
  $('auth-status').textContent=s.connected_as?`Monitoring as ${s.connected_as}`:s.auth_pending?(s.user_code?'Waiting for authorization…':'Connecting…'):'Not connected';
  $('connect').disabled=s.settings.demo||(s.auth_pending&&!s.user_code);
  $('connect').textContent=s.auth_pending?(s.user_code?'Continue in Twitch':'Connecting Twitch…'):s.connected_as?'Reconnect Twitch':'Connect Twitch';
  $('disconnect').disabled=s.settings.demo&&!s.connected_as&&!s.auth_pending;
  $('disconnect').textContent=s.auth_pending?'Cancel':'Disconnect';
  const canImport=!s.settings.demo&&Boolean(s.connected_as)&&!s.auth_pending;
  $('import-follows').disabled=!canImport||s.importing_follows||s.can_import_follows===false;
  $('import-follows').textContent=s.importing_follows?'Importing…':'Import followed channels';
  $('import-follows-hint').textContent=canImport&&s.can_import_follows===false
    ? 'Reconnect Twitch to allow MPD Viewer to read the channels you follow, then import.'
    : 'Adds channels you follow on Twitch to the end of your channel list. Existing channels keep their rank; channels you removed are added again.';
  $('device-auth').hidden=!s.user_code; $('device-code').textContent=s.user_code??'';
  $('empty-players').hidden=s.players.length>0;
  $('viewer-backend').textContent=s.viewer?.backend??'unknown';
  $('player-origin').textContent=s.player_origin; $('events').textContent=s.events.join('\n');
  const error=localError??s.error;
  $('error').hidden=!error; if(error)$('error-text').textContent=error;
  favorites(s);players(s);
}
async function refresh(fresh=false) {
  if(!native())return false;
  if(refreshTask) {
    const pending=refreshTask, ok=await pending;
    if(!fresh)return ok;
    if(refreshTask===pending)refreshTask=null;
  }
  if(refreshTask)return refresh(fresh);
  const task=(async()=>{
    try {
      const snapshot=await native().invoke('get_state'); render(snapshot);
      if(rankRecovery) {
        localError=null; finishRankMove(rankRecovery.login); render(snapshot);
      }
      return true;
    }
    catch(error){showError(error);return false;}
  })();
  refreshTask=task;
  try{return await task;}finally{if(refreshTask===task)refreshTask=null;}
}
$('add-form').addEventListener('submit',e=>{e.preventDefault();const input=$('channel').value;act({type:'add',input}).then(ok=>{if(ok)$('channel').value='';});});
$('start').addEventListener('click',()=>act({type:'start'}));
$('pause').addEventListener('click',()=>act({type:'pause'}));
$('stop').addEventListener('click',()=>act({type:'stop'}));
$('refresh').addEventListener('click',()=>act({type:'refresh'}));
$('load-demo').addEventListener('click',()=>act({type:'load_demo'}));
$('source').addEventListener('change',async()=>{
  // A refused change must not leave the selector showing an uncommitted source.
  if(!await act({type:'set_demo',demo:$('source').value==='demo'})&&state)$('source').value=state.settings.demo?'demo':'twitch';
});
$('quality').addEventListener('change',()=>act({type:'set_quality',quality:$('quality').value}));
$('layout').addEventListener('change',()=>act({type:'set_layout',layout:$('layout').value}));
$('stream-monitor').addEventListener('change',async event=>{
  const control = event.currentTarget;
  savingStreamMonitor = true;
  control.disabled = true;
  await act({type:'set_stream_monitor',monitor:control.value || null});
  savingStreamMonitor = false;
  control.disabled = false;
  if (state) renderStreamMonitor(state);
});
$('limit').addEventListener('change',()=>{const limit=Number($('limit').value);if(Number.isSafeInteger(limit)&&limit>=1&&limit<=1000)act({type:'set_limit',limit});else showError('Set a whole-number limit between 1 and 1000.');});
$('rescan').addEventListener('change',()=>{const minutes=Number($('rescan').value);if(Number.isSafeInteger(minutes)&&minutes>=1&&minutes<=60)act({type:'set_rescan',minutes});else{showError('Set a live-status rescan interval between 1 and 60 whole minutes.');$('rescan').focus();}});
$('rescan').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();$('rescan').blur();}});
function changeAudio(){clearTimeout(audioTimer);$('volume-value').textContent=`${$('volume').value}%`;audioTimer=setTimeout(()=>act({type:'set_audio',volume:Number($('volume').value),muted:$('muted').checked}),120);}
$('volume').addEventListener('input',changeAudio);$('muted').addEventListener('change',changeAudio);
$('window-muted').addEventListener('change',async()=>{
  const control=$('window-muted');
  if(!await act({type:'set_window_mute',muted:control.checked}))control.checked=!!state?.settings.muted;
});
$('connect').addEventListener('click',()=>act({type:'connect'}));
$('disconnect').addEventListener('click',()=>act({type:'disconnect'}));
$('import-follows').addEventListener('click',()=>act({type:'import_follows'}));
$('dismiss-error').addEventListener('click',()=>{localError=null;$('error').hidden=true;act({type:'clear_error'});});
if(!native())showError('Browser-only view: launch with cargo run -p mpd-tabber --features custom-protocol to use the Rust application.');
refresh();setInterval(refresh,750);
