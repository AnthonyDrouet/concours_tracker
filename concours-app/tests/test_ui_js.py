"""Garde-fou : dans les formulaires de cartes, le champ caché « action » masque la propriété form.action.
Le script doit lire l'adresse avec getAttribute("action"), sinon toutes les actions échouent en HTTP 404."""
from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "app" / "static" / "app.js").read_text(encoding="utf-8")


def test_js_utilise_getattribute_pour_l_adresse():
    code = "\n".join(line for line in JS.splitlines() if not line.strip().startswith("//"))
    assert "form.action" not in code
    assert 'form.getAttribute("action")' in code
