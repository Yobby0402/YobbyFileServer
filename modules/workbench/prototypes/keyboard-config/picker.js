// Native modal, tied to the physical key and layer that opened it, never to an implicit current layer.
let pickerTarget=null, pickerCategory='keyboard';
function choice(id,kind,content,style='') {
  const action=catalog.get(id), selected=mappingAt(pickerTarget.id,pickerTarget.layer)===id;
  return `<button type="button" class="${kind}" data-choice="${safe(id)}" aria-label="${safe(action.label)}" title="${safe(action.label)}" aria-pressed="${selected}"${style?` style="${style}"`:''}>${content}</button>`;
}
function virtualKey(code,style='') {return choice('k:'+code,'vkey',safe(catalog.get('k:'+code).face),style);}
function keyRow(entries) {
  if (!entries.length) return '<div class="vrow"></div>';
  const cells=entries.map(parts);
  return `<div class="vrow" style="grid-template-columns:${cells.map(([,w])=>w+'fr').join(' ')}">${cells.map(([id])=>id?virtualKey(id):'<i aria-hidden="true"></i>').join('')}</div>`;
}
function keyboardPage() {
  const nums=numKeys.map(([id,x,y,w=1,h=1])=>virtualKey(id,`grid-area:${y} / ${x} / span ${h} / span ${w}`)).join('');
  const assigned=mappingAt(pickerTarget.id,pickerTarget.layer);
  return `<div class="zone-links" role="group" aria-label="跳到键区">${[['main','主键区'],['nav','导航区'],['num','数字区']].map(([id,s])=>`<button type="button" data-jump="${id}">${s}</button>`).join('')}</div>
    <div class="key-overflow"><div class="full-keyboard" role="group" aria-label="104 键全尺寸键盘">
      <div class="vzone" data-zone="main">${mainKeys.map(keyRow).join('')}</div>
      <div class="vzone" data-zone="nav">${navKeys.map(keyRow).join('')}</div>
      <div class="vzone" data-zone="num"><div class="num-stamp" aria-hidden="true">NUMPAD</div><div class="numpad">${nums}</div></div></div></div>
    <div class="extras"><details${extraKeys.some(k=>'k:'+k===assigned)?' open':''}><summary>F13–F24</summary><div class="extra-keys">${extraKeys.map(k=>virtualKey(k)).join('')}</div></details>
      <div class="special-keys">${keyboard.layers>1?choice('k:Fn','special','Fn 层切换'):''}${choice('none','special','未分配')}</div></div>`;
}
function groupPage(group) {
  return actionGroups[group].map(([name,items])=>`<section class="choice-group"><h3>${name}</h3><div class="tile-grid">${items.map(([id])=>{
    const code=group+':'+id, a=catalog.get(code);
    return choice(code,'tile',`${icon(a.icon,19)}<span><strong>${a.label}</strong>${group==='shortcut'?`<kbd>${a.face}</kbd>`:''}</span>`);
  }).join('')}</div></section>`).join('');
}
function paintPicker() {
  const dlg=document.getElementById('action-picker'), t=pickerTarget, name=keys.find(k=>k[1]===t.id)[0];
  dlg.innerHTML=`<header class="picker-head"><div><h2 id="picker-title">选择功能</h2><span id="picker-target">${safe(name)} · #${t.id}<i></i>${layerName(t.layer)}</span></div>
    <button type="button" data-close class="close-picker" aria-label="关闭功能选择">${icon('X',18)}</button></header>
    <div class="picker-tabs" role="tablist" aria-label="功能分类">${keyboard.actions.map(k=>`<button type="button" id="cat-${k}" data-cat="${k}" role="tab" aria-selected="${k===pickerCategory}" aria-controls="choices" tabindex="${k===pickerCategory?0:-1}">${icon(categories[k][1],16)}${categories[k][0]}</button>`).join('')}</div>
    <div id="choices" class="picker-body" role="tabpanel" aria-labelledby="cat-${pickerCategory}">${pickerCategory==='keyboard'?keyboardPage():groupPage(pickerCategory)}</div>`;
  // One Tab stop into the 104-key board; arrows navigate its spatial layout.
  const vk=[...dlg.querySelectorAll('.full-keyboard .vkey')]; vk.forEach(b=>b.tabIndex=-1);
  const first=vk.find(b=>b.getAttribute('aria-pressed')==='true') || vk[0]; if(first)first.tabIndex=0;
}
function openPicker(layer) {
  const dlg=document.getElementById('action-picker');pickerTarget={id:state.key,layer};pickerCategory=keyboard.actions[0];paintPicker();
  // Keep the tab strip stationary when switching to a shorter category.
  dlg.style.height='';dlg.showModal();dlg.style.height=dlg.offsetHeight+'px';dlg.querySelector('[aria-selected=true]').focus({preventScroll:true});
}
function finishPicker(id) {
  const target=pickerTarget; if(!target)return;
  if(id) {mappings.set(`${target.id}/${target.layer}`,id);state.layer=target.layer;}
  document.getElementById('action-picker').close();pickerTarget=null;
  if(id) {render();say(`${layerName(target.layer)}已设为${catalog.get(id).label}`);}
  root.querySelector(`[data-edit="${target.layer}"]`)?.focus({preventScroll:true});
}
function bindPicker() {
  const dlg=document.getElementById('action-picker');
  function switchTab(v) {pickerCategory=v;paintPicker();dlg.querySelector(`[data-cat="${v}"]`).focus({preventScroll:true});}
  dlg.addEventListener('cancel',e=>{e.preventDefault();finishPicker();});
  dlg.addEventListener('click',e=>{
    const b=e.target.closest('button');
    if(!b) {if(e.target===dlg){const r=dlg.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)finishPicker();}return;}
    if(b.hasAttribute('data-close')) finishPicker();
    else if(b.dataset.cat) switchTab(b.dataset.cat);
    else if(b.dataset.choice) finishPicker(b.dataset.choice);
    else if(b.dataset.jump){const sc=dlg.querySelector('.key-overflow'), zone=dlg.querySelector(`[data-zone="${b.dataset.jump}"]`);sc.scrollLeft+=zone.getBoundingClientRect().left-sc.getBoundingClientRect().left-6;}
  });
  dlg.addEventListener('keydown',e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
    const tab=e.target.closest('[data-cat]');
    if(tab && ['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) {e.preventDefault();switchTab(nextTab(keyboard.actions,pickerCategory,e.key));return;}
    const b=e.target.closest('.full-keyboard .vkey'); if(!b||!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))return;
    e.preventDefault();const horizontal=['ArrowLeft','ArrowRight'].includes(e.key), sign=['ArrowLeft','ArrowUp'].includes(e.key)?-1:1;
    const center=el=>{const r=el.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2];},[x,y]=center(b);
    let next=null,min=Infinity;
    for(const key of dlg.querySelectorAll('.full-keyboard .vkey')) {const [cx,cy]=center(key), along=(horizontal?cx-x:cy-y)*sign, across=Math.abs(horizontal?cy-y:cx-x);
      if(along>3 && along+across*4<min){min=along+across*4;next=key;}}
    if(next){b.tabIndex=-1;next.tabIndex=0;next.focus();}
  });
}
