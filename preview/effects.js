// Arc adapted from PixelFX Studio melee/sword-slash and Sprite Fusion.
// MIT, see PIXELFX-LICENSE and resources/leira/LICENSE.txt.
// https://www.spritefusion.com/pixel-art-vfx
const weaponFX = (() => {
  const tau = Math.PI*2;
  const bayer = [0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5];
  const colors = {
    sword:"#3494ff", axe:"#ff4930", hammer:"#ffad16", spear:"#ff3859",
    trident:"#00c698", staff:"#b151ff", bow:"#50c948", saber:"#14c6ff", dagger:"#ef2780",
  };
  // Leira sheets: cell size, contact point, scale and active source frames (zero-based).
  const sheets = new Map();
  function sheet(id,name,weapons,w,h,ax,ay,scale,first,release,last) {
    sheets.set("leira-"+id,{id,name:"Leira · "+name,weapons,w,h,ax,ay,scale,first,release,last});
  }
  sheet("arrow-shot","疾射",["bow"],300,74,43,37,.21,17,19,28);
  sheet("bow-fire-arrow","烈焰箭",["bow"],320,140,73,89,.27,8,29,63);
  sheet("ciecie-switu","破晓斩",["sword","saber"],320,180,185,128,.46,2,11,30);
  sheet("dagger-flurry","匕首连舞",["dagger"],148,104,70,62,.84,1,10,23);
  sheet("double-slash","交叉斩",["sword","dagger"],164,108,78,68,.72,1,5,16);
  sheet("polksiezyc-ognia","烈焰月牙",["axe","saber","staff"],320,180,177,109,.48,0,5,21);
  sheet("seria-trzech-ciec-ognia","烈焰三连斩",["saber","sword"],320,180,176,116,.46,1,16,29);
  sheet("spear-sweep","枪刃横扫",["spear","trident"],216,84,157,61,.57,0,4,34);
  sheet("sword-overhead-cleave","凌空重劈",["sword","axe","hammer","saber"],244,160,109,106,.48,1,3,14);
  sheet("sword-thrust-lunge","剑步突进",["sword"],220,96,116,60,.58,1,3,12);
  sheet("thrust","破空突刺",["spear","trident"],196,76,89,41,.66,0,3,12);

  const bladeCuts = new Set(["ciecie-switu","polksiezyc-ognia","seria-trzech-ciec-ognia","sword-overhead-cleave","double-slash"]);
  function wideCut(id,type) {
    return (id==="sword" || id==="saber") && (type==="slash" || bladeCuts.has(sheets.get(type)?.id));
  }

  async function prepare(type,loadLayer) {
    const s = sheets.get(type);
    if (s && !s.image) s.image = await loadLayer("/resources/leira/"+s.id+".png");
  }
  function drawSheet(ctx,s,pose,releasePose,item,fx,pad,delta,start) {
    // Fit windup and follow-through separately to keep the release on fx.hit.
    const before = (fx.frame ?? fx.hit)-1-start, after = fx.duration-before-1;
    const frame = s.release + Math.round(delta<0
      ? delta*(s.release-s.first)/before
      : delta*(s.last-s.release)/Math.max(1,after));
    const cols = s.image.width/s.w;
    const bow = item[0]==="bow";
    const angle = (pose.angle-(bow ? 0 : 90))*Math.PI/180;
    // Keep the sheet facing the target while the weapon winds up.
    const dir = Math.cos((releasePose.angle-(bow ? 0 : 90))*Math.PI/180)<0 ? -1 : 1;
    // Pull the larger arc toward the grip to keep its leading edge inside the cell.
    const wide = wideCut(item[0],fx.type);
    const reach = bow ? 2 : (item[3]-1)*(wide ? .56 : 1);
    const scale = s.scale*fx.scale/100*(wide ? 1.65 : 1);
    ctx.save();
    ctx.translate(pad+pose.x+fx.x+Math.cos(angle)*reach,pad+pose.y+fx.y+Math.sin(angle)*reach);
    // Preserve the thin shaft when fitting the full arrow flight into the cell.
    ctx.scale(dir*scale,s.id==="arrow-shot" ? scale*2.5 : scale);
    ctx.drawImage(s.image,frame%cols*s.w,Math.floor(frame/cols)*s.h,s.w,s.h,-s.ax,-s.ay,s.w,s.h);
    ctx.restore();
  }
  // One-based release frame for the supplied strips.
  const attacks = {
    sword_slash:["slash",9], greatsword_cleave:["slash",8], axe_sweep:["slash",9],
    hammer_slam:["leira-sword-overhead-cleave",9], lance_thrust:["leira-thrust",11],
    bow_shoot:["leira-arrow-shot",9],
    staff_cast:["leira-polksiezyc-ognia",10], attack_left:["slash",4],
  };
  function preset(id,action) {
    const [type,hit] = attacks[action.key] || [action.category==="attack" ? "slash" : "none", Math.ceil(action.frames*.55)];
    const scale = id==="dagger" ? 75 : id==="axe" ? 110 : 100;
    return {type,hit:Math.min(hit,action.frames),color:colors[id],scale,duration:Math.min(6,action.frames),sparks:12,x:0,y:0};
  }
  // Stable particle paths even when seeking backwards.
  function rand(i,k) {
    let h = 0x9e3779b9;
    for (const n of [i,k]) {
      h = Math.imul(h ^ n,0x85ebca6b);
      h ^= h >>> 13;
      h = Math.imul(h,0xc2b2ae35);
      h ^= h >>> 16;
    }
    return (h >>> 0)/4294967296;
  }
  function draw(ctx,fx,track,i,item,pad) {
    const {type,duration,color} = fx;
    const hit = fx.frame ?? fx.hit;
    // Timeline clips start on their selected frame, without a pre-release windup.
    const start = fx.frame!=null ? fx.frame-1 : Math.max(0,Math.min(hit-1-Math.floor(duration/3),track.length-duration));
    if (type==="none" || i<start || i>=start+duration) return;
    const delta = i-hit+1;
    const t = Math.max(0,delta)/(start+duration-hit+1);
    const scale = fx.scale/100;
    const pose = track[Math.min(i,hit-1)];
    const sheet = sheets.get(type);
    if (sheet) return drawSheet(ctx,sheet,pose,track[hit-1],item,fx,pad,delta,start);
    const bow = item[0]==="bow";
    const angle = (pose.angle-(bow ? 0 : 90))*Math.PI/180;
    const reach = bow ? 2 : item[3]-1;
    const x = pad+pose.x+fx.x+Math.cos(angle)*reach;
    const y = pad+pose.y+fx.y+Math.sin(angle)*reach;
    const white = "#ffffff";
    const rgb = parseInt(color.slice(1),16);
    const tint = k => "rgb("+[16,8,0].map(s=>Math.round(((rgb>>s)&255)*(1-k)+255*k)).join(",")+")";
    const light = tint(.64);
    function dot(px,py,c,alpha=1) {
      px = Math.round(px);
      py = Math.round(py);
      if (alpha*16 <= bayer[(py&3)*4+(px&3)]+.5) return;
      ctx.fillStyle = c;
      ctx.fillRect(px,py,1,1);
    }
    function ray(cx,cy,a,length,width,alpha=1) {
      const cs = Math.cos(a), sn = Math.sin(a);
      for (let d=0;d<length;d+=.5) {
        const u = d/length, w = width*(1-u)**1.6;
        for (let j=-Math.floor(w);j<=w;j++) {
          dot(cx+cs*d-sn*j,cy+sn*d+cs*j,j ? color : u<.32 ? white : u<.68 ? light : color,alpha);
        }
      }
    }
    function star(cx,cy,r) {
      for (let j=0;j<4;j++) ray(cx,cy,j*tau/4,r,2*scale);
    }
    // Tapered crescent and a narrower inner echo. End the arc at the actual blade tip.
    function crescent(radius,width,span,fade) {
      const dir = Math.cos(angle)<0 ? -1 : 1;
      const cx=x-radius*Math.cos(angle), cy=y-radius*Math.sin(angle);
      for (let d=0;d<span;d+=.45/radius) {
        const v=1-d/span, a=angle-dir*d;
        const w=width*Math.sin(Math.PI*v**2.2)**.6;
        for (let j=0;j<w;j+=.6) {
          const r=radius-j;
          dot(cx+r*Math.cos(a),cy+r*Math.sin(a),j<w*.2 ? white : j<w*.48 ? light : color,Math.min(1,v*2.5)*fade);
        }
      }
    }
    if (delta<0) {
      const charge = (i-start+1)/(hit-start);
      star(x,y,(3+charge*5)*scale);
      return;
    }
    const fade = 1-t*t;
    if (wideCut(item[0],type)) {
      const sweep = 1-t*t;
      crescent(35*scale,10*scale,3.5*sweep,fade);
      crescent(26*scale,4*scale,2.95*sweep,fade*.8);
    } else {
      crescent(28*scale,8*scale,2.25*(1-t),fade);
      crescent(21*scale,3*scale,1.85*(1-t),fade*.8);
    }
    star(x,y,8*scale*(1-t));
    for (let j=0;j<fx.sparks;j++) {
      const a = rand(j,2)*tau;
      const dist = (3+t*(8+rand(j,3)*12))*scale;
      ray(x+Math.cos(a)*dist,y+Math.sin(a)*dist+6*t*t,a,(2+rand(j,4)*7)*scale*(1-t),1,fade);
    }
  }
  return {preset,draw,sheets,prepare,wideCut};
})();
