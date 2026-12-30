// The language of all pages: English only. Texts are written L('español', 'english'); the Spanish ones are kept in the code, and no page shows them.
// The one exception is the PDF of a breach case: the AEPD is a Spanish authority, so it is in Spanish unless a person chooses English. The texts that agents prepare for it are in Spanish too (runner.py).
export const lang = 'en';
export const textsIn = code => (es, en) => code === 'en' ? en : es;
export const L = textsIn(lang);
