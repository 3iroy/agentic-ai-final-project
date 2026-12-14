'use strict';
const $=s=>document.querySelector(s);
let sessionId=sessionStorage.getItem('courtlab-session'),busy=false,controller;
const PRACTICE_MEMORY_KEY='courtlab-practice-memory-v1';
let memoryDraft=null;

function readPracticeMemory(){
 try{
  const raw=JSON.parse(localStorage.getItem(PRACTICE_MEMORY_KEY));
  if(!raw)return {};
  return {
   team_notes:typeof raw.team_notes==='string'?raw.team_notes.trim().slice(0,1500):'',
   previous_plan:typeof raw.previous_plan==='string'?raw.previous_plan.trim().slice(0,4500):'',
   ...(raw.saved_schedule?.blocks?.length?{saved_schedule:raw.saved_schedule}:{})
  };
 }catch{return {};}
}

function updatePracticeSummary(){
 const memory=readPracticeMemory();
 const saved=memory.saved_schedule;
 const summary=$('#saved-practice-summary');
 if(saved){
  const focus=memory.previous_plan?.split(' · ')[0]?.split('\n')[0]||'Checked practice plan';
  summary.textContent=`${focus} · ${saved.players} players · ${saved.court} court · ${saved.minutes} min`;
 }else{
  summary.textContent=memory.previous_plan?'Practice notes are saved.':'No saved practice plan yet.';
 }
 $('#repeat-from-home').hidden=!saved;
}

function showPracticeMemory(suggestedPlan, savedSchedule){
 const memory=readPracticeMemory();
 $('#practice-team-notes').value=memory.team_notes||'';
 $('#practice-previous-plan').value=(suggestedPlan??memory.previous_plan??'').slice(0,4500);
 const schedule=suggestedPlan===undefined?memory.saved_schedule:savedSchedule;
 memoryDraft=schedule?{schedule,text:$('#practice-previous-plan').value.trim()}:null;
 $('#practice-memory-status').textContent=suggestedPlan!==undefined?
  (schedule?'Save this schedule to repeat the exact drills. Editing the plan text saves it as notes instead.':'Review or edit this plan before saving.'):Object.values(memory).some(Boolean)?
  'Saved memory is active in new chats.':'';
 $('#practice-memory-dialog').showModal();
}

$('#practice-memory-button').onclick=()=>showPracticeMemory();
$('#close-practice-memory').onclick=()=>$('#practice-memory-dialog').close();
$('#practice-memory-form').onsubmit=event=>{
 event.preventDefault();
 const memory={
  team_notes:$('#practice-team-notes').value.trim(),
  previous_plan:$('#practice-previous-plan').value.trim()
 };
 if(memoryDraft&&memory.previous_plan===memoryDraft.text)memory.saved_schedule=memoryDraft.schedule;
 try{
  if(Object.values(memory).some(Boolean)){
   localStorage.setItem(PRACTICE_MEMORY_KEY,JSON.stringify(memory));
   updatePracticeSummary();
   $('#practice-memory-status').textContent='Saved. AI Assistant Coach can use this in your next chat.';
  }else{
   localStorage.removeItem(PRACTICE_MEMORY_KEY);
   updatePracticeSummary();
   $('#practice-memory-status').textContent='Practice memory is empty.';
  }
 }catch{$('#practice-memory-status').textContent='This browser could not save practice memory.';}
};
$('#clear-practice-memory').onclick=()=>{
 try{
  localStorage.removeItem(PRACTICE_MEMORY_KEY);
  $('#practice-memory-form').reset();
  memoryDraft=null;
  updatePracticeSummary();
  $('#practice-memory-status').textContent='Practice memory cleared.';
 }catch{$('#practice-memory-status').textContent='This browser could not clear practice memory.';}
};

$('#player-analysis-button').onclick=()=>$('#player-analysis-dialog').showModal();
$('#close-player-analysis').onclick=()=>$('#player-analysis-dialog').close();
const localSeasonDate=new Date();
$('#nba-season').value=localSeasonDate.getFullYear()+(localSeasonDate.getMonth()>=6?1:0);
$('#player-analysis-example').onclick=()=>{
 $('#nba-player-first').value='Stephen Curry';
 $('#nba-player-second').value='Nikola Jokic';
 $('#nba-season').value='2026';
 $('#nba-cutoff').value='';
 $('#nba-team-focus').value='spacing';
 $('#nba-my-style').value='I handle the ball, but I often stand still after passing. I want to create open threes without the ball.';
};

function nbaScoringWeights(){
 return Object.fromEntries([...document.querySelectorAll('[data-nba-weight]')]
  .map(input=>[input.dataset.nbaWeight,input.valueAsNumber]));
}

function updateWaiverHint(){
 const weekly=$('#waiver-mode').value==='week';
 $('#waiver-candidates-hint').textContent=weekly?
  'Enter up to 8 available players, one per line: player name | games you can actually start this week.':
  'Enter up to 8 available players, one full name per line.';
 $('#waiver-candidates').placeholder=weekly?'Naz Reid | 3\nMalik Monk | 2':'Naz Reid\nMalik Monk';
}

function openWaiver(){
 $('#player-analysis-dialog').close();
 const season=$('#nba-season').valueAsNumber;
 const weights=nbaScoringWeights();
 $('#waiver-settings').textContent=`Season ${season-1}–${season}. Using your NBA player analysis Fantasy weights: ${Object.entries(weights).map(([key,value])=>`${key} ${value}`).join(' · ')}.`;
 updateWaiverHint();
 $('#waiver-dialog').showModal();
}

$('#open-waiver-selection').onclick=openWaiver;
$('#close-waiver').onclick=()=>$('#waiver-dialog').close();
$('#waiver-back').onclick=()=>{
 $('#waiver-dialog').close();
 $('#player-analysis-dialog').showModal();
};
$('#waiver-mode').onchange=updateWaiverHint;
$('#waiver-example').onclick=()=>{
 const weekly=$('#waiver-mode').value==='week';
 $('#waiver-candidates').value=weekly?'Naz Reid | 3\nMalik Monk | 2\nObi Toppin | 4':'Naz Reid\nMalik Monk\nObi Toppin';
};

function waiverEntries(text,weekly){
 const lines=text.split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
 if(!lines.length||lines.length>8)throw new Error('Enter one to eight available players.');
 return lines.map(line=>{
  const [name,games,...extras]=line.split('|').map(part=>part.trim());
  if(!name||extras.length||(weekly&&!/^[0-7]$/.test(games||'')))
   throw new Error('For this week, enter each full name followed by | and a usable game count from 0 to 7.');
  return weekly?{name,playable_games:Number(games)}:{name};
 });
}

function renderWaiver(result,panel){
 panel.replaceChildren();
 const title=document.createElement('h3');
 title.textContent=result.recommended?`Top add: ${result.recommended}`:'No ranked add found';
 panel.append(title);
 paragraph(`Ranking: ${result.basis} · Through ${result.as_of}`,panel);
 if(result.mode==='week')paragraph('Uses the games you entered. Confirm game-day availability and open lineup slots.',panel);
 if(result.agent_explanation){
  for(const [label,text] of [['Why this pickup?',result.agent_explanation.why],['Injury evidence',result.agent_explanation.injury_evidence]]){
   const heading=document.createElement('h4');
   heading.textContent=label;
   panel.append(heading);
   paragraph(text,panel);
  }
 }else if(result.recommended){
  paragraph('The reviewed explanation is unavailable. The ranking and ESPN evidence are shown below.',panel);
 }
 if(result.candidates.length)nbaTable(panel,['Player','Eligible','Recent FP/G','Season FP/G',
   result.mode==='week'?'Usable games':'Projected FP/G',result.mode==='week'?'Estimated total':'Ranking score'],
  result.candidates.map(row=>[row.name,row.positions.join('/')||'—',nbaNumber(row.recent_points_per_game),
   nbaNumber(row.season_points_per_game),
   result.mode==='week'?String(row.playable_games):nbaNumber(row.projected_points_per_game),nbaNumber(row[result.metric])]));
 for(const row of result.candidates){
  const heading=document.createElement('h4');
  heading.textContent=row.name;
  panel.append(heading);
  paragraph(`Candidate injury status: ${row.injury.availability}`,panel);
  if(row.injury.source_url)renderDrillSource({title:'ESPN team injury report',url:row.injury.source_url},panel);
  for(const teammate of row.injury.teammates){
   const comparison=teammate.comparison;
   paragraph(`${teammate.name} is listed ${teammate.status.toLowerCase()} and shares a position. Check the rotation for a possible opportunity.`,panel);
   if(comparison?.with_minutes!==undefined){
    paragraph(`With teammate: ${nbaNumber(comparison.with_minutes)} min and ${nbaNumber(comparison.with_fga)} FGA per game (${comparison.with_games} games). Without: ${nbaNumber(comparison.without_minutes)} min and ${nbaNumber(comparison.without_fga)} FGA (${comparison.without_games} games).`,panel);
    if(comparison.opportunity_up)paragraph('Higher minutes or shot attempts were observed in the games without this teammate.',panel);
   }else{
    paragraph('The game logs do not provide enough comparable appearances to measure a change.',panel);
   }
   if(teammate.if_still_out_estimated_points!==undefined)
    paragraph(`If the teammate stays out and that past rate repeats: ${nbaNumber(teammate.if_still_out_estimated_points)} FP across your usable games. Scenario only.`,panel);
  }
  renderDrillSource({title:`${row.name} · ESPN game log`,url:row.source_url},panel);
 }
 if(result.candidates.some(row=>row.injury.teammates.length))
  paragraph('Minutes and shot attempts are indicators of opportunity. Absence splits are observational, and injury scenarios are shown separately from the main ranking.',panel);
 for(const row of result.skipped)paragraph(`${row.name}: ${row.reason}`,panel);
}

$('#waiver-form').onsubmit=async event=>{
 event.preventDefault();
 const button=$('#generate-waiver');
 if(button.disabled)return;
 const panel=$('#waiver-result');
 try{
  const mode=$('#waiver-mode').value;
  const request={
   season:$('#nba-season').valueAsNumber,mode,position:$('#waiver-position').value||null,
   candidates:waiverEntries($('#waiver-candidates').value,mode==='week'),weights:nbaScoringWeights()
  };
  button.disabled=true;
  panel.textContent='Ranking players from ESPN data and reviewing the recommendation…';
  const response=await fetch('/waiver-selection',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
  const result=await response.json();
  if(!response.ok)throw new Error([result.message,result.next_step].filter(Boolean).join(' ')||'Check the waiver inputs.');
  renderWaiver(result,panel);
 }catch(error){panel.textContent=error instanceof TypeError?'Could not reach AI Assistant Coach. Try again.':error.message;}
 finally{button.disabled=false;}
};

function nbaNumber(value){return Number.isFinite(value)?value.toFixed(1):'—';}

function nbaTable(panel, columns, rows){
 const wrap=document.createElement('div');
 wrap.className='nba-table-wrap';
 const table=document.createElement('table');
 table.className='nba-table';
 const head=table.createTHead().insertRow();
 for(const value of columns){
  const cell=document.createElement('th');
  cell.scope='col';cell.textContent=value;head.append(cell);
 }
 const body=table.createTBody();
 for(const [label,...values] of rows){
  const row=body.insertRow();
  const cell=document.createElement('th');
  cell.scope='row';cell.textContent=label;row.append(cell);
  for(const value of values)row.insertCell().textContent=value;
 }
 wrap.append(table);
 panel.append(wrap);
}

function renderNBAAnalysis(result,panel){
 panel.replaceChildren();
 const columns=['Metric',...result.players.map(player=>player.name)];
 const heading=text=>{
  const title=document.createElement('h3');title.textContent=text;panel.append(title);
 };
 const metric=(name,read)=>[name,...result.players.map(read)];
 heading('NBA regular-season performance');
 paragraph(`${result.season-1}–${result.season} · Through ${result.as_of} · Actual games played`,panel);
 nbaTable(panel,columns,[
  metric('Games',p=>String(p.season_stats.games)),
  ...[['Points / game','PTS'],['Rebounds / game','REB'],['Assists / game','AST'],['3-point attempts / game','3PA']]
   .map(([label,key])=>metric(label,p=>nbaNumber(p.season_stats.stats_per_game[key]))),
  metric('Effective FG %',p=>nbaNumber(p.season_stats.effective_fg_percentage)),
 ]);
 heading('For your team');
 const reference=result.team_reference;
 paragraph(reference.focus,panel);
 paragraph(`${reference.stat}: ${reference.references.map(row=>`${row.player} ${nbaNumber(row.value)}`).join(' · ')}`,panel);
 paragraph(reference.watch,panel);
 if(result.style_lesson){
  const lesson=result.style_lesson;
  heading(`Your style vs. ${lesson.player}`);
  paragraph(lesson.comparison,panel);
  paragraph(`${lesson.source?'Technique from film study':'What to watch'}: ${lesson.technique}`,panel);
  paragraph(`Try this: ${lesson.practice_tip}`,panel);
  if(lesson.source)renderDrillSource(lesson.source,panel);
 }else if(result.style_notice)paragraph(result.style_notice,panel);
 const practice=document.createElement('button');
 practice.type='button';practice.className='text-button';practice.textContent='Bring this focus into practice planning';
 practice.onclick=()=>{
  $('#player-analysis-dialog').close();
  $('#practice-plan-button').click();
  $('#practice-description').value=result.style_lesson?.practice_tip||reference.practice_prompt;
  $('#practice-description').focus();
 };
 panel.append(practice);

 heading('For your Fantasy team');
 const waiverButton=document.createElement('button');
 waiverButton.type='button';waiverButton.className='text-button';waiverButton.textContent='Compare available waiver players';
 waiverButton.onclick=openWaiver;
 panel.append(waiverButton);
 const fantasyRows=[
  metric('Season fantasy points / game',p=>nbaNumber(p.season_stats.fantasy_points_per_game)),
  metric('Recent fantasy points / game (up to 10)',p=>`${nbaNumber(p.recent_stats.fantasy_points_per_game)} (${p.recent_stats.games} games)`),
  metric('Recent fantasy points / game (up to 4)',p=>`${nbaNumber(p.recent_four.fantasy_points_per_game)} (${p.recent_four.games} games)`),
  metric('Baseline before last 10',p=>nbaNumber(p.trend?.baseline.fantasy_points_per_game)),
 ];
 nbaTable(panel,columns,fantasyRows);
 for(const player of result.players){
  const trend=player.trend;
  paragraph(trend?`${player.name}: ${trend.signal.replaceAll('_',' ')}. ${trend.reason}`:
   `${player.name}: the buy-low / sell-high screen needs at least 20 appearances.`,panel);
 }
 if(result.players.some(player=>player.projection)){
  heading('Current ESPN projections');
  paragraph('Projected points are separate from actual results.',panel);
  nbaTable(panel,columns,[
   metric('League rank',p=>p.projection?.rank??'—'),
   metric('Projected fantasy points / game',p=>nbaNumber(p.projection?.projected_fantasy_points_per_game)),
  ]);
  if(result.projection_source)renderDrillSource({title:'ESPN season projections',url:result.projection_source.url},panel);
 }
 heading('Sources');
 for(const player of result.players){
  const line=document.createElement('p');
  renderDrillSource({title:`${player.name} · ESPN game log`,url:player.source.url},line);
  panel.append(line);
 }
}

$('#player-analysis-form').onsubmit=async event=>{
 event.preventDefault();
 const button=$('#generate-player-analysis');
 if(button.disabled)return;
 button.disabled=true;
 const panel=$('#player-analysis-result');
 panel.textContent='Loading ESPN player data…';
 try{
  const weights=nbaScoringWeights();
  const request={
   players:[$('#nba-player-first').value.trim(),$('#nba-player-second').value.trim()].filter(Boolean),
   season:$('#nba-season').valueAsNumber,as_of:$('#nba-cutoff').value||null,
   team_focus:$('#nba-team-focus').value,my_style:$('#nba-my-style').value.trim(),weights
  };
  const response=await fetch('/player-analysis',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
  const result=await response.json();
  if(!response.ok)throw new Error([result.message,result.next_step].filter(Boolean).join(' ')||'Check the player names, season, dates, and scoring weights.');
  renderNBAAnalysis(result,panel);
 }catch(error){panel.textContent=error instanceof TypeError?'Could not reach AI Assistant Coach. Try again.':error.message;}
 finally{button.disabled=false;}
};

$('#game-plan-button').onclick=()=>$('#game-plan-dialog').showModal();
$('#close-game-plan').onclick=()=>$('#game-plan-dialog').close();
$('#game-plan-example').onclick=()=>{
 $('#game-roster').value=[
  'Jordan | PG | steady ball handler',
  'Sam | SG | outside shooter',
  'Casey | SF | perimeter defender',
  'Riley | PF | low-post scorer and strong rebounder',
  'Avery | C | rim protector and rebounder',
  'Morgan | PG/SG | second ball handler and shooter',
  'Taylor | SF/PF | wing defender',
 ].join('\n');
 $('#game-opponent').value='Two quick guards press full court. Their center is a strong offensive rebounder. They run after turnovers.';
};

function renderGamePlan(plan,panel){
 panel.replaceChildren();
 function heading(text){
  const item=document.createElement('h3');
  item.textContent=text;
  panel.append(item);
 }
 heading('Starting lineup');
 paragraph(plan.starters.join(' · '),panel);
 for(const player of plan.starter_assignments)paragraph(`${player.player}: ${player.assignments.join('; ')}`,panel);

 heading('Rotation and substitutions');
 paragraph(plan.notes,panel);
 const timeline=document.createElement('ol');
 for(const shift of plan.rotation){
  const item=document.createElement('li');
  const label=document.createElement('strong');
  label.textContent=`Period ${shift.period} · ${shift.from_minute}–${shift.to_minute} min elapsed`;
  item.append(label);
  paragraph(shift.lineup.join(' · '),item);
  if(shift.in.length)paragraph(`In: ${shift.in.join(', ')} · Out: ${shift.out.join(', ')}`,item);
  timeline.append(item);
 }
 panel.append(timeline);
 paragraph(`Planned minutes: ${plan.minutes.map(row=>`${row.player} ${row.minutes}`).join(' · ')}`,panel);

 heading('Matchup adjustments');
 for(const tactic of plan.tactics){
  const topic=document.createElement('h4');
  topic.textContent=tactic.matchup;
  panel.append(topic);
  paragraph(`Offense: ${tactic.offense}`,panel);
  paragraph(`Defense: ${tactic.defense}`,panel);
  paragraph(`Substitution cue: ${tactic.substitution}`,panel);
 }
}

$('#game-plan-form').onsubmit=async event=>{
 event.preventDefault();
 const button=$('#generate-game-plan');
 if(button.disabled)return;
 button.disabled=true;
 const panel=$('#game-plan-result');
 panel.textContent='Building the starting lineup and rotation…';
 try{
  const request={
   roster:$('#game-roster').value.trim(),opponent:$('#game-opponent').value.trim(),
   on_court:$('#game-on-court').valueAsNumber,periods:$('#game-periods').valueAsNumber,
   period_minutes:$('#game-period-minutes').valueAsNumber,shift_minutes:$('#game-shift-minutes').valueAsNumber,
   priority:$('#game-priority').value
  };
  const response=await fetch('/game-plan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
  const result=await response.json();
  if(!response.ok)throw new Error(result.error||'Check the roster and game format, then try again.');
  renderGamePlan(result,panel);
 }catch(error){panel.textContent=error instanceof TypeError?'Could not reach AI Assistant Coach. Try again.':error.message;}
 finally{button.disabled=false;}
};

$('#practice-plan-button').onclick=()=>{
 $('#repeat-saved-plan').hidden=!readPracticeMemory().saved_schedule;
 $('#practice-plan-dialog').showModal();
};
$('#repeat-saved-plan').onclick=()=>{
 const saved=readPracticeMemory().saved_schedule;
 if(!saved)return;
 $('#practice-description').value='Repeat the saved plan';
 $('#practice-players').value=saved.players;
 $('#practice-court').value=saved.court;
 $('#practice-minutes').value=saved.minutes;
 $('#practice-plan-result').textContent='Confirm or update today’s resources, then build and check the plan.';
 $('#practice-players').focus();
};
$('#close-practice-plan').onclick=()=>$('#practice-plan-dialog').close();
$('#repeat-from-home').onclick=()=>{
 $('#practice-plan-button').click();
 $('#repeat-saved-plan').click();
};
$('#tactics-nav').onclick=()=>{
 const question=$('#question');
 question.scrollIntoView({block:'center'});
 question.focus({preventScroll:true});
};
for(const button of document.querySelectorAll('[data-open]')){
 button.addEventListener('click',()=>document.getElementById(button.dataset.open).click());
}
window.addEventListener('storage',event=>{
 if(event.key===PRACTICE_MEMORY_KEY||event.key===null)updatePracticeSummary();
});
updatePracticeSummary();

function renderDrillSource(source, parent){
 const link=document.createElement('a');
 link.href=source.url;
 link.textContent=source.title;
 link.target='_blank';
 link.rel='noopener noreferrer';
 parent.append(link);
}

function renderReviewDrills(result, panel){
 const title=document.createElement('h3');
 title.textContent='Drill ideas for coach review';
 panel.append(title);
 paragraph(`Training focus: ${result.focus}`,panel);
 paragraph('The sources describe what to practice. Review the suggested setup before running it.',panel);
 const items=document.createElement('ul');
 for(const candidate of result.review_candidates){
  const item=document.createElement('li');
  const name=document.createElement('strong');
  name.textContent=candidate.name;
  item.append(name);
  paragraph(`Source idea: ${candidate.source_idea}`,item);
  const court=candidate.court==='half'?'half court':'full court';
  paragraph(`Suggested setup: ${candidate.players} players · ${court} · ${candidate.minutes} min`,item);
  paragraph(candidate.setup,item);
  renderDrillSource(candidate.source,item);
  items.append(item);
 }
 panel.append(items);
}

function renderPracticePlan(result, request, panel=$('#practice-plan-result')){

 panel.replaceChildren();
 if(result.status==='no_saved_plan'){
  paragraph(result.message,panel);
  return;
 }
 if(result.status==='needs_replacement_approval'){
  paragraph(result.message,panel);
  for(const conflict of result.rejected_conflicts)paragraph(conflict,panel);
  const approve=document.createElement('button');
  approve.type='button';approve.className='text-button';
  approve.textContent='Approve replacements';
  approve.onclick=()=>{
   if(request.players!==$('#practice-players').valueAsNumber||request.court!==$('#practice-court').value||
      request.minutes!==$('#practice-minutes').valueAsNumber||request.description!==$('#practice-description').value.trim()){
    panel.textContent='Today’s details changed. Check the updated plan before approving changes.';
    return;
   }
   submitPracticePlan({...request,replacement_approval:result.approval_token});
  };
  panel.append(approve);
  return;
 }
 if(result.status==='review'){
  renderReviewDrills(result,panel);
  return;
 }
 if(result.status==='clarify'||result.status==='unsupported'){
  paragraph(result.message,panel);
  if(result.web_notice)paragraph(result.web_notice,panel);
  if(result.status==='unsupported'){
   const research=document.createElement('button');
   research.type='button';research.className='text-button';research.textContent='Ask AI Assistant Coach about this situation';
   research.onclick=()=>{
    $('#practice-plan-dialog').close();
    const question=$('#question');
    question.value=`Suggest basketball drills for this situation: ${request.description}
We have ${request.players} players, a ${request.court} court, and ${request.minutes} minutes.`;
    question.focus();
   };
   panel.append(research);
  }
  return;
 }
 const title=document.createElement('h3');
 title.textContent=result.status==='checked'?'Plan passed resource checks':'No plan fits these limits';
 panel.append(title);
 paragraph(`Training focus: ${result.focus}`,panel);
 if(result.rejected_conflicts?.length){
  paragraph('Draft held back by these checks:',panel);
  for(const conflict of result.rejected_conflicts)paragraph(conflict,panel);
 }
 if(result.status!=='checked'){
  if(result.web_notice)paragraph(result.web_notice,panel);
  paragraph(result.message||'Try more players, more time, or a different practice request.',panel);
  return;
 }
 const court=request.court==='half'?'half court':'full court';
 paragraph(`${result.used_minutes} of ${request.minutes} minutes · ${request.players} players · ${court}`,panel);
 if(result.source==='catalog')paragraph('This schedule was assembled from the drill catalog.',panel);
 if(result.source==='saved')paragraph('The saved drills, order and durations were preserved.',panel);
 if(result.source==='revised_saved')paragraph('This schedule includes the replacements you approved.',panel);
 if(result.source==='web')paragraph('The local catalog had no suitable plan. These drills came from online coaching sources.',panel);
 const items=document.createElement('ol');
 for(const block of result.blocks){
  const item=document.createElement('li');
  const heading=document.createElement('strong');
  heading.textContent=`${block.name} · ${block.minutes} min${block.estimated_minutes?' (suggested)':''}`;
  item.append(heading);
  paragraph(block.steps,item);
  if(block.source?.url)renderDrillSource(block.source,item);
  items.append(item);
 }
 panel.append(items);
 const remember=document.createElement('button');
 remember.type='button';remember.className='text-button';remember.textContent='Add checked plan to practice memory';
 remember.onclick=()=>{
  if($('#practice-plan-dialog').open)$('#practice-plan-dialog').close();
  const details=`${result.focus} · ${request.players} players · ${court} · ${request.minutes} min available`;
  const drills=result.blocks.map(block=>`${block.minutes} min: ${block.name}. ${block.steps}${block.source?` Source: ${block.source.url}`:''}`);
  const schedule=result.blocks.every(block=>block.drill_id&&block.goal)?{
   goal:result.blocks[0].goal,players:request.players,court:request.court,minutes:request.minutes,
   blocks:result.blocks.map(block=>({drill_id:block.drill_id,minutes:block.minutes}))
  }:undefined;
  showPracticeMemory([details,...drills].join('\n'),schedule);
 };
 panel.append(remember);
}

$('#practice-plan-form').onsubmit=event=>{
 event.preventDefault();
 const description=$('#practice-description').value.trim();
 if(description.length<2){
  $('#practice-plan-result').textContent='Describe a specific practice situation.';
  $('#practice-description').focus();
  return;
 }
 const memory=readPracticeMemory();
 submitPracticePlan({
  description,players:$('#practice-players').valueAsNumber,
  court:$('#practice-court').value,minutes:$('#practice-minutes').valueAsNumber,
  previous_plan:memory.previous_plan||'',
  ...(memory.saved_schedule?{saved_schedule:memory.saved_schedule}:{})
 });
};

async function submitPracticePlan(request){
 const submit=$('#generate-practice-plan');
 if(submit.disabled)return;
 submit.disabled=true;
 const panel=$('#practice-plan-result');
 panel.textContent='Finding a training focus and checking available drills…';
 try{
  const res=await fetch('/practice-plan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
  const result=await res.json();
  if(!res.ok)throw new Error(result.error||'Could not check the plan. Review your inputs and try again.');
  renderPracticePlan(result,request);
 }catch(error){panel.textContent=error instanceof TypeError?'Could not reach AI Assistant Coach. Try again.':error.message;}
 finally{submit.disabled=false;}
}

const escapeHtml=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// Escape all model text first. Only create allowlisted links; never render model HTML.
function inline(s){return escapeHtml(s).replace(/\[([^\]]+)\]\(([^\s)]+)\)/g,(m,label,url)=>{
 const decoded=url.replace(/&amp;/g,'&');
 if(!/^https?:\/\//.test(decoded)&&!/^\/evidence\/[A-Za-z0-9_-]+$/.test(decoded))return label;
 return `<a href="${url}"${decoded.startsWith('/')?'':' target="_blank" rel="noopener noreferrer"'}>${label}</a>`;
}).replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');}
function markdown(text){let out='',list=false;for(const line of text.split('\n')){
 const item=/^(?:- |\d+\. )(.*)/.exec(line);
 if(item){if(!list){out+='<ul>';list=true;}out+='<li>'+inline(item[1])+'</li>';continue;}
 if(list){out+='</ul>';list=false;}
 const heading=/^(#{1,3}) (.*)/.exec(line);
 out+=heading?`<h${heading[1].length}>${inline(heading[2])}</h${heading[1].length}>`:line.trim()?'<p>'+inline(line)+'</p>':'';
 }return out+(list?'</ul>':'');}
function userMessage(text){const el=document.createElement('article');el.className='message';el.innerHTML='<div class="message-label">YOUR QUESTION</div><div class="user-message"></div>';el.lastElementChild.textContent=text;$('#conversation').append(el);}
let diagramSequence=0;
function renderTacticsDiagram(d,parent,citations=[]){
 if(!d||!Array.isArray(d.players)||!Array.isArray(d.motions))return;
 const citationById=new Map(citations.map(c=>[c.source_id,c]));
 const ns='http://www.w3.org/2000/svg',uid='court-diagram-'+(++diagramSequence);
 const svgNode=(tag,attrs={},text)=>{const e=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));if(text!==undefined)e.textContent=text;return e;};
 const point=(x,y)=>[30+Number(x)*5.4,20+Number(y)*5.04];
 const fig=document.createElement('figure');fig.className='tactics-diagram';
 const title=document.createElement('h3');title.textContent=d.title;fig.append(title);
 const badge=document.createElement('p');badge.className='diagram-badge';badge.textContent=d.kind==='proposed_adaptation'?'PROPOSED ADAPTATION · STATIC DIAGRAM':'CONCEPT ILLUSTRATION · STATIC DIAGRAM';fig.append(badge);
 const svg=svgNode('svg',{viewBox:'0 0 600 560',role:'img','aria-labelledby':uid+'-title '+uid+'-desc'});
 svg.append(svgNode('title',{id:uid+'-title'},d.title),svgNode('desc',{id:uid+'-desc'},d.caption+' '+d.disclaimer));
 const defs=svgNode('defs');
 for(const [key,color] of [['pass','#b56329'],['cut','#274d3a'],['screen','#274d3a']]){
  const m=svgNode('marker',{id:uid+'-'+key,viewBox:'0 0 12 12',refX:10,refY:6,markerWidth:7,markerHeight:7,orient:'auto',markerUnits:'strokeWidth'});
  m.append(svgNode('path',{d:key==='screen'?'M9 1V11':'M1 1L11 6L1 11',fill:'none',stroke:color,'stroke-width':2}));defs.append(m);
 }
 svg.append(defs,svgNode('rect',{x:0,y:0,width:600,height:560,rx:12,fill:'#f7f1e5'}));
 const court=svgNode('g',{fill:'none',stroke:'#9b9c86','stroke-width':1.5});
 for(const dpath of ['M30 524V20H570V524Z','M210 20V207H390V20','M210 207A90 90 0 0 0 390 207','M58 20V78C58 358 542 358 542 78V20','M255 50H345','M300 50V64','M230 524A70 70 0 0 1 370 524'])court.append(svgNode('path',{d:dpath}));
 court.append(svgNode('circle',{cx:300,cy:74,r:10}));svg.append(court);
 const positions=new Map(d.players.map(p=>[p.id,p]));
 d.motions.forEach((m,i)=>{
  const from=positions.get(m.start);if(!from)return;
  const a=point(from.x,from.y),b=point(m.end_x,m.end_y),dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);if(len<32)return;
  const endsAtPlayer=d.players.some(p=>Math.hypot(p.x-m.end_x,p.y-m.end_y)<3);
  const start=[a[0]+dx/len*19,a[1]+dy/len*19],end=[b[0]-dx/len*(endsAtPlayer?20:0),b[1]-dy/len*(endsAtPlayer?20:0)];
  svg.append(svgNode('path',{d:`M${start[0]} ${start[1]}L${end[0]} ${end[1]}`,fill:'none',stroke:m.kind==='pass'?'#b56329':'#274d3a','stroke-width':3,'stroke-dasharray':m.kind==='pass'?'8 6':'none','marker-end':`url(#${uid}-${m.kind})`}));
  svg.append(svgNode('text',{x:(start[0]+end[0])/2-dy/len*13,y:(start[1]+end[1])/2+dx/len*13,'text-anchor':'middle','dominant-baseline':'central',fill:'#26342b',stroke:'#f7f1e5','stroke-width':5,'paint-order':'stroke','font-family':'sans-serif','font-size':13,'font-weight':700},String.fromCharCode(65+i)));
 });
 for(const p of d.players){const [x,y]=point(p.x,p.y),off=p.id.startsWith('O');svg.append(svgNode('circle',{cx:x,cy:y,r:17,fill:off?'#e4ae58':'#f7f1e5',stroke:off?'#26342b':'#7a8076','stroke-width':2}));svg.append(svgNode('text',{x,y:y+1,'text-anchor':'middle','dominant-baseline':'central',fill:'#26342b','font-family':'sans-serif','font-size':off?15:12,'font-weight':700},off?p.id.slice(1):p.id));}
 fig.append(svg);
 const caption=document.createElement('figcaption');
 const description=document.createElement('p');description.textContent=d.caption;caption.append(description);
 const key=document.createElement('p');key.className='diagram-key';key.textContent='1–5: Offense · X1–X5: Defense · Dashed arrow: Pass · Solid arrow: Run · End bar: Screen';caption.append(key);
 const steps=document.createElement('ul');steps.className='diagram-steps';d.motions.forEach((m,i)=>{const li=document.createElement('li');li.textContent=String.fromCharCode(65+i)+'. '+m.label;steps.append(li);});caption.append(steps);
 const limit=document.createElement('p');limit.className='diagram-limit';limit.textContent=d.disclaimer;caption.append(limit);
 const sources=document.createElement('p');sources.className='diagram-sources';sources.append(document.createTextNode('Principles: '));for(const [i,sid] of (d.source_ids||[]).entries()){const a=document.createElement('a');const citation=citationById.get(sid);const href=citation?.evidence_url||'/evidence/'+encodeURIComponent(sid);if(!/^https:\/\//.test(href)&&!/^\/evidence\/[A-Za-z0-9_-]+$/.test(href))continue;a.href=href;if(href.startsWith('https://')){a.target='_blank';a.rel='noopener noreferrer';}a.textContent='['+(citation?.number||(i+1))+']';sources.append(a,document.createTextNode(' '));}caption.append(sources);
 fig.append(caption);parent.append(fig);
}

function answerMessage(data){const el=document.createElement('article');el.className='message report-entry';const label=document.createElement('div');label.className='message-label';
 const status=data.research?.status;
 const labels={clarification:'Clarify the question',welcome:'AI Assistant Coach'};
 label.textContent=labels[status]||'Research note';el.append(label);
 const report=document.createElement('div');report.className='report';const [body,sources]=String(data.response||'No response.').split('\n\n## Sources\n\n');report.innerHTML=markdown(body);el.append(report);
 if(data.research?.diagram){try{renderTacticsDiagram(data.research.diagram,el,data.research.citations||[]);}catch{console.warn('The optional diagram could not be rendered.');}}
 if(sources){const details=document.createElement('details');details.className='trace';const summary=document.createElement('summary');summary.textContent='Sources';const content=document.createElement('div');content.innerHTML=markdown(sources);details.append(summary,content);el.append(details);}
 if(data.research?.practice?.status==='checked'){
  const plan=document.createElement('section');
  plan.className='practice-plan-result';
  renderPracticePlan(data.research.practice,data.research.practice.resources,plan);
  el.append(plan);
 }
 if(data.research&&status!=='welcome'&&!data.research.practice){const meta=document.createElement('div');meta.className='report-meta';for(const t of [data.research.status,`${data.research.rounds||0} research rounds`,`${data.research.researchers||0} researchers`,`${data.research.citations?.length||0} citations`]){const span=document.createElement('span');span.textContent=t;meta.append(span);}el.append(meta);}
 if(data.tool_calls?.length){const details=document.createElement('details');details.className='trace';const summary=document.createElement('summary');summary.textContent=`Research trace · ${data.tool_calls.length} calls, including sub-agents`;details.append(summary);
 for(const trace of data.tool_calls){const row=document.createElement('div');row.className='trace-entry';const name=document.createElement('strong');name.textContent=trace.agent+' → '+trace.name;const pre=document.createElement('pre');pre.textContent=JSON.stringify({args:trace.args,result:trace.result},null,2);row.append(name,pre);details.append(row);}el.append(details);}
 if(data.research?.status==='complete'&&data.research?.answer_goal==='practical_advice'){
  const remember=document.createElement('button');
  remember.type='button';remember.className='text-button';remember.textContent='Add to practice memory';
  remember.onclick=()=>showPracticeMemory(body);
  el.append(remember);
 }
 $('#conversation').append(el);return el;}
function openDrawer(title){$('#drawer-title').textContent=title;$('#drawer-body').replaceChildren();if(!$('#drawer').open)$('#drawer').showModal();}
function paragraph(text,parent=$('#drawer-body')){const p=document.createElement('p');p.textContent=text;parent.append(p);return p;}
async function fetchJson(url){const r=await fetch(url);const data=await r.json();if(!r.ok)throw new Error(data.error||data.response||'Could not load data.');return data;}
document.addEventListener('click',async e=>{const a=e.target.closest('a[href^="/evidence/"]');if(!a)return;e.preventDefault();openDrawer('Loading evidence…');try{const d=await fetchJson(a.getAttribute('href'));$('#drawer-title').textContent=d.title;paragraph(d.locator||'');const source=document.createElement('a');source.href=d.url;source.target='_blank';source.rel='noopener noreferrer';source.textContent='Open original source ↗';$('#drawer-body').append(source);if(d.kind==='film_study')paragraph('This is an article excerpt. The app does not automatically analyze video.');const text=document.createElement('div');text.className='evidence-text';text.textContent=d.text;$('#drawer-body').append(text);}catch(err){paragraph(err.message);}});
$('#close-drawer').onclick=()=>$('#drawer').close();
$('#catalog-button').onclick=async()=>{openDrawer('Source index');try{const [c,m]=await Promise.all([fetchJson('/catalog'),fetchJson('/manifest')]);paragraph(`${m.acb_game_count} annotated ACB games · ${m.acb_action_count.toLocaleString()} actions · ${m.acb_aggregate_game_count} games in season aggregates · ${m.game_count} NBA games · ${m.passage_count} passages`);paragraph('Retrieved: '+m.retrieved_at);paragraph(c.scope);paragraph(c.web_search_available?'Web search is available for questions outside the source library.':'This deployment uses the source library. Web search is not configured.');for(const d of c.documents){const item=document.createElement('div');item.className='source-card';const a=document.createElement('a');a.textContent=d.title;a.href=d.url;a.target='_blank';a.rel='noopener noreferrer';const small=document.createElement('small');small.textContent=[d.kind,d.team,d.season].filter(Boolean).join(' · ');item.append(a,small);$('#drawer-body').append(item);}for(const limit of m.limitations)paragraph(limit);}catch(err){paragraph(err.message);}};
$('#context-button').onclick=()=>{if(sessionId&&typeof showContext==='function')showContext(sessionId);else{openDrawer('Agent contexts');paragraph('Start a research run to inspect the actual context supplied to each agent.');}};
async function submitQuestion(text){if(busy)return;busy=true;$('#intro').hidden=true;userMessage(text);$('#question').value='';$('#send').disabled=true;$('#progress').hidden=false;$('#activities').replaceChildren();controller=new AbortController();const start=Date.now();const timer=setInterval(()=>$('#elapsed').textContent=Math.floor((Date.now()-start)/1000)+'s',1000);let received=false;
 try{
 const practiceMemory=readPracticeMemory();
 const sendRequest=()=>fetch('/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
  message:text,session_id:sessionId,
  ...(Object.values(practiceMemory).some(Boolean)?{practice_memory:practiceMemory}:{})
 }),signal:controller.signal});let r=await sendRequest();
 if(r.status===404&&sessionId){sessionId=null;sessionStorage.removeItem('courtlab-session');$('#conversation').replaceChildren();answerMessage({response:'Your previous session expired. This request starts a new chat and can still use your saved practice memory.'});userMessage(text);r=await sendRequest();}
 if(!r.ok){const d=await r.json();throw new Error(d.response||'Request failed.');}
 const reader=r.body.getReader(),decoder=new TextDecoder();let buffer='';
 while(true){const {value,done}=await reader.read();buffer+=decoder.decode(value||new Uint8Array(),{stream:!done});let end;while((end=buffer.indexOf('\n\n'))>=0){const frame=buffer.slice(0,end);buffer=buffer.slice(end+2);const raw=frame.split('\n').find(x=>x.startsWith('data: '));if(!raw)continue;const event=JSON.parse(raw.slice(6));if(event.type==='start'){if(typeof resetContext==='function')resetContext();sessionId=event.session_id;sessionStorage.setItem('courtlab-session',sessionId);}else if(event.type==='activity'||event.type==='tool'){const line=document.createElement('div');const b=document.createElement('b');b.textContent=event.agent+' · ';line.append(b,document.createTextNode(event.type==='tool'?event.name:event.text));$('#activities').append(line);$('#activities').scrollTop=$('#activities').scrollHeight;}else if(event.type==='done'){received=true;answerMessage(event);if(event.status_code>=400)$('#question').value=text;}}
 if(done)break;}
 if(!received)throw new Error('The connection ended before a report arrived. Please retry.');
 }catch(err){$('#question').value=text;answerMessage({response:err.name==='AbortError'?'Research stopped.':err instanceof TypeError?'Cannot reach AI Assistant Coach. Check the server and retry. Your question has been kept in the input.':err.message});}
 finally{clearInterval(timer);busy=false;$('#send').disabled=false;$('#progress').hidden=true;$('#question').focus();}}
$('#question-form').onsubmit=e=>{e.preventDefault();const text=$('#question').value.trim();if(text)submitQuestion(text);};
$('#question').onkeydown=e=>{if(e.key!=='Enter'||e.shiftKey||e.isComposing||e.keyCode===229)return;e.preventDefault();if(!busy)$('#question-form').requestSubmit();};
for (const button of document.querySelectorAll('button[data-query]')) {
 button.onclick = () => {
  if (busy) return;
  const question = $('#question');
  question.value = button.dataset.query || button.textContent.trim();
  question.focus();
 };
}
$('#cancel').onclick=()=>controller?.abort();
$('#new-chat').onclick=()=>{if(busy)return;if(typeof resetContext==='function')resetContext();sessionId=null;sessionStorage.removeItem('courtlab-session');$('#conversation').replaceChildren();$('#intro').hidden=false;$('#question').value='';window.scrollTo({top:0,behavior:'smooth'});};
(async()=>{try{const m=await fetchJson('/manifest');$('#corpus-count').textContent=`${m.acb_game_count} ACB games · ${m.acb_action_count.toLocaleString()} labeled actions\n${m.acb_aggregate_game_count}-game season aggregates · WABC Levels 1–3\n${m.game_count} NBA games · ${m.passage_count} passages`;}catch{$('#corpus-count').textContent='Evidence library unavailable';}
 if(sessionId){try{const h=await fetchJson('/sessions/'+encodeURIComponent(sessionId));if(h.messages.length)$('#intro').hidden=true;for(const m of h.messages){if(m.role==='user')userMessage(m.content);else answerMessage({response:m.content,tool_calls:m.tool_calls,research:m.research});}}catch{sessionId=null;sessionStorage.removeItem('courtlab-session');}}})();
