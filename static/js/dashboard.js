/* ══════════════════════════════════════════════════════════════
   DataPulse v2.1 — Gold-Powered Analytics Dashboard
   ══════════════════════════════════════════════════════════════ */
Chart.defaults.font.family = "'JetBrains Mono', monospace";
Chart.defaults.font.size = 11;
Chart.defaults.color = "#b4b1cf";
Chart.defaults.plugins.legend.labels.boxWidth = 10;
Chart.defaults.plugins.legend.labels.padding = 12;
Chart.defaults.plugins.legend.labels.usePointStyle = true;

const C = { cyan:"#00f2ff", blue:"#3b82f6", green:"#10b981", amber:"#ff9a00", red:"#f43f5e", purple:"#b829ea", gold:"#ff9a00", silver:"#a6b2d1", bronze:"#ff512f", grid:"rgba(139, 92, 246, 0.15)" };
let revenueChart=null, productsChart=null, segmentsChart=null, paymentsChart=null;
let currentSourceId=null; // null = show all, number = filter to specific source
let sourcesList=[];

function fmt(n){ if(n==null)return"—"; if(typeof n==="string")n=parseFloat(n); if(isNaN(n))return"—"; if(n>=1e6)return(n/1e6).toFixed(1)+"M"; if(n>=1e3)return(n/1e3).toFixed(1)+"K"; return n.toLocaleString(); }
function money(n){ if(n==null)return"—"; return"R$ "+Number(n).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2}); }
function hexA(h,a){ return`rgba(${parseInt(h.slice(1,3),16)},${parseInt(h.slice(3,5),16)},${parseInt(h.slice(5,7),16)},${a})`; }
function qualityColor(v){ return v>=90?C.green:v>=75?C.amber:C.red; }
function timeAgo(iso){ const s=Math.floor((Date.now()-new Date(iso))/1000); if(s<60)return s+"s ago"; if(s<3600)return Math.floor(s/60)+"min ago"; if(s<86400)return Math.floor(s/3600)+"h ago"; return Math.floor(s/86400)+"d ago"; }
async function api(u,o){ return(await fetch(u,o)).json(); }
function showToast(m,t="info"){ const c=document.getElementById("toast-container"),d=document.createElement("div"); d.className=`toast toast--${t}`; d.textContent=m; c.appendChild(d); setTimeout(()=>d.remove(),4000); }
function showLoading(t){ document.getElementById("loading-text").textContent=t; document.getElementById("loading-overlay").style.display="flex"; }
function hideLoading(){ document.getElementById("loading-overlay").style.display="none"; }
function updateClock(){ const n=new Date(); document.getElementById("clock").textContent=n.toLocaleTimeString("en-US",{hour12:false})+" · "+n.toLocaleDateString("en-US",{weekday:"short",day:"2-digit",month:"short"}); }

// ── Dataset Selector ──────────────────────────────────────────
async function loadSources(){
  sourcesList=await api("/api/sources");
  const sel=document.getElementById("dataset-selector");
  if(!sourcesList.length){ sel.style.display="none"; return; }
  sel.style.display="block";
  renderSourceDropdown();
  // Auto-select first source if none selected
  if(!currentSourceId && sourcesList.length){
    selectSource(sourcesList[0].id,false);
  }
}

function renderSourceDropdown(){
  const dropdown=document.getElementById("dataset-dropdown");
  const current=sourcesList.find(s=>s.id===currentSourceId);
  if(current){
    document.getElementById("dataset-name").textContent=current.name;
    document.getElementById("dataset-meta").textContent=`${current.source_type.toUpperCase()} · ${fmt(current.row_count)} registros · ${current.table_count} tabelas`;
  }
  dropdown.innerHTML=sourcesList.map(s=>`
    <div class="dataset-item ${s.id===currentSourceId?'active':''}" onclick="selectSource(${s.id})">
      <div>
        <div class="dataset-item__name">📂 ${escapeHtml(s.name)}</div>
        <div class="dataset-item__info">${s.source_type.toUpperCase()} · ${fmt(s.row_count)} registros originais · ${s.table_count} tabelas</div>
      </div>
      <span class="dataset-item__badge">${fmt(s.total_rows)} total</span>
    </div>`).join("");
}

function toggleDatasetDropdown(){
  const dd=document.getElementById("dataset-dropdown");
  const arrow=document.getElementById("dataset-arrow");
  dd.classList.toggle("open");
  arrow.classList.toggle("open");
}

function selectSource(id,reload=true){
  currentSourceId=id;
  renderSourceDropdown();
  // Close dropdown
  document.getElementById("dataset-dropdown").classList.remove("open");
  document.getElementById("dataset-arrow").classList.remove("open");
  if(reload){
    // Reload current page with the new source filter
    const activePage=document.querySelector(".page.active");
    if(activePage){
      const page=activePage.id.replace("page-","");
      navigate(page);
    }
  }
}

// Close dropdown when clicking outside
document.addEventListener("click",e=>{
  const sel=document.getElementById("dataset-selector");
  if(sel && !sel.contains(e.target)){
    document.getElementById("dataset-dropdown")?.classList.remove("open");
    document.getElementById("dataset-arrow")?.classList.remove("open");
  }
});

// ── Router ────────────────────────────────────────────────────
function navigate(p){
  document.querySelectorAll(".page").forEach(e=>e.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach(e=>e.classList.remove("active"));
  document.getElementById("page-"+p)?.classList.add("active");
  document.querySelector(`[data-page="${p}"]`)?.classList.add("active");
  if(p==="dashboard") loadDashboard();
  else if(p==="bronze") loadLayerPage("bronze");
  else if(p==="silver") loadLayerPage("silver");
  else if(p==="gold") loadLayerPage("gold");
  else if(p==="runs") loadRuns();
  else if(p==="quality") loadQualityPage();
  else if(p==="alerts") loadAlertsPage();
  else if(p==="lineage") loadLineagePage();
}
document.querySelectorAll(".nav-item").forEach(i=>i.addEventListener("click",()=>navigate(i.dataset.page)));

// ── DASHBOARD (Gold-powered) ──────────────────────────────────
async function loadDashboard(){
  const ov = await api("/api/overview");
  if(!ov.has_data){ document.getElementById("empty-state").style.display="flex"; document.getElementById("dashboard-content").style.display="none"; return; }
  document.getElementById("empty-state").style.display="none";
  document.getElementById("dashboard-content").style.display="block";

  // Medallion flow
  const lc=ov.layer_counts||{};
  for(const l of["bronze","silver","gold"]){
    const info=lc[l]||{rows:0,tables:0};
    document.getElementById(`flow-${l}-rows`).textContent=fmt(info.rows);
    document.getElementById(`flow-${l}-tables`).textContent=info.tables+" tables";
    const badge=document.getElementById(`badge-${l}`);
    if(badge) badge.textContent=info.tables;
  }
  document.getElementById("freshness-badge").textContent="FRESHNESS "+ov.freshness_score+"/100";
  document.getElementById("kpi-quality").textContent=Math.round(ov.freshness_score)+"/100";
  document.getElementById("kpi-status").textContent=ov.success_rate+"%";

  // Load Gold data for charts
  const warnings = [];
  try{ await loadRevenueChart(); }catch(e){ warnings.push({table:"gold_daily_revenue",msg:"Revenue trend unavailable: "+e.message}); }
  try{ await loadProductsChart(); }catch(e){ warnings.push({table:"gold_product_performance",msg:"Product performance unavailable"}); }
  try{ await loadSegmentsChart(); }catch(e){ warnings.push({table:"gold_customer_segments",msg:"Customer segments unavailable"}); }
  try{ await loadPaymentsChart(); }catch(e){ warnings.push({table:"gold_payment_analysis",msg:"Payment analysis unavailable"}); }

  // Data sufficiency warnings
  const wCard=document.getElementById("sufficiency-card");
  const wDiv=document.getElementById("sufficiency-warnings");
  if(warnings.length>0){
    wCard.style.display="block";
    wDiv.innerHTML=warnings.map(w=>`<div class="alert-item alert-item--warning"><span class="alert-item__icon">⚠️</span><div class="alert-item__content"><div class="alert-item__msg">${w.msg}</div><div class="alert-item__time">Table: ${w.table}</div></div></div>`).join("");
  }else{ wCard.style.display="none"; }

  // Load alerts feed on dashboard
  try{ await loadDashboardAlerts(); }catch(e){ console.warn("Alerts feed error:",e); }
}

async function loadRevenueChart(){
  const d=await api("/api/explore/gold_daily_revenue?limit=90");
  if(d.error) throw new Error(d.error);
  const dateIdx=d.columns.indexOf("date"), revIdx=d.columns.indexOf("revenue"), ordIdx=d.columns.indexOf("total_orders"), custIdx=d.columns.indexOf("unique_customers");
  const rows=d.rows.slice().reverse();
  const labels=rows.map(r=>r[dateIdx]||""), revenue=rows.map(r=>parseFloat(r[revIdx])||0), orders=rows.map(r=>parseInt(r[ordIdx])||0);
  // KPIs
  const totalRev=revenue.reduce((a,b)=>a+b,0), totalOrd=orders.reduce((a,b)=>a+b,0);
  document.getElementById("kpi-revenue").textContent=money(totalRev);
  document.getElementById("kpi-orders").textContent=fmt(totalOrd);
  document.getElementById("kpi-aov").textContent=money(totalOrd>0?totalRev/totalOrd:0);
  const uniqueCust=rows.reduce((a,r)=>a+(parseInt(r[custIdx])||0),0);
  document.getElementById("kpi-customers").textContent=fmt(uniqueCust);

  if(revenueChart){revenueChart.data.labels=labels;revenueChart.data.datasets[0].data=revenue;revenueChart.update("none");return;}
  revenueChart=new Chart(document.getElementById("chart-revenue"),{
    type:"line",data:{labels,datasets:[{label:"Revenue (R$)",data:revenue,borderColor:C.cyan,backgroundColor:hexA(C.cyan,.08),borderWidth:1.5,fill:true,tension:.3,pointRadius:0}]},
    options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{grid:{color:C.grid},ticks:{maxTicksLimit:8,font:{size:8}}},y:{grid:{color:C.grid},ticks:{callback:v=>fmt(v)}}}}
  });
}

async function loadProductsChart(){
  const d=await api("/api/explore/gold_product_performance?limit=50");
  if(d.error) throw new Error(d.error);
  const catIdx=d.columns.indexOf("category"), revIdx=d.columns.indexOf("revenue");
  const catMap={};
  d.rows.forEach(r=>{ const cat=r[catIdx]; catMap[cat]=(catMap[cat]||0)+parseFloat(r[revIdx]||0); });
  const cats=Object.keys(catMap).sort((a,b)=>catMap[b]-catMap[a]);
  const vals=cats.map(c=>catMap[c]);
  const colors=[C.cyan,C.blue,C.purple,C.amber,C.green,C.red,C.gold,C.silver];
  if(productsChart){productsChart.data.labels=cats;productsChart.data.datasets[0].data=vals;productsChart.update("none");return;}
  productsChart=new Chart(document.getElementById("chart-products"),{
    type:"bar",data:{labels:cats,datasets:[{data:vals,backgroundColor:cats.map((_,i)=>hexA(colors[i%colors.length],.7)),borderColor:cats.map((_,i)=>colors[i%colors.length]),borderWidth:1}]},
    options:{responsive:true,maintainAspectRatio:false,indexAxis:"y",plugins:{legend:{display:false}},scales:{x:{grid:{color:C.grid},ticks:{callback:v=>fmt(v)}},y:{grid:{display:false}}}}
  });
}

async function loadSegmentsChart(){
  const d=await api("/api/explore/gold_customer_segments?limit=50");
  if(d.error) throw new Error(d.error);
  const tierIdx=d.columns.indexOf("tier"), countIdx=d.columns.indexOf("customer_count");
  const tierMap={};
  d.rows.forEach(r=>{ const t=r[tierIdx]; tierMap[t]=(tierMap[t]||0)+parseInt(r[countIdx]||0); });
  const tiers=Object.keys(tierMap), vals=tiers.map(t=>tierMap[t]);
  const colors={standard:C.blue,premium:C.amber,vip:C.purple,enterprise:C.cyan};
  if(segmentsChart){segmentsChart.data.labels=tiers;segmentsChart.data.datasets[0].data=vals;segmentsChart.update("none");return;}
  segmentsChart=new Chart(document.getElementById("chart-segments"),{
    type:"doughnut",data:{labels:tiers,datasets:[{data:vals,backgroundColor:tiers.map(t=>hexA(colors[t]||C.cyan,.7)),borderColor:tiers.map(t=>colors[t]||C.cyan),borderWidth:1}]},
    options:{responsive:true,maintainAspectRatio:false,cutout:"60%",plugins:{legend:{position:"right"}}}
  });
}

async function loadPaymentsChart(){
  const d=await api("/api/explore/gold_payment_analysis?limit=50");
  if(d.error) throw new Error(d.error);
  const methIdx=d.columns.indexOf("method"), amtIdx=d.columns.indexOf("total_amount"), statIdx=d.columns.indexOf("status");
  const methMap={};
  d.rows.forEach(r=>{ if(r[statIdx]==="approved"){ const m=r[methIdx]; methMap[m]=(methMap[m]||0)+parseFloat(r[amtIdx]||0); }});
  const meths=Object.keys(methMap).sort((a,b)=>methMap[b]-methMap[a]), vals=meths.map(m=>methMap[m]);
  const colors=[C.cyan,C.green,C.amber,C.blue,C.purple];
  if(paymentsChart){paymentsChart.data.labels=meths;paymentsChart.data.datasets[0].data=vals;paymentsChart.update("none");return;}
  paymentsChart=new Chart(document.getElementById("chart-payments"),{
    type:"bar",data:{labels:meths,datasets:[{data:vals,backgroundColor:meths.map((_,i)=>hexA(colors[i%colors.length],.7)),borderColor:meths.map((_,i)=>colors[i%colors.length]),borderWidth:1}]},
    options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{grid:{color:C.grid}},y:{grid:{color:C.grid},ticks:{callback:v=>fmt(v)}}}}
  });
}

// ── LAYER PAGES (Bronze / Silver / Gold) ──────────────────────
async function loadLayerPage(layer){
  const data=await api("/api/layers");
  const tables=data[layer]||[];
  const container=document.getElementById(layer+"-tables");
  if(!tables.length){ container.innerHTML='<div class="empty-state" style="min-height:30vh"><div class="empty-state__icon">📭</div><h2 class="empty-state__title">No '+layer+' tables yet</h2><p class="empty-state__text">Upload a CSV or load the demo dataset to populate this layer.</p></div>'; return; }
  container.innerHTML=tables.map(t=>`
    <div class="layer-table-card" onclick="openTableDetail('${t.name}')">
      <div class="layer-table-card__left">
        <span class="layer-dot layer-dot--${layer}"></span>
        <div>
          <div class="layer-table-card__name">${t.display_name}</div>
          <div class="layer-table-card__meta">${fmt(t.rows)} rows · ${t.columns} cols · Quality: ${t.quality_score||"—"}/100</div>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:8px">
        <a class="btn btn--secondary btn--export" href="/api/export/${t.name}" onclick="event.stopPropagation()" title="Export CSV">⬇ CSV</a>
        <span class="layer-table-card__arrow">→</span>
      </div>
    </div>`).join("");

  // Show transforms for silver
  if(layer==="silver"){
    const runs=await api("/api/runs");
    const silverRuns=runs.filter(r=>r.layer_to==="silver"&&r.transforms);
    const card=document.getElementById("silver-transforms-card");
    if(silverRuns.length){
      card.style.display="block";
      document.getElementById("silver-transforms").innerHTML=silverRuns.map(r=>`
        <div class="transform-item"><strong>${r.pipeline}</strong><ul>${(r.transforms||[]).map(t=>"<li>"+t+"</li>").join("")}</ul></div>`).join("");
    }else{ card.style.display="none"; }
  }
}

async function viewLayerTable(layer,tableName){
  const data=await api(`/api/explore/${tableName}?limit=200`);
  if(data.error){showToast("Error: "+data.error,"error");return;}
  const card=document.getElementById(layer+"-data-card");
  card.style.display="block";
  document.getElementById(layer+"-data-title").textContent=tableName.toUpperCase()+" ("+data.total+" rows shown)";
  document.getElementById(layer+"-thead").innerHTML="<tr>"+data.columns.map(c=>"<th>"+c+"</th>").join("")+"</tr>";
  document.getElementById(layer+"-tbody").innerHTML=data.rows.map(r=>"<tr>"+r.map(v=>`<td>${v!=null&&v!==""?v:'<span style="color:#ef4444">null</span>'}</td>`).join("")+"</tr>").join("");
  card.scrollIntoView({behavior:"smooth"});
}

// ── PIPELINE RUNS (SaaS-grade) ────────────────────────────────
async function loadRuns(){
  const runs=await api("/api/runs");
  const maxRows=Math.max(...runs.map(r=>r.rows_in||0),1);
  const tbody=document.getElementById("runs-tbody");
  tbody.innerHTML=runs.map((r,i)=>{
    const pct=Math.round(((r.rows_in||0)/maxRows)*100);
    const dropPct=r.rows_in>0?((r.rows_dropped||0)/r.rows_in*100).toFixed(1):0;
    const statusClass=r.status==="success"?"success":r.status==="warning"?"warning":"failed";
    const layerTag=r.layer_to?`<span style="display:inline-block;padding:2px 8px;border-radius:6px;font-size:.7rem;font-weight:600;letter-spacing:1px;background:${r.layer_to==='bronze'?'rgba(255,81,47,.15)':r.layer_to==='silver'?'rgba(166,178,209,.15)':'rgba(255,154,0,.15)'};color:${r.layer_to==='bronze'?C.bronze:r.layer_to==='silver'?C.silver:C.gold}">${r.layer_to.toUpperCase()}</span>`:'—';
    const methodTag=r.layer_from&&r.layer_to?getMethodLabel(r.layer_from,r.layer_to):'—';
    const transforms=r.transforms&&r.transforms.length?r.transforms.map(t=>`<span style="display:inline-block;padding:2px 6px;border-radius:4px;font-size:.65rem;background:rgba(184,41,234,.1);color:var(--purple);margin:2px 2px 0 0">${escapeHtml(t)}</span>`).join(''):'<span style="color:var(--text-muted);font-size:.75rem">—</span>';
    const rowBar=`<div style="display:flex;align-items:center;gap:8px"><div style="flex:1;height:6px;background:rgba(25,23,44,.8);border-radius:3px;min-width:60px;overflow:hidden"><div style="height:100%;width:${pct}%;background:${C.cyan};border-radius:3px;box-shadow:0 0 6px rgba(0,242,255,.3)"></div></div><span style="font-size:.8rem;font-weight:600;min-width:45px;text-align:right">${fmt(r.rows_in)}</span></div>`;
    const rowOutBar=`<div style="display:flex;align-items:center;gap:8px"><div style="flex:1;height:6px;background:rgba(25,23,44,.8);border-radius:3px;min-width:60px;overflow:hidden"><div style="height:100%;width:${r.rows_in>0?Math.round((r.rows_out||0)/(r.rows_in)*100):0}%;background:${C.green};border-radius:3px;box-shadow:0 0 6px rgba(16,185,129,.3)"></div></div><span style="font-size:.8rem;font-weight:600;min-width:45px;text-align:right">${fmt(r.rows_out)}</span></div>`;
    const dropStyle=dropPct>5?`color:${C.red};font-weight:700`:dropPct>0?`color:${C.amber}`:`color:var(--text-muted)`;
    return`
    <tr style="animation:fadeIn .3s ease ${i*0.03}s both">
      <td>
        <div style="font-weight:600;color:${C.cyan};font-size:.85rem;margin-bottom:4px">${escapeHtml(r.pipeline)}</div>
        <div style="display:flex;flex-wrap:wrap;gap:2px;margin-top:4px">${transforms}</div>
      </td>
      <td>${layerTag}<span style="margin:0 6px;color:var(--text-muted)">→</span>${methodTag}</td>
      <td style="font-size:.8rem;white-space:nowrap">${r.started_at||"—"}</td>
      <td style="font-size:.85rem;font-weight:500">${r.duration_sec?r.duration_sec.toFixed(3)+"s":"—"}</td>
      <td>${rowBar}</td>
      <td>${rowOutBar}</td>
      <td style="${dropStyle};font-size:.85rem">${r.rows_dropped||0}${dropPct>0?' ('+dropPct+'%)':''}</td>
      <td><span class="status-pill status-pill--${statusClass}">${r.status.toUpperCase()}</span></td>
    </tr>`;
  }).join("");
}

/** Get a human-readable method label for a pipeline transition */
function getMethodLabel(from,to){
  const methods={
    'ingest→bronze':'Ingestão',
    'bronze→silver':'Limpeza & Validação',
    'silver→gold':'Agregação & Modelagem',
    '—→bronze':'Ingestão Raw',
  };
  const key=`${from||'—'}→${to}`;
  const label=methods[key]||`${from||'—'} → ${to}`;
  const col=to==='bronze'?'rgba(255,81,47,.15)':to==='silver'?'rgba(166,178,209,.15)':'rgba(255,154,0,.15)';
  const textCol=to==='bronze'?C.bronze:to==='silver'?C.silver:C.gold;
  return`<span style="display:inline-block;padding:2px 8px;border-radius:6px;font-size:.7rem;font-weight:600;letter-spacing:.5px;background:${col};color:${textCol}">${label}</span>`;
}

// ── QUALITY PAGE ──────────────────────────────────────────────
async function loadQualityPage(){
  const d=await api("/api/quality");
  const dims=["completeness","accuracy","consistency","freshness","uniqueness"];
  document.getElementById("quality-dashboard").innerHTML=d.by_table.map(t=>{
    const bars=dims.map(dm=>{const v=t[dm]||0;const col=qualityColor(v);return`<div class="quality-bar__row"><span class="quality-bar__label">${dm}</span><div class="quality-bar__track"><div class="quality-bar__fill" style="width:${v}%;background:${col}"></div></div><span class="quality-bar__value" style="color:${col}">${v.toFixed(1)}</span></div>`;}).join("");
    const lc=t.layer==="bronze"?C.bronze:t.layer==="silver"?C.silver:C.gold;
    return`<div class="quality-card"><div class="quality-card__title">${t.table}</div><div class="quality-card__layer" style="color:${lc}">${t.layer.toUpperCase()} · Overall: ${t.overall.toFixed(1)}/100</div><div class="quality-bar">${bars}</div></div>`;
  }).join("");
}

// ── UPLOAD / DEMO ─────────────────────────────────────────────
async function handleUpload(){
  const f=document.getElementById("file-input").files[0];if(!f)return;
  showLoading("Uploading "+f.name+" and running pipeline...");
  const form=new FormData();form.append("file",f);
  try{const r=await(await fetch("/api/upload",{method:"POST",body:form})).json();hideLoading();
    if(r.success){showToast("CSV processed: "+fmt(r.rows)+" rows through pipeline","success");await loadSources();navigate("dashboard");}
    else showToast("Upload failed: "+r.error,"error");
  }catch(e){hideLoading();showToast("Error: "+e.message,"error");}
}
async function loadDemo(){
  showLoading("Generating ~22K records & running full pipeline...\nThis takes 15-30 seconds.");
  try{const r=await(await fetch("/api/demo/load",{method:"POST"})).json();hideLoading();
    if(r.success){showToast("Demo loaded! "+r.sources.length+" sources through Bronze → Silver → Gold","success");await loadSources();navigate("dashboard");}
    else{showToast("Failed: "+r.error,"error");console.error(r.traceback);}
  }catch(e){hideLoading();showToast("Error: "+e.message,"error");}
}
async function runSQL(){
  const q=document.getElementById("sql-input").value.trim();if(!q)return;
  const div=document.getElementById("sql-result");div.innerHTML='<span style="color:var(--text-muted)">Running...</span>';
  try{const d=await api("/api/sql",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({query:q})});
    if(d.error){div.innerHTML=`<span style="color:${C.red}">${d.error}</span>`;return;}
    div.innerHTML=`<p style="font-size:.65rem;color:var(--text-muted);margin-bottom:6px">${d.row_count} rows</p><div class="table-wrap table-wrap--tall"><table class="data-table"><thead><tr>${d.columns.map(c=>"<th>"+c+"</th>").join("")}</tr></thead><tbody>${d.rows.slice(0,100).map(r=>"<tr>"+r.map(v=>"<td>"+v+"</td>").join("")+"</tr>").join("")}</tbody></table></div>`;
  }catch(e){div.innerHTML=`<span style="color:${C.red}">Error: ${e.message}</span>`;}
}

// Drag & drop
const dz=document.getElementById("upload-zone");
if(dz){dz.addEventListener("dragover",e=>{e.preventDefault();dz.style.borderColor=C.cyan;});dz.addEventListener("dragleave",()=>{dz.style.borderColor="";});dz.addEventListener("drop",e=>{e.preventDefault();dz.style.borderColor="";const f=e.dataTransfer.files[0];if(f&&f.name.endsWith(".csv")){const dt=new DataTransfer();dt.items.add(f);document.getElementById("file-input").files=dt.files;handleUpload();}});}

// Boot
updateClock();setInterval(updateClock,1000);
loadSources().then(()=>navigate("dashboard"));
setInterval(()=>{if(document.querySelector("#page-dashboard.active"))loadDashboard();},15000);

// ── DASHBOARD ALERTS FEED ─────────────────────────────────────
async function loadDashboardAlerts(){
  const alerts=await api("/api/alerts");
  const container=document.getElementById("dashboard-alerts");
  const badge=document.getElementById("alert-count-badge");
  const navBadge=document.getElementById("badge-alerts");
  if(badge) badge.textContent=alerts.length;
  if(navBadge) navBadge.textContent=alerts.length;
  if(!container)return;
  if(!alerts.length){container.innerHTML='<p style="font-size:.7rem;color:var(--text-muted);padding:8px">No active alerts</p>';return;}
  container.innerHTML=alerts.slice(0,8).map(a=>`
    <div class="alert-item alert-item--${a.severity}">
      <span class="alert-item__badge alert-item__badge--${a.severity}">${a.severity}</span>
      <div class="alert-item__content">
        <div class="alert-item__msg">${escapeHtml(a.message)}</div>
        <div class="alert-item__time">${a.table_name||""} · ${a.time?timeAgo(a.time):""}</div>
      </div>
    </div>`).join("");
}

// ── ALERTS PAGE ───────────────────────────────────────────────
async function loadAlertsPage(){
  const [alerts,summary]=await Promise.all([api("/api/alerts"),api("/api/alerts/summary")]);
  const sumDiv=document.getElementById("alerts-summary");
  const listDiv=document.getElementById("alerts-full-list");
  const navBadge=document.getElementById("badge-alerts");
  if(navBadge) navBadge.textContent=alerts.length;
  if(sumDiv){
    const pills=Object.entries(summary).map(([sev,count])=>{
      const col=sev==="error"?"var(--red)":sev==="warning"?"var(--amber)":"var(--blue)";
      return`<span class="alerts-summary__pill" style="background:${col}20;color:${col}">${sev}: ${count}</span>`;
    }).join("");
    sumDiv.innerHTML=pills||'<span style="font-size:.7rem;color:var(--text-muted)">No active alerts</span>';
  }
  if(!listDiv)return;
  if(!alerts.length){listDiv.innerHTML='<p style="font-size:.75rem;color:var(--text-muted);padding:20px;text-align:center">All clear! No active alerts.</p>';return;}
  listDiv.innerHTML=alerts.map(a=>`
    <div class="alert-item alert-item--${a.severity}" id="alert-${a.id}">
      <span class="alert-item__badge alert-item__badge--${a.severity}">${a.severity}</span>
      <div class="alert-item__content">
        <div class="alert-item__msg">${escapeHtml(a.message)}</div>
        <div class="alert-item__time">${a.category} · ${a.table_name||""} · ${a.time?timeAgo(a.time):""}</div>
      </div>
      <button class="alert-item__resolve" onclick="resolveAlert(${a.id})">✓ Resolve</button>
    </div>`).join("");
}

async function resolveAlert(id){
  await api(`/api/alerts/${id}/resolve`,{method:"POST"});
  const el=document.getElementById("alert-"+id);
  if(el){el.style.opacity="0";setTimeout(()=>el.remove(),300);}
  showToast("Alert resolved","success");
}

// ── LINEAGE PAGE (Interactive Drag & Drop) ────────────────────
let lineageNodes=[], lineageLinks=[], lineageDrag=null;

async function loadLineagePage(){
  const data=await api("/api/lineage");
  const canvas=document.getElementById("lineage-canvas");
  if(!canvas||!data.nodes||!data.nodes.length){
    document.getElementById("lineage-graph").innerHTML='<p style="font-size:.75rem;color:var(--text-muted);padding:40px;text-align:center">Sem dados de linhagem. Carregue o demo ou faça upload de um CSV.</p>';
    return;
  }
  const container=document.getElementById("lineage-graph");
  const W=container.clientWidth, H=Math.max(500,data.nodes.length*50);
  canvas.width=W;canvas.height=H;
  container.style.minHeight=H+"px";

  // Position nodes by layer
  const layerX={source:80,bronze:W*0.28,silver:W*0.52,gold:W*0.78};
  const layerColors={source:"#00f2ff",bronze:"#ff512f",silver:"#a6b2d1",gold:"#ff9a00"};
  const layerCounts={source:0,bronze:0,silver:0,gold:0};
  data.nodes.forEach(n=>{ const l=n.layer||"source"; layerCounts[l]=(layerCounts[l]||0)+1; });
  const layerIdx={source:0,bronze:0,silver:0,gold:0};
  lineageNodes=data.nodes.map(n=>{
    const l=n.layer||"source";
    const total=layerCounts[l]||1;
    const idx=layerIdx[l]++;
    const spacing=H/(total+1);
    return{id:n.id,x:layerX[l]||80,y:spacing*(idx+1),layer:l,w:110,h:36,color:layerColors[l]||"#00f2ff"};
  });
  lineageLinks=data.links;
  renderLineage();
  setupLineageDrag(canvas);
}

function renderLineage(){
  const canvas=document.getElementById("lineage-canvas");
  if(!canvas)return;
  const ctx=canvas.getContext("2d");
  const W=canvas.width,H=canvas.height;
  ctx.clearRect(0,0,W,H);

  // Draw edges with smooth bezier curves
  lineageLinks.forEach(link=>{
    const sn=lineageNodes.find(n=>n.id===link.source);
    const tn=lineageNodes.find(n=>n.id===link.target);
    if(!sn||!tn)return;
    const sx=sn.x+sn.w/2, sy=sn.y;
    const tx=tn.x-tn.w/2, ty=tn.y;
    // Gradient line
    const grad=ctx.createLinearGradient(sx,sy,tx,ty);
    grad.addColorStop(0,sn.color+"80");
    grad.addColorStop(1,tn.color+"80");
    ctx.strokeStyle=grad;
    ctx.lineWidth=2;
    ctx.beginPath();ctx.moveTo(sx,sy);
    const mx=(sx+tx)/2;
    ctx.bezierCurveTo(mx,sy,mx,ty,tx,ty);
    ctx.stroke();
    // Animated arrowhead
    const angle=Math.atan2(ty-sy,tx-mx);
    ctx.fillStyle=tn.color;
    ctx.beginPath();ctx.moveTo(tx,ty);
    ctx.lineTo(tx-10*Math.cos(angle-0.35),ty-10*Math.sin(angle-0.35));
    ctx.lineTo(tx-10*Math.cos(angle+0.35),ty-10*Math.sin(angle+0.35));
    ctx.fill();
    // Edge label
    if(link.transformation){
      ctx.fillStyle="rgba(184,41,234,0.6)";
      ctx.font="9px Inter,sans-serif";
      ctx.textAlign="center";
      ctx.fillText(link.transformation,(sx+tx)/2,(sy+ty)/2-6);
    }
  });

  // Draw nodes with glass effect
  lineageNodes.forEach(n=>{
    const rx=n.x-n.w/2, ry=n.y-n.h/2;
    // Shadow
    ctx.shadowColor=n.color+"40";
    ctx.shadowBlur=12;
    // Glass background
    ctx.fillStyle="rgba(12,11,24,0.9)";
    ctx.strokeStyle=n.color;
    ctx.lineWidth=1.5;
    ctx.beginPath();ctx.roundRect(rx,ry,n.w,n.h,8);ctx.fill();ctx.stroke();
    ctx.shadowBlur=0;
    // Top glass edge
    ctx.strokeStyle="rgba(255,255,255,0.06)";
    ctx.lineWidth=1;
    ctx.beginPath();ctx.moveTo(rx+8,ry);ctx.lineTo(rx+n.w-8,ry);ctx.stroke();
    // Layer label
    ctx.fillStyle=n.color;
    ctx.font="bold 10px Inter,sans-serif";
    ctx.textAlign="center";
    ctx.textBaseline="top";
    ctx.fillText(n.layer.toUpperCase(),n.x,ry+5);
    // Table name
    ctx.fillStyle="#e2e8f0";
    ctx.font="9px 'JetBrains Mono',monospace";
    const label=n.id.replace(/^(bronze_|silver_|gold_|source:)/,"");
    ctx.fillText(label.length>14?label.substring(0,14)+"…":label,n.x,ry+19);
  });
}

function setupLineageDrag(canvas){
  // Remove old listeners by replacing canvas
  const newCanvas=canvas.cloneNode(true);
  canvas.parentNode.replaceChild(newCanvas,canvas);
  const ctx=newCanvas.getContext("2d");

  newCanvas.addEventListener("mousedown",e=>{
    const rect=newCanvas.getBoundingClientRect();
    const mx=e.clientX-rect.left, my=e.clientY-rect.top;
    // Find which node was clicked (check in reverse for top-most)
    for(let i=lineageNodes.length-1;i>=0;i--){
      const n=lineageNodes[i];
      if(mx>=n.x-n.w/2 && mx<=n.x+n.w/2 && my>=n.y-n.h/2 && my<=n.y+n.h/2){
        lineageDrag={node:n,offsetX:mx-n.x,offsetY:my-n.y};
        newCanvas.style.cursor="grabbing";
        return;
      }
    }
  });

  newCanvas.addEventListener("mousemove",e=>{
    if(!lineageDrag){
      // Hover cursor
      const rect=newCanvas.getBoundingClientRect();
      const mx=e.clientX-rect.left, my=e.clientY-rect.top;
      let over=false;
      for(const n of lineageNodes){
        if(mx>=n.x-n.w/2 && mx<=n.x+n.w/2 && my>=n.y-n.h/2 && my<=n.y+n.h/2){over=true;break;}
      }
      newCanvas.style.cursor=over?"grab":"default";
      return;
    }
    const rect=newCanvas.getBoundingClientRect();
    const mx=e.clientX-rect.left, my=e.clientY-rect.top;
    lineageDrag.node.x=mx-lineageDrag.offsetX;
    lineageDrag.node.y=my-lineageDrag.offsetY;
    renderLineage();
  });

  newCanvas.addEventListener("mouseup",()=>{
    lineageDrag=null;
    newCanvas.style.cursor="grab";
  });

  newCanvas.addEventListener("mouseleave",()=>{
    lineageDrag=null;
    newCanvas.style.cursor="default";
  });
}

// ── TABLE DETAIL MODAL ────────────────────────────────────────
async function openTableDetail(tableName){
  const data=await api(`/api/table/${tableName}/detail`);
  if(data.error){showToast("Error: "+data.error,"error");return;}
  document.getElementById("modal-title").innerHTML=`<span class="layer-dot layer-dot--${data.layer}"></span> ${data.display_name} <span style="font-size:.6rem;color:var(--text-muted);font-weight:400">${data.layer.toUpperCase()} · ${fmt(data.rows)} rows · ${data.columns} cols</span>`;

  // Schema tab
  const schemaHtml=data.schema&&data.schema.length?'<div class="schema-grid">'+data.schema.map(s=>`<div class="schema-col"><div class="schema-col__name">${escapeHtml(s.name)}</div><div class="schema-col__type">${s.type||"unknown"}</div></div>`).join("")+"</div>":'<p style="color:var(--text-muted)">No schema data</p>';
  document.getElementById("modal-schema").innerHTML=schemaHtml;

  // Profile tab
  const profHtml=data.profiles&&data.profiles.length?data.profiles.map(p=>`<div style="margin-bottom:10px"><div style="font-size:.72rem;font-weight:600;color:var(--text-primary)">${escapeHtml(p.column)} <span style="color:var(--text-muted);font-weight:400">${p.type}</span></div><div class="profile-bar"><span class="profile-bar__label">Nulls</span><div class="profile-bar__track"><div class="profile-bar__fill" style="width:${p.nulls||0}%;background:var(--red)"></div></div><span style="font-size:.6rem;color:var(--text-muted)">${(p.nulls||0).toFixed(1)}%</span></div><div class="profile-bar"><span class="profile-bar__label">Unique</span><div class="profile-bar__track"><div class="profile-bar__fill" style="width:${p.uniques||0}%"></div></div><span style="font-size:.6rem;color:var(--text-muted)">${(p.uniques||0).toFixed(1)}%</span></div>${p.mean!=null?`<div style="font-size:.6rem;color:var(--text-muted);margin-top:2px">min: ${p.min} · max: ${p.max} · mean: ${Number(p.mean).toFixed(2)}</div>`:""}</div>`).join(""):'<p style="color:var(--text-muted)">No profile data</p>';
  document.getElementById("modal-profile").innerHTML=profHtml;

  // Quality tab
  if(data.quality){
    const dims=["completeness","accuracy","consistency","freshness","uniqueness"];
    document.getElementById("modal-quality").innerHTML=`<div style="font-size:1.5rem;font-weight:700;color:${qualityColor(data.quality.overall)};margin-bottom:12px">${data.quality.overall.toFixed(1)}/100</div>`+dims.map(d=>{const v=data.quality[d]||0;return`<div class="quality-bar__row"><span class="quality-bar__label">${d}</span><div class="quality-bar__track"><div class="quality-bar__fill" style="width:${v}%;background:${qualityColor(v)}"></div></div><span class="quality-bar__value" style="color:${qualityColor(v)}">${v.toFixed(1)}</span></div>`;}).join("");
  }else{document.getElementById("modal-quality").innerHTML='<p style="color:var(--text-muted)">No quality data</p>';}

  // Data tab
  if(data.sample&&data.sample.rows.length){
    document.getElementById("modal-data").innerHTML=`<div class="table-wrap table-wrap--tall"><table class="data-table"><thead><tr>${data.sample.columns.map(c=>"<th>"+escapeHtml(c)+"</th>").join("")}</tr></thead><tbody>${data.sample.rows.slice(0,30).map(r=>"<tr>"+r.map(v=>`<td>${v!=null&&v!==""?escapeHtml(String(v)):'<span style="color:var(--red)">null</span>'}</td>`).join("")+"</tr>").join("")}</tbody></table></div>`;
  }else{document.getElementById("modal-data").innerHTML='<p style="color:var(--text-muted)">No data</p>';}

  switchModalTab("schema");
  document.getElementById("modal-backdrop").classList.add("active");
}

function closeModal(){document.getElementById("modal-backdrop").classList.remove("active");}
function switchModalTab(tab){
  document.querySelectorAll(".modal__tab").forEach(t=>t.classList.toggle("active",t.dataset.tab===tab));
  document.querySelectorAll(".modal__tab-content").forEach(t=>t.classList.toggle("active",t.id==="modal-"+tab));
}
document.addEventListener("keydown",e=>{if(e.key==="Escape")closeModal();});

// ── RE-RUN PIPELINE ───────────────────────────────────────────
async function rerunPipeline(){
  if(!confirm("Re-run all pipelines (Bronze→Silver→Gold)?"))return;
  showLoading("Re-running all pipelines...");
  try{
    const r=await api("/api/pipeline/run",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({})});
    hideLoading();
    if(r.success){showToast(`Pipeline complete: ${r.runs.length} runs`,"success");navigate("dashboard");}
    else showToast("Error: "+(r.error||"Unknown"),"error");
  }catch(e){hideLoading();showToast("Error: "+e.message,"error");}
}

// ── HTML ESCAPE (security best practice) ──────────────────────
function escapeHtml(str){
  if(str==null)return"";
  const div=document.createElement("div");div.textContent=String(str);return div.innerHTML;
}
