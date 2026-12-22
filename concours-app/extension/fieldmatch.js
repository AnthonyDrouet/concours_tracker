/*
 * fieldmatch.js — logique PURE de détection des champs de formulaire (FR/EN).
 *
 * Aucune dépendance au DOM : le script de contenu (content.js) construit un
 * « descripteur » pour chaque champ, et ce module décide à quelle clé du profil
 * il correspond. Cela permet de tester la logique avec `node --test`.
 *
 * Chargé de deux façons :
 *   - dans la page (script de contenu) : expose `self.FieldMatch` ;
 *   - sous node : `require('./fieldmatch.js')`.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.FieldMatch = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  /* ------------------------------------------------------------------ */
  /* Normalisation                                                       */
  /* ------------------------------------------------------------------ */

  /** Normalise : camelCase éclaté, accents retirés, minuscules, ponctuation -> espaces. */
  function normalize(s) {
    return String(s == null ? '' : s)
      .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, ' ')
      .trim();
  }

  function tokens(s) {
    const n = normalize(s);
    return n ? n.split(' ') : [];
  }

  /** Vrai si la séquence `phrase` (tokens) apparaît de façon contiguë dans `toks`. */
  function hasSequence(toks, phraseToks) {
    if (!phraseToks.length || phraseToks.length > toks.length) return false;
    for (let i = 0; i + phraseToks.length <= toks.length; i++) {
      let ok = true;
      for (let j = 0; j < phraseToks.length; j++) {
        if (toks[i + j] !== phraseToks[j]) { ok = false; break; }
      }
      if (ok) return true;
    }
    return false;
  }

  /**
   * Une expression correspond si ses tokens sont contigus dans le texte, ou
   * (expressions >= 5 caractères) si elle est contenue dans le texte « collé »
   * (ex. « firstname », « codepostal », « address2 »). Les formes courtes
   * (cp, tel, nom…) exigent un token entier pour éviter les faux positifs.
   */
  function phraseMatches(toks, phrase) {
    const pt = tokens(phrase);
    if (hasSequence(toks, pt)) return true;
    const compact = pt.join('');
    return compact.length >= 5 && toks.join('').includes(compact);
  }

  /* ------------------------------------------------------------------ */
  /* Règles de détection                                                 */
  /* ------------------------------------------------------------------ */

  /** Clés de profil connues (SPEC) + dérivées. */
  const KEYS = [
    'civilite', 'prenom', 'nom', 'nom_complet', 'email', 'telephone', 'adresse',
    'complement', 'code_postal', 'ville', 'pays', 'date_naissance',
    'date_naissance_jour', 'date_naissance_mois', 'date_naissance_annee',
  ];

  /**
   * `phrases` : expressions fortes. `weak` : expressions faibles (score réduit,
   * souvent limitées à certains types de champs via `weakKinds`).
   * `not` : expressions qui annulent la règle si elles figurent dans la même source.
   */
  const RULES = [
    {
      key: 'email',
      phrases: ['email', 'e mail', 'mail', 'courriel', 'adresse mail', 'adresse email', 'adresse electronique'],
      not: ['sms'],
    },
    {
      key: 'telephone',
      phrases: ['telephone', 'tel', 'phone', 'mobile', 'portable', 'gsm', 'cellphone', 'cell', 'numero de telephone', 'phone number', 'tel mobile'],
      not: ['fax', 'indicatif', 'prefix', 'prefixe', 'country code', 'dial'],
    },
    {
      key: 'prenom',
      phrases: ['prenom', 'prenoms', 'first name', 'firstname', 'given name', 'forename', 'fname'],
      not: ['utilisateur', 'username', 'pseudo'],
    },
    {
      key: 'nom_complet',
      phrases: ['nom complet', 'full name', 'fullname', 'nom et prenom', 'nom prenom', 'prenom et nom', 'prenom nom', 'your name', 'votre nom et prenom', 'name'],
      not: ['company', 'societe', 'entreprise', 'user', 'username', 'utilisateur', 'pseudo', 'login', 'business',
        'organisation', 'file', 'fichier', 'product', 'produit', 'city', 'ville', 'street', 'rue', 'team', 'display',
        'first', 'last', 'family', 'given', 'sur', 'nick', 'nickname', 'cardholder', 'card', 'carte', 'bank', 'banque',
        'boutique', 'magasin', 'store', 'shop', 'enseigne', 'country', 'pays'],
      // « name » seul = nom complet, mais « nom » seul = nom de famille (règle suivante).
    },
    {
      key: 'nom',
      phrases: ['nom', 'nom de famille', 'nom famille', 'last name', 'lastname', 'family name', 'surname', 'lname', 'nom patronymique', 'nom d usage'],
      not: ['prenom', 'prenoms', 'first', 'given', 'forename', 'utilisateur', 'user', 'username', 'login', 'pseudo',
        'societe', 'entreprise', 'company', 'organisation', 'rue', 'voie', 'ville', 'city', 'pays', 'country', 'fichier',
        'file', 'banque', 'bank', 'boutique', 'magasin', 'enseigne', 'produit', 'product', 'complet', 'full', 'mere',
        'pere', 'jeune fille', 'maiden', 'domaine', 'domain', 'carte', 'card', 'titulaire'],
    },
    {
      key: 'complement',
      phrases: ['complement', 'complement d adresse', 'adresse complementaire', 'address line 2', 'address2', 'adresse 2',
        'adresse ligne 2', 'line2', 'apt', 'appartement', 'batiment', 'building', 'etage', 'residence', 'lieu dit', 'suite'],
      not: [],
    },
    {
      key: 'adresse',
      phrases: ['adresse', 'address', 'street', 'street address', 'rue', 'voie', 'adresse postale', 'adresse de livraison',
        'address line 1', 'address1', 'adresse 1', 'adresse ligne 1', 'line1', 'numero et rue', 'numero rue', 'addr'],
      not: ['mail', 'email', 'e mail', 'courriel', 'ip', 'web', 'url', 'site', 'address line 2', 'address2', 'adresse 2',
        'adresse ligne 2', 'line2', 'complement', 'complementaire', 'electronique'],
    },
    {
      key: 'code_postal',
      phrases: ['code postal', 'postal code', 'postcode', 'zip', 'zip code', 'zipcode', 'cp', 'postal', 'codepostal', 'code post'],
      not: [],
    },
    {
      key: 'ville',
      phrases: ['ville', 'city', 'commune', 'localite', 'town', 'municipality', 'ville de residence'],
      not: ['code postal', 'zip', 'postal', 'naissance', 'birth', 'pays', 'country'],
    },
    {
      key: 'pays',
      phrases: ['pays', 'country', 'country name', 'pays de residence', 'nation'],
      not: ['code', 'phone', 'tel', 'telephone', 'indicatif', 'prefix', 'prefixe', 'dial', 'naissance', 'birth'],
    },
    {
      key: 'civilite',
      phrases: ['civilite', 'civility', 'salutation', 'honorific prefix', 'honorific', 'madame monsieur', 'monsieur madame', 'mme m', 'm mme'],
      weak: ['titre', 'title', 'gender', 'genre', 'sexe', 'sex'],
      weakKinds: ['select', 'radio'],
      not: ['job', 'poste', 'profession', 'fonction', 'livre', 'book', 'film', 'message', 'sujet', 'subject', 'article'],
    },
    {
      key: 'date_naissance',
      phrases: ['date de naissance', 'date naissance', 'naissance', 'birth date', 'birthdate', 'date of birth', 'dob', 'birthday',
        'bday', 'anniversaire', 'ne le', 'nee le', 'birth'],
      not: ['lieu', 'place', 'ville', 'city', 'pays', 'country', 'departement'],
    },
  ];

  /** Mots (jour/mois/année) pour affiner une date de naissance en sous-champs. */
  const PART_WORDS = {
    date_naissance_jour: ['jour', 'day', 'jj', 'dd'],
    date_naissance_mois: ['mois', 'month', 'mm'],
    date_naissance_annee: ['annee', 'year', 'aaaa', 'yyyy', 'an'],
  };

  /** Mots indiquant un contexte « naissance ». */
  const BIRTH_WORDS = ['naissance', 'birth', 'birthday', 'bday', 'dob', 'anniversaire', 'ne', 'nee'];

  /** Mappage des valeurs standard de l'attribut HTML `autocomplete`. */
  const AUTOCOMPLETE = {
    'given-name': 'prenom',
    'family-name': 'nom',
    'name': 'nom_complet',
    'email': 'email',
    'tel': 'telephone',
    'tel-national': 'telephone',
    'street-address': 'adresse',
    'address-line1': 'adresse',
    'address-line2': 'complement',
    'postal-code': 'code_postal',
    'address-level2': 'ville',
    'country': 'pays',
    'country-name': 'pays',
    'bday': 'date_naissance',
    'bday-day': 'date_naissance_jour',
    'bday-month': 'date_naissance_mois',
    'bday-year': 'date_naissance_annee',
    'honorific-prefix': 'civilite',
    'sex': 'civilite',
  };
  /** Valeurs d'autocomplete qui ne doivent jamais être remplies. */
  const AUTOCOMPLETE_BLOCK = ['username', 'new-password', 'current-password', 'one-time-code', 'cc-number', 'cc-name',
    'cc-exp', 'cc-csc', 'organization', 'nickname', 'additional-name', 'address-level1', 'address-level3', 'url'];

  /** Poids par source d'information. */
  const WEIGHTS = { autocomplete: 100, type: 90, name: 70, id: 65, label: 60, ariaLabel: 55, placeholder: 50, title: 40 };

  /** Types <input> jamais remplis. */
  const SKIP_TYPES = ['hidden', 'submit', 'button', 'reset', 'image', 'file', 'password', 'range', 'color', 'search'];

  /* ------------------------------------------------------------------ */
  /* Civilité                                                            */
  /* ------------------------------------------------------------------ */

  const CIV_M = ['m', 'mr', 'monsieur', 'mister', 'homme', 'male', 'h', 'man', 'sir'];
  const CIV_F = ['mme', 'madame', 'mrs', 'ms', 'femme', 'female', 'f', 'mlle', 'mademoiselle', 'miss', 'woman', 'mm'];

  /** Classe d'un texte d'option : 'M', 'Mme', ou null (inconnu/ambigu). */
  function civiliteClass(text) {
    const toks = tokens(text);
    if (!toks.length || toks.length > 3) return null;
    let m = false;
    let f = false;
    for (const t of toks) {
      if (CIV_M.includes(t)) m = true;
      else if (CIV_F.includes(t)) f = true;
      else return null; // mot étranger : on ne devine pas
    }
    if (m && !f) return 'M';
    if (f && !m) return 'Mme';
    return null;
  }

  /** Normalise la valeur du profil : 'M' | 'Mme' | null. */
  function normalizeCivilite(value) {
    return civiliteClass(value);
  }

  /* ------------------------------------------------------------------ */
  /* Consentement / cases à ne jamais cocher                             */
  /* ------------------------------------------------------------------ */

  const CONSENT_WORDS = [
    'cgu', 'cgv', 'conditions', 'reglement', 'accepte', 'j accepte', 'jaccepte', 'accept', 'newsletter', 'offres',
    'partenaires', 'partners', 'consent', 'consentement', 'opt in', 'optin', 'rgpd', 'gdpr', 'privacy', 'confidentialite',
    'donnees', 'data', 'terms', 'agree', 'subscribe', 'abonne', 'abonner', 'recevoir', 'receive', 'certifie', 'majeur',
    'autorise', 'prospection', 'marketing', 'promotion', 'promotions', 'communications', 'sms', 'lu et approuve', 'approuve',
    'obligation', 'cookies', 'charte', 'politique',
  ];

  /**
   * Retourne une catégorie de consentement ('newsletter' | 'cgu' | 'autre') si le
   * descripteur (case à cocher / radio) ressemble à un consentement, sinon null.
   * Ces cases ne sont JAMAIS cochées par l'extension : seulement surlignées.
   */
  function consentCategory(desc) {
    const text = [desc.label, desc.ariaLabel, desc.name, desc.id, desc.title, desc.value]
      .filter(Boolean).join(' ');
    const toks = tokens(text);
    if (!toks.length) return null;
    const hit = CONSENT_WORDS.some((w) => phraseMatches(toks, w));
    if (!hit) return null;
    if (['newsletter', 'offres', 'partenaires', 'partners', 'subscribe', 'abonne', 'abonner', 'recevoir', 'receive', 'prospection',
      'marketing', 'promotion', 'promotions', 'communications', 'sms']
      .some((w) => phraseMatches(toks, w))) return 'newsletter';
    if (['cgu', 'cgv', 'conditions', 'reglement', 'terms', 'charte', 'politique', 'privacy', 'confidentialite', 'rgpd', 'gdpr']
      .some((w) => phraseMatches(toks, w))) return 'cgu';
    return 'autre';
  }

  /* ------------------------------------------------------------------ */
  /* Classification                                                      */
  /* ------------------------------------------------------------------ */

  /**
   * Évalue une règle sur le texte d'une source ; retourne un score (0 = aucun).
   * Plus l'expression est longue (en tokens), plus le score est élevé.
   */
  function scoreRule(rule, toks, kind) {
    if (!toks.length) return 0;
    if ((rule.not || []).some((n) => phraseMatches(toks, n))) return 0;
    let best = 0;
    for (const p of rule.phrases || []) {
      if (phraseMatches(toks, p)) best = Math.max(best, 10 * tokens(p).length);
    }
    if (rule.weak && (!rule.weakKinds || rule.weakKinds.includes(kind))) {
      for (const p of rule.weak) {
        if (phraseMatches(toks, p)) best = Math.max(best, 5 * tokens(p).length); // toujours < règle forte
      }
    }
    return best;
  }

  /** Dernière valeur reconnue d'un attribut autocomplete (ex. « section-a shipping given-name »). */
  function parseAutocomplete(ac) {
    const parts = String(ac || '').toLowerCase().split(/\s+/).filter(Boolean);
    for (let i = parts.length - 1; i >= 0; i--) {
      if (AUTOCOMPLETE_BLOCK.includes(parts[i])) return { block: true };
      if (AUTOCOMPLETE[parts[i]]) return { key: AUTOCOMPLETE[parts[i]] };
    }
    return null;
  }

  /** Affine `date_naissance` en jour/mois/année d'après les mots du descripteur. */
  function refineBirthPart(toksAll) {
    for (const [k, words] of Object.entries(PART_WORDS)) {
      if (words.some((w) => toksAll.includes(w))) return k;
    }
    return 'date_naissance';
  }

  /**
   * Classe un champ.
   * @param {object} d descripteur :
   *   { tag, type, kind, autocomplete, name, id, placeholder, ariaLabel, label, title, context, value, inputMode }
   *   `kind` : 'text' | 'textarea' | 'select' | 'radio' | 'checkbox'
   * @returns {{key:string, score:number, source:string}|null}
   */
  function classifyField(d) {
    const type = String(d.type || '').toLowerCase();
    const kind = d.kind || 'text';
    if (kind !== 'select' && kind !== 'textarea' && SKIP_TYPES.includes(type)) return null;

    const ac = parseAutocomplete(d.autocomplete);
    if (ac && ac.block) return null;
    if (ac && ac.key) {
      return { key: ac.key, score: WEIGHTS.autocomplete, source: 'autocomplete' };
    }

    const sources = {
      name: d.name, id: d.id, label: d.label, ariaLabel: d.ariaLabel, placeholder: d.placeholder, title: d.title,
    };
    const ctxToks = tokens(d.context);
    const candidates = [];

    // Type HTML explicite
    if (type === 'email') candidates.push({ key: 'email', score: WEIGHTS.type, source: 'type' });
    else if (type === 'tel') candidates.push({ key: 'telephone', score: WEIGHTS.type, source: 'type' });

    for (const [source, text] of Object.entries(sources)) {
      const toks = tokens(text);
      if (!toks.length) continue;
      for (const rule of RULES) {
        const s = scoreRule(rule, toks, kind);
        if (!s) continue;
        let key = rule.key;
        if (key === 'date_naissance') key = refineBirthPart(toks);
        candidates.push({ key, score: WEIGHTS[source] + s, source });
      }
      // jour / mois / année « nus » : acceptés seulement dans un contexte de naissance
      if (ctxToks.some((t) => BIRTH_WORDS.includes(t)) || /naissance|birth/.test(normalize(d.context))) {
        for (const [k, words] of Object.entries(PART_WORDS)) {
          if (toks.length <= 2 && words.some((w) => toks.includes(w))) {
            candidates.push({ key: k, score: WEIGHTS[source] - 5, source });
          }
        }
      }
    }

    // Case/radio dont le libellé ou la valeur est un mot de civilité (« Madame », « M. »…)
    if (kind === 'radio' || kind === 'checkbox') {
      if (civiliteClass(d.label) || civiliteClass(d.value) || civiliteClass(d.ariaLabel)) {
        candidates.push({ key: 'civilite', score: 45, source: 'label' });
      }
    }

    // Une case à cocher n'est jamais autre chose qu'une civilité ou un consentement.
    if (kind === 'checkbox' || kind === 'radio') {
      const civ = candidates.filter((c) => c.key === 'civilite');
      if (!civ.length) return null;
      civ.sort((a, b) => b.score - a.score);
      return civ[0];
    }

    // <select> : seules certaines clés ont du sens (pas de « nom » dans une liste).
    if (kind === 'select') {
      const okKeys = ['civilite', 'pays', 'date_naissance_jour', 'date_naissance_mois', 'date_naissance_annee', 'ville', 'code_postal'];
      const filtered = candidates.filter((c) => okKeys.includes(c.key));
      if (!filtered.length) return null;
      filtered.sort((a, b) => b.score - a.score);
      return filtered[0];
    }

    if (!candidates.length) return null;
    candidates.sort((a, b) => b.score - a.score);
    return candidates[0];
  }

  /* ------------------------------------------------------------------ */
  /* Valeurs                                                             */
  /* ------------------------------------------------------------------ */

  /** Analyse une date de naissance : AAAA-MM-JJ, JJ/MM/AAAA, JJ-MM-AAAA, JJ.MM.AAAA, AAAA/MM/JJ. */
  function parseBirthDate(s) {
    const str = String(s || '').trim();
    let m = str.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ].*)?$/);
    let y; let mo; let d;
    if (m) { y = +m[1]; mo = +m[2]; d = +m[3]; }
    else {
      m = str.match(/^(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})$/);
      if (!m) return null;
      d = +m[1]; mo = +m[2]; y = +m[3];
    }
    if (mo < 1 || mo > 12 || d < 1 || d > 31 || y < 1900 || y > 2100) return null;
    const dt = new Date(Date.UTC(y, mo - 1, d));
    if (dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) return null; // 31/02 etc.
    return { y, m: mo, d };
  }

  const pad2 = (n) => String(n).padStart(2, '0');

  /**
   * Formate une date de naissance pour un champ.
   * @param {{y,m,d}} parts
   * @param {{type?:string, placeholder?:string}} hints
   */
  function formatBirthDate(parts, hints) {
    const h = hints || {};
    if (String(h.type || '').toLowerCase() === 'date') return `${parts.y}-${pad2(parts.m)}-${pad2(parts.d)}`;
    const ph = String(h.placeholder || '').toLowerCase();
    const found = ph.match(/jj|dd|mm|aaaa|yyyy|aa|yy/g) || [];
    let order = ['d', 'm', 'y'];
    let yearLen = 4;
    if (found.length === 3) {
      order = found.map((t) => (t === 'jj' || t === 'dd' ? 'd' : t === 'mm' ? 'm' : 'y'));
      const yTok = found.find((t) => ['aaaa', 'yyyy', 'aa', 'yy'].includes(t));
      yearLen = yTok && yTok.length === 2 ? 2 : 4;
      if (new Set(order).size !== 3) { order = ['d', 'm', 'y']; yearLen = 4; }
    }
    const sepMatch = ph.match(/[/\-.]/);
    const sep = sepMatch ? sepMatch[0] : '/';
    const val = { d: pad2(parts.d), m: pad2(parts.m), y: yearLen === 2 ? String(parts.y).slice(-2) : String(parts.y) };
    return order.map((k) => val[k]).join(sep);
  }

  /** Valeur de profil pour une clé donnée (null si absente/vide). */
  function profileValue(profile, key) {
    const p = profile || {};
    const get = (...ks) => {
      for (const k of ks) {
        const v = p[k];
        if (v != null && String(v).trim() !== '') return String(v).trim();
      }
      return null;
    };
    switch (key) {
      case 'nom_complet': {
        const pr = get('prenom'); const n = get('nom');
        return pr && n ? `${pr} ${n}` : (pr || n);
      }
      case 'code_postal': return get('code_postal', 'cp', 'codepostal');
      case 'telephone': return get('telephone', 'tel', 'phone');
      case 'date_naissance':
      case 'date_naissance_jour':
      case 'date_naissance_mois':
      case 'date_naissance_annee': {
        const raw = get('date_naissance', 'naissance');
        return raw && parseBirthDate(raw) ? raw : null;
      }
      case 'civilite': {
        const raw = get('civilite');
        return raw && normalizeCivilite(raw) ? raw : null;
      }
      default: return get(key);
    }
  }

  /** Valeur finale à écrire dans un champ texte (formatage de la date compris). */
  function valueForField(profile, key, hints) {
    const raw = profileValue(profile, key);
    if (raw == null) return null;
    if (key === 'date_naissance') return formatBirthDate(parseBirthDate(raw), hints);
    if (key === 'date_naissance_jour') return pad2(parseBirthDate(raw).d);
    if (key === 'date_naissance_mois') return pad2(parseBirthDate(raw).m);
    if (key === 'date_naissance_annee') return String(parseBirthDate(raw).y);
    if (key === 'civilite') return raw;
    return raw;
  }

  /* ------------------------------------------------------------------ */
  /* Choix d'une option (select / radios)                                */
  /* ------------------------------------------------------------------ */

  const COUNTRY_GROUPS = [
    ['france', 'fr', 'fra', 'republique francaise', 'france metropolitaine'],
    ['belgique', 'belgium', 'be', 'bel'],
    ['suisse', 'switzerland', 'ch', 'che', 'schweiz'],
    ['luxembourg', 'lu', 'lux'],
    ['canada', 'ca', 'can'],
    ['allemagne', 'germany', 'de', 'deu', 'deutschland'],
    ['espagne', 'spain', 'es', 'esp'],
    ['italie', 'italy', 'it', 'ita'],
    ['royaume uni', 'united kingdom', 'uk', 'gb', 'gbr', 'great britain'],
    ['etats unis', 'united states', 'usa', 'us', 'etats unis d amerique', 'united states of america'],
    ['portugal', 'pt', 'prt'],
    ['pays bas', 'netherlands', 'nl', 'nld', 'hollande'],
  ];

  function countryAliases(text) {
    const n = normalize(text);
    return COUNTRY_GROUPS.find((g) => g.includes(n)) || [n];
  }

  const MONTHS = [
    ['janvier', 'january', 'jan', 'janv'], ['fevrier', 'february', 'feb', 'fev', 'fevr'], ['mars', 'march', 'mar'],
    ['avril', 'april', 'apr', 'avr'], ['mai', 'may'], ['juin', 'june', 'jun'], ['juillet', 'july', 'jul', 'juil'],
    ['aout', 'august', 'aug'], ['septembre', 'september', 'sep', 'sept'], ['octobre', 'october', 'oct'],
    ['novembre', 'november', 'nov'], ['decembre', 'december', 'dec'],
  ];

  /**
   * Choisit l'index de l'option adaptée.
   * @param {{value:string,text:string}[]} options
   * @param {string} key clé de profil
   * @param {string} rawValue valeur du profil (brute)
   * @returns {number} index, ou -1
   */
  function chooseOption(options, key, rawValue) {
    if (!options || !options.length || rawValue == null) return -1;
    const isReal = (o) => String(o.value).trim() !== '' || normalize(o.text) !== '';
    switch (key) {
      case 'civilite': {
        const want = normalizeCivilite(rawValue);
        if (!want) return -1;
        // Priorité à une correspondance exacte (Mlle -> Mlle si présent), sinon la classe.
        const exact = normalize(rawValue);
        let i = options.findIndex((o) => normalize(o.text) === exact || normalize(o.value) === exact);
        if (i >= 0 && civiliteClass(options[i].text || options[i].value) === want) return i;
        i = options.findIndex((o) => civiliteClass(o.text) === want);
        if (i >= 0) return i;
        return options.findIndex((o) => civiliteClass(o.value) === want);
      }
      case 'pays': {
        const group = countryAliases(rawValue);
        let i = options.findIndex((o) => isReal(o) && group.includes(normalize(o.text)));
        if (i >= 0) return i;
        return options.findIndex((o) => isReal(o) && String(o.value).trim() !== '' && group.includes(normalize(o.value)));
      }
      case 'date_naissance_jour':
      case 'date_naissance_mois':
      case 'date_naissance_annee': {
        const p = parseBirthDate(rawValue);
        if (!p) return -1;
        const target = key.endsWith('jour') ? p.d : key.endsWith('mois') ? p.m : p.y;
        const num = (s) => (/^\s*\d{1,4}\s*$/.test(String(s)) ? parseInt(s, 10) : NaN);
        let i = options.findIndex((o) => num(o.value) === target || num(o.text) === target);
        if (i >= 0) return i;
        if (key.endsWith('mois')) {
          const names = MONTHS[p.m - 1];
          i = options.findIndex((o) => names.includes(normalize(o.text)) || names.includes(normalize(o.value)));
        }
        return i;
      }
      default: {
        const want = normalize(rawValue);
        if (!want) return -1;
        return options.findIndex((o) => isReal(o) && (normalize(o.text) === want || normalize(o.value) === want));
      }
    }
  }

  /** Une case/radio civilité correspond-elle à la civilité du profil ? */
  function civiliteOptionMatches(desc, rawValue) {
    const want = normalizeCivilite(rawValue);
    if (!want) return false;
    return (civiliteClass(desc.label) || civiliteClass(desc.value) || civiliteClass(desc.ariaLabel)) === want;
  }

  return {
    KEYS, normalize, tokens, phraseMatches, classifyField, consentCategory, civiliteClass, normalizeCivilite,
    parseBirthDate, formatBirthDate, profileValue, valueForField, chooseOption, civiliteOptionMatches, countryAliases,
    SKIP_TYPES,
  };
});
