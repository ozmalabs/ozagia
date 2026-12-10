// Apply the saved theme before first paint. Mirrors src/lib/theme.ts.
(function () {
  var preference = 'dark';
  try {
    var saved = localStorage.getItem('ozagia.theme');
    if (saved === 'dark' || saved === 'light' || saved === 'system') preference = saved;
  } catch (error) {
    // Storage can be unavailable; keep the dark default.
  }
  var light = preference === 'light' ||
    (preference === 'system' && window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.dataset.theme = light ? 'light' : 'dark';
})();
