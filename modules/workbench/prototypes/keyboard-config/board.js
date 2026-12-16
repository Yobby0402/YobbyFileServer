// The physical keyboard stays mounted while tools or assignments are changed.
function boardMarkup() {
  const layers = Array.from({length:keyboard.layers}, (_,i) => `<button type="button" data-do="layer" data-value="${i}">${layerName(i)}</button>`).join('');
  const rows = keyboard.rows.map(row => `<div class="keyrow" style="grid-template-columns:${row.map(k => (k[2]||1)+'fr').join(' ')}">${row.map(([name,id],i) =>
    `<button class="cap${name.length>1?' wide-label':''}" type="button" data-do="key" data-value="${id}" style="--hue:${Math.round(185+i*265/row.length)};--delay:${(-i*.14).toFixed(2)}s"><span>${safe(name)}</span><small aria-hidden="true"></small></button>`).join('')}</div>`).join('');
  return `<header class="section-head"><h1 id="board-title">${icon('Keyboard',20)}${safe(keyboard.name)}</h1><div class="board-tools">
    ${gridSample ? '' : '<button class="zoom-btn" type="button" data-do="zoom" aria-pressed="false">放大键盘</button>'}
    ${keyboard.layers>1 ? `<div class="segments" role="group" aria-label="键盘显示层">${layers}</div>` : ''}</div></header>
    <div class="plot"><div class="board-scroll" role="group" aria-label="物理键盘"><div class="hardware${gridSample?' mini':''}">
      <i class="bolt tl"></i><i class="bolt tr"></i><i class="bolt bl"></i><i class="bolt br"></i>${rows}
      <div class="engraving" aria-hidden="true"><i></i> YOBBOY <i></i></div></div></div></div>`;
}
function syncBoard() {
  const shell=root.querySelector('.hardware'); shell.dataset.tool=state.module; shell.classList.toggle('zoomed',state.zoom);
  const zoom=root.querySelector('[data-do="zoom"]');
  if (zoom) {zoom.setAttribute('aria-pressed',String(state.zoom));zoom.textContent=state.zoom?'适合宽度':'放大键盘';}
  root.querySelectorAll('[data-do="layer"]').forEach(b => b.setAttribute('aria-pressed',String(+b.dataset.value===state.layer)));
  const caps=root.querySelectorAll('.cap');
  keys.forEach(([physical,id],i) => {
    const cap=caps[i], assignment=mappingAt(id,state.layer), action=catalog.get(assignment), selected=id===state.key;
    cap.classList.toggle('selected',selected);cap.tabIndex=selected ? 0 : -1; cap.setAttribute('aria-pressed',String(selected));
    cap.setAttribute('aria-label',`物理键 ${physical}，键号 ${id}，${layerName(state.layer)}：${action.label}`);
    cap.title=`${physical} · #${id} → ${action.label}`;
    cap.querySelector('small').textContent=assignment===physicalAction(id) ? '' : action.face;
  });
  paintLight();
}
function paintLight() {
  const shell=root.querySelector('.hardware');
  shell.dataset.effect=({'常亮':'steady','波浪':'wave','彩虹':'rainbow'})[current('effect')];
  shell.style.setProperty('--lamp',colors[current('color')]);shell.style.setProperty('--intensity',current('brightness')/100);
}
function panToKey() {
  const cap = root.querySelector('.cap.selected'), scroller = root.querySelector('.board-scroll');
  if (scroller.scrollWidth <= scroller.clientWidth) return;
  const box = scroller.getBoundingClientRect(), key = cap.getBoundingClientRect();
  if (key.left < box.left || key.right > box.right) scroller.scrollLeft += key.left-box.left-(scroller.clientWidth-key.width)/2;
}
// Roving focus: the matrix uses just one Tab stop and arrow keys follow the physical rows.
function neighbor(direction) {
  const rows = keyboard.rows, r = rows.findIndex(row => row.some(k => k[1] === state.key));
  const c = rows[r].findIndex(k => k[1] === state.key);
  if (direction === 'ArrowLeft' || direction === 'ArrowRight') return rows[r][c + (direction === 'ArrowLeft' ? -1 : 1)]?.[1] ?? state.key;
  const next = rows[r + (direction === 'ArrowUp' ? -1 : 1)];
  if (!next) return state.key;
  const center = (row,i) => row.slice(0,i).reduce((x,k) => x+(k[2]||1),0) + (row[i][2]||1)/2;
  const x = center(rows[r],c);
  const nearest = next.reduce((best,_,i) => Math.abs(center(next,i)-x) < Math.abs(center(next,best)-x) ? i : best,0);
  return next[nearest][1];
}
