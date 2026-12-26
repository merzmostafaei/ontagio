// Sample data and state. L(es,en) picks the interface language.
let S;
const L=(es,en)=>S.lang==='en'?en:es;
const $=i=>document.getElementById(i);
const esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const DESKS=[['Panel','Board'],['Triage','Triage'],['Incidente','Incident'],['Ejecutiva','Executive']];
// Starting places, on a 12 x 24 grid that is then stored as fractions of the desktop, so widgets float freely.
// The first desktop is the original dashboard; the other three are its presets. A narrow panel gets fewer, larger widgets.
const narrow=()=>innerWidth<1000;
const LAYOUT=()=>(narrow()?[
 [['net',0,0,12,10],['stats',0,10,6,7],['threat',6,10,6,7],['tk',0,17,6,7],['analytics',6,17,6,7]],
 [['tk',0,0,6,8],['threat',6,0,6,8],['net',0,8,12,10],['detect',0,18,6,6],['stats',6,18,6,6]],
 [['net',0,0,12,10],['threat',0,10,5,7],['tk',0,17,5,7],['find',5,10,7,7],['tree',5,17,7,7]],
 [['stats',0,0,12,4],['net',0,4,12,12],['analytics',0,16,7,8],['threat',7,16,5,8]]
]:[
 [['net',0,0,8,11],['stats',8,0,4,5.5],['threat',8,5.5,4,5.5],['analytics',0,11,5,6],['detect',5,11,4,6],['tk',9,11,3,6],['tree',0,17,5,7],['find',5,17,7,7]],
 [['net',0,0,8,12],['tk',8,0,4,6],['detect',8,6,4,6],['stats',0,12,6,6],['analytics',6,12,6,6],['threat',0,18,4,6],['tree',4,18,8,6]],
 [['net',0,0,7,13],['threat',7,0,5,7],['tk',7,7,5,6],['find',0,13,7,11],['tree',7,13,5,11]],
 [['stats',0,0,12,4],['net',0,4,8,11],['threat',8,4,4,11],['analytics',0,15,6,9],['detect',6,15,6,9]]
]).map(d=>({w:d.map(([id,x,y,w,h])=>({id,x:x/12,y:y/24,w:w/12,h:h/24,z:1}))}));
// sev: g serious, m medium, b low
const ALERTS=()=>[
 {id:1,sev:'g',lv:'L3',host:'prod-de',ago:647,t:['Lectura masiva de transcripciones con la cuenta svc-api','Mass read of transcripts by the svc-api account'],why:['La cuenta svc-api leyó /transcripts muy por encima de lo normal, desde el panel de administración.','The svc-api account read /transcripts far above normal, coming from the admin panel.'],rec:['Aísla prod-de y decide si es una brecha de datos personales.','Isolate prod-de and decide whether this is a personal data breach.']},
 {id:2,sev:'g',lv:'L2',host:'prod-de',ago:641,t:['Conexión saliente a un destino desconocido','Outbound connection to an unknown destination'],why:['Conexión abierta a 185.220.x:443 desde un proceso curl que lanzó la API.','Open connection to 185.220.x:443 from a curl process started by the API.'],rec:['Revisa el proceso en la consola y corta la conexión.','Check the process in the console and cut the connection.']},
 {id:3,sev:'m',lv:'L2',host:'asterisk-01',ago:96,t:['Fuerza bruta SIP en Asterisk','SIP brute force on Asterisk'],why:['Muchos intentos de registro SIP fallidos desde la misma red.','Many failed SIP registrations from the same network.'],rec:['Bloquea la red de origen y revisa las extensiones débiles.','Block the source network and review weak extensions.']},
 {id:4,sev:'m',lv:'L1',host:'prod-de',ago:640,t:['Proceso hijo inusual: api lanza curl','Unusual child process: api starts curl'],why:['La API no suele lanzar curl. Ocurre a la vez que la conexión desconocida.','The API does not normally start curl. It happened with the unknown connection.'],rec:['Únelo al caso #0001.','Join it to case #0001.']},
 {id:5,sev:'m',lv:'L1',host:'prod-de',ago:702,t:['Cambio en el panel admin fuera de horario','Admin panel change outside working hours'],why:['Una sesión cambió permisos de svc-api de madrugada.','A session changed svc-api permissions during the night.'],rec:['Confirma con el equipo si el cambio era esperado.','Ask the team whether the change was expected.']},
 {id:6,sev:'b',lv:'L1',host:'db-01',ago:34,sug:['142 intentos, todos bloqueados','142 attempts, all blocked'],t:['Múltiples accesos SSH fallidos','Repeated failed SSH logins'],why:['142 intentos fallidos, ninguno con éxito.','142 failed attempts, none succeeded.'],rec:['Se puede cerrar.','Safe to close.']},
 {id:7,sev:'b',lv:'L1',host:'app2-ie',ago:58,sug:['Escaneo externo sin respuesta','External scan, no response'],t:['Escaneo de puertos externo','External port scan'],why:['Escaneo desde internet. Solo responde el puerto 443.','Scan from the internet. Only port 443 answers.'],rec:['Se puede cerrar.','Safe to close.']},
 {id:8,sev:'b',lv:'L1',host:'db-01',ago:310,sug:['Coincide con la copia de seguridad','Matches the backup job'],t:['Pico de tráfico nocturno','Night traffic peak'],why:['El pico coincide con la hora de la copia de seguridad.','The peak matches the backup time.'],rec:['Se puede cerrar.','Safe to close.']},
 {id:9,sev:'b',lv:'L1',host:'prod-de',ago:425,sug:['Rotación de clave prevista','Planned key rotation'],t:['Cambio de clave API de Deepgram','Deepgram API key changed'],why:['Cambio registrado en el calendario del equipo.','Change listed in the team calendar.'],rec:['Se puede cerrar.','Safe to close.']}
];
// Dashboards live in their own window and can also be opened on another screen (#pantalla-1, #pantalla-2...)
const BOARDS=()=>[{id:1,w:[['net',0,0,7.5,14],['crit',7.5,0,4.5,14],['stats',0,14,6,10],['analytics',6,14,6,10]].map(([id,x,y,w,h])=>({id,x:x/12,y:y/24,w:w/12,h:h/24,z:1}))}];
const fresh=()=>({v:5,boards:BOARDS(),brd:1,full:'',netInc:1,nar:narrow(),touch:0,note:'',lang:'es',desk:0,desks:LAYOUT(),alerts:ALERTS(),sel:1,flt:'open',sug:[6,7,8,9],
 who:{L1:'me',L2:'me',L3:'me'},born:Date.now(),affected:'',dpo:'',breach:0,cap:20,spent:3.4,tested:{a1:1,a2:0},
 os:'linux',host:'prod-de',term:[],ask:0,iso:0,closing:0,reason:'',wins:[],z:1,open:{'0':1,'0.0':1,'0.0.1':1,'0.0.2':1},
 log:[[12,'VPN',['Claves del túnel de prod-de renovadas','prod-de tunnel keys renewed']],[34,'db-01',['142 accesos SSH bloqueados','142 SSH logins blocked']],[647,'prod-de',['Alerta grave: lectura masiva de transcripciones','Serious alert: mass read of transcripts']]]});
const HOURS=[21,18,16,24,19,15,17,22,26,31,28,25,29,64,81,47,33,27,24,30,26,22,28,19];
const PEOPLE={me:['Tú','You'],marta:['Marta (compañera)','Marta (colleague)'],a1:['Agente IA de L1','L1 AI agent'],a2:['Agente IA de L2','L2 AI agent']};
const LEVELS={L1:['Triaje: ¿es real o ruido?','Triage: real or noise?'],L2:['Investigación: qué pasó','Investigation: what happened'],L3:['Decisión final y respuesta','Final decision and response']};
const SEV={g:['Grave','Serious'],m:['Media','Medium'],b:['Baja','Low']};
const HOSTS=[['prod-de','Hetzner · DE',3],['asterisk-01','Hetzner · DE',2],['db-01','Hetzner · DE',8],['app2-ie','AWS · IE',5]];
const TREE=[{n:['App principal · DE','Main app · DE'],c:[
  {n:'prod-de',x:1,c:[{n:['Procesos','Processes'],x:1,c:[{n:'nginx'},{n:'api'},{n:'curl ← api',x:1}]},{n:['Red','Network'],x:1,c:[{n:':443 HTTPS'},{n:':22 SSH'},{n:'185.220.x:443',x:1}]},{n:['Discos','Drives'],x:1,c:[{n:'/transcripts',x:1},{n:'/etc'},{n:'/var/log'}]}]},
  {n:'asterisk-01',x:1,c:[{n:'asterisk'},{n:':5060 SIP',x:1}]},{n:'db-01',c:[{n:'postgres'},{n:'backups'}]}]},
 {n:['App 2 · IE','App 2 · IE'],c:[{n:'app2-ie',c:[{n:'node'},{n:':443 HTTPS'}]}]}];
const INSTALL={linux:'curl -s https://get.ontagio.io/agent.sh | sudo bash -s -- --token=TU-TOKEN --tenant=ximeron',docker:'docker run -d --name ontagio-agent -e TOKEN=TU-TOKEN -e TENANT=ximeron ontagio/agent:latest',windows:'iwr https://get.ontagio.io/agent.ps1 -UseB | iex   # --token TU-TOKEN --tenant ximeron'};
const P={alerts:'M12 4a5 5 0 0 0-5 5v4l-2 3h14l-2-3V9a5 5 0 0 0-5-5zM10 19a2 2 0 0 0 4 0',tickets:'M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v5h-4z',incidents:'M12 3l8 3v6c0 4.5-3.3 7.600-8 9-4.700-1.400-8-4.500-8-9V6zM12 8v4.500M12 16v.1',hosts:'M4 5h16v6H4zM4 13h16v6H4zM7.500 8h.1M7.500 16h.1M12 8h5M12 16h5',vpn:'M8 11V8a4 4 0 0 1 8 0v3M5 11h14v9H5zM12 14.500v2',console:'M4 5h16v14H4zM7.500 9.500l3 2.500-3 2.500M12.500 15H16',ai:'M12 3v3M7 6h10a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zM9.500 10.500v1.500M14.500 10.500v1.500M8 20.500h8M2.500 10v3M21.500 10v3',guide:'M12 6.500C10 5 7 4.500 4 5v13c3-.5 6 0 8 1.500 2-1.500 5-2 8-1.500V5c-3-.5-6 0-8 1.500zM12 6.500v13',settings:'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',search:'M10.500 4a6.500 6.500 0 1 0 0 13 6.500 6.500 0 0 0 0-13zM15.500 15.500L20 20',x:'M5 5l14 14M19 5L5 19',min:'M5 12h14',max:'M5 5h14v14H5z',rest:'M8 8V4h12v12h-4M4 8h12v12H4z',net:'M12 12L5 6M12 12l7-5M12 12l-5 7M12 12l6 5M12 9.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5M5 4.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3M19 5.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3M7 17.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3M18 15.500a1.500 1.500 0 1 0 0 3 1.500 1.500 0 0 0 0-3',out:'M10 5H5v14h14v-5M14 4h6v6M20 4l-9 9',down:'M12 4v11M7.500 11L12 15.500 16.500 11M5 20h14',mode:'M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z',home:'M4 11l8-7 8 7M6 9.500V20h12V9.500M10 20v-6h4v6',pin:'M9 4h6l-1 6 3 3H7l3-3zM12 13v7',plus:'M12 5v14M5 12h14',chev:'M9 6l6 6-6 6',lock:'M8 11V8a4 4 0 0 1 8 0v3M5 11h14v9H5z',chart:'M4 20h16M7 20v-7M12 20V6M17 20v-10',check:'M5 12.500l4.500 4.500L19 7.500',clock:'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8v4.500l3 2',file:'M6 3h8l4 4v14H6zM9 12h6M9 16h6',undo:'M4.500 12a7.500 7.500 0 1 0 2.500-5.600M4.500 4.500v4h4',globe:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18',plan:'M4 7h16v11H4zM4 11h16'};
P.dash=P.mode;
const ic=n=>`<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${P[n]}"/></svg>`;
const tile=(n,c='')=>`<span class="tile ${c}">${ic(n)}</span>`;
