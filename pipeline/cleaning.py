"""
DataPulse — CSV reading and type detection
Never guesses: a column only changes type when its values leave no doubt.
Anything else stays as the original text.
"""

import io
import re
import unicodedata
import pandas as pd

# Silver column listing what is suspicious about a row ("" = nothing). Gold skips flagged rows.
ISSUES_COL = "_issues"

MIN_DATE_RATIO = 0.95

_NUMBER = r"-?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]\d+)?"
_NUMBER_BR = r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?"
# Leading zeros (CEP, CPF) and very long codes lose digits when stored as numbers
_CODE = r"-?0\d.*|-?\d{16,}"
# "1,234" is 1.234 in Brazil and 1234 in the US
_AMBIGUOUS = r"-?[1-9]\d{0,2},\d{3}"

_ISO_DATE = r"^(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?)Z?\Z"
_SLASH_DATE = r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})( \d{1,2}:\d{2}(?::\d{2})?)?\Z"


def read_csv(path):
    """Read a CSV as text, detecting encoding (UTF-8 or Windows) and separator."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("cp1252", errors="replace")

    header = re.sub(r'"[^"]*"', "", content.lstrip().split("\n", 1)[0])
    sep = max(",;\t|", key=header.count)
    df = pd.read_csv(io.StringIO(content), sep=sep, dtype=str)
    # With more values than headers, pandas silently turns the first columns into an index
    if not isinstance(df.index, pd.RangeIndex):
        raise ValueError("As linhas têm mais colunas que o cabeçalho. Confira o separador do CSV.")
    return df


def read_excel(path):
    """Read every sheet with data as text, the same way as a CSV. Returns {sheet name: DataFrame}."""
    sheets = pd.read_excel(path, sheet_name=None, dtype=object)
    return {
        name: df.apply(lambda col: col.map(str, na_action="ignore"))
        for name, df in sheets.items() if not df.empty
    }


def slug(name):
    """Plain name that is safe as a table name: 'Vendas Março (1)' -> 'vendas_marco_1'."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:80] or "dados"


def clean_columns(columns):
    """Normalize column names and number the repeated ones."""
    result = []
    for col in columns:
        base = name = re.sub(r"[\s-]+", "_", str(col).strip().lower()) or "coluna"
        n = 2
        while name in result:
            name = f"{base}_{n}"
            n += 1
        result.append(name)
    return result


def is_text(series):
    return pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)


def _parse_numbers(text):
    if not re.fullmatch(f"{_NUMBER}|{_NUMBER_BR}", text.iloc[0]):
        return None  # cheap exit for ordinary text columns
    if text.str.fullmatch(_CODE).any():
        return None
    if text.str.fullmatch(_NUMBER).all():
        return pd.to_numeric(text)
    with_comma = text[text.str.contains(",", regex=False)]
    if text.str.fullmatch(_NUMBER_BR).all() and not with_comma.str.fullmatch(_AMBIGUOUS).all():
        return pd.to_numeric(text.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    return None


def _parse_dates(text):
    if text.str[:1].str.isdigit().mean() < MIN_DATE_RATIO:
        return None  # cheap exit for ordinary text columns
    parts = text.str.extract(_SLASH_DATE)
    first, second = parts[0].astype(float), parts[1].astype(float)
    # Day first (Brazil) unless the column only makes sense month first
    month_first = (second > 12).any() and not (first > 12).any()
    day, month = (parts[1], parts[0]) if month_first else (parts[0], parts[1])
    clock = parts[3].fillna("").str.replace(r"^ (\d):", r" 0\1:", regex=True)
    slash = parts[2] + "-" + month.str.zfill(2) + "-" + day.str.zfill(2) + clock

    iso = text.str.extract(_ISO_DATE, expand=False)
    iso = iso.where(iso.notna(), slash)
    if iso.notna().mean() < MIN_DATE_RATIO:
        return None
    dates = pd.to_datetime(iso, format="ISO8601", errors="coerce")
    return dates if dates.notna().mean() >= MIN_DATE_RATIO else None


def infer_types(df):
    """Trim text and convert clear number/date columns. Returns (typed copy, issues per row)."""
    df = df.copy()
    issues = pd.Series("", index=df.index, dtype=object)
    for col in df.columns:
        if not is_text(df[col]):
            continue
        df[col] = df[col].map(lambda v: (v.strip() or None) if isinstance(v, str) else v)
        text = df[col].dropna().astype(str)
        if text.empty:
            continue
        parsed = _parse_numbers(text)
        if parsed is None:
            parsed = _parse_dates(text)
        if parsed is not None:
            issues[parsed.index[parsed.isna()]] += f"invalid {col}; "
            df[col] = parsed.reindex(df.index)
    return df, issues
