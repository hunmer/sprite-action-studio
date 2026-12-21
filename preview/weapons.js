// Grip coordinates are in the original 64px body cell. Padding keeps long weapons in frame.
function weaponEditor({ $, loadLayer, canvasPNG, zipArchive, setPlaying, sounds }) {
  const pad = 32, size = 128;
  const backKey = "idle_left_back";
  // Back carry uses the same grip pivot as combat, with the blade or head above the shoulder.
  const backPoses = {
    sword:[34,48,29], axe:[35,47,30], hammer:[35,47,31],
    spear:[34,48,25], trident:[34,48,26], staff:[34,48,24],
    bow:[41,41,7], saber:[35,47,28], dagger:[36,44,36],
  };
  const items = [
    ["sword","星辉剑",6,26,"sword_slash"],
    ["axe","赤刃斧",7,23,"axe_sweep"],
    ["hammer","雷霆锤",9,22,"hammer_slam"],
    ["spear","红缨枪",4,27,"lance_thrust"],
    ["trident","碧海戟",8,26,"lance_thrust"],
    ["staff","紫晶杖",7,26,"staff_cast"],
    ["bow","金羽弓",3,16,"bow_shoot"],
    ["saber","冰弯刀",5,24,"greatsword_cleave"],
    ["dagger","绯匕首",4,16,"sword_slash"],
  ];
  // [hand x, hand y, clockwise degrees] on the three-head mannequin.
  const poses = {
    sword_slash: [[26,50,-28],[28,48,8],[24,38,-33],[20,34,-60],[20,32,-75],[20,32,-82],[22,38,-26],[38,46,32],[50,40,91],[48,38,78],[46,36,60],[44,40,52],[40,46,42],[36,48,36],[26,50,-28],[26,50,-28]],
    axe_sweep: [[26,50,-35],[32,48,15],[26,48,-38],[22,45,-69],[20,40,-88],[22,38,-98],[24,40,-65],[40,42,52],[48,40,72],[50,38,76],[48,36,65],[46,40,70],[41,46,68],[36,49,52],[28,50,-18],[26,50,-35]],
    hammer_slam: [[26,50,-32],[28,49,-52],[25,49,-68],[24,32,-40],[31,23,-21],[35,18,0],[44,26,43],[44,46,92],[40,53,106],[39,55,106],[39,54,105],[37,46,86],[38,45,59],[39,46,40],[26,50,-32],[26,50,-32]],
    lance_thrust: [[28,48,78],[30,44,84],[30,46,67],[27,48,73],[26,49,74],[22,49,84],[21,47,102],[19,47,109],[37,41,91],[40,49,64],[50,44,90],[26,49,73],[27,48,84],[28,48,85],[27,49,85],[26,50,78]],
    staff_cast: [[38,48,12],[38,45,21],[38,40,18],[38,33,16],[37,31,8],[37,30,8],[37,31,8],[35,32,8],[40,39,18],[40,45,45],[40,46,45],[40,43,45],[39,43,36],[34,49,60],[38,48,12],[38,48,12]],
    bow_shoot: [[38,48,25],[43,42,13],[46,38,3],[46,37,0],[46,37,0],[46,37,0],[46,37,0],[46,36,0],[46,36,0],[46,36,0],[45,38,6],[42,47,17],[40,48,22],[38,48,25],[38,49,25],[38,48,25]],
    greatsword_cleave: [[26,50,-36],[28,50,-67],[23,48,-100],[22,28,-76],[26,23,-50],[30,22,-20],[40,28,24],[45,42,67],[44,48,106],[42,50,117],[40,51,120],[37,50,96],[33,50,58],[30,49,12],[26,50,-36],[26,50,-36]],
    attack_left: [[28,48,-24],[35,49,-10],[22,47,-66],[10,45,-92],[10,45,-92],[10,45,-92]],
  };
  const board = $("weaponBoard"), timeline = $("weaponFrames"), status = $("weaponStatus");
  const controls = [$("weaponX"), $("weaponY"), $("weaponAngle")];
  const url = id => "/resources/64px_3h/weapons/" + id + ".png";
  const storage = "sprite-studio.weapons.64px_3h.v1";
  let db = {}, writable = true;
  try { db = JSON.parse(localStorage.getItem(storage) || "{}"); }
  catch { writable = false; }
  let actions, item, action, body, sprite, track, defaults, index, drag, running, request = 0;
  let mode = "move";
  let fxMode = false, fx;
  const fxInputs = $("fxTools").querySelectorAll("[data-fx]");
  const effects = db.effects ??= {};
  const effectTracks = db.effectTracks ??= {};
  let clips = [];
  const fxBindings = db.fxBindings ??= {};
  const bindFX = $("bindFX");
  const fxNames = new Map(Array.from(bindFX.options).slice(1).map(o => [o.value,o.text]));
  for (const [type,sheet] of weaponFX.sheets) fxNames.set(type,sheet.name);
  const leiraBound = db.leiraBound ??= {};
  const fxKey = () => item[0]+"/"+action.key;
  // Center the contact frame independently of the action's grip and offsets.
  // For arrows, show the impact frame so the shaft and burst are visible.
  async function paintFXPreview(preview,type) {
    await weaponFX.prepare(type,loadLayer);
    if (!preview.isConnected) return;
    const [frame,x,y,scale] = {
      "leira-arrow-shot":[6,-158,0,440],
      "leira-bow-fire-arrow":[2,-109,0,330],
      "leira-spear-sweep":[0,42,0,185],
      "leira-thrust":[0,15,0,175],
      slash:[0,18,22,210],
    }[type] || [0,0,0,210];
    const pose = {x,y,angle:90};
    const blade = weaponFX.wideCut(item[0],type);
    if (blade && type==="slash") pose.x = 51;
    const sample = {...fx,type,frame:1,duration:10,x:0,y:0,scale:blade ? 150 : scale};
    const g = preview.getContext("2d");
    g.imageSmoothingEnabled = false;
    weaponFX.draw(g,sample,[pose],frame,[blade ? item[0] : "preview",0,0,1],size/2);
  }
  function syncBindings() {
    const bound = (fxBindings[fxKey()] || []).filter(type=>fxNames.has(type));
    fxBindings[fxKey()] = bound;
    // Import the current preset or a selection saved before bindings existed.
    if (fxNames.has(fx.type) && !bound.includes(fx.type)) bound.push(fx.type);
    // Seed existing and new attack bindings once. Keep explicit removals on reload.
    if (!leiraBound[fxKey()] && (action.key===item[4] || action.key==="attack_left")) {
      for (const [type,sheet] of weaponFX.sheets) {
        if (sheet.weapons.includes(item[0]) && !bound.includes(type)) bound.push(type);
      }
      leiraBound[fxKey()] = true;
    }
    const list = $("fxBindings");
    list.replaceChildren();
    if (!bound.length) list.textContent = "当前动作暂无特效，请选择攻击动作或点击「编辑特效」添加。";
    for (const type of bound) {
      const btn = document.createElement("button");
      const preview = canvas(size,size);
      btn.title = fxNames.get(type);
      btn.append(preview,btn.title.replace("Leira · ",""));
      paintFXPreview(preview,type).catch(()=>preview.replaceWith("加载失败"));
      btn.classList.toggle("orange",type===fx.type);
      btn.setAttribute("aria-pressed",type===fx.type);
      btn.onclick = () => {
        if (track && bound.includes(type)) selectFX(type);
      };
      list.append(btn);
    }
    bindFX.replaceChildren(new Option("＋ 绑定特效",""));
    for (const [type,name] of fxNames) {
      if (!bound.includes(type)) bindFX.add(new Option(name,type));
    }
    bindFX.disabled = bindFX.options.length===1;
    $("disableFX").disabled = $("unbindFX").disabled = fx.type==="none";
  }
  async function selectFX(type,{remaining,reset}={}) {
    const token = ++request;
    try {
      await weaponFX.prepare(type,loadLayer);
    } catch {
      if (token===request) status.textContent = "特效图集加载失败，请重新选择";
      return;
    }
    if (token!==request) return;
    if (remaining) fxBindings[fxKey()] = remaining;
    if (reset) fx = reset;
    fx.type = type;
    if (!running || reset) index = fx.hit-1;
    syncBindings();
    updateFX();
  }
  bindFX.onchange = () => {
    if (track && fxNames.has(bindFX.value)) selectFX(bindFX.value);
  };
  $("disableFX").onclick = () => {
    if (track) selectFX("none");
  };
  $("unbindFX").onclick = () => {
    if (!track) return;
    const remaining = fxBindings[fxKey()].filter(type => type!==fx.type);
    selectFX(remaining[0] || "none",{remaining});
  };
  function syncFX() {
    for (const input of fxInputs) {
      const key = input.dataset.fx;
      input.disabled = weaponFX.sheets.has(fx.type) && (key==="color" || key==="sparks");
      if (key==="hit" || key==="duration") input.max = track.length;
      input.value = fx[key];
      if (input.type==="range") input.nextElementSibling.textContent = fx[key]+(key==="scale" ? "%" : "");
    }
    $("fxPNG").disabled = fx.type==="none" && !clips.length;
  }
  function updateFX() {
    effects[fxKey()] = fx;
    sounds.syncAttack(fx.hit,fx.type);
    sounds.position(index);
    syncFX();
    track.forEach((_,i) => thumbnail(i));
    draw();
    if (!drag) persist();
  }
  for (const input of fxInputs) {
    input[input.type==="number" ? "onchange" : "oninput"] = () => {
      if (!track) return;
      const key = input.dataset.fx;
      fx[key] = input.type==="number" || input.type==="range"
        ? Math.max(+input.min,Math.min(+input.max,Math.round(+input.value))) : input.value;
      if (!running) index = fx.hit-1;
      updateFX();
    };
  }
  $("fxReset").onclick = () => {
    if (!track) return;
    const reset = weaponFX.preset(item[0],action);
    selectFX(reset.type,{reset});
  };
  $("fxSolo").onchange = draw;
  const available = key => actions.find(a => a.key === key);
  const records = () => db[item[0]];
  function persist() {
    try {
      if (!writable) throw Error();
      localStorage.setItem(storage, JSON.stringify(db));
      status.textContent = "已保存到当前浏览器";
    } catch { status.textContent = "本地保存失败，请导出备份"; }
  }
  function canvas(width, height) {
    const c = document.createElement("canvas");
    c.width = width;
    c.height = height;
    return c;
  }
  function preset(data, i) {
    const mask = [];
    const onBack = action.key === backKey;
    for (let p=0; p<4096; p++) {
      const k = (4096*i+p)*4;
      const hand = data[k]>210 && data[k]>data[k+1]+50 && data[k+2]>140 && data[k+3]>100;
      if (onBack ? data[k+3]>0 : hand) mask.push(p);
    }
    if (onBack) {
      const [x,y,angle] = backPoses[item[0]];
      const offsetY = (mask[0] >> 6) - 25; // Neutral head row in idle_breath.
      return {x,y:y+offsetY,angle,mask};
    }
    // Keep separated hands from averaging into a grip in the middle of the torso.
    const left = mask.reduce((x,p) => Math.min(x,p%64),64);
    const pixels = mask.filter(p => p%64 < left+6);
    const mean = fn => Math.round(pixels.reduce((sum,p) => sum+fn(p),0)/pixels.length);
    const [x,y,angle] = poses[action.key]?.[i] || (pixels.length
      ? [mean(p => p%64),mean(p => p>>6),left < 32 ? -30 : 30] : [26,49,-30]);
    return {x,y,angle,mask};
  }

  function choose(next, key) {
    item = next;
    const initial = available(item[4]) || available("attack_left") || actions[0];
    // Keep the preferred binding pending if the extended library isn't installed yet.
    const tracks = db[item[0]] ??= { [item[4]]: null, [initial.key]: null, stand_front: null };
    // Upgrade existing weapons once. An explicit unbind must survive a reload.
    if (!Object.hasOwn(tracks,backKey)) tracks[backKey] = null;
    const bound = key => Object.hasOwn(tracks,key) && tracks[key] !== false;
    if (!actions.some(a => bound(a.key))) {
      tracks[initial.key] = null;
    }
    action = (bound(key) && available(key)) || available(Object.keys(tracks).find(k => bound(k) && available(k)));
    const bindings = $("bindings"), add = $("bindAction");
    bindings.replaceChildren();
    add.replaceChildren(new Option("＋ 绑定动作",""));
    for (const a of actions) {
      if (!bound(a.key)) {
        add.add(new Option(a.label,a.key));
        continue;
      }
      const btn = document.createElement("button");
      btn.textContent = a.label;
      btn.classList.toggle("orange",a === action);
      btn.onclick = () => choose(item,a.key);
      bindings.append(btn);
    }
    $("unbind").disabled = bindings.childElementCount <= 1;
    for (const [i,b] of Array.from($("armory").children).entries()) b.setAttribute("aria-pressed",items[i] === item);
    load();
  }
  function bindSounds() {
    const t = sounds.track("64px_3h",action,item[0],fx.hit,fx.type);
    t.effects = {clips,names:fxNames,choices:effectChoices,changed:refreshEffects};
    sounds.bind(t,i=>{
      index=i;
      draw();
    },index,audioMode ? (g,i)=>g.drawImage(timeline.children[i].firstChild,0,0,64,64) : null);
  }
  function refreshEffects() {
    track.forEach((_,i)=>thumbnail(i));
    syncFX();
    draw();
    persist();
  }
  function effectChoices(frame,add) {
    const choices = $("effectChoices");
    choices.replaceChildren();
    for (const [type,name] of fxNames) {
      const btn = document.createElement("button");
      const preview = canvas(size,size);
      btn.append(preview,name);
      btn.disabled = true;
      choices.append(btn);
      const {color,scale,duration,sparks,x,y} = fx;
      const clip = {type,frame,color,scale,duration,sparks,x,y};
      weaponFX.prepare(type,loadLayer).then(()=>{
        if (!btn.isConnected || !$("cuePicker").open) return;
        const g = preview.getContext("2d");
        g.imageSmoothingEnabled = false;
        weaponFX.draw(g,clip,track,frame-1,item,pad);
        btn.disabled = false;
        btn.onclick = () => add(clip);
      }).catch(()=>btn.append(" · 加载失败"));
    }
  }
  async function load() {
    const token = ++request;
    sounds.bind(null);
    drag = track = null;
    board.getContext("2d").clearRect(0,0,size,size);
    timeline.replaceChildren();
    $("weaponCount").textContent = "…";
    $("saveWeapon").disabled = true;
    $("fxPNG").disabled = true;
    status.textContent = "加载中…";
    try {
      const config = effects[fxKey()] || weaponFX.preset(item[0],action);
      if (config.type!=="none" && !fxNames.has(config.type)) {
        config.type = weaponFX.preset(item[0],action).type;
      }
      const savedClips = effectTracks[fxKey()] ??= [];
      const loaded = await Promise.all([
        loadLayer(action.dataUrl),loadLayer(url(item[0])),weaponFX.prepare(config.type,loadLayer),
        ...[...new Set(savedClips.map(c=>c.type))].map(type=>weaponFX.prepare(type,loadLayer))
      ]);
      if (token !== request) return;
      [body,sprite] = loaded;
      // Stack cells vertically for contiguous per-frame pixel reads.
      const ctx = canvas(64,64*action.frames).getContext("2d");
      for (let i=0;i<action.frames;i++) ctx.drawImage(body,i*64,0,64,64,0,i*64,64,64);
      const data = ctx.getImageData(0,0,64,64*action.frames).data;
      defaults = Array.from({length:action.frames},(_,i) => preset(data,i));
      const saved = records()[action.key];
      track = records()[action.key] = defaults.map((p,i) => saved?.[i] ?? structuredClone(p));
      fx = config;
      clips = savedClips;
      fx.hit = Math.min(track.length,fx.hit);
      fx.duration = Math.min(track.length,fx.duration);
      syncBindings();
      syncFX();
      track.forEach((p,i) => {
        const btn = document.createElement("button");
        btn.append(canvas(size,size),canvas(size,size),String(i+1));
        btn.onclick = () => seek(i);
        timeline.append(btn);
        thumbnail(i);
      });
      index = fxMode ? fx.hit-1 : 0;
      bindSounds();
      $("saveWeapon").disabled = false;
      persist();
    } catch {
      if (token === request) status.textContent = "加载失败，请检查动作源并重新选择动作";
    }
  }

  const foreground = canvas(64,64);
  function drawEffects(ctx,i) {
    weaponFX.draw(ctx,fx,track,i,item,pad);
    for (const clip of clips) weaponFX.draw(ctx,clip,track,i,item,pad);
  }
  function render(target,i,layer="combined",overlay=false) {
    const ctx = target.getContext("2d"), p = track[i];
    ctx.clearRect(0,0,size,size);
    ctx.imageSmoothingEnabled = false;
    if (layer === "effect") {
      drawEffects(ctx,i);
      return;
    }
    if (layer === "combined") ctx.drawImage(body,i*64,0,64,64,pad,pad,64,64);
    if (layer !== "mask") {
      ctx.save();
      ctx.translate(pad+p.x,pad+p.y);
      ctx.rotate(p.angle*Math.PI/180);
      if (item[0] === "bow") ctx.scale(-1,1);
      ctx.drawImage(sprite,-item[2],-item[3]);
      ctx.restore();
      if (layer === "weapon") return;
    }
    const fg = foreground.getContext("2d");
    fg.clearRect(0,0,64,64);
    fg.fillStyle = "#fff";
    for (const pixel of p.mask) fg.fillRect(pixel%64,pixel>>6,1,1);
    fg.globalCompositeOperation = layer === "mask" ? "destination-in" : "source-in";
    fg.drawImage(body,i*64,0,64,64,0,0,64,64);
    if (overlay) {
      fg.globalCompositeOperation = "source-atop";
      fg.fillStyle = "#00e7ffb0";
      fg.fillRect(0,0,64,64);
    }
    fg.globalCompositeOperation = "source-over";
    if (layer==="combined") drawEffects(ctx,i);
    ctx.drawImage(foreground,pad,pad);
  }
  function thumbnail(i) {
    const [combined,mask] = timeline.children[i].children;
    render(combined,i);
    render(mask,i,fxMode ? "effect" : "mask");
  }
  function draw() {
    if (!track) return;
    render(board,index,fxMode && $("fxSolo").checked ? "effect" : "combined",!fxMode && $("weaponOverlay").checked);
    const p = track[index];
    controls.forEach((input,j) => input.value = [p.x,p.y,p.angle][j]);
    $("degrees").textContent = p.angle+"°";
    $("weaponCount").textContent = (index+1)+" / "+track.length;
    timeline.querySelector(".orange")?.classList.remove("orange");
    const btn = timeline.children[index];
    btn.classList.add("orange");
    const left = btn.offsetLeft, right = left+btn.offsetWidth;
    if (left < timeline.scrollLeft || right > timeline.scrollLeft+timeline.clientWidth)
      timeline.scrollLeft = left;
  }
  function seek(i) {
    if (!track) return;
    sounds.seek((i+track.length)%track.length);
  }
  function edit(change) {
    if (!track) return;
    setPlaying(false);
    change(track[index]);
    if ((index===fx.hit-1 && fx.type!=="none") || clips.some(c=>c.frame===index+1)) track.forEach((_,i) => thumbnail(i));
    else thumbnail(index);
    draw();
    if (!drag) persist();
  }
  const clamp = n => Math.max(-pad,Math.min(95,Math.round(n)));
  function point(e) {
    const rect = board.getBoundingClientRect();
    return {x:Math.floor((e.clientX-rect.left)*size/rect.width)-pad,
            y:Math.floor((e.clientY-rect.top)*size/rect.height)-pad};
  }
  function stroke(e) {
    if (!drag || drag.id !== e.pointerId) return;
    const {x,y} = point(e);
    if (fxMode) {
      setPlaying(false);
      fx.x = Math.max(-64,Math.min(64,fx.x+x-drag.x));
      fx.y = Math.max(-64,Math.min(64,fx.y+y-drag.y));
      Object.assign(drag,{x,y});
      updateFX();
      return;
    }
    edit(p => {
      if (drag.rotate) p.angle = Math.round(Math.atan2(x-p.x,p.y-y)*180/Math.PI);
      else if (mode === "move") {
        p.x = clamp(p.x+x-drag.x);
        p.y = clamp(p.y+y-drag.y);
      } else {
        const pixels = new Set(p.mask), r = Number($("weaponBrush").value)>>1;
        const steps = Math.max(1,Math.abs(x-drag.x),Math.abs(y-drag.y));
        for (let i=1;i<=steps;i++) {
          const cx = Math.round(drag.x+(x-drag.x)*i/steps);
          const cy = Math.round(drag.y+(y-drag.y)*i/steps);
          for (let a=cx-r;a<=cx+r;a++) for (let b=cy-r;b<=cy+r;b++) {
            if (a<0 || b<0 || a>=64 || b>=64) continue;
            if (mode === "draw") pixels.add(b*64+a);
            else pixels.delete(b*64+a);
          }
        }
        p.mask = [...pixels];
      }
    });
    Object.assign(drag,{x,y});
  }
  board.oncontextmenu = e => e.preventDefault();
  board.onpointerdown = e => {
    if (!track || drag) return;
    if (audioMode) { setPlaying(!running); return; }
    board.setPointerCapture(e.pointerId);
    drag = {...point(e),id:e.pointerId,rotate:e.button===2};
    stroke(e);
  };
  board.onpointermove = stroke;
  board.onlostpointercapture = () => { drag = null; persist(); };
  for (const btn of $("weaponModes").children) {
    btn.onclick = () => {
      mode = btn.value;
      for (const b of btn.parentElement.children) b.classList.toggle("orange",b === btn);
      board.style.cursor = mode === "move" ? "move" : "crosshair";
      $("weaponOverlay").checked = mode !== "move";
      setPlaying(false);
      draw();
    };
  }
  $("weaponModes").firstElementChild.classList.add("orange");
  controls.forEach((input,i) => {
    input.onfocus = () => setPlaying(false);
    input[i===2 ? "oninput" : "onchange"] = () => edit(p => {
      p[["x","y","angle"][i]] = i===2 ? Number(input.value) : clamp(Number(input.value));
    });
  });
  $("weaponOverlay").onchange = draw;
  $("clearMask").onclick = () => edit(p => p.mask = []);
  $("resetPose").onclick = () => edit(() => track[index] = structuredClone(defaults[index]));
  $("weaponPrev").onclick = () => seek(index-1);
  $("weaponNext").onclick = () => seek(index+1);
  $("weaponPlay").onclick = () => setPlaying(!running);
  $("weaponZoom").onclick = e => {
    const zoom = board.classList.toggle("zoom");
    e.currentTarget.setAttribute("aria-pressed",zoom);
    e.currentTarget.textContent = zoom ? "全图" : "放大";
  };
  $("bindAction").onchange = e => {
    const key = e.target.value;
    if (!key) return;
    records()[key] = null;
    persist();
    choose(item,key);
  };
  $("unbind").onclick = () => {
    if (!confirm("解除「"+action.label+"」绑定并删除该动作的摆放、遮罩和特效设置？")) return;
    delete effects[fxKey()];
    delete effectTracks[fxKey()];
    delete fxBindings[fxKey()];
    delete leiraBound[fxKey()];
    if (action.key === backKey) records()[backKey] = false;
    else delete records()[action.key];
    persist();
    choose(item);
  };
  for (const weapon of items) {
    const btn = document.createElement("button"), img = new Image();
    img.src = url(weapon[0]);
    img.alt = "";
    btn.append(img,weapon[1]);
    btn.onclick = () => choose(weapon,action?.key === backKey ? backKey : undefined);
    $("armory").append(btn);
  }

  function sheet(layer,cols) {
    const result = canvas(size*cols,size*Math.ceil(track.length/cols));
    const ctx = result.getContext("2d"), frame = canvas(size,size);
    track.forEach((_,i) => {
      render(frame,i,layer);
      ctx.drawImage(frame,i%cols*size,Math.floor(i/cols)*size);
    });
    return result;
  }
  function download(blob,name) {
    const link = document.createElement("a");
    link.download = name;
    link.href = URL.createObjectURL(blob);
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href),10000);
  }
  $("fxPNG").onclick = async () => {
    if (!track) return;
    const name = item[0]+"-"+action.key+"-effect.png";
    try {
      download(await canvasPNG(sheet("effect",Math.ceil(Math.sqrt(track.length)))),name);
    } catch { status.textContent = "特效精灵图导出失败"; }
  };
  $("saveWeapon").onclick = async () => {
    if (!track) return;
    const name = item[0]+"-"+action.key;
    const soundTrack = sounds.snapshot();
    const metadata = {weapon:item[0],pivot:item.slice(2,4),flipX:item[0]==="bow",action:action.key,fps:action.fps,size,pad,frames:track,effect:fx,effectClips:clips,sounds:soundTrack.clips};
    const files = [{path:"track.json",bytes:new TextEncoder().encode(JSON.stringify(metadata))}];
    try {
      const layers = ["combined","weapon","mask"];
      if (fx.type!=="none" || clips.length) layers.push("effect");
      const strips = layers.map(layer => ({layer,strip:sheet(layer,track.length)}));
      await sounds.append(files,soundTrack);
      for (const {layer,strip} of strips) {
        const blob = await canvasPNG(strip);
        files.push({path:layer+".png",bytes:new Uint8Array(await blob.arrayBuffer())});
      }
      download(zipArchive(files),name+".zip");
    } catch (e) { status.textContent = "导出失败 · "+e.message; }
  };
  let sourceActions, audioMode = false;
  return {
    fxNames,
    show(list,showFX,showAudio) {
      if (fxMode !== showFX || audioMode !== showAudio) {
        fxMode = showFX;
        audioMode = showAudio;
        $("weaponTools").hidden = fxMode || audioMode;
        $("fxTools").hidden = !fxMode;
        $("weapons").classList.toggle("fx",fxMode);
        timeline.setAttribute("aria-label",fxMode ? "合成与特效序列帧" : "合成与遮罩序列帧");
        if (track && list===sourceActions) {
          if (fxMode && !running) sounds.position(fx.hit-1);
          track.forEach((_,i) => thumbnail(i));
          draw();
          bindSounds();
        }
      }
      if (list === sourceActions) return;
      sourceActions = list;
      const idle = list?.find(a => a.key === "idle_left" || a.aliases.includes("idle_left"));
      actions = idle ? [{...idle,key:backKey,label:"侧面待机 · 背负"},...list] : list;
      if (list) choose(item || items[0],action?.key);
      else { request++; track = drag = null; sounds.bind(null); }
    },
    playing(value) {
      running = value;
      $("weaponPlay").textContent = value ? "暂停" : "播放";
    }
  };
}
