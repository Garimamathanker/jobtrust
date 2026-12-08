"""spaCy helpers. Uses en_core_web_sm if installed, otherwise a blank English
pipeline with a rule-based sentence splitter (still works, just less smart)."""
from __future__ import annotations

import re
from functools import lru_cache

import spacy
from spacy.language import Language


@lru_cache(maxsize=1)
def get_nlp() -> Language:
    try:
        nlp = spacy.load("en_core_web_sm", disable=["lemmatizer"])
    except OSError:
        nlp = spacy.blank("en")
    if "sentencizer" not in nlp.pipe_names and "parser" not in nlp.pipe_names:
        nlp.add_pipe("sentencizer")
    return nlp


def model_name() -> str:
    nlp = get_nlp()
    return f"{nlp.meta.get('lang', 'en')}_{nlp.meta.get('name', 'blank')}"


def split_sentences(text: str) -> list[str]:
    """Split into sentences. Line breaks and bullets also end a sentence,
    because job posts are usually written as bullet lists."""
    nlp = get_nlp()
    pieces: list[str] = []
    for block in re.split(r"\n+|\s*[•▪●]\s*", text or ""):
        block = block.strip(" \t-*")
        if not block:
            continue
        for sent in nlp(block).sents:
            s = sent.text.strip()
            if s:
                pieces.append(s)
    return pieces


def money_entities(text: str) -> list[str]:
    """MONEY entities found by the statistical model (empty if model missing)."""
    nlp = get_nlp()
    if "ner" not in nlp.pipe_names:
        return []
    return [ent.text for ent in nlp(text).ents if ent.label_ == "MONEY"]
