(() => {
  const list = document.querySelector('#apps');
  const cards = [...list.querySelectorAll('[data-id]')];
  const craft = cards.filter(card => card.dataset.group === 'Craft');
  const games = cards.find(card => card.dataset.id === 'games');
  const admin = document.querySelector('[data-admin]');
  const search = document.querySelector('#search');
  const theme = document.querySelector('#theme');
  const views = document.querySelectorAll('[data-view]');

  function setLink(link, url) {
    if (url) link.href = url;
    else link.removeAttribute('href');
    link.hidden = !url;
  }

  function available(card, url) {
    setLink(card.querySelector('[data-open]'), url);
    card.querySelector('[data-unavailable]').hidden = !!url;
  }

  function filter() {
    const value = search.value.trim().toLocaleLowerCase();
    let shown = 0;
    for (const card of cards) {
      const searchable = `${card.dataset.id} ${card.dataset.group} ${card.querySelector('.identity').textContent}`;
      card.hidden = !searchable.toLocaleLowerCase().includes(value);
      if (!card.hidden) shown++;
    }
    document.querySelector('#count').textContent = `${shown} 个应用`;
    document.querySelector('#empty').hidden = shown !== 0;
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
  filter();

  async function refresh() {
    try {
      const response = await fetch('/app-hub/state', { cache: 'no-store', credentials: 'omit', signal: AbortSignal.timeout(2500) });
      if (!response.ok) throw new Error('Status unavailable');
      const state = await response.json();
      for (const card of craft) {
        const app = state.craft[card.dataset.id];
        available(card, app?.hosted || app?.href);
        const version = card.querySelector('[data-version]');
        version.textContent = app?.version ? `v${app.version}${app.update ? ' · 有更新' : ''}` : '';
        version.hidden = !app?.version;
      }
      available(games, state.games ? games.querySelector('[data-open]').dataset.yfsUrl : null);
      setLink(admin, state.admin);
    } catch {
      for (const card of craft) {
        available(card, null);
        card.querySelector('[data-version]').hidden = true;
      }
      setLink(admin, null);
    } finally {
      setTimeout(refresh, 5000);
    }
  }

  refresh();
})();
