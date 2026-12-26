// The first page of a visitor who is not signed in: the globe and one button to the sign-in, which stays as it was. It is public,
// so it shows nothing of anybody: the outlines of the countries, and a few moving lines as decoration, without names or numbers.
import {createScene} from '../scene.js';

export function createLanding({L, lang, onEnter}) {
  const el = document.getElementById('landing');
  let scene = null, built = false;
  function build() {
    built = true;
    el.innerHTML = `<div class="landview"><canvas aria-hidden="true"></canvas><div class="labels" aria-hidden="true"></div></div>
      <header><div class="logo"><span class="m">O</span>Ontagio</div><div class="seg langseg"><button type="button" data-l="es">ES</button><button type="button" data-l="en">EN</button></div></header>
      <div class="landzoom"><button type="button">+</button><button type="button">−</button></div>
      <div class="landgo"><h1></h1><button type="button" class="btn" id="enter"></button><p></p></div>`;
    scene = createScene(el.querySelector('.landview'));
    scene?.decorate();
    el.querySelector('#enter').addEventListener('click', () => { hide(); onEnter(); });
    el.querySelectorAll('.landzoom button').forEach((b, i) => b.addEventListener('click', () => scene?.zoom(i ? 1.22 : .82)));
  }
  function draw() {
    if (el.hidden) return;
    el.querySelector('h1').textContent = L('Seguridad y cumplimiento para productos con IA', 'Security and compliance for products with AI');
    el.querySelector('#enter').textContent = L('Entrar', 'Sign in');
    el.querySelector('.landgo p').textContent = scene ? L('Arrastra para girar. Acerca con + y −, la rueda o dos dedos.', 'Drag to turn. Zoom with + and −, the wheel or two fingers.') : '';
    el.querySelector('.landzoom').hidden = !scene;
    const [plus, minus] = el.querySelectorAll('.landzoom button');
    plus.setAttribute('aria-label', L('Acercar', 'Zoom in')); minus.setAttribute('aria-label', L('Alejar', 'Zoom out'));
    el.querySelectorAll('[data-l]').forEach(b => { b.classList.toggle('on', b.dataset.l === lang()); b.setAttribute('aria-pressed', b.dataset.l === lang()); });
  }
  function hide() { if (el.hidden) return; el.hidden = true; scene?.run(false); }
  return {
    show() { if (!built) build(); el.hidden = false; draw(); scene?.run(true); el.querySelector('#enter').focus(); },
    hide, draw, shown: () => !el.hidden,
  };
}
