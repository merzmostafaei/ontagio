// The original Ontagio 3D views (three.js): "world" is the globe, "net" is the server's internal network.
// View('world') returns an element that can sit on the landing page or in a widget. Drag turns it; wheel, pinch and + / - zoom it.
const View=(()=>{
 const still=matchMedia('(prefers-reduced-motion:reduce)'),all=[];
 const rings=fetch('world.json').then(r=>r.json()).catch(()=>[]);
 const EPS=[['ES',40.4,-3.7],['DE',50.1,8.68],['US-E',38.9,-77],['US-W',37.4,-122],['GB',51.5,-.12],['MX',19.4,-99.1],['BR',-23.5,-46.6],['AE',25.2,55.3],['IN',19.1,72.9],['SG',1.35,103.8],['JP',35.7,139.7],['ZA',-26.2,28],['AU',-33.9,151.2],['CA',43.7,-79.4],['AR',-34.6,-58.4],['EG',30,31.2],['KR',37.6,127],['ID',-6.2,106.8]];
 const GN=[{l:['Servidor','Server'],p:[0,0,0],hub:1},{l:['Asterisk','Asterisk'],p:[-1.25,.6,.75]},{l:['API','API'],p:[1.2,.45,-.65]},{l:['Base de datos','Database'],p:[.7,-.95,.85]},{l:['Panel admin','Admin panel'],p:[-.4,1.2,-.8]},{l:['Transcripciones','Transcripts'],p:[.5,-1.1,-1],s:1},{l:['Usuarios','Users'],p:[-1.05,-.7,.7]},{l:['Deepgram','Deepgram'],p:[-1.4,.25,-1.05]}];
 const GE=[[0,1],[0,2],[0,4],[0,6],[0,3],[2,3],[2,5],[3,5],[1,7]],PATH=[[4,0],[0,2],[2,5]],COMP=5;
 const onPath=e=>PATH.some(p=>(p[0]===e[0]&&p[1]===e[1])||(p[0]===e[1]&&p[1]===e[0]));
 const R=1.5,MIN=2.2,MAX=8.5;
 function make(kind,name){
  const el=document.createElement('div');el.className='view';
  el.innerHTML='<canvas></canvas><div class="labs" aria-hidden="true"></div><div class="zoom"><button type="button" data-z="in">+</button><button type="button" data-z="out">−</button></div>';
  const cv=el.firstChild,lw=el.children[1],home=name==='land'?5.4:kind==='world'?4.6:4.15;
  const api={el,inc:false,relabel(){},home};
  let ren;try{ren=new THREE.WebGLRenderer({canvas:cv,antialias:true,alpha:true})}catch{lw.innerHTML='<p>WebGL</p>';lw.firstChild.textContent=L('Este navegador no puede mostrar la vista 3D.','This browser cannot show the 3D view.');return api}
  ren.setPixelRatio(Math.min(devicePixelRatio||1,2));
  const C=c=>new THREE.Color(c),TEAL=C('#35e0c0'),CY=C('#4fd0ff'),ALERT=C('#f7613a'),DIM=C('#223640'),EDGE=C('#2b4650');
  const scene=new THREE.Scene(),cam=new THREE.PerspectiveCamera(48,1,.1,100),v=new THREE.Vector3(),labs=[];
  scene.add(new THREE.AmbientLight(0xffffff,.55));const k1=new THREE.PointLight(0x9fe8ff,1.3);k1.position.set(3,4,6);const k2=new THREE.PointLight(0x35e0c0,.5);k2.position.set(-4,-2,2);scene.add(k1,k2);
  let radius=home,shown=home,theta=kind==='world'?-.35:.5,phi=1.05,auto=true,W=1,H=1,t=0;
  const zoom=f=>{radius=Math.max(MIN,Math.min(MAX,radius*f));if(still.matches)api.frame(0)};
  api.zoom=zoom;api.radius=()=>radius;
  const touch=new Map();let pinch=0;
  cv.addEventListener('pointerdown',e=>{touch.set(e.pointerId,[e.clientX,e.clientY]);auto=false;pinch=0;try{cv.setPointerCapture(e.pointerId)}catch{}});
  cv.addEventListener('pointermove',e=>{const p=touch.get(e.pointerId);if(!p)return;const x=e.clientX,y=e.clientY;
   if(touch.size===1){theta-=(x-p[0])*.005;phi=Math.max(.35,Math.min(2.8,phi-(y-p[1])*.005))}
   touch.set(e.pointerId,[x,y]);if(touch.size===2){const[a,b]=[...touch.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(pinch)zoom(pinch/d);pinch=d}
   if(still.matches)api.frame(0)});
  for(const n of['pointerup','pointercancel','lostpointercapture'])cv.addEventListener(n,e=>{touch.delete(e.pointerId);pinch=0});
  cv.addEventListener('wheel',e=>{e.preventDefault();zoom(1+Math.max(-100,Math.min(100,e.deltaY))*.0012)},{passive:false});
  cv.addEventListener('dblclick',()=>{radius=home;auto=true;if(still.matches)api.frame(0)});
  el.querySelector('.zoom').addEventListener('click',e=>{const z=e.target.dataset.z;if(z==='in'){auto=false;zoom(.82)}else if(z==='out')zoom(1.22)});
  const lab=(txt,pos,up=12)=>{const d=document.createElement('div');d.className='lab';lw.append(d);const o={d,txt,pos,up};labs.push(o);return o};
  const ball=(r,col,op)=>new THREE.Mesh(new THREE.SphereGeometry(r,16,16),new THREE.MeshBasicMaterial(op?{color:col,transparent:true,opacity:op,blending:THREE.AdditiveBlending,depthWrite:false}:{color:col}));
  const root=new THREE.Group();scene.add(root);let step;
  if(kind==='world'){
   const M=1600,gp=new Float32Array(M*3),go=Math.PI*(3-Math.sqrt(5));for(let i=0;i<M;i++){const y=1-i/(M-1)*2,r=Math.sqrt(1-y*y);gp[i*3]=Math.cos(i*go)*r*R;gp[i*3+1]=y*R;gp[i*3+2]=Math.sin(i*go)*r*R}
   root.add(new THREE.Points(new THREE.BufferGeometry().setAttribute('position',new THREE.BufferAttribute(gp,3)),new THREE.PointsMaterial({color:C('#15323a'),size:.02})));
   root.add(new THREE.Mesh(new THREE.SphereGeometry(R*.985,48,48),new THREE.MeshBasicMaterial({color:C('#071519'),transparent:true,opacity:.7})));
   root.add(new THREE.Mesh(new THREE.SphereGeometry(R*1.13,32,32),new THREE.MeshBasicMaterial({color:TEAL,transparent:true,opacity:.05,side:THREE.BackSide})));
   const ll=(lat,lon,r)=>{const p=(90-lat)*Math.PI/180,q=(lon+180)*Math.PI/180;return new THREE.Vector3(-r*Math.sin(p)*Math.cos(q),r*Math.cos(p),r*Math.sin(p)*Math.sin(q))};
   const mat=new THREE.LineBasicMaterial({color:C('#2f7d80'),transparent:true,opacity:.55});
   rings.then(d=>{d.forEach(r=>root.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(r.map(c=>ll(c[1],c[0],R*1.004))),mat)));api.frame(0)});
   const marks=[],mark=(p,col,sz)=>{const m=ball(sz,col),g=ball(sz*2.5,col,.25);m.position.copy(p);g.position.copy(p);root.add(m,g);marks.push(g);return{m,g}};
   const arcs=[],arc=(a,b)=>{const mid=a.clone().add(b).multiplyScalar(.5).normalize().multiplyScalar(R*(1.1+a.distanceTo(b)*.28)),c=new THREE.QuadraticBezierCurve3(a,mid,b);root.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(c.getPoints(40)),new THREE.LineBasicMaterial({color:TEAL,transparent:true,opacity:.5})));for(const t0 of[0,.5]){const m=ball(.024,TEAL,.95);root.add(m);arcs.push({c,m,t:t0,sp:.004+Math.random()*.004})}};
   const h1=ll(50.1,11.1,R),h2=ll(53.3,-6.2,R);mark(h1,CY,.045);mark(h2,CY,.04);lab(['App · DE','App · DE'],h1).own=1;lab(['App2 · IE','App2 · IE'],h2,34).own=1;
   EPS.forEach(([l,a,o],i)=>{const p=ll(a,o,R);mark(p,TEAL,.026);if(l!=='DE'&&l!=='GB')lab([l,l],p);arc(h1,p);if([2,9,11].includes(i))arc(h2,p)});
   const sp=new THREE.Vector3(),sat=mark(sp,CY,.024);lab(['Satélite','Satellite'],sp,10).sat=1;
   step=n=>{sp.set(Math.cos(t*.5)*R*1.9,R*1.05,Math.sin(t*.5)*R*1.9);sat.m.position.copy(sp);sat.g.position.copy(sp);arcs.forEach(p=>{p.t=(p.t+p.sp*n)%1;p.m.position.copy(p.c.getPointAt(p.t))});marks.forEach((g,i)=>g.scale.setScalar(1+Math.sin(t*1.6+i)*.12))};
  }else{
   const nodes=GN.map(n=>{const c=n.s?CY:TEAL,z=n.hub?.13:.08,m=new THREE.Mesh(new THREE.SphereGeometry(z,24,24),new THREE.MeshStandardMaterial({color:c,emissive:c.clone().multiplyScalar(.3),roughness:.4,metalness:.25})),g=ball(z*2.3,c,.22);m.position.set(...n.p);g.position.set(...n.p);root.add(m,g);const o={m,g,c,lab:lab(n.l,m.position,n.hub?32:23)};return o});
   const at=i=>new THREE.Vector3(...GN[i].p),edges=GE.map(e=>{const m=new THREE.LineBasicMaterial({color:EDGE,transparent:true,opacity:.6});root.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([at(e[0]),at(e[1])]),m));return m});
   // WebGL lines are 1px wide, so the attack path also gets thin tubes
   const tubes=PATH.map(p=>{const m=new THREE.Mesh(new THREE.TubeGeometry(new THREE.LineCurve3(at(p[0]),at(p[1])),1,.012,6),new THREE.MeshBasicMaterial({color:ALERT}));root.add(m);return m});
   const pulses=GE.map((e,i)=>{const m=ball(.03,TEAL,.9);root.add(m);return{m,e:i,t:Math.random(),sp:.006+Math.random()*.006}}),hot=GE.map((e,i)=>onPath(e)?i:-1).filter(i=>i>=0),inPath=new Set(PATH.flat());
   step=n=>{const inc=api.inc;edges.forEach((m,i)=>m.color.copy(inc?onPath(GE[i])?ALERT:DIM:EDGE));tubes.forEach(m=>m.visible=inc);
    pulses.forEach(p=>{p.t+=p.sp*n;if(p.t>1||(inc&&!hot.includes(p.e))){p.t%=1;const q=inc?hot:GE.map((_,i)=>i);p.e=q[Math.random()*q.length|0]}let[a,b]=GE[p.e];if(inc&&a===0&&b===4)[a,b]=[4,0];p.m.position.copy(at(a).lerp(at(b),p.t));p.m.material.color.copy(inc?ALERT:TEAL)});
    nodes.forEach((o,i)=>{const c=inc&&i===COMP,s=c?1+Math.sin(t*5)*.35:1+Math.sin(t*1.5+i)*.08;o.m.scale.setScalar(s);o.g.scale.setScalar(s);const tc=c?ALERT:inc&&inPath.has(i)?ALERT.clone().lerp(DIM,.35):o.c;o.m.material.color.lerp(tc,n?Math.min(1,.1*n):1);o.m.material.emissive.copy(o.m.material.color).multiplyScalar(.32);o.g.material.color.copy(o.m.material.color);o.lab.d.style.color=c?'#ff8d70':''})};
  }
  api.relabel=()=>{labs.forEach(o=>o.d.textContent=L(...o.txt));const[a,b]=el.querySelectorAll('.zoom button');a.setAttribute('aria-label',L('Acercar','Zoom in'));b.setAttribute('aria-label',L('Alejar','Zoom out'))};
  const place=()=>{const boxes=[],dir=cam.position.clone().normalize(),dist=cam.position.length();
   labs.map(o=>({o,q:v.copy(o.pos).project(cam).clone(),front:kind==='net'||(o.sat?!(o.pos.dot(dir)<0&&o.pos.clone().sub(dir.clone().multiplyScalar(o.pos.dot(dir))).length()<R):o.pos.dot(dir)>R*R/dist)})).sort((a,b)=>(b.o.own||0)-(a.o.own||0)).forEach(({o,q,front})=>{
    const x=(q.x*.5+.5)*W,y=(-q.y*.5+.5)*H-o.up,w=o.d.textContent.length*7.2+16;let ok=front&&q.z<1&&x>w/2&&x<W-w/2&&y>12&&y<H-8;
    if(ok&&kind==='world'){ok=!boxes.some(b=>Math.abs(b[0]-x)<(b[2]+w)/2&&Math.abs(b[1]-y)<22);if(ok)boxes.push([x,y,w])}
    o.d.style.transform=`translate(-50%,-50%) translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;o.d.style.opacity=ok?1:0})};
  api.frame=n=>{const w=el.clientWidth,h=el.clientHeight;if(!w||!h||!el.isConnected)return;if(w!==W||h!==H){W=w;H=h;ren.setSize(w,h,false);cam.aspect=w/h;cam.updateProjectionMatrix()}
   t+=.016*n;if(auto&&n)theta+=.0015*n;shown=n?shown+(radius-shown)*Math.min(1,.18*n):radius;const r=shown*Math.max(1,(kind==='world'?1:1.12)/cam.aspect);
   cam.position.set(r*Math.sin(phi)*Math.cos(theta),r*Math.cos(phi),r*Math.sin(phi)*Math.sin(theta));cam.lookAt(0,0,0);cam.updateMatrixWorld();step(n);place();ren.render(scene,cam)};
  new ResizeObserver(()=>api.frame(0)).observe(el);
  api.relabel();all.push(api);return api;
 }
 const made={},get=(name,kind=name)=>made[name]||(made[name]=make(kind,name));
 let last=0;(function loop(n){requestAnimationFrame(loop);const d=n-last;if(!(d>=30)||document.hidden||still.matches)return;last=n;const k=Math.min(4,d/16.7);all.forEach(a=>{if(a.el.isConnected&&!covered(a.el))a.frame(k)})})(0);
 return{get,nodes:()=>GN.map((n,i)=>[L(...n.l),GE.filter(e=>e.includes(i)).map(e=>L(...GN[e[0]===i?e[1]:e[0]].l)).join(' + ')]),relabel(){all.forEach(a=>a.relabel())}};
})();
