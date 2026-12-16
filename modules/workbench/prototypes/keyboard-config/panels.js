function options(list,value) {return list.map(x=>`<option${x===value?' selected':''}>${safe(x)}</option>`).join('');}
function setButton(field,value,content,title) {
  return `<button type="button" data-set="${field}" data-value="${safe(value)}" aria-pressed="${current(field)===value}" aria-label="${safe(title)}">${content}</button>`;
}
function mappingForm() {
  const [physical,id]=selectedKey(), active=catalog.get(mappingAt(id,state.layer));
  const cards=Array.from({length:keyboard.layers},(_,layer)=>{
    const code=mappingAt(id,layer), action=catalog.get(code), title=layer===0?'基础功能':'Fn 层功能';
    return `<button class="layer-card${code==='none'?' empty':''}" type="button" data-edit="${layer}" aria-haspopup="dialog" aria-controls="action-picker" aria-label="更换${title}，当前：${safe(action.label)}">
      <span class="card-top"><span>${title}</span><span class="change">更换 ${icon('Pencil',13)}</span></span>
      <span class="assignment">${icon(action.icon,19)}<strong>${safe(action.label)}</strong>${code.startsWith('shortcut:')?`<kbd>${safe(action.face)}</kbd>`:''}</span></button>`;
  }).join('');
  return `<div class="map-form${keyboard.layers===1?' single':''}"><div class="key-read"><div class="sample-key" aria-hidden="true">${safe(physical)}</div>
    <div><span class="read-label">当前功能 · ${layerName(state.layer)}</span><strong class="read-value">${safe(active.label)}</strong><span class="key-number">键号 <b>#${id}</b></span></div></div>${cards}</div>`;
}
function lightingForm() {
  const rainbow = current('effect') === '彩虹';
  return `<div class="form-grid light-form">
    <fieldset class="field"><legend class="field-label">整板灯效</legend><div class="effect-choices">${effects.map(v => setButton('effect',v,v,v)).join('')}</div></fieldset>
    <div class="field"><label for="brightness" class="field-label">亮度 <output for="brightness" id="brightness-value">${current('brightness')}%</output></label>
      <input id="brightness" data-field="brightness" type="range" min="0" max="100" value="${current('brightness')}" aria-valuetext="${current('brightness')}%"></div>
    <fieldset class="field"${rainbow ? ' disabled' : ''}><legend class="field-label">灯色 <span>${rainbow ? '· 彩虹自动配色' : '· '+current('color')}</span></legend>
      <div class="swatches">${Object.entries(colors).map(([name,hex]) => setButton('color',name,`<i style="--swatch:${hex}">${name === current('color') && !rainbow ? icon('Check',13) : ''}</i>`,`灯色：${name}`)).join('')}</div></fieldset></div>`;
}
function advancedForm() {
  const toggle = (f,title,desc) => `<label class="toggle-field"><span><strong>${title}</strong><small id="hint-${f}">${desc}</small></span><input type="checkbox" role="switch" data-field="${f}" aria-label="${title}" aria-describedby="hint-${f}"${current(f) ? ' checked' : ''}></label>`;
  return `<div class="form-grid adv-form">
    ${toggle('socd','后按方向优先（SOCD）','W/S 或 A/D 同时按住时，采用后按的方向。')}
    ${toggle('reverseTap','反向点按辅助','松开 WASD 方向键后，短按一次反方向键。')}
    <div class="field"><label for="mode" class="field-label">默认电源模式</label><select id="mode" data-field="mode">${options(powerModes,current('mode'))}</select></div></div>`;
}
function panelMarkup() {
  const active=state.module, forms={map:mappingForm,light:lightingForm,advanced:advancedForm};
  const tabs=keyboard.modules.map(k=>`<button type="button" id="tool-${k}" role="tab" aria-selected="${k===active}" aria-controls="tool-body" tabindex="${k===active?0:-1}" data-do="module" data-value="${k}">${icon(modules[k].icon,16)}${modules[k].label}</button>`).join('');
  return `<div class="tool-tabs" role="tablist" aria-label="配置分类">${tabs}</div><div id="tool-body" role="tabpanel" aria-labelledby="tool-${active}">${forms[active]()}</div>${active==='map' ? '' :
    `<footer class="save-row" hidden><span class="save-state"></span><button type="button" data-do="discard">撤销</button><button type="button" data-do="apply">应用到预览</button></footer>`}`;
}
function syncSave() {
  const footer=root.querySelector('.save-row');if(!footer)return;
  const n=Object.keys(edits).length;footer.hidden=n===0;footer.querySelector('.save-state').textContent=`${n} 项待应用`;
}
