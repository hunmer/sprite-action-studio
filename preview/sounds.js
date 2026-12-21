// The bundled clips are mono 16-bit PCM WAVs, with a canonical 44-byte header.
// Use the same sample offsets and mix for playback and download.
function actionSounds({ $, setPlaying, getSpeed, isPlaying }) {
  const rate = 22050;
  const names = {
    starlight:"星辉剑鸣",axechop:"战斧劈木",thundermaul:"雷锤碎岩",spearpierce:"枪尖穿刺",
    tidalprong:"海戟水爆",crystalcast:"紫晶施法",longbow:"长弓离弦",frostblade:"冰刃碎裂",
    knifecut:"匕首快切",firebolt:"烈焰箭",flurry:"短刃连击",halberd:"长枪横扫",
    crescent:"月弧冰斩",manarise:"魔力凝聚",spellpulse:"奥术脉冲",
    swing:"破空",steel:"交锋",hit:"拳击",slam:"重砸",bow:"弓弦",magic:"魔法",step:"脚步"
  };
  const weaponSounds = {
    sword:"starlight",axe:"axechop",hammer:"thundermaul",spear:"spearpierce",trident:"tidalprong",
    staff:"spellpulse",bow:"longbow",saber:"crescent",dagger:"knifecut"
  };
  const effectSounds = {
    "leira-bow-fire-arrow":"firebolt","leira-dagger-flurry":"flurry",
    "leira-spear-sweep":"halberd","leira-seria-trzech-ciec-ognia":"flurry"
  };
  const samples = new Map();
  const status = $("soundStatus");
  let ctx, source, audition, startTime, base, speed, current, frame, revision = 0;
  const key = t => "sprite-studio.sounds.v1/"+t.skeleton+"/"+(t.weapon || "body")+"/"+t.act.key;
  const clamp = (n,min,max) => Math.max(min,Math.min(max,n));
  function defaults(t) {
    const {act,weapon} = t, clips = [];
    const add = (id,at,volume) => clips.push({id,frame:clamp(at,1,act.frames),volume});
    if (act.category==="attack") {
      const hit = t.hit ?? weaponFX.preset(weapon,act).hit;
      const weaponSound = weaponSounds[weapon];
      if (weaponSound) {
        const sound = effectSounds[t.effect] || weaponSound;
        if (sound==="spellpulse" && hit>1) {
          add("manarise",hit-Math.round(.36*act.fps),44);
        }
        // Align the peak of the curved blade's sweep with the release frame.
        add(sound,sound==="crescent" ? hit-Math.round(.2*act.fps) : hit,80);
      } else {
        const impact = {hammer_slam:"slam",bow_shoot:"bow",staff_cast:"magic"}[act.key];
        add("swing",hit-Math.round(.2*act.fps),54);
        add(impact || (/sword|axe|lance/.test(act.key) ? "steel" : "hit"),hit,78);
      }
    } else if (/^(walk|run)_|^diag_\w+_(walk|run)$/.test(act.key)) {
      add("step",1,65);
      if (act.frames>1) add("step",1+Math.floor(act.frames/2),56);
    } else if (act.key==="hurt" || act.key==="downed") add("hit",1,65);
    return clips;
  }
  function read(t) {
    try {
      const clips = JSON.parse(localStorage.getItem(key(t)));
      if (Array.isArray(clips)) return clips.filter(c=>Object.hasOwn(names,c.id) && c.frame<=t.act.frames);
    } catch { /* Defaults remain usable without persistence. */ }
    return defaults(t);
  }
  function track(skeleton,act,weapon,hit,effect) {
    const t = {skeleton,act,weapon,hit,effect};
    t.clips = read(t);
    return t;
  }
  async function load(id) {
    if (!samples.has(id)) {
      samples.set(id,fetch("/resources/sounds/"+id+".wav").then(async res => {
        if (!res.ok) throw Error("音效加载失败 · "+names[id]);
        const bytes = await res.arrayBuffer();
        return {bytes:new Uint8Array(bytes),pcm:new Int16Array(bytes,44)};
      }).catch(e=>{samples.delete(id);throw e;}));
    }
    return samples.get(id);
  }
  async function mix(t) {
    const {act,clips} = t;
    const pcm = new Float32Array(Math.round(act.frames*rate/act.fps));
    const buffers = await Promise.all(clips.map(c=>load(c.id)));
    clips.forEach((c,i)=>{
      const data = buffers[i].pcm, at = Math.round((c.frame-1)*rate/act.fps);
      const length = Math.min(data.length,pcm.length-at);
      for (let j=0;j<length;j++) pcm[at+j]+=data[j]/32768*c.volume/100*Math.min(1,(length-j-1)/110);
    });
    let peak = 1;
    for (const v of pcm) peak = Math.max(peak,Math.abs(v));
    if (peak>1) for (let i=0;i<pcm.length;i++) pcm[i]/=peak;
    return pcm;
  }
  function wav(pcm) {
    const bytes = new Uint8Array(44+pcm.length*2), v = new DataView(bytes.buffer);
    const put = (i,s) => bytes.set(new TextEncoder().encode(s),i);
    put(0,"RIFF"); put(8,"WAVEfmt "); put(36,"data");
    for (const [offset,n] of [[4,bytes.length-8],[16,16],[24,rate],[28,rate*2],[40,pcm.length*2]]) v.setUint32(offset,n,true);
    for (const [offset,n] of [[20,1],[22,1],[32,2],[34,16]]) v.setUint16(offset,n,true);
    pcm.forEach((value,i)=>v.setInt16(44+i*2,Math.round(value*32767),true));
    return bytes;
  }
  async function append(files,t,prefix="audio/") {
    if (!t.clips.length) return;
    const {act,clips} = t;
    const info = {fps:act.fps,frames:act.frames,firstFrame:1,sampleRate:rate,clips};
    files.push({path:prefix+"timeline.json",bytes:new TextEncoder().encode(JSON.stringify(info,null,2))});
    files.push({path:prefix+"mix.wav",bytes:wav(await mix(t))});
    for (const id of new Set(clips.map(c=>c.id))) files.push({path:prefix+id+".wav",bytes:(await load(id)).bytes});
  }

  function unlock() {
    if (!window.AudioContext) return;
    ctx ??= new AudioContext();
    if (ctx.state==="suspended") ctx.resume().catch(()=>{});
  }
  function node(pcm) {
    const buffer = ctx.createBuffer(1,pcm.length,rate);
    buffer.copyToChannel(pcm,0);
    const n = ctx.createBufferSource();
    n.buffer = buffer;
    n.connect(ctx.destination);
    return n;
  }
  function stop() {
    revision++;
    source?.stop();
    source = null;
    audition?.stop();
    audition = null;
  }
  function play() {
    stop();
    if (!current || !isPlaying() || document.hidden) return;
    const token = revision;
    speed = getSpeed();
    base = frame;
    startTime = performance.now()/1000;
    if (!current.clips.length || $("soundMute").checked || !ctx) return;
    mix(current).then(pcm=>{
      if (token!==revision || ctx.state!=="running") return;
      source = node(pcm);
      source.loop = current.act.frames>1;
      source.playbackRate.value = speed;
      base = frame;
      startTime = ctx.currentTime;
      source.start(startTime,base/current.act.fps);
    }).catch(e=>status.textContent=e.message);
  }
  function position(i) {
    frame = i;
    current.draw(i);
    if (!$("soundEditor").hidden) {
      $("soundLanes").style.setProperty("--frame",i);
      $("soundInfo").textContent = (i+1)+" / "+current.act.frames+" 帧 · "+current.act.fps+" fps";
    }
  }
  function tick() {
    if (!current || !isPlaying() || document.hidden) return;
    const elapsed = (source ? ctx.currentTime : performance.now()/1000)-startTime;
    const {frames,fps} = current.act;
    // Follow the actual sample-rounded loop length, including fractional samples per frame.
    const period = source ? source.buffer.duration : frames/fps;
    const time = (base/fps+Math.max(0,elapsed)*speed)%period;
    const next = Math.min(frames-1,Math.floor(time*fps+1e-8));
    if (next!==frame) position(next);
  }
  function bind(t,draw,index=0,thumbnail) {
    stop();
    current = t;
    $("addSound").disabled = $("addEffect").disabled = !t;
    if (!t) {
      $("soundLanes").replaceChildren();
      $("soundInfo").textContent = $("soundStatus").textContent = "";
      return;
    }
    current.draw = draw;
    current.thumbnail = thumbnail;
    position(index);
    play();
    if (!$("soundEditor").hidden) lanes();
  }
  function seek(i) {
    if (!current) return;
    setPlaying(false);
    position(i);
  }
  function save(refresh=true,reset=false) {
    try {
      if (reset) localStorage.removeItem(key(current));
      else localStorage.setItem(key(current),JSON.stringify(current.clips));
      status.textContent = "已保存到当前浏览器";
    } catch { status.textContent = "保存失败，请导出备份"; }
    if (refresh) lanes();
    play();
  }
  function lanes() {
    const t = current, count = t.act.frames;
    const area = $("soundLanes");
    area.replaceChildren();
    area.style.setProperty("--frames",count);
    const ruler = document.createElement("div");
    ruler.className = "cue-ruler";
    for (let i=0;i<count;i++) {
      const b = document.createElement("button");
      if (t.thumbnail) {
        const thumb = document.createElement("canvas");
        thumb.width = thumb.height = 64;
        const g = thumb.getContext("2d");
        g.imageSmoothingEnabled = false;
        t.thumbnail(g,i);
        b.append(thumb);
      }
      b.append(String(i+1));
      b.onclick = () => seek(i);
      ruler.append(b);
    }
    area.append(ruler);
    function addRow(clip,i,effect) {
      const list = effect ? t.effects.clips : t.clips;
      const label = effect ? t.effects.names.get(clip.type).replace("Leira · ","") : names[clip.id];
      function commit(refresh=false) {
        if (!effect) return save(refresh);
        t.effects.changed();
        lanes();
      }
      const row = document.createElement("div");
      row.className = "cue-row";
      row.innerHTML = '<div class="cue-tools"><strong></strong><input type="number" min="1" aria-label="起始帧"><input type="range" min="0" max="100" aria-label="音量"><button aria-label="移除音效">×</button></div><div class="cue-track"><button class="cue-bar"></button></div>';
      const [at,gain] = row.querySelectorAll("input");
      const [remove,bar] = row.querySelectorAll("button");
      row.querySelector("strong").textContent = bar.textContent = label;
      if (effect) {
        row.classList.add("effect");
        gain.remove();
        remove.setAttribute("aria-label","移除特效");
        bar.style.width = clip.duration*100/count+"%";
      } else {
        gain.value = clip.volume;
        gain.title = clip.volume+"%";
        gain.oninput = () => {
          clip.volume = +gain.value;
          gain.title = clip.volume+"%";
        };
        gain.onchange = () => save(false);
        load(clip.id).then(({pcm})=>{
          bar.style.width = pcm.length/rate*t.act.fps*100/count+"%";
        }).catch(e=>status.textContent=e.message);
      }
      at.max = count;
      function move(n) {
        at.value = clip.frame = clamp(n,1,count);
        bar.style.left = (clip.frame-1)*100/count+"%";
        bar.style.maxWidth = (count-clip.frame+1)*100/count+"%";
        bar.title = label+" · 第 "+clip.frame+" 帧";
      }
      move(clip.frame);
      remove.onclick = () => { list.splice(i,1); commit(true); };
      at.onchange = () => { move(Math.round(+at.value)); seek(clip.frame-1); commit(); };
      bar.onpointerdown = e=>{
        const start = e.clientX, original = clip.frame;
        const width = bar.parentElement.getBoundingClientRect().width;
        bar.setPointerCapture(e.pointerId);
        seek(clip.frame-1);
        bar.onpointermove = e=>{
          move(original+Math.round((e.clientX-start)*count/width));
          position(clip.frame-1);
        };
        bar.onlostpointercapture = () => { bar.onpointermove = null; commit(); };
      };
      bar.onkeydown = e=>{
        if (!["ArrowLeft","ArrowRight"].includes(e.key)) return;
        e.preventDefault();
        move(clip.frame+(e.key==="ArrowLeft" ? -1 : 1));
        seek(clip.frame-1);
        commit();
      };
      area.append(row);
    }
    t.clips.forEach((clip,i)=>addRow(clip,i,false));
    t.effects?.clips.forEach((clip,i)=>addRow(clip,i,true));
    $("soundClear").disabled = !t.clips.length;
  }
  const picker = $("cuePicker");
  function openPicker(effect) {
    if (!current || (effect && !current.effects)) return;
    setPlaying(false);
    const at = frame+1;
    $("cueTitle").textContent = (effect ? "添加特效" : "添加音效")+" · 第 "+at+" 帧";
    $("soundBank").hidden = effect;
    $("effectChoices").hidden = !effect;
    picker.showModal();
    if (effect) current.effects.choices(at,clip=>{
      current.effects.clips.push(clip);
      current.effects.changed();
      lanes();
      picker.close();
    });
  }
  $("addSound").onclick = () => openPicker(false);
  $("addEffect").onclick = () => openPicker(true);
  $("closeCue").onclick = () => picker.close();
  picker.onclose = () => {
    $("effectChoices").replaceChildren();
    stop();
  };
  for (const [id,name] of Object.entries(names)) {
    const pair = document.createElement("div");
    pair.innerHTML = '<button>▶ '+name+'</button><button aria-label="添加'+name+'">添加</button>';
    pair.firstElementChild.onclick = async () => {
      unlock();
      setPlaying(false);
      const token = revision;
      try {
        const {pcm} = await load(id);
        if (revision!==token) return;
        audition = node(Float32Array.from(pcm,n=>n/32768));
        audition.start();
      } catch (e) { status.textContent=e.message; }
    };
    pair.lastElementChild.onclick = () => {
      if (!current) return;
      setPlaying(false);
      current.clips.push({id,frame:frame+1,volume:70});
      save();
      picker.close();
    };
    $("soundClips").append(pair);
  }
  $("soundReset").onclick = () => { if (current) { current.clips=defaults(current);save(true,true); } };
  $("soundClear").onclick = () => { if (current) { current.clips=[];save(); } };
  $("soundMute").onchange = play;
  document.addEventListener("visibilitychange",play);
  return {track,bind,play,tick,seek,unlock,append,position,
    snapshot:()=>current && {...current,clips:structuredClone(current.clips)},
    syncAttack(hit,effect) {
      if (!current || (current.hit===hit && current.effect===effect)) return;
      current.effect = effect;
      current.hit = hit;
      current.clips = read(current);
      if (!$("soundEditor").hidden) lanes();
      play();
    }
  };
}
