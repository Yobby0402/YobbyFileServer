export async function checked(response) {
    if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || `请求失败 (${response.status})`);
    }
    return response;
}

export async function library(path = '') {
    return (await checked(await fetch(`/api/cad/library?path=${encodeURIComponent(path)}`, {
        cache: 'no-store',
    }))).json();
}

export function saveDestination(suggestedName, initialDirectory = '') {
    const dialog = document.getElementById('save-dialog');
    const selector = document.getElementById('save-directory');
    const name = document.getElementById('save-name');
    const error = document.getElementById('save-dialog-error');
    const form = document.getElementById('save-form');
    const parent = document.getElementById('parent-directory');
    const cancel = document.getElementById('cancel-save');
    const submit = form.querySelector('button[type=submit]');
    let current;
    let loading = false;
    let active = true;
    let request = 0;
    name.value = suggestedName;
    error.textContent = '';
    async function load(path) {
        const generation = ++request;
        loading = true;
        selector.disabled = true;
        if (submit) submit.disabled = true;
        parent.disabled = true;
        try {
            const result = await library(path);
            if (!active || generation !== request) return;
            current = result;
            selector.replaceChildren(new Option('当前目录', ''));
            for (const directory of current.directories) selector.add(new Option(directory, directory));
            document.getElementById('directory-path').textContent = `/${current.path}`;
            parent.disabled = !current.path;
            error.textContent = '';
        } catch (failure) {
            if (!active || generation !== request) return;
            current = null;
            error.textContent = failure.message;
        } finally {
            if (active && generation === request) {
                loading = false;
                selector.disabled = !current;
                if (submit) submit.disabled = !current || current.writable === false;
                parent.disabled = !current?.path;
            }
        }
    }
    return new Promise(resolve => {
        const finish = value => {
            active = false;
            dialog.close();
            resolve(value);
        };
        selector.onchange = () => {
            if (current && selector.value) void load([current.path, selector.value].filter(Boolean).join('/'));
        };
        parent.onclick = () => current && void load(current.path.split('/').slice(0, -1).join('/'));
        cancel.onclick = () => finish(null);
        dialog.oncancel = event => { event.preventDefault(); finish(null); };
        form.onsubmit = event => {
            event.preventDefault();
            if (loading || !current || current.writable === false) return;
            const filename = name.value.trim();
            if (!filename || /[\\/:]/.test(filename)) {
                error.textContent = '请输入文件名，目录请在上方选择。';
                return;
            }
            const target = filename.toLowerCase().endsWith('.sc') ? filename : `${filename}.sc`;
            finish({ path: [current.path, target].filter(Boolean).join('/'), library: current.library });
        };
        dialog.showModal();
        void load(initialDirectory);
    });
}
