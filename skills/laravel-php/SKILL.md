---
name: laravel-php
description: Laravel: artisan, composer, Eloquent, blade, queues
---

# Laravel

## Setup

```
composer create-project laravel/laravel app && cd app
php artisan serve
```

`.env`: `APP_KEY`, `DB_*`, `QUEUE_CONNECTION=database`, `MAIL_MAILER`.

## Structure

- `routes/web.php`, `routes/api.php` (auto `/api` prefix, token auth).
- `app/Models/Item.php`: `$fillable`, relations; migrations under
  `database/migrations`.
- `php artisan make:controller ItemController --resource`; validate with
  `$request->validate([...])`.
- Blade: `@extends`/`@section`; `{{ }}` escapes, `{!! !!}` raw.
- Jobs: `php artisan make:job SendMail`; `queue:work` with a real queue
  driver (redis/database).

## Auth

- Breeze: `composer require laravel/breeze --dev && php artisan
  breeze:install`; Sanctum tokens for API clients.

## Test and deploy

- Pest/PHPUnit: `php artisan test`; `RefreshDatabase`.
- `php artisan optimize && migrate --force`; php-fpm + nginx;
  `route:cache` + `config:cache`.

## Output

Route works, validation errors show, tests green.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
