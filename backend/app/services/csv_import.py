"""Read an uploaded watch-history CSV and turn it into rows we can store.

This file only reads and checks the CSV. It does not touch the database or
TMDB: the imports router saves what this returns, and the worker matches
each row to a movie later.

Three kinds of file are understood. We tell them apart by the header line:

    letterboxd  ratings.csv, watched.csv or diary.csv from Letterboxd's
                export. Columns: Date, Name, Year, Letterboxd URI and, in
                ratings.csv and diary.csv, Rating (0.5 to 5 in half stars).
    imdb        ratings.csv from IMDb's "Export" button. Columns include
                Const, Your Rating (1 to 10), Title, Year and Title Type.
    generic     anything with a "title" column, plus optional "year" and
                "rating" (1 to 5) columns, in any letter case. For people
                who keep their own spreadsheet.

Every rating is converted to our 1 to 5 scale here, so the rest of the app
never needs to know where a rating came from.

A problem with the whole file (unknown header, no rows, too many rows)
raises CsvImportError and nothing is saved. A problem with one row (a year
that is not a number, a rating out of range) only marks that row as failed,
so one bad line does not stop the other 9,999 from importing.
"""

import csv
import io
import math
from dataclasses import dataclass

LETTERBOXD = "letterboxd"
IMDB = "imdb"
GENERIC = "generic"

# Big enough for a heavy Letterboxd user's full history, small enough that
# one upload cannot fill the database.
MAX_ROWS = 10_000

# Release years outside this range are almost certainly typos.
MIN_YEAR = 1870
MAX_YEAR = 2100

LETTERBOXD_REQUIRED_COLUMNS = {"Name", "Year", "Letterboxd URI"}
IMDB_REQUIRED_COLUMNS = {"Const", "Your Rating", "Title", "Year"}


class CsvImportError(Exception):
    """The file as a whole cannot be imported. The message is shown to the user."""


@dataclass
class ParsedRow:
    """One line of the file, cleaned up. Matches the columns of import_rows."""

    row_no: int
    title: str
    year: int | None
    rating: int | None
    # "pending" for rows the worker should look up. "failed" or "skipped"
    # when we already know at upload time that the row cannot be imported.
    status: str
    error_message: str | None


@dataclass
class ParsedFile:
    source_format: str
    rows: list[ParsedRow]


def parse_import_file(file_bytes: bytes) -> ParsedFile:
    """Read the uploaded bytes and return the detected format and its rows."""
    text = decode_file(file_bytes)
    reader = csv.DictReader(io.StringIO(text))

    if reader.fieldnames is None:
        raise CsvImportError("The file is empty.")

    # Spreadsheet programs sometimes add spaces around column names.
    clean_header = []
    for column_name in reader.fieldnames:
        clean_header.append(column_name.strip())
    reader.fieldnames = clean_header

    source_format = detect_format(clean_header)

    rows = []
    for line in reader:
        # DictReader puts extra values (more than there are columns) under
        # the key None. Drop them so they do not get in the way.
        line.pop(None, None)

        if line_is_blank(line):
            continue

        if len(rows) >= MAX_ROWS:
            raise CsvImportError(f"The file has more than {MAX_ROWS} rows. Please split it into smaller files.")

        row_no = len(rows) + 1
        if source_format == LETTERBOXD:
            row = parse_letterboxd_line(line, row_no)
        elif source_format == IMDB:
            row = parse_imdb_line(line, row_no)
        else:
            row = parse_generic_line(line, row_no)
        rows.append(row)

    if len(rows) == 0:
        raise CsvImportError("The file has a header but no rows.")

    return ParsedFile(source_format=source_format, rows=rows)


def decode_file(file_bytes: bytes) -> str:
    """Turn the uploaded bytes into text.

    Almost every export is UTF-8. "utf-8-sig" also removes the invisible
    byte-order mark that Excel adds at the start of CSV files. Older IMDb
    exports are Latin-1, which can decode any bytes, so it is the fallback.
    """
    try:
        return file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return file_bytes.decode("latin-1")


def detect_format(header: list[str]) -> str:
    """Work out which kind of export this is from its column names."""
    columns = set(header)

    # Check the specific formats first: an IMDb file also has a "Title"
    # column, so it would match the generic format too.
    if LETTERBOXD_REQUIRED_COLUMNS.issubset(columns):
        return LETTERBOXD
    if IMDB_REQUIRED_COLUMNS.issubset(columns):
        return IMDB

    lowercase_columns = set()
    for column_name in header:
        lowercase_columns.add(column_name.lower())
    if "title" in lowercase_columns:
        return GENERIC

    raise CsvImportError(
        "We could not recognise this file. Upload a Letterboxd or IMDb export, "
        "or a CSV with a 'title' column (and optional 'year' and 'rating' columns)."
    )


def line_is_blank(line: dict) -> bool:
    for value in line.values():
        if value is not None and value.strip() != "":
            return False
    return True


# --- One function per format ------------------------------------------------


def parse_letterboxd_line(line: dict, row_no: int) -> ParsedRow:
    title = get_text(line, "Name")
    year_text = get_text(line, "Year")
    # watched.csv has no Rating column, so this is often empty.
    rating_text = get_text(line, "Rating")

    return build_row(row_no, title, year_text, rating_text, convert_letterboxd_rating)


def parse_imdb_line(line: dict, row_no: int) -> ParsedRow:
    title = get_text(line, "Title")
    year_text = get_text(line, "Year")
    rating_text = get_text(line, "Your Rating")

    # IMDb exports mix films with TV shows ("TV Series", "tvEpisode", ...).
    # CineTrack only knows films, so keep those rows visible but skip them.
    title_type = get_text(line, "Title Type").lower()
    if "series" in title_type or "episode" in title_type:
        return ParsedRow(
            row_no=row_no,
            title=title,
            year=None,
            rating=None,
            status="skipped",
            error_message="TV shows cannot be imported, only movies.",
        )

    return build_row(row_no, title, year_text, rating_text, convert_imdb_rating)


def parse_generic_line(line: dict, row_no: int) -> ParsedRow:
    # The generic format ignores letter case, so look the columns up that way.
    lowercase_line = {}
    for column_name, value in line.items():
        lowercase_line[column_name.lower()] = value

    title = get_text(lowercase_line, "title")
    year_text = get_text(lowercase_line, "year")
    rating_text = get_text(lowercase_line, "rating")

    return build_row(row_no, title, year_text, rating_text, convert_generic_rating)


# --- Shared helpers ---------------------------------------------------------


def get_text(line: dict, column_name: str) -> str:
    """The value in a column, stripped. Empty string if the column is missing."""
    value = line.get(column_name)
    if value is None:
        return ""
    return value.strip()


def build_row(row_no, title, year_text, rating_text, convert_rating) -> ParsedRow:
    """Check the title, year and rating of one line and build its ParsedRow.

    convert_rating is the format's own function that turns its rating text
    into our 1 to 5 scale, or raises ValueError if the text is not valid.
    """
    if title == "":
        return failed_row(row_no, title, "This row has no title.")

    year = None
    if year_text != "":
        try:
            year = parse_year(year_text)
        except ValueError:
            return failed_row(row_no, title, f"'{year_text}' is not a valid year.")

    rating = None
    if rating_text != "":
        try:
            rating = convert_rating(rating_text)
        except ValueError:
            return failed_row(row_no, title, f"'{rating_text}' is not a valid rating.")

    return ParsedRow(
        row_no=row_no,
        title=title,
        year=year,
        rating=rating,
        status="pending",
        error_message=None,
    )


def failed_row(row_no: int, title: str, error_message: str) -> ParsedRow:
    return ParsedRow(
        row_no=row_no,
        title=title,
        year=None,
        rating=None,
        status="failed",
        error_message=error_message,
    )


def parse_year(year_text: str) -> int:
    year = int(year_text)
    if year < MIN_YEAR or year > MAX_YEAR:
        raise ValueError(f"year out of range: {year}")
    return year


def parse_number(rating_text: str) -> float:
    """Like float(), but refuses "nan" and "inf", which float() accepts."""
    number = float(rating_text)
    if math.isnan(number) or math.isinf(number):
        raise ValueError(f"not a real number: {rating_text}")
    return number


def round_half_up(number: float) -> int:
    """Round 3.5 to 4 and 2.5 to 3.

    Python's round() sends halves to the nearest even number (round(2.5) is
    2), which would treat half-star ratings unevenly.
    """
    return math.floor(number + 0.5)


def convert_letterboxd_rating(rating_text: str) -> int:
    """Letterboxd uses 0.5 to 5 stars in steps of a half. ½ star becomes 1."""
    stars = parse_number(rating_text)
    if stars < 0.5 or stars > 5:
        raise ValueError(f"Letterboxd rating out of range: {stars}")
    return round_half_up(stars)


def convert_imdb_rating(rating_text: str) -> int:
    """IMDb uses 1 to 10. Halve it: 10 becomes 5, 7 becomes 4, 1 becomes 1."""
    score = parse_number(rating_text)
    if score < 1 or score > 10:
        raise ValueError(f"IMDb rating out of range: {score}")
    return round_half_up(score / 2)


def convert_generic_rating(rating_text: str) -> int:
    """Already 1 to 5. Halves like 3.5 are rounded up."""
    rating = parse_number(rating_text)
    if rating < 1 or rating > 5:
        raise ValueError(f"rating out of range: {rating}")
    return round_half_up(rating)
