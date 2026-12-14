/* ============================================================
   SG PhotoHub · 样张 / 报告管理（数据来自后端 API）
   ============================================================ */
'use strict';

/* ---------- 场景标签（仅文案，无占位图） ---------- */
const SCENES = {
  night:     {label:'夜景'},
  backlight: {label:'逆光'},
  portrait:  {label:'人像'},
  indoor:    {label:'室内'},
  outdoor:   {label:'户外'},
  contrast:  {label:'高反差'},
  greenery:  {label:'绿植'},
  textboard: {label:'文字标板'},
  lowlight:  {label:'暗光'},
  street:    {label:'日间街景'}
};

/* ---------- 数据：由 /api 加载 ---------- */
let PHOTOS = [];
let REPORTS = [];

async function api(path, opts){
  const res = await fetch(path, Object.assign({credentials:'same-origin'}, opts||{}));
  if(res.status===401){location.href='/login';throw new Error('未登录');}
  if(!res.ok){
    let msg = res.statusText || ('HTTP '+res.status);
    try{ const j=await res.json(); if(j.detail) msg = typeof j.detail==='string'?j.detail:JSON.stringify(j.detail);}catch(_){}
    throw new Error(msg);
  }
  const ct = res.headers.get('content-type')||'';
  if(ct.includes('application/json')) return res.json();
  return res;
}

function mapPhoto(p){
  const id = String(p.sample_id || p.id);
  return {
    id,
    sample_id: Number(p.sample_id || p.id),
    name: p.name || p.file_name || ('样张 '+id),
    scene: (p.scene && SCENES[p.scene] ? p.scene : (p.scene_tag && SCENES[p.scene_tag] ? p.scene_tag : (p.scene || p.scene_tag || ''))),
    brand: p.brand || p.vendor || '',
    platform: p.platform || '',
    cam: p.cam || p.camera_pixels || '',
    isp: p.isp || p.isp_pixels || '',
    lens: p.lens || p.lens_feature || '',
    role: (p.role === 'reference' ? 'ref' : (p.role || 'ours')),
    role_raw: p.role_raw ?? p.role ?? '',
    library: p.library === 'archive' ? 'archive' : 'compare',
    shot: p.shot || p.shot_at || p.created_at || '',
    res: p.res || p.resolution || '',
    size: p.size || p.file_size || '',
    report: p.library === 'archive' ? '' : (p.report || p.task_key || ''),
    note: p.note || p.comment || '',
    src: p.image_url || p.src || p.thumb_url || '',
    thumb: p.thumb_url || p.image_url || p.src || '',
    thumbUrl: p.thumb_url && p.thumb_url !== (p.image_url || p.src) ? p.thumb_url : '',
    url: p.library === 'archive' ? '' : (p.url || ''),
    task_key: p.library === 'archive' ? '' : (p.task_key || ''),
    overall: p.overall
  };
}

function reportSceneLabel(s){
  const raw=String(s||'').trim();
  if(!raw) return '未标场景';
  if(SCENES[raw]) return SCENES[raw].label;
  return raw;
}
function mapReport(r){
  const id = String(r.task_key || r.id);
  const photos = (r.photos || []).map(x => String(x));
  const photoCount = r.photo_count != null ? Number(r.photo_count) : photos.length;
  const orphan = !!(r.orphan_pdf || (r.pdf_url && photoCount === 0));
  const vendors = Array.isArray(r.vendors) ? r.vendors.filter(Boolean) : [];
  const roles = Array.isArray(r.roles) ? r.roles.map(x => x === 'reference' ? 'ref' : x) : [];
  return {
    id,
    task_key: id,
    title: r.title || '',
    name: r.name || r.title || id,
    type: r.type || r.mode_label || (orphan ? '仅 PDF' : '未标注方向'),
    mode_label: r.mode_label || r.type || '',
    date: r.date || (r.created_at || '').slice(0,10),
    pages: r.pages != null ? r.pages : (r.screen_count || 0),
    size: r.size || '—',
    targets: r.targets || (vendors.join(' / ')) || '',
    scenes: r.scenes || r.scene || '',
    photos,
    photo_count: photoCount,
    brand_count: r.brand_count != null ? Number(r.brand_count) : vendors.length,
    screen_count: r.screen_count != null ? Number(r.screen_count) : 0,
    vendors,
    roles,
    role_labels: Array.isArray(r.role_labels) ? r.role_labels : [],
    platforms: Array.isArray(r.platforms) ? r.platforms : [],
    orphan_pdf: orphan,
    source: r.source || '',
    concl: (r.concl || r.ai_summary || r.notes || '').trim(),
    url: r.url || ('/tasks/'+encodeURIComponent(id)),
    pdf_url: r.pdf_url || '',
    mode: r.mode || '',
    avg_overall: r.avg_overall
  };
}

async function loadData(){
  const [photosRes, reportsRes] = await Promise.all([
    api('/api/photos'),
    api('/api/tasks')
  ]);
  PHOTOS = (photosRes.items || []).map(mapPhoto);
  REPORTS = (reportsRes.items || []).map(mapReport);
}

const ROLES = {
  all:{label:'全部',   color:'#8fa8ff'},
  ref:{label:'基准',   color:'#4fd8c4'},
  ours:{label:'我们',  color:'#8fa8ff'},
  client:{label:'客户',color:'#c4a2f7'},
  rival:{label:'友商', color:'#efaa66'}
};

const ROLE_ORDER=['ref','ours','client','rival'];
const PARAM_MISSING='缺';
/* 对比库区内展示顺序：我们 → 客户 → 友商 → 基准 */
const COMPARE_SECTION_ORDER=['ours','client','rival','ref'];
const COMPARE_SECTION_LABEL={ours:'我们',client:'客户',rival:'友商',ref:'基准'};
/* 登录/注册/权限接入前：不做鉴权拦截 */
function can(_p){return true;}
/* PDF 大文件走压缩预览版；下载仍用原件；卡片封面用字段排版 */
function pdfName(u){const m=/\/media\/reports\/([^?#]+)$/.exec(u||'');return m?m[1]:'';}
/* 预览=压缩栅格版；下载/对比台必须用原件原图 */
function pvUrl(u){const n=pdfName(u);return n?'/pdfview/'+n+'?v=raster2':u;}
function dlUrl(u){const n=pdfName(u);return n?'/pdfdownload/'+encodeURIComponent(n):u;}
/* ---------- 站内对话框（替代浏览器 confirm / prompt） ---------- */
function _dlg(title,body,okText,danger){
  return new Promise(resolve=>{
    let holder=document.getElementById('dialogHolder');
    if(!holder){holder=document.createElement('div');holder.id='dialogHolder';document.body.appendChild(holder);}
    holder.innerHTML=`<div class="modal-mask" style="z-index:80"><div class="modal" style="width:400px">
      <div class="modal-head"><h3>${title}</h3><button class="modal-close" data-dlg="0">×</button></div>
      <div class="modal-body">${body}<div class="dlg-err" style="min-height:16px;font-size:12px;color:#ff8b7d"></div></div>
      <div class="modal-foot"><button class="btn btn-ghost" data-dlg="0">取消</button>
      <button class="btn ${danger?'btn-danger':'btn-primary'}" data-dlg="1">${okText||'确定'}</button></div></div></div>`;
    const box=holder.firstElementChild;
    const first=box.querySelector('input');if(first)setTimeout(()=>first.focus(),30);
    const done=v=>{holder.innerHTML='';document.removeEventListener('keydown',key,true);resolve(v);};
    const ok=()=>{
      const ins=[...box.querySelectorAll('input')];
      if(!ins.length) return done(true);
      const vals=ins.map(i=>i.value);
      const msg=box._check?box._check(vals):'';
      if(msg){box.querySelector('.dlg-err').textContent=msg;return;}
      done(vals);
    };
    const key=e=>{if(e.key==='Escape'){e.stopPropagation();done(null);}if(e.key==='Enter'){e.preventDefault();e.stopPropagation();ok();}};
    document.addEventListener('keydown',key,true);
    box.addEventListener('click',e=>{
      if(e.target===box) return done(null);
      const b=e.target.closest('[data-dlg]');if(!b)return;
      b.dataset.dlg==='1'?ok():done(null);
    });
    holder._box=box;
  });
}
/* 确认框：返回 true/false */
function uiConfirm(msg,opt){
  opt=opt||{};
  return _dlg(opt.title||'请确认',`<p style="margin:0 0 6px;line-height:1.7;font-size:13px;color:#cfd8ea">${esc(msg)}</p>`,opt.ok||'确定',opt.danger).then(v=>!!v);
}
/* 设新密码框：返回新密码或 null */
function uiNewPassword(title){
  const p=_dlg(title,`
    <label class="field"><span class="field-label">新密码（至少 4 位）</span><input type="password" autocomplete="new-password"></label>
    <label class="field"><span class="field-label">再输一次</span><input type="password" autocomplete="new-password"></label>`,'保存');
  const box=document.getElementById('dialogHolder')._box;
  box._check=v=>v[0].length<4?'新密码至少 4 位':(v[0]!==v[1]?'两次输入不一致':'');
  return p.then(v=>v?v[0]:null);
}

/* ---------- 登录用户 / 账号管理（真实接口） ---------- */
let ME=null, MY_PERMS={}, userTab='users';
const ROLE_LABEL={admin:'管理员',viewer:'只读成员'};
const roleLabel=r=>ROLE_LABEL[r]||'只读成员';
const PERM_ACTS={
  import:['import','import-pdf','pick-file','pick-dir','confirm-import'],
  edit:['edit-report','edit-photo','bulk-edit','save-report','save-photo','bulk-edit-save'],
  delete:['delete-report','delete-photo','bulk-delete'],
  export:['export','bulk-export','download-pdf']
};
async function jsonApi(method,path,body){
  return api(path,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
}
function applyPerms(){
  let st=document.getElementById('permStyle');
  if(!st){st=document.createElement('style');st.id='permStyle';document.head.appendChild(st);}
  const hide=Object.keys(PERM_ACTS).filter(k=>!MY_PERMS[k]).flatMap(k=>PERM_ACTS[k]);
  st.textContent=hide.length?hide.map(a=>`[data-act="${a}"]`).join(',')+'{display:none!important}':'';
}
async function initUser(){
  try{
    const me=await (await fetch('/api/auth/me',{credentials:'same-origin'})).json();
    if(!me.authenticated){location.href='/login';return;}
    ME=me.user;MY_PERMS=me.perms||{};
    applyPerms();
    const box=document.querySelector('.topbar-right');
    if(box){
      const b=document.createElement('button');
      b.className='tb-user';b.dataset.act='u-menu';b.title=ME.role==='admin'?'用户权限设置':'我的账号';
      const userIco=`<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="3.1"/><path d="M5.2 19.2c1.2-3 3.6-4.5 6.8-4.5s5.6 1.5 6.8 4.5"/></svg>`;
      b.innerHTML=`<span class="tb-user-ico">${userIco}</span><span>${esc(roleLabel(ME.role))}</span>`;
      box.appendChild(b);
    }
  }catch(_){}
}
const pwdFields=()=>`
  <div class="field-tip" style="margin-bottom:12px">已登录时可直接设新密码，不必再填旧密码。</div>
  <div class="field-row">
    <label class="field"><span class="field-label">新密码（至少 4 位）</span><input type="password" id="pwNew" autocomplete="new-password"></label>
    <label class="field"><span class="field-label">再输一次新密码</span><input type="password" id="pwNew2" autocomplete="new-password"></label>
  </div>`;
const footLeft=()=>`<span class="imp-foot-tip">当前身份：${esc(ME.name)} · ${roleLabel(ME.role)}
  <a href="#" data-act="u-logout" style="color:#ff8b7d;margin-left:10px;text-decoration:none">退出登录</a></span>`;
function userMenuModal(){
  if(ME&&ME.role==='admin') return userAdminModal();
  modal('👤 我的账号',`<div class="kv" style="margin-bottom:14px"><dt>账号</dt><dd>${esc(ME.account)}</dd><dt>角色</dt><dd>${roleLabel(ME.role)}</dd></div>${pwdFields()}`,
    `${footLeft()}<button class="btn btn-ghost" data-act="close-modal">关闭</button><button class="btn btn-primary" data-act="u-mypwd-save">保存新密码</button>`);
}
async function userAdminModal(){
  const tabs=[['users','用户列表'],['add','新增用户'],['perm','角色权限'],['me','我的账号']];
  let body=`<div class="utabs">${tabs.map(([k,l])=>`<div class="utab ${userTab===k?'active':''}" data-act="u-tab" data-v="${k}">${l}</div>`).join('')}</div>`;
  let foot=footLeft()+`<button class="btn btn-ghost" data-act="close-modal">关闭</button>`;
  if(userTab==='users'){
    let items=[];
    try{items=(await api('/api/users')).items||[];}catch(e){toast('读取用户失败：'+e.message);}
    items.sort((x,y)=>(y.uid===ME.uid)-(x.uid===ME.uid)||(x.status==='停用')-(y.status==='停用')||(x.role==='admin'?0:1)-(y.role==='admin'?0:1)||x.uid-y.uid);
    body+=`<div class="field-tip" style="margin-bottom:10px">角色在下拉里改，立即生效。停用或删除后，该账号马上掉线且不能再登录。</div>
      <div style="max-height:420px;overflow-y:auto"><table class="utbl"><thead><tr><th>姓名</th><th>账号</th><th>角色</th><th>状态</th><th>最近登录</th><th style="text-align:right">操作</th></tr></thead><tbody>
      ${items.map(u=>{const self=u.uid===ME.uid;return `<tr>
        <td><b>${esc(u.name)}</b>${self?' <span style="color:#93b0ff;font-size:9.5px">当前</span>':''}</td>
        <td><span style="color:#8a94a9;font-size:10.5px">${esc(u.account)}</span></td>
        <td><select data-act="u-role" data-v="${u.uid}" ${self?'disabled title="不能改自己的角色"':''}>${Object.keys(ROLE_LABEL).map(k=>`<option value="${k}" ${(u.role==='admin'?'admin':'viewer')===k?'selected':''}>${ROLE_LABEL[k]}</option>`).join('')}</select></td>
        <td><span style="color:${u.status==='正常'?'#4fd8c4':'#efaa66'};font-size:10.5px">${esc(u.status)}</span></td>
        <td><span style="color:#8a94a9;font-size:10.5px">${esc(u.last||'—')}</span></td>
        <td style="white-space:nowrap;text-align:right">
          <button class="btn btn-ghost btn-xs" data-act="u-pwd" data-v="${u.uid}" data-n="${esc(u.account)}">改密码</button>
          ${self?'':`<button class="btn btn-ghost btn-xs" data-act="u-status" data-v="${u.uid}" data-n="${esc(u.account)}" data-s="${u.status==='停用'?'正常':'停用'}">${u.status==='停用'?'启用':'停用'}</button>
          <button class="btn btn-danger-ghost btn-xs" data-act="u-del" data-v="${u.uid}" data-n="${esc(u.account)}">删除</button>`}
        </td></tr>`;}).join('')}
      </tbody></table></div>`;
    // 新增用户走顶部「新增用户」页签；页脚主操作应为退出登录
    foot=`<span class="imp-foot-tip">当前身份：${esc(ME.name)} · ${roleLabel(ME.role)}</span>`
      +`<button class="btn btn-ghost" data-act="close-modal">关闭</button>`
      +`<button class="btn btn-danger-ghost" data-act="u-logout">退出登录</button>`;
  }else if(userTab==='add'){
    body+=`<div class="field-tip" style="margin-bottom:12px">系统不开放注册，账号只能由管理员在这里添加。</div>
      <div class="field-row">
        <label class="field"><span class="field-label">账号</span><input id="nuAccount" placeholder="登录用，如 zhangsan" autocomplete="off"></label>
        <label class="field"><span class="field-label">姓名</span><input id="nuName" placeholder="显示名"></label>
      </div>
      <div class="field-row">
        <label class="field"><span class="field-label">初始密码（至少 4 位）</span><input id="nuPwd" type="password" autocomplete="new-password"></label>
        <label class="field"><span class="field-label">角色</span><select id="nuRole"><option value="viewer">只读成员</option><option value="admin">管理员</option></select></label>
      </div>`;
    foot=footLeft()+`<button class="btn btn-ghost" data-act="u-tab" data-v="users">取消</button><button class="btn btn-primary" data-act="u-add">确认新增</button>`;
  }else if(userTab==='perm'){
    let P={items:[],viewer:{}};
    try{P=await api('/api/perms');}catch(e){toast('读取权限失败：'+e.message);}
    body+=`<div class="field-tip" style="margin-bottom:10px">管理员拥有全部权限。勾选「只读成员」这一列，保存后立即生效。</div>
      <table class="utbl"><thead><tr><th>功能</th><th style="text-align:center">管理员</th><th style="text-align:center">只读成员</th></tr></thead><tbody>
      <tr><td>查看报告 / 样张</td><td style="text-align:center" class="u-ok">✓</td><td style="text-align:center" class="u-ok">✓</td></tr>
      ${P.items.map(it=>`<tr><td>${esc(it.label)}</td><td style="text-align:center" class="u-ok">✓</td>
        <td style="text-align:center"><input type="checkbox" class="perm-cb" data-k="${it.key}" ${P.viewer[it.key]?'checked':''} style="width:16px;height:16px;accent-color:#5b7cfa;cursor:pointer"></td></tr>`).join('')}
      <tr><td>账号与权限管理</td><td style="text-align:center" class="u-ok">✓</td><td style="text-align:center" class="u-no">—</td></tr>
      </tbody></table>`;
    foot+=`<button class="btn btn-primary" data-act="u-perm-save">保存权限</button>`;
  }else{
    body+=`<div class="kv" style="margin-bottom:14px"><dt>账号</dt><dd>${esc(ME.account)}</dd><dt>角色</dt><dd>${roleLabel(ME.role)}</dd></div>${pwdFields()}`;
    foot+=`<button class="btn btn-primary" data-act="u-mypwd-save">保存新密码</button>`;
  }
  modal('👤 用户权限设置',body,foot,true);
}
document.addEventListener('click',async e=>{
  const el=e.target.closest('[data-act^="u-"]');
  if(!el)return;
  e.preventDefault();
  const a=el.dataset.act,v=el.dataset.v,n=el.dataset.n;
  try{
    if(a==='u-menu'){userMenuModal();}
    else if(a==='u-tab'){userTab=v;userAdminModal();}
    else if(a==='u-logout'){
      if(!await uiConfirm('确定退出登录？',{title:'退出登录',ok:'退出'}))return;
      await fetch('/api/auth/logout',{method:'POST',credentials:'same-origin'});location.href='/login';
    }
    else if(a==='u-mypwd-save'){
      const p1=$('#pwNew').value,p2=$('#pwNew2').value;
      if(p1.length<4){toast('新密码至少 4 位');return;}
      if(p1!==p2){toast('两次新密码不一致');return;}
      await jsonApi('POST','/api/auth/password',{new:p1});
      toast('密码已修改');closeModal();
    }
    else if(a==='u-add'){
      await jsonApi('POST','/api/users',{account:$('#nuAccount').value,name:$('#nuName').value||$('#nuAccount').value,password:$('#nuPwd').value,role:$('#nuRole').value});
      toast('已新增用户');userTab='users';userAdminModal();
    }
    else if(a==='u-pwd'){
      const p=await uiNewPassword('给 '+esc(n)+' 设新密码');if(!p)return;
      await jsonApi('PATCH','/api/users/'+v,{password:p});toast('密码已修改，该账号需重新登录');
    }
    else if(a==='u-status'){
      const s=el.dataset.s;
      if(s==='停用'&&!await uiConfirm('停用账号 '+n+'？停用后马上掉线，不能登录，可再启用。',{title:'停用账号',ok:'停用',danger:true}))return;
      await jsonApi('PATCH','/api/users/'+v,{status:s});toast('已'+(s==='停用'?'停用':'启用'));userAdminModal();
    }
    else if(a==='u-del'){
      if(!await uiConfirm('删除账号 '+n+'？删除后不能再登录，且不能恢复。',{title:'删除账号',ok:'删除',danger:true}))return;
      await jsonApi('DELETE','/api/users/'+v);toast('已删除');userAdminModal();
    }
    else if(a==='u-perm-save'){
      const viewer={};document.querySelectorAll('.perm-cb').forEach(cb=>viewer[cb.dataset.k]=cb.checked?1:0);
      await jsonApi('PUT','/api/perms',{viewer});toast('权限已保存，只读成员刷新页面后生效');
    }
  }catch(err){toast(err.message||'操作失败');}
});
document.addEventListener('change',async e=>{
  const el=e.target;
  if(el.dataset.act!=='u-role')return;
  try{await jsonApi('PATCH','/api/users/'+el.dataset.v,{role:el.value});toast('角色已改为 '+roleLabel(el.value));}
  catch(err){toast(err.message||'修改失败');userAdminModal();}
});


/* ---------- 状态 ---------- */
const PAGE_SIZE_OPTS=[12,24,36,48,96];
const state = {
  module:'photos', view:'grid', role:'all', brand:'all', platform:'all', cam:'all', report:'all',
  rtype:'all', sort:'shot-desc', q:'', page:1, pageSize:24,
  selected:new Set(), drawer:null, hintClosed:false, photoFolder:null, folderIndexQuery:''
};
/* 对比样张里挂不上报告的，单独收进这个文件夹。键不用展示名。 */
const UNLINKED_FOLDER='__unlinked__';
function isPhotoModule(){return state.module==='photos'||state.module==='archive';}
function atFolderIndex(){return state.module==='photos'&&!state.photoFolder;}
function comparePhotos(){return PHOTOS.filter(p=>p.library!=='archive');}
function archivePhotos(){return PHOTOS.filter(p=>p.library==='archive');}
function photoPool(){return state.module==='archive'?archivePhotos():comparePhotos();}

/* ---------- 工具 ---------- */
const $=s=>document.querySelector(s);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function tblRole(role){const lab=(ROLES[role]||{label:role||'未标注'}).label;return `<span class="tbl-role ${role||''}">${lab}</span>`;}
function toast(msg){
  document.querySelectorAll('.toast').forEach(t=>t.remove());
  const el=document.createElement('div');el.className='toast';el.textContent=msg;document.body.appendChild(el);
  setTimeout(()=>el.remove(),2200);
}
function sceneLabel(s){if(!s) return '未标场景'; return (SCENES[s]||{label:s}).label;}
function sizeMB(p){
  const raw=String((p&&p.size)!=null?p.size:p||'');
  const m=raw.match(/([\d.]+)\s*(KB|MB|GB|B)?/i);
  if(!m) return 0;
  const n=parseFloat(m[1]); if(!isFinite(n)) return 0;
  const u=(m[2]||'MB').toUpperCase();
  if(u==='GB') return n*1024;
  if(u==='KB') return n/1024;
  if(u==='B') return n/(1024*1024);
  return n;
}
function formatMB(n){
  n=Number(n)||0;
  if(n>0 && n<0.05) return '<0.1';
  return (Math.round(n*10)/10).toFixed(1);
}
function dateOnly(s){return String(s||'').slice(0,10);}
function daysAgoISO(n){const d=new Date();d.setDate(d.getDate()-n);const p=x=>String(x).padStart(2,'0');return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate());}
function currentYearMonth(){const d=new Date();return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0');}
function findPhoto(id){const k=String(id);return PHOTOS.find(p=>String(p.id)===k);}
function findReport(id){const k=String(id);return REPORTS.find(r=>String(r.id)===k);}
function reportOf(p){return p.report?findReport(p.report):null;}
function photosOf(r){return (r.photos||[]).map(findPhoto).filter(Boolean);}
function uniq(arr){return [...new Set(arr)];}
function clock(){
  const el=$('#tbClock'); if(!el) return;
  const d=new Date(),p=n=>String(n).padStart(2,'0');
  el.textContent=`${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function ico(name){
  const svg=(body)=>`<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const paths={
    folder:'<path d="M4 7.5A1.5 1.5 0 0 1 5.5 6H9l1.6 1.6H18.5A1.5 1.5 0 0 1 20 9.1V17.5A1.5 1.5 0 0 1 18.5 19h-13A1.5 1.5 0 0 1 4 17.5V7.5z"/>',
    image:'<rect x="4" y="5" width="16" height="14" rx="2"/><circle cx="9" cy="10" r="1.3"/><path d="m4 16 4.2-4.2a1 1 0 0 1 1.4 0L14 16"/><path d="m13 14.5 1.6-1.6a1 1 0 0 1 1.4 0L20 16.5"/>',
    user:'<circle cx="12" cy="8" r="3"/><path d="M5.5 19c1.2-3.2 3.5-4.8 6.5-4.8s5.3 1.6 6.5 4.8"/>',
    users:'<circle cx="9" cy="7.5" r="3.3"/><path d="M2 20v-2a4 4 0 0 1 4-4h6a4 4 0 0 1 4 4v2M16 4.4a3.3 3.3 0 0 1 0 6.2M22 20v-2a4 4 0 0 0-3-3.9"/>',
    database:'<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    chevron:'<path d="m9 6 6 6-6 6"/>',
    layers:'<path d="m12 4 8 4-8 4-8-4 8-4z"/><path d="m4 12 8 4 8-4"/><path d="m4 16 8 4 8-4"/>',
    doc:'<path d="M7 3.5h6.5L19 9v11.5H7z"/><path d="M13.5 3.5V9H19"/>',
    box:'<path d="M4 8 12 4l8 4v8l-8 4-8-4z"/><path d="M12 12v8"/><path d="M4 8l8 4 8-4"/>',
    clock:'<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 2"/>'
  };
  return svg(paths[name]||paths.folder);
}

/* ---------- 侧栏 ---------- */
function renderSidebar(){
  const isP=isPhotoModule();
  const isArch=state.module==='archive';
  const pool=photoPool();
  const roleCounts={all:pool.length};
  ROLE_ORDER.forEach(k=>roleCounts[k]=pool.filter(p=>p.role===k).length);
  const cmpN=comparePhotos().length;
  const archN=archivePhotos().length;

  const nav=`<ul class="nav-list">
    <li class="nav-item ${state.module==='photos'?'active':''}" data-act="module" data-v="photos">
      <span class="nv-ico">${ico('folder')}</span>
      <span class="nv-main"><span class="nv-name">样张管理</span><span class="nv-sub">调试样张与参数</span></span>
      <span class="nv-num">${cmpN}</span>
    </li>
    <li class="nav-item ${state.module==='reports'?'active':''}" data-act="module" data-v="reports">
      <span class="nv-ico">${ico('doc')}</span>
      <span class="nv-main"><span class="nv-name">报告管理</span><span class="nv-sub">PDF 对比测试报告</span></span>
      <span class="nv-num">${REPORTS.length}</span>
    </li>
    <li class="nav-item ${isArch?'active':''}" data-act="module" data-v="archive">
      <span class="nv-ico">${ico('box')}</span>
      <span class="nv-main"><span class="nv-name">非对比样张库</span><span class="nv-sub">备份仓 · 不挂报告</span></span>
      <span class="nv-num">${archN}</span>
    </li>
  </ul>`;

  const roleSec = isP ? `
    <div class="side-label">类别归属 <span class="side-count">${pool.length}</span></div>
    <div class="pill-list">
      ${Object.keys(ROLES).map(k=>{
        const n=k==='all'?pool.length:roleCounts[k];
        return `<div class="pill-row ${state.role===k?'active':''}" data-act="role" data-v="${k}">
        <i class="dot ${k}"></i><span class="pr-name">${ROLES[k].label}${k==='all'?'样张':''}</span><span class="pr-n">${n}</span></div>`;
      }).join('')}
    </div>` : `
    <div class="side-label">对比方向 <span class="side-count">${REPORTS.length}</span></div>
    <div class="pill-list">
      ${[['all','全部报告',REPORTS.length],['b','有基准 · 开发调优',REPORTS.filter(r=>r.type.startsWith('有基准')).length],['a','无基准 · 市场对比',REPORTS.filter(r=>r.type.startsWith('无基准')).length]]
        .map(([k,l,n])=>`<div class="pill-row ${state.rtype===k?'active':''}" data-act="rtype" data-v="${k}">
        <i class="dot ${k==='b'?'ref':k==='a'?'rival':'all'}"></i><span class="pr-name">${l}</span><span class="pr-n">${n}</span></div>`).join('')}
    </div>`;

  const shortcutSec = isP ? '' : `
    <div class="side-div"></div>
    <div class="side-label">快捷入口</div>
    <div class="pill-list">
      <div class="pill-row" data-act="rtype" data-v="all"><i class="dot all"></i><span class="pr-name">全部报告</span><span class="pr-n">${REPORTS.length}</span></div>
      <div class="pill-row" data-act="recent"><i class="dot ours"></i><span class="pr-name">近 7 天新增</span><span class="pr-n">${REPORTS.filter(r=>r.date>=daysAgoISO(7)).length}</span></div>
    </div>`;

  const totalMB=formatMB(PHOTOS.reduce((a,p)=>a+sizeMB(p),0));
  const pdfMB=formatMB(REPORTS.reduce((a,r)=>a+sizeMB(r),0));
  const lastShot=PHOTOS.length?dateOnly([...PHOTOS].map(p=>p.shot).filter(Boolean).sort().reverse()[0]):'—';
  const compareRoles=ROLE_ORDER.map(k=>`${ROLES[k].label} ${isArch?comparePhotos().filter(p=>p.role===k).length:roleCounts[k]} 张`).join(' · ');
  const stat=`<div class="stat-mini">
    <div class="sm-row"><span>对比样张</span><b>${cmpN} 张</b></div>
    <div class="sm-row"><span>非对比备份</span><b>${archN} 张</b></div>
    <div class="sm-bar${cmpN?' has-samples':''}" role="img" aria-label="${esc(compareRoles)}" title="${esc(compareRoles)}"></div>
    <div class="sm-row"><span>原始文件</span><b>${totalMB} MB</b></div>
    <div class="sm-row"><span>PDF 报告</span><b>${REPORTS.length} 份 · ${pdfMB} MB</b></div>
    <div class="sm-row"><span>最近拍摄</span><b>${esc(lastShot||'—')}</b></div>
  </div>`;

  $('#sidebar').innerHTML = `<div class="side-sec side-nav">${nav}</div>
    <div class="side-sec side-grow">${roleSec}${shortcutSec}</div>
    <div class="side-bottom">
      <div class="side-sec side-stat">${stat}</div>
      <div class="side-foot">数据来自本机库 · 仅显示真实文件</div>
    </div>`;
}

function photoFacetHTML(){
  if(!isPhotoModule()) return '';
  const isArch=state.module==='archive';
  const pool=photoPool();
  const brands=uniq(pool.map(p=>p.brand).filter(Boolean)).sort((a,b)=>a.localeCompare(b,'zh'));
  const plats=uniq(pool.map(p=>p.platform).filter(Boolean)).sort((a,b)=>a.localeCompare(b,'zh'));
  const cams=uniq(pool.map(p=>p.cam).filter(Boolean)).sort((a,b)=>a.localeCompare(b,'zh'));
  const reports=uniq(comparePhotos().map(p=>{
    const rp=reportOf(p);
    return rp?((rp.name||'').replace(/\.pdf$/i,'')):(p.report||'');
  }).filter(Boolean)).sort((a,b)=>a.localeCompare(b,'zh'));
  const opt=(v,lab,cur)=>`<option value="${esc(v)}" ${cur===v?'selected':''}>${esc(lab)}</option>`;
  const sel=(act,inner)=>`<select class="tb-select" data-act="${act}">${inner}</select>`;
  return [
    isArch?'':sel('f-report',`<option value="all">全部报告</option>${reports.map(b=>opt(b,b,state.report)).join('')}`),
    sel('f-brand',`<option value="all">全部品牌</option>${brands.map(b=>opt(b,b,state.brand)).join('')}`),
    sel('f-platform',`<option value="all">全部平台</option>${plats.map(b=>opt(b,b,state.platform)).join('')}`),
    sel('f-cam',`<option value="all">全部摄像头像素</option>${cams.map(b=>opt(b,b,state.cam)).join('')}`)
  ].join('');
}

/* ---------- 工具条 ---------- */
function renderToolbar(){
  const isP=isPhotoModule();
  const isArch=state.module==='archive';
  const folderIdx=atFolderIndex();
  const sorts = folderIdx
    ? [['shot-desc','最新上传 ↓'],['shot-asc','最早上传 ↑'],['name','参数组 A→Z'],['size-desc','文件体积 ↓'],['count-desc','张数 ↓']]
    : (isP
    ? [['shot-desc','拍摄时间 ↓'],['shot-asc','拍摄时间 ↑'],['name','文件名 A→Z'],['size-desc','文件大小 ↓'],['role','类别']]
    : [['date-desc','生成日期 ↓'],['date-asc','生成日期 ↑'],['name','报告名 A→Z'],['pages-desc','页数 ↓']]);
  const searchPh=folderIdx?'搜索 平台_像素 / 品牌 / 报告':(isP?'搜索文件名 / 品牌 / 镜头 / 场景':'搜索报告名 / 对比对象 / 场景');
  const importBtn=isArch
    ?`<button class="btn btn-primary btn-sm" data-act="import">＋ 导入样张</button>`
    :(isP
      ?`<button class="btn btn-primary btn-sm" data-act="import">＋ 导入数图</button>`
      :`<button class="btn btn-primary btn-sm" data-act="import-pdf">＋ 导入 PDF</button>`);
  const selBtns=`<button class="btn btn-ghost btn-sm" data-act="sel-page" title="${folderIdx?'勾选当前页各行内全部样张':(isP?'勾选当前页全部样张':'勾选当前页全部报告')}">本页全选</button>
      <button class="btn btn-ghost btn-sm" data-act="sel-all" title="${isP?'勾选当前筛选下全部样张（跨页）':'勾选当前筛选下全部报告（跨页）'}">全选</button>`;
  const glass=`<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.2-3.2"/></svg>`;
  const act=document.getElementById('topActions');
  if(act){
    act.innerHTML=`
      <div class="view-seg">
        <button type="button" class="view-btn ${state.view==='grid'?'active':''}" data-act="view" data-v="grid">${isP?'宫格':'卡片'}</button>
        <button type="button" class="view-btn ${state.view==='table'?'active':''}" data-act="view" data-v="table">列表</button>
      </div>
      ${selBtns}
      <button class="btn btn-ghost btn-sm" data-act="export">导出清单</button>
      ${importBtn}`;
  }
  $('#toolbar').innerHTML=`
    <div class="filter-bar">
      <div class="search-wrap"><span class="s-ico">${glass}</span>
        <input class="search-input" id="searchInput" type="text" aria-label="${searchPh}${folderIdx?' / 编号':''}" placeholder="${searchPh}" value="${esc(state.q)}">
      </div>
      ${photoFacetHTML()}
      <button type="button" class="btn-reset" data-act="reset-filter">重置</button>
      <select class="tb-select tb-sort" id="sortSel">
        ${sorts.map(([v,l])=>`<option value="${v}" ${state.sort===v?'selected':''}>${l}</option>`).join('')}
      </select>
    </div>`;
}

/* ---------- 过滤 / 排序 ---------- */
function photoFacetMatch(p){
  if(state.role!=='all'&&p.role!==state.role)return false;
  if(state.module!=='archive'&&state.report!=='all'){
    const rp=reportOf(p);
    const lab=rp?((rp.name||'').replace(/\.pdf$/i,'')):(p.report||'');
    if(lab!==state.report)return false;
  }
  if(state.brand!=='all'&&p.brand!==state.brand)return false;
  if(state.platform!=='all'&&p.platform!==state.platform)return false;
  if(state.cam!=='all'&&p.cam!==state.cam)return false;
  return true;
}
function photoTextMatch(p){
   if(!state.q)return true;
   const q=state.q.toLowerCase();
   const hay=[p.name,p.brand,p.platform,p.cam,p.isp,p.lens,p.note,(ROLES[p.role]||{}).label||'',sceneLabel(p.scene),p.res,p.shot,p.report].join(' ').toLowerCase();
   return hay.includes(q);
}
function searchNormalize(value){return String(value||'').normalize('NFKC').toLowerCase().replace(/\s+/g,'');}
function photoParamSeg(value){
  const s=String(value||'').trim();
  return s||PARAM_MISSING;
}
/** 组标题字段：同组内先取众数，众数并列则按样张顺序先出现的值。 */
function stableParamValue(photos,pick){
  const order=[];
  const counts=new Map();
  (photos||[]).forEach(p=>{
    const v=String(pick(p)||'').trim();
    if(!v)return;
    if(!counts.has(v)){counts.set(v,0);order.push(v);}
    counts.set(v,counts.get(v)+1);
  });
  if(!order.length)return '';
  let best=order[0],bestN=counts.get(best)||0;
  order.forEach(v=>{
    const n=counts.get(v)||0;
    if(n>bestN){bestN=n;best=v;}
  });
  return best;
}
function folderParamTitle(photos){
  const platform=stableParamValue(photos,p=>p.platform);
  const cam=stableParamValue(photos,p=>p.cam);
  const isp=stableParamValue(photos,p=>p.isp);
  return [platform,cam,isp].map(photoParamSeg).join('_');
}
function paramTitleAllMissing(param){
  const segs=String(param||'').split('_');
  return !segs.length||segs.every(s=>!s||s===PARAM_MISSING);
}
function chipPlatformName(platform){
  const p=String(platform||'').trim();
  if(!p)return '';
  return p.replace(/\d+\s*[wW万]/g,'').replace(/\s+/g,'').trim()||p;
}
/** 对比库展示/分组用名称：客户·基准用品牌名；有平台时用平台名（全志/BK，不带多少 W）。 */
function folderDisplayName(f){
  const photos=f.matchedPhotos||f.photos||[];
  const param=f.title||folderParamTitle(photos);
  const brand=folderBrandLabel(f);
  const role=folderBucketRole(f);
  if(paramTitleAllMissing(param))return brand!=='未标品牌'?brand:param;
  if(role==='client'||role==='ref')return brand!=='未标品牌'?brand:param;
  const platform=chipPlatformName(f.platform||stableParamValue(photos,p=>p.platform));
  if(platform)return platform;
  return param;
}
function folderCardSpecLine(f){
  const photos=f.matchedPhotos||f.photos||[];
  const param=f.title||folderParamTitle(photos);
  return paramTitleAllMissing(param)?'':param;
}
/** 卡片主标题：品牌/客户名；副标题见 folderCardSpecLine（平台_像素等）。 */
function folderCardBrandName(f){
  return folderBrandLabel(f);
}
function folderLatestShot(photos){
  const shots=(photos||[]).map(p=>String(p.shot||'').trim()).filter(Boolean);
  return shots.length?shots.sort((a,b)=>b.localeCompare(a))[0]:'';
}
function sortFolderCards(folders){
  return [...(folders||[])].sort((a,b)=>{
    const da=folderLatestShot(a.matchedPhotos||a.photos)||((a.report&&a.report.date)||'');
    const db=folderLatestShot(b.matchedPhotos||b.photos)||((b.report&&b.report.date)||'');
    if(da!==db)return db.localeCompare(da);
    return (a.title||'').localeCompare(b.title||'','zh');
  });
}
function parsePixelW(text){
  const m=String(text||'').match(/(\d+)\s*[wW万]/);
  return m?Number(m[1]):0;
}
/** 我们文件夹：像素小的在左（30W 在 800W 前），不按参数组名称拆行。 */
function folderPixelSortKey(f){
  const cam=parsePixelW(f.cam);
  const isp=parsePixelW(f.isp);
  const title=parsePixelW(f.title);
  return cam||isp||title||99999;
}
function sortOursFolderStrip(folders){
  return [...(folders||[])].sort((a,b)=>{
    const la=folderLatestShot(a.matchedPhotos||a.photos)||'';
    const lb=folderLatestShot(b.matchedPhotos||b.photos)||'';
    if(la!==lb)return lb.localeCompare(la);
    return (a.title||'').localeCompare(b.title||'','zh');
  });
}
function folderRowLatestShot(folders){
  const latest=sortFolderCards(folders).map(f=>folderLatestShot(f.matchedPhotos||f.photos)).filter(Boolean)[0];
  if(latest)return latest;
  return (folders||[]).map(f=>((f.report&&f.report.date)||'')).filter(Boolean).sort((a,b)=>b.localeCompare(a))[0]||'';
}
function folderCoverPhotos(f){
  return sortPhotosShotDesc((f&&f.matchedPhotos)||(f&&f.photos)||[]).slice(0,3);
}
function sortPhotosShotDesc(list){
  return [...(list||[])].sort((a,b)=>(b.shot||'').localeCompare(a.shot||'')||(a.name||'').localeCompare(b.name||'','zh'));
}
/* 对比样张按「同一报告里的一边」分组：(task_key, vendor, platform, camera)。不按整份报告，也不按「第N屏」拆。 */
const SIDE_SEP='~';
const SIDE_FOLDER_NAMES={};
function sideParts(task, vendor, platform, cam){
  return {
    task:String(task||'').trim(),
    vendor:String(vendor||'').trim(),
    platform:String(platform||'').trim(),
    cam:String(cam||'').trim()
  };
}
function sideKey(s){
  return [s.task,s.vendor,s.platform,s.cam].map(x=>encodeURIComponent(x||'')).join(SIDE_SEP);
}
function parseSideKey(key){
  const parts=String(key||'').split(SIDE_SEP);
  if(parts.length<4)return null;
  const dec=x=>{try{return decodeURIComponent(x);}catch(_){return x;}};
  return sideParts(dec(parts[0]), dec(parts[1]), dec(parts[2]), parts.slice(3).map(dec).join(SIDE_SEP));
}
[
  ['emx5ucxvk5euw','魔样','杰理','30W','魔样杰理30W261202'],
  ['emx5ucxvk5euw','微克','杰理','30W','微克30W261202'],
  ['emwudtzlbz38c','魔样','BK','800W','魔样BK200W插值800W261124a'],
  ['emwudtzlbz38c','青橙','泰芯','800W','青橙800W261124a'],
  ['emwpzty9zj9c7','魔样','BK','800W','魔样BK800W261121'],
  ['emwpzty9zj9c7','魔样','全志','800W','魔样全志800W261121'],
  ['emwpzty9zj9c7','青橙','全志','800W','青橙全志800W261121'],
  ['emwna01s70v0t','魔样APP增强','BK','800W','魔样APP增强BK800W261119'],
  ['emwna01s70v0t','青橙','泰芯','800W','青橙800W261119'],
  ['emwj2zavk24d1','魔样','BK','800W','魔样BK800W261116'],
  ['emwj2zavk24d1','拓步','泰芯','800W','拓步800W261116'],
  ['emwj2zavk24d1','青橙','泰芯','800W','青橙800W261116'],
  ['emw1wsqe76yrj','魔样','BK','100W','魔样BK100W2611141722'],
  ['emw1wsqe76yrj','申聚','申聚','100W','申聚100W2611141722'],
  ['emw1urcbgwc1u','魔样','BK','800W','魔样BK800W2611041625'],
  ['emw1urcbgwc1u','青橙','泰芯','800W','青橙800W2611041625'],
  ['emvls7td24xw0','魔样','BK','800W','魔样BK800W2026102401'],
  ['emvls7td24xw0','苹果','','','苹果2026102401']
].forEach(([task,vendor,platform,cam,name])=>{
  SIDE_FOLDER_NAMES[sideKey(sideParts(task,vendor,platform,cam))]=name;
});
function photoTaskKey(p){
  if(!p||p.library==='archive')return '';
  const tk=String(p.task_key||'').trim();
  if(tk){
    const byTask=findReport(tk);
    return byTask?String(byTask.task_key||byTask.id):tk;
  }
  const rp=reportOf(p);
  if(rp)return String(rp.task_key||rp.id);
  const rep=String(p.report||'').trim();
  if(rep){
    const byReport=findReport(rep);
    if(byReport)return String(byReport.task_key||byReport.id);
  }
  return '';
}
function photoSide(p){
  const task=photoTaskKey(p);
  if(!task)return null;
  return sideParts(task, p.brand, p.platform, p.cam);
}
function photoFolderKey(p){
  const side=photoSide(p);
  return side?sideKey(side):'';
}
function reportDateCode(r){
  const title=String(r?reportCoverTitle(r):'').replace(/\s+/g,'');
  const m=/(?:^|\D)(\d{10}|\d{6}[A-Za-z]?)$/.exec(title);
  return m?m[1]:'';
}
function tokenIn(text, token){
  return !!(token&&String(text||'').includes(token));
}
/* 表里没有的新报告：品牌 + 同报告里才能分开的平台/像素 + 标题末尾日期码。平台已写在品牌里就不再重复。 */
function autoSideTitle(side, siblings, report){
  const brand=side.vendor||'未标品牌';
  const bits=[brand];
  const platform=side.platform;
  const sameBrandCam=(siblings||[]).some(s=>s.vendor===side.vendor&&s.cam===side.cam&&s.platform!==platform);
  if(platform&&!tokenIn(brand, platform)&&sameBrandCam)bits.push(platform);
  const cam=side.cam;
  if(cam&&!tokenIn(bits.join(''), cam)&&!tokenIn(brand, cam))bits.push(cam);
  const date=reportDateCode(report);
  if(date)bits.push(date);
  return bits.join('')||(side.task||'未命名');
}
function titledSides(sides){
  const list=(sides||[]).map(side=>{
    const key=sideKey(side);
    const known=SIDE_FOLDER_NAMES[key]||'';
    const others=(sides||[]).filter(s=>sideKey(s)!==key);
    return {
      side, key, known:!!known,
      title:known||autoSideTitle(side, others, findReport(side.task)),
      date:reportDateCode(findReport(side.task))
    };
  });
  const buckets=new Map();
  list.forEach(row=>{
    if(!buckets.has(row.title))buckets.set(row.title,[]);
    buckets.get(row.title).push(row);
  });
  buckets.forEach(group=>{
    if(group.length<2)return;
    group.forEach(row=>{
      if(row.known)return;
      const platform=row.side.platform;
      const cam=row.side.cam;
      const brand=row.side.vendor||'未标品牌';
      const extra=platform&&!tokenIn(row.title, platform)?platform:(cam&&!tokenIn(row.title, cam)?cam:row.side.task.slice(-4));
      const bits=[brand];
      if(extra&&!tokenIn(brand, extra))bits.push(extra);
      if(cam&&extra!==cam&&!tokenIn(bits.join(''), cam))bits.push(cam);
      if(row.date)bits.push(row.date);
      row.title=bits.join('');
    });
  });
  return list;
}
function folderDisplayTitle(key){
  if(!key)return '';
  const found=indexSideFolders(comparePhotos()).find(f=>f.key===key);
  if(found)return found.title;
  return key===UNLINKED_FOLDER?'未关联报告':String(key);
}
const FOLDER_MODEL_OVERRIDES={
  '魔样杰理30W261202':'杰理 30W',
  '魔样BK200W插值800W261124a':'BK200W 插值800W',
  '魔样APP增强BK800W261119':'APP增强 BK800W',
};
function folderModel(title, vendor, side, code, key){
  if(SIDE_FOLDER_NAMES[key]===title&&Object.hasOwn(FOLDER_MODEL_OVERRIDES,title))return FOLDER_MODEL_OVERRIDES[title];
  const base=code?title.slice(0,-code.length):title;
  const text=vendor&&base.startsWith(vendor)?base.slice(vendor.length):base;
  const model=text.replace(/^[\s·_/-]+|[\s·_/-]+$/g,'');
  const metadata=side?uniq([side.platform,side.cam].filter(Boolean)).join(' '):'';
  return model||metadata||title;
}
function folderRole(photos){
  const roles=uniq(photos.map(p=>{
    const raw=p.role_raw;
    if(raw==='reference')return 'ref';
    return ROLE_ORDER.includes(raw)?raw:'unknown';
  }));
  if(roles.length>1)return {key:'mixed',label:'混合'};
  const key=roles[0]||'unknown';
  return {key,label:ROLES[key]?.label||'未标注'};
}
function folderBrandLabel(f){
  return f.vendor||(f.photoBrands&&f.photoBrands.length===1?f.photoBrands[0]:'')||'未标品牌';
}
function folderBucketRole(f){
  const k=f.role&&f.role.key;
  if(COMPARE_SECTION_ORDER.includes(k))return k;
  const counts=new Map();
  (f.matchedPhotos||f.photos||[]).forEach(p=>{
    const raw=p.role_raw=== 'reference'?'ref':p.role;
    const r=raw==='ref'?'ref':(COMPARE_SECTION_ORDER.includes(raw)?raw:'unknown');
    if(r!=='unknown')counts.set(r,(counts.get(r)||0)+1);
  });
  let best='',bestN=0;
  counts.forEach((n,r)=>{if(n>bestN){bestN=n;best=r;}});
  return COMPARE_SECTION_ORDER.includes(best)?best:'rival';
}
function buildCompareSections(folders){
  const sections=[];
  const byRole=new Map();
  (folders||[]).forEach(f=>{
    const r=folderBucketRole(f);
    if(r==='ours')return;
    if(!byRole.has(r))byRole.set(r,[]);
    byRole.get(r).push(f);
  });
  COMPARE_SECTION_ORDER.forEach(role=>{
    if(role==='ours')return;
    const list=byRole.get(role);
    if(!list||!list.length)return;
    if(role==='ref'){
      sections.push({role,label:COMPARE_SECTION_LABEL[role],brand:'',folders:sortFolderCards(list)});
      return;
    }
    const byBrand=new Map();
    list.forEach(f=>{
      const b=folderBrandLabel(f);
      if(!byBrand.has(b))byBrand.set(b,[]);
      byBrand.get(b).push(f);
    });
    [...byBrand.keys()].sort((a,b)=>{
      const la=folderRowLatestShot(byBrand.get(a));
      const lb=folderRowLatestShot(byBrand.get(b));
      return lb.localeCompare(la)||a.localeCompare(b,'zh');
    }).forEach(brand=>{
      sections.push({role,label:COMPARE_SECTION_LABEL[role],brand,folders:sortFolderCards(byBrand.get(brand))});
    });
  });
  return sections;
}
function sortPhotos(a){
  const s=state.sort;
  if(s==='shot-desc')a.sort((x,y)=>y.shot.localeCompare(x.shot));
  else if(s==='shot-asc')a.sort((x,y)=>x.shot.localeCompare(y.shot));
  else if(s==='name')a.sort((x,y)=>x.name.localeCompare(y.name,'zh'));
  else if(s==='size-desc')a.sort((x,y)=>sizeMB(y)-sizeMB(x));
  else if(s==='role')a.sort((x,y)=>ROLE_ORDER.indexOf(x.role)-ROLE_ORDER.indexOf(y.role)||y.shot.localeCompare(x.shot));
  return a;
}
function sortFolders(list){
  const s=state.sort;
  const byDate=(x,y,dir)=>{
    if(x.unlinked!==y.unlinked)return x.unlinked?1:-1;
    const da=folderLatestShot(x.matchedPhotos||x.photos)||((x.report&&x.report.date)||'');
    const db=folderLatestShot(y.matchedPhotos||y.photos)||((y.report&&y.report.date)||'');
    if(da!==db)return dir==='asc'?da.localeCompare(db):db.localeCompare(da);
    return x.title.localeCompare(y.title,'zh');
  };
  if(s==='shot-asc')list.sort((x,y)=>byDate(x,y,'asc'));
  else if(s==='name')list.sort((x,y)=>x.title.localeCompare(y.title,'zh'));
  else if(s==='size-desc')list.sort((x,y)=>y.sizeMB-x.sizeMB||x.title.localeCompare(y.title,'zh'));
  else if(s==='count-desc')list.sort((x,y)=>y.count-x.count||x.title.localeCompare(y.title,'zh'));
  else list.sort((x,y)=>byDate(x,y,'desc'));
  return list;
}
/* 一份报告按对比的每一边一个文件夹。已有 8 份用固定名单；新报告才按品牌/平台/像素现起名。文件仍挂在原 task_key 上。 */
function indexSideFolders(photos){
  const map=new Map();
  (photos||[]).forEach(p=>{
    const side=photoSide(p);
    const key=side?sideKey(side):UNLINKED_FOLDER;
    if(!map.has(key))map.set(key,{key, side, photos:[]});
    map.get(key).photos.push(p);
  });
  const linked=[...map.values()].filter(g=>g.side);
  const byTask=new Map();
  linked.forEach(g=>{
    if(!byTask.has(g.side.task))byTask.set(g.side.task,[]);
    byTask.get(g.side.task).push(g.side);
  });
  return [...map.values()].map(g=>{
    const unlinked=!g.side;
    const r=unlinked?null:findReport(g.side.task);
    const photoBrands=uniq(g.photos.map(p=>p.brand).filter(Boolean));
    const vendor=unlinked?(photoBrands.length===1?photoBrands[0]:''):g.side.vendor;
    const title=folderParamTitle(g.photos);
    const reportTitle=r?reportCoverTitle(r):(unlinked?'':(g.side.task||''));
    const dateCode=reportDateCode(r);
    const code=dateCode&&title.endsWith(dateCode)?dateCode:'';
    return {
      key:g.key,
      task_key:unlinked?'':g.side.task,
      vendor,
      platform:unlinked?'':g.side.platform,
      cam:unlinked?'':g.side.cam,
      title,
      model:title,
      code,
      role:folderRole(g.photos),
      reportTitle,
      photos:g.photos,
      photoBrands,
      report:r,
      unlinked
    };
  });
}
function buildPhotoFolders(){
  const q=searchNormalize(state.q);
  const folders=indexSideFolders(comparePhotos()).flatMap(f=>{
    const shown=folderDisplayName(f);
    if(q&&![f.title,shown,f.model,f.reportTitle,f.report?.name,f.vendor,...f.photoBrands].some(value=>searchNormalize(value).includes(q)))return [];
    const photos=f.photos.filter(photoFacetMatch);
    if(!photos.length)return [];
    return [{...f, matchedPhotos:photos, count:photos.length, sizeMB:photos.reduce((sum,p)=>sum+sizeMB(p),0)}];
  });
  return sortFolders(folders);
}
function buildFolderRows(){
  const folders=buildPhotoFolders();
  const oursStrip=sortOursFolderStrip(folders.filter(f=>folderBucketRole(f)==='ours'));
  const namePool=folders.filter(f=>folderBucketRole(f)!=='ours');
  const rows=[];
  const byTitle=new Map();
  const unlinked=[];
  namePool.forEach(f=>{
    if(f.unlinked||!f.task_key){unlinked.push(f);return;}
    const key=folderBrandLabel(f)||folderDisplayName(f)||String(f.key||'');
    if(!byTitle.has(key))byTitle.set(key,[]);
    byTitle.get(key).push(f);
  });
  byTitle.forEach((list,titleKey)=>{
    const sorted=sortFolderCards(list);
    const reports=uniq(sorted.map(f=>findReport(f.task_key)).filter(Boolean));
    rows.push({
      key:titleKey,
      title:titleKey,
      report:reports.length===1?reports[0]:null,
      reports,
      sections:buildCompareSections(sorted),
      folders:sorted,
      count:sorted.reduce((sum,f)=>sum+f.count,0),
      latest:folderRowLatestShot(sorted)
    });
  });
  if(unlinked.length){
    const sorted=sortFolderCards(unlinked);
    rows.push({
      key:UNLINKED_FOLDER,
      title:'未关联报告',
      report:null,
      reports:[],
      sections:buildCompareSections(sorted),
      folders:sorted,
      count:sorted.reduce((sum,f)=>sum+f.count,0),
      latest:folderRowLatestShot(sorted),
      unlinked:true
    });
  }
  rows.sort((a,b)=>{
    if(a.unlinked!==b.unlinked)return a.unlinked?1:-1;
    const la=a.latest||((a.report&&a.report.date)||'');
    const lb=b.latest||((b.report&&b.report.date)||'');
    if(la!==lb)return lb.localeCompare(la);
    return a.title.localeCompare(b.title,'zh');
  });
  return {oursStrip,rows};
}
function foldersOnFolderPage(){
  const {oursStrip,rows}=buildFolderRows();
  if(state.view==='table')return [...oursStrip,...rows.flatMap(row=>row.folders)];
  const start=(state.page-1)*state.pageSize;
  const pageFolders=rows.slice(start,start+state.pageSize).flatMap(row=>row.folders);
  return [...oursStrip,...pageFolders];
}
function photosOnFolderPage(){
  return foldersOnFolderPage().flatMap(f=>sortPhotosShotDesc(f.matchedPhotos));
}
function photosInVisibleFolders(){
  return buildPhotoFolders().flatMap(f=>f.matchedPhotos);
}
function filteredPhotos(){
  if(atFolderIndex())return sortPhotos(photosInVisibleFolders());
  let a=photoPool().filter(p=>{
    if(state.module==='photos'&&state.photoFolder){
      if((photoFolderKey(p)||UNLINKED_FOLDER)!==state.photoFolder)return false;
    }
    if(!photoFacetMatch(p))return false;
    if(!photoTextMatch(p))return false;
    return true;
  });
  return sortPhotos(a);
}
function filteredReports(){
  let a=REPORTS.filter(r=>{
    if(state.rtype==='b'&&!r.type.startsWith('有基准'))return false;
    if(state.rtype==='a'&&!r.type.startsWith('无基准'))return false;
    if(state.q){
      const q=state.q.toLowerCase();
      const hay=[r.name,r.type,r.targets,r.scenes,r.date,r.concl].join(' ').toLowerCase();
      if(!hay.includes(q))return false;
    }
    return true;
  });
  const s=state.sort;
  if(s==='date-desc')a.sort((x,y)=>y.date.localeCompare(x.date));
  else if(s==='date-asc')a.sort((x,y)=>x.date.localeCompare(y.date));
  else if(s==='name')a.sort((x,y)=>x.name.localeCompare(y.name,'zh'));
  else if(s==='pages-desc')a.sort((x,y)=>y.pages-x.pages);
  return a;
}
function pagerHTML(total,unit){
  unit=unit||'条';
  const pages=Math.max(1,Math.ceil(total/state.pageSize));
  if(state.page>pages)state.page=pages;
  if(pages<=1)return `<div class="pager pager-simple"><span class="pg-info">共 ${total} ${unit}</span></div>`;
  const btns=[];
  for(let i=1;i<=pages;i++){
    if(pages>7&&i>2&&i<pages-1&&Math.abs(i-state.page)>1){if(i===3)btns.push('<span class="pg-info">…</span>');continue;}
    btns.push(`<button class="${i===state.page?'active':''}" data-act="page" data-v="${i}">${i}</button>`);
  }
  return `<div class="pager">
    <button data-act="page" data-v="${state.page-1}" ${state.page<=1?'disabled':''}>‹</button>
    ${btns.join('')}
    <button data-act="page" data-v="${state.page+1}" ${state.page>=pages?'disabled':''}>›</button>
    <span class="pg-info">共 ${total} ${unit} · 第 ${state.page}/${pages} 页</span>
    <label class="pg-size">每页
      <select id="pageSizeSel" title="每页显示数量">
        ${PAGE_SIZE_OPTS.map(n=>`<option value="${n}" ${state.pageSize===n?'selected':''}>${n}</option>`).join('')}
      </select>
      ${unit}
    </label>
  </div>`;
}

/* ---------- 内容：样张 ---------- */
function photoCardHTML(p,opts){
  opts=opts||{};
  const compact=!!opts.compact;
  const sel=state.selected.has(p.id);
  const thumb=p.thumb||p.src;
  const role=ROLES[p.role]?.label||p.role||'未标注';
  const report=reportOf(p);
  const source=p.library==='archive'?'非对比':(report?.name||p.report||'未关联报告');
  const pixels=(p.cam||p.isp)?`${p.cam||'—'} / ${p.isp||'—'}`:'';
  const hardware=[p.platform,pixels].filter(Boolean).join(' · ');
  const spec=[p.brand,hardware].filter(Boolean).join(' · ');
  const specLine=compact
    ?`<div class="ph-line ph-line-compact"><span>${esc(p.shot||'—')}</span><span>${esc(p.size||'—')}</span></div>`
    :`<div class="ph-spec" title="${esc(spec)}">${p.brand?`<b>${esc(p.brand)}</b>`:''}${p.brand&&hardware?' · ':''}${esc(hardware)}${spec?'':'—'}</div>
      ${p.lens?`<div class="ph-spec" title="${esc(p.lens)}">${esc(p.lens)}</div>`:''}
      <div class="ph-line"><span>${esc(p.shot||'—')}</span><span>${esc(p.size||'—')}</span></div>
      <div class="ph-source" title="${esc(source)}">${report?'📄 ':''}${esc(source)}</div>`;
  return `<div class="ph-card${compact?' ph-card-compact':''} ${sel?'selected':''}" data-act="open-photo" data-v="${p.id}">
    <div class="ph-thumb">
      ${thumb?`<div class="ph-print"><img src="${esc(thumb)}" alt="${esc(p.name)}" loading="lazy" decoding="async"></div>`:''}
      <span class="ph-placeholder" role="img" aria-label="缩略图不可用">${ico('image')}</span>
      <span class="ph-role role-${esc(p.role)}">${esc(role)}</span>
      <button type="button" class="ph-check" data-act="toggle-sel" data-v="${p.id}" title="${sel?'取消勾选':'勾选多选'}" aria-label="勾选 ${esc(p.name)}" aria-pressed="${sel?'true':'false'}">${sel?'✓':''}</button>
      ${p.res?`<span class="ph-res">${esc(p.res)}</span>`:''}
      ${thumb?`<button type="button" class="btn btn-ghost btn-xs ph-zoom" data-act="zoom" data-v="${p.id}">⛶ 查看大图</button>`:''}
    </div>
    <div class="ph-info">
      <button type="button" class="ph-name" title="${esc(p.name)}">${esc(p.name)}</button>
      ${specLine}
    </div>
  </div>`;
}
function photoTableHTML(list){
  return `<div class="table-wrap"><table class="data">
    <thead><tr>
      <th></th><th>预览</th><th>文件名</th><th>类别</th><th>品牌</th><th>平台</th><th>摄像头像素</th><th>ISP 像素</th>
      <th>镜头厂商及特征</th><th>拍摄时间</th><th>分辨率</th><th>文件大小</th><th>关联报告</th>
    </tr></thead><tbody>
    ${list.map(p=>`<tr class="${state.selected.has(p.id)?'selected':''}" data-act="open-photo" data-v="${p.id}">
      <td><button type="button" class="ph-check" style="position:static;opacity:1;display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;padding:0;background:${state.selected.has(p.id)?'#5b7cfa':'#1a2130'}" data-act="toggle-sel" data-v="${p.id}" title="${state.selected.has(p.id)?'取消勾选':'勾选'}">${state.selected.has(p.id)?'✓':''}</button></td>
      <td><img class="td-thumb" src="${esc(p.thumb||p.src)}" alt=""></td>
      <td class="td-name" title="${esc(p.name)}">${esc(p.name)}</td>
      <td>${tblRole(p.role)}</td><td>${esc(p.brand)}</td><td>${esc(p.platform)}</td>
      <td class="td-mono">${esc(p.cam)}</td><td class="td-mono">${esc(p.isp)}</td><td>${esc(p.lens)}</td>
      <td class="td-mono">${esc(p.shot)}</td><td class="td-mono">${esc(p.res)}</td><td class="td-mono">${esc(p.size)}</td>
      <td class="${p.library==='archive'?'':(p.report?'td-pdf':'')}">${p.library==='archive'?'非对比':(p.report?esc(p.report):'—')}</td>
    </tr>`).join('')}
    </tbody></table></div>`;
}
function renderPhotos(){
  const list=filteredPhotos();
  const totalMB=formatMB(list.reduce((a,p)=>a+sizeMB(p),0));
  const ym=currentYearMonth();
  const month=list.filter(p=>String(p.shot||'').startsWith(ym)).length;
  const monthLab=(new Date().getMonth()+1)+' 月拍摄样张';
  const kpi=`<div class="kpi-grid">
    <div class="kpi"><div class="kpi-ico b">${ico('image')}</div><div class="kpi-main"><div class="kpi-val">${list.length}<small>张</small></div><div class="kpi-lab">当前筛选结果</div></div></div>
    <div class="kpi"><div class="kpi-ico t">${ico('clock')}</div><div class="kpi-main"><div class="kpi-val">${month}<small>张</small></div><div class="kpi-lab">${monthLab}</div></div></div>
    <div class="kpi"><div class="kpi-ico o">${ico('user')}</div><div class="kpi-main"><div class="kpi-val">${uniq(list.map(p=>p.platform).filter(Boolean)).length}<small>个</small></div><div class="kpi-lab">覆盖平台 · ${uniq(list.map(p=>p.brand).filter(Boolean)).length} 个品牌</div></div></div>
    <div class="kpi"><div class="kpi-ico p">${ico('layers')}</div><div class="kpi-main"><div class="kpi-val">${totalMB}<small>MB</small></div><div class="kpi-lab">当前结果文件总量</div></div></div>
  </div>`;
  const start=(state.page-1)*state.pageSize, pageList=list.slice(start,start+state.pageSize);
  const hint='';
  const isArch=state.module==='archive';
  const inFolder=state.module==='photos'&&!!state.photoFolder;
  const emptyTip=isArch
    ?'试试清空搜索词或切换类别筛选，也可以用右上角「导入样张」上传单张或整个文件夹。'
    :'试试清空搜索词或切换类别筛选，也可以导入本机图片新增样张。';
  const body = pageList.length===0
    ? `<div class="empty-state"><div class="empty-emoji">▦</div><h2>没有匹配的样张</h2><p>${emptyTip}</p><button class="btn btn-primary" data-act="reset-filter">清空筛选</button></div>`
    : (state.view==='grid' ? `<div class="photo-grid">${pageList.map(photoCardHTML).join('')}</div>` : photoTableHTML(pageList));
  const folderObj=inFolder?indexSideFolders(comparePhotos()).find(x=>x.key===state.photoFolder):null;
  const headTitle=inFolder?folderParamText(folderObj||{}):(isArch?'非对比样张库':'样张库');
  const side=inFolder?parseSideKey(state.photoFolder):null;
  const reportLab=inFolder?(side&&findReport(side.task)?reportCoverTitle(findReport(side.task)):(state.photoFolder===UNLINKED_FOLDER?'未挂到对比报告':'')):'';
  const folderBrandTxt=inFolder&&folderObj?(folderObj.vendor||(folderObj.photoBrands||[]).join(' / ')):'';
  const headSub=inFolder
    ?(folderBrandTxt?('品牌 '+folderBrandTxt+' · '):'')+(reportLab?('所属报告 · '+reportLab+' · '):'')+'只看这一边的样张'
    :(isArch?'备份仓 · 不关联评测报告 / 对比台 · ':'')+'品牌 / 平台 / 像素 / 镜头 / 类别 / 拍摄时间 / 分辨率 / 文件大小';
  const back=inFolder?'<button type="button" class="btn btn-ghost btn-sm pf-back" data-act="back-folders">← 全部对比</button>':'';
  $('#content').innerHTML=hint+kpi+`
    <div class="sec-head">${back}<h2>${esc(headTitle)}</h2><span class="sh-sub">${headSub}</span><span class="sh-right">点击任意样张查看完整参数 →</span></div>
    ${body}${pagerHTML(list.length)}`;
  const tb=$('#tbCount'); if(tb) tb.textContent=`显示 ${pageList.length} / ${list.length} 张`;
  renderBulk();
}
function folderCardHeadline(f,ctx){
  const cardBrand=folderCardBrandName(f);
  const cardSpec=folderCardSpecLine(f);
  const blockTitle=ctx&&ctx.blockTitle?String(ctx.blockTitle).trim():'';
  const laneBrand=ctx&&ctx.laneBrand?String(ctx.laneBrand).trim():'';
  if(ctx&&ctx.layout==='ours-strip'){
    return {
      name:cardSpec||cardBrand,
      sub:(cardBrand&&cardBrand!=='魔样')?cardBrand:'',
      mono:!!cardSpec,
      tip:cardSpec&&cardBrand!=='魔样'?`${cardBrand} · ${cardSpec}`:(cardSpec||cardBrand)
    };
  }
  if(blockTitle&&blockTitle===cardBrand){
    return {
      name:cardSpec||'—',
      sub:'',
      mono:!!cardSpec,
      tip:cardSpec?`${cardBrand} · ${cardSpec}`:cardBrand
    };
  }
  return {
    name:cardBrand,
    sub:cardSpec||'—',
    mono:false,
    tip:cardSpec?`${cardBrand} · ${cardSpec}`:cardBrand
  };
}
/* 卡片参数三段：平台 / 摄像头像素 / ISP 像素。title 为「平台_摄像_ISP」时直接拆，否则取样张众数。 */
function folderSpecParts(f){
  const photos=(f&&(f.matchedPhotos||f.photos))||[];
  const segs=String((f&&f.title)||'').split('_');
  if(segs.length>=3&&segs.slice(0,3).every(s=>s&&s!==PARAM_MISSING)){
    return {plat:segs[0],cam:segs[1],isp:segs[2]};
  }
  return {
    plat:(f&&f.platform)||stableParamValue(photos,p=>p.platform)||'—',
    cam:(f&&f.cam)||stableParamValue(photos,p=>p.cam)||'—',
    isp:stableParamValue(photos,p=>p.isp)||'—'
  };
}
function folderParamText(f){
  const spec=folderSpecParts(f||{});
  return '平台 '+spec.plat+' · 摄像头像素 '+spec.cam+' · ISP 像素 '+spec.isp;
}
function folderShortLabel(key){
  if(!key)return '';
  if(key===UNLINKED_FOLDER)return '未关联报告';
  const f=indexSideFolders(comparePhotos()).find(x=>x.key===key);
  if(!f)return String(key);
  const spec=folderSpecParts(f);
  return (spec.plat+' '+spec.cam).trim();
}
function folderCardHTML(f,ctx){
  ctx=ctx||{};
  const covers=folderCoverPhotos(f);
  const brand=folderBrandLabel(f);
  const report=f.unlinked?'未挂到对比报告':(f.reportTitle||'—');
  const brandColor=folderBrandColor(brand);
  const spec=folderSpecParts(f);
  const groupBrand=String(ctx.groupBrand||'').trim();
  const showBrand=!groupBrand||groupBrand!==brand;
  const coverHTML=covers.length
    ?`<div class="pf-stack">${covers.map(p=>`<div class="pf-print"><img src="${esc(p.thumb||p.src)}" alt="${esc(p.name)}" loading="lazy" decoding="async"></div>`).join('')}</div>`
    :'';
  return `<article class="pf-card${f.unlinked?' pf-unlinked':''}" data-act="open-folder" data-v="${esc(f.key)}" style="--pf-brand:${esc(brandColor)}" title="进入 ${esc(brand)} · 平台 ${esc(spec.plat)} · ${esc(spec.cam)} / ${esc(spec.isp)}">
    <div class="pf-cover">
      ${coverHTML}
      <div class="pf-cover-fallback">${ico('folder')}</div>
    </div>
    <div class="pf-body">
      <div class="pf-top">
        <span class="pf-role pf-role-${f.role.key}">${f.role.label}</span>
        ${showBrand?`<span class="pf-brand-lite" title="${esc(brand)}">${esc(brand)}</span>`:''}
        <span class="sample-chip"><b>${f.count}</b> 张</span>
      </div>
      <div class="pf-spec">
        <div class="pf-spec-row"><span>平台</span><b title="${esc(spec.plat)}">${esc(spec.plat)}</b></div>
        <div class="pf-spec-row"><span>摄像头像素</span><b title="${esc(spec.cam)}">${esc(spec.cam)}</b></div>
        <div class="pf-spec-row"><span>ISP 像素</span><b title="${esc(spec.isp)}">${esc(spec.isp)}</b></div>
      </div>
      <div class="pf-foot">
        <span class="pf-report" title="${esc(report)}">${esc(report)}</span>
        <span class="pf-go" aria-hidden="true">${ico('chevron')}<span>进入</span></span>
      </div>
    </div>
  </article>`;
}

function compareLibraryRowHTML(row){
  const sections=(row.sections&&row.sections.length)?row.sections:[{role:'ours',label:'',brand:'',folders:row.folders||[]}];
  const lanes=sections.map(sec=>{
    const tag=sec.role==='ours'
      ?'<span class="scr-lane-tag scr-lane-ours">我们</span>'
      :`<span class="scr-lane-tag scr-lane-${sec.role}">${esc(sec.label)}</span>`;
    const cardCtx={blockTitle:row.title,laneBrand:sec.brand||'',groupBrand:row.title};
    return `<div class="scr-lane">
      <div class="scr-lane-label">${tag}</div>
      <div class="scr-strip pf-row-strip" tabindex="0">${sec.folders.map(f=>folderCardHTML(f,cardCtx)).join('')}</div>
    </div>`;
  }).join('');
  return `<section class="scr-name-block${row.unlinked?' scr-name-unlinked':''}" aria-label="${esc(row.title)}">
    <h3 class="scr-name-title" title="${esc(row.title)}">${esc(row.title)}</h3>
    ${lanes}
  </section>`;
}
function compareOursStripHTML(folders){
  if(!folders||!folders.length)return '';
  return `<section class="scr-name-block scr-ours-global" aria-label="魔样">
    <h3 class="scr-name-title">魔样</h3>
    <div class="scr-strip pf-row-strip" tabindex="0">${folders.map(f=>folderCardHTML(f,{layout:'ours-strip',groupBrand:'魔样'})).join('')}</div>
  </section>`;
}
function folderTableHTML(list){
  return `<div class="table-wrap"><table class="data"><thead><tr>
    <th>品牌</th><th>平台</th><th>摄像头像素</th><th>ISP 像素</th><th>张数</th><th>所属报告</th>
  </tr></thead><tbody>${list.map(f=>{const spec=folderSpecParts(f);return `<tr data-act="open-folder" data-v="${esc(f.key)}">
    <td class="td-name" title="${esc(folderBrandLabel(f))}">${esc(folderBrandLabel(f))}</td>
    <td>${esc(spec.plat)}</td>
    <td class="td-mono">${esc(spec.cam)}</td>
    <td class="td-mono">${esc(spec.isp)}</td>
    <td class="td-mono">${f.count} 张</td>
    <td title="${esc(f.reportTitle||'')}">${esc(f.unlinked?'未挂到对比报告':(f.reportTitle||'—'))}</td>
  </tr>`}).join('')}</tbody></table></div>`;
}
function renderPhotoFolders(){
  const folders=buildPhotoFolders();
  const {oursStrip,rows}=buildFolderRows();
  const folderN=folders.length;
  const photoN=folders.reduce((a,f)=>a+f.count,0);
  const totalMB=formatMB(folders.reduce((a,f)=>a+f.sizeMB,0));
  const brandN=uniq(folders.flatMap(f=>f.matchedPhotos.map(p=>p.brand).filter(Boolean))).length;
  const kpi=`<div class="kpi-grid folder-kpi-grid">
    <div class="kpi"><div class="kpi-ico b">${ico('folder')}</div><div class="kpi-main"><div class="kpi-val">${folderN}<small>个</small></div><div class="kpi-lab">对比文件夹</div></div></div>
    <div class="kpi"><div class="kpi-ico t">${ico('image')}</div><div class="kpi-main"><div class="kpi-val">${photoN}<small>张</small></div><div class="kpi-lab">库内样张</div></div></div>
    <div class="kpi"><div class="kpi-ico o">${ico('users')}</div><div class="kpi-main"><div class="kpi-val">${brandN}<small>个</small></div><div class="kpi-lab">覆盖品牌</div></div></div>
    <div class="kpi"><div class="kpi-ico p">${ico('database')}</div><div class="kpi-main"><div class="kpi-val">${totalMB}<small>MB</small></div><div class="kpi-lab">当前结果文件体积</div></div></div>
  </div>`;
  const start=(state.page-1)*state.pageSize;
  const pageRows=state.view==='table'?[]:rows.slice(start,start+state.pageSize);
  const pageFolders=state.view==='table'?folders.slice(start,start+state.pageSize):pageRows.flatMap(r=>r.folders);
  const body=!folderN
    ? `<div class="empty-state"><div class="empty-emoji">▤</div><h2>没有匹配的对比文件夹</h2><p>试试清空搜索词，或放宽类别 / 品牌 / 平台 / 像素筛选。</p><button class="btn btn-primary" data-act="reset-filter">清空筛选</button></div>`
    : (state.view==='grid'
      ?`<div class="scr-lib">${compareOursStripHTML(oursStrip)}${pageRows.map(compareLibraryRowHTML).join('')}</div>`
      :folderTableHTML(pageFolders));
  $('#content').innerHTML=kpi+`
    <div class="sec-head folder-head"><h2>样张对比库</h2></div>
    ${body}${pagerHTML(state.view==='table'?folderN:(rows.length+(oursStrip.length?1:0)), state.view==='table'?'个':'组')}`;
  const tb=$('#tbCount');
  if(tb)tb.textContent=state.view==='table'
    ?`显示 ${pageFolders.length} / ${folderN} 个文件夹`
    :`显示 ${pageRows.length} / ${rows.length} 组 · ${pageFolders.length} / ${folderN} 个文件夹`;
  renderBulk();
}

/* ---------- 内容：报告 ---------- */
function emptyPdfHTML(msg){
  return `<div class="pdf-empty"><div class="pe-ico">▤</div><div class="pe-t">${esc(msg||'暂无 PDF')}</div><div class="pe-s">请用「导入 PDF」上传外部报告原件后预览</div></div>`;
}
function reportCoverTitle(r){
  const raw=String(r.title||r.name||r.id||'').trim();
  return raw.replace(/\.pdf$/i,'') || raw;
}
const BRAND_DOT_COLORS=['#6b9bff','#f5a623','#35c98d','#b78bff','#f56b8d'];
function brandDotColor(name){
  const n=String(name||'');
  if(n==='魔样'||n.startsWith('魔样')) return '#6b9bff';
  if(n==='微克') return '#f5a623';
  if(n==='青橙') return '#35c98d';
  if(n==='拓步') return '#b78bff';
  if(n==='申聚') return '#f56b8d';
  let h=0;
  for(let i=0;i<n.length;i++) h=((h<<5)-h)+n.charCodeAt(i)|0;
  return BRAND_DOT_COLORS[Math.abs(h)%BRAND_DOT_COLORS.length];
}
function folderBrandColor(name){
  if(name.startsWith('魔样'))return '#7aa2ff';
  if(name==='苹果')return '#b78bff';
  if(name==='拓步')return '#ff9f43';
  return brandDotColor(name);
}
function reportCardHTML(r){
  const t=r.type.startsWith('有基准')?'b':(r.type.startsWith('无基准')?'a':'');
  const hasPdf=!!r.pdf_url;
  const sel=state.selected.has(r.id);
  const nPhotos=r.photo_count!=null?r.photo_count:(r.photos||[]).length;
  const orphan=!!r.orphan_pdf;
  const title=reportCoverTitle(r);
  const badge=hasPdf?(orphan?'仅PDF':'PDF'):'待导入';
  const badgeCls=hasPdf?(orphan?'rep-badge warn':'rep-badge'):'rep-badge warn';
  const stats=[];
  const brandN=Number(r.brand_count)||0;
  const photoN=Number(r.photo_count)||0;
  const screenN=Number(r.screen_count)||0;
  if(brandN>0) stats.push(`<span class="rep-stat"><b>${brandN}</b> 品牌</span>`);
  if(photoN>0) stats.push(`<span class="rep-stat"><b>${photoN}</b> 样张</span>`);
  if(screenN>0) stats.push(`<span class="rep-stat"><b>${screenN}</b> 屏</span>`);
  const vendors=Array.isArray(r.vendors)?r.vendors.filter(Boolean):[];
  const show=vendors.slice(0,4);
  const more=vendors.length-show.length;
  const brands=show.map(v=>`<span class="rep-brand" title="${esc(v)}"><i style="background:${brandDotColor(v)}"></i>${esc(v)}</span>`).join('')
    +(more>0?`<span class="rep-brand-more">+${more}</span>`:'');
  return `<div class="rep-card ${sel?'selected':''} ${hasPdf?'':'rep-card-nopdf'} ${orphan?'rep-card-orphan':''}" data-act="open-report" data-v="${r.id}" title="${hasPdf?'点击全屏预览 PDF':'查看报告详情'}">
    <div class="rep-head">
      <button type="button" class="rep-check" data-act="toggle-sel" data-v="${r.id}" title="${sel?'取消勾选':'勾选多选'}" aria-pressed="${sel?'true':'false'}">${sel?'✓':''}</button>
      <span class="${badgeCls}">${badge}</span>
      <span class="rep-date">${esc(r.date||'')}</span>
    </div>
    <div class="rep-title" title="${esc(title)}">${esc(title)}</div>
    ${hasPdf?'':emptyPdfHTML('暂无上传的 PDF')}
    ${stats.length?`<div class="rep-stats">${stats.join('<span class="rep-dot">·</span>')}</div>`:''}
    ${brands?`<div class="rep-brands">${brands}</div>`:''}
    <div class="rep-info"><span>${r.pages||'—'} 页 · ${esc(r.size||'—')}</span><span class="rep-id">${esc(r.id)}</span></div>
    <div class="rep-fname" title="${esc(r.name)}">${esc(r.name)}</div>
    <div class="rep-tags"><span class="tag type-${t||(orphan?'a':'')}">${esc(r.type)}</span><span class="tag plain">${esc(reportSceneLabel(r.scenes))}</span>${orphan?`<span class="tag warn">无样张</span>`:''}</div>
    <div class="rep-foot">
      <span class="rep-targets">${orphan?'单独导 PDF 不会带入样张':esc(r.targets||'—')}</span>
      <span class="rep-link" data-act="report-detail" data-v="${r.id}">详情 / 关联 ${nPhotos} 张 →</span>
    </div>
  </div>`;
}
function reportTableHTML(list){
  return `<div class="table-wrap"><table class="data"><thead><tr>
    <th></th><th>报告名称</th><th>类型</th><th>生成日期</th><th>页数</th><th>文件大小</th><th>对比对象</th><th>场景</th><th>关联样张</th><th>格式</th>
  </tr></thead><tbody>${list.map(r=>{
    const sel=state.selected.has(r.id);
    return `<tr class="${sel?'selected':''}" data-act="open-report" data-v="${r.id}">
    <td><button type="button" class="ph-check" style="position:static;opacity:1;display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;padding:0;background:${sel?'#5b7cfa':'#1a2130'}" data-act="toggle-sel" data-v="${r.id}" title="${sel?'取消勾选':'勾选'}">${sel?'✓':''}</button></td>
    <td class="td-name" title="${esc(r.name)}">${esc(r.name)}</td>
    <td><span class="tag type-${r.type.startsWith('有基准')?'b':'a'}">${esc(r.type)}</span></td>
    <td class="td-mono">${esc(r.date)}</td><td class="td-mono">${r.pages} 页</td><td class="td-mono">${esc(r.size)}</td>
    <td>${esc(r.targets||'—')}</td><td>${esc(reportSceneLabel(r.scenes))}</td><td>${(r.photos||[]).length} 张</td><td class="td-pdf">${r.pdf_url?'有 PDF':'无 PDF'}</td>
  </tr>`;}).join('')}</tbody></table></div>`;
}
function renderReports(){
  const list=filteredReports();
  const totalMB=formatMB(REPORTS.reduce((a,r)=>a+sizeMB(r),0));
  const samples=REPORTS.reduce((a,r)=>a+(r.photos||[]).length,0);
  const ym=currentYearMonth();
  const monthLab=(new Date().getMonth()+1)+' 月新增报告';
  const kpi=`<div class="kpi-grid">
    <div class="kpi"><div class="kpi-ico b">${ico('doc')}</div><div class="kpi-main"><div class="kpi-val">${list.length}<small>份</small></div><div class="kpi-lab">当前筛选结果</div></div></div>
    <div class="kpi"><div class="kpi-ico t">${ico('layers')}</div><div class="kpi-main"><div class="kpi-val">${list.filter(r=>String(r.date||'').startsWith(ym)).length}<small>份</small></div><div class="kpi-lab">${monthLab}</div></div></div>
    <div class="kpi"><div class="kpi-ico o">${ico('image')}</div><div class="kpi-main"><div class="kpi-val">${samples}<small>张</small></div><div class="kpi-lab">已关联样张（含重复引用）</div></div></div>
    <div class="kpi"><div class="kpi-ico p">${ico('layers')}</div><div class="kpi-main"><div class="kpi-val">${totalMB}<small>MB</small></div><div class="kpi-lab">PDF 文件总量</div></div></div>
  </div>`;
  const start=(state.page-1)*state.pageSize, pageList=list.slice(start,start+state.pageSize);
  const hint='';
  const body=pageList.length===0
    ? `<div class="empty-state"><div class="empty-emoji">▤</div><h2>没有匹配的报告</h2><p>试试清空搜索词或切换对比方向筛选，也可以导入本机 PDF。</p><button class="btn btn-primary" data-act="reset-filter">清空筛选</button></div>`
    : (state.view==='grid'?`<div class="card-grid">${pageList.map(reportCardHTML).join('')}</div>`:reportTableHTML(pageList));
  $('#content').innerHTML=hint+kpi+`
    <div class="sec-head"><h2>报告库</h2><span class="sh-sub">PDF 对比测试报告 · 生成日期 / 页数 / 关联样张</span><span class="sh-right">点击卡片 → 全屏预览 PDF</span></div>
    ${body}${pagerHTML(list.length)}`;
  const tb=$('#tbCount'); if(tb) tb.textContent=`显示 ${pageList.length} / ${list.length} 份`;
  renderBulk();
}

/* ---------- 批量条：仅勾选后出现，避免挡住分页 ---------- */
function renderBulk(){
  const h=$('#bulkHolder');
  const n=state.selected.size;
  if(!n){h.innerHTML='';return;}
  if(state.module==='reports'){
    h.innerHTML=`<div class="bulkbar"><span>已选 <b>${n}</b> 份报告</span>
      <button class="btn btn-ghost btn-xs" data-act="bulk-export">⇩ 导出所选清单</button>
      <button class="btn btn-danger-ghost btn-xs" data-act="bulk-delete">🗑 删除所选</button>
      <button class="btn btn-ghost btn-xs" data-act="bulk-clear">清空选择</button></div>`;
    return;
  }
  if(!isPhotoModule()){h.innerHTML='';return;}
  const linked=state.module==='photos'?[...state.selected].map(findPhoto).filter(p=>p&&p.url).length:0;
  h.innerHTML=`<div class="bulkbar"><span>已选 <b>${n}</b> 张样张</span>
    ${linked?`<button class="btn btn-primary btn-xs" data-act="bulk-compare">⇄ 打开关联对比台（${linked}）</button>`:''}
    <button class="btn btn-ghost btn-xs" data-act="bulk-edit">⚙ 批量改参数</button>
    <button class="btn btn-ghost btn-xs" data-act="bulk-export">⇩ 导出所选清单</button>
    <button class="btn btn-danger-ghost btn-xs" data-act="bulk-delete">🗑 删除所选</button>
    <button class="btn btn-ghost btn-xs" data-act="bulk-clear">清空选择</button></div>`;
}
/* 批量改参数：留空即不改，导入后修正不规范命名的字段 */
function bulkEditModal(){
  const n=state.selected.size;if(!n)return;
  const f=(id,label)=>`<label class="field"><span class="field-label">${label}<em style="font-style:normal;color:#6f7a8f;font-weight:400;margin-left:6px">留空不改</em></span><input id="be_${id}" placeholder="留空不改"></label>`;
  const body=`
    <div class="field-row">${f('brand','品牌')}${f('platform','平台')}</div>
    <div class="field-row">${f('cam','摄像头像素')}${f('isp','ISP 像素')}</div>
    ${f('lens','镜头厂商及特征')}
    <div class="field-row">
      <label class="field"><span class="field-label">类别归属</span><select id="be_role"><option value="">不改</option>${ROLE_ORDER.map(k=>`<option value="${k}">${ROLES[k].label}</option>`).join('')}</select></label>
      <label class="field"><span class="field-label">场景</span><select id="be_scene"><option value="">不改</option>${Object.keys(SCENES).map(k=>`<option value="${k}">${SCENES[k].label}</option>`).join('')}</select></label>
    </div>
    <div class="field-tip">只改填了值的字段，其它字段保持原样；作用于当前勾选的 ${n} 张样张。</div>`;
  modal('⚙ 批量修改参数 · '+n+' 张',body,
    `<button class="btn btn-ghost" data-act="close-modal">取消</button><button class="btn btn-primary" data-act="bulk-edit-save">应用到 ${n} 张</button>`,true);
}

/* ---------- 详情抽屉 ---------- */
function kvRow(k,v){return `<dt>${k}</dt><dd>${v}</dd>`;}
function photoDrawer(p){
  const rp=reportOf(p);
  return `<div class="dw-head">
      <div><div class="dw-kicker">✎ 样张详情 · ${esc(p.id)}</div><h3>${esc(p.name)}</h3></div>
      <button class="icon-btn dw-close" data-act="close-drawer" title="关闭（Esc）">×</button>
    </div>
    <div class="dw-body">
      <div class="dw-hero"><img src="${esc(p.src||p.thumb)}" alt="${esc(p.name)}">
        <div class="hero-cap"><span class="ph-role role-${p.role}" style="position:static">${(ROLES[p.role]||ROLES.ours).label}</span>
          <span>${sceneLabel(p.scene)} · 原图</span><span class="hr">${esc(p.res||'—')}</span></div>
      </div>
      <div class="ins-card"><div class="ic-head">样张参数 <em>10 项固定字段</em></div>
        <dl class="kv">
          ${kvRow('类别归属',`<span class="mini-role ph-role role-${p.role}" style="position:static">${ROLES[p.role].label}</span>`)}
          ${kvRow('品牌',esc(p.brand))}${kvRow('平台',esc(p.platform))}
          ${kvRow('摄像头像素',esc(p.cam))}${kvRow('ISP 像素',esc(p.isp))}
          ${kvRow('镜头厂商及特征',esc(p.lens))}
          ${kvRow('拍摄时间',esc(p.shot))}${kvRow('分辨率',esc(p.res))}${kvRow('文件大小',esc(p.size))}
          ${kvRow('文件名',esc(p.name))}
        </dl>
      </div>
      <div class="ins-card"><div class="ic-head">${p.library==='archive'?'样张归属 <em>非对比备份仓</em>':'关联报告 <em>点击跳转到报告详情</em>'}</div>
        ${p.library==='archive'
          ?'<div class="ins-tip" style="font-size:11.5px;color:#7f8a9f;line-height:1.7">非对比样张库备份，不关联评测报告 / 对比台。</div>'
          :(rp?`<div class="link-list"><div class="link-item" data-act="open-report" data-v="${rp.id}">
          <span class="li-ico">PDF</span><span class="li-main"><div class="li-name">${esc(rp.name)}</div>
          <div class="li-sub">${esc(rp.type)} · ${esc(rp.date)} · ${rp.pages} 页 · 关联 ${rp.photos.length} 张</div></span><span class="li-arrow">›</span></div></div>`
        :'<div class="ins-tip" style="font-size:11.5px;color:#7f8a9f;line-height:1.7">这张样张暂未关联对比报告。</div>')}
      </div>
      ${p.note?`<div class="ins-card concl"><div class="ic-head">调试备注</div><p>${esc(p.note)}</p></div>`:''}
      <div class="ins-card"><div class="ic-head">同类样张 <em>同品牌 · 同平台</em></div>
        <div class="link-list">${PHOTOS.filter(x=>x.id!==p.id&&x.library===p.library&&x.brand===p.brand&&x.platform===p.platform).slice(0,3).map(x=>
          `<div class="link-item" data-act="open-photo" data-v="${x.id}"><img class="li-thumb" src="${esc(x.thumb||x.src)}" alt="">
          <span class="li-main"><div class="li-name">${esc(x.name)}</div><div class="li-sub">${sceneLabel(x.scene)} · ${esc(x.shot)} · ${esc(x.size)}</div></span><span class="li-arrow">›</span></div>`).join('')||'<div class="ins-tip" style="font-size:11px;color:#6f7a8f">暂无同类样张</div>'}</div>
      </div>
    </div>
    <div class="dw-foot">
      <button class="btn btn-ghost" data-act="zoom" data-v="${p.id}">⛶ 大图</button>
      <button class="btn btn-ghost" data-act="edit-photo" data-v="${p.id}">✎ 编辑参数</button>
      ${p.url?`<button class="btn btn-primary" data-act="bulk-compare-one" data-v="${p.id}">⇄ 打开对比台</button>`:''}
      <button class="btn btn-danger-ghost" data-act="delete-photo" data-v="${p.id}">🗑 删除</button>
    </div>`;
}
function reportTypeTag(r){
  const t=r.type||'未标注方向';
  const cls=t.startsWith('有基准')?'type-b':(t.startsWith('无基准')?'type-a':'plain');
  return `<span class="tag ${cls}">${esc(t)}</span>`;
}
function reportDrawer(r){
  const ps=photosOf(r);
  const hasPdf=!!r.pdf_url;
  return `<div class="dw-head">
      <div><div class="dw-kicker">▤ 报告详情 · ${esc(r.id)}</div><h3>${esc(r.name)}</h3></div>
      <button class="icon-btn dw-close" data-act="close-drawer" title="关闭（Esc）">×</button>
    </div>
    <div class="dw-body">
      <div class="ins-card"><div class="ic-head">PDF 预览 <em>${hasPdf?'点下方可全屏':'请先导入上传的报告'}</em></div>${hasPdf?`<div style="border-radius:8px;overflow:hidden;border:1px solid #1e2532;background:#05070b"><iframe src="${esc(pvUrl(r.pdf_url))}#toolbar=0&navpanes=0" style="width:100%;height:220px;border:0;display:block" title="pdf"></iframe></div>`:emptyPdfHTML('暂无上传的 PDF 原件')}</div>
      <div class="ins-card"><div class="ic-head">报告信息</div>
        <dl class="kv">
          ${kvRow('PDF',hasPdf?'有原件':'无')}
          ${kvRow('对比方向',reportTypeTag(r))}
          ${kvRow('日期',esc(r.date||'—'))}${kvRow('页数',(r.pages||'—')+' 页')}${kvRow('文件大小',esc(r.size||'—'))}
          ${kvRow('对比对象',esc(r.targets||'—'))}${kvRow('测试场景',esc(reportSceneLabel(r.scenes)))}
          ${kvRow('关联样张',(r.photos||[]).length+' 张')}
        </dl>
      </div>
      ${r.concl?`<div class="ins-card concl"><div class="ic-head">备注 / 结论</div><p>${esc(r.concl)}</p></div>`:''}
      <div class="ins-card"><div class="ic-head">关联样张 ${ps.length?`<em>点击跳转样张详情</em>`:''}</div>
        <div class="link-list">${ps.length?ps.map(p=>
          `<div class="link-item" data-act="open-photo" data-v="${p.id}"><img class="li-thumb" src="${esc(p.thumb||p.src)}" alt="">
          <span class="li-main"><div class="li-name">${esc(p.name)}</div><div class="li-sub">${(ROLES[p.role]||{}).label||''} · ${esc(p.brand)} ${esc(p.cam)}/${esc(p.isp)} · ${esc(p.shot)}</div></span><span class="li-arrow">›</span></div>`).join('')
          :'<div class="ins-tip" style="font-size:11.5px;color:#7f8a9f;line-height:1.7">暂无关联样张。</div>'}</div>
      </div>
    </div>
    <div class="dw-foot">
      ${(r.photos||[]).length?`<button class="btn btn-primary btn-sm" data-act="open-task" data-v="${esc(r.url)}">⇄ 对比台</button>`:''}
      <button class="btn btn-ghost btn-sm" data-act="edit-report" data-v="${r.id}">✎ 编辑</button>
      ${hasPdf?'':`<button class="btn btn-primary btn-sm" data-act="import-pdf">＋ 导入 PDF</button>`}
      <button class="btn btn-ghost btn-sm" data-act="preview-pdf" data-v="${r.id}" ${hasPdf?'':'disabled'}>⛶ 全屏预览</button>
      <button class="btn ${hasPdf?'btn-primary':'btn-ghost'} btn-sm" data-act="download-pdf" data-v="${r.id}" ${hasPdf?'':'disabled'}>⇩ 下载原件</button>
      <button class="btn btn-danger-ghost btn-sm" data-act="delete-report" data-v="${r.id}">🗑 删除</button>
    </div>`;
}
function renderDrawer(){
  const d=$('#drawer');
  if(!state.drawer){d.hidden=true;d.innerHTML='';return;}
  const [type,id]=state.drawer.split(':');
  const p=type==='photo'?findPhoto(id):null, r=type==='report'?findReport(id):null;
  if(!p&&!r){state.drawer=null;d.hidden=true;d.innerHTML='';return;}
  d.hidden=false;
  d.innerHTML=p?photoDrawer(p):reportDrawer(r);
  d.querySelector('.dw-body').scrollTop=0;
}

/* ---------- 弹窗 ---------- */
function closeModal(){$('#modalHolder').innerHTML='';}
function modal(title,body,foot,lg){
  $('#modalHolder').innerHTML=`<div class="modal-mask" data-act="mask-close"><div class="modal ${lg?'modal-lg':''}" data-stop="1">
    <div class="modal-head"><h3>${title}</h3><button class="modal-close" data-act="close-modal">×</button></div>
    <div class="modal-body">${body}</div><div class="modal-foot">${foot}</div></div></div>`;
}
function editPhotoModal(id){
  const p=findPhoto(id);if(!p)return;
  const opts=(arr,cur)=>arr.map(v=>`<option value="${esc(v)}" ${v===cur?'selected':''}>${esc(v)}</option>`).join('');
  const body=`
    <div class="field"><span class="field-label">文件名</span><input id="efName" value="${esc(p.name)}"></div>
    <div class="field-row">
      <label class="field"><span class="field-label">类别归属</span><select id="efRole">${ROLE_ORDER.map(k=>`<option value="${k}" ${k===p.role?'selected':''}>${ROLES[k].label}</option>`).join('')}</select></label>
      <label class="field"><span class="field-label">品牌</span><input id="efBrand" value="${esc(p.brand)}" list="brandList"><datalist id="brandList">${uniq(PHOTOS.map(x=>x.brand)).map(b=>`<option value="${esc(b)}">`).join('')}</datalist></label>
    </div>
    <div class="field-row">
      <label class="field"><span class="field-label">平台</span><input id="efPlatform" value="${esc(p.platform)}"></label>
      <label class="field"><span class="field-label">场景</span><select id="efScene">${Object.keys(SCENES).map(k=>`<option value="${k}" ${k===p.scene?'selected':''}>${SCENES[k].label}</option>`).join('')}</select></label>
    </div>
    <div class="field-row">
      <label class="field"><span class="field-label">摄像头像素</span><input id="efCam" value="${esc(p.cam)}"></label>
      <label class="field"><span class="field-label">ISP 像素</span><input id="efIsp" value="${esc(p.isp)}"></label>
    </div>
    <div class="field"><span class="field-label">镜头厂商及特征</span><input id="efLens" value="${esc(p.lens)}"></div>
    <div class="field-row">
      <label class="field"><span class="field-label">拍摄时间</span><input id="efShot" value="${esc(p.shot)}"></label>
      <label class="field"><span class="field-label">分辨率</span><input id="efRes" value="${esc(p.res)}"></label>
    </div>
    <div class="field-row">
      <label class="field"><span class="field-label">文件大小</span><input id="efSize" value="${esc(p.size)}"></label>
      <label class="field"><span class="field-label">关联报告</span><input value="${esc((reportOf(p)||{}).name||p.report||'未关联')}" disabled title="关联来自对比任务，随 PhotoComparer 同步 / 导入批次产生"></label>
    </div>
    <div class="field"><span class="field-label">调试备注</span><input id="efNote" value="${esc(p.note||'')}"></div>
    <div class="field-tip">保存后写入服务器。关联报告由对比任务自动带出（PhotoComparer 同步或本机导入批次），此处只读。</div>`;
  modal('✎ 编辑样张参数',body,`<button class="btn btn-ghost" data-act="close-modal">取消</button><button class="btn btn-primary" data-act="save-photo" data-v="${p.id}">保存</button>`,true);
}
function editReportModal(id){
  const r=findReport(id);if(!r)return;
  const title=(r.name||'').replace(/\.pdf$/i,'');
  const mode=r.mode||'';
  const body=`
    <div class="field"><span class="field-label">报告名称</span><input id="erTitle" value="${esc(title)}"></div>
    <div class="field-row">
      <label class="field"><span class="field-label">对比方向</span>
        <select id="erMode">
          <option value="" ${!mode?'selected':''}>未标注方向</option>
          <option value="baseline" ${mode==='baseline'?'selected':''}>有基准 · 开发调优</option>
          <option value="arena" ${mode==='arena'?'selected':''}>无基准 · 市场对比</option>
        </select>
      </label>
      <label class="field"><span class="field-label">测试场景</span>
        <select id="erScene">
          <option value="">未标场景</option>
          ${Object.keys(SCENES).map(k=>`<option value="${k}" ${r.scenes===k?'selected':''}>${SCENES[k].label}</option>`).join('')}
        </select>
      </label>
    </div>
    <div class="field"><span class="field-label">备注 / 结论</span><textarea id="erNotes" rows="4" style="width:100%;padding:9px 12px;border:1px solid var(--border);border-radius:var(--radius-sm);background:#1a2130;color:var(--text);font:inherit;resize:vertical">${esc(r.concl||'')}</textarea></div>
    <div class="field-tip">保存后写入该报告任务。关联样张数量、PDF 文件由「导入 PDF」产生，不在此修改。</div>`;
  modal('✎ 编辑报告信息',body,`<button class="btn btn-ghost" data-act="close-modal">取消</button><button class="btn btn-primary" data-act="save-report" data-v="${r.id}">保存</button>`,true);
}
/* ---------- 导入：文件 / 文件夹 → 批次参数 → 入库 ---------- */
let importFiles=[];
function fileDate(f){
  const d=f.lastModified?new Date(f.lastModified):new Date(),p=n=>String(n).padStart(2,'0');
  return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+'T'+p(d.getHours())+':'+p(d.getMinutes());
}
/* 从「文件夹名 + 文件名」推断批次参数：日期 / 平台 / 像素 / 镜头 / 品牌 / 类别 / 场景 */
function inferMeta(text,fallback){
  const t=String(text||'').toLowerCase().replace(/[＿_]+/g,' ');
  const o={brand:'',platform:'',cam:'',isp:'',lens:'',role:'ours',scene:'',shot:fallback,_hit:{}};
  /* 日期：20261126 / 261126 / 2026-11-26 / 2026.11.26 / 11月26日 */
  let ymd='',m=t.match(/(20\d{2})[-./年]?(\d{1,2})[-./月]?(\d{1,2})/);
  if(m&&+m[2]>=1&&+m[2]<=12&&+m[3]>=1&&+m[3]<=31){
    ymd=m[1]+'-'+String(m[2]).padStart(2,'0')+'-'+String(m[3]).padStart(2,'0');
  }else{
    m=t.match(/(?<!\d)(\d{2})(\d{2})(\d{2})(?!\d)/);
    if(m&&+m[2]>=1&&+m[2]<=12&&+m[3]>=1&&+m[3]<=31)ymd='20'+m[1]+'-'+m[2]+'-'+m[3];
  }
  o.shot=(ymd||fallback.slice(0,10))+'T'+(fallback.slice(11,16)||'10:00');
  o._hit.date=!!ymd;
  /* 平台 */
  if(/bk|百k/.test(t))o.platform='BK';
  else if(/杰里|jieli/.test(t))o.platform='杰里';
  else if(/中科|蓝汛|蓝讯/.test(t))o.platform='中科蓝汛';
  o._hit.platform=!!o.platform;
  /* 像素：独立数字 200 / 800，后接 w/万/m 或插值都算 */
  const has200=/(^|[^0-9])200\s*(w|万|m)?([^0-9]|$)/.test(t);
  const has800=/(^|[^0-9])800\s*(w|万|m)?([^0-9]|$)/.test(t);
  if(/插值/.test(t)&&has800){o.cam='200W';o.isp='800W 插值';}
  else if(has800){o.cam='800W';o.isp='800W';}
  else if(has200){o.cam='200W';o.isp='200W';}
  o._hit.pixel=!!o.cam;
  /* 镜头 */
  if(/ov\s*0?2686|2686/.test(t))o.lens='建云 · OV2686 新镜头';
  else if(/智汇/.test(t))o.lens='智汇光电 · 圆头';
  else if(/永利/.test(t))o.lens='永利 · 尖头';
  else if(/春盛海/.test(t))o.lens='春盛海 · 广角';
  else if(/建云/.test(t))o.lens='建云 · 广角';
  o._hit.lens=!!o.lens;
  /* 类别 + 品牌 */
  let rb='';
  if(/青橙/.test(t))rb='青橙';
  else if(/客户/.test(t))rb='客户';
  else if(/友商|竞品/.test(t))rb='友商';
  else if(/基准/.test(t))rb='基准';
  else if(/魔样|moyoung/.test(t))rb='魔样';
  o._hit.brand=!!rb;
  if(/基准/.test(t))o.role='ref';
  else if(/客户/.test(t))o.role='client';
  else if(/友商|竞品/.test(t))o.role='rival';
  o._hit.role=/基准|客户|友商|竞品|我们|魔样/.test(t);
  o.brand=rb;
  const rules=[['夜景','night'],['暗光','lowlight'],['逆光','backlight'],['人像','portrait'],['室内','indoor'],['高反差','contrast'],['绿植','greenery'],['标板','textboard'],['文字','textboard'],['街景','street'],['户外','outdoor'],['风景','outdoor']];
  for(const [k,v] of rules){if(t.includes(k)){o.scene=v;break;}}
  o._hit.scene=rules.some(([k])=>t.includes(k));
  return o;
}
/* 扫描全部文件的相对路径（含子文件夹），不再只看根文件夹名 + 前 4 个文件名 */
function collectImportText(files,source){
  const dirs=new Set(),names=[];
  files.forEach(f=>{
    const rp=f.webkitRelativePath||f.relativePath||'';
    if(rp){
      const parts=String(rp).split(/[\\/]+/).filter(Boolean);
      parts.slice(0,-1).forEach(s=>dirs.add(s));
    }
    names.push(f.name||'');
  });
  return {dirs:[...dirs],text:[...dirs,...names].join(' ')};
}
/* ---------- 选文件：优先系统多选 / 拖拽目录，避开 webkitdirectory 二次确认 ---------- */
function canUseFsPicker(){
  return window.isSecureContext && typeof window.showOpenFilePicker==='function';
}
function canUseDirPicker(){
  return window.isSecureContext && typeof window.showDirectoryPicker==='function';
}
function tagRelativePath(file, rel){
  const path=String(rel||file.name||'').replace(/^\/+/,'');
  try{Object.defineProperty(file,'webkitRelativePath',{configurable:true,value:path});}
  catch(_){try{file.relativePath=path;}catch(__){}}
  return file;
}
function entryToFile(entry){
  return new Promise((resolve,reject)=>{
    entry.file(f=>{
      const rel=entry.fullPath?String(entry.fullPath).replace(/^\/+/,''):f.name;
      resolve(tagRelativePath(f,rel));
    },reject);
  });
}
function readAllDirEntries(dirEntry){
  const reader=dirEntry.createReader();
  return new Promise((resolve,reject)=>{
    const all=[];
    const pump=()=>{
      reader.readEntries(batch=>{
        if(!batch.length){resolve(all);return;}
        all.push(...batch);
        pump();
      },reject);
    };
    pump();
  });
}
async function collectEntryFiles(entry){
  if(!entry)return[];
  if(entry.isFile)return[await entryToFile(entry)];
  if(!entry.isDirectory)return[];
  const kids=await readAllDirEntries(entry);
  const out=[];
  for(const k of kids) out.push(...await collectEntryFiles(k));
  return out;
}
async function filesFromDataTransfer(dt){
  if(!dt)return[];
  const items=[...(dt.items||[])];
  if(items.some(it=>it.webkitGetAsEntry)){
    const entries=items.map(it=>it.webkitGetAsEntry()).filter(Boolean);
    if(entries.length){
      const out=[];
      for(const ent of entries) out.push(...await collectEntryFiles(ent));
      if(out.length)return out;
    }
  }
  return [...(dt.files||[])];
}
async function walkDirectoryHandle(dirHandle, base){
  const out=[];
  const prefix=base||dirHandle.name||'';
  for await(const [name,handle] of dirHandle.entries()){
    if(handle.kind==='file'){
      const f=await handle.getFile();
      out.push(tagRelativePath(f, prefix+'/'+name));
    }else if(handle.kind==='directory'){
      out.push(...await walkDirectoryHandle(handle, prefix+'/'+name));
    }
  }
  return out;
}
function openLegacyFilePicker(){
  const fi=$('#fileInput');
  if(!fi)return;
  fi.accept=isPhotoModule()?'image/*,.jpg,.jpeg,.png,.webp,.bmp,.heic,.tif,.tiff':'.pdf,application/pdf';
  fi.value='';
  fi.click();
}
function openLegacyDirPicker(){
  const di=$('#dirInput');
  if(!di)return;
  di.value='';
  // Chromium 对 webkitdirectory 会再弹「上传 N 个文件？」；先收起自有弹层并提示
  toast('若浏览器再确认一次「上传文件到此网站」，点「上传」即可');
  di.click();
}
async function pickImportFiles(){
  closeModal();
  if(canUseFsPicker()){
    try{
      const handles=await window.showOpenFilePicker({
        multiple:true,
        types:isPhotoModule()
          ?[{description:'图片',accept:{'image/*':['.jpg','.jpeg','.png','.webp','.bmp','.heic','.tif','.tiff']}}]
          :[{description:'PDF',accept:{'application/pdf':['.pdf']}}],
        excludeAcceptAllOption:false
      });
      const files=await Promise.all(handles.map(h=>h.getFile()));
      if(files.length) handleFiles(files,'file');
      return;
    }catch(e){
      if(e&&e.name==='AbortError')return;
    }
  }
  openLegacyFilePicker();
}
async function pickImportFolder(){
  closeModal();
  if(canUseDirPicker()){
    try{
      const dir=await window.showDirectoryPicker({mode:'read'});
      toast('正在扫描文件夹…');
      const files=await walkDirectoryHandle(dir, dir.name||'');
      if(!files.length){toast('文件夹是空的');return;}
      handleFiles(files,'dir');
      return;
    }catch(e){
      if(e&&e.name==='AbortError')return;
    }
  }
  openLegacyDirPicker();
}
function bindImportDropZone(){
  const zone=document.getElementById('impDrop');
  if(!zone)return;
  const setOver=on=>zone.classList.toggle('dragover',!!on);
  zone.addEventListener('dragenter',e=>{e.preventDefault();setOver(true);});
  zone.addEventListener('dragover',e=>{e.preventDefault();e.dataTransfer.dropEffect='copy';setOver(true);});
  zone.addEventListener('dragleave',e=>{if(!zone.contains(e.relatedTarget))setOver(false);});
  zone.addEventListener('drop',async e=>{
    e.preventDefault();setOver(false);
    try{
      toast('正在读取拖入的文件…');
      const files=await filesFromDataTransfer(e.dataTransfer);
      if(!files.length){toast('没有读到文件');return;}
      handleFiles(files, files.some(f=>f.webkitRelativePath||f.relativePath)?'dir':'file');
    }catch(err){
      toast('读取失败：'+(err.message||err));
    }
  });
}
function importModal(){
  const arch=state.module==='archive';
  modal(arch?'＋ 导入到非对比样张库':'＋ 导入散图',`
    <div class="imp-drop" id="impDrop">
      <div class="imp-drop-ico">⇩</div>
      <b>把图片或整个文件夹拖到这里</b>
      <span>推荐方式：拖拽文件夹可直接扫描，一般不会再弹浏览器二次确认</span>
    </div>
    <div class="imp-or">或用按钮选择</div>
    <div class="import-choices">
      <div class="imp-choice" data-act="pick-file"><span class="ic-ico">▦</span><span class="ic-main"><b>选择图片文件</b><span>系统多选 · JPG / PNG / WebP</span></span></div>
      <div class="imp-choice" data-act="pick-dir"><span class="ic-ico">▤</span><span class="ic-main"><b>选择整个文件夹</b><span>部分浏览器可能再确认一次</span></span></div>
    </div>
    ${arch?'<div class="field-tip" style="margin-top:12px">入库后不关联评测报告 / 对比台，仅作备份样张。</div>':''}`,
    `<button class="btn btn-ghost" data-act="close-modal">取消</button>`);
  bindImportDropZone();
}
function importPdfModal(){
  modal('＋ 导入 PDF',`
    <div class="imp-drop" id="impDrop">
      <div class="imp-drop-ico">⇩</div>
      <b>把 PDF 拖到这里</b>
      <span>也可点下方按钮，从本机多选 PDF</span>
    </div>
    <div class="imp-or">或用按钮选择</div>
    <div class="import-choices" style="grid-template-columns:1fr">
      <div class="imp-choice" data-act="pick-file"><span class="ic-ico">▤</span><span class="ic-main"><b>选择 PDF 文件</b><span>可多选，单文件 ≤2GB</span></span></div>
    </div>`,
    `<button class="btn btn-ghost" data-act="close-modal">取消</button>`);
  bindImportDropZone();
}
function applyInferred(m){
  const set=(id,v)=>{const el=document.getElementById(id);if(el)el.value=v;};
  set('ifBrand',m.brand);set('ifPlatform',m.platform);set('ifCam',m.cam);set('ifIsp',m.isp);
  set('ifLens',m.lens);set('ifShot',m.shot);set('ifScene',m.scene);set('ifRole',m.role);
  document.querySelectorAll('#modalHolder .rp-item').forEach(x=>x.classList.toggle('active',x.dataset.v===m.role));
}
function detectHTML(m){
  const items=[['品牌',m._hit.brand],['平台',m._hit.platform],['像素',m._hit.pixel],['镜头',m._hit.lens],['类别',m._hit.role],['日期',m._hit.date]];
  return items.map(([k,v])=>v?`<span style="color:#4fd8c4">✓${k}</span>`:`<span class="imp-miss">○${k}</span>`).join(' ');
}
const QUICK_FIELDS=[
  ['平台',[['BK','platform|BK'],['杰里','platform|杰里'],['中科蓝汛','platform|中科蓝汛']]],
  ['像素',[['200W','cam|200W'],['800W','cam|800W'],['800W 插值','isp|800W 插值']]],
  ['镜头',[['智汇光电','lens|智汇光电 · 圆头'],['永利','lens|永利 · 尖头'],['春盛海','lens|春盛海 · 广角'],['OV2686','lens|建云 · OV2686 新镜头']]],
  ['类别',[['基准','role|基准'],['我们','role|我们'],['客户','role|客户'],['友商','role|友商']]]
];
/* 文件名不规范时的主路径：直接套用历史样张的完整参数组合 */
function presetList(){
  const seen=new Set(),out=[];
  PHOTOS.forEach(p=>{
    const key=[p.brand,p.platform,p.cam,p.isp,p.lens,p.role].join('|');
    if(seen.has(key))return;seen.add(key);
    out.push({brand:p.brand,platform:p.platform,cam:p.cam,isp:p.isp,lens:p.lens,role:p.role,scene:p.scene});
  });
  return out.slice(0,16);
}
function showImportConfig(imgs,folder,pathText){
  importFiles=imgs;
  const first=imgs[0], fallback=fileDate(first);
  const parts=pathText?[pathText]:[folder,...imgs.map(f=>f.name)];
  if(folder&&pathText&&!pathText.includes(folder))parts.unshift(folder);
  const hint=uniq(parts.filter(Boolean)).join(' ').slice(0,240);
  const meta=inferMeta(hint,fallback);
  const bits=[];
  if(meta.brand)bits.push('品牌 '+meta.brand);
  if(meta.platform)bits.push('平台 '+meta.platform);
  if(meta.cam)bits.push('摄像头 '+meta.cam+' / ISP '+meta.isp);
  if(meta.lens)bits.push('镜头 '+meta.lens);
  bits.push('类别 '+ROLES[meta.role].label);
  bits.push('日期 '+meta.shot.slice(0,10));
  const dl=(id,arr)=>`<datalist id="${id}">${uniq(arr).filter(Boolean).map(x=>`<option value="${esc(x)}">`).join('')}</datalist>`;
  const previews=imgs.slice(0,8).map(f=>`<div class="imp-pi"><img src="${URL.createObjectURL(f)}" alt=""><span title="${esc(f.name)}">${esc(f.name)}</span></div>`).join('');
  const body=`
    <div class="imp-auto"><b>✓ 自动推断</b>：${bits.join(' · ')}<br><span id="impDetect">识别：${detectHTML(meta)}</span> <span style="color:#7f8a9f">（○=未识别到，已填默认值）</span></div>
    <div class="imp-hint-row">
      <label class="field"><span class="field-label">推断来源（文件夹名 / 文件名关键词，可直接改）</span>
        <input id="ifHint" value="${esc(hint)}" placeholder="例：261126 200w-新镜头ov2686拍照效果"></label>
      <button class="btn btn-ghost" data-act="imp-reinfer">重新推断</button>
    </div>
    <div class="imp-hint-row">
      <label class="field"><span class="field-label">文件名不规范？一键套用历史批次参数</span>
        <select id="ifPreset">${presetList().map((p,i)=>`<option value="${i}">${esc(p.brand)} · ${esc(p.platform||'—')} · ${esc(p.cam||'—')} · ${ROLES[p.role].label}</option>`).join('')||'<option value="">暂无历史批次</option>'}</select></label>
      <button class="btn btn-ghost" data-act="imp-preset">套用</button>
    </div>
    <details class="imp-quick"><summary>或按字段单独选常用值</summary><div class="imp-quick-body">
      ${QUICK_FIELDS.map(([label,arr])=>`<div class="iq-line"><b>${label}</b>${arr.map(([t,v])=>`<span class="iq-chip" data-act="imp-quick" data-v="${esc(v)}">${t}</span>`).join('')}</div>`).join('')}
    </div></details>
    <div class="imp-preview">${previews}${imgs.length>8?`<span class="imp-more">还有 ${imgs.length-8} 张…</span>`:''}</div>
    <div class="field-row">
      <label class="field"><span class="field-label">品牌</span><input id="ifBrand" value="${esc(meta.brand)}" placeholder="如：魔样" list="dlBrand">${dl('dlBrand',PHOTOS.map(p=>p.brand))}</label>
      <label class="field"><span class="field-label">平台</span><input id="ifPlatform" value="${esc(meta.platform)}" placeholder="如：BK" list="dlPlat">${dl('dlPlat',PHOTOS.map(p=>p.platform))}</label>
    </div>
    <div class="field-row">
      <label class="field"><span class="field-label">摄像头像素</span><input id="ifCam" value="${esc(meta.cam)}" placeholder="如：200W" list="dlCam">${dl('dlCam',PHOTOS.map(p=>p.cam))}</label>
      <label class="field"><span class="field-label">ISP 像素</span><input id="ifIsp" value="${esc(meta.isp)}" placeholder="如：800W 插值" list="dlIsp">${dl('dlIsp',PHOTOS.map(p=>p.isp))}</label>
    </div>
    <div class="field"><span class="field-label">镜头厂商及特征</span><input id="ifLens" value="${esc(meta.lens)}" placeholder="如：智汇光电 · 圆头" list="dlLens">${dl('dlLens',PHOTOS.map(p=>p.lens))}</div>
    <div class="field"><span class="field-label">类别归属（批量应用）</span>
      <div class="role-picks">${ROLE_ORDER.map(k=>`<div class="rp-item ${meta.role===k?'active':''}" data-act="imp-role" data-v="${k}">${ROLES[k].label}</div>`).join('')}</div>
      <input type="hidden" id="ifRole" value="${meta.role}">
    </div>
    <div class="field-row">
      <label class="field"><span class="field-label">拍摄时间</span><input id="ifShot" type="datetime-local" value="${esc(meta.shot)}"></label>
      <label class="field"><span class="field-label">分辨率（自动检测）</span><input id="ifRes" value="" placeholder="读取中…"></label>
    </div>
    <input type="hidden" id="ifScene" value="${meta.scene}">
    <div class="field-tip" id="probeTip">正在读取图片分辨率… 文件大小会从文件自动读取，无需填写。</div>`;
  modal((state.module==='archive'?'＋ 导入非对比样张':'＋ 导入样张')+' · 第 2 步 / 共 2 步',body,
    `<span class="imp-foot-tip">共 ${imgs.length} 张 · 参数批量应用${state.module==='archive'?' · 不挂报告':''}</span>
     <button class="btn btn-ghost" data-act="close-modal">取消</button>
     <button class="btn btn-primary" id="confirmImportBtn" data-act="confirm-import" disabled>导入 ${imgs.length} 张</button>`,true);
  let done=0;const resSet=new Set();
  imgs.forEach(f=>{
    const u=URL.createObjectURL(f),img=new Image();
    const finish=(w,h)=>{
      if(w&&h)resSet.add(w+'×'+h);
      if(++done===imgs.length){
        const arr=[...resSet],inp=document.getElementById('ifRes'),tip=document.getElementById('probeTip'),btn=document.getElementById('confirmImportBtn');
        if(arr.length===1){if(inp)inp.value=arr[0];if(tip)tip.innerHTML='✓ 分辨率已从图片自动检测，文件大小自动读取。以上参数将批量应用到本批 '+imgs.length+' 张样张，导入后可在详情里单独修改。';}
        else if(arr.length>1){if(inp)inp.value=arr[0];if(tip)tip.innerHTML='检测到 '+arr.length+' 种分辨率（已填第一张），导入后可在详情里逐张修改。';}
        else if(tip)tip.innerHTML='分辨率读取失败，可手动填写；文件大小会自动读取。';
        if(btn)btn.disabled=false;
      }
    };
    img.onload=()=>finish(img.naturalWidth,img.naturalHeight);
    img.onerror=()=>finish(0,0);
    img.src=u;
  });
  setTimeout(()=>{const btn=document.getElementById('confirmImportBtn');if(btn)btn.disabled=false;},2500);
}
function confirmImport(){
  const files=importFiles;
  if(!files.length){toast('没有待导入的文件');return;}
  const arch=state.module==='archive';
  const g=id=>{const x=document.getElementById(id);return x?x.value.trim():'';};
  const fd=new FormData();
  files.forEach(f=>fd.append('files',f,f.name));
  fd.append('vendor', g('ifBrand')||'待填写');
  fd.append('role', g('ifRole')||'ours');
  fd.append('platform', g('ifPlatform')||'');
  fd.append('camera_pixels', g('ifCam')||'');
  fd.append('isp_pixels', g('ifIsp')||'');
  fd.append('lens_feature', g('ifLens')||'');
  fd.append('shot_at', (g('ifShot')||'').replace('T',' '));
  fd.append('scene_tag', g('ifScene')||'');
  fd.append('resolution', g('ifRes')||'');
  fd.append('comment', arch?'非对比样张库 · 本机导入':'本机导入 · 批次参数');
  if(!arch) fd.append('kind','compare');
  const btn=document.getElementById('confirmImportBtn');
  if(btn){btn.disabled=true;btn.textContent='导入中…';}
  const url=arch?'/api/photos/archive':'/api/photos/import';
  api(url,{method:'POST',body:fd}).then(async ()=>{
    importFiles=[];closeModal();
    await loadData();
    state.module=arch?'archive':'photos';
    state.photoFolder=null;
    state.page=1;state.sort='shot-desc';state.role='all';state.brand='all';state.platform='all';state.cam='all';state.report='all';state.q='';
    renderAll();toast(arch?'已导入到非对比样张库':'已导入样张，参数已按批次写入');
  }).catch(err=>{
    if(btn){btn.disabled=false;btn.textContent='导入 '+files.length+' 张';}
    toast('导入失败：'+err.message);
  });
}
function handleFiles(files,source){
  const arr=[...files];if(!arr.length)return;
  if(isPhotoModule()){
    const isImg=f=>f.type.startsWith('image/')||/\.(jpe?g|png|webp|bmp|heic|tiff?)$/i.test(f.name||'');
    const imgs=arr.filter(isImg);
    if(!imgs.length){toast('所选位置没有图片文件（JPG / PNG / WebP）');return;}
    const path=collectImportText(imgs,source);
    const roots=imgs.map(f=>String(f.webkitRelativePath||f.relativePath||'').split(/[\\/]+/)[0]).filter(Boolean);
    const folder=uniq(roots)[0]||path.dirs[0]||'';
    showImportConfig(imgs,folder,path.text);
    return;
  }
  const pdfs=arr.filter(f=>/\.pdf$/i.test(f.name)||(f.type||'')==='application/pdf');
  if(!pdfs.length){toast('请选择 PDF 文件');return;}
  closeModal();
  const totalMB=(pdfs.reduce((a,f)=>a+(f.size||0),0)/1024/1024);
  const fd=new FormData();
  pdfs.forEach(f=>fd.append('files',f,f.name));
  toast('正在上传 '+pdfs.length+' 份 PDF（约 '+totalMB.toFixed(1)+' MB）…');
  api('/api/reports/import',{method:'POST',body:fd}).then(async (res)=>{
    closeModal();await loadData();state.page=1;state.sort='date-desc';renderAll();
    const attached=res.attached||0, orphans=res.orphans||0;
    const items=res.items||[];
    const extracted=items.filter(x=>x.extracted).length;
    if(extracted) toast('已从 PDF 解析入库 '+extracted+' 份（样张已进库，可打开对比台）');
    else if(attached && !orphans) toast('已挂到对比任务 '+attached+' 份（样张仍在原任务里）');
    else if(attached && orphans) toast('挂回任务 '+attached+' 份；另有 '+orphans+' 份仅 PDF、无样张');
    else toast('已存 '+pdfs.length+' 份仅 PDF（未能解析出样张）');
  }).catch(err=>toast('导入失败：'+err.message));
}

async function previewModal(id){
  const local=findReport(id);if(!local)return;
  let r=local;
  try{
    const detail=await api('/api/reports/'+encodeURIComponent(local.task_key||local.id));
    r={...local, ...mapReport(detail), pdf_url:detail.pdf_url||local.pdf_url||''};
    const i=REPORTS.findIndex(x=>String(x.id)===String(r.id));
    if(i>=0) REPORTS[i]=r;
  }catch(_){}
  const hasPdf=!!r.pdf_url;
  const body=hasPdf
    ? `<iframe class="pdf-frame" src="${esc(pvUrl(r.pdf_url))}#toolbar=1" title="${esc(r.name)}"></iframe>`
    : emptyPdfHTML('暂无上传的 PDF 原件，请先导入再预览');
  const tip=hasPdf
    ? `预览为轻量压缩版 · 下载 / 对比台均为原件原图`
    : `暂无上传的 PDF · 请先「导入 PDF」 · 共 ${r.pages||'—'} 页`;
  $('#modalHolder').innerHTML=`<div class="modal-mask" data-act="mask-close"><div class="modal modal-fs" data-stop="1" style="background:#111620">
    <div class="modal-head"><h3>⛶ 全屏预览 · ${esc(r.name)}</h3><button class="modal-close" data-act="close-modal">×</button></div>
    <div class="modal-body pdf-body" style="background:#0c1018">${body}</div>
    <div class="modal-foot"><span style="margin-right:auto;font-size:11px;color:#6f7a8f">${tip}</span>
      ${(r.url&&(r.photos||[]).length)?`<button class="btn btn-ghost" data-act="open-task" data-v="${esc(r.url)}">打开对比台</button>`:''}
      ${hasPdf?'':`<button class="btn btn-primary" data-act="import-pdf">＋ 导入 PDF</button>`}
      <button class="btn btn-ghost" data-act="close-modal">关闭</button>
      <button class="btn ${hasPdf?'btn-primary':'btn-ghost'}" data-act="download-pdf" data-v="${r.id}" ${hasPdf?'':'disabled'}>⇩ 下载原件</button></div>
  </div></div>`;
}
function lightbox(id){
  const p=findPhoto(id);if(!p)return;
  $('#lightboxHolder').innerHTML=`<div class="lightbox" data-act="close-lightbox">
    <button class="lb-close" data-act="close-lightbox">×</button>
    <img src="${esc(p.src||p.thumb)}" alt="${esc(p.name)}">
    <div class="lb-cap">${esc(p.name)} · ${ROLES[p.role].label} · ${esc(p.brand)} ${esc(p.platform)} · ${esc(p.cam)} / ${esc(p.isp)} · ${esc(p.res)} · ${esc(p.shot)}</div>
  </div>`;
}

/* ---------- 导出 / 导入 ---------- */
function csvCell(v){return '"'+String(v).replace(/"/g,'""')+'"';}
function exportCSV(list,filename){
  if(!list.length){toast('当前没有可导出的内容');return;}
  const head=['编号','文件名','类别','品牌','平台','摄像头像素','ISP像素','镜头厂商及特征','拍摄时间','分辨率','文件大小','关联报告','备注'];
  const rows=list.map(p=>[p.id,p.name,ROLES[p.role].label,p.brand,p.platform,p.cam,p.isp,p.lens,p.shot,p.res,p.size,p.report||'',p.note||'']);
  const csv='\ufeff'+[head,...rows].map(r=>r.map(csvCell).join(',')).join('\r\n');
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
  toast('已导出 '+list.length+' 条样张清单（CSV）');
}
function exportReportsCSV(list,filename){
  const rowsSrc=list||filteredReports();
  if(!rowsSrc.length){toast('当前没有可导出的内容');return;}
  const head=['编号','报告名称','对比方向','生成日期','页数','文件大小','对比对象','场景','关联样张','是否有PDF','PDF地址','对比台'];
  const rows=rowsSrc.map(r=>[r.id,r.name,r.type,r.date,r.pages,r.size,r.targets,r.scenes,(r.photos||[]).length,r.pdf_url?'是':'否',r.pdf_url||'',r.url||'']);
  const csv='\ufeff'+[head,...rows].map(r=>r.map(csvCell).join(',')).join('\r\n');
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  a.download=filename||'SG_PhotoHub_报告清单.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
  toast('已导出 '+rows.length+' 份报告清单（CSV）');
}
/* ---------- 渲染总控 ---------- */
function renderCrumb(){
  const a=$('#crumbA'), b=$('#crumbB');
  if(!a||!b)return;
  a.classList.remove('crumb-back');
  a.removeAttribute('data-act');
  a.removeAttribute('title');
  if(state.module==='archive'){
    a.textContent='非对比样张库';
    b.textContent=state.role==='all'?'全部样张':ROLES[state.role].label+'样张';
  }else if(state.module==='photos'){
    a.textContent='样张管理';
    if(state.photoFolder){
      a.classList.add('crumb-back');
      a.dataset.act='back-folders';
      a.title='返回样张对比库';
      b.textContent=folderShortLabel(state.photoFolder);
    }else{
      b.textContent='全部对比';
    }
  }else{
    a.textContent='报告管理';
    b.textContent=state.rtype==='all'?'全部报告':state.rtype==='b'?'有基准报告':'无基准报告';
  }
  b.title=b.textContent;
}
/* ---------- 分组折叠：每组默认最多 2 行，其余收起，可展开 ---------- */
const STRIP_ROWS=1;
function stripCols(strip){
  const tpl=getComputedStyle(strip).gridTemplateColumns||'';
  const n=tpl.split(' ').filter(Boolean).length;
  return n>0?n:1;
}
function applyStripClamp(){
  const root=$('#content');
  if(!root)return;
  root.querySelectorAll('.scr-strip').forEach(strip=>{
    const kids=Array.from(strip.children);
    if(!kids.length)return;
    const cols=stripCols(strip);
    const limit=cols*STRIP_ROWS;
    const expanded=strip.dataset.expanded==='1';
    kids.forEach((k,i)=>k.classList.toggle('is-clamped',!expanded&&i>=limit));
    let btn=strip.nextElementSibling;
    if(!(btn&&btn.classList&&btn.classList.contains('strip-more'))){
      btn=document.createElement('button');
      btn.type='button';
      btn.className='strip-more';
      btn.addEventListener('click',()=>{
        strip.dataset.expanded=strip.dataset.expanded==='1'?'0':'1';
        applyStripClamp();
      });
      strip.after(btn);
    }
    if(expanded){
      btn.innerHTML='收起<span class="sm-caret"></span>';
      btn.dataset.open='1';
    }else if(kids.length>limit){
      btn.dataset.open='0';
      btn.innerHTML='展开剩余 <b>'+(kids.length-limit)+'</b> 个<span class="sm-caret"></span>';
    }else{
      btn.remove();
    }
  });
}
window.addEventListener('resize',()=>{
  clearTimeout(window.__phClampT);
  window.__phClampT=setTimeout(()=>{try{applyStripClamp();}catch(e){}},150);
});

/* 切换模块 / 文件夹 / 筛选 / 翻页回到顶部；同一视图内刷新保持滚动位置 */
let __phViewKey='';
function currentViewKey(){
  return [state.module,state.photoFolder||'',state.folderIndexQuery||'',state.page,state.q||'',
    state.role,state.rtype,state.brand,state.platform,state.cam,state.report,state.sort,state.view].join('~');
}
function renderAll(){
  if(state.module!=='photos'){state.photoFolder=null;state.folderIndexQuery='';}
  if(atFolderIndex()&&!['shot-desc','shot-asc','name','size-desc','count-desc'].includes(state.sort))state.sort='shot-desc';
  renderCrumb();
  renderSidebar();renderToolbar();
  const key=currentViewKey();
  const sc=(key===__phViewKey)?$('#content').scrollTop:0;
  if(state.module==='archive'||(state.module==='photos'&&state.photoFolder))renderPhotos();
  else if(state.module==='photos')renderPhotoFolders();
  else renderReports();
  try{applyStripClamp();}catch(e){}
  $('#content').scrollTop=sc;
  __phViewKey=key;
  renderDrawer();
}

/* ---------- 事件 ---------- */
$('#content').addEventListener('error',e=>{
  if(e.target.matches('.pf-print > img, .ph-print > img'))e.target.parentElement.remove();
},true);
document.addEventListener('click',e=>{
  const el=e.target.closest('[data-act]');
  if(!el)return;
  const a=el.dataset.act,v=el.dataset.v;
  if(a==='mask-close'){if(e.target===el)closeModal();return;}
  if(a==='close-modal'){closeModal();return;}
  if(a==='close-lightbox'){$('#lightboxHolder').innerHTML='';return;}
  if(a==='zoom'||a==='close-lightbox'){e.stopPropagation();}
  switch(a){
    case 'module':
      state.module=v;state.page=1;state.q='';state.selected.clear();state.drawer=null;state.photoFolder=null;
      state.sort=(v==='photos'||v==='archive')?'shot-desc':'date-desc';state.view='grid';
      state.role='all';state.rtype='all';state.brand='all';state.platform='all';state.cam='all';state.report='all';
      renderAll();break;
    case 'open-folder':
      if(!atFolderIndex()||!v)break;
      state.folderIndexQuery=state.q;
      state.photoFolder=v;state.page=1;state.q='';state.selected.clear();state.drawer=null;
      if(state.sort==='count-desc')state.sort='shot-desc';
      renderAll();break;
    case 'back-folders':
      if(state.module!=='photos'||!state.photoFolder)break;
      state.photoFolder=null;state.page=1;state.q=state.folderIndexQuery;state.folderIndexQuery='';state.selected.clear();state.drawer=null;
      renderAll();break;
    case 'role':
      state.role=v;
      state.page=1;
      renderAll();
      break;
    case 'rtype': state.rtype=v;state.page=1;renderAll();break;
    case 'recent': state.rtype='all';state.q='';state.sort='date-desc';state.page=1;renderAll();toast('已按生成日期倒序排列，最新报告在最前');break;
    case 'view': state.view=v;state.page=1;renderAll();break;
    case 'page': state.page=Math.max(1,parseInt(v,10)||1);renderAll();$('#content').scrollTop=0;break;
    case 'close-hint': state.hintClosed=true;renderAll();break;
    case 'reset-filter': state.q='';state.folderIndexQuery='';state.role='all';state.rtype='all';state.brand='all';state.platform='all';state.cam='all';state.report='all';state.page=1;renderAll();break;
    case 'open-photo': {
      const ph=findPhoto(v);
      const targetMod=ph&&ph.library==='archive'?'archive':'photos';
      state.drawer='photo:'+v;
      if(state.module!==targetMod){
        state.module=targetMod;state.page=1;state.q='';state.role='all';state.sort='shot-desc';state.selected.clear();
        state.photoFolder=targetMod==='photos'&&ph?(photoFolderKey(ph)||UNLINKED_FOLDER):null;
        renderAll();
        if(state.module!=='archive') toast('已跳转到样张详情');
      }else renderDrawer();
      break;
    }
    case 'open-report': {
      const rep=findReport(v);
      if(state.module!=='reports'){
        state.module='reports';state.page=1;state.q='';state.rtype='all';state.sort='date-desc';state.selected.clear();
        state.drawer='report:'+v;renderAll();
        if(rep&&rep.pdf_url) previewModal(v);
        else toast('已从样张跳转到关联报告');
      }else if(rep&&rep.pdf_url){
        previewModal(v);
      }else{
        state.drawer='report:'+v;renderDrawer();
      }
      break;
    }
    case 'report-detail':
      e.preventDefault();e.stopPropagation();
      state.drawer='report:'+v;
      if(state.module!=='reports'){
        state.module='reports';state.page=1;state.q='';state.rtype='all';state.sort='date-desc';state.selected.clear();
        renderAll();
      }else renderDrawer();
      break;
    case 'close-drawer': state.drawer=null;renderDrawer();break;
    case 'zoom': lightbox(v);break;
    case 'toggle-sel':
      e.preventDefault();e.stopPropagation();
      state.selected.has(v)?state.selected.delete(v):state.selected.add(v);
      renderAll();
      if(e.detail===0)$('#content').querySelector(`[data-act="toggle-sel"][data-v="${CSS.escape(v)}"]`)?.focus();
      break;
    case 'sel-page': {
      const list=atFolderIndex()?photosOnFolderPage():(state.module==='reports'?filteredReports():filteredPhotos());
      const start=(state.page-1)*state.pageSize;
      const pageList=atFolderIndex()?list:list.slice(start,start+state.pageSize);
      const unit=state.module==='reports'?'份':'张';
      const allOn=pageList.length>0&&pageList.every(x=>state.selected.has(x.id));
      if(allOn) pageList.forEach(x=>state.selected.delete(x.id));
      else pageList.forEach(x=>state.selected.add(x.id));
      renderAll();
      toast(allOn?'已取消本页勾选':'已勾选本页 '+pageList.length+' '+unit);
      break;
    }
    case 'sel-all': {
      const list=atFolderIndex()?sortPhotosShotDesc(photosInVisibleFolders()):(state.module==='reports'?filteredReports():filteredPhotos());
      const unit=state.module==='reports'?'份':'张';
      if(!list.length){toast(state.module==='reports'?'没有可勾选的报告':'没有可勾选的样张');break;}
      const allOn=list.every(x=>state.selected.has(x.id));
      if(allOn) list.forEach(x=>state.selected.delete(x.id));
      else list.forEach(x=>state.selected.add(x.id));
      renderAll();
      toast(allOn?'已取消全部勾选':'已勾选全部 '+list.length+' '+unit+'（跨页）');
      break;
    }
    case 'bulk-clear': state.selected.clear();renderAll();break;
    case 'bulk-edit': if(isPhotoModule()) bulkEditModal();break;
    case 'bulk-edit-save': {
      const g=id=>{const el=document.getElementById(id);return el?el.value.trim():'';};
      const changes={};
      const brand=g('be_brand'); if(brand) changes.vendor=brand;
      const platform=g('be_platform'); if(platform) changes.platform=platform;
      const cam=g('be_cam'); if(cam) changes.camera_pixels=cam;
      const isp=g('be_isp'); if(isp) changes.isp_pixels=isp;
      const lens=g('be_lens'); if(lens) changes.lens_feature=lens;
      const role=g('be_role'); if(role) changes.role=role;
      const scene=g('be_scene'); if(scene) changes.scene_tag=scene;
      if(!Object.keys(changes).length){closeModal();toast('没有填写要修改的字段');break;}
      const ids=[...state.selected].map(id=>{const p=findPhoto(id);return p?p.sample_id:null;}).filter(Boolean);
      api('/api/samples',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({sample_ids:ids,changes})})
        .then(async (r)=>{closeModal();await loadData();renderAll();toast('已修改 '+(r.updated||ids.length)+' 张样张');})
        .catch(err=>toast('批量修改失败：'+err.message));
      break;
    }
    case 'bulk-compare': {
      const withTask=[...state.selected].map(findPhoto).filter(p=>p&&p.url);
      if(withTask.length){
        location.assign(withTask[0].url);
      }else{
        toast('所选样张没有关联对比任务，无法打开对比台');
      }
      break;
    }
    case 'bulk-compare-one': {
      const p=findPhoto(v);
      if(p&&p.url) location.assign(p.url);
      else toast('该样张没有关联对比任务');
      break;
    }
    case 'bulk-export':
      if(state.module==='reports'){
        const rows=REPORTS.filter(r=>state.selected.has(r.id));
        if(!rows.length){toast('没有可导出的报告');break;}
        exportReportsCSV(rows,'SG_PhotoHub_所选报告.csv');
      }else{
        exportCSV(PHOTOS.filter(p=>state.selected.has(p.id)),'SG_PhotoHub_所选样张.csv');
      }
      break;
    case 'bulk-delete': {
      if(state.module==='reports'){
        const reps=[...state.selected].map(findReport).filter(Boolean);
        if(!reps.length){toast('没有可删除的报告');break;}
        const photoN=reps.reduce((a,r)=>a+(r.photo_count!=null?r.photo_count:(r.photos||[]).length),0);
        const tip=photoN>0
          ?('确认删除所选 '+reps.length+' 份报告？将同时删除关联的约 '+photoN+' 张样张及 PDF 文件，且不可恢复。')
          :('确认删除所选 '+reps.length+' 份报告？将同时删除 PDF 文件，且不可恢复。');
        uiConfirm(tip,{title:'确认删除',ok:'删除',danger:true}).then(async ok=>{if(!ok)return;
          let okN=0,fail=0;
          for(const r of reps){
            try{
              await api('/api/tasks/'+encodeURIComponent(r.task_key||r.id),{method:'DELETE'});
              okN++;
              if(state.drawer==='report:'+r.id) state.drawer=null;
            }catch(_){fail++;}
          }
          state.selected.clear();
          await loadData();renderAll();
          toast(fail?('已删除 '+okN+' 份，失败 '+fail+' 份'):('已删除 '+okN+' 份报告'));
        });
        break;
      }
      const ids=[...state.selected].map(id=>{const p=findPhoto(id);return p?p.sample_id:null;}).filter(Boolean);
      if(!ids.length){toast('没有可删除的样张');break;}
      uiConfirm('确认删除所选 '+ids.length+' 张样张？将同时删除原图文件，且不可恢复。',{title:'确认删除',ok:'删除',danger:true}).then(async ok=>{if(!ok)return;
        try{
          let deleted=0;
          const chunk=1000;
          for(let i=0;i<ids.length;i+=chunk){
            const part=ids.slice(i,i+chunk);
            const r=await api('/api/samples',{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify({sample_ids:part})});
            deleted+=(r.deleted||part.length);
          }
          state.selected.clear();state.drawer=null;
          await loadData();renderAll();
          toast('已删除 '+deleted+' 张样张');
        }catch(err){toast('删除失败：'+err.message);}
      });
      break;
    }
    case 'delete-photo': {
      const p=findPhoto(v);if(!p)break;
      uiConfirm('确认删除样张「'+p.name+'」？将同时删除原图文件，且不可恢复。',{title:'确认删除',ok:'删除',danger:true}).then(ok=>{if(!ok)return;
      api('/api/samples/'+p.sample_id,{method:'DELETE'})
        .then(async ()=>{
          state.selected.delete(String(p.id));
          if(state.drawer==='photo:'+p.id) state.drawer=null;
          await loadData();renderAll();
          toast('样张已删除');
        }).catch(err=>toast('删除失败：'+err.message));
      });
      break;
    }
    case 'export':
      if(isPhotoModule())exportCSV(filteredPhotos(),state.module==='archive'?'SG_PhotoHub_非对比样张清单.csv':'SG_PhotoHub_样张清单.csv');
      else exportReportsCSV();
      break;
    case 'import':
      if(state.module==='reports') importPdfModal();
      else if(isPhotoModule()) importModal();
      break;
    case 'import-pdf': importPdfModal();break;
    case 'pick-file': pickImportFiles();break;
    case 'pick-dir': pickImportFolder();break;
    case 'imp-role': {
      document.querySelectorAll('#modalHolder .rp-item').forEach(x=>x.classList.toggle('active',x.dataset.v===v));
      const r=$('#ifRole');if(r)r.value=v;break;
    }
    case 'imp-reinfer': {
      const inp=$('#ifHint'),txt=inp?inp.value:'';
      const m=inferMeta(txt,importFiles.length?fileDate(importFiles[0]):new Date().toISOString().slice(0,16));
      applyInferred(m);
      const d=$('#impDetect');if(d)d.innerHTML='识别：'+detectHTML(m);
      toast('已按输入名称重新推断，可再手动微调');
      break;
    }
    case 'imp-preset': {
      const sel=$('#ifPreset'),p=presetList()[sel?+sel.value:0];
      if(!p){toast('暂无可套用的历史批次');break;}
      applyInferred(Object.assign({},p,{shot:importFiles.length?fileDate(importFiles[0]):p.shot}));
      const d=$('#impDetect');
      if(d)d.innerHTML='识别：<span style="color:#4fd8c4">✓ 已套用历史批次「'+esc(p.brand)+' · '+ROLES[p.role].label+'」</span>';
      toast('已套用「'+p.brand+' · '+ROLES[p.role].label+'」的全部参数');
      break;
    }
    case 'imp-quick': {
      const parts=String(v).split('|'),f=parts[0],val=parts.slice(1).join('|');
      if(f==='role'){
        const mp={'基准':'ref','我们':'ours','客户':'client','友商':'rival'},r=mp[val];
        const hid=$('#ifRole');if(hid&&r)hid.value=r;
        document.querySelectorAll('#modalHolder .rp-item').forEach(x=>x.classList.toggle('active',x.dataset.v===r));
      }else if(f==='isp'){
        const c=$('#ifCam'),i=$('#ifIsp');if(c)c.value='200W';if(i)i.value=val;
      }else{
        const el=$('#if'+f.charAt(0).toUpperCase()+f.slice(1));if(el)el.value=val;
      }
      break;
    }
    case 'confirm-import': confirmImport();break;
    case 'edit-photo': editPhotoModal(v);break;
    case 'save-photo': {
      const p=findPhoto(v);if(!p)break;
      const g=id=>{const x=document.getElementById(id);return x?x.value.trim():'';};
      const changes={
        file_name:g('efName')||p.name,
        role:g('efRole')||p.role,
        vendor:g('efBrand')||p.brand,
        platform:g('efPlatform')||'',
        camera_pixels:g('efCam')||'',
        isp_pixels:g('efIsp')||'',
        lens_feature:g('efLens')||'',
        shot_at:g('efShot')||'',
        resolution:g('efRes')||'',
        file_size:g('efSize')||'',
        scene_tag:g('efScene')||'',
        comment:g('efNote')||''
      };
      api('/api/samples/'+p.sample_id,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(changes)})
        .then(async ()=>{closeModal();await loadData();renderAll();toast('样张参数已更新');})
        .catch(err=>toast('保存失败：'+err.message));
      break;
    }
    case 'edit-report': editReportModal(v);break;
    case 'save-report': {
      const r=findReport(v);if(!r)break;
      const g=id=>{const x=document.getElementById(id);return x?x.value.trim():'';};
      const title=g('erTitle');
      if(!title){toast('报告名称不能为空');break;}
      const changes={title, mode:g('erMode'), scene:g('erScene'), notes:g('erNotes')};
      api('/api/tasks/'+encodeURIComponent(r.task_key||r.id),{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(changes)})
        .then(async ()=>{
          closeModal();await loadData();
          state.drawer='report:'+(findReport(v)?v:(changes.title));
          // keep drawer on same task_key
          state.drawer='report:'+r.id;
          renderAll();toast('报告信息已更新');
        }).catch(err=>toast('保存失败：'+err.message));
      break;
    }
    case 'delete-report': {
      const r=findReport(v);if(!r)break;
      const n=(r.photos||[]).length;
      const tip=n>0
        ?('确认删除报告「'+r.name+'」？将同时删除关联的 '+n+' 张样张及 PDF 文件，且不可恢复。')
        :('确认删除报告「'+r.name+'」？将同时删除 PDF 文件，且不可恢复。');
      uiConfirm(tip,{title:'确认删除',ok:'删除',danger:true}).then(ok=>{if(!ok)return;
      api('/api/tasks/'+encodeURIComponent(r.task_key||r.id),{method:'DELETE'})
        .then(async ()=>{
          if(state.drawer==='report:'+r.id) state.drawer=null;
          await loadData();renderAll();
          toast('报告已删除');
        }).catch(err=>toast('删除失败：'+err.message));
      });
      break;
    }
    case 'preview-pdf': previewModal(v);break;
    case 'download-pdf': {
      const r=findReport(v);
      if(!r){toast('报告不存在');break;}
      if(!r.pdf_url){toast('暂无上传的 PDF，请先「导入 PDF」');break;}
      const a=document.createElement('a');
      // 强制走原件下载接口，绝不使用 /pdfview 压缩预览
      a.href=dlUrl(r.pdf_url);
      a.download=r.name||'report.pdf';
      a.rel='noopener';
      document.body.appendChild(a);a.click();a.remove();
      toast('正在下载 PDF 原件');
      break;
    }
    case 'open-task': if(v) location.assign(v);break;
  }
});
document.addEventListener('change',e=>{
  const el=e.target;
  if(el.id==='fileInput'){if(el.files&&el.files.length)handleFiles(el.files,'file');return;}
  if(el.id==='dirInput'){if(el.files&&el.files.length)handleFiles(el.files,'dir');return;}
  if(el.id==='sortSel'){state.sort=el.value;state.page=1;renderAll();return;}
  if(el.id==='pageSizeSel'){
    const n=parseInt(el.value,10);
    state.pageSize=PAGE_SIZE_OPTS.includes(n)?n:24;
    state.page=1;
    renderAll();
    return;
  }
  const a=el.dataset.act;
  if(a==='f-report'){state.report=el.value;state.page=1;renderAll();}
  if(a==='f-brand'){state.brand=el.value;state.page=1;renderAll();}
  if(a==='f-platform'){state.platform=el.value;state.page=1;renderAll();}
  if(a==='f-cam'){state.cam=el.value;state.page=1;renderAll();}
});
document.addEventListener('input',e=>{
  if(e.target.id!=='searchInput')return;
  state.q=e.target.value;state.page=1;
  const sc=$('#content').scrollTop;
  if(atFolderIndex())renderPhotoFolders();
  else if(isPhotoModule())renderPhotos();
  else renderReports();
  $('#content').scrollTop=sc;
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){
    if($('#lightboxHolder').innerHTML){$('#lightboxHolder').innerHTML='';return;}
    if($('#modalHolder').innerHTML){closeModal();return;}
    if(state.drawer){state.drawer=null;renderDrawer();return;}
  }
  if(e.key==='/'&&document.activeElement.tagName!=='INPUT'&&document.activeElement.tagName!=='TEXTAREA'){
    e.preventDefault();const s=$('#searchInput');if(s){s.focus();s.select();}
  }
});
/* 图片加载失败自动重试：浏览器会把失败的 img 缓存成"破图"状态，页面不重建就一直空白。
   失败后 0.4s / 0.8s / 1.2s 各重试一次（带 _rtry 参数绕开失败缓存），缩略图与服务端偶发抖动时自愈。 */
document.addEventListener('error',ev=>{
  const img=ev.target;
  if(!img||img.tagName!=='IMG')return;
  const src=img.getAttribute('src')||'';
  if(!src||src.startsWith('data:'))return;
  const n=Number(img.dataset.retry||0);
  if(n>=3)return;
  img.dataset.retry=String(n+1);
  window.setTimeout(()=>{
    if(!img.isConnected)return;
    img.src=src.split('?')[0]+'?_rtry='+(n+1);
  },400*(n+1));
},true);

/* ---------- 启动 ---------- */
clock();setInterval(clock,30000);initUser();
(async ()=>{
  try{
    await loadData();
    renderAll();
  }catch(err){
    console.error(err);
    const box=$('#content');
    if(box) box.innerHTML = `<div class="empty-state"><div class="empty-emoji">⚠</div><h2>数据加载失败</h2><p>${esc(err.message||String(err))}</p><button class="btn btn-primary" onclick="location.reload()">重试</button></div>`;
  }
})();
