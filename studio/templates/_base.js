// Shared by every card. Elements with data-fit="maxWidthPx" shrink their font until the text fits on one line;
// data-fit-lines="2" allows wrapping into that many lines instead. window.__ready resolves after fonts load and
// fitting is done; the renderer waits for it before taking any frame.
(function () {
  // Lines the text of el is laid out on, counted from the text itself (padding and inline-block boxes around the
  // text don't count): fragments whose middles sit within half a line of each other are one line.
  function textLines(el) {
    var walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), n, mids = [];
    while ((n = walk.nextNode())) {
      if (!n.nodeValue.trim()) continue;
      var r = document.createRange();
      r.selectNodeContents(n);
      Array.prototype.forEach.call(r.getClientRects(), function (q) {
        if (q.width < 1 || q.height < 1) return;
        var mid = q.top + q.height / 2;
        if (!mids.some(function (m) { return Math.abs(m - mid) < q.height * 0.45; })) mids.push(mid);
      });
    }
    return mids.length || 1;
  }
  function fit(el) {
    var max = parseFloat(el.getAttribute('data-fit')) || el.parentNode.clientWidth;
    var lines = parseInt(el.getAttribute('data-fit-lines') || '1', 10);
    var cs = getComputedStyle(el);
    var size = parseFloat(cs.fontSize);
    var minSize = parseFloat(el.getAttribute('data-fit-min')) || size * 0.4;
    // data-fit-one="px": a text allowed several lines takes one if it fits there at this size or larger (no word
    // left alone on a second line, no key word split); otherwise it wraps as data-fit-lines allows
    var one = parseFloat(el.getAttribute('data-fit-one'));
    if (lines > 1 && one > 0) {
      el.style.display = 'inline-block';
      el.style.maxWidth = '99999px';
      el.style.whiteSpace = 'nowrap';
      var s1 = size;
      for (var j = 0; j < 60 && el.scrollWidth > max + 1 && s1 * 0.95 >= one; j++) {
        s1 *= 0.95;
        el.style.fontSize = s1 + 'px';
      }
      if (el.scrollWidth <= max + 1) return;
      el.style.whiteSpace = '';
      el.style.fontSize = size + 'px';
    }
    el.style.display = 'inline-block';
    el.style.maxWidth = (lines > 1 ? max : 99999) + 'px';
    if (lines <= 1) el.style.whiteSpace = 'nowrap';
    for (var i = 0; i < 60 && size > minSize; i++) {
      var tooWide = el.scrollWidth > max + 1;
      var tooTall = lines > 1 && textLines(el) > lines;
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
  // data-maxh="px": a stack taller than this (its rows' layout boxes plus data-maxh-pad for shadows and tilt)
  // is scaled down from its top centre. Layout sizes, not on-screen rects: entrance animations are mid-flight here.
  function maxh() {
    document.querySelectorAll('[data-maxh]').forEach(function (el) {
      var lim = parseFloat(el.getAttribute('data-maxh'));
      if (!(lim > 0)) return;
      var bottom = 0;
      Array.prototype.forEach.call(el.children, function (c) { bottom = Math.max(bottom, c.offsetTop + c.offsetHeight); });
      var need = bottom + (parseFloat(el.getAttribute('data-maxh-pad')) || 0);
      if (need > lim) { el.style.transformOrigin = '50% 0'; el.style.scale = String(Math.max(0.6, lim / need).toFixed(4)); }
    });
  }
  window.__ready = new Promise(function (res) {
    function go() {
      document.fonts.ready.then(function () {
        try { words(); kw(); document.querySelectorAll('[data-fit]').forEach(fit); stagger(); maxh(); } catch (e) {}
        res(true);
      });
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', go); else go();
  });
})();
