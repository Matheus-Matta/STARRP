from django.contrib import admin
from django.contrib.auth.models import AnonymousUser
from django.test import Client

from starrp.models import Account, FiscalConfig, Product


def _section_names(model):
    model_admin = admin.site._registry[model]
    request = type("Request", (), {"user": AnonymousUser()})()
    return [name for name, _options in model_admin.get_fieldsets(request)]


def test_generic_admin_groups_large_forms_semantically():
    product_sections = _section_names(Product)
    fiscal_sections = _section_names(FiscalConfig)
    account_sections = _section_names(Account)

    assert "Dados principais" in product_sections
    assert "Escopo e vínculos" in product_sections
    assert "Dados fiscais" in product_sections
    assert "Endereço" in fiscal_sections
    assert "Dados fiscais" in fiscal_sections
    assert "Cosmos e automações" in account_sections
    assert "Pesquisa de preços" in account_sections
    assert "SEO" in account_sections


def test_admin_change_form_renders_section_navigation(ctx):
    ctx.admin.is_staff = True
    ctx.admin.is_superuser = True
    ctx.admin.save(update_fields=["is_staff", "is_superuser"])
    client = Client()
    client.force_login(ctx.admin)

    response = client.get("/admin/starrp/product/add/", HTTP_HOST="localhost")

    assert response.status_code == 200
    html = response.content.decode()
    assert 'class="form-section-nav"' in html
    assert "Dados principais" in html
    assert "Escopo e vínculos" in html
    assert "Dados fiscais" in html
    assert "admin-autocomplete" in html
    assert "vForeignKeyRawIdAdminField" not in html


def test_role_permissions_are_translated_grouped_checkboxes(ctx):
    ctx.admin.is_staff = True
    ctx.admin.is_superuser = True
    ctx.admin.save(update_fields=["is_staff", "is_superuser"])
    client = Client()
    client.force_login(ctx.admin)

    response = client.get("/admin/starrp/role/add/", HTTP_HOST="localhost")

    assert response.status_code == 200
    html = response.content.decode()
    assert 'class="permission-checklist"' in html
    assert 'type="checkbox"' in html and 'name="permissions"' in html
    assert "Produtos e catálogo" in html
    assert "Produtos e catálogo: executar ações" in html
    assert '<select name="permissions"' not in html


def _admin_login(username, password):
    """Como em produção: HTTPS atrás do proxy, cookies Secure e CSRF conferido."""
    client = Client(enforce_csrf_checks=True)
    token = client.get("/admin/login/", secure=True).cookies["csrftoken"].value
    response = client.post("/admin/login/?next=/admin/", {"username": username, "password": password, "next": "/admin/",
                                                         "csrfmiddlewaretoken": token}, secure=True,
                           HTTP_REFERER="https://testserver/admin/login/")
    return client, response


def test_superusuario_entra_no_admin_e_staff_comum_ve_o_motivo_em_vez_de_voltar_ao_login(db, settings):
    from django.contrib.auth import get_user_model

    settings.SESSION_COOKIE_SECURE = settings.CSRF_COOKIE_SECURE = True
    User = get_user_model()
    User.objects.create_user("suporte", password="Senha-forte-123", is_staff=True, is_superuser=True)
    User.objects.create_user("equipe", password="Senha-forte-123", is_staff=True)

    root, ok = _admin_login("suporte", "Senha-forte-123")
    _client, refused = _admin_login("equipe", "Senha-forte-123")

    assert ok.status_code == 302 and root.get("/admin/", secure=True).status_code == 200
    assert refused.status_code == 200 and "só superusuário entra aqui" in refused.content.decode()
