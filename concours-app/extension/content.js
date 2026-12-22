/*
 * content.js — script de contenu injecté À LA DEMANDE (chrome.scripting + activeTab).
 *
 * Il expose `window.__concoursPrefill(profil)` qui :
 *   - remplit les champs reconnus (compatible React/Vue : setter natif + événements) ;
 *   - coche UNIQUEMENT la case/radio de civilité correspondant au profil ;
 *   - ne coche JAMAIS une case de consentement / CGU / newsletter (surlignage rouge) ;
 *   - ne clique JAMAIS sur « envoyer » et ne touche pas aux CAPTCHA (simple signalement) ;
 *   - surligne les champs remplis (vert) et les champs non reconnus (orange).
 *
 * Dépend de fieldmatch.js (chargé juste avant, même monde isolé).
 */
(function () {
  'use strict';
  if (window.__concoursPrefillInstalled) return;
  window.__concoursPrefillInstalled = true;

  const FM = window.FieldMatch;
  const STYLE_ID = '__concours-tracker-style';
  const ATTR = 'data-concours-etat';

  /* ---------------- Utilitaires DOM ---------------- */

  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = `
      [${ATTR}="rempli"]{outline:2px solid #16a34a !important;outline-offset:1px !important;background-color:rgba(22,163,74,.12) !important}
      [${ATTR}="inconnu"]{outline:2px dashed #f59e0b !important;outline-offset:1px !important}
      [${ATTR}="consentement"]{outline:3px solid #dc2626 !important;outline-offset:2px !important;background-color:rgba(220,38,38,.12) !important}`;
    (document.head || document.documentElement).appendChild(st);
  }

  /** Tous les champs, y compris dans les shadow DOM ouverts. */
  function collectControls(rootNode, out) {
    out = out || [];
    rootNode.querySelectorAll('input,select,textarea').forEach((el) => out.push(el));
    rootNode.querySelectorAll('*').forEach((el) => {
      if (el.shadowRoot) collectControls(el.shadowRoot, out);
    });
    return out;
  }

  function rectVisible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) return false;
    // champs « pot de miel » repoussés hors écran
    if (r.right < 0 || r.bottom < 0) return false;
    return true;
  }

  function labelElements(el) {
    const out = [];
    if (el.labels) el.labels.forEach((l) => out.push(l));
    return out;
  }

  /** Les cases/radios stylées sont souvent invisibles : on accepte si leur label est visible. */
  function isVisible(el) {
    if (rectVisible(el)) return true;
    const t = (el.type || '').toLowerCase();
    if (t === 'checkbox' || t === 'radio') {
      return labelElements(el).some(rectVisible) || (el.parentElement && rectVisible(el.parentElement));
    }
    return false;
  }

  function textOf(node) {
    return node ? (node.textContent || '').replace(/\s+/g, ' ').trim() : '';
  }

  function labelText(el) {
    const parts = labelElements(el).map(textOf);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      lb.split(/\s+/).forEach((id) => {
        const n = el.getRootNode().getElementById ? el.getRootNode().getElementById(id) : document.getElementById(id);
        if (n) parts.push(textOf(n));
      });
    }
    if (!parts.length) {
      // repli : texte du parent direct ou de l'élément précédent (formulaires sans <label for>)
      const prev = el.previousElementSibling;
      if (prev && textOf(prev).length < 80) parts.push(textOf(prev));
      else if (el.parentElement) {
        const own = Array.from(el.parentElement.childNodes)
          .filter((n) => n.nodeType === 3).map((n) => n.textContent).join(' ').replace(/\s+/g, ' ').trim();
        if (own && own.length < 120) parts.push(own);
      }
    }
    return parts.join(' ').trim();
  }

  /** Contexte (légende de fieldset ou parents courts) pour les champs jour/mois/année. */
  function contextText(el) {
    const fs = el.closest && el.closest('fieldset');
    if (fs) {
      const lg = fs.querySelector('legend');
      if (lg) return textOf(lg);
    }
    let node = el.parentElement;
    for (let i = 0; i < 3 && node; i++, node = node.parentElement) {
      const t = textOf(node);
      if (t.length && t.length < 160) return t;
    }
    return '';
  }

  function kindOf(el) {
    const tag = el.tagName.toLowerCase();
    if (tag === 'select') return 'select';
    if (tag === 'textarea') return 'textarea';
    const t = (el.type || 'text').toLowerCase();
    if (t === 'radio') return 'radio';
    if (t === 'checkbox') return 'checkbox';
    return 'text';
  }

  function describe(el) {
    return {
      tag: el.tagName.toLowerCase(),
      type: el.type || '',
      kind: kindOf(el),
      autocomplete: el.getAttribute('autocomplete') || '',
      name: el.getAttribute('name') || '',
      id: el.id || '',
      placeholder: el.getAttribute('placeholder') || '',
      ariaLabel: el.getAttribute('aria-label') || '',
      title: el.getAttribute('title') || '',
      label: labelText(el),
      context: contextText(el),
      value: el.tagName === 'SELECT' ? '' : (el.getAttribute('value') || ''),
    };
  }

  /** Élément à surligner (le label pour une case masquée). */
  function highlightTarget(el) {
    const t = (el.type || '').toLowerCase();
    if ((t === 'checkbox' || t === 'radio') && !rectVisible(el)) {
      return labelElements(el).find(rectVisible) || el.parentElement || el;
    }
    return el;
  }

  function mark(el, etat, titre) {
    const target = highlightTarget(el);
    target.setAttribute(ATTR, etat);
    if (titre) target.setAttribute('title', titre);
  }

  /* ---------------- Remplissage compatible frameworks ---------------- */

  /**
   * Écrit la valeur via le setter NATIF du prototype : React/Vue surveillent la
   * propriété `value` de l'instance ; passer par le prototype évite que leur
   * « value tracker » ignore le changement.
   */
  function setNativeValue(el, value) {
    const tag = el.tagName;
    const proto = tag === 'TEXTAREA' ? HTMLTextAreaElement.prototype
      : tag === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, 'value');
    if (desc && desc.set) desc.set.call(el, value);
    else el.value = value;
  }

  function fireEvents(el, value) {
    let inputEv;
    try {
      inputEv = new InputEvent('input', { bubbles: true, composed: true, inputType: 'insertText', data: String(value) });
    } catch (e) {
      inputEv = new Event('input', { bubbles: true, composed: true });
    }
    el.dispatchEvent(inputEv);
    el.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
  }

  function fillText(el, value) {
    setNativeValue(el, value);
    fireEvents(el, value);
  }

  function fillSelect(el, index) {
    const opt = el.options[index];
    opt.selected = true;
    setNativeValue(el, opt.value);
    fireEvents(el, opt.value);
  }

  /* ---------------- Détection CAPTCHA (signalement seulement) ---------------- */

  function detectCaptcha() {
    return !!document.querySelector(
      'iframe[src*="recaptcha"],iframe[src*="hcaptcha"],iframe[src*="turnstile"],.g-recaptcha,.h-captcha,.cf-turnstile,[data-sitekey]'
    );
  }

  /* ---------------- Point d'entrée ---------------- */

  window.__concoursPrefill = function (profile) {
    injectStyle();
    const res = {
      frameUrl: location.href,
      filled: [], // {key, label}
      alreadyFilled: 0,
      unknown: 0,
      consent: [], // {category, label}
      missing: [], // clés reconnues mais absentes du profil
      civiliteNotChecked: false,
      captcha: detectCaptcha(),
      controls: 0,
    };
    const missing = new Set();
    const civRaw = FM.profileValue(profile, 'civilite');
    let civDone = false;
    let civSeen = false;

    const controls = collectControls(document).filter((el) => !el.disabled && !el.readOnly && isVisible(el));
    res.controls = controls.length;

    for (const el of controls) {
      const d = describe(el);
      const kind = d.kind;
      const type = (el.type || '').toLowerCase();
      if (kind !== 'select' && kind !== 'textarea' && FM.SKIP_TYPES.includes(type)) continue;

      /* --- cases à cocher / radios --- */
      if (kind === 'checkbox' || kind === 'radio') {
        const cls = FM.classifyField(d);
        if (cls && cls.key === 'civilite') {
          civSeen = true;
          if (civRaw == null) { missing.add('civilite'); continue; }
          if (FM.civiliteOptionMatches(d, civRaw)) {
            if (!el.checked) el.click(); // click natif : déclenche change + frameworks
            mark(el, 'rempli', 'Civilité préremplie');
            civDone = true;
            res.filled.push({ key: 'civilite', label: d.label || d.value });
          }
          continue;
        }
        const cat = FM.consentCategory(d);
        if (cat || kind === 'checkbox') {
          // JAMAIS coché automatiquement : on signale à l'utilisateur.
          mark(el, 'consentement', 'À vous de décider : case non cochée par Concours Tracker');
          res.consent.push({ category: cat || 'autre', label: d.label || d.name });
        }
        continue;
      }

      /* --- champs texte / select / textarea --- */
      const cls = FM.classifyField(d);
      if (!cls) {
        // champ vide non reconnu -> orange (on ignore les selects à choix multiples techniques)
        if (kind === 'select' ? el.selectedIndex <= 0 : (el.value || '') === '') {
          mark(el, 'inconnu', 'Champ non reconnu : à remplir vous-même');
          res.unknown++;
        }
        continue;
      }

      if (kind === 'select') {
        const raw = FM.profileValue(profile, cls.key);
        if (raw == null) { missing.add(cls.key); continue; }
        const opts = Array.from(el.options).map((o) => ({ value: o.value, text: o.text }));
        const idx = FM.chooseOption(opts, cls.key, raw);
        if (idx < 0) { mark(el, 'inconnu', 'Option non trouvée : à choisir vous-même'); res.unknown++; continue; }
        if (el.selectedIndex === idx) { res.alreadyFilled++; mark(el, 'rempli'); continue; }
        if (el.selectedIndex > 0 && el.value !== '') { res.alreadyFilled++; continue; } // choix déjà fait : on ne l'écrase pas
        fillSelect(el, idx);
        mark(el, 'rempli', 'Prérempli par Concours Tracker');
        res.filled.push({ key: cls.key, label: d.label || d.name || d.id });
        continue;
      }

      // texte
      const value = FM.valueForField(profile, cls.key, { type: el.type, placeholder: d.placeholder });
      if (value == null) { missing.add(cls.key); continue; }
      if ((el.value || '').trim() !== '') { res.alreadyFilled++; continue; } // ne jamais écraser la saisie existante
      fillText(el, value);
      mark(el, 'rempli', 'Prérempli par Concours Tracker');
      res.filled.push({ key: cls.key, label: d.label || d.placeholder || d.name || d.id });
    }

    // Cases de civilité présentes mais aucune cochée (options non reconnues).
    if (civRaw != null && civSeen && !civDone) res.civiliteNotChecked = true;
    res.missing = Array.from(missing);
    return res;
  };

  /** Retire tous les surlignages (utile au débogage / bouton futur). */
  window.__concoursClear = function () {
    document.querySelectorAll(`[${ATTR}]`).forEach((n) => n.removeAttribute(ATTR));
    const st = document.getElementById(STYLE_ID);
    if (st) st.remove();
  };
})();
