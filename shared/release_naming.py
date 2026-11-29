"""Structured, evidence-backed Chinese release titles."""

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

REGION = re.compile(
    r"[（(]\s*(?:中国大陆|中國大陸|大陆|大陸|中国香港|中國香港|中国台湾|中國台灣|"
    r"香港|台湾|台灣|臺灣|港台|台港|港\s*[/／、]\s*[台臺]|[台臺]\s*[/／、]\s*港|中|台|臺|港)\s*[)）]"
)


def clean_name(value):
    return REGION.sub("", value).strip()


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str = Field(min_length=1, max_length=80)
    source_excerpt: str = Field(min_length=1, max_length=2000)


class ReleaseNamingResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chinese_name: str | None = Field(max_length=300)
    primary_title: str | None = Field(max_length=200)
    aliases: list[str] = Field(max_length=3)
    highlight_type: Literal["award", "cast", "director", "franchise", "hook", "none"]
    highlight: str = Field(max_length=200)
    additional_note: str = Field(max_length=200)
    evidence: list[Evidence] = Field(max_length=20)
    needs_review: bool
    warnings: list[str] = Field(max_length=20)

    @model_validator(mode="after")
    def title_format(self):
        if self.chinese_name is None:
            if not self.needs_review:
                raise ValueError("A missing Chinese title must require human review")
            return self
        if not self.primary_title:
            raise ValueError("Include the primary Chinese title")
        self.primary_title = clean_name(self.primary_title)
        self.aliases = [clean_name(name) for name in self.aliases]
        names = [self.primary_title, *self.aliases]
        keys = []
        for name in names:
            if not name or any(ord(c) < 32 or c in "/／「」*[]" for c in name):
                raise ValueError("Supply plain, nonempty names without title separators or BBCode")
            keys.append("".join(c for c in unicodedata.normalize("NFKC", name).casefold() if c.isalnum()))
        if len(set(keys)) != len(keys):
            raise ValueError("Remove duplicate names after removing regional labels")
        if (self.highlight_type == "none") != (not self.highlight):
            raise ValueError("The highlight type must agree with the highlight text")
        for text in (self.highlight, self.additional_note):
            if any(ord(c) < 32 or c in "「」*[]" for c in text):
                raise ValueError("Highlights and notes must be plain text without title delimiters")
        title = "/".join(names)
        if self.highlight:
            title += "/「" + re.sub(r"\s*/\s*", "/", self.highlight.strip()) + "」"
        if self.additional_note:
            title += "*" + re.sub(r"\s*/\s*", "/", self.additional_note.strip())
        if len(title) > 300:
            raise ValueError("Keep the complete Chinese release title within 300 characters")
        supplied = re.sub(r"\s*/\s*", "/", REGION.sub("", self.chinese_name.strip()))
        if supplied != title:
            raise ValueError("chinese_name must match the supplied names, highlight and note")
        self.chinese_name = title
        return self


def validate_evidence(result, inventory):
    source = re.sub(r"\s+", "", inventory["name"] + inventory["douban_description"])
    for item in result.evidence:
        if re.sub(r"\s+", "", item.source_excerpt) not in source:
            raise ValueError("Evidence excerpts must come from the supplied movie information")
    if result.chinese_name and not result.evidence:
        raise ValueError("Include evidence for the selected Chinese title")
    if result.highlight and not any(item.field == "highlight" for item in result.evidence):
        raise ValueError("Include source evidence for the selected highlight")


def check_identity(description, imdb_id):
    ids = set(re.findall(r"imdb\.com/title/(tt\d{7,10})", description, re.I))
    if imdb_id and ids and ids != {imdb_id}:
        raise ValueError("The movie description belongs to a different IMDb title. Check the movie link.")
