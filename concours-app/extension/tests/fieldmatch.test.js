// Tests unitaires de la détection de champs : `node --test extension/tests/`
const test = require('node:test');
const assert = require('node:assert/strict');
const FM = require('../fieldmatch.js');

/** Raccourci : clé détectée (ou null) pour un descripteur partiel. */
const key = (d) => {
  const r = FM.classifyField(Object.assign({ kind: 'text', type: 'text' }, d));
  return r ? r.key : null;
};

test('normalize : accents, casse, camelCase, ponctuation', () => {
  assert.equal(FM.normalize('Prénom *'), 'prenom');
  assert.equal(FM.normalize('firstName'), 'first name');
  assert.equal(FM.normalize("E-mail  de l'utilisateur"), 'e mail de l utilisateur');
});

test('autocomplete standard', () => {
  assert.equal(key({ autocomplete: 'given-name' }), 'prenom');
  assert.equal(key({ autocomplete: 'family-name' }), 'nom');
  assert.equal(key({ autocomplete: 'email' }), 'email');
  assert.equal(key({ autocomplete: 'tel' }), 'telephone');
  assert.equal(key({ autocomplete: 'postal-code' }), 'code_postal');
  assert.equal(key({ autocomplete: 'address-level2' }), 'ville');
  assert.equal(key({ autocomplete: 'shipping section-x street-address' }), 'adresse');
  assert.equal(key({ autocomplete: 'bday-year' }), 'date_naissance_annee');
});

test('autocomplete bloquant (mot de passe, identifiant, carte) : jamais rempli', () => {
  assert.equal(key({ autocomplete: 'new-password', name: 'email' }), null);
  assert.equal(key({ autocomplete: 'username', name: 'email' }), null);
  assert.equal(key({ autocomplete: 'cc-number', name: 'tel' }), null);
});

test('types HTML : email et tel', () => {
  assert.equal(key({ type: 'email', name: 'champ1' }), 'email');
  assert.equal(key({ type: 'tel', name: 'x' }), 'telephone');
});

test('types jamais remplis', () => {
  for (const type of ['hidden', 'password', 'submit', 'file', 'button']) {
    assert.equal(key({ type, name: 'email' }), null, type);
  }
});

test('prénom / nom FR et EN', () => {
  assert.equal(key({ name: 'prenom' }), 'prenom');
  assert.equal(key({ placeholder: 'Votre prénom' }), 'prenom');
  assert.equal(key({ name: 'firstName' }), 'prenom');
  assert.equal(key({ name: 'first_name' }), 'prenom');
  assert.equal(key({ label: 'Given name' }), 'prenom');
  assert.equal(key({ name: 'nom' }), 'nom');
  assert.equal(key({ label: 'Nom de famille *' }), 'nom');
  assert.equal(key({ name: 'lastName' }), 'nom');
  assert.equal(key({ id: 'last-name' }), 'nom');
  assert.equal(key({ label: 'Surname' }), 'nom');
});

test('« nom » ne doit pas capter prénom, société, utilisateur…', () => {
  assert.equal(key({ name: 'nom_utilisateur' }), null);
  assert.equal(key({ name: 'username' }), null);
  assert.equal(key({ label: "Nom de l'entreprise" }), null);
  assert.equal(key({ name: 'company_name' }), null);
  assert.equal(key({ label: 'Nom de la boutique' }), null);
  assert.equal(key({ label: 'Prénom' }), 'prenom');
});

test('nom complet', () => {
  assert.equal(key({ name: 'name' }), 'nom_complet');
  assert.equal(key({ label: 'Nom et prénom' }), 'nom_complet');
  assert.equal(key({ label: 'Full name' }), 'nom_complet');
  assert.equal(key({ autocomplete: 'name' }), 'nom_complet');
  assert.equal(key({ name: 'first_name' }), 'prenom'); // pas de confusion avec « name »
});

test('email : variantes, et pas « adresse »', () => {
  assert.equal(key({ name: 'email' }), 'email');
  assert.equal(key({ name: 'user_email' }), 'email');
  assert.equal(key({ label: 'Adresse e-mail' }), 'email');
  assert.equal(key({ label: 'Adresse email' }), 'email');
  assert.equal(key({ placeholder: 'Votre courriel' }), 'email');
  assert.equal(key({ name: 'confirm_email' }), 'email');
  assert.equal(key({ name: 'emailAddress' }), 'email');
});

test('téléphone', () => {
  assert.equal(key({ name: 'telephone' }), 'telephone');
  assert.equal(key({ name: 'phone_number' }), 'telephone');
  assert.equal(key({ label: 'Mobile' }), 'telephone');
  assert.equal(key({ placeholder: '06 12 34 56 78', name: 'tel' }), 'telephone');
  assert.equal(key({ name: 'fax' }), null);
  assert.equal(key({ name: 'hotel' }), null);
});

test('adresse, complément, code postal, ville, pays', () => {
  assert.equal(key({ name: 'adresse' }), 'adresse');
  assert.equal(key({ label: 'Adresse postale' }), 'adresse');
  assert.equal(key({ name: 'address_line_1' }), 'adresse');
  assert.equal(key({ name: 'street' }), 'adresse');
  assert.equal(key({ label: 'Numéro et rue' }), 'adresse');
  assert.equal(key({ name: 'address2' }), 'complement');
  assert.equal(key({ name: 'address_line_2' }), 'complement');
  assert.equal(key({ label: "Complément d'adresse" }), 'complement');
  assert.equal(key({ name: 'cp' }), 'code_postal');
  assert.equal(key({ name: 'zipcode' }), 'code_postal');
  assert.equal(key({ label: 'Code postal' }), 'code_postal');
  assert.equal(key({ name: 'postalCode' }), 'code_postal');
  assert.equal(key({ name: 'ville' }), 'ville');
  assert.equal(key({ placeholder: 'City' }), 'ville');
  assert.equal(key({ name: 'commune' }), 'ville');
  assert.equal(key({ label: 'Pays' }), 'pays');
  assert.equal(key({ name: 'country' }), 'pays');
  assert.equal(key({ name: 'country_code_phone' }), null);
});

test('date de naissance et sous-champs', () => {
  assert.equal(key({ name: 'date_naissance' }), 'date_naissance');
  assert.equal(key({ label: 'Date de naissance' }), 'date_naissance');
  assert.equal(key({ name: 'birthdate' }), 'date_naissance');
  assert.equal(key({ name: 'dob' }), 'date_naissance');
  assert.equal(key({ name: 'birth_day', kind: 'select' }), 'date_naissance_jour');
  assert.equal(key({ name: 'naissance_mois', kind: 'select' }), 'date_naissance_mois');
  assert.equal(key({ name: 'birthYear', kind: 'select' }), 'date_naissance_annee');
  assert.equal(key({ name: 'lieu_naissance' }), null);
  // « jour » seul : accepté uniquement avec un contexte de naissance
  assert.equal(key({ name: 'jour', kind: 'select' }), null);
  assert.equal(key({ name: 'jour', kind: 'select', context: 'Date de naissance' }), 'date_naissance_jour');
  assert.equal(key({ name: 'annee', kind: 'select', context: 'Date de naissance' }), 'date_naissance_annee');
});

test('civilité : select/radio, et titre de poste ignoré', () => {
  assert.equal(key({ name: 'civilite', kind: 'select' }), 'civilite');
  assert.equal(key({ label: 'Civilité', kind: 'select' }), 'civilite');
  assert.equal(key({ name: 'gender', kind: 'radio', label: 'Madame' }), 'civilite');
  assert.equal(key({ name: 'title', kind: 'select' }), 'civilite');
  assert.equal(key({ name: 'job_title', kind: 'select' }), null);
  assert.equal(key({ name: 'title', kind: 'text' }), null); // « title » faible : pas pour un champ texte
  assert.equal(key({ name: 'c1', kind: 'radio', label: 'Monsieur' }), 'civilite'); // via le libellé
  assert.equal(key({ name: 'c2', kind: 'checkbox', value: 'Mme' }), 'civilite');
});

test('select : pas de « nom » dans une liste', () => {
  assert.equal(key({ name: 'nom', kind: 'select' }), null);
  assert.equal(key({ name: 'pays', kind: 'select' }), 'pays');
});

test('cases à cocher non civilité : jamais classées (donc jamais remplies)', () => {
  assert.equal(key({ kind: 'checkbox', type: 'checkbox', name: 'newsletter', label: "Je souhaite recevoir la newsletter" }), null);
  assert.equal(key({ kind: 'checkbox', type: 'checkbox', name: 'cgu', label: "J'accepte le règlement" }), null);
});

test('consentCategory', () => {
  assert.equal(FM.consentCategory({ label: "J'accepte le règlement du jeu" }), 'cgu');
  assert.equal(FM.consentCategory({ label: 'Je souhaite recevoir les offres des partenaires' }), 'newsletter');
  assert.equal(FM.consentCategory({ name: 'optin_newsletter' }), 'newsletter');
  assert.equal(FM.consentCategory({ label: 'Je certifie être majeur' }), 'autre');
  assert.equal(FM.consentCategory({ label: 'Terms and conditions' }), 'cgu');
  assert.equal(FM.consentCategory({ label: 'Madame' }), null);
  assert.equal(FM.consentCategory({}), null);
});

test('civilité : classes et normalisation', () => {
  assert.equal(FM.civiliteClass('Monsieur'), 'M');
  assert.equal(FM.civiliteClass('M.'), 'M');
  assert.equal(FM.civiliteClass('Mr'), 'M');
  assert.equal(FM.civiliteClass('Madame'), 'Mme');
  assert.equal(FM.civiliteClass('Mme'), 'Mme');
  assert.equal(FM.civiliteClass('Mlle'), 'Mme');
  assert.equal(FM.civiliteClass('Mrs'), 'Mme');
  assert.equal(FM.civiliteClass('M. / Mme'), null); // ambigu
  assert.equal(FM.civiliteClass('Choisir'), null);
  assert.equal(FM.civiliteClass("J'accepte"), null);
  assert.equal(FM.normalizeCivilite('madame'), 'Mme');
  assert.equal(FM.normalizeCivilite('autre'), null);
});

test('civiliteOptionMatches', () => {
  assert.equal(FM.civiliteOptionMatches({ label: 'Madame' }, 'Mme'), true);
  assert.equal(FM.civiliteOptionMatches({ label: 'Monsieur' }, 'Mme'), false);
  assert.equal(FM.civiliteOptionMatches({ value: 'M' }, 'Monsieur'), true);
  assert.equal(FM.civiliteOptionMatches({ label: 'x', value: '1' }, 'M'), false);
});

test('dates de naissance : analyse', () => {
  assert.deepEqual(FM.parseBirthDate('1985-03-07'), { y: 1985, m: 3, d: 7 });
  assert.deepEqual(FM.parseBirthDate('07/03/1985'), { y: 1985, m: 3, d: 7 });
  assert.deepEqual(FM.parseBirthDate('7-3-1985'), { y: 1985, m: 3, d: 7 });
  assert.deepEqual(FM.parseBirthDate('07.03.1985'), { y: 1985, m: 3, d: 7 });
  assert.equal(FM.parseBirthDate('31/02/1985'), null);
  assert.equal(FM.parseBirthDate('abc'), null);
  assert.equal(FM.parseBirthDate(''), null);
});

test('dates de naissance : formatage selon le champ', () => {
  const p = { y: 1985, m: 3, d: 7 };
  assert.equal(FM.formatBirthDate(p, { type: 'date' }), '1985-03-07');
  assert.equal(FM.formatBirthDate(p, {}), '07/03/1985');
  assert.equal(FM.formatBirthDate(p, { placeholder: 'JJ/MM/AAAA' }), '07/03/1985');
  assert.equal(FM.formatBirthDate(p, { placeholder: 'jj-mm-aaaa' }), '07-03-1985');
  assert.equal(FM.formatBirthDate(p, { placeholder: 'MM/DD/YYYY' }), '03/07/1985');
  assert.equal(FM.formatBirthDate(p, { placeholder: 'YYYY-MM-DD' }), '1985-03-07');
  assert.equal(FM.formatBirthDate(p, { placeholder: 'JJ.MM.AA' }), '07.03.85');
  assert.equal(FM.formatBirthDate(p, { placeholder: 'Votre date' }), '07/03/1985');
});

test('profileValue / valueForField', () => {
  const prof = { prenom: ' Anthony ', nom: 'Dupont', cp: '27460', date_naissance: '1985-03-07', civilite: 'M', email: '' };
  assert.equal(FM.profileValue(prof, 'prenom'), 'Anthony');
  assert.equal(FM.profileValue(prof, 'nom_complet'), 'Anthony Dupont');
  assert.equal(FM.profileValue(prof, 'code_postal'), '27460'); // alias « cp »
  assert.equal(FM.profileValue(prof, 'email'), null);
  assert.equal(FM.profileValue(prof, 'ville'), null);
  assert.equal(FM.valueForField(prof, 'date_naissance', { placeholder: 'jj/mm/aaaa' }), '07/03/1985');
  assert.equal(FM.valueForField(prof, 'date_naissance_jour'), '07');
  assert.equal(FM.valueForField(prof, 'date_naissance_mois'), '03');
  assert.equal(FM.valueForField(prof, 'date_naissance_annee'), '1985');
  assert.equal(FM.profileValue({ date_naissance: 'n/a' }, 'date_naissance'), null);
  assert.equal(FM.profileValue({ civilite: 'inconnu' }, 'civilite'), null);
  assert.equal(FM.profileValue(null, 'nom'), null);
});

test('chooseOption : civilité', () => {
  const opts = [{ value: '', text: 'Civilité' }, { value: 'M', text: 'Monsieur' }, { value: 'F', text: 'Madame' }];
  assert.equal(FM.chooseOption(opts, 'civilite', 'Mme'), 2);
  assert.equal(FM.chooseOption(opts, 'civilite', 'M'), 1);
  assert.equal(FM.chooseOption(opts, 'civilite', 'autre'), -1);
  const byValue = [{ value: 'mr', text: '…' }, { value: 'mrs', text: '…' }];
  assert.equal(FM.chooseOption(byValue, 'civilite', 'Madame'), 1);
});

test('chooseOption : pays (alias et codes ISO)', () => {
  const opts = [{ value: '', text: 'Choisir' }, { value: 'BE', text: 'Belgique' }, { value: 'FR', text: 'France' }];
  assert.equal(FM.chooseOption(opts, 'pays', 'France'), 2);
  assert.equal(FM.chooseOption(opts, 'pays', 'FR'), 2);
  assert.equal(FM.chooseOption(opts, 'pays', 'Belgium'), 1);
  assert.equal(FM.chooseOption(opts, 'pays', 'Japon'), -1);
  const en = [{ value: 'fr', text: 'France (FR)' }, { value: 'de', text: 'Germany' }];
  assert.equal(FM.chooseOption(en, 'pays', 'France'), 0); // via la valeur « fr »
});

test('chooseOption : jour / mois / année', () => {
  const jours = [{ value: '', text: 'Jour' }, ...Array.from({ length: 31 }, (_, i) => ({ value: String(i + 1), text: String(i + 1).padStart(2, '0') }))];
  assert.equal(FM.chooseOption(jours, 'date_naissance_jour', '1985-03-07'), 7);
  const mois = [{ value: '', text: 'Mois' }, { value: 'janvier', text: 'Janvier' }, { value: 'fevrier', text: 'Février' }, { value: 'mars', text: 'Mars' }];
  assert.equal(FM.chooseOption(mois, 'date_naissance_mois', '1985-03-07'), 3);
  const moisNum = [{ value: '01', text: 'Jan' }, { value: '02', text: 'Fév' }, { value: '03', text: 'Mar' }];
  assert.equal(FM.chooseOption(moisNum, 'date_naissance_mois', '1985-03-07'), 2);
  const ans = [{ value: '1984', text: '1984' }, { value: '1985', text: '1985' }];
  assert.equal(FM.chooseOption(ans, 'date_naissance_annee', '1985-03-07'), 1);
  assert.equal(FM.chooseOption(ans, 'date_naissance_annee', 'bad'), -1);
});

test('classifyField : priorité autocomplete > name', () => {
  assert.equal(key({ autocomplete: 'family-name', name: 'prenom' }), 'nom');
});
