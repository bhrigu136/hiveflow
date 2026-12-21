document.querySelector('#print').addEventListener('click', () => window.print());

const form = document.querySelector('form');
if (form) {
  const brand = document.querySelector('#brand');
  const logo = document.querySelector('#logo');
  const mark = document.querySelector('#mark');
  const error = form.querySelector('[role=alert]');
  function preview() {
    document.querySelector('#name').textContent = brand.value.trim() || brand.defaultValue;
    document.querySelector('#note').textContent = document.querySelector('#update').value.trim();
    document.body.className = document.querySelector('#accent').value;
  }
  function clearLogo() {
    mark.hidden = true;
    mark.removeAttribute('src');
    error.textContent = '';
  }
  form.addEventListener('submit', event => event.preventDefault());
  form.addEventListener('input', preview);
  form.addEventListener('reset', () => {
    clearLogo();
    // Native reset restores input defaults after the reset event returns.
    setTimeout(preview, 0);
  });
  logo.addEventListener('change', () => {
    clearLogo();
    const file = logo.files[0];
    if (!file) return;
    if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 1048576) {
      error.textContent = 'Choose a PNG or JPEG up to 1 MB.';
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (logo.files[0] === file) mark.src = reader.result;
    };
    reader.onerror = () => { error.textContent = 'Could not read this file.'; };
    reader.readAsDataURL(file);
  });
  mark.onload = () => { mark.hidden = false; };
  mark.onerror = () => { error.textContent = 'Could not display this image.'; };
}
