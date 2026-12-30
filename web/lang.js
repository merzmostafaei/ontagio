// The language of all pages: English only. Texts are written L('español', 'english'); the Spanish ones are kept in the code, and no page shows them.
export const lang = 'en';
export const L = (es, en) => lang === 'en' ? en : es;
