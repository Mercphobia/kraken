---
name: django-app
description: Django: models, migrations, admin, DRF, tests
---

# Django app

## Setup

```
python -m venv .venv && . .venv/bin/activate
pip install django djangorestframework
django-admin startproject proj . && python manage.py startapp core
```

`INSTALLED_APPS += ["core", "rest_framework"]`; set `ALLOWED_HOSTS`.

## Models and migrations

- `CharField(max_length=...)`, `ForeignKey`, `Meta: ordering`,
  `__str__`.
- `makemigrations && migrate`; read the generated migration before it
  touches real data; keep them reversible.

## Views and API

- DRF: `ModelSerializer`, `ModelViewSet`, `DefaultRouter`; auth with
  `TokenAuthentication` or `simplejwt`.
- Plain views: `View` + `login_required`; `ModelForm` for input.
- Admin: `admin.site.register(Model)` + `ModelAdmin` with
  `list_display`/`search_fields`.

## Settings hygiene

- `SECRET_KEY`, `DEBUG`, `DATABASE_URL` from env (`django-environ`);
  `STATIC_ROOT` + `collectstatic`; keep CSRF middleware on.

## Test and deploy

- `TestCase` / `APITestCase`, `setUpTestData`, `manage.py test
  --parallel`.
- gunicorn/uvicorn behind nginx; `manage.py check --deploy` clean.

## Output

Server up, migrations applied, tests green, `/admin` reachable.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
