// Offline fixtures only. Physical positions and key numbers follow the reference web-config/layout.js.
const rows80 = [
  [['Esc',52],['F1',51],['F2',50],['F3',49],['F4',44],['F5',43],['F6',42],['F7',41],['F8',36],['F9',35],['F10',34],['F11',33],['F12',27],['Ins',25],['Del',32]],
  [['`',54],['1',53],['2',56],['3',55],['4',46],['5',45],['6',48],['7',47],['8',38],['9',37],['0',40],['-',39],['=',28],['Fn',26],['Bksp',31]],
  [['Tab',64,1.5],['Q',63],['W',62],['E',61],['R',70],['T',69],['Y',68],['U',67],['I',74],['O',73],['P',79],['[',78],[']',29],['\\',30,1.5]],
  [['Caps',57,1.75],['A',58],['S',60],['D',59],['F',71],['G',72],['H',65],['J',66],['K',75],['L',76],[';',77],["'",20],['Enter',17,2.25]],
  [['Shift',8,2.25],['Z',7],['X',6],['C',5],['V',12],['B',11],['N',10],['M',9],[',',16],['.',15],['/',19],['↑',18],['Shift',24,1.75]],
  [['Ctrl',3],['Win',2],['Alt',1],['Space',4,7],['Alt',14],['Ctrl',13],['←',21],['↓',22],['→',23]],
];
const rows6 = [[['F13',1],['F14',2],['F15',3]],[['F16',4],['F17',5],['F18',6]]];

// A simulated capability profile uses the old board's geometry, not a real firmware report.
const gridSample = new URLSearchParams(location.search).get('sample') === 'grid06';
const layoutTemplates = {'yobboy-80':rows80};
const demoReport = gridSample
  ? {name:'Grid 06',rows:rows6,layers:1,modules:['map'],actions:['keyboard']}
  : {name:'Yobboy 80 Key',layout:'yobboy-80',layers:2,modules:['map','light','advanced'],actions:['keyboard','mouse','media','lighting','shortcut']};
const keyboard = {...demoReport, rows:demoReport.rows ?? layoutTemplates[demoReport.layout]};
const keys = keyboard.rows.flat();
const modules = {map:{label:'按键配置',icon:'Keyboard'},light:{label:'灯光',icon:'Lightbulb'},advanced:{label:'高级功能',icon:'SlidersHorizontal'}};
const state = {module:'map', layer:0, key:gridSample ? 1 : 62, zoom:false, lightTheme:false};
const selectedKey = () => keys.find(k => k[1] === state.key);
const layerName = n => n === 0 ? '基础层' : 'Fn 层';
// Physical key IDs and assignable functions are different domains (e.g. physical #62 → k:W).
const physicalAliases = {'`':'Backquote','-':'Minus','=':'Equal','[':'BracketLeft',']':'BracketRight','\\':'Backslash',';':'Semicolon',"'":'Quote',',':'Comma','.':'Period','/':'Slash','Esc':'Escape','Ins':'Insert','Del':'Delete','Bksp':'Backspace','Caps':'CapsLock','Win':'MetaLeft','Shift':'ShiftLeft','Ctrl':'ControlLeft','Alt':'AltLeft','↑':'ArrowUp','↓':'ArrowDown','←':'ArrowLeft','→':'ArrowRight'};
const rightModifier = {24:'ShiftRight',14:'AltRight',13:'ControlRight'};
function physicalAction(id) {
  const name = keys.find(k => k[1] === id)[0];
  return 'k:' + ((!gridSample && rightModifier[id]) || physicalAliases[name] || name);
}
const mappings = new Map();
const mappingAt = (id,layer) => mappings.get(`${id}/${layer}`) ?? (layer === 0 ? physicalAction(id) : 'none');
// Only the two whole-keyboard tools have a draft. A key assignment is applied immediately.
const effects = ['常亮','波浪','彩虹'];
const colors = {'冰青':'#49dce8','琥珀':'#f3ad5b','紫罗兰':'#aa94fa','青柠':'#a9d968'};
const powerModes = ['游戏','办公','节能'];
const saved = {effect:'常亮',brightness:65,color:'冰青',socd:false,reverseTap:false,mode:'办公'}, edits = {};
const current = f => edits[f] ?? saved[f];
function draft(f,v) {if (v === saved[f]) delete edits[f]; else edits[f] = v;}
function finishDraft(apply) {if (apply) Object.assign(saved,edits); for (const f of Object.keys(edits)) delete edits[f];}
function safe(s) {return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
