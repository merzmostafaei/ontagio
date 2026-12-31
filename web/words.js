// Words that the customer's console and the staff app share: [Spanish, English, style].
export const RULE = {
  ssh_bruteforce: ['Fuerza bruta SSH', 'SSH brute force'], sip_bruteforce: ['Fuerza bruta SIP en Asterisk', 'SIP brute force on Asterisk'],
  signin_refused: ['Muchos inicios de sesión rechazados', 'Many refused sign-ins'], ssh_success_after_failures: ['Entrada por SSH tras varios fallos', 'SSH sign-in after several failures'],
  service_errors: ['Errores repetidos del servicio', 'Repeated service errors'], failed_starts: ['Máquinas que no arrancan', 'Machines that fail to start'],
  service_down: ['Servicio caído', 'Service down'], new_port: ['Nuevo puerto abierto', 'New open port'], disk_high: ['Disco casi lleno', 'Disk almost full'], agent_silent: ['Agente sin señal', 'Silent agent'], backup_missing: ['Falta la copia de seguridad', 'The backup is missing'],
  file_changed: ['Archivo del sistema cambiado', 'System file changed'], malware_suspected: ['Posible programa malicioso', 'Possible malicious program'],
  signin_denied: ['Alguien conoce una contraseña de Ontagio', 'Somebody knows an Ontagio password'], second_factor_guessing: ['Alguien prueba códigos con una contraseña correcta', 'Somebody with the right password is guessing codes'],
};
export const KIND = {
  'ssh.failed': ['SSH: intento fallido', 'SSH: failed attempt'], 'ssh.accepted': ['SSH: entrada', 'SSH: sign-in'], 'sip.failed': ['SIP: registro rechazado', 'SIP: refused registration'],
  'signin.refused': ['Inicio de sesión rechazado', 'Refused sign-in'], 'session.start': ['Sesión iniciada', 'Session started'], 'session.end': ['Sesión terminada', 'Session ended'],
  'service.error': ['Error del servicio', 'Service error'], 'service.failed_start': ['Fallo al arrancar', 'Failed start'], 'service.down': ['Servicio caído', 'Service down'],
  'service.up': ['Servicio recuperado', 'Service back'], 'port.new': ['Nuevo puerto abierto', 'New open port'], 'disk.high': ['Disco casi lleno', 'Disk almost full'],
  'file.changed': ['Archivo del sistema cambiado', 'System file changed'], 'malware.suspected': ['Posible programa malicioso', 'Possible malicious program'], 'test.event': ['Prueba (inofensiva)', 'Test (harmless)'], 'service.sends': ['El programa dice qué puede avisar', 'The program says what it can report'], 'service.event': ['Aviso del propio servicio', 'Report from the service itself'],
};
// The names of the other rules and events, the checklist and all explanations are in watch.json, which the server reads too.
export let WATCH = {groups: [], events: {}, reasons: {}, rules: []};
export async function loadWatch() {
  const r = await fetch('/static/watch.json');
  if (!r.ok) throw Error('offline');
  WATCH = await r.json();
  for (const x of WATCH.rules) if (x.name) RULE[x.id] = x.name;
  for (const [t, e] of Object.entries(WATCH.events)) KIND[t] ||= e.name;
}
export const SEV = {low: ['bajo', 'low', 's-b'], medium: ['medio', 'medium', 's-m'], high: ['alto', 'high', 's-a'], critical: ['crítico', 'critical', 's-c']};
export const VERDICT = {risk: ['riesgo', 'risk', 'risk'], breach: ['brecha · AEPD', 'breach · AEPD', 'breach'], false_positive: ['falso positivo', 'false positive', 'fp'], resolved: ['resuelto', 'resolved', 'fp'], recovered: ['recuperado', 'recovered', 'fp'], quiet: ['sin novedades 24 h', 'quiet for 24 h', 'fp']};
export const AGENT = {active: ['activo', 'active', 'badge-ok'], silent: ['sin señal', 'silent', 'badge-warn'], waiting: ['esperando', 'waiting', '']};
export const CASE = {open: ['en curso', 'in progress', 'badge-warn'], approved: ['aprobado, sin notificar', 'approved, not notified', 'badge-warn'], notified: ['notificado', 'notified', 'badge-ok'], dismissed: ['no se notifica', 'not notifiable', '']};
export const FIELD = {
  nature: ['Naturaleza de la violación', 'Nature of the breach'], data_types: ['Categorías de datos', 'Categories of data'], subjects: ['Nº aproximado de interesados', 'Approximate number of people'],
  records: ['Nº aproximado de registros', 'Approximate number of records'], consequences: ['Posibles consecuencias', 'Likely consequences'], measures: ['Medidas adoptadas o propuestas', 'Measures taken or proposed'], dpo: ['Contacto DPO', 'DPO contact'],
};
