// Adapted from PixelFX Studio core/math, core/painter, melee/sword-slash,
// melee/hammer-smash and impacts/hit-spark. MIT, see PIXELFX-LICENSE.
// Slash and impact techniques from Sprite Fusion, © 2026 Hugo Duprez.
// https://www.spritefusion.com/pixel-art-vfx
const weaponFX = (() => {
  const tau = Math.PI*2;
  const bayer = [0,8,2,10,12,4,14,6,3,11,1,9,15,7,13,5];
  const colors = {
    sword:"#3494ff", axe:"#ff4930", hammer:"#ffad16", spear:"#ff3859",
    trident:"#00c698", staff:"#b151ff", bow:"#50c948", saber:"#14c6ff", dagger:"#ef2780",
  };
  // One-based release frame for the supplied strips.
  const attacks = {
    sword_slash:["slash",9], greatsword_cleave:["slash",8], axe_sweep:["slash",9],
    hammer_slam:["slam",9], lance_thrust:["thrust",11], bow_shoot:["arrow",9],
    staff_cast:["magic",10], attack_left:["slash",4],
  };
  function preset(id,action) {
    const [type,hit] = attacks[action.key] || [action.category==="attack" ? "spark" : "none", Math.ceil(action.frames*.55)];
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
    const {type,hit,duration,color} = fx;
    const start = Math.max(0,Math.min(hit-1-Math.floor(duration/3),track.length-duration));
    if (type==="none" || i<start || i>=start+duration) return;
    const delta = i-hit+1;
    const t = Math.max(0,delta)/(start+duration-hit+1);
    const scale = fx.scale/100;
    const pose = track[Math.min(i,hit-1)];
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
    function ring(cx,cy,r,ratio,alpha) {
      for (let a=0;a<tau;a+=.55/r) dot(cx+r*Math.cos(a),cy+r*ratio*Math.sin(a),color,alpha);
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
      if (type==="magic" || type==="arrow") ring(x,y,(14-10*charge)*scale,1,.85);
      return;
    }
    const fade = 1-t*t;
    if (type==="slash") {
      crescent(28*scale,8*scale,2.25*(1-t),fade);
      crescent(21*scale,3*scale,1.85*(1-t),fade*.8);
    } else if (type==="slam") {
      ring(x,y,(6+23*t)*scale,.24,fade);
      for (let j=0;j<7;j++) ray(x,y,-.25-j*.44,(12+rand(j,1)*14)*scale*(1-t),3*scale,fade);
    } else if (type==="magic") {
      const r = (7+t*13)*scale;
      ring(x,y,r,1,fade);
      ring(x,y,r*.76,1,fade);
      for (let j=0;j<6;j++) {
        const a = j*tau/6+t;
        star(x+Math.cos(a)*r,y+Math.sin(a)*r,4*scale*fade);
      }
    } else if (type==="thrust" || type==="arrow") {
      const dist = type==="arrow" ? 9+t*42 : 6;
      const ax=x+Math.cos(angle)*dist, ay=y+Math.sin(angle)*dist;
      ray(ax,ay,angle+Math.PI,26*scale,(type==="arrow"?2:4)*scale,fade);
      for (const side of [-1,1]) {
        ray(ax,ay,angle+Math.PI+side*.55,7*scale,1,fade);
        ray(ax-Math.sin(angle)*side*4,ay+Math.cos(angle)*side*4,angle+Math.PI,17*scale,1,fade*.7);
      }
    }
    if (type!=="arrow") star(x,y,(type==="spark" ? 15 : 8)*scale*(1-t));
    for (let j=0;j<fx.sparks;j++) {
      const a = type==="slam" ? -Math.PI*rand(j,2) : rand(j,2)*tau;
      const dist = (3+t*(8+rand(j,3)*12))*scale;
      ray(x+Math.cos(a)*dist,y+Math.sin(a)*dist+6*t*t,a,(2+rand(j,4)*7)*scale*(1-t),1,fade);
    }
  }
  return {preset,draw};
})();
