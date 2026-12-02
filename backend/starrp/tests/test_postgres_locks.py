"""Travas de linha que o SQLite aceita e o PostgreSQL recusa.

`select_for_update()` junto com `select_related` de uma FK que pode ser vazia gera um LEFT JOIN, e o PostgreSQL
recusa: "FOR UPDATE cannot be applied to the nullable side of an outer join" (erro interno ao gerar boleto, 0.5.0).
Os testes rodam em SQLite, que não reclama — por isso esta conferência no código: trava com junção precisa de
`select_for_update(of=("self",))` (trava só o próprio registro, que é o que se quer).
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = re.compile(r"select_for_update\((?P<args>[^)]*)\)")
WINDOW = 250  # o select_related costuma vir na mesma cadeia, até algumas linhas depois/antes


def _offenders():
    found = []
    for path in ROOT.rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for match in LOCK.finditer(text):
            if "of=" in match.group("args"):
                continue
            around = text[max(0, match.start() - WINDOW):match.end() + WINDOW]
            statement = around[around.rfind("\n\n", 0, WINDOW) + 1:]
            if "select_related(" in statement.split("\n\n")[0]:
                line = text.count("\n", 0, match.start()) + 1
                found.append(f"{path.relative_to(ROOT)}:{line}")
    return found


def test_trava_com_juncao_usa_of_self():
    assert _offenders() == [], "use select_for_update(of=(\"self\",)) junto com select_related"


def test_a_conferencia_acha_o_caso_do_boleto(tmp_path, monkeypatch):
    """A própria conferência pega a forma que derrubou o boleto (para ela não passar sempre por engano)."""
    sample = tmp_path / "pkg" / "svc.py"
    sample.parent.mkdir()
    sample.write_text('part = Installment.all_objects.select_for_update().select_related("title__customer").get(pk=1)\n',
                      encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert _offenders() == [str(Path("pkg/svc.py")) + ":1"]
