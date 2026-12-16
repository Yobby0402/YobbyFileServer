// Picker data: a 104-key ANSI board is independent of the (possibly six-key) physical device.
// Entries in a row are key IDs, or [ID, units]; a null ID is a physical gap.
const mainKeys = [
  ['Escape',[null,1], 'F1','F2','F3','F4',[null,.45],'F5','F6','F7','F8',[null,.45],'F9','F10','F11','F12'],
  ['Backquote',...'1234567890','Minus','Equal',['Backspace',2]],
  [['Tab',1.5],...'QWERTYUIOP','BracketLeft','BracketRight',['Backslash',1.5]],
  [['CapsLock',1.75],...'ASDFGHJKL','Semicolon','Quote',['Enter',2.25]],
  [['ShiftLeft',2.25],...'ZXCVBNM','Comma','Period','Slash',['ShiftRight',2.75]],
  [['ControlLeft',1.25],['MetaLeft',1.25],['AltLeft',1.25],['Space',6.25],['AltRight',1.25],['MetaRight',1.25],['ContextMenu',1.25],['ControlRight',1.25]],
];
const navKeys = [
  ['PrintScreen','ScrollLock','Pause'],['Insert','Home','PageUp'],['Delete','End','PageDown'],[],[null,'ArrowUp',null],['ArrowLeft','ArrowDown','ArrowRight'],
];
// ID, column, row, optional column/row span; numpad Enter and + are tall keys.
const numKeys = [
  ['NumLock',1,1],['NumDivide',2,1],['NumMultiply',3,1],['NumSubtract',4,1],
  ['Num7',1,2],['Num8',2,2],['Num9',3,2],['NumAdd',4,2,1,2],
  ['Num4',1,3],['Num5',2,3],['Num6',3,3],['Num1',1,4],['Num2',2,4],['Num3',3,4],['NumEnter',4,4,1,2],
  ['Num0',1,5,2],['NumDecimal',3,5],
];
const extraKeys = Array.from({length:12},(_,i) => 'F'+(i+13));
const parts = entry => Array.isArray(entry) ? entry : [entry,1];
const legends = {
  Escape:['Esc'],Backquote:['`'],Minus:['-'],Equal:['='],Backspace:['Bksp','Backspace'],BracketLeft:['['],BracketRight:[']'],Backslash:['\\'],
  CapsLock:['Caps','Caps Lock'],Semicolon:[';'],Quote:["'"],Comma:[','],Period:['.'],Slash:['/'],Space:['Space','空格'],
  ShiftLeft:['Shift','左 Shift'],ShiftRight:['Shift','右 Shift'],ControlLeft:['Ctrl','左 Ctrl'],ControlRight:['Ctrl','右 Ctrl'],AltLeft:['Alt','左 Alt'],AltRight:['Alt','右 Alt'],
  MetaLeft:['Win','左 Win'],MetaRight:['Win','右 Win'],ContextMenu:['Menu','菜单键'],PrintScreen:['PrtSc','Print Screen'],ScrollLock:['ScrLk','Scroll Lock'],
  Insert:['Ins','Insert'],Delete:['Del','Delete'],PageUp:['PgUp','Page Up'],PageDown:['PgDn','Page Down'],ArrowUp:['↑','↑ 向上'],ArrowDown:['↓','↓ 向下'],ArrowLeft:['←','← 向左'],ArrowRight:['→','→ 向右'],
  NumLock:['Num','Num Lock'],NumDivide:['/'],NumMultiply:['*'],NumSubtract:['−'],NumAdd:['+'],NumEnter:['Enter'],NumDecimal:['.'],Fn:['Fn','Fn 层切换'],
};
const catalog = new Map();
for (const code of [...mainKeys.flat().map(e=>parts(e)[0]),...navKeys.flat(),...numKeys.map(e=>e[0]),...extraKeys,'Fn'].filter(Boolean)) {
  const [face,label] = legends[code] ?? [code.replace(/^Num(?=\d)/,'')];
  catalog.set('k:'+code,{face,label:label ?? (code.startsWith('Num') ? '小键盘 '+face : face),icon:'Keyboard'});
}
catalog.set('none',{face:'—',label:'未分配',icon:'CircleMinus'});
const categories = {keyboard:['全键盘','Keyboard'],mouse:['鼠标','Mouse'],media:['多媒体','Music2'],lighting:['灯光控制','Lightbulb'],shortcut:['常用快捷键','Command']};
// Action ID, display name, short legend / chord, optional icon. Assignments never execute OS actions.
const actionGroups = {
  mouse:[['鼠标按键',[
    ['left','左键','LMB'],['right','右键','RMB'],['middle','中键','MMB'],['back','侧键后退','MB4'],['forward','侧键前进','MB5']]],
    ['滚轮',[['wheelUp','向上滚动','滚轮 ↑','ArrowUp'],['wheelDown','向下滚动','滚轮 ↓','ArrowDown'],['wheelLeft','向左滚动','滚轮 ←','ArrowLeft'],['wheelRight','向右滚动','滚轮 →','ArrowRight']]]],
  media:[['音乐播放',[
    ['play','播放 / 暂停','播放','Play'],['previous','上一曲','上一曲','SkipBack'],['next','下一曲','下一曲','SkipForward'],['stop','停止播放','停止','Square']]],
    ['音量',[['louder','提高音量','Vol+','Volume2'],['quieter','降低音量','Vol−','Volume1'],['mute','静音','Mute','VolumeX']]]],
  lighting:[['灯光控制',[
    ['toggle','灯光开关','LED','Power'],['brighter','提高亮度','LED+','Sun'],['dimmer','降低亮度','LED−','SunDim'],['next','下一个灯效','灯效','Palette']]]],
  shortcut:[['编辑',[
    ['copy','复制','Ctrl + C'],['paste','粘贴','Ctrl + V'],['cut','剪切','Ctrl + X'],['undo','撤销','Ctrl + Z'],['redo','重做','Ctrl + Y'],['all','全选','Ctrl + A'],['find','查找','Ctrl + F'],['save','保存','Ctrl + S']]],
    ['窗口',[['switch','切换窗口','Alt + Tab'],['desktop','显示桌面','Win + D'],['shot','区域截图','Win + Shift + S']]]],
};
for (const [group,sections] of Object.entries(actionGroups)) for (const [,items] of sections) for (const [id,label,face,glyph] of items) {
  catalog.set(group+':'+id,{label,face,icon:glyph || categories[group][1]});
}
