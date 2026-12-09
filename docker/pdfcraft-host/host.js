const editor = document.querySelector('#editor');
const dialog = document.querySelector('#save');
const result = document.querySelector('#result');
const ready = await fetch(location.pathname, { method: 'HEAD', cache: 'no-store' });
const yfsOrigin = new URL(ready.headers.get('X-YFS-Origin')).origin;
// Check access to the tool itself so the wrapper follows the Launcher's site policy.
const access = await fetch('/pdfcraft/', { method: 'HEAD', cache: 'no-store' });
if (access.status === 401) {
    location.replace('/auth/login?next=' + encodeURIComponent(location.pathname.slice(1)));
} else if (access.ok) {
    editor.src = '/pdfcraft/?host=parent';
    editor.hidden = false;
    document.querySelector('#status').hidden = true;
} else {
    document.querySelector('#status').textContent = 'PdfCraft 暂不可用';
}
let pdf, popup, popupFile;
window.addEventListener('message', ({ origin, source, data }) => {
    if (origin === location.origin && source === editor.contentWindow && data?.type === 'pdfcraft:save') {
        if (!(data.bytes instanceof Uint8Array || data.bytes instanceof ArrayBuffer)) return;
        pdf = { name: String(data.name || 'document.pdf'), bytes: data.bytes };
        document.querySelector('#filename').textContent = pdf.name;
        result.textContent = '';
        if (!dialog.open) dialog.showModal();
    }
    if (origin === yfsOrigin && popup && source === popup && popupFile) {
        if (data?.type === 'yfs:craft-ready') popup.postMessage({ type: 'yfs:craft-file', ...popupFile }, yfsOrigin);
        if (data?.type === 'yfs:craft-saved') result.textContent = `已保存：${data.path}`;
    }
});
document.querySelector('#shared').onclick = () => {
    popupFile = pdf;
    popup = window.open(new URL('/craft-share/save', yfsOrigin), '_blank', 'popup,width=540,height=600');
    if (!popup) result.textContent = '请允许打开保存窗口，或下载到本机。';
};
document.querySelector('#local').onclick = () => {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([pdf.bytes], { type: 'application/pdf' }));
    link.download = pdf.name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
document.querySelector('#cancel').onclick = () => dialog.close();
