---
name: data-pandas
description: pandas/polars: csv, parquet, cleaning, joins
---

# Data with pandas / polars

## Loading

- `pd.read_csv(p, dtype=..., parse_dates=[...])`; big files:
  `pd.read_csv(p, chunksize=100_000)` or `usecols`;
  parquet: `pd.read_parquet` (fast, typed); `pl.read_csv` /
  `pl.scan_parquet(p).filter(...).collect()` in polars.
- Always print `df.shape`, `df.dtypes`, `df.head()` right after loading.

## Cleaning

- Rename to snake_case; `df.columns.str.strip()`; missing:
  `isna().sum()`, `dropna(subset=[...])` or `fillna`.
- Types: `pd.to_numeric(s, errors="coerce")`, `to_datetime(s, utc=True,
  errors="coerce")`, `astype("category")` for low-cardinality.
- Duplicates: `drop_duplicates(subset=[...], keep="last")`.
- Strings: `s.str.strip()`, `s.str.lower()`, `str.replace(r"\D",
  "", regex=True)`.

## Combine

- `merge(other, on=..., how="left", validate="many_to_one")`;
  `concat(frames, ignore_index=True)`; `groupby("k", as_index=False)
  .agg(total=("amount","sum"), n=("id","count"))`.
- Reshape: `pivot_table(index=, columns=, values=, aggfunc=)`; `melt`.
- Dates: `dt.floor("D")`, resample, rolling.

## Check results

- Row count before/after every step; assert expected invariants
  (no nulls in join keys, sums preserved); write parquet at the end
  and re-read it.

## Output

The cleaned parquet, the row-count table per step, and the summary.
