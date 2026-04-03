function getCsrfToken(){
  const m=document.cookie.match(/csrf_token=([^;]+)/);
  return m?decodeURIComponent(m[1]):'';
}

document.querySelectorAll('.seq-run').forEach(btn=>{
  btn.addEventListener('click', async()=>{
    const name=btn.dataset.name;
    try{
      await fetch(`/sequence/${encodeURIComponent(name)}/run`, {
        method:'POST',
        credentials:'same-origin',
        headers:{'X-CSRFToken':getCsrfToken()}
      });
    }catch(err){
      console.error(err);
      alert('Failed to run sequence');
    }
  });
});

const addBtn=document.getElementById('btnAddSeq');
const modalEl=document.getElementById('seqModal');
const form=document.getElementById('seqForm');
const movesEl=document.getElementById('movesContainer');
const addMoveBtn=document.getElementById('btnAddMove');
const addMovePairBtn=document.getElementById('btnAddMovePair');
const addGroupBtn=document.getElementById('btnAddGroup');
const categoryEl=document.getElementById('seqCategory');
const modalTitle=document.getElementById('seqModalTitle');
const groupModalEl=document.getElementById('groupModal');
const groupForm=document.getElementById('groupForm');
const groupNameInput=document.getElementById('groupNameInput');
let editingName=null;
const RAW_DEVICES=(typeof AVAILABLE_DEVICES!=='undefined'&&Array.isArray(AVAILABLE_DEVICES))?AVAILABLE_DEVICES:(window.AVAILABLE_DEVICES||[]);
const SORTED_DEVICES=RAW_DEVICES.slice().sort((a,b)=>{
  const nameA=(a?.name||'').toString();
  const nameB=(b?.name||'').toString();
  return nameA.localeCompare(nameB,undefined,{sensitivity:'base'});
});
const AVAILABLE_GROUPS=(window.AVAILABLE_GROUPS||[]).slice().sort((a,b)=>{
  const nameA=(a?.name||'').toString();
  const nameB=(b?.name||'').toString();
  return nameA.localeCompare(nameB,undefined,{sensitivity:'base'});
});


async function readErrorMessage(resp){
  try{
    const payload=await resp.clone().json();
    if(payload&&typeof payload==='object'){
      if(typeof payload.description==='string'&&payload.description.trim()) return payload.description.trim();
      if(typeof payload.error==='string'&&payload.error.trim()) return payload.error.trim();
      if(typeof payload.message==='string'&&payload.message.trim()) return payload.message.trim();
    }
  }catch(err){
    // ignore JSON parse errors and fall back to text
  }
  try{
    const text=await resp.text();
    if(text&&text.trim()) return text.trim();
  }catch(err){
    // ignore text parse errors
  }
  return 'Request failed';
}

function createMoveRow(move=null){
  const row=document.createElement('div');
  row.className='move-row move-item row g-2 mb-2 align-items-center';
  row.draggable=true;
  const opts=SORTED_DEVICES.map(d=>`<option value="${d.interface}|${d.pin}">${d.name} (${d.interface}:${d.pin})</option>`).join('');
  row.innerHTML=`
    <div class="col-auto"><span class="drag-handle" style="cursor:move">&#x2630;</span></div>
    <div class="col-auto">
      <select class="form-select form-select-sm action">
        <option value="set">Set</option>
        <option value="sleep">Sleep</option>
      </select>
    </div>
    <div class="col device-col">
      <select class="form-select form-select-sm device">${opts}</select>
    </div>
    <div class="col value-col">
      <select class="form-select form-select-sm value">
        <option value="1">On</option>
        <option value="0">Off</option>
      </select>
    </div>
    <div class="col sleep-col d-none">
      <input type="number" class="form-control form-control-sm sleep" step="0.1" value="1" />
    </div>
    <div class="col-auto">
      <button type="button" class="btn btn-secondary btn-sm clone">Clone</button>
      <button type="button" class="btn btn-danger btn-sm remove">&times;</button>
    </div>`;
  row.querySelector('.action').addEventListener('change',()=>updateRow(row));
  row.querySelector('.remove').addEventListener('click',()=>row.remove());
  row.querySelector('.clone').addEventListener('click',()=>{
    const type=row.querySelector('.action').value;
    let move;
    if(type==='sleep'){
      move={sleep:parseFloat(row.querySelector('.sleep').value)};
    }else{
      const [iface,pin]=row.querySelector('.device').value.split('|');
      move={interface:iface,pin:parseInt(pin,10),value:parseInt(row.querySelector('.value').value,10)};
    }
    const container=row.parentElement;
    container.insertBefore(createMoveRow(move),row.nextSibling);
  });
  if(move){
    if(move.sleep!==undefined){
      row.querySelector('.action').value='sleep';
      row.querySelector('.sleep').value=move.sleep;
    }else{
      row.querySelector('.device').value=`${move.interface}|${move.pin}`;
      row.querySelector('.value').value=String(move.value);
    }
  }
  updateRow(row);
  return row;
}

function updateRow(row){
  const type=row.querySelector('.action').value;
  row.querySelector('.device-col').classList.toggle('d-none',type==='sleep');
  row.querySelector('.value-col').classList.toggle('d-none',type==='sleep');
  row.querySelector('.sleep-col').classList.toggle('d-none',type!=='sleep');
}

function enableDragSort(container){
  let dragEl=null;
  container.addEventListener('dragstart',e=>{
    dragEl=e.target.closest('.move-item');
    e.dataTransfer.effectAllowed='move';
  });
  container.addEventListener('dragover',e=>{
    e.preventDefault();
    const target=e.target.closest('.move-item');
    if(!dragEl||!target||dragEl===target) return;
    const rect=target.getBoundingClientRect();
    const next=(e.clientY-rect.top)/(rect.bottom-rect.top)>0.5;
    container.insertBefore(dragEl,next?target.nextSibling:target);
  });
  container.addEventListener('dragend',()=>{dragEl=null;});
}

function createGroup(group=null){
  const wrapper=document.createElement('div');
  wrapper.className='move-group move-item mb-2';
  wrapper.draggable=true;
  const header=document.createElement('div');
  header.className='d-flex align-items-center mb-1';
  header.innerHTML=`<span class="drag-handle me-2" style="cursor:move">&#x2630;</span>
    <input type="text" class="form-control form-control-sm group-name me-2" placeholder="Group name">
    <button type="button" class="btn btn-outline-light btn-sm me-2 add-step">&#x2795; Add Step</button>
    <button type="button" class="btn btn-outline-light btn-sm me-2 toggle"><span class="toggle-icon">&#x25BC;</span> <span class="toggle-label">Collapse</span></button>
    <button type="button" class="btn btn-danger btn-sm remove">&times;</button>`;
  const moves=document.createElement('div');
  moves.className='group-moves ms-4';
  header.querySelector('.add-step').addEventListener('click',()=>{moves.appendChild(createMoveRow());});
  header.querySelector('.remove').addEventListener('click',()=>wrapper.remove());
  const toggleBtn=header.querySelector('.toggle');
  const updateToggle=()=>{
    const expanded=!moves.classList.contains('d-none');
    toggleBtn.querySelector('.toggle-icon').textContent=expanded?'\u25BC':'\u25B6';
    toggleBtn.querySelector('.toggle-label').textContent=expanded?'Collapse':'Expand';
  };
  toggleBtn.addEventListener('click',()=>{
    moves.classList.toggle('d-none');
    updateToggle();
  });
  updateToggle();
  if(group){
    header.querySelector('.group-name').value=group.name||'';
    if(group.moves&&group.moves.length){
      (group.moves||[]).forEach(m=>{
        if(m.group){ moves.appendChild(createGroup(m.group)); }
        else { moves.appendChild(createMoveRow(m)); }
      });
    }else{
      moves.appendChild(createMoveRow());
    }
  }else{
    moves.appendChild(createMoveRow());
  }
  wrapper.append(header,moves);
  enableDragSort(moves);
  return wrapper;
}

function parseMoves(container,newGroups){
  const moves=[];
  Array.from(container.children).forEach(ch=>{
    if(ch.classList.contains('move-row')){
      const type=ch.querySelector('.action').value;
      if(type==='sleep'){
        moves.push({sleep:parseFloat(ch.querySelector('.sleep').value)});
      }else{
        const [iface,pin]=ch.querySelector('.device').value.split('|');
        moves.push({interface:iface,pin:parseInt(pin,10),value:parseInt(ch.querySelector('.value').value,10)});
      }
    }else if(ch.classList.contains('move-group')){
      const name=ch.querySelector('.group-name').value.trim();
      if(!name){
        throw new Error('Group names cannot be blank');
      }
      if(AVAILABLE_GROUPS.some(g=>g.name===name)){
        moves.push({group:name});
      }else{
        const inner=parseMoves(ch.querySelector('.group-moves'),newGroups);
        const grp={name,moves:inner};
        newGroups.push(grp);
        moves.push({group:name});
      }
    }
  });
  return moves;
}

if(addBtn&&modalEl&&form){
  const modal=new bootstrap.Modal(modalEl);
  const groupModal=groupModalEl?new bootstrap.Modal(groupModalEl):null;
  enableDragSort(movesEl);
  addBtn.addEventListener('click',()=>{
    editingName=null;
    modalTitle.textContent='Add Sequence';
    movesEl.innerHTML='';
    movesEl.appendChild(createMoveRow());
    modal.show();
  });
  if(addMoveBtn){
    addMoveBtn.addEventListener('click',()=>{
      movesEl.appendChild(createMoveRow());
    });
  }
  if(addMovePairBtn){
    addMovePairBtn.addEventListener('click',()=>{
      movesEl.appendChild(createMoveRow({sleep:1}));
      movesEl.appendChild(createMoveRow());
    });
  }
  if(addGroupBtn&&groupModal&&groupForm&&groupNameInput){
    addGroupBtn.addEventListener('click',()=>{groupModal.show();});
    groupForm.addEventListener('submit',e=>{
      e.preventDefault();
      const name=groupNameInput.value.trim();
      if(!name) return;
      const existing=AVAILABLE_GROUPS.find(g=>g.name===name);
      if(existing){
        movesEl.appendChild(createGroup(existing));
      }else{
        const gEl=createGroup();
        gEl.querySelector('.group-name').value=name;
        movesEl.appendChild(gEl);
      }
      groupModal.hide();
      groupForm.reset();
    });
  }
  form.addEventListener('submit',async e=>{
    e.preventDefault();
    const name=document.getElementById('seqName').value.trim();
    const category=categoryEl.value.trim();
    if(!name||!category){
      alert('Sequence name and category are required');
      return;
    }
    try{
      const newGroups=[];
      const moves=parseMoves(movesEl,newGroups);
      const url=editingName?`/sequence/${encodeURIComponent(editingName)}`:'/sequence';
      const method=editingName?'PUT':'POST';
      const resp=await fetch(url,{
        method,
        credentials:'same-origin',
        headers:{'Content-Type':'application/json','X-CSRFToken':getCsrfToken()},
        body:JSON.stringify({name,category,moves,groups:newGroups})
      });
      if(!resp.ok){
        const message=await readErrorMessage(resp);
        throw new Error(message||'Request failed');
      }
      AVAILABLE_GROUPS.push(...newGroups);
      AVAILABLE_GROUPS.sort((a,b)=>{
        const nameA=(a?.name||'').toString();
        const nameB=(b?.name||'').toString();
        return nameA.localeCompare(nameB,undefined,{sensitivity:'base'});
      });
      modal.hide();
      location.reload();
    }catch(err){
      console.error(err);
      alert(err?.message||'Failed to save sequence');
    }
  });
}

document.querySelectorAll('.seq-edit').forEach(btn=>{
  btn.addEventListener('click',()=>{
    const seq=JSON.parse(btn.dataset.seq);
    editingName=seq.name;
    modalTitle.textContent='Edit Sequence';
    document.getElementById('seqName').value=seq.name;
    categoryEl.value=seq.category;
    movesEl.innerHTML='';
    seq.moves.forEach(m=>{
      if(m.group){
        if(typeof m.group==='string'){
          const gObj=AVAILABLE_GROUPS.find(g=>g.name===m.group);
          movesEl.appendChild(createGroup(gObj||{name:m.group}));
        }else{
          movesEl.appendChild(createGroup(m.group));
        }
      }else{
        movesEl.appendChild(createMoveRow(m));
      }
    });
    const modal=new bootstrap.Modal(modalEl);
    modal.show();
  });
});

document.querySelectorAll('.seq-del').forEach(btn=>{
  btn.addEventListener('click',async()=>{
    const name=btn.dataset.name;
    if(!confirm('Delete sequence?')) return;
    try{
      await fetch(`/sequence/${encodeURIComponent(name)}`,{
        method:'DELETE',
        credentials:'same-origin',
        headers:{'X-CSRFToken':getCsrfToken()}
      });
      location.reload();
    }catch(err){
      console.error(err);
      alert('Failed to delete sequence');
    }
  });
});
