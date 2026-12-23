"""What the model may answer (docs/10-model-fallback.md, structured output).

The model never writes statute or bill text. Quoted matter is referred to by number (Q0, Q1, ... and B for the block
that follows the instruction), and the code copies the words from the bill. The only free text the model gives is a
target phrase or unit name (checked against the index and the engine) and, for a NOT_FOUND item, the words in the
Code it thinks the drafter meant, which must occur there exactly and are shown as a note, never applied.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EditOp = Literal["STRIKE_INSERT", "STRIKE", "INSERT_AFTER", "INSERT_BEFORE", "ADD_END", "ADD_UNIT_AFTER",
                 "ADD_UNIT_BEFORE", "REPLACE_UNIT", "STRIKE_UNIT", "REDESIGNATE", "REPEAL", "AMEND_HEADING",
                 "STRIKE_THROUGH"]


class Edit(BaseModel):
    op: EditOp
    target: str = Field(description="Empty for the instruction's own target. Otherwise the place as the bill names "
                                    "it, e.g. 'section 5 of the Placeholder Act' or 'section 1395x of title 42, "
                                    "United States Code'.")
    path: list[str] = Field(description="Units inside the section, outermost first, e.g. ['(b)', '(2)']. Empty for "
                                        "the whole section or the target's own path.")
    find_quote: int = Field(description="Number of the quotation struck or used as the anchor (Qn), or -1.")
    through_quote: int = Field(description="STRIKE_THROUGH: number of the quotation that ends the struck span, or -1.")
    insert_quote: int = Field(description="Number of the quotation inserted, or -1.")
    insert_block: bool = Field(description="True when the block B that follows the instruction is what is inserted.")
    unit: str = Field(description="The unit the op names, e.g. 'subsection (c)' or 'paragraphs (2) through (5)', "
                                  "or ''.")
    redesignate_from: list[str] = Field(description="REDESIGNATE: the old labels, e.g. ['(2)', '(3)'].")
    redesignate_to: list[str] = Field(description="REDESIGNATE: the new labels, same length.")
    occurrence: Literal["first", "each", "last"]


class Answer(BaseModel):
    item_id: str
    status: Literal["proposed", "cannot_tell"]
    reason: str = Field(description="One sentence: how the instruction reads, or why it cannot be read.")
    edits: list[Edit] = Field(description="unparsed items: the instruction as edits, in order. Otherwise empty.")
    candidate: int = Field(description="unresolved items: the number of the candidate section meant, or -1.")
    intended_text: str = Field(description="not_found items: the words in the target text the drafter most likely "
                                           "meant, copied exactly from it, or ''.")


class Answers(BaseModel):
    answers: list[Answer]
