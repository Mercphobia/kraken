---
name: dotnet-api
description: C#/.NET: dotnet CLI, minimal API, EF, publish
---

# .NET API

## Scaffold

```
dotnet new webapi -n Api && cd Api
dotnet new gitignore
```

Program.cs minimal API:

```csharp
var builder = WebApplication.CreateBuilder(args);
builder.Services.AddDbContext<AppDb>(o => o.UseNpgsql(
    builder.Configuration.GetConnectionString("db")));
var app = builder.Build();
app.MapGet("/items", async (AppDb db) => await db.Items.ToListAsync());
app.MapPost("/items", async (Item item, AppDb db) => { ... });
```

## Patterns

- Record DTOs; typed results `Results<Ok<T>, NotFound>`; FluentValidation
  or data annotations for input.
- Config: `appsettings.json` + `ConnectionStrings__db` env override.
- EF: `dotnet ef migrations add Init && dotnet ef database update`.
- `cat`/`less` not needed: use `logger.LogInformation` structured logs.

## Test and publish

- xUnit + `WebApplicationFactory<Program>`; assert the JSON shape.
- `dotnet publish -c Release -o out` (self-contained
  `-r linux-x64 --self-contained`); runtime image `aspnet:8.0`.
- `dotnet format`; `dotnet build -warnaserror`.

## Output

`curl /items` returns data, tests green, published bits run.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
