const root=document.getElementById('app');
const say=text=>{document.getElementById('announce').textContent=text;};
root.innerHTML=`${glyphs}<header class="topbar"><div class="top-inner"><div class="brand"><i class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></i>YOBBOY</div><span class="top-rule"></span><span class="top-section">硬件工作台</span>
  <div class="top-tools"><span class="preview-flag" title="离线交互预览，刷新后还原">本地预览</span><button class="theme" type="button" data-do="theme"></button></div></div></header>
  <main id="main" tabindex="-1" class="workspace" aria-label="键盘配置"><section class="board panel" aria-labelledby="board-title">${boardMarkup()}</section>
  <section class="settings panel" aria-label="配置面板"></section></main><dialog id="action-picker" aria-labelledby="picker-title" aria-describedby="picker-target"></dialog>`;
const settings=root.querySelector('.settings');
function syncTheme() {
  document.documentElement.dataset.theme=state.lightTheme?'light':'dark';const b=root.querySelector('[data-do="theme"]');
  b.innerHTML=icon(state.lightTheme?'Moon':'Sun',17);b.title=state.lightTheme?'切换到深色主题':'切换到浅色主题';b.setAttribute('aria-label',b.title);
}
function render(focus) {settings.innerHTML=panelMarkup();syncBoard();syncSave();if(focus)root.querySelector(focus)?.focus({preventScroll:true});}
function selectTool(v) {state.module=v;render(`[data-do="module"][data-value="${v}"]`);}
function selectKey(id) {state.key=+id;state.module='map';render(`.cap[data-value="${id}"]`);if(state.zoom)panToKey();}
function nextTab(list,active,k) {return list[k==='Home'?0:k==='End'?list.length-1:(list.indexOf(active)+(k==='ArrowLeft'?-1:1)+list.length)%list.length];}
root.addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b||b.closest('dialog')||b.matches(':disabled'))return;
  const {do:cmd,value:v,set,edit}=b.dataset;
  if(edit!==undefined){openPicker(+edit);return;}
  if(set){draft(set,v);render(`[data-set="${set}"][data-value="${CSS.escape(v)}"]`);return;}
  switch(cmd){
    case 'theme':state.lightTheme=!state.lightTheme;syncTheme();break;
    case 'module':selectTool(v);break;
    case 'key':selectKey(v);break;
    case 'layer':state.layer=+v;render();say(`正在查看${layerName(state.layer)}`);break;
    case 'zoom':state.zoom=!state.zoom;syncBoard();panToKey();break;
    case 'discard':case 'apply':finishDraft(cmd==='apply');render(`[data-do="module"][data-value="${state.module}"]`);say(cmd==='apply'?'已应用到本页预览':'已撤销待应用更改');break;
  }
});
root.addEventListener('change',e=>{
  const el=e.target, f=el.dataset.field;if(!f||f==='brightness')return;
  draft(f,el.type==='checkbox'?el.checked:el.value);render(`[data-field="${f}"]`);
});
root.addEventListener('input',e=>{
  const el=e.target;if(el.dataset.field!=='brightness')return;
  draft('brightness',el.valueAsNumber);const text=el.value+'%';root.querySelector('#brightness-value').value=text;el.setAttribute('aria-valuetext',text);paintLight();syncSave();
});
root.addEventListener('keydown',e=>{
  if(pickerTarget||e.defaultPrevented||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
  if(e.target.closest('.cap') && ['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();selectKey(neighbor(e.key));return;}
  if(e.target.closest('[data-do="module"]') && ['Home','End','ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();selectTool(nextTab(keyboard.modules,state.module,e.key));}
});
bindPicker();syncTheme();render();
