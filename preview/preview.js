const themeToggle = document.getElementById("themeToggle");
const root = document.documentElement;
function updateThemeLabel() {
  themeToggle.title = root.dataset.theme === "dark" ? "切换到亮色" : "切换到暗色";
  themeToggle.setAttribute("aria-label", themeToggle.title);
}
updateThemeLabel();
themeToggle.onclick = () => {
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  updateThemeLabel();
  try { localStorage.setItem("sprite-studio.theme", root.dataset.theme); }
  catch { /* Keep the theme for this page. */ }
};

const source = document.getElementById("source");
const query = document.getElementById("query");
const statusText = document.getElementById("status");
const library = location.hash === "#github" ? "github" : "local";
source.querySelector('input[value="' + library + '"]').checked = true;
// Short, non-looping cues. One shared audio context for the page.
const soundToggle = document.getElementById("sound");
const cues = {
  tap: [740], step: [523], switch: [440,660], open: [523,784],
  close: [659,440], save: [784,988,1175], remove: [659,494],
  load: [392,523], ready: [523,659,784], error: [294,220]
};
let audio;
try { soundToggle.checked = localStorage.getItem("sprite-studio.sound") !== "off"; }
catch { /* Storage may be disabled. */ }

function sound(name) {
  if (!soundToggle.checked || document.hidden) return;
  const Context = window.AudioContext || window.webkitAudioContext;
  if (!Context) return;
  try {
    audio ??= new Context();
    if (audio.state !== "running") {
      // Avoid queuing page-load sounds for the user's first click.
      if (!navigator.userActivation?.isActive) return;
      audio.resume().catch(() => {});
    }
    const now = audio.currentTime;
    cues[name].forEach((hz, i) => {
      const start = now + i * 0.055;
      const osc = audio.createOscillator();
      const volume = audio.createGain();
      osc.type = "square";
      osc.frequency.value = hz;
      volume.gain.setValueAtTime(0, start);
      volume.gain.linearRampToValueAtTime(0.028, start + 0.004);
      volume.gain.exponentialRampToValueAtTime(0.0001, start + 0.053);
      osc.connect(volume).connect(audio.destination);
      osc.start(start);
      osc.stop(start + 0.055);
    });
  } catch { /* Audio is optional. */ }
}

soundToggle.onchange = () => {
  try { localStorage.setItem("sprite-studio.sound", soundToggle.checked ? "on" : "off"); }
  catch { /* Keep the setting for this page. */ }
  if (soundToggle.checked) sound("switch");
  else if (audio) {
    audio.close().catch(() => {});
    audio = null;
  }
};

document.addEventListener("click", e => {
  const btn = e.target.closest("button,summary");
  if (!btn || btn.disabled || btn.closest("#soundBank,#soundEditor") || btn.matches("#close,#closeCompare,#closeSandbox,#closeExport")) return;
  if (btn.matches(".star,.pick")) sound(btn.getAttribute("aria-pressed") === "true" ? "remove" : "save");
  else if (btn.matches(".tile > :first-child,#compare,#btnSandbox")) sound("open");
  else if (btn.closest("#skelButtons,#catButtons,#related")) sound("switch");
  else if (btn.closest("#frames")) sound("step");
  else sound("tap");
}, true);
document.addEventListener("change", e => {
  if (e.isTrusted && e.target.matches("select,#chkBaseline,#position")) sound("step");
});
document.addEventListener("close", e => {
  if (e.target.matches("dialog:not(#exportMenu)")) sound("close");
}, true);

let reloadTimer;
source.onchange = e => {
  clearTimeout(reloadTimer);
  if (e.target.value === library) return;
  sound("load");
  const next = e.target.value;
  reloadTimer = setTimeout(() => {
    location.hash = next;
    location.reload();
  }, soundToggle.checked ? 130 : 0);
};
const loading = document.getElementById("loading");
if (library === "github") loading.textContent = "正在加载 GitHub 动作库…";

// --- GitHub action library install ---
const btnInstall = document.getElementById("btnInstall");
let installTimer = null;

function fmtMB(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 MB";
  const mb = bytes / 1048576;
  return mb >= 1 ? mb.toFixed(1) + " MB" : Math.max(1, Math.round(bytes / 1024)) + " KB";
}

function renderInstall(st) {
  btnInstall.hidden = false;
  btnInstall.title = st.path ? `动作库位置：${st.path}` : "";
  if (st.error && !st.busy && st.phase !== "error") {
    btnInstall.disabled = true;
    btnInstall.textContent = "仓库配置有误";
    btnInstall.title = st.error;
    return;
  }
  if (st.busy) {
    btnInstall.disabled = true;
    if (st.phase === "download") {
      if (st.method === "git" || st.method === "git-pull") {
        btnInstall.textContent = st.method === "git-pull" ? "git pull 更新中…" : "git clone 下载中…";
      } else if (st.total > 0) {
        const pct = Math.min(99, Math.round(st.downloaded * 100 / st.total));
        btnInstall.textContent = `下载中 ${pct}% · ${fmtMB(st.downloaded)} / ${fmtMB(st.total)}`;
      } else {
        btnInstall.textContent = `下载中 · ${fmtMB(st.downloaded)}`;
      }
    } else {
      btnInstall.textContent = { prepare: "准备下载…", extract: "解压中…", swap: "替换本地库…" }[st.phase] || "处理中…";
    }
    if (st.message) btnInstall.title = st.message;
    return;
  }
  btnInstall.disabled = false;
  if (st.phase === "error") {
    btnInstall.textContent = "安装失败，点击重试";
    btnInstall.title = st.error || "未知错误";
    return;
  }
  if (!st.installed) {
    btnInstall.textContent = "⬇ 从 GitHub 安装到本地";
    if (st.repository) btnInstall.title = `${st.repository} (${st.branch}) → ${st.path}`;
  } else {
    btnInstall.textContent = (st.git && st.gitTool) ? "⟳ 更新本地动作库" : "⟳ 重新下载动作库";
  }
}

async function fetchInstallStatus() {
  const r = await fetch("/api/install/status");
  const st = await r.json();
  if (!r.ok) throw Error(st.error || ("HTTP " + r.status));
  return st;
}

async function pollInstall() {
  try {
    const st = await fetchInstallStatus();
    renderInstall(st);
    if (st.busy) return;
    clearInterval(installTimer);
    installTimer = null;
    if (st.phase === "done") {
      btnInstall.disabled = true;
      sound("ready");
      btnInstall.textContent = "✓ 已安装";
      statusText.textContent = `动作库已就绪（${st.message || st.path}），正在切换到本地源…`;
      setTimeout(() => { location.hash = ""; location.reload(); }, 900);
    }
  } catch (e) { /* transient network error: keep polling */ }
}

btnInstall.onclick = async () => {
  btnInstall.disabled = true;
  btnInstall.textContent = "开始安装…";
  try {
    const r = await fetch("/api/install", { method: "POST" });
    if (!r.ok && r.status !== 409) {
      const info = await r.json().catch(() => ({}));
      throw Error(info.error || ("HTTP " + r.status));
    }
  } catch (e) {
    btnInstall.disabled = false;
    btnInstall.textContent = "安装失败，点击重试";
    statusText.textContent = "安装失败：" + e.message;
    return;
  }
  if (!installTimer) installTimer = setInterval(pollInstall, 500);
};

(async () => {
  try {
    const st = await fetchInstallStatus();
    renderInstall(st);
    if (st.busy && !installTimer) installTimer = setInterval(pollInstall, 500);
  } catch (e) { /* offline snapshot or old server: hide the button */ }
})();

async function start() {
const response = await fetch("/api/actions?source=" + library);
const SKELETONS = await response.json();
if (!response.ok) throw Error(SKELETONS.error);
query.oninput = renderGrid;
if (!SKELETONS.length) throw Error("暂无可用体型");
const $ = id => document.getElementById(id);
const names = {
  "64px_chibi_mini":"迷你", "64px_chibi_2h":"二头身", "64px_3h":"三头身",
  "64px_chibi_f":"少女", "64px_6h_f":"六头身", "64px_quad_shiba":"柴犬",
  "64px_quad_horse_guide":"马匹素体", "64px_wyvern_guide":"飞龙素体",
  "256px_hd_chibi":"HD 娃娃", "256px_hd_chibi_f":"HD Q版", "256px_hd_7h_f":"HD 高挑"
};
const order = Object.keys(names);
const rank = id => order.includes(id) ? order.indexOf(id) : order.length;
SKELETONS.sort((a,b) => rank(a.id) - rank(b.id));
const groups = {
  待机:["idle"], 移动:["walk","run","fly","movement"], 骑乘:["mounted"], 战斗:["combat","attack"],
  受击:["hurt","downed"], 表情:["emote"]
};
const category = act => Object.keys(groups).find(k => groups[k].includes(act.category)) || act.category;
const icons = {
  音效:"M1 6h3l5-4v12l-5-4H1zM11 5h2v6h-2zM14 3h2v10h-2z",
  特效:"M7 0l2 6 6 2-6 2-2 6-2-6-5-2 5-2zM13 0l1 2 2 1-2 1-1 2-1-2-2-1 2-1z",
  武器:"M1 1h4l4 5-2 2-6-4zm14 0v4l-5 5 2 2-2 1-2-2-4 4-2-2 4-4-2-2 2-1 2 2zM12 11l3 2-2 2-2-3z",
  收藏:"M8 0l2.4 5 5.6.8-4 4 1 5.7-5-2.7-5 2.7 1-5.7-4-4L5.6 5z",
  全部:"M1 1h6v6H1zM9 1h6v6H9zM1 9h6v6H1zM9 9h6v6H9z",
  待机:"M6 0h4v4H6zM4 5h8v1h1v5h-2V8h-1v8H8v-5H7v5H5V8H4v3H2V6h2z",
  移动:"M10 0h4v4h-4zM4 4h6v1h1v2h4v2h-5V8H9v2h2v1h1v5H9v-4H6v2H4v1H0v-2h3v-2h2V9h1V6H5v2H2V6h2z",
  战斗:"M12 1h3v4L8 12l2 2-2 1-3-3-3 3-2-2 3-3-2-3 2-1 2 2z",
  受击:"M8 0l2 5 6-2-3 5 3 5-6-2-2 5-2-5-6 2 3-5-3-5 6 2z",
  表情:"M1 3h14v10H1zM4 5v2h2V5zM10 5v2h2V5zM4 8v2h2v1h4v-1h2V8h-2v1H6V8z"
};
const first = ["stand_front","idle_left","stand_back","idle_breath","diag_se_idle","walk_down","walk_left","walk_up","run_left","attack_left","hurt","downed"];
const priority = act => first.includes(act.key) ? first.indexOf(act.key) : first.length;
const drawer = $("drawer");
const stateList = [];
let sk, CELL_W, CELL_H, RENDER_STYLE, FOOT_Y, ACTIONS;
let playing = true, scale = 2, speed = 1, showBaseline = false, activeCat = "全部";
let selected = null;

function currentSkeleton() { return sk; }
const sounds = actionSounds({ $,setPlaying,getSpeed:()=>speed,isPlaying:()=>playing });
const weapons = weaponEditor({ $, loadLayer, canvasPNG, zipArchive, setPlaying, sounds });
function effectiveScale(n) { return n * 64 / CELL_W; }

const gallery = $("fxGallery");
let browsingFX = false;
function selectSkeleton(item,showEffects=false) {
  if (browsingFX!==showEffects) query.value = "";
  browsingFX = showEffects;
  query.placeholder = browsingFX ? "搜索特效" : "搜索动作";
  query.setAttribute("aria-label",query.placeholder);
  $("btnSandbox").disabled = browsingFX;
  $("grid").setAttribute("aria-label",browsingFX ? "特效列表" : "动作列表");
  document.body.classList.toggle("fx-gallery",browsingFX);
  picks.clear();
  mountRequest++;
  mountSelect.value = "";
  mounted.clear();
  $("showMask").checked = $("exportMask").checked = false;
  syncMaskOptions();
  $("mountStatus").textContent = "";
  sk = item;
  CELL_W = sk.cellW;
  CELL_H = sk.cellH;
  FOOT_Y = sk.footY || CELL_H-2;
  RENDER_STYLE = sk.renderStyle;
  ACTIONS = [...sk.actions].sort((a,b) => priority(a)-priority(b));
  [...$("skelButtons").children].forEach((btn,i) => {
    const active = browsingFX ? btn===gallery : SKELETONS[i-1]===sk;
    btn.classList.toggle("active",active);
    btn.setAttribute("aria-pressed",active);
  });
  activeCat = "全部";
  const cats = new Set(ACTIONS.map(category));
  cats.add("音效");
  if (sk.id === "64px_3h") cats.add("武器");
  const tabs = $("catButtons");
  tabs.replaceChildren();
  const categories = browsingFX ? ["全部","Leira","可调色"] :
    ["全部","收藏",...new Set(["武器","音效",...Object.keys(groups),...cats].filter(c=>cats.has(c)))];
  for (const c of categories) {
    const btn = document.createElement("button");
    const path = icons[c] || (browsingFX ? icons.特效 : icons.全部);
    btn.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path fill-rule="evenodd" d="'+path+'"/></svg>';
    btn.append(c);
    btn.onclick = () => {
      if (["音效","武器"].includes(c)) sounds.unlock();
      if (c==="音效" && activeCat==="武器") $("soundSource").value="weapon";
      activeCat = c; renderGrid();
    };
    tabs.append(btn);
  }
  renderGrid();
  if (!browsingFX) loadSandboxAssets();
}

gallery.onclick = () => selectSkeleton(sk,true);
$("editFX").onclick = () => {
  const edit = $("editFX").getAttribute("aria-pressed")!=="true";
  $("editFX").setAttribute("aria-pressed",edit);
  $("editFX").textContent = edit ? "返回武器调整" : "编辑特效";
  renderGrid();
};

function buildSkeletonButtons() {
  const wrap = $("skelButtons");
  for (const item of SKELETONS) {
    const btn = document.createElement("button");
    const canvas = document.createElement("canvas");
    canvas.width = item.cellW;
    canvas.height = item.cellH;
    canvas.classList.toggle("hd",item.renderStyle === "hd");
    const act = item.actions.find(a => a.key === "stand_front") || item.actions.find(a => a.category === "idle") || item.actions[0];
    if (act) {
      const img = new Image();
      img.onload = () => canvas.getContext("2d").drawImage(img,0,0);
      img.src = act.dataUrl;
    }
    btn.append(canvas,names[item.id] || item.id);
    btn.title = item.label;
    btn.onclick = () => selectSkeleton(item);
    wrap.append(btn);
  }
  $("skelCtrl").firstElementChild.onclick = () => wrap.scrollBy({left:-wrap.clientWidth,behavior:"smooth"});
  $("skelCtrl").lastElementChild.onclick = () => wrap.scrollBy({left:wrap.clientWidth,behavior:"smooth"});
}

const mountSelect = $("mountSelect");
const mountUrls = {
  horse: "/resources/64px_3h/mounts/horse.png",
  wyvern: "/resources/64px_3h/mounts/wyvern.png"
};
const rideKey = /^ride_(horse_walk|horse_run|wyvern_idle|wyvern_fly)_(s|se|e|ne|n|nw|w|sw)$/;
const isRide = act => sk.id === "64px_3h" && (rideKey.test(act.key) || !!act.mountUrl);
let mounted = new Map(), mountRequest = 0;

async function loadLayer(url) {
  const img = new Image();
  if (url.startsWith("https:")) img.crossOrigin = "anonymous";
  img.src = url;
  await img.decode();
  return img;
}

// Align the seated rider to the target pose without changing the source strip.
function riderAnchors(img) {
  const canvas = document.createElement("canvas");
  canvas.width = 768;
  canvas.height = 64;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img,0,0);
  const pixels = ctx.getImageData(0,0,768,64).data;
  return Array.from({length:12},(_,i) => {
    let left=64, right=0, top=64, bottom=0;
    for (let y=0;y<64;y++) for (let x=0;x<64;x++) {
      if (!pixels[4*(y*768+i*64+x)+3]) continue;
      top=Math.min(top,y);
      bottom=Math.max(bottom,y);
      if (y < top+9) {
        left=Math.min(left,x);
        right=Math.max(right,x);
      }
    }
    return {x:(left+right)/2, y:Math.round(top+(bottom-top)*0.65)};
  });
}

const maskType = $("maskType");
$("exportMaskType").replaceChildren(...Array.from(maskType.options, opt => opt.cloneNode(true)));

function syncMaskOptions() {
  for (const opt of maskType.options) opt.disabled = !mounted.size && opt.value !== "rider";
  if (!mounted.size) maskType.value = "rider";
  for (const opt of $("exportMaskType").options) opt.disabled = maskType.options[opt.index].disabled;
  $("exportMaskType").value = maskType.value;
  $("maskHint").hidden = !$("showMask").checked;
  $("maskInfo").hidden = !$("exportMask").checked;
}
$("showMask").onchange = maskType.onchange = () => { syncMaskOptions(); repaintRides(); };
$("exportMaskType").onchange = () => {
  maskType.value = $("exportMaskType").value;
  repaintRides();
};
$("exportMask").onchange = syncMaskOptions;

// Use the same positioned layers for masks, thumbnails and downloads.
const maskCache = new WeakMap();
function maskImage(st, type) {
  const layers = mounted.get(st.act.key);
  const source = layers ? layers[type] : st.img;
  if (maskCache.has(source)) return maskCache.get(source);
  const mask = document.createElement("canvas");
  mask.width = st.act.frames * 64;
  mask.height = 64;
  const ctx = mask.getContext("2d");
  ctx.drawImage(source,0,0);

  ctx.globalCompositeOperation = "source-in";
  ctx.fillStyle = "#fff";
  ctx.fillRect(0,0,mask.width,mask.height);
  maskCache.set(source,mask);
  return mask;
}

function rideStrip(act, mode, layers, poses) {
  const [,motion,dir] = rideKey.exec(act.key);
  const animal = mode === "auto" ? motion.split("_")[0] : mode;
  const fast = motion === "horse_run" || motion === "wyvern_fly";
  const gait = animal === "horse" ? (fast ? "run" : "walk") : (fast ? "fly" : "idle");
  const target = poses.get("ride_"+animal+"_"+gait+"_"+dir);
  const source = poses.get(act.key);
  const atlas = layers.get(animal);
  const row = (["s","se","e","ne","n","nw","w","sw"].indexOf(dir)+(fast?8:0))*192;
  const sourceAtlas = layers.get(motion.split("_")[0]);
  const strip = document.createElement("canvas");
  strip.width = 768;
  strip.height = 64;
  const mount = strip.cloneNode(), rider = strip.cloneNode(), foreground = strip.cloneNode();
  const ctx = strip.getContext("2d");
  for (let i=0;i<12;i++) {
    // No separate horse idle cycle. Hold the standing pose for seated idle.
    const j = animal === "horse" && motion === "wyvern_idle" ? 0 : i;
    const delta = target.points[j].x-source.points[i].x;
    // Preserve exact mirror pairs even when the head centres differ by half a pixel.
    const dx = ["e","sw","nw"].includes(dir) ? -Math.round(-delta) : Math.round(delta);
    const dy = target.points[j].y-source.points[i].y;
    mount.getContext("2d").drawImage(atlas,j*64,row,64,64,i*64,0,64,64);
    rider.getContext("2d").drawImage(source.img,i*64,0,64,64,i*64+dx,dy,64,64);
    foreground.getContext("2d").drawImage(atlas,j*64,row+64,64,64,i*64,0,64,64);
    // The far boot cutout travels with the rider, even on a different animal.
    foreground.getContext("2d").drawImage(sourceAtlas,i*64,row+128,64,64,i*64+dx,dy,64,64);
  }
  const visible = rider.getContext("2d");
  visible.globalCompositeOperation = "destination-out";
  visible.drawImage(foreground,0,0);
  ctx.drawImage(mount,0,0);
  ctx.drawImage(rider,0,0);
  return {combined:strip,mount,rider,foreground};
}

function repaintRides() {
  for (const st of stateList) if (isRide(st.act)) paint(st.canvas,st,st.curFrame,scale);
  for (const st of picks.values()) st.frame = -1;
  if (selected && $("drawer").open && isRide(selected.act)) {
    const frame = selected.curFrame;
    openAction(selected);
    setFrame(selected,frame);
  }
  if (exportMenu.open) syncMergeOption();
  if (comparison.open) {
    tracks.forEach(track => track.frame=-1);
    showProgress(progress);
  }
}

// Special loops have their own 16-frame mount and occlusion, in rider coordinates.
async function pairedRide(act) {
  const [source,mount,foreground] = await Promise.all(
    [act.dataUrl,act.mountUrl,act.foregroundUrl].map(loadLayer));
  const rider = document.createElement("canvas");
  rider.width = act.frames * 64;
  rider.height = 64;
  const ctx = rider.getContext("2d");
  ctx.drawImage(source,0,0);
  ctx.globalCompositeOperation = "destination-out";
  ctx.drawImage(foreground,0,0);
  const combined = rider.cloneNode();
  combined.getContext("2d").drawImage(mount,0,0);
  combined.getContext("2d").drawImage(rider,0,0);
  return {combined,mount,rider,foreground};
}

mountSelect.onchange = async () => {
  const request = ++mountRequest;
  const mode = mountSelect.value;
  const previousMask = mounted.size ? maskType.value : "foreground";
  mounted = new Map();
  syncMaskOptions();
  $("mergeMount").checked = false;
  $("mountStatus").textContent = mode ? "正在对齐坐骑…" : "";
  repaintRides();
  if (!mode) return;
  try {
    const animals = Object.keys(mountUrls);
    const rides = ACTIONS.filter(act => rideKey.test(act.key));
    const paired = ACTIONS.filter(act => act.mountUrl);
    const layers = new Map(await Promise.all(animals.map(async k => [k,await loadLayer(mountUrls[k])])));
    if (request !== mountRequest) return;
    const poses = new Map(await Promise.all(rides.map(async act => {
      const img = await loadLayer(act.dataUrl);
      return [act.key,{img,points:riderAnchors(img)}];
    })));
    if (request !== mountRequest) return;
    const fixed = await Promise.all(paired.map(async act => [act.key,await pairedRide(act)]));
    if (request !== mountRequest) return;
    mounted = new Map([...fixed,...rides.map(act => [act.key,rideStrip(act,mode,layers,poses)])]);
    maskType.value = previousMask;
    syncMaskOptions();
    $("mountStatus").textContent = mode === "auto" ? "按原坐骑与动作展示" :
      mode === "horse" ? "待机使用静止马姿，飞行对应奔跑" : "步行对应落地待机，奔跑对应飞行";
    if (paired.length && mode !== "auto") $("mountStatus").textContent += "，专属循环保留原坐骑";
  } catch {
    if (request !== mountRequest) return;
    mountSelect.value = "";
    $("mountStatus").textContent = "坐骑加载失败，已恢复仅骑手";
  }
  repaintRides();
};

function paint(canvas, st, frame, size) {
  if (!st.loaded) return;
  if (st.effect) {
    if (canvas.width!==128 || canvas.height!==128) canvas.width = canvas.height = 128;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0,0,128,128);
    ctx.imageSmoothingEnabled = false;
    weaponFX.draw(ctx,st.effect,st.track,frame,["preview",0,0,1],32);
    return;
  }
  const sc = effectiveScale(size);
  const w = Math.round(CELL_W*sc), h = Math.round(CELL_H*sc);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  canvas.classList.toggle("hd",RENDER_STYLE === "hd");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0,0,w,h);
  ctx.imageSmoothingEnabled = RENDER_STYLE === "hd";
  if (showBaseline) {
    ctx.fillStyle = "#e6454580";
    ctx.fillRect(0,Math.floor(FOOT_Y*sc),w,1);
  }
  const showMask = $("showMask").checked && isRide(st.act);
  const image = showMask ? maskImage(st,maskType.value) : mounted.get(st.act.key)?.combined || st.img;
  if (showMask) {
    ctx.fillStyle = "#263549";
    ctx.fillRect(0,0,w,h);
  }
  ctx.drawImage(image,frame*CELL_W,0,CELL_W,CELL_H,0,0,w,h);
}

const storageKey = "sprite-studio.favorites.v1";
let favorites = new Set();
try {
  favorites = new Set(JSON.parse(localStorage.getItem(storageKey) || "[]"));
} catch {
  statusText.textContent = "无法读取本地收藏";
}
const favoriteKey = act => JSON.stringify([sk.id,act.key]);
const picks = new Map();
const comparison = $("comparison");

// Store pre-compressed PNG and GIF files verbatim.
function zipArchive(files) {
  const local = [], directory = [];
  let offset = 0, directorySize = 0;
  for (const {path,bytes} of files) {
    const name = new TextEncoder().encode(path);
    let crc = -1;
    for (const byte of bytes) {
      crc ^= byte;
      for (let i=0; i<8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
    const entry = new DataView(new ArrayBuffer(30));
    entry.setUint32(0,0x04034b50,true);
    entry.setUint16(4,20,true);
    entry.setUint16(6,0x800,true);
    entry.setUint16(12,33,true);
    entry.setUint32(14,~crc,true);
    entry.setUint32(18,bytes.length,true);
    entry.setUint32(22,bytes.length,true);
    entry.setUint16(26,name.length,true);
    local.push(entry,name,bytes);

    const record = new DataView(new ArrayBuffer(46));
    record.setUint32(0,0x02014b50,true);
    record.setUint16(4,20,true);
    new Uint8Array(record.buffer).set(new Uint8Array(entry.buffer,4),6);
    record.setUint32(42,offset,true);
    directory.push(record,name);
    directorySize += record.byteLength + name.length;
    offset += entry.byteLength + name.length + bytes.length;
  }
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0,0x06054b50,true);
  end.setUint16(8,files.length,true);
  end.setUint16(10,files.length,true);
  end.setUint32(12,directorySize,true);
  end.setUint32(16,offset,true);
  return new Blob([...local,...directory,end],{type:"application/zip"});
}

function canvasPNG(canvas) {
  return new Promise((resolve,reject) => canvas.toBlob(blob => {
    if (blob) resolve(blob);
    else reject(Error("图片过大，请减少选择数量后重试。"));
  }, "image/png"));
}

function encodeGIF(ctx, act, width, height) {
  const encoder = gifenc.GIFEncoder();
  const frameTime = 100 / (act.fps || 8);
  for (let i=0; i<act.frames; i++) {
    const {data} = ctx.getImageData(i*width,0,width,height);
    const palette = gifenc.quantize(data,256,{format:"rgba4444",oneBitAlpha:true});
    const transparentIndex = palette.findIndex(color => color[3] === 0);
    const indices = gifenc.applyPalette(data,palette,"rgba4444");
    const ticks = Math.round((i+1)*frameTime) - Math.round(i*frameTime);
    encoder.writeFrame(indices,width,height,{
      palette, delay:10*Math.max(1,ticks), repeat:0, dispose:2,
      transparent:transparentIndex >= 0, transparentIndex
    });
  }
  encoder.finish();
  return encoder.bytes();
}

async function exportActions(format, items, width, height, id, composites, masks, skeleton=sk.id) {
  const files = [];
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d",{willReadFrequently:format === "gif"});
  if (format === "sheet") {
    canvas.width = width * Math.max(...items.map(act => act.frames));
    canvas.height = height * items.length;
  }
  const maskSheet = masks && format === "sheet" ? canvas.cloneNode() : null;
  async function addPNG(path,image) {
    files.push({path,bytes:new Uint8Array(await (await canvasPNG(image)).arrayBuffer())});
  }
  for (const [row,act] of items.entries()) {
    $("exportStatus").textContent = "正在导出 " + (row+1) + " / " + items.length;
    await sounds.append(files,sounds.track(skeleton,act),"audio/"+act.key+"/");
    const mask = masks?.get(act.key);
    if (mask) {
      if (maskSheet) maskSheet.getContext("2d").drawImage(mask,0,row*height);
      else if (format !== "frames") await addPNG("masks/"+act.key+"_mask.png",mask);
    }
    const strip = composites?.get(act.key)?.combined;
    let blob;
    if (strip) {
      blob = await canvasPNG(strip);
    } else {
      const response = await fetch(act.dataUrl);
      if (!response.ok) throw Error("读取失败 · " + act.label);
      blob = await response.blob();
    }
    if (format === "actions") {
      files.push({path:act.key+".png",bytes:new Uint8Array(await blob.arrayBuffer())});
      continue;
    }
    const img = await createImageBitmap(blob);
    try {
      if (format === "sheet") {
        ctx.drawImage(img,0,0,width*act.frames,height,0,row*height,width*act.frames,height);
      } else if (format === "gif") {
        canvas.width = width * act.frames;
        canvas.height = height;
        ctx.drawImage(img,0,0);
        const bytes = encodeGIF(ctx,act,width,height);
        if (!files.length && !masks && items.length === 1) return [id+"-"+act.key+".gif",new Blob([bytes],{type:"image/gif"})];
        files.push({path:act.key+".gif",bytes});
      } else {
        canvas.width = width;
        canvas.height = height;
        for (let i=0; i<act.frames; i++) {
          ctx.clearRect(0,0,width,height);
          ctx.drawImage(img,-i*width,0);
          const png = await canvasPNG(canvas);
          const path = act.key+"/"+String(i+1).padStart(3,"0")+".png";
          files.push({path,bytes:new Uint8Array(await png.arrayBuffer())});
          if (mask) {
            ctx.clearRect(0,0,width,height);
            ctx.drawImage(mask,-i*width,0);
            await addPNG("masks/"+path,canvas);
          }
        }
      }
    } finally {
      img.close();
    }
  }
  if (format === "sheet") {
    if (!maskSheet && !files.length) return [id+"-sheet.png",await canvasPNG(canvas)];
    await addPNG(id+"-sheet.png",canvas);
    if (maskSheet) await addPNG(id+"-sheet_mask.png",maskSheet);
  }
  return [id+"-"+format+".zip",zipArchive(files)];
}

const exportMenu = $("exportMenu");
$("mergeMount").onchange = () => {
  $("stripLabel").textContent = !$("mergeOption").hidden && $("mergeMount").checked ? "合成帧条" : "原始帧条";
};
$("exportPicks").onclick = () => {
  $("exportStatus").textContent = "";
  syncMergeOption();
  exportMenu.showModal();
};
function syncMergeOption() {
  const hasRide = [...picks.values()].some(st => isRide(st.act));
  $("mergeOption").hidden = $("maskOption").hidden = !hasRide;
  syncMaskOptions();
  const pending = hasRide && mountSelect.value && !mounted.size;
  exportMenu.querySelectorAll("[data-format]").forEach(btn => btn.disabled = Boolean(pending));
  $("mergeMount").disabled = !mounted.size;
  $("mergeName").textContent = mounted.size ? mountSelect.selectedOptions[0].text : pending ? "正在对齐坐骑…" : "请先选择骑乘对象";
  $("mergeMount").onchange();
}
$("closeExport").onclick = () => exportMenu.close();
exportMenu.oncancel = e => { if (exportMenu.hasAttribute("aria-busy")) e.preventDefault(); };
exportMenu.onclick = async e => {
  const format = e.target.closest("[data-format]")?.dataset.format;
  if (!format || exportMenu.hasAttribute("aria-busy")) return;
  exportMenu.setAttribute("aria-busy","true");
  const buttons = exportMenu.querySelectorAll("button");
  buttons.forEach(btn => btn.disabled = true);
  try {
    const items = [...picks.values()].map(st => st.act);
    const merge = !$("mergeOption").hidden && $("mergeMount").checked && mounted.size;
    const withMask = !$("maskOption").hidden && $("exportMask").checked;
    const masks = withMask ? new Map([...picks.values()].filter(st => isRide(st.act))
      .map(st => [st.act.key,maskImage(st,maskType.value)])) : null;
    const id = sk.id + (merge ? "-"+mountSelect.value : "") + (withMask ? "-"+maskType.value+"-mask" : "");
    const [filename,blob] = await exportActions(format,items,CELL_W,CELL_H,id,merge ? mounted : null,masks);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href),60000);
    exportMenu.close();
    sound("ready");
  } catch (error) {
    sound("error");
    $("exportStatus").textContent = "导出失败 · " + error.message;
  } finally {
    exportMenu.removeAttribute("aria-busy");
    buttons.forEach(btn => btn.disabled = false);
  }
};

function updatePicks() {
  $("selection").hidden = !picks.size;
  $("pickCount").textContent = "已选 " + picks.size;
  $("compare").disabled = picks.size < 2 || picks.size > 4;
  const strip = $("picks");
  const scroll = strip.scrollLeft;
  strip.replaceChildren();
  for (const [key,st] of picks) {
    const chip = document.createElement("button");
    chip.title = "移除 " + st.act.label;
    chip.setAttribute("aria-label",chip.title);
    chip.onclick = () => { picks.delete(key); updatePicks(); };
    chip.append(st.thumb);
    strip.append(chip);
  }
  strip.scrollLeft = scroll;
  for (const st of stateList) {
    const chosen = picks.has(st.act.key);
    st.pick.disabled = !st.loaded;
    st.pick.textContent = chosen ? "✓" : "";
    st.pick.title = chosen ? "取消选择" : "多选";
    st.pick.setAttribute("aria-label",st.pick.title + " " + st.act.label);
    st.pick.setAttribute("aria-pressed",chosen);
    st.card.classList.toggle("chosen",chosen);
  }
}

function addTools(st, tile) {
  const {act,pick} = st;
  const star = document.createElement("button");
  star.className = "star";
  const key = favoriteKey(act);
  function updateStar() {
    const saved = favorites.has(key);
    star.textContent = saved ? "★" : "☆";
    star.title = saved ? "取消收藏" : "收藏";
    star.setAttribute("aria-label",star.title + " " + act.label);
    star.setAttribute("aria-pressed",saved);
  }
  updateStar();
  star.onclick = () => {
    if (favorites.has(key)) favorites.delete(key);
    else favorites.add(key);
    try {
      localStorage.setItem(storageKey,JSON.stringify([...favorites]));
    } catch {
      statusText.textContent = "无法保存收藏，仅本页有效";
    }
    if (activeCat === "收藏") renderGrid();
    else updateStar();
  };
  pick.className = "pick";
  pick.onclick = () => {
    if (picks.has(act.key)) picks.delete(act.key);
    else picks.set(act.key,{act,img:st.img,loaded:true,thumb:document.createElement("canvas"),frame:-1});
    updatePicks();
    if (picks.has(act.key)) $("picks").scrollLeft = $("picks").scrollWidth;
  };
  tile.append(star,pick);
}

$("clearPicks").onclick = () => { picks.clear(); updatePicks(); };
let tracks = [], progress = 0, duration = 0, lastTime = 0;
function showProgress(value) {
  progress = value;
  $("position").value = Math.round(value * 1000);
  for (const track of tracks) {
    const count = track.st.act.frames;
    const frame = Math.min(count-1,Math.floor(value*count));
    if (frame === track.frame) continue;
    track.frame = frame;
    paint(track.canvas,track.st,frame,4);
    track.label.textContent = (frame+1) + " / " + count;
  }
}
function playComparison(on) {
  $("syncPlay").textContent = on ? "暂停" : "播放";
  lastTime = on ? performance.now() : 0;
}
$("compare").onclick = () => {
  $("tracks").replaceChildren();
  tracks = [...picks.values()].map(st => {
    const box = document.createElement("div");
    const canvas = document.createElement("canvas");
    const label = document.createElement("small");
    box.append(canvas,st.act.label,label);
    $("tracks").append(box);
    return {st,canvas,label};
  });
  // Match cycle phase across clips, using the longest native cycle as the clock.
  duration = Math.max(...tracks.map(({st}) => 1000*st.act.frames/(st.act.fps || 8)));
  showProgress(0);
  comparison.showModal();
  playComparison(true);
};
$("syncPlay").onclick = () => playComparison(!lastTime);
$("position").oninput = e => {
  playComparison(false);
  showProgress(e.target.value / 1000);
};
$("closeCompare").onclick = () => comparison.close();
comparison.onclick = e => { if (e.target === comparison) comparison.close(); };
comparison.onclose = () => { lastTime = 0; tracks = []; };

let bodyRequest = 0, soundActions;
const soundAction = $("soundAction");
async function loadSoundBody() {
  const token = ++bodyRequest;
  sounds.bind(null);
  $("soundExport").disabled = true;
  const act = ACTIONS.find(a=>a.key===soundAction.value);
  try {
    const img = await loadLayer(act.dataUrl);
    if (token!==bodyRequest) return;
    const st = {act,img,loaded:true};
    sounds.bind(sounds.track(sk.id,act),i=>{
      paint($("soundCanvas"),st,i,4);
      $("soundCount").textContent = (i+1)+" / "+act.frames;
    },0,(g,i)=>g.drawImage(img,i*CELL_W,0,CELL_W,CELL_H,0,0,64,64));
    $("soundExport").disabled = false;
  } catch { if (token===bodyRequest) $("soundStatus").textContent = "动作加载失败"; }
}
soundAction.onchange = loadSoundBody;
$("soundSource").onchange = renderGrid;
$("soundPlay").onclick = () => setPlaying(!playing);
$("soundExport").onclick = async () => {
  const act = ACTIONS.find(a=>a.key===soundAction.value);
  try {
    const [name,blob] = await exportActions("actions",[act],CELL_W,CELL_H,sk.id+"-"+act.key);
    const a = document.createElement("a");
    a.download=name;
    a.href=URL.createObjectURL(blob);
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),10000);
  } catch (e) { $("soundStatus").textContent=e.message; }
};

function renderEffects(grid,needle) {
  // Preview each effect on a stationary origin without a weapon or character.
  const types = new Set([...weaponFX.sheets.keys(),...weapons.fxNames.keys()]);
  for (const type of types) {
    const label = weapons.fxNames.get(type);
    const sheet = weaponFX.sheets.get(type);
    const group = sheet ? "Leira" : "可调色";
    if (activeCat!=="全部" && activeCat!==group) continue;
    if (!(label+" "+type).toLowerCase().includes(needle)) continue;
    const frames = sheet ? sheet.last-sheet.first+1 : 16;
    const hit = sheet ? sheet.release-sheet.first+1 : 6;
    const act = {key:type,label,frames,fps:sheet ? 30 : 18,category:"effect"};
    const forwardType = ["leira-arrow-shot","leira-bow-fire-arrow"].includes(type);
    const effect = {...weaponFX.preset("sword",act),type,duration:frames,hit,scale:forwardType ? 180 : 165};
    const track = Array(frames).fill({x:forwardType ? -5 : 35,y:32,angle:90});
    const card = document.createElement("button");
    const canvas = document.createElement("canvas");
    const title = document.createElement("span");
    title.textContent = label;
    card.append(canvas,title);
    card.title = label+" · "+frames+" 帧 · "+act.fps+" fps";
    card.disabled = true;
    grid.append(card);
    const st = {act,effect,track,canvas,card,loaded:false,curFrame:hit-1,lastTick:performance.now()};
    stateList.push(st);
    card.onclick = () => openAction(st);
    weaponFX.prepare(type,loadLayer).then(()=>{
      st.loaded = true;
      card.disabled = false;
      paint(canvas,st,st.curFrame,scale);
    }).catch(()=>title.append(" · 加载失败"));
  }
  if (!stateList.length) grid.textContent = "没有匹配的特效";
}

function renderGrid() {
  for (const btn of $("catButtons").children) {
    btn.classList.toggle("active",btn.textContent === activeCat);
    btn.setAttribute("aria-pressed",btn.textContent === activeCat);
  }
  const grid = $("grid");
  grid.replaceChildren();
  stateList.length = 0;
  const audioMode = activeCat==="音效";
  const bodyMode = audioMode && (sk.id!=="64px_3h" || $("soundSource").value==="body");
  const editing = activeCat==="武器" || (audioMode && !bodyMode);
  bodyRequest++;
  if (!$("soundBody").hidden) sounds.bind(null);
  $("soundMode").hidden = !audioMode;
  $("soundEditor").hidden = !audioMode && !editing;
  $("addEffect").hidden = !editing;
  $("soundSource").hidden = sk.id!=="64px_3h";
  soundAction.hidden = $("soundBody").hidden = $("soundExport").hidden = !bodyMode;
  $("weapons").classList.toggle("audio-mode",audioMode);
  $("weapons").hidden = !editing;
  query.disabled = editing || audioMode;
  weapons.show(editing ? ACTIONS : null, activeCat==="武器" && $("editFX").getAttribute("aria-pressed")==="true",audioMode && editing);
  if (bodyMode) {
    if (soundActions!==ACTIONS) {
      soundActions=ACTIONS;
      soundAction.replaceChildren(...ACTIONS.map(a=>new Option(a.label,a.key)));
      soundAction.value=(ACTIONS.find(a=>a.key==="attack_left") || ACTIONS[0]).key;
    }
    loadSoundBody();
  }
  if (editing || audioMode) {
    $("mountBar").hidden = $("selection").hidden = true;
    return;
  }
  const needle = query.value.trim().toLowerCase();
  if (browsingFX) {
    $("mountBar").hidden = $("selection").hidden = true;
    return renderEffects(grid,needle);
  }
  for (const act of ACTIONS) {
    if (activeCat === "收藏") {
      if (!favorites.has(favoriteKey(act))) continue;
    } else if (activeCat !== "全部" && category(act) !== activeCat) continue;
    if (![act.key,act.label,act.category,category(act),act.strip,...act.aliases].join(" ").toLowerCase().includes(needle)) continue;
    const card = document.createElement("button");
    const canvas = document.createElement("canvas");
    const label = document.createElement("span");
    label.textContent = act.label.replace(/[(（].*$/,"");
    card.title = act.label + " · " + act.frames + " 帧 · " + act.fps + " fps";
    card.append(canvas,label);
    const tile = document.createElement("div");
    tile.className = "tile";
    tile.append(card);
    if (library === "local" && act.dataUrl.startsWith("/library/")) {
      const badge = document.createElement("span");
      badge.className = "library-badge";
      badge.textContent = "Library";
      badge.title = "本地动作库";
      tile.append(badge);
    }
    grid.append(tile);
    const pick = document.createElement("button");
    const img = new Image();
    const st = {act,img,card,canvas,pick,loaded:false,curFrame:0,lastTick:performance.now()};
    stateList.push(st);
    addTools(st,tile);
    card.disabled = true;
    img.onload = () => {
      st.loaded = true;
      card.disabled = false;
      pick.disabled = false;
      paint(canvas,st,0,scale);
    };
    img.onerror = () => label.append(" · 加载失败");
    img.src = act.dataUrl;
    card.onclick = () => openAction(st);
  }
  updatePicks();
  $("mountBar").hidden = !stateList.some(st => isRide(st.act));
  if (!stateList.length) grid.textContent = activeCat === "收藏" && !needle ? "当前体型暂无收藏" : "没有匹配的动作";
}

function setFrame(st, idx) {
  st.curFrame = idx;
  paint(st.canvas,st,idx,scale);
  if (selected !== st) return;
  paint($("large"),st,idx,6);
  const frames = $("frames");
  frames.querySelector(".active")?.classList.remove("active");
  const active = frames.children[idx];
  active.classList.add("active");
  const left = active.offsetLeft;
  if (left < frames.scrollLeft || left + active.offsetWidth > frames.scrollLeft + frames.clientWidth)
    frames.scrollLeft = left;
  $("counter").textContent = (idx+1) + " / " + st.act.frames;
}

function openAction(st) {
  sounds.unlock();
  selected?.card.classList.remove("active");
  selected = st;
  st.card.classList.add("active");
  drawer.querySelector("h2").textContent = st.effect ? "特效放映室" : "动作放映室";
  $("actionTitle").textContent = st.act.label;
  const frames = $("frames");
  frames.replaceChildren();
  for (let i=0; i<st.act.frames; i++) {
    const btn = document.createElement("button");
    btn.setAttribute("aria-label","第 "+(i+1)+" 帧");
    const canvas = document.createElement("canvas");
    paint(canvas,st,i,1);
    btn.append(canvas);
    btn.onclick = () => sounds.seek(i);
    frames.append(btn);
  }
  const list = stateList.filter(x => x.loaded);
  const index = list.indexOf(st);
  const at = delta => list[(index+delta+list.length)%list.length];
  $("prev").onclick = () => openAction(at(-1));
  $("next").onclick = () => openAction(at(1));
  $("prev").disabled = $("next").disabled = list.length < 2;
  $("related").replaceChildren();
  if (list.length > 1) {
    for (const item of new Set([at(-1),st,at(1)])) {
      const btn = document.createElement("button");
      btn.textContent = item.card.lastElementChild.textContent;
      btn.classList.toggle("active",item === st);
      btn.onclick = () => openAction(item);
      $("related").append(btn);
    }
  }
  if (!drawer.open) drawer.showModal();
  sounds.bind(st.effect ? {act:st.act,clips:[]} : sounds.track(sk.id,st.act),i=>setFrame(st,i));
}
$("close").onclick = () => drawer.close();
drawer.onclick = e => { if (e.target === drawer) drawer.close(); };
drawer.onclose = () => {
  sounds.bind(null);
  selected?.card.classList.remove("active");
  selected = null;
};
function setPlaying(value) {
  playing = value;
  sounds.play();
  $("soundPlay").textContent = value ? "暂停" : "播放";
  weapons.playing(value);
  for (const btn of [$("btnPlay"),$("playDetail")]) {
    btn.textContent = playing ? "Ⅱ" : "▶";
    btn.setAttribute("aria-label", playing ? "暂停" : "播放");
  }
}
$("btnPlay").onclick = $("playDetail").onclick = () => setPlaying(!playing);
setPlaying(true);
$("selSpeed").onchange = e => {
  speed = parseFloat(e.target.value);
  sounds.play();
  $("rate").textContent = e.target.value;
};
$("rate").onclick = () => {
  const sel = $("selSpeed");
  sel.selectedIndex = (sel.selectedIndex+1)%sel.length;
  sel.dispatchEvent(new Event("change"));
};
$("selScale").onchange = e => { scale = Number(e.target.value); document.body.dataset.scale = scale; renderGrid(); };
$("selBg").onchange = e => { document.body.dataset.bg = e.target.value; };
$("chkBaseline").onchange = e => { showBaseline = e.target.checked; renderGrid(); };
document.addEventListener("click", e => {
  if (!e.target.closest("details")) document.querySelector("details").open = false;
});

// --- WASD Playable Sandbox ---
const sandboxPanel = document.getElementById("sandboxPanel");
const sandboxCanvas = document.getElementById("sandboxCanvas");
const sandboxCtx = sandboxCanvas.getContext("2d");
const sandboxInfo = document.getElementById("sandboxInfo");
const keysDown = new Set();
const sb = { x: sandboxCanvas.width / 2, y: sandboxCanvas.height / 2 + 40, dir: "down", frame: 0, lastTick: 0, sprites: {}, current: null };
const headings = ["right", "downRight", "down", "downLeft", "left", "upLeft", "up", "upRight"];
const clampX = x => Math.max(40, Math.min(sandboxCanvas.width - 40, x));
const clampY = y => Math.max(116, Math.min(sandboxCanvas.height - 20, y));
let destination = null;
let jumpStart = null;
sandboxCanvas.onclick = e => {
  const rect = sandboxCanvas.getBoundingClientRect();
  destination = {
    x: clampX((e.clientX - rect.left - sandboxCanvas.clientLeft) * sandboxCanvas.width / sandboxCanvas.clientWidth),
    y: clampY((e.clientY - rect.top - sandboxCanvas.clientTop) * sandboxCanvas.height / sandboxCanvas.clientHeight)
  };
  sound("step");
};

const sandboxActions = {
  down: { idle: ["stand_front", "idle_down"], walk: ["walk_down", "walk_front"], run: ["run_down", "run_front"], jump: ["jump", "jump_down"] },
  side: { idle: ["idle_left", "idle_side", "idle_breath"], walk: ["walk_left", "walk_side"], run: ["run_left", "run_side"], jump: ["jump_left"] },
  up: { idle: ["stand_back", "idle_up"], walk: ["walk_up", "walk_back"], run: ["run_up", "run_back"], jump: ["jump_up"] },
  downDiagonal: { idle: ["diag_se_idle", "idle_se"], walk: ["diag_se_walk", "walk_se"], run: ["diag_se_run", "run_se"], jump: ["diag_se_jump"] },
  upDiagonal: { idle: ["diag_ne_idle", "idle_ne"], walk: ["diag_ne_walk", "walk_ne"], run: ["diag_ne_run", "run_ne"], jump: ["diag_ne_jump"] },
};
const sandboxDirections = {
  down: { label: "下", view: "down" },
  downRight: { label: "右下", view: "downDiagonal", fallback: "down" },
  right: { label: "右", view: "side" },
  upRight: { label: "右上", view: "upDiagonal", fallback: "up" },
  up: { label: "上", view: "up" },
  upLeft: { label: "左上", view: "upDiagonal", fallback: "up", flip: true },
  left: { label: "左", view: "side" },
  downLeft: { label: "左下", view: "downDiagonal", fallback: "down", flip: true },
};

function pickAction(candidates) {
  for (const key of candidates) {
    const found = ACTIONS.find(a => a.key === key) || ACTIONS.find(a => a.aliases.includes(key));
    if (found) return found;
  }
}

function loadSandboxAssets() {
  jumpStart = null;
  sb.sprites = {};
  sb.current = null;
  for (const [view, motion] of Object.entries(sandboxActions)) {
    sb.sprites[view] = {};
    for (const [gait, candidates] of Object.entries(motion)) {
      const act = pickAction(candidates);
      if (!act) continue;
      const img = new Image();
      const rec = { act, img, loaded: false, failed: false };
      img.onload = () => { rec.loaded = true; };
      img.onerror = () => { rec.failed = true; };
      img.src = act.dataUrl;
      sb.sprites[view][gait] = rec;
    }
  }
}

function sandboxSprite(direction, gait) {
  const { view, flip, fallback } = sandboxDirections[direction];
  const alternate = { idle: null, walk: "run", run: "walk" }[gait];
  const inView = sb.sprites[view];
  const inFallback = sb.sprites[fallback];
  const choices = [inView[gait], inView[alternate], inFallback?.[gait], inFallback?.[alternate]];
  const index = choices.findIndex(rec => rec && !rec.failed);
  const flipX = view === "side"
    ? direction !== (currentSkeleton().sideFacing || "left")
    : index < 2 && Boolean(flip);
  return { rec: choices[index], flipX, fallback: index > 0 };
}

window.addEventListener("keydown", (e) => {
  if (!sandboxPanel.open) return;
  if (e.code === "Space" || e.key === " ") {
    e.preventDefault();
    if (!e.repeat && jumpStart === null) jumpStart = performance.now();
    return;
  }
  const k = e.key.toLowerCase();
  if (["w", "a", "s", "d", "arrowup", "arrowdown", "arrowleft", "arrowright", "shift"].includes(k)) {
    if (k !== "shift") destination = null;
    keysDown.add(k);
    if (k.startsWith("arrow")) e.preventDefault();
  }
});
window.addEventListener("keyup", (e) => { keysDown.delete(e.key.toLowerCase()); });
window.addEventListener("blur", () => keysDown.clear());

function tickSandbox(now) {
  if (!sandboxPanel.open) return;
  let vx = 0, vy = 0;
  if (keysDown.has("a") || keysDown.has("arrowleft")) vx -= 1;
  if (keysDown.has("d") || keysDown.has("arrowright")) vx += 1;
  if (keysDown.has("w") || keysDown.has("arrowup")) vy -= 1;
  if (keysDown.has("s") || keysDown.has("arrowdown")) vy += 1;
  if (vx || vy) destination = null;
  if (destination) {
    vx = destination.x - sb.x;
    vy = destination.y - sb.y;
  }
  const distance = Math.hypot(vx, vy);
  const running = keysDown.has("shift");
  const step = running ? 2.6 : 1.5;
  if (distance > 0) {
    const sector = Math.round(Math.atan2(vy, vx) / (Math.PI / 4));
    sb.dir = headings[(sector + 8) % 8];
  }
  const arrived = destination && distance <= step;
  const moving = distance > 0 && !arrived;
  if (arrived) {
    sb.x = destination.x;
    sb.y = destination.y;
    destination = null;
  } else if (moving) {
    sb.x = clampX(sb.x + vx / distance * step);
    sb.y = clampY(sb.y + vy / distance * step);
  }

  const gait = moving ? (running ? "run" : "walk") : "idle";
  const jump = sb.sprites[sandboxDirections[sb.dir].view].jump;
  const duration = jump?.loaded ? 1000 * jump.act.frames / jump.act.fps : 700;
  const progress = jumpStart === null ? 1 : Math.max(0, now - jumpStart) / duration;
  if (progress >= 1) jumpStart = null;
  const jumping = jumpStart !== null;
  const useJump = jumping && jump?.loaded;
  const { rec, flipX, fallback } = sandboxSprite(sb.dir, useJump ? "jump" : gait);
  // Jump strips include their own lift. Other skeletons follow a parabolic arc.
  const lift = jumping && !useJump ? 128 * progress * (1 - progress) : 0;
  const directionLabel = sandboxDirections[sb.dir].label;
  const ctx = sandboxCtx;
  ctx.clearRect(0, 0, sandboxCanvas.width, sandboxCanvas.height);
  // Subtle tile grid
  ctx.strokeStyle = "rgba(90,169,255,0.10)";
  ctx.lineWidth = 1;
  for (let gx = 0; gx < sandboxCanvas.width; gx += 32) { ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, sandboxCanvas.height); ctx.stroke(); }
  for (let gy = 0; gy < sandboxCanvas.height; gy += 32) { ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(sandboxCanvas.width, gy); ctx.stroke(); }

  if (destination) {
    const {x, y} = destination;
    ctx.strokeStyle = "#ffac65";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.ellipse(x, y, 14, 8, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = "#fff9e9";
    ctx.fillRect(x - 2, y - 2, 4, 4);
  }

  if (rec?.loaded) {
    const fps = Math.max(1, (rec.act.fps || 8) * speed);
    if (sb.current !== rec) {
      sb.current = rec;
      sb.frame = 0;
      sb.lastTick = now;
    } else if (now - sb.lastTick >= 1000 / fps) {
      sb.lastTick = now;
      sb.frame = (sb.frame + 1) % Math.max(1, rec.act.frames);
    }
    const f = useJump ? Math.floor(progress * rec.act.frames) : sb.frame % Math.max(1, rec.act.frames);
    const sc = effectiveScale(2);
    const dw = Math.round(CELL_W * sc);
    const dh = Math.round(CELL_H * sc);
    const footOff = Math.round(FOOT_Y * sc);
    ctx.imageSmoothingEnabled = (RENDER_STYLE === "hd");
    // Ground contact shadow + optional foot crosshair
    ctx.fillStyle = "rgba(0,0,0,0.32)";
    ctx.beginPath(); ctx.ellipse(sb.x, sb.y, 16, 5, 0, 0, Math.PI * 2); ctx.fill();
    ctx.save();
    ctx.translate(Math.round(sb.x), Math.round(sb.y - footOff - lift));
    if (flipX) ctx.scale(-1, 1);
    ctx.drawImage(rec.img, f * CELL_W, 0, CELL_W, CELL_H, -Math.round(dw / 2), 0, dw, dh);
    ctx.restore();
    if (showBaseline) {
      ctx.strokeStyle = "rgba(230,69,69,0.75)";
      ctx.beginPath(); ctx.moveTo(sb.x - 14, sb.y); ctx.lineTo(sb.x + 14, sb.y); ctx.stroke();
    }
    const label = jumping && !useJump ? "跳跃" : rec.act.label;
    sandboxInfo.textContent = `${directionLabel} · ${label}${flipX ? "（镜像）" : ""}${fallback ? "（缺帧条，临时替代）" : ""} · F${f + 1}/${rec.act.frames}`;
  } else {
    sandboxInfo.textContent = rec ? "加载动作中…" : `${directionLabel} · 缺少动作`;
  }
}

$("btnSandbox").onclick = () => sandboxPanel.showModal();
$("closeSandbox").onclick = () => sandboxPanel.close();
sandboxPanel.onclick = e => { if (e.target === sandboxPanel) sandboxPanel.close(); };
sandboxPanel.onclose = () => {
  jumpStart = null;
  keysDown.clear();
  destination = null;
};

function loop(now) {
  sounds.tick();
  if (comparison.open && lastTime) {
    showProgress((progress + Math.max(0,now-lastTime)*speed/duration) % 1);
    lastTime = now;
  }
  if (playing && !comparison.open) {
    for (const st of stateList) {
      if (st===selected || !st.loaded || st.act.frames <= 1) continue;
      const interval = 1000 / Math.max(0.5, st.act.fps * speed);
      if (now - st.lastTick >= interval) {
        st.lastTick = now;
        setFrame(st, (st.curFrame + 1) % st.act.frames);
      }
    }
  }
  for (const st of picks.values()) {
    const frame = Math.floor(now * (st.act.fps || 8) / 1000) % st.act.frames;
    if (st.frame !== frame) {
      paint(st.thumb,st,frame,1);
      st.frame = frame;
    }
  }
  tickSandbox(now);
  requestAnimationFrame(loop);
}

loading.hidden = true;
if (library === "github") sound("ready");
buildSkeletonButtons();
selectSkeleton(SKELETONS.find(item => item.id === "64px_3h") || SKELETONS[0]);
requestAnimationFrame(loop);
}
start().catch(e => {
  sound("error");
  loading.textContent = location.protocol === "file:" ? "请运行 python3 scripts/serve.py" : e.message;
});

/* gifenc 1.0.3 — bundled for the standalone preview.
The MIT License (MIT)
Copyright (c) 2017 Matt DesLauriers

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.

*/
const gifenc = (() => {
var X={signature:"GIF",version:"89a",trailer:59,extensionIntroducer:33,applicationExtensionLabel:255,graphicControlExtensionLabel:249,imageSeparator:44,signatureSize:3,versionSize:3,globalColorTableFlagMask:128,colorResolutionMask:112,sortFlagMask:8,globalColorTableSizeMask:7,applicationIdentifierSize:8,applicationAuthCodeSize:3,disposalMethodMask:28,userInputFlagMask:2,transparentColorFlagMask:1,localColorTableFlagMask:128,interlaceFlagMask:64,idSortFlagMask:32,localColorTableSizeMask:7};function F(t=256){let e=0,s=new Uint8Array(t);return{get buffer(){return s.buffer},reset(){e=0},bytesView(){return s.subarray(0,e)},bytes(){return s.slice(0,e)},writeByte(r){n(e+1),s[e]=r,e++},writeBytes(r,o=0,i=r.length){n(e+i);for(let c=0;c<i;c++)s[e++]=r[c+o]},writeBytesView(r,o=0,i=r.byteLength){n(e+i),s.set(r.subarray(o,o+i),e),e+=i}};function n(r){var o=s.length;if(o>=r)return;var i=1024*1024;r=Math.max(r,o*(o<i?2:1.125)>>>0),o!=0&&(r=Math.max(r,256));let c=s;s=new Uint8Array(r),e>0&&s.set(c.subarray(0,e),0)}}var O=12,J=5003,lt=[0,1,3,7,15,31,63,127,255,511,1023,2047,4095,8191,16383,32767,65535];function at(t,e,s,n,r=F(512),o=new Uint8Array(256),i=new Int32Array(J),c=new Int32Array(J)){let x=i.length,a=Math.max(2,n);o.fill(0),c.fill(0),i.fill(-1);let l=0,f=0,g=a+1,h=g,b=!1,w=h,_=(1<<w)-1,u=1<<g-1,k=u+1,B=u+2,p=0,A=s[0],z=0;for(let y=x;y<65536;y*=2)++z;z=8-z,r.writeByte(a),I(u);let d=s.length;for(let y=1;y<d;y++){t:{let m=s[y],v=(m<<O)+A,M=m<<z^A;if(i[M]===v){A=c[M];break t}let V=M===0?1:x-M;for(;i[M]>=0;)if(M-=V,M<0&&(M+=x),i[M]===v){A=c[M];break t}I(A),A=m,B<1<<O?(c[M]=B++,i[M]=v):(i.fill(-1),B=u+2,b=!0,I(u))}}return I(A),I(k),r.writeByte(0),r.bytesView();function I(y){for(l&=lt[f],f>0?l|=y<<f:l=y,f+=w;f>=8;)o[p++]=l&255,p>=254&&(r.writeByte(p),r.writeBytesView(o,0,p),p=0),l>>=8,f-=8;if((B>_||b)&&(b?(w=h,_=(1<<w)-1,b=!1):(++w,_=w===O?1<<w:(1<<w)-1)),y==k){for(;f>0;)o[p++]=l&255,p>=254&&(r.writeByte(p),r.writeBytesView(o,0,p),p=0),l>>=8,f-=8;p>0&&(r.writeByte(p),r.writeBytesView(o,0,p),p=0)}}}var $=at;function D(t,e,s){return t<<8&63488|e<<2&992|s>>3}function G(t,e,s,n){return t>>4|e&240|(s&240)<<4|(n&240)<<8}function j(t,e,s){return t>>4<<8|e&240|s>>4}function R(t,e,s){return t<e?e:t>s?s:t}function T(t){return t*t}function tt(t,e,s){var n=0,r=1e100;let o=t[e],i=o.cnt,c=o.ac,x=o.rc,a=o.gc,l=o.bc;for(var f=o.fw;f!=0;f=t[f].fw){let h=t[f],b=h.cnt,w=i*b/(i+b);if(!(w>=r)){var g=0;s&&(g+=w*T(h.ac-c),g>=r)||(g+=w*T(h.rc-x),!(g>=r)&&(g+=w*T(h.gc-a),!(g>=r)&&(g+=w*T(h.bc-l),!(g>=r)&&(r=g,n=f))))}}o.err=r,o.nn=n}function Q(){return{ac:0,rc:0,gc:0,bc:0,cnt:0,nn:0,fw:0,bk:0,tm:0,mtm:0,err:0}}function ut(t,e){let s=e==="rgb444"?4096:65536,n=new Array(s),r=t.length;if(e==="rgba4444")for(let o=0;o<r;++o){let i=t[o],c=i>>24&255,x=i>>16&255,a=i>>8&255,l=i&255,f=G(l,a,x,c),g=f in n?n[f]:n[f]=Q();g.rc+=l,g.gc+=a,g.bc+=x,g.ac+=c,g.cnt++}else if(e==="rgb444")for(let o=0;o<r;++o){let i=t[o],c=i>>16&255,x=i>>8&255,a=i&255,l=j(a,x,c),f=l in n?n[l]:n[l]=Q();f.rc+=a,f.gc+=x,f.bc+=c,f.cnt++}else for(let o=0;o<r;++o){let i=t[o],c=i>>16&255,x=i>>8&255,a=i&255,l=D(a,x,c),f=l in n?n[l]:n[l]=Q();f.rc+=a,f.gc+=x,f.bc+=c,f.cnt++}return n}function H(t,e,s={}){let{format:n="rgb565",clearAlpha:r=!0,clearAlphaColor:o=0,clearAlphaThreshold:i=0,oneBitAlpha:c=!1}=s;if(!t||!t.buffer)throw new Error("quantize() expected RGBA Uint8Array data");if(!(t instanceof Uint8Array)&&!(t instanceof Uint8ClampedArray))throw new Error("quantize() expected RGBA Uint8Array data");let x=new Uint32Array(t.buffer),a=s.useSqrt!==!1,l=n==="rgba4444",f=ut(x,n),g=f.length,h=g-1,b=new Uint32Array(g+1);for(var w=0,u=0;u<g;++u){let C=f[u];if(C!=null){var _=1/C.cnt;l&&(C.ac*=_),C.rc*=_,C.gc*=_,C.bc*=_,f[w++]=C}}T(e)/w<.022&&(a=!1);for(var u=0;u<w-1;++u)f[u].fw=u+1,f[u+1].bk=u,a&&(f[u].cnt=Math.sqrt(f[u].cnt));a&&(f[u].cnt=Math.sqrt(f[u].cnt));var k,B,p;for(u=0;u<w;++u){tt(f,u,!1);var A=f[u].err;for(B=++b[0];B>1&&(p=B>>1,!(f[k=b[p]].err<=A));B=p)b[B]=k;b[B]=u}var z=w-e;for(u=0;u<z;){for(var d;;){var I=b[1];if(d=f[I],d.tm>=d.mtm&&f[d.nn].mtm<=d.tm)break;d.mtm==h?I=b[1]=b[b[0]--]:(tt(f,I,!1),d.tm=u);var A=f[I].err;for(B=1;(p=B+B)<=b[0]&&(p<b[0]&&f[b[p]].err>f[b[p+1]].err&&p++,!(A<=f[k=b[p]].err));B=p)b[B]=k;b[B]=I}var y=f[d.nn],m=d.cnt,v=y.cnt,_=1/(m+v);l&&(d.ac=_*(m*d.ac+v*y.ac)),d.rc=_*(m*d.rc+v*y.rc),d.gc=_*(m*d.gc+v*y.gc),d.bc=_*(m*d.bc+v*y.bc),d.cnt+=y.cnt,d.mtm=++u,f[y.bk].fw=y.fw,f[y.fw].bk=y.bk,y.mtm=h}let M=[];var V=0;for(u=0;;++V){let L=R(Math.round(f[u].rc),0,255),C=R(Math.round(f[u].gc),0,255),Y=R(Math.round(f[u].bc),0,255),E=255;if(l){if(E=R(Math.round(f[u].ac),0,255),c){let st=typeof c=="number"?c:127;E=E<=st?0:255}r&&E<=i&&(L=C=Y=o,E=0)}let K=l?[L,C,Y,E]:[L,C,Y];if(xt(M,K)||M.push(K),(u=f[u].fw)==0)break}return M}function xt(t,e){for(let s=0;s<t.length;s++){let n=t[s],r=n[0]===e[0]&&n[1]===e[1]&&n[2]===e[2],o=n.length>=4&&e.length>=4?n[3]===e[3]:!0;if(r&&o)return!0}return!1}function U(t,e){var s=0,n;for(n=0;n<t.length;n++){let r=t[n]-e[n];s+=r*r}return s}function P(t,e){return e>1?Math.round(t/e)*e:t}function et(t,{roundRGB:e=5,roundAlpha:s=10,oneBitAlpha:n=null}={}){let r=new Uint32Array(t.buffer);for(let o=0;o<r.length;o++){let i=r[o],c=i>>24&255,x=i>>16&255,a=i>>8&255,l=i&255;if(c=P(c,s),n){let f=typeof n=="number"?n:127;c=c<=f?0:255}l=P(l,e),a=P(a,e),x=P(x,e),r[o]=c<<24|x<<16|a<<8|l<<0}}function nt(t,e,s="rgb565"){if(!t||!t.buffer)throw new Error("quantize() expected RGBA Uint8Array data");if(!(t instanceof Uint8Array)&&!(t instanceof Uint8ClampedArray))throw new Error("quantize() expected RGBA Uint8Array data");if(e.length>256)throw new Error("applyPalette() only works with 256 colors or less");let n=new Uint32Array(t.buffer),r=n.length,o=s==="rgb444"?4096:65536,i=new Uint8Array(r),c=new Array(o),x=s==="rgba4444";if(s==="rgba4444")for(let a=0;a<r;a++){let l=n[a],f=l>>24&255,g=l>>16&255,h=l>>8&255,b=l&255,w=G(b,h,g,f),_=w in c?c[w]:c[w]=gt(b,h,g,f,e);i[a]=_}else{let a=s==="rgb444"?j:D;for(let l=0;l<r;l++){let f=n[l],g=f>>16&255,h=f>>8&255,b=f&255,w=a(b,h,g),_=w in c?c[w]:c[w]=bt(b,h,g,e);i[l]=_}}return i}function gt(t,e,s,n,r){let o=0,i=1e100;for(let c=0;c<r.length;c++){let x=r[c],a=x[3],l=q(a-n);if(l>i)continue;let f=x[0];if(l+=q(f-t),l>i)continue;let g=x[1];if(l+=q(g-e),l>i)continue;let h=x[2];l+=q(h-s),!(l>i)&&(i=l,o=c)}return o}function bt(t,e,s,n){let r=0,o=1e100;for(let i=0;i<n.length;i++){let c=n[i],x=c[0],a=q(x-t);if(a>o)continue;let l=c[1];if(a+=q(l-e),a>o)continue;let f=c[2];a+=q(f-s),!(a>o)&&(o=a,r=i)}return r}function rt(t,e,s=5){if(!t.length||!e.length)return;let n=t.map(i=>i.slice(0,3)),r=s*s,o=t[0].length;for(let i=0;i<e.length;i++){let c=e[i];c.length<o?c=[c[0],c[1],c[2],255]:c.length>o?c=c.slice(0,3):c=c.slice();let x=N(n,c.slice(0,3),U),a=x[0],l=x[1];l>0&&l<=r&&(t[a]=c)}}function q(t){return t*t}function W(t,e,s=U){let n=Infinity,r=-1;for(let o=0;o<t.length;o++){let i=t[o],c=s(e,i);c<n&&(n=c,r=o)}return r}function N(t,e,s=U){let n=Infinity,r=-1;for(let o=0;o<t.length;o++){let i=t[o],c=s(e,i);c<n&&(n=c,r=o)}return[r,n]}function ot(t,e,s=U){return t[W(t,e,s)]}function ct(t={}){let{initialCapacity:e=4096,auto:s=!0}=t,n=F(e),r=5003,o=new Uint8Array(256),i=new Int32Array(r),c=new Int32Array(r),x=!1;return{reset(){n.reset(),x=!1},finish(){n.writeByte(X.trailer)},bytes(){return n.bytes()},bytesView(){return n.bytesView()},get buffer(){return n.buffer},get stream(){return n},writeHeader:a,writeFrame(l,f,g,h={}){let{transparent:b=!1,transparentIndex:w=0,delay:_=0,palette:u=null,repeat:k=0,colorDepth:B=8,dispose:p=-1}=h,A=!1;if(s?x||(A=!0,a(),x=!0):A=Boolean(h.first),f=Math.max(0,Math.floor(f)),g=Math.max(0,Math.floor(g)),A){if(!u)throw new Error("First frame must include a { palette } option");pt(n,f,g,u,B),it(n,u),k>=0&&dt(n,k)}let z=Math.round(_/10);wt(n,p,z,b,w);let d=Boolean(u)&&!A;ht(n,f,g,d?u:null),d&&it(n,u),yt(n,l,f,g,B,o,i,c)}};function a(){ft(n,"GIF89a")}}function wt(t,e,s,n,r){t.writeByte(33),t.writeByte(249),t.writeByte(4),r<0&&(r=0,n=!1);var o,i;n?(o=1,i=2):(o=0,i=0),e>=0&&(i=e&7),i<<=2;let c=0;t.writeByte(0|i|c|o),S(t,s),t.writeByte(r||0),t.writeByte(0)}function pt(t,e,s,n,r=8){let o=1,i=0,c=Z(n.length)-1,x=o<<7|r-1<<4|i<<3|c,a=0,l=0;S(t,e),S(t,s),t.writeBytes([x,a,l])}function dt(t,e){t.writeByte(33),t.writeByte(255),t.writeByte(11),ft(t,"NETSCAPE2.0"),t.writeByte(3),t.writeByte(1),S(t,e),t.writeByte(0)}function it(t,e){let s=1<<Z(e.length);for(let n=0;n<s;n++){let r=[0,0,0];n<e.length&&(r=e[n]),t.writeByte(r[0]),t.writeByte(r[1]),t.writeByte(r[2])}}function ht(t,e,s,n){if(t.writeByte(44),S(t,0),S(t,0),S(t,e),S(t,s),n){let r=0,o=0,i=Z(n.length)-1;t.writeByte(128|r|o|0|i)}else t.writeByte(0)}function yt(t,e,s,n,r=8,o,i,c){$(s,n,e,r,t,o,i,c)}function S(t,e){t.writeByte(e&255),t.writeByte(e>>8&255)}function ft(t,e){for(var s=0;s<e.length;s++)t.writeByte(e.charCodeAt(s))}function Z(t){return Math.max(Math.ceil(Math.log2(t)),1)}var Bt=ct;
return {GIFEncoder:ct, applyPalette:nt, quantize:H};
})();
