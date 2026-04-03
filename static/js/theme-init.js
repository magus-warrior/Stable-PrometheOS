(function themeInit() {
  const root = document.documentElement;
  let savedTheme = null;

  try {
    savedTheme = localStorage.getItem('theme');
  } catch (err) {
    savedTheme = null;
  }

  if (savedTheme) {
    root.dataset.theme = savedTheme;
    root.classList.add('dark');
  } else {
    root.removeAttribute('data-theme');
    root.classList.remove('dark');
  }
})();
