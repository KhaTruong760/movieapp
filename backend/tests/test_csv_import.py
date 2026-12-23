"""Tests for reading uploaded watch-history CSVs (app/services/csv_import.py).

These only check the parsing, so they need no database or HTTP client.
The headers below are copied from real Letterboxd and IMDb exports.
"""

import pytest

from app.services.csv_import import (
    GENERIC,
    IMDB,
    LETTERBOXD,
    MAX_ROWS,
    CsvImportError,
    parse_import_file,
)

LETTERBOXD_RATINGS = (
    "Date,Name,Year,Letterboxd URI,Rating\n"
    "2024-01-05,Fight Club,1999,https://boxd.it/2a9q,4.5\n"
    "2024-02-10,The Matrix,1999,https://boxd.it/2bZ8,0.5\n"
)

LETTERBOXD_WATCHED = (
    "Date,Name,Year,Letterboxd URI\n"
    "2024-01-05,Fight Club,1999,https://boxd.it/2a9q\n"
)

IMDB_RATINGS = (
    "Const,Your Rating,Date Rated,Title,Original Title,URL,Title Type,IMDb Rating,"
    "Runtime (mins),Year,Genres,Num Votes,Release Date,Directors\n"
    "tt0137523,10,2024-01-05,Fight Club,Fight Club,https://www.imdb.com/title/tt0137523/,"
    "Movie,8.8,139,1999,Drama,2300000,1999-10-15,David Fincher\n"
    "tt0133093,7,2024-02-10,The Matrix,The Matrix,https://www.imdb.com/title/tt0133093/,"
    "Movie,8.7,136,1999,Action,2100000,1999-03-31,Lana Wachowski\n"
    "tt0903747,9,2024-03-01,Breaking Bad,Breaking Bad,https://www.imdb.com/title/tt0903747/,"
    "TV Series,9.5,49,2008,Drama,2200000,2008-01-20,\n"
)


def parse(text):
    return parse_import_file(text.encode("utf-8"))


# --- Detecting the format ---------------------------------------------------


def test_detects_letterboxd_ratings():
    parsed = parse(LETTERBOXD_RATINGS)

    assert parsed.source_format == LETTERBOXD
    assert len(parsed.rows) == 2
    assert parsed.rows[0].title == "Fight Club"
    assert parsed.rows[0].year == 1999


def test_detects_letterboxd_watched_without_ratings():
    parsed = parse(LETTERBOXD_WATCHED)

    assert parsed.source_format == LETTERBOXD
    assert parsed.rows[0].rating is None
    assert parsed.rows[0].status == "pending"


def test_detects_imdb_ratings():
    parsed = parse(IMDB_RATINGS)

    assert parsed.source_format == IMDB
    assert parsed.rows[0].title == "Fight Club"


def test_detects_generic_csv_in_any_letter_case():
    parsed = parse("TITLE,Year,rating\nFight Club,1999,4\n")

    assert parsed.source_format == GENERIC
    assert parsed.rows[0].title == "Fight Club"
    assert parsed.rows[0].year == 1999
    assert parsed.rows[0].rating == 4


def test_generic_csv_only_needs_a_title_column():
    parsed = parse("title\nFight Club\n")

    assert parsed.rows[0].year is None
    assert parsed.rows[0].rating is None


def test_unknown_header_is_rejected():
    with pytest.raises(CsvImportError):
        parse("name,score\nFight Club,4\n")


def test_file_with_only_a_header_is_rejected():
    with pytest.raises(CsvImportError):
        parse("title,year,rating\n")


def test_empty_file_is_rejected():
    with pytest.raises(CsvImportError):
        parse("")


def test_too_many_rows_is_rejected():
    lines = ["title"]
    for number in range(MAX_ROWS + 1):
        lines.append(f"Movie {number}")

    with pytest.raises(CsvImportError):
        parse("\n".join(lines))


def test_excel_byte_order_mark_is_ignored():
    # Excel puts the invisible character ﻿ before the first column name.
    parsed = parse("﻿title,year\nFight Club,1999\n")

    assert parsed.source_format == GENERIC


def test_latin1_file_is_read():
    file_bytes = "title\nAmélie\n".encode("latin-1")

    parsed = parse_import_file(file_bytes)

    assert parsed.rows[0].title == "Amélie"


# --- Converting ratings to 1 to 5 -------------------------------------------


def test_letterboxd_half_stars_round_up():
    parsed = parse(LETTERBOXD_RATINGS)

    assert parsed.rows[0].rating == 5  # 4.5 stars
    assert parsed.rows[1].rating == 1  # 0.5 stars


def test_imdb_ratings_are_halved():
    parsed = parse(IMDB_RATINGS)

    assert parsed.rows[0].rating == 5  # 10 out of 10
    assert parsed.rows[1].rating == 4  # 7 out of 10 is 3.5, rounded up


def test_imdb_tv_shows_are_skipped():
    parsed = parse(IMDB_RATINGS)

    breaking_bad = parsed.rows[2]
    assert breaking_bad.status == "skipped"
    assert breaking_bad.error_message is not None


# --- Bad rows fail on their own ---------------------------------------------


def test_bad_year_fails_only_that_row():
    parsed = parse("title,year\nFight Club,nineteen ninety-nine\nThe Matrix,1999\n")

    assert parsed.rows[0].status == "failed"
    assert "nineteen ninety-nine" in parsed.rows[0].error_message
    assert parsed.rows[1].status == "pending"


def test_rating_out_of_range_fails_the_row():
    parsed = parse("title,rating\nFight Club,6\n")

    assert parsed.rows[0].status == "failed"


def test_nan_rating_fails_the_row():
    parsed = parse("title,rating\nFight Club,nan\n")

    assert parsed.rows[0].status == "failed"


def test_row_without_title_fails():
    parsed = parse("title,year\n,1999\n")

    assert parsed.rows[0].status == "failed"


def test_blank_lines_are_ignored_and_rows_are_numbered_in_order():
    parsed = parse("title\nFight Club\n\n,\nThe Matrix\n")

    assert len(parsed.rows) == 2
    assert parsed.rows[0].row_no == 1
    assert parsed.rows[1].row_no == 2
