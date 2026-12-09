import { checked, library, saveDestination } from './cad_library.js';

const frame = document.getElementById('cad-frame');
const state = document.getElementById('save-state');
const notice = document.getElementById('notice');
const title = document.getElementById('design-name');
const buttons = [...document.querySelectorAll('nav button')];
let api;
let path = new URLSearchParams(location.search).get('path') || '';
let root;
let version = 'new';
let savedRevision;
let documentId;
let dirty = false;
let busy = false;
let needsDestination = !path || !path.toLowerCase().endsWith('.sc');

function showError(error) {
    notice.textContent = error.message;
    notice.hidden = false;
}

function refresh() {
    title.textContent = path || '新建设计';
    document.title = `${dirty ? '* ' : ''}${path.split('/').pop() || '新建设计'} · 在线 CAD`;
    state.textContent = busy ? '正在处理…' : dirty || needsDestination ? '未保存' : '已保存';
    buttons.forEach(button => { button.disabled = busy || !api; });
}

async function updateStatus() {
    const current = await api.request('document.revision');
    if (documentId && current.document_id !== documentId) {
        // A document opened inside the editor must never overwrite the previous library file.
        path = '';
        version = 'new';
        needsDestination = true;
        savedRevision = undefined;
    }
    documentId = current.document_id;
    dirty = current.revision !== savedRevision;
    refresh();
    return current;
}

async function save(asNew = false) {
    if (!api || busy) return;
    busy = true;
    refresh();
    notice.hidden = true;
    try {
        // Observe an internal tab switch before selecting the destination.
        await updateStatus();
        let destination = { path, library: root };
        const create = asNew || needsDestination;
        if (create) {
            destination = await saveDestination((path.split('/').pop() || '新建设计').replace(/\.(sc|step|stp)$/i, '') + '.sc');
            if (!destination) return;
        }
        const snapshot = await api.hostFiles.snapshot();
        if (snapshot.document_id !== documentId) {
            throw new Error('当前设计已切换，请重新选择要保存的设计。');
        }
        const response = await checked(await fetch(`/api/cad/file?path=${encodeURIComponent(destination.path)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/octet-stream', 'X-CAD-Library': destination.library,
                'X-CAD-Version': create ? 'new' : version },
            body: snapshot.bytes,
        }));
        const result = await response.json();
        path = destination.path;
        root = result.library;
        version = result.version;
        needsDestination = false;
        savedRevision = snapshot.revision;
        history.replaceState(null, '', `/cad/?path=${encodeURIComponent(path)}`);
        // The API refuses to clear dirty if another edit happened while the request was saving.
        const current = await api.request('document.revision');
        if (current.document_id === snapshot.document_id && current.revision === snapshot.revision) {
            await api.request('document.saved', { revision: snapshot.revision });
        }
        await updateStatus();
    } catch (error) {
        showError(error);
    } finally {
        busy = false;
        refresh();
    }
}

async function exportFile(format) {
    if (!api || busy) return;
    busy = true;
    refresh();
    notice.hidden = true;
    const target = `/yobboy-host/export.${format}`;
    try {
        await api.execute('file.export', { path: target });
        const bytes = api.hostFiles.readFile(target);
        const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = `${(path.split('/').pop() || '设计').replace(/\.(sc|step|stp)$/i, '')}.${format}`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { showError(error); }
    finally {
        api.hostFiles.removeFile(target);
        busy = false;
        refresh();
    }
}

function saveShortcut(event) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        event.stopImmediatePropagation();
        void save(event.shiftKey);
    }
}
document.addEventListener('keydown', saveShortcut, true);
document.getElementById('save').onclick = () => void save();
document.getElementById('save-as').onclick = () => void save(true);
document.getElementById('export-step').onclick = () => void exportFile('step');
document.getElementById('export-stl').onclick = () => void exportFile('stl');
window.addEventListener('beforeunload', event => {
    if (dirty || busy) { event.preventDefault(); event.returnValue = ''; }
});

async function start() {
    root = (await library()).library;
    const runtime = await fetch('/static/solidcraft/index.html', { method: 'HEAD', cache: 'no-store' });
    if (!runtime.ok) throw new Error('SolidCraft 编辑器尚未接入；服务器侧已就绪，原生文件桥接待后续完成。');
    frame.src = '/static/solidcraft/index.html?embed=editor';
    const deadline = Date.now() + 120000;
    while (!frame.contentWindow.solidcraft) {
        if (Date.now() > deadline) throw new Error('编辑器加载超时，请检查资源、浏览器图形支持后刷新。');
        await new Promise(resolve => setTimeout(resolve, 100));
    }
    const loaded = frame.contentWindow.solidcraft;
    if (!loaded.hostFiles) throw new Error('编辑器缺少文件库桥接，请重新构建匹配的 SolidCraft 资源。');
    // Keyboard events inside an iframe do not bubble to its host.
    frame.contentDocument.addEventListener('keydown', saveShortcut, true);
    frame.contentDocument.addEventListener('pointerdown', () => { dirty = true; }, true);
    frame.contentDocument.addEventListener('keydown', () => { dirty = true; }, true);
    busy = true;
    api = loaded;
    if (path) {
        const response = await checked(await fetch(`/api/cad/file?path=${encodeURIComponent(path)}`, { cache: 'no-store' }));
        root = response.headers.get('X-CAD-Library');
        version = response.headers.get('X-CAD-Version');
        if (response.headers.get('X-CAD-Writable') === '0') needsDestination = true;
        const suffix = path.split('.').pop().toLowerCase();
        const input = api.hostFiles.writeFile(`input.${suffix}`, new Uint8Array(await response.arrayBuffer()));
        try { await api.execute('doc.open', { path: input }); }
        finally { api.hostFiles.removeFile(input); }
    } else {
        await api.request('ui.home', { open: false });
    }
    const current = await api.request('document.revision');
    documentId = current.document_id;
    savedRevision = needsDestination && path ? undefined : current.revision;
    busy = false;
    await updateStatus();
    frame.inert = false;
    async function poll() {
        try { if (!busy && !document.hidden) await updateStatus(); }
        catch (error) { showError(error); }
        setTimeout(poll, 750);
    }
    setTimeout(poll, 750);
}

start().catch(error => {
    api = null;
    busy = false;
    state.textContent = '编辑器未就绪';
    buttons.forEach(button => { button.disabled = true; });
    showError(error);
});
