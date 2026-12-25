// Connecting the customer's own AI.
export default ({L}) => ({cards: {
  guia: () => `<div class="card" style="margin-top:14px"><h3>${L('Conecta tu IA (MCP)', 'Connect your AI (MCP)')} <span class="pill2">${L('aún no disponible', 'not available yet')}</span></h3><p class="cap">${L('Tu IA podrá leer el estado y los casos, y preparar borradores. Las decisiones seguirán siendo tuyas.', 'Your AI will be able to read the state and the cases, and prepare drafts. The decisions stay yours.')}</p></div>`,
}});
