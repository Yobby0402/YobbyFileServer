const craftOrigin = document.querySelector('main').dataset.craftOrigin;
const form = document.querySelector('form');
const input = document.querySelector('#filename');
const status = document.querySelector('#status');
const submit = document.querySelector('#submit');
const up = document.querySelector('#up');
const list = document.querySelector('#folders');
let folder = [], pdf, ready = false;
const endpoint = path => `/api/craft-share?${new URLSearchParams({ path })}`;
async function browse(parts) {
    try {
        const response = await fetch(endpoint(parts.join('/')), { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok) throw Error(data.error);
        folder = parts;
        document.querySelector('#directory').textContent = `/${parts.join('/')}`;
        up.disabled = parts.length === 0;
        list.replaceChildren(...data.directories.map(name => {
            const item = document.createElement('li');
            const button = document.createElement('button');
            button.type = 'button';
            button.textContent = name;
            button.onclick = () => browse([...parts, name]);
            item.append(button);
            return item;
        }));
        ready = true;
        submit.disabled = !pdf;
        status.textContent = '';
    } catch (error) {
        status.textContent = error.message || '无法打开共享盘';
    }
}
up.onclick = () => browse(folder.slice(0, -1));
window.addEventListener('message', ({ origin, source, data }) => {
    if (origin !== craftOrigin || source !== window.opener || data?.type !== 'yfs:craft-file' || pdf) return;
    pdf = new Blob([data.bytes], { type: 'application/pdf' });
    input.value = data.name;
    submit.disabled = !ready;
});
window.opener?.postMessage({ type: 'yfs:craft-ready' }, craftOrigin);
void browse([]);
form.onsubmit = async event => {
    event.preventDefault();
    if (!pdf || submit.disabled) return;
    const name = input.value.trim();
    if (!name || /[/\\]/.test(name)) { status.textContent = '请输入有效文件名'; return; }
    submit.disabled = true;
    try {
        const response = await fetch(endpoint([...folder, /\.pdf$/i.test(name) ? name : `${name}.pdf`].join('/')), {
            method: 'POST', headers: { 'Content-Type': 'application/pdf' }, body: pdf,
        });
        if (response.status === 413) throw Error('文件超过服务器上传限制');
        const data = await response.json();
        if (!response.ok) throw Error(data.error);
        status.textContent = `已保存：${data.path}`;
        window.opener?.postMessage({ type: 'yfs:craft-saved', path: data.path }, craftOrigin);
    } catch (error) {
        status.textContent = error.message || '保存失败';
        submit.disabled = false;
    }
};
