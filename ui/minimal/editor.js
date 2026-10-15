import {api,element,button,time} from './api.js';
import {Player} from './player.js';
import {renderTranscript} from './transcript.js';
import {reviewForm} from './automatic-review.js';
import {setupProductivity} from './productivity.js';
const $=id=>document.getElementById(id), jobId=new URLSearchParams(location.search).get('job_id');
const base=`/api/jobs/${encodeURIComponent(jobId||'')}`;
const classNames={retake:'reinícios',false_start:'tentativas abandonadas',correction:'autocorreções',adaptive_silence:'pausas',contextual_restart:'reinícios contextuais'};
const player=new Player($('video'),$('seek'),$('clock'));
let current=null,busy=false,polling=false,editorial=null,editorialSignature='',automaticSignature='',mediaIdentity='';
let deliveryIdentity='',deliveryCurrent=false;
let deliveryReport=null,deliveryCutSignature='',prolixityData=null;
function message(text){$('message').textContent=text;}
const productivity=setupProductivity($('productivity'),base,()=>current,message);
$('productivity-panel').addEventListener('toggle',()=>{if($('productivity-panel').open)action(()=>productivity.refresh());});
function enable(){const ready=!!current&&!busy;for(const id of ['undo','export','mode','restore','protect','copy-prompt','import','assist'])$(id).disabled=!ready;$('range').querySelector('button').disabled=!ready;}
async function edit(data){if(!current||busy)return;busy=true;enable();try{current=await api(base+'/edit','POST',{expected_revision:current.edit.revision,...data});render();message('Edição salva.');await loadExports();}catch(error){if(error.status===409){current=await api(base+'/edit');render();}message(error.message);}finally{busy=false;enable();}}
function review(start,end){$('delivery-video').pause();$('mode').textContent='Voltar ao rough cut';return player.context(start,end);}
async function audition(id){$('delivery-video').pause();const value=await api(base+'/audition?suggestion_id='+encodeURIComponent(id));$('mode').textContent='Voltar ao rough cut';await player.audition(value.timeline,value.start,value.end);}
async function watchJoin(seconds){if(!deliveryCurrent)throw new Error('Exporte a edição atual para conferir esta emenda no MP4.');$('video').pause();$('delivery').scrollIntoView({block:'center'});$('delivery-video').currentTime=Math.max(0,seconds-2);try{await $('delivery-video').play();}catch(error){if(error.name!=='AbortError')throw error;}}
$('video').addEventListener('play',()=>$('delivery-video').pause());
$('delivery-video').addEventListener('play',()=>$('video').pause());
$('delivery-cuts').onclick=()=>{const details=$('delivery-review');details.open=true;details.scrollIntoView({block:'start'});};
$('delivery-original').onclick=()=>{$('delivery-video').pause();player.setVirtual(false);$('mode').textContent='Rough cut virtual';$('video').scrollIntoView({block:'center'});};
async function loadAutomatic(){
  const value=await api(base+'/automatic');$('automatic-panel').hidden=value.state==='not_requested'&&!current;
  deliveryReport=value.report||null;renderDeliveryCuts();
  const names={queued:'Na fila',preparing:'Preparando gravação',analyzing:'Analisando cortes e ritmo',analyzing_takes:'Analisando tomadas e contexto',validating:'Validando cortes',checking_sequence:'Conferindo a sequência editada',exporting:'Exportando MP4 + legendas',complete:'Edição automática concluída',failed:'Edição interrompida',interrupted:'Edição interrompida'};
  $('automatic-status').textContent=`${value.options?.mode==='evaluation'?'Edição experimental · ':''}${names[value.state]||value.state}${value.error?' · '+value.error:''}`;
  if(value.state==='complete'&&value.options?.send_text&&value.report?.editorial_delivery==='local_cleanup')$('automatic-status').textContent+=' · Assistência editorial indisponível; limpeza local concluída.';
  if(value.state==='analyzing_takes'&&Number.isFinite(value.analyzed_groups))$('automatic-status').textContent+=` · ${value.analyzed_groups}/${value.total_groups} grupos`;
  if(value.state==='checking_sequence'&&Number.isFinite(value.checked_joins))$('automatic-status').textContent+=` · ${value.checked_joins}/${value.total_joins} emendas`;
  $('automatic-retry').hidden=!['failed','interrupted','complete'].includes(value.state);
  $('automatic-retry').textContent=value.state==='complete'?'Reavaliar e exportar esta edição':'Retomar edição automática';
  const signature=JSON.stringify([value.state,value.report,value.stale,value.acceptance]);if(signature===automaticSignature)return;automaticSignature=signature;
  if(value.options?.mode==='evaluation'&&value.state==='complete')$('exports').closest('details').open=true;
  if(value.report){$('automatic-report').textContent=`${value.report.message||''} ${value.report.applied} cortes na edição · ${value.report.uncertain} trechos preservados para revisão · ${time(value.report.removed_seconds)} removidos. ${value.stale?'Relatório de uma revisão anterior.':'Avaliação humana: '+value.acceptance.reviewed+'/5. Cortes liberados por padrão: '+(value.acceptance.enabled_classes?.map(k=>classNames[k]||k).join(', ')||'nenhum')+'.'}`;
    $('context-reasons').replaceChildren();
    const ctx=value.report.contextual;
    if(ctx){$('context-reasons').append(element('p',ctx.failure_reason||`${ctx.processed_groups||0}/${ctx.total_groups||0} grupos analisados · ${value.report.contextual_applied||0} reinícios contextuais aplicados.`));
      for(const item of ctx.rejected||[]){const row=element('div',undefined,'item');const group=(ctx.groups||[]).find(g=>g.id===item.group_id);row.append(element('p',`${group?time(group.start)+' → '+time(group.end)+' · ':''}${item.reason}`));if(group)row.append(button('Ouvir trecho preservado',()=>review(group.start,group.end)));$('context-reasons').append(row);}
    }
    if(!value.stale&&value.state==='complete')reviewForm($('human-review'),value.report,async data=>{try{await api(base+'/automatic/review','POST',{expected_revision:value.report.revision,...data});automaticSignature='';await loadAutomatic();message('Avaliação registrada.');}catch(error){message(error.message);}},review,audition,watchJoin);
    else $('human-review').replaceChildren();
  }
}
$('automatic-retry').onclick=()=>action(async()=>{const revision=current?.edit.revision??0;await api(base+'/automatic','POST',{expected_revision:revision});await refresh();});
$('evaluation-create').onclick=()=>action(async()=>{if(!current)return;$('evaluation-create').disabled=true;try{const child=await api(base+'/automatic/evaluation','POST',{expected_revision:current.edit.revision,send_text:$('evaluation-consent').checked});location.href='/editor.html?job_id='+encodeURIComponent(child.job_id);}finally{$('evaluation-create').disabled=false;}});
function contentState(item){return {removed:'Removido da edição',partially_removed:'Parcialmente removido',kept:'Mantido'}[item.content_state]||'';}
function renderDeliveryCuts(){
  if(!current||!deliveryReport)return;
  const signature=JSON.stringify([deliveryReport.applied_cuts,current.timeline.cuts,deliveryCurrent]);if(signature===deliveryCutSignature)return;deliveryCutSignature=signature;
  $('delivery-cut-list').replaceChildren();
  for(const cut of deliveryReport.applied_cuts||[]){
    const remaining=current.timeline.cuts.reduce((sum,[a,b])=>sum+Math.max(0,Math.min(b,cut.end)-Math.max(a,cut.start)),0);
    const row=element('div',undefined,'item');row.append(element('p',`${time(cut.start)} no original · ${remaining<1e-7?'Restaurado':remaining<cut.end-cut.start-1e-7?'Parcialmente restaurado':'Aplicado'} · ${cut.reason}`));
    const watch=button('Ver emenda no MP4',()=>watchJoin(cut.join_output_seconds));watch.disabled=!deliveryCurrent||!Number.isFinite(cut.join_output_seconds);
    const restore=button('Restaurar este corte',()=>edit({action:'restore',start:cut.start,end:cut.end}));restore.disabled=remaining<1e-7;
    row.append(watch,button('Ouvir original',()=>review(cut.start,cut.end)),restore);$('delivery-cut-list').append(row);
  }
  if(!(deliveryReport.applied_cuts||[]).length)$('delivery-cut-list').append(element('p','Nenhum corte automático aplicado nesta versão.'));
}
function render(){player.setTimeline(current.timeline);$('duration').textContent=`Raw ${time(current.timeline.source_duration)} · virtual ${time(current.timeline.duration)} · revisão ${current.edit.revision}`;
  renderTranscript($('transcript'),current.transcript.segments,current.timeline,$('search').value,review,(action,start,end)=>edit({action,start,end}));
  $('cut-count').textContent=`(${current.suggestions.length})`;$('cuts').replaceChildren();
  for(const s of current.suggestions){const row=element('div',undefined,'item');const applied=current.edit.cuts.some(c=>c.suggestion_id===s.id);row.append(element('span',applied?'Aplicado':s.auto?'Automático restaurado':'Revisar','badge'),element('p',`${time(s.start)} → ${time(s.end)} · ${s.reason}`));const controls=element('div',undefined,'toolbar');controls.append(button('Ouvir com contexto',()=>review(s.start,s.end)),button('Aplicar corte',()=>edit({action:'cut',suggestion_id:s.id})),button('Restaurar',()=>edit({action:'restore',suggestion_id:s.id})),button('Proteger',()=>edit({action:'protect',suggestion_id:s.id})));row.append(controls);$('cuts').append(row);}
  if(!current.suggestions.length)$('cuts').append(element('p','Nenhuma sugestão mecânica. Cortes manuais continuam disponíveis.'));
  $('markers').replaceChildren();for(const marker of current.markers){const row=element('div',undefined,'item');row.append(element('p',`Raw ${time(marker.source_time)} · virtual ${time(marker.output_time)} · ${marker.label}`),button('Ouvir',()=>review(marker.source_time,marker.source_time+1)),button('Excluir',()=>edit({action:'delete_marker',marker_id:marker.id})));$('markers').append(row);}
  $('download-prompt').href=base+'/editorial/prompt';enable();renderProlixity();
}
async function loadExports(){const values=await api(base+'/exports');
  const completed=values.find(item=>item.state==='complete'&&item.status==='current');deliveryCurrent=!!completed;
  if(completed){$('delivery').hidden=false;$('delivery-status').textContent=`${completed.mode==='evaluation'?'Edição experimental · ':''}MP4 exportado com áudio e microfades. ${deliveryReport?.editorial_delivery==='local_cleanup'&&deliveryReport?.provider==='unavailable_or_invalid'?'Limpeza local: assistência editorial indisponível. ':''}A naturalidade ainda depende de avaliação.`;if(deliveryIdentity!==completed.render_id){deliveryIdentity=completed.render_id;$('delivery-video').src=base+`/exports/${completed.render_id}/video.mp4`;}}
  else if(deliveryIdentity){$('delivery-status').textContent='A edição mudou. O vídeo abaixo é a versão anterior; use Exportar MP4 + SRT para assistir aos seus ajustes.';}
  renderDeliveryCuts();$('exports').replaceChildren();for(const item of values){const row=element('div',undefined,'item');row.append(element('p',`${item.mode==='evaluation'?'Edição experimental · ':''}${item.status} · ${item.render_id?.slice(0,8)||item.filename} · ${item.error||''}`));if(item.state==='complete'&&item.status!=='missing'){const play=element('a','Assistir MP4 exportado');play.href=base+`/exports/${item.render_id}/video.mp4`;play.target='_blank';play.rel='noopener';row.append(play,document.createTextNode('   '));for(const file of ['video.mp4','subtitles.srt']){const link=element('a',file==='video.mp4'?'Baixar MP4':'Baixar SRT');link.href=base+`/exports/${item.render_id}/${file}`;link.download=file;row.append(link,document.createTextNode('   '));}}else if(item.state==='historical'){const link=element('a','Baixar histórico · compatibilidade desconhecida');link.href=base+'/historical/'+encodeURIComponent(item.filename);row.append(link);}$('exports').append(row);}}
async function refresh(){if(polling)return;polling=true;try{const info=await api(base);$('name').textContent=info.name;$('status').textContent=`${info.stage} ${info.error?'· '+info.error:''}${info.source_error?' · '+info.source_error:''}`;$('retry').hidden=!['failed','interrupted','created'].includes(info.state);$('migrate').hidden=!info.legacy;
    $('evaluation-create').hidden=info.state!=='ready'||info.legacy||info.editing_mode==='evaluation';
    $('evaluation-parent').hidden=!info.evaluation_parent;if(info.evaluation_parent)$('evaluation-parent').href='/editor.html?job_id='+encodeURIComponent(info.evaluation_parent.job_id);
    if(info.preview&&mediaIdentity!==info.preview.identity){mediaIdentity=info.preview.identity;$('video').src=base+'/media?preview='+encodeURIComponent(mediaIdentity);}
    if(!info.legacy)await loadAutomatic();
    await loadExports();if(info.state==='ready'){const data=await api(base+'/edit');if(!current||(!busy&&(current.edit.revision!==data.edit.revision||JSON.stringify(current.suggestions)!==JSON.stringify(data.suggestions)))){const first=!current;current=data;render();if(first){player.setVirtual(true);$('mode').textContent='Ver original';if($('prolixity-panel').open)action(loadProlixity);}}if($('editorial-panel').open)await loadEditorial();}
    if(current&&$('productivity-panel').open)await productivity.refresh();
  }catch(error){message(error.message);}finally{polling=false;}}
async function action(callback){try{await callback();}catch(error){message(error.message);}}
function mark(){if(current)return edit({action:'marker',source_time:$('video').currentTime,label:'Marcador'});message('Marcadores ficam disponíveis após preparar o vídeo.');}
$('mark').onclick=mark;
document.addEventListener('keydown',event=>{
  if(['INPUT','TEXTAREA','SELECT'].includes(event.target.tagName))return;
  const key=event.key.toLowerCase();
  const v=$('delivery')&&!$('delivery').hidden&&!$('delivery-video').paused?$('delivery-video'):$('video');
  if(event.code==='Space'||key===' '){
    event.preventDefault();
    if(v.paused)v.play();else v.pause();
  }else if(key==='m'){
    event.preventDefault();mark();
  }else if((event.ctrlKey||event.metaKey)&&key==='z'){
    event.preventDefault();if(!busy&&current)edit({action:'undo'});
  }else if(key==='j'||key==='arrowleft'){
    event.preventDefault();v.currentTime=Math.max(0,v.currentTime-2);
  }else if(key==='l'||key==='arrowright'){
    event.preventDefault();v.currentTime=Math.min(v.duration||v.currentTime+2,v.currentTime+2);
  }else if(key==='k'){
    event.preventDefault();
    if(v.paused)v.play();else v.pause();
  }
});
$('mode').onclick=()=>{player.setVirtual($('mode').textContent==='Voltar ao rough cut'||!player.virtual);$('mode').textContent=player.virtual?'Ver original':'Rough cut virtual';};
$('undo').onclick=()=>edit({action:'undo'});$('search').oninput=()=>current&&render();
function range(action){return edit({action,start:Number($('start').value),end:Number($('end').value)});}
$('range').onsubmit=event=>{event.preventDefault();range('cut');};$('restore').onclick=()=>range('restore');$('protect').onclick=()=>range('protect');
$('retry').onclick=()=>action(async()=>{await api(base+'/prepare','POST');await refresh();});$('migrate').onclick=()=>action(async()=>{$('migrate').disabled=true;message('Verificando a origem e preservando decisões humanas…');try{await api(base+'/migrate','POST');await refresh();message('Migração concluída. Cortes automáticos antigos precisam de revisão.');}finally{$('migrate').disabled=false;}});
$('export').onclick=()=>action(async()=>{const result=await api(base+'/exports','POST',{expected_revision:current.edit.revision});message(`Exportação ${result.render_id.slice(0,8)} na fila.`);await loadExports();});
$('copy-prompt').onclick=()=>action(async()=>{const text=await api(base+'/editorial/prompt');$('prompt').hidden=false;$('prompt').value=text;try{await navigator.clipboard.writeText(text);message('Prompt copiado.');}catch{$('prompt').select();message('Selecione e copie o prompt abaixo.');}});
$('import').onclick=()=>action(async()=>{await api(base+'/editorial/import','POST',{expected_revision:editorial?.brief?.revision??-1,result:JSON.parse($('response').value)});await loadEditorial();message('Briefing importado; nenhuma decisão de corte foi alterada.');});
$('assist').onclick=()=>action(async()=>{if(!$('consent').checked)throw new Error('Autorize explicitamente o envio de texto.');await api(base+'/editorial/assist','POST',{send_text:true,task:$('task').value});await loadEditorial();});
$('editorial-panel').addEventListener('toggle',()=>{if($('editorial-panel').open&&current)action(loadEditorial);});
async function loadEditorial(){editorial=await api(base+'/editorial');const signature=JSON.stringify(editorial);if(signature===editorialSignature)return;editorialSignature=signature;const brief=editorial.brief;$('editorial-status').textContent=editorial.assistance.error||`Assistência: ${editorial.assistance.state}. ${brief?'Briefing '+brief.origin:'Sem briefing semântico; '+editorial.local_signals.length+' sinais locais para verificar.'}`;$('brief').replaceChildren();for(const note of editorial.retakes||[])$('brief').append(element('p',`Retake ${note.suggestion_id}: ${note.reason}`));if(!brief)return;
  $('brief').append(element('h3','Briefing'),element('p',brief.thesis),element('p',brief.summary));
  for(const chapter of brief.chapters)$('brief').append(element('p',`${chapter.title} · ${chapter.segment_ids.join(', ')} · ${contentState(chapter)}`));
  for(const field of ['suggestions','risks'])for(const item of brief[field]){const row=element('div',undefined,'item');row.append(element('p',`${item.reason} · ${item.segment_ids.join(', ')} · ${contentState(item)}`));const segments=current.transcript.segments.filter(s=>item.segment_ids.includes(s.id));if(segments.length){for(const segment of segments)row.append(button('Ouvir '+segment.id,()=>review(segment.start,segment.end)));if(field==='suggestions')row.append(button('Cortar após minha revisão',()=>edit({action:'cut',segment_ids:item.segment_ids})));}$('brief').append(row);}
  $('brief').append(element('h3','Ideias de títulos — revise contra o conteúdo mantido'));for(const title of brief.titles)$('brief').append(element('p',title));
  if(brief.titles_stale)$('brief').append(element('p','Compatibilidade dos títulos com a timeline atual não confirmada; revise ou gere novamente.'));
  $('brief').append(element('h3','Claims'));for(const claim of brief.claims){const row=element('div',undefined,'item');row.append(element('p',`${claim.status} · ${claim.text} · ${contentState(claim)}`),element('p',`Trecho: ${claim.quote}`));const references=current.transcript.segments.filter(s=>claim.segment_ids.includes(s.id));if(references.length)row.append(button('Ouvir referência',()=>review(references[0].start,references.at(-1).end)));const search=element('a','Pesquisar fonte');search.href='https://www.google.com/search?q='+encodeURIComponent(claim.text);search.target='_blank';search.rel='noopener noreferrer';row.append(search);
    const url=element('input');url.placeholder='URL da fonte';url.setAttribute('aria-label','URL da fonte '+claim.id);const excerpt=element('textarea');excerpt.placeholder='Trecho da evidência (manual)';excerpt.setAttribute('aria-label','Evidência '+claim.id);const select=element('select');select.setAttribute('aria-label','Estado '+claim.id);for(const status of ['NEEDS_VERIFICATION','SUPPORTED','CONTRADICTED','INCONCLUSIVE','NOT_CHECKABLE']){const option=element('option',status);option.value=status;select.append(option);}select.value=claim.status;const label=element('label','Confirmei a relação entre fonte e claim ');const confirm=element('input');confirm.type='checkbox';label.append(confirm);row.append(url,excerpt,select,label,button('Registrar evidência',async()=>{await api(base+'/editorial/evidence','POST',{expected_revision:brief.revision,claim_id:claim.id,status:select.value,url:url.value,excerpt:excerpt.value,human_confirmed:confirm.checked});await loadEditorial();}));for(const evidence of claim.evidence)row.append(element('p',`${evidence.origin}: ${evidence.url} · ${evidence.excerpt}`));$('brief').append(row);}
}
async function loadProlixity(){
  if(!current)return;
  $('prolixity-status').textContent='Analisando roteiro e ritmo...';
  try{
    const data=await api(base+'/editorial/anti-prolixity');
    prolixityData=data.issues||[];
    $('prolixity-badge').textContent=prolixityData.length?`(${prolixityData.length} alertas)`:'(0 alertas)';
    $('prolixity-status').textContent=prolixityData.length?`${prolixityData.length} trechos prolixos identificados`:'Ritmo excelente! Nenhum trecho prolixo detectado.';
    renderProlixity();
  }catch(err){$('prolixity-status').textContent='Erro ao analisar: '+err.message;}
}
function renderProlixity(){
  if(!current||!$('prolixity-list'))return;
  $('prolixity-list').replaceChildren();
  if(!prolixityData||!prolixityData.length){
    $('prolixity-list').append(element('p',prolixityData===null?'Clique em "Analisar Ritmo & Roteiro" para verificar trechos arrastados.':'Nenhum trecho prolixo detectado. O roteiro está conciso e direto.'));
    return;
  }
  for(const issue of prolixityData){
    const row=element('div',undefined,'item');
    const dur=issue.end-issue.start;
    const cutOverlap=current.timeline.cuts.reduce((sum,[a,b])=>sum+Math.max(0,Math.min(b,issue.end)-Math.max(a,issue.start)),0);
    const isCut=dur>0&&cutOverlap>=dur*0.85;
    const badge=element('span',isCut?'Cortado':`~${issue.saved_seconds}s de gordura`,'badge');
    badge.style.background=isCut?'#244b2d':'#592828';
    badge.style.color=isCut?'#98f3ac':'#ffb5b5';
    badge.style.fontWeight='600';
    badge.style.marginRight='8px';

    const headerRow=element('div',undefined,'toolbar');
    headerRow.append(badge,element('h3',issue.title));
    row.append(
      headerRow,
      element('p',`${time(issue.start)} → ${time(issue.end)} · Economia estimada: ~${issue.saved_seconds}s`),
      element('p',issue.issue),
      element('p',`💡 Recomendação: ${issue.recommendation}`),
      element('p',`« ${issue.preview_quote} »`)
    );
    const toolbar=element('div',undefined,'toolbar');
    toolbar.append(button('▶ Ouvir trecho',()=>review(issue.start,issue.end)));
    if(isCut){
      toolbar.append(button('↩ Restaurar trecho',()=>edit({action:'restore',start:issue.start,end:issue.end})));
    }else{
      toolbar.append(button('✂ Cortar trecho prolixo',()=>edit({action:'cut',start:issue.start,end:issue.end})));
    }
    row.append(toolbar);
    $('prolixity-list').append(row);
  }
}
$('analyze-prolixity').onclick=()=>action(loadProlixity);
$('prolixity-panel').addEventListener('toggle',()=>{if($('prolixity-panel').open&&!prolixityData&&current)action(loadProlixity);});
api('/api/editorial/settings').then(settings=>{$('evaluation-consent').checked=settings.enabled&&settings.text_consent;}).catch(()=>{});
if(!jobId){message('Abra um job pela filmoteca.');}else{$('video').src=base+'/media';refresh();setInterval(refresh,1200);}
