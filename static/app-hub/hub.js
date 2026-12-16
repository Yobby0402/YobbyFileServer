(() => {
  const list = document.querySelector('#apps');
  const cards = [...list.querySelectorAll('[data-id]')];
  const craft = cards.filter(card => card.dataset.group === 'Craft');
  const games = cards.find(card => card.dataset.id === 'games');
  const pcb = cards.find(card => card.dataset.id === 'pcb');
  const details = document.querySelector('#details');
  let currentCard;
  const search = document.querySelector('#search');
  const sort = document.querySelector('#sort');
  const theme = document.querySelector('#theme');
  const views = document.querySelectorAll('[data-view]');

  const statusLabels = { installing: '安装中', not_installed: '待安装', failed: '安装失败' };

  function renderAvailability(container, url, label = '不可用') {
    const link = container.querySelector('[data-open]');
    if (url) link.href = url;
    else link.removeAttribute('href');
    link.hidden = !url;
    const status = container.querySelector('[data-unavailable]');
    status.textContent = label;
    status.hidden = !!url;
  }

  function available(card, url, label) {
    renderAvailability(card, url, label);
    if (currentCard === card) renderAvailability(details, url, label);
  }

  for (const card of cards) {
    card.querySelector('[data-details]').addEventListener('click', () => {
      details.style.cssText = card.style.cssText;
      details.replaceChildren(card.querySelector('template').content.cloneNode(true));
      currentCard = card;
      renderAvailability(details, card.querySelector('[data-open]').getAttribute('href'),
        card.querySelector('[data-unavailable]').textContent);
      details.querySelector('[data-close]').addEventListener('click', () => details.close());
      details.showModal();
    });
  }
  details.addEventListener('close', () => { currentCard = null; });

  function filter() {
    const value = search.value.trim().toLocaleLowerCase();
    const ordered = [...cards];
    if (sort.value === 'name') {
      ordered.sort((a, b) => a.querySelector('.name').textContent.localeCompare(b.querySelector('.name').textContent, 'zh-CN'));
    } else if (sort.value === 'newest') {
      ordered.sort((a, b) => (Date.parse(b.dataset.released) || 0) - (Date.parse(a.dataset.released) || 0));
    }
    // Keep keyboard focus in place unless the chosen order actually changes.
    if (ordered.some((card, index) => list.children[index] !== card)) list.append(...ordered);
    let shown = 0;
    for (const card of ordered) {
      const searchable = `${card.dataset.id} ${card.dataset.group} ${card.querySelector('.identity').textContent}`;
      card.hidden = !searchable.toLocaleLowerCase().includes(value);
      if (!card.hidden) card.querySelector('.number').textContent = String(++shown).padStart(2, '0');
    }
    document.querySelector('#count').textContent = `${shown} 个应用`;
    document.querySelector('#empty').hidden = shown !== 0;
  }

  function renderVersion(card, app) {
    const version = card.querySelector('[data-version]');
    card.dataset.released = app?.released || '';
    const date = new Date(card.dataset.released);
    const release = Number.isFinite(date.getTime()) ? ` · ${date.toLocaleDateString('zh-CN', { dateStyle: 'long' })}` : '';
    version.textContent = app?.version ? `版本 ${app.version}${release}${app.update ? ' · 有更新' : ''}` : '';
    version.hidden = !app?.version;
  }

  function show(view) {
    list.dataset.layout = view;
    for (const button of views) button.setAttribute('aria-pressed', String(button.dataset.view === view));
  }

  for (const button of views) button.addEventListener('click', () => {
    show(button.dataset.view);
    localStorage.setItem('yfsHubView', button.dataset.view);
  });
  theme.addEventListener('change', () => {
    document.documentElement.dataset.theme = theme.value;
    localStorage.setItem('yfsHubTheme', theme.value);
  });
  show(localStorage.getItem('yfsHubView') === 'list' ? 'list' : 'grid');
  theme.value = localStorage.getItem('yfsHubTheme') || 'system';
  document.documentElement.dataset.theme = theme.value || 'system';
  search.addEventListener('input', filter);
  sort.addEventListener('change', filter);
  filter();

  async function refresh() {
    try {
      const response = await fetch('/app-hub/state', { cache: 'no-store', credentials: 'omit', signal: AbortSignal.timeout(2500) });
      if (!response.ok) throw new Error('Status unavailable');
      const state = await response.json();
      for (const card of craft) {
        const app = state.craft[card.dataset.id];
        available(card, app?.hosted || app?.href, statusLabels[app?.state]);
        renderVersion(card, app);
      }
      available(games, state.games ? games.querySelector('[data-open]').dataset.yfsUrl : null);
      available(pcb, state.pcb ? pcb.querySelector('[data-open]').dataset.yfsUrl : null);
    } catch {
      for (const card of craft) {
        available(card, null);
        renderVersion(card, null);
      }
    } finally {
      if (sort.value === 'newest') filter();
      setTimeout(refresh, 5000);
    }
  }

  refresh();
})();
