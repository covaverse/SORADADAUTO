// Shared by every card. Elements with data-fit="maxWidthPx" shrink their font until the text fits on one line;
// data-fit-lines="2" allows wrapping into that many lines instead. window.__ready resolves after fonts load and
// fitting is done; the renderer waits for it before taking any frame.
(function () {
  function fit(el) {
    var max = parseFloat(el.getAttribute('data-fit')) || el.parentNode.clientWidth;
    var lines = parseInt(el.getAttribute('data-fit-lines') || '1', 10);
    var cs = getComputedStyle(el);
    var size = parseFloat(cs.fontSize);
    var minSize = parseFloat(el.getAttribute('data-fit-min')) || size * 0.4;
    el.style.display = 'inline-block';
    el.style.maxWidth = (lines > 1 ? max : 99999) + 'px';
    if (lines <= 1) el.style.whiteSpace = 'nowrap';
    for (var i = 0; i < 60 && size > minSize; i++) {
      var lh = parseFloat(getComputedStyle(el).lineHeight) || size * 1.3;
      var tooWide = el.scrollWidth > max + 1;
      var tooTall = lines > 1 && el.scrollHeight > lh * lines + 4;
      if (!tooWide && !tooTall) break;
      size *= 0.95;
      el.style.fontSize = size + 'px';
    }
  }
  function stagger() {
    // data-stagger="0.06": children animate one after another (word-by-word pops)
    document.querySelectorAll('[data-stagger]').forEach(function (box) {
      var step = parseFloat(box.getAttribute('data-stagger')) || 0.06;
      Array.prototype.forEach.call(box.children, function (c, i) {
        c.style.setProperty('--i', i);
        c.style.animationDelay = (i * step) + 's, calc(var(--in) + var(--hold))';
      });
    });
  }
  function words() {
    // data-words: split text into <span class="w"> per Thai/Latin word (Intl.Segmenter), spaces kept
    document.querySelectorAll('[data-words]').forEach(function (el) {
      var t = el.textContent, out = [];
      var seg = new Intl.Segmenter('th', {granularity: 'word'});
      var maxc = parseInt(el.getAttribute('data-words-max') || '0', 10);
      var chunks = t.split(/(\s+)/);
      chunks.forEach(function (c) {
        if (!c) return;
        if (/^\s+$/.test(c)) { out.push(' '); return; }
        if (!maxc || c.length <= maxc) { out.push(c); return; }
        var g = '';  // a long run without spaces: pack whole words into groups of at most maxc characters
        Array.from(seg.segment(c)).forEach(function (s) {
          if (g && (g + s.segment).length > maxc) { out.push(g); g = s.segment; } else g += s.segment;
        });
        if (g) out.push(g);
      });
      el.innerHTML = '';
      out.forEach(function (w) {
        if (w === ' ') { el.appendChild(document.createTextNode(' ')); return; }
        var sp = document.createElement('span'); sp.className = 'w'; sp.textContent = w;
        if (el.hasAttribute('data-words-fit')) sp.setAttribute('data-fit', el.getAttribute('data-words-fit'));
        el.appendChild(sp);
      });
    });
  }
  function kw() {
    // [keyword] inside text becomes <em class="kw">keyword</em>
    document.querySelectorAll('[data-kw]').forEach(function (el) {
      el.innerHTML = el.innerHTML.replace(/\[([^\]]+)\]/g, '<em class="kw">$1</em>');
    });
  }
  window.__ready = new Promise(function (res) {
    function go() {
      document.fonts.ready.then(function () {
        try { words(); kw(); document.querySelectorAll('[data-fit]').forEach(fit); stagger(); } catch (e) {}
        res(true);
      });
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', go); else go();
  });
})();
