async function updateCraftAvailability() {
    try {
        const response = await fetch('/api/applications', { cache: 'no-store' });
        if (!response.ok) return;
        const status = await response.json();
        const available = await Promise.all(status.applications.map(async ({ id, href, hosted }) => {
            if (!href) return [id, null];
            try {
                const ready = await fetch(new URL(`/readyz/${id}`, href), {
                    credentials: 'omit', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(1800),
                });
                return [id, ready.ok ? (hosted || href) : null];
            } catch {
                return [id, null];
            }
        }));
        for (const [id, href] of available) {
            const card = document.querySelector(`[data-craft="${CSS.escape(id)}"]`);
            if (!card) continue;
            if (href) {
                card.href = href;
                card.removeAttribute('aria-disabled');
            } else {
                card.removeAttribute('href');
                card.setAttribute('aria-disabled', 'true');
            }
            card.querySelector('.tool-card-description').textContent = href ? '可用' : '暂不可用';
        }
        window.setTimeout(updateCraftAvailability, status.refreshing ? 1000 : 10000);
    } catch {
        for (const card of document.querySelectorAll('[data-craft]')) {
            card.removeAttribute('href');
            card.setAttribute('aria-disabled', 'true');
            card.querySelector('.tool-card-description').textContent = '暂不可用';
        }
        window.setTimeout(updateCraftAvailability, 10000);
    }
}

updateCraftAvailability();
