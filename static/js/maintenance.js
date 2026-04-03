function getCsrfToken() {
  const m = document.cookie.match(/csrf_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : '';
}
async function post(path, body=null) {
  const opts = {method:'POST', credentials:'same-origin', headers:{'X-CSRFToken': getCsrfToken()}};
  if(body) opts.body = body;
  const res = await fetch(path, opts);
  if(!res.ok) throw new Error(`${path} failed`);
  return res.json();
}

async function postJson(path, data) {
  const opts = {
    method:'POST',
    credentials:'same-origin',
    headers:{'X-CSRFToken': getCsrfToken(), 'Content-Type':'application/json'},
    body: JSON.stringify(data)
  };
  const res = await fetch(path, opts);
  if(!res.ok) throw new Error(`${path} failed`);
  return res.json();
}

async function loadBackups() {
  try {
    const res = await fetch('/backups');
    const files = await res.json();
    const sel = document.getElementById('backupSelect');
    if(!sel) return;
    sel.innerHTML = '';
    files.forEach(f=>{
      const opt=document.createElement('option');
      opt.value=f; opt.textContent=f; sel.appendChild(opt);
    });
  } catch(e){ console.error('backup list', e); }
}
document.getElementById('btnRetry').addEventListener('click', async ()=>{
  try { await post('/maintenance/retry'); location.href='/'; } catch(e){ alert('Still failing'); }
});
document.getElementById('btnCreateDB').addEventListener('click', async ()=>{
  try {
    await post('/create-db');
    await post('/maintenance/retry');
    location.href='/';
  } catch(e){ alert('fail'); }
});
document.getElementById('btnResetDB').addEventListener('click', ()=>{ post('/reset-db').then(()=>alert('Reset')).catch(()=>alert('fail')); });
document.getElementById('btnImportDefault').addEventListener('click', ()=>{ post('/import_default').then(()=>alert('Imported')).catch(()=>alert('fail')); });
document.getElementById('btnAutoSetup').addEventListener('click', async ()=>{
  if(!confirm('Auto setup will erase existing configuration. Continue?')) return;
  try {
    await post('/autosetup');
    await post('/maintenance/retry');
    location.href='/';
  } catch(e){ alert('Auto setup failed'); }
});
document.getElementById('btnRestoreBackup').addEventListener('click', async ()=>{
  const sel = document.getElementById('backupSelect');
  if(!sel.value) return;
  if(!confirm('Restore selected backup?')) return;
  try {
    await postJson('/backups/restore', {name: sel.value});
    await post('/maintenance/retry');
    location.href='/';
  } catch(e){ alert('Restore failed'); }
});
document.getElementById('importForm').addEventListener('submit', async e=>{
  e.preventDefault();
  const fd = new FormData(e.target);
  try { await fetch('/import', {method:'POST', body:fd, credentials:'same-origin', headers:{'X-CSRFToken': getCsrfToken()}}); alert('Imported'); } catch(e){ alert('Import failed'); }
});
loadBackups();
