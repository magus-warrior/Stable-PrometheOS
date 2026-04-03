/**
 * theme-toggle.js - light-weight theme switcher
 *
 * Usage: include after main scripts. Requires a select#themeSelect with theme
 * options and optional checkbox#darkToggle. Selected theme persists in
 * localStorage and sets document.documentElement.dataset.theme.
 */

const defaultTheme = 'neon-pulse';
const themeSelect = document.getElementById('themeSelect');
const darkToggle = document.getElementById('darkToggle');
const canvas = document.getElementById('bg-webgl');

function applyTheme(name) {
  const root = document.documentElement;
  if (name) {
    root.dataset.theme = name;
    root.classList.add('dark');
    localStorage.setItem('theme', name);
    localStorage.setItem('darkTheme', '1');
    themeSelect && (themeSelect.value = name);
    darkToggle && (darkToggle.checked = true);
    if (canvas) canvas.style.display = '';
    startParticles();
  } else {
    root.removeAttribute('data-theme');
    root.classList.remove('dark');
    localStorage.removeItem('theme');
    localStorage.removeItem('darkTheme');
    darkToggle && (darkToggle.checked = false);
    if (canvas) canvas.style.display = 'none';
    stopParticles();
  }
  updateMetaColor();
}

function updateMetaColor() {
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', getComputedStyle(document.body).backgroundColor);
}

function startParticles() {
  if (window.pJSDom?.length) {
    window.pJSDom[0].pJS.particles.move.enable = true;
  }
}

function stopParticles() {
  if (window.pJSDom?.length) {
    window.pJSDom[0].pJS.particles.move.enable = false;
  }
}

// Example particles.js setup:
// const particlesCfg = { particles: { number: { value: 60 } } };
// particlesJS('bg-webgl', particlesCfg);

document.addEventListener('DOMContentLoaded', () => {
  const currentTheme = document.documentElement.dataset.theme;

  if (currentTheme) {
    themeSelect && (themeSelect.value = currentTheme);
    darkToggle && (darkToggle.checked = true);
    if (canvas) canvas.style.display = '';
    startParticles();
  } else {
    darkToggle && (darkToggle.checked = false);
    if (canvas) canvas.style.display = 'none';
    stopParticles();
  }
  updateMetaColor();

  themeSelect?.addEventListener('change', () => {
    applyTheme(themeSelect.value || defaultTheme);
  });

  darkToggle?.addEventListener('change', () => {
    if (darkToggle.checked) {
      applyTheme(themeSelect?.value || defaultTheme);
    } else {
      applyTheme(null);
    }
  });
});
