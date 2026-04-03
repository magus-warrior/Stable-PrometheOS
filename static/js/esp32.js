const form = document.getElementById('ifaceForm');
if (form) {
  const typeSel = form.querySelector('select[name="type"]');
  const espFields = form.querySelectorAll('[data-iface-field="esp32"]');
  const directI2cFields = form.querySelectorAll('[data-iface-field="direct-i2c"]');
  const muxChildFields = form.querySelectorAll('[data-iface-field="mux-i2c-child"]');
  const i2cDirectTypes = new Set(['MCP23017', 'PCA9685', 'TCA9548A']);
  const i2cMuxChildTypes = new Set(['MCP23017', 'PCA9685']);

  const toggle = () => {
    const type = typeSel.value;
    const isEsp32 = type === 'ESP32';
    const showsDirectI2c = i2cDirectTypes.has(type);
    const showsMuxFields = i2cMuxChildTypes.has(type);

    espFields.forEach(el => el.classList.toggle('d-none', !isEsp32));
    directI2cFields.forEach(el => el.classList.toggle('d-none', !showsDirectI2c));
    muxChildFields.forEach(el => el.classList.toggle('d-none', !showsMuxFields));
  };

  typeSel.addEventListener('change', toggle);
  form.addEventListener('reset', () => setTimeout(() => toggle()));
  form.toggleIfaceFields = toggle;
  toggle();
}
export {};
