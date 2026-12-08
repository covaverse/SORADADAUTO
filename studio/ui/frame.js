// Pages that are still the classic page, shown inside the studio: the classic top bar, side menu and guide popup
// are hidden (/classic?embed=1), everything on the page itself works as before.
const CLASSIC = {
  products: '#/stock',
  posts: '#/queue',
  account: '#/settings',
  shop: '#/stats',
  series: '#/drama',
  make: '#/make',
};

export function classicFrame(hash, label) {
  try {   // the classic page reads its theme from here before it paints
    localStorage.setItem('ui:theme', document.documentElement.dataset.theme || 'light');
  } catch (e) { /* private mode */ }
  const f = document.createElement('iframe');
  f.src = '/classic?embed=1' + hash;
  f.title = label;
  f.dataset.classic = '1';
  f.addEventListener('load', () => {
    try { f.contentDocument.documentElement.dataset.theme = document.documentElement.dataset.theme; } catch (e) { /* not loaded */ }
  });
  const wrap = document.createElement('div');
  wrap.className = 'frame-wrap';
  wrap.append(f);
  return wrap;
}

export default {
  title: p => p.label,
  render(view, ctx) {
    view.append(classicFrame(CLASSIC[ctx.page.id] || '#/home', ctx.page.label));
  },
};
