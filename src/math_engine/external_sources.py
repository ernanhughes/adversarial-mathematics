"""P5 contracts for external-source qualification, revisions, and repairs."""

from __future__ import annotations

import json
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
)
from math_engine.communication import (
    ClaimNormalization,
    InterpretationCandidate,
)
from math_engine.dossiers import BoundedConclusion, ConclusionStatus, ValidationDossier
from math_engine.models import (
    Claim,
    FrozenModel,
    Quantifier,
)
from math_engine.notebook_plans import NotebookExecutionPolicy
from math_engine.source_artifacts import SourceArtifact, SourceSpan
from math_engine.validation_profiles import ValidationProfile

FIXED_P5_TIME = datetime(2026, 10, 26, 0, 0, 0)
MAX_SOURCE_BYTES = 1_000_000
MAX_UPSTREAM_BYTES = 100_000_000


class ExternalSourceError(ValueError):
    """Raised when external-source data cannot be qualified safely."""


class SourceClassification(StrEnum):
    REAL_EXTERNAL_PUBLIC_DOMAIN = "real_external_public_domain"
    REAL_EXTERNAL_OPEN_LICENSE = "real_external_open_license"
    SYNTHETIC_FIXTURE = "synthetic_fixture"


class RedistributionStatus(StrEnum):
    ALLOWED = "allowed"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


class TextOrigin(StrEnum):
    EXTRACTED = "extracted"
    TRANSCRIBED = "transcribed"
    OCR = "ocr"
    TRANSLATED = "translated"


class OcrStanding(StrEnum):
    NOT_REQUIRED = "not_required"
    NOT_RUN = "not_run"
    EXECUTED = "executed"
    FAILED = "failed"
    REVIEW_REQUIRED = "review_required"
    HUMAN_CONFIRMED = "human_confirmed"


class TranslationMethod(StrEnum):
    NONE = "none"
    PUBLISHED_TRANSLATION = "published_translation"
    HUMAN_TRANSLATION = "human_translation"
    AUTOMATED_TRANSLATION = "automated_translation"


class TranslationReview(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    NOT_REVIEWED = "not_reviewed"
    REVIEW_REQUIRED = "review_required"
    QUALIFIED = "qualified"
    FAILED = "failed"
    HUMAN_CONFIRMED = "human_confirmed"


class TranslationStanding(FrozenModel):
    used: bool
    original_language: str
    translation_language: str | None = None
    translator: str | None = None
    method: TranslationMethod = TranslationMethod.NONE
    version: str | None = None
    review_standing: TranslationReview = TranslationReview.NOT_APPLICABLE
    translation_sha256: str | None = None
    limitations: tuple[str, ...] = ()

    @field_validator("original_language")
    @classmethod
    def _language(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("translation original_language must be non-empty")
        return value

    @field_validator("translation_sha256")
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("translation hash must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> TranslationStanding:
        if self.used:
            if not self.translation_language or not self.translator:
                raise ValueError("used translation needs a language and translator record")
            if self.method is TranslationMethod.NONE:
                raise ValueError("used translation needs a translation method")
            if self.translation_sha256 is None:
                raise ValueError("used translation needs its own SHA-256")
        else:
            if self.method is not TranslationMethod.NONE:
                raise ValueError("unused translation must use method=none")
            if self.translation_language or self.translator:
                raise ValueError("unused translation must not claim a translator")
            if self.translation_sha256 is not None:
                raise ValueError("unused translation must not have a text hash")
        return self


class RevisionKind(StrEnum):
    IMMUTABLE_FILE_REVISION = "immutable_file_revision"
    MUTABLE_UNVERSIONED_CAPTURE = "mutable_unversioned_capture"


class IntegrityStatus(StrEnum):
    NOT_EVALUATED = "not_evaluated"
    VERIFIED = "verified"
    FAILED = "failed"


class StatementCorrespondenceStanding(StrEnum):
    NOT_EVALUATED = "not_evaluated"
    PROJECT_AUTHORED_INTERPRETATION = "project_authored_interpretation"


class SourceLineageOperation(StrEnum):
    HTTP_GET = "http_get"
    PDF_PAGE_RASTERIZATION = "pdf_page_rasterization"
    MANUAL_TRANSCRIPTION = "manual_transcription"
    TEXT_NORMALIZATION = "text_normalization"
    SPAN_SELECTION = "span_selection"


def _is_sha1(value: str) -> bool:
    return len(value) == 40 and all(char in "0123456789abcdef" for char in value)


class RightsAssessment(FrozenModel):
    """A project rights assessment, not legal advice."""

    work_title: str
    translator: str
    translator_death_date: str
    publication_date: str
    public_domain_basis: str
    scan_rights_basis: str
    transcription_rights_basis: str
    project_redistribution_decision: RedistributionStatus
    redistribution_scope: str
    jurisdiction: str
    jurisdictional_limitations: tuple[str, ...] = ()
    license_summary: str
    disclaimer: Literal["This is a rights assessment, not legal advice."] = (
        "This is a rights assessment, not legal advice."
    )
    limitations: tuple[str, ...] = ()

    @field_validator(
        "work_title",
        "translator",
        "translator_death_date",
        "publication_date",
        "public_domain_basis",
        "scan_rights_basis",
        "transcription_rights_basis",
        "redistribution_scope",
        "jurisdiction",
        "license_summary",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("rights assessment fields must be non-empty")
        return value

    @model_validator(mode="after")
    def _rights(self) -> RightsAssessment:
        if self.project_redistribution_decision is RedistributionStatus.UNKNOWN:
            raise ValueError("project redistribution decision must be explicit, not unknown")
        if not self.jurisdictional_limitations:
            raise ValueError("rights assessment needs a jurisdictional limitation")
        return self

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RevisionStanding(FrozenModel):
    kind: RevisionKind
    locator: str
    revision_id: str | None = None
    revision_timestamp: datetime | None = None
    content_sha256: str
    limitations: tuple[str, ...] = ()

    @field_validator("locator")
    @classmethod
    def _locator(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("revision locator must be non-empty")
        return value

    @field_validator("content_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("revision content hash must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _revision(self) -> RevisionStanding:
        if self.kind is RevisionKind.IMMUTABLE_FILE_REVISION:
            if not self.revision_id or self.revision_timestamp is None:
                raise ValueError("an immutable revision needs a revision ID and timestamp")
        else:
            if self.revision_id is not None or self.revision_timestamp is not None:
                raise ValueError(
                    "a mutable unversioned capture must not claim an immutable revision"
                )
            joined = " ".join(self.limitations).lower()
            if "mutable" not in joined or "unversioned" not in joined:
                raise ValueError("a mutable capture must state that it is mutable and unversioned")
        return self


class UpstreamArtifact(FrozenModel):
    """The external parent artifact. Its bytes are not necessarily committed."""

    schema_version: Literal["math-external-upstream-v2"] = "math-external-upstream-v2"
    upstream_id: str = ""
    authority: str
    file_page_title: str
    file_page_url: str
    file_page_revision_id: str
    file_page_revision_url: str
    file_page_revision_timestamp: datetime
    file_revision_timestamp: datetime
    file_url: str
    ia_identifier: str
    file_sha1: str
    file_sha256: str
    file_byte_length: int
    media_type: Literal["application/pdf"]
    page_count: int
    page_index: int
    printed_page: str
    locator: str
    revision: RevisionStanding
    rights: RightsAssessment
    rights_notice_path: str
    rights_notice_sha256: str
    parent_bytes_committed: bool
    retrieved_at: datetime
    retrieval_method: Literal["documented_http_get"]
    retrieval_tool: str
    retrieval_tool_version: str
    redirects: tuple[str, ...] = ()
    filename_note: str
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "authority",
        "file_page_title",
        "file_page_url",
        "file_page_revision_id",
        "file_page_revision_url",
        "file_url",
        "ia_identifier",
        "printed_page",
        "locator",
        "retrieval_tool",
        "retrieval_tool_version",
        "filename_note",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("upstream artifact fields must be non-empty")
        return value

    @field_validator("rights_notice_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("file_sha1")
    @classmethod
    def _sha1(cls, value: str) -> str:
        if not _is_sha1(value):
            raise ValueError("upstream file SHA-1 must be lowercase 40-hex")
        return value

    @field_validator("file_sha256", "rights_notice_sha256")
    @classmethod
    def _sha256(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("upstream hashes must be lowercase SHA-256")
        return value

    @field_validator("file_byte_length")
    @classmethod
    def _size(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0 or value > MAX_UPSTREAM_BYTES:
            raise ValueError(
                f"upstream file byte length must be between 1 and {MAX_UPSTREAM_BYTES}"
            )
        return value

    @field_validator("page_count", "page_index")
    @classmethod
    def _page(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("upstream page counts and indexes must be positive")
        return value

    @model_validator(mode="after")
    def _closure(self) -> UpstreamArtifact:
        if self.file_page_revision_url != self.revision.locator:
            raise ValueError("revision locator must match the file-page revision URL")
        if self.revision.content_sha256 != self.file_sha256:
            raise ValueError("revision hash must match the upstream file SHA-256")
        if len(self.redirects) != len(set(self.redirects)):
            raise ValueError("upstream redirects must be unique")
        expected = self.semantic_id
        if self.upstream_id and self.upstream_id != expected:
            raise ValueError("upstream_id does not match semantic identity")
        object.__setattr__(self, "upstream_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"upstream_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-upstream", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class SourceCapture(FrozenModel):
    """The committed bytes captured from the upstream artifact."""

    schema_version: Literal["math-external-capture-v2"] = "math-external-capture-v2"
    capture_id: str = ""
    capture_kind: Literal["page_scan_raster", "manual_transcription", "mutable_text_capture"]
    requested_locator: str
    resolved_locator: str
    retrieved_at: datetime
    media_type: str
    content_encoding: str
    byte_length: int
    page_capture_sha256: str
    acquisition_method: Literal[
        "deterministic_pdf_page_rasterization",
        "documented_http_get",
        "manual_transcription",
    ]
    parent_file_sha256: str | None = None
    page_index: int | None = None
    printed_page: str | None = None
    tool: str
    tool_version: str
    redirects: tuple[str, ...] = ()
    license: str
    redistribution: RedistributionStatus
    capture_bytes_stored: bool
    limitations: tuple[str, ...] = ()

    @field_validator(
        "requested_locator",
        "resolved_locator",
        "media_type",
        "content_encoding",
        "tool",
        "tool_version",
        "license",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source capture fields must be non-empty")
        return value

    @field_validator("page_index")
    @classmethod
    def _page(cls, value: int | None) -> int | None:
        if value is not None and (isinstance(value, bool) or value <= 0):
            raise ValueError("capture page index must be positive")
        return value

    @field_validator("byte_length")
    @classmethod
    def _size(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0 or value > MAX_SOURCE_BYTES:
            raise ValueError(f"capture byte length must be between 1 and {MAX_SOURCE_BYTES}")
        return value

    @field_validator("page_capture_sha256", "parent_file_sha256")
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("capture hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> SourceCapture:
        if self.page_capture_sha256 is None:
            raise ValueError("source capture needs a page/capture SHA-256")
        if len(self.redirects) != len(set(self.redirects)):
            raise ValueError("capture redirects must be unique")
        if self.redistribution is RedistributionStatus.ALLOWED and not (self.capture_bytes_stored):
            raise ValueError("allowed redistribution must store the captured bytes")
        if self.capture_kind == "page_scan_raster":
            if self.acquisition_method != "deterministic_pdf_page_rasterization":
                raise ValueError("page scan raster capture has the wrong method")
            if self.parent_file_sha256 is None or self.page_index is None:
                raise ValueError("page scan raster capture needs parent identity")
            if self.media_type not in {"image/png", "application/pdf"}:
                raise ValueError("page scan raster capture must be an image or PDF")
        elif self.capture_kind == "manual_transcription":
            if self.acquisition_method != "manual_transcription":
                raise ValueError("manual transcription capture has the wrong method")
            if self.parent_file_sha256 is not None or self.page_index is not None:
                raise ValueError("manual transcription must not claim a parent page scan")
            if self.media_type != "text/plain":
                raise ValueError("manual transcription capture must be text/plain")
        elif self.capture_kind == "mutable_text_capture":
            if self.acquisition_method != "documented_http_get":
                raise ValueError("mutable text capture has the wrong method")
            if self.parent_file_sha256 is not None or self.page_index is not None:
                raise ValueError("mutable text capture must not claim a parent page scan")
        expected = self.semantic_id
        if self.capture_id and self.capture_id != expected:
            raise ValueError("capture_id does not match semantic identity")
        object.__setattr__(self, "capture_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"capture_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-capture", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class TranscriptionRecord(FrozenModel):
    """Project-authored readable text derived from the committed capture."""

    schema_version: Literal["math-external-transcription-v2"] = "math-external-transcription-v2"
    transcription_id: str = ""
    transcription_path: str
    transcription_sha256: str
    transcription_byte_length: int
    transcription_method: Literal[
        "manual_transcription_from_page_scan",
        "manual_transcription_from_webpage",
        "ocr",
        "text_extraction",
    ]
    extraction_tool: str
    extraction_tool_version: str
    page_capture_sha256: str | None = None
    parent_file_sha256: str | None = None
    line_ending_treatment: Literal["lf", "crlf_to_lf", "none"]
    unicode_normalization: Literal["none", "NFC", "NFKC"]
    page_mapping: str
    warnings: tuple[str, ...] = ()
    text_origin: TextOrigin
    ocr_standing: OcrStanding
    translation_standing: TranslationStanding
    limitations: tuple[str, ...] = ()

    @field_validator(
        "transcription_method",
        "extraction_tool",
        "extraction_tool_version",
        "page_mapping",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("transcription fields must be non-empty")
        return value

    @field_validator("transcription_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("transcription_sha256", "page_capture_sha256", "parent_file_sha256")
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("transcription hashes must be lowercase SHA-256")
        return value

    @field_validator("transcription_byte_length")
    @classmethod
    def _size(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0 or value > MAX_SOURCE_BYTES:
            raise ValueError(f"transcription byte length must be between 1 and {MAX_SOURCE_BYTES}")
        return value

    @model_validator(mode="after")
    def _closure(self) -> TranscriptionRecord:
        if self.text_origin is TextOrigin.OCR and self.ocr_standing not in {
            OcrStanding.EXECUTED,
            OcrStanding.REVIEW_REQUIRED,
            OcrStanding.HUMAN_CONFIRMED,
        }:
            raise ValueError("OCR text origin requires an actual OCR standing")
        if self.text_origin is TextOrigin.TRANSLATED and not (self.translation_standing.used):
            raise ValueError("translated text origin requires translation standing")
        if (
            self.transcription_method
            in {
                "manual_transcription_from_page_scan",
                "manual_transcription_from_webpage",
            }
            and self.text_origin is TextOrigin.OCR
        ):
            raise ValueError("a manual transcription cannot claim OCR text origin")
        if self.transcription_method == "ocr" and self.text_origin not in {
            TextOrigin.OCR,
            TextOrigin.EXTRACTED,
        }:
            raise ValueError("OCR transcription must use an OCR or extracted text origin")
        if self.translation_standing.used and (
            self.translation_standing.translation_sha256 is None
        ):
            raise ValueError("used translation needs a transcription hash")
        expected = self.semantic_id
        if self.transcription_id and self.transcription_id != expected:
            raise ValueError("transcription_id does not match semantic identity")
        object.__setattr__(self, "transcription_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"transcription_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-transcription", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class NormalizedSource(FrozenModel):
    normalized_text_path: str
    normalized_sha256: str
    normalization_policy: str
    line_ending_treatment: Literal["lf", "crlf_to_lf", "none"]
    unicode_normalization: Literal["none", "NFC", "NFKC"]
    page_mapping: str
    source_transcription_sha256: str
    warnings: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    @field_validator(
        "normalized_text_path",
        "normalization_policy",
        "page_mapping",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("normalized source fields must be non-empty")
        return value

    @field_validator("normalized_text_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("normalized_sha256", "source_transcription_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("normalized source hashes must be lowercase SHA-256")
        return value


class SourceLineageStep(FrozenModel):
    sequence: int
    operation: SourceLineageOperation
    input_sha256: str | None = None
    output_sha256: str
    output_id: str | None = None
    tool: str
    tool_version: str
    locator: str | None = None
    limitations: tuple[str, ...] = ()

    @field_validator("sequence")
    @classmethod
    def _sequence(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("lineage sequence must be positive")
        return value

    @field_validator("input_sha256", "output_sha256")
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("lineage hashes must be lowercase SHA-256")
        return value

    @field_validator("tool", "tool_version")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("lineage tool fields must be non-empty")
        return value


class SourceLineage(FrozenModel):
    schema_version: Literal["math-external-lineage-v1"] = "math-external-lineage-v1"
    lineage_id: str = ""
    parent_file_sha256: str
    page_capture_sha256: str
    transcription_sha256: str
    normalized_sha256: str
    steps: tuple[SourceLineageStep, ...]
    limitations: tuple[str, ...] = ()

    @field_validator(
        "parent_file_sha256",
        "page_capture_sha256",
        "transcription_sha256",
        "normalized_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("lineage hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _chain(self) -> SourceLineage:
        if not self.steps:
            raise ValueError("source lineage needs steps")
        previous: str | None = None
        for index, step in enumerate(self.steps, start=1):
            if step.sequence != index:
                raise ValueError("source lineage steps must be consecutively sequenced")
            if step.input_sha256 != previous:
                raise ValueError("source lineage hash chain is broken")
            previous = step.output_sha256
        if self.steps[0].input_sha256 is not None:
            raise ValueError("source lineage must begin from an external input")
        outputs = {step.output_sha256 for step in self.steps}
        if self.parent_file_sha256 not in outputs:
            raise ValueError("source lineage does not contain the parent file hash")
        if self.page_capture_sha256 not in outputs:
            raise ValueError("source lineage does not contain the page capture hash")
        if self.transcription_sha256 not in outputs:
            raise ValueError("source lineage does not contain the transcription hash")
        if self.normalized_sha256 not in outputs:
            raise ValueError("source lineage does not contain the normalized text hash")
        if self.steps[-1].operation is not SourceLineageOperation.SPAN_SELECTION:
            raise ValueError("source lineage must end with span selection")
        expected = self.semantic_id
        if self.lineage_id and self.lineage_id != expected:
            raise ValueError("lineage_id does not match semantic identity")
        object.__setattr__(self, "lineage_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"lineage_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-lineage", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class SourceIntegrityDimensions(FrozenModel):
    """Independent integrity and correspondence dimensions; never one score."""

    capture_integrity: IntegrityStatus
    transcription_integrity: IntegrityStatus
    transcription_fidelity_to_capture: IntegrityStatus
    upstream_source_fidelity: IntegrityStatus
    statement_correspondence: StatementCorrespondenceStanding
    semantic_equivalence: Literal["not_established"] = "not_established"

    @model_validator(mode="after")
    def _dimensions(self) -> SourceIntegrityDimensions:
        if (
            self.statement_correspondence
            is StatementCorrespondenceStanding.PROJECT_AUTHORED_INTERPRETATION
            and self.semantic_equivalence != "not_established"
        ):
            raise ValueError(
                "a project-authored interpretation cannot establish semantic equivalence"
            )
        return self


class ExternalSourceRecord(FrozenModel):
    schema_version: Literal["math-external-source-v2"] = "math-external-source-v2"
    source_manifest_id: str = ""
    source_id: str
    classification: SourceClassification
    upstream: UpstreamArtifact
    artifact: SourceArtifact
    capture: SourceCapture
    transcription: TranscriptionRecord
    normalized: NormalizedSource
    lineage: SourceLineage
    fidelity: SourceIntegrityDimensions
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("source_id")
    @classmethod
    def _source_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_id must be non-empty")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ExternalSourceRecord:
        if self.artifact.content_sha256 != self.capture.page_capture_sha256:
            raise ValueError("source artifact hash does not match capture hash")
        if self.artifact.media_type != self.capture.media_type:
            raise ValueError("source artifact media type does not match capture")
        if self.artifact.license != self.upstream.rights.license_summary:
            raise ValueError("source artifact license does not match rights assessment")
        if (
            self.artifact.redistribution
            != self.upstream.rights.project_redistribution_decision.value
        ):
            raise ValueError("source redistribution does not match rights assessment")
        if self.artifact.retrieved_at != self.capture.retrieved_at:
            raise ValueError("source retrieved_at does not match capture")
        if self.artifact.retrieved_at != self.upstream.retrieved_at:
            raise ValueError("source retrieved_at does not match upstream")
        if self.artifact.canonical_url != self.upstream.file_page_url:
            raise ValueError("source artifact URL does not match upstream file page")
        if self.capture.capture_kind == "page_scan_raster":
            if self.capture.parent_file_sha256 != self.upstream.file_sha256:
                raise ValueError("capture parent hash does not match upstream file hash")
            if self.capture.page_index != self.upstream.page_index:
                raise ValueError("capture page index does not match upstream page index")
            if self.capture.printed_page != self.upstream.printed_page:
                raise ValueError("capture printed page does not match upstream printed page")
        if self.transcription.page_capture_sha256 != self.capture.page_capture_sha256:
            raise ValueError("transcription does not bind the page capture")
        if self.transcription.parent_file_sha256 not in {
            None,
            self.upstream.file_sha256,
        }:
            raise ValueError("transcription binds a different upstream parent file")
        if (
            self.transcription.translation_standing.used
            and self.transcription.translation_standing.translation_sha256
            != self.normalized.normalized_sha256
        ):
            raise ValueError("translation text hash must match the normalized source text")
        if self.normalized.source_transcription_sha256 != self.transcription.transcription_sha256:
            raise ValueError("normalized source does not bind the transcription")
        if self.lineage.parent_file_sha256 != self.upstream.file_sha256:
            raise ValueError("lineage parent hash does not match upstream")
        if self.lineage.page_capture_sha256 != self.capture.page_capture_sha256:
            raise ValueError("lineage page hash does not match capture")
        if self.lineage.transcription_sha256 != self.transcription.transcription_sha256:
            raise ValueError("lineage transcription hash does not match transcription")
        if self.lineage.normalized_sha256 != self.normalized.normalized_sha256:
            raise ValueError("lineage normalized hash does not match normalized source")
        if (
            self.capture.capture_kind == "manual_transcription"
            and self.fidelity.capture_integrity is IntegrityStatus.VERIFIED
        ):
            raise ValueError("a manual transcription cannot be verified as raw external capture")
        if (
            self.capture.acquisition_method == "manual_transcription"
            and self.fidelity.upstream_source_fidelity is IntegrityStatus.VERIFIED
        ):
            raise ValueError("manual transcription cannot establish upstream source fidelity")
        if (
            self.transcription.transcription_method
            in {
                "manual_transcription_from_page_scan",
                "manual_transcription_from_webpage",
            }
            and self.fidelity.transcription_fidelity_to_capture is IntegrityStatus.VERIFIED
        ):
            raise ValueError(
                "manual transcription cannot establish transcription-to-capture fidelity"
            )
        if (
            self.upstream.revision.kind is RevisionKind.MUTABLE_UNVERSIONED_CAPTURE
            and self.fidelity.upstream_source_fidelity is IntegrityStatus.VERIFIED
        ):
            raise ValueError("a mutable unversioned capture cannot establish upstream fidelity")
        if (
            not self.upstream.parent_bytes_committed
            and self.fidelity.upstream_source_fidelity is IntegrityStatus.VERIFIED
        ):
            raise ValueError("upstream fidelity needs the complete parent bytes to be committed")
        expected = self.semantic_id
        if self.source_manifest_id and self.source_manifest_id != expected:
            raise ValueError("source_manifest_id does not match semantic identity")
        object.__setattr__(self, "source_manifest_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"source_manifest_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-source", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ExternalSourceSpan(FrozenModel):
    schema_version: Literal["math-external-span-v2"] = "math-external-span-v2"
    external_span_id: str = ""
    source_manifest_id: str
    lineage_id: str
    span: SourceSpan
    page: str
    pdf_page_index: int
    section: str
    theorem_locator: str
    start_offset: int
    end_offset: int
    parent_file_sha256: str
    page_capture_sha256: str
    transcription_sha256: str
    normalized_sha256: str
    extraction_method: str
    ocr_standing: OcrStanding
    translation_standing: TranslationStanding
    normalization_policy: str
    limitations: tuple[str, ...] = ()

    @field_validator(
        "source_manifest_id",
        "lineage_id",
        "page",
        "section",
        "theorem_locator",
        "extraction_method",
        "normalization_policy",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("external source span fields must be non-empty")
        return value

    @field_validator(
        "parent_file_sha256",
        "page_capture_sha256",
        "transcription_sha256",
        "normalized_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("external span hashes must be lowercase SHA-256")
        return value

    @field_validator("pdf_page_index")
    @classmethod
    def _page(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("span PDF page index must be positive")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ExternalSourceSpan:
        if self.start_offset < 0 or self.end_offset < self.start_offset:
            raise ValueError("source span offsets are invalid")
        if self.end_offset - self.start_offset != len(self.span.text):
            raise ValueError("source span offsets do not cover the span text")
        if self.span.text_sha256 != self.normalized_sha256:
            raise ValueError("source span text hash does not match normalized hash")
        expected = self.semantic_id
        if self.external_span_id and self.external_span_id != expected:
            raise ValueError("external_span_id does not match semantic identity")
        object.__setattr__(self, "external_span_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"external_span_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-span", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class FormalizationScopeKind(StrEnum):
    MAIN_CLAIM = "main_claim"
    SUPPORTING_RESULT = "supporting_result"
    PARTIAL_CLAIM = "partial_claim"
    COMPARATOR_ONLY = "comparator_only"


class FormalClaimKind(StrEnum):
    MAIN_THEOREM = "main_theorem"
    SUPPORTING_LEMMA = "supporting_lemma"
    PARTIAL_STATEMENT = "partial_statement"
    COMPARATOR = "comparator"


class FormalProofStatus(StrEnum):
    NOT_ATTEMPTED = "not_attempted"
    ATTEMPTED = "attempted"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NOT_INSTALLED = "not_installed"


_SCOPE_KIND = {
    FormalizationScopeKind.MAIN_CLAIM: FormalClaimKind.MAIN_THEOREM,
    FormalizationScopeKind.SUPPORTING_RESULT: FormalClaimKind.SUPPORTING_LEMMA,
    FormalizationScopeKind.PARTIAL_CLAIM: FormalClaimKind.PARTIAL_STATEMENT,
    FormalizationScopeKind.COMPARATOR_ONLY: FormalClaimKind.COMPARATOR,
}


class FormalizationScope(FrozenModel):
    schema_version: Literal["math-formalization-scope-v1"] = "math-formalization-scope-v1"
    formalization_scope_id: str = ""
    source_manifest_id: str
    source_span_id: str
    external_claim_id: str
    formal_claim_kind: FormalClaimKind | None = None
    formal_claim_id: str | None = None
    claim_fingerprint: str
    formal_source_sha256: str | None = None
    proof_system: str | None = None
    proof_status: FormalProofStatus
    scope: FormalizationScopeKind
    included_assumptions: tuple[str, ...] = ()
    excluded_assumptions: tuple[str, ...] = ()
    domain: str
    quantifiers: tuple[Quantifier, ...] = ()
    definitions: tuple[str, ...] = ()
    side_conditions: tuple[str, ...] = ()
    relationship_to_external_claim: str
    unresolved_equivalence_obligations: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "source_manifest_id",
        "source_span_id",
        "external_claim_id",
        "domain",
        "relationship_to_external_claim",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("formalization scope fields must be non-empty")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("formalization claim fingerprint must be SHA-256")
        return value

    @field_validator("formal_source_sha256")
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("formal source hash must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> FormalizationScope:
        expected_kind = _SCOPE_KIND[self.scope]
        if self.formal_claim_kind is not None and self.formal_claim_kind is not expected_kind:
            raise ValueError("formal claim kind does not match declared scope")
        if self.proof_status is not FormalProofStatus.NOT_ATTEMPTED:
            if self.formal_claim_kind is None:
                raise ValueError("an attempted proof needs a formal claim kind")
            if not self.formal_claim_id or not self.formal_source_sha256:
                raise ValueError("an attempted proof needs a formal claim and source hash")
            if not self.proof_system:
                raise ValueError("an attempted proof needs a proof system")
        if self.proof_status is FormalProofStatus.ACCEPTED and self.formal_claim_kind is not (
            expected_kind
        ):
            raise ValueError("accepted proof must match the declared scope")
        expected = self.semantic_id
        if self.formalization_scope_id and self.formalization_scope_id != expected:
            raise ValueError("formalization_scope_id does not match semantic identity")
        object.__setattr__(self, "formalization_scope_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"formalization_scope_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("formalization-scope", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ReviewDimension(StrEnum):
    SOURCE_INTEGRITY = "source_integrity"
    UPSTREAM_SOURCE_FIDELITY = "upstream_source_fidelity"
    TRANSCRIPTION_FIDELITY = "transcription_fidelity"
    STATEMENT_CORRESPONDENCE = "statement_correspondence"
    MATHEMATICAL_ARGUMENT = "mathematical_argument"
    FORMAL_PROOF = "formal_proof"
    PROOF_DIGESTION = "proof_digestion"
    CITATION_CONTEXT = "citation_context"
    NOVELTY_OR_PRIORITY = "novelty_or_priority"
    INDEPENDENT_REPRODUCTION = "independent_reproduction"
    EMPIRICAL_ADEQUACY = "empirical_adequacy"
    GOVERNANCE = "governance"


class ReviewOutcome(StrEnum):
    NOT_EVALUATED = "not_evaluated"
    PASSED = "passed"
    QUALIFIED = "qualified"
    FAILED = "failed"
    DISPUTED = "disputed"


class ReviewerType(StrEnum):
    HUMAN = "human"
    AUTOMATION = "automation"
    ORGANIZATION = "organization"
    NONE = "none"


class AutomationAssistance(StrEnum):
    NONE = "none"
    ASSISTED = "assisted"
    FULL = "full"


class IdentityEvidence(StrEnum):
    NONE = "none"
    CLAIMED = "claimed"
    VERIFIED = "verified"


class ReviewSupersession(StrEnum):
    CURRENT = "current"
    SUPERSEDED = "superseded"


class ReviewRecord(FrozenModel):
    schema_version: Literal["math-review-record-v2"] = "math-review-record-v2"
    review_id: str = ""
    source_manifest_id: str
    parent_file_sha256: str | None = None
    page_capture_sha256: str | None = None
    transcription_sha256: str
    normalized_sha256: str
    span_ids: tuple[str, ...]
    claim_fingerprint: str
    formalization_scope_id: str | None = None
    proof_artifact_sha256: str | None = None
    repair_proposal_id: str | None = None
    dimension: ReviewDimension
    outcome: ReviewOutcome
    method: str
    reviewer: str
    reviewer_type: ReviewerType
    declared_expertise: str
    automation_assistance: AutomationAssistance
    human_inspected: str
    identity_evidence: IdentityEvidence
    conflicts: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    supersedes_review_id: str | None = None
    supersession_status: ReviewSupersession = ReviewSupersession.CURRENT
    provenance: tuple[str, ...] = ()
    created_at: datetime

    @field_validator(
        "source_manifest_id",
        "method",
        "reviewer",
        "declared_expertise",
        "human_inspected",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("review record fields must be non-empty")
        return value

    @field_validator(
        "parent_file_sha256",
        "page_capture_sha256",
        "transcription_sha256",
        "normalized_sha256",
        "claim_fingerprint",
    )
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("review record hashes must be lowercase SHA-256")
        return value

    @field_validator("proof_artifact_sha256")
    @classmethod
    def _optional_hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("proof artifact hash must be lowercase SHA-256")
        return value

    @field_validator("span_ids")
    @classmethod
    def _spans(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("review record needs exact source spans")
        if len(value) != len(set(value)):
            raise ValueError("review span IDs must be unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ReviewRecord:
        if self.outcome in {ReviewOutcome.PASSED, ReviewOutcome.QUALIFIED}:
            if self.reviewer_type is ReviewerType.NONE:
                raise ValueError("a passed or qualified review needs a reviewer type")
            if self.automation_assistance is AutomationAssistance.FULL and (
                "automat" not in " ".join(self.limitations).lower()
            ):
                raise ValueError("fully automated review must state its automation limitation")
        if self.reviewer_type is ReviewerType.AUTOMATION and (
            self.automation_assistance is not AutomationAssistance.FULL
        ):
            raise ValueError("automation reviewer must be marked fully assisted")
        if (
            self.reviewer_type is ReviewerType.HUMAN
            and self.automation_assistance is AutomationAssistance.FULL
        ):
            raise ValueError("a fully automated review cannot be presented as human review")
        if (
            self.dimension is ReviewDimension.STATEMENT_CORRESPONDENCE
            and self.outcome in {ReviewOutcome.PASSED, ReviewOutcome.QUALIFIED}
            and (
                self.reviewer_type is not ReviewerType.HUMAN
                or self.identity_evidence is not IdentityEvidence.VERIFIED
                or self.automation_assistance is AutomationAssistance.FULL
            )
        ):
            raise ValueError(
                "statement correspondence needs verified human review; "
                "automation or unverified review cannot qualify it"
            )
        if (
            self.dimension
            in {
                ReviewDimension.UPSTREAM_SOURCE_FIDELITY,
                ReviewDimension.TRANSCRIPTION_FIDELITY,
            }
            and self.outcome in {ReviewOutcome.PASSED, ReviewOutcome.QUALIFIED}
            and (
                self.reviewer_type not in {ReviewerType.HUMAN, ReviewerType.ORGANIZATION}
                or self.identity_evidence is not IdentityEvidence.VERIFIED
            )
        ):
            raise ValueError(
                "source fidelity review needs verified human or institutional evidence"
            )
        if self.supersedes_review_id == self.review_id:
            raise ValueError("a review cannot supersede itself")
        expected = self.semantic_id
        if self.review_id and self.review_id != expected:
            raise ValueError("review_id does not match semantic identity")
        object.__setattr__(self, "review_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"review_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("review", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ReviewRecords(FrozenModel):
    schema_version: Literal["math-review-records-v2"] = "math-review-records-v2"
    review_set_id: str = ""
    reviews: tuple[ReviewRecord, ...]
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> ReviewRecords:
        if not self.reviews:
            raise ValueError("review records must not be empty")
        ids = [item.review_id for item in self.reviews]
        if len(ids) != len(set(ids)):
            raise ValueError("review IDs must be unique")
        known = set(ids)
        superseded = set()
        for item in self.reviews:
            if item.supersedes_review_id is not None:
                if item.supersedes_review_id not in known:
                    raise ValueError("review supersedes an unknown review")
                superseded.add(item.supersedes_review_id)
        if any(
            item.supersession_status is ReviewSupersession.CURRENT
            for item in self.reviews
            if item.review_id in superseded
        ):
            raise ValueError("a superseded review cannot remain current")
        expected = self.semantic_id
        if self.review_set_id and self.review_set_id != expected:
            raise ValueError("review_set_id does not match semantic identity")
        object.__setattr__(self, "review_set_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"review_set_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("review-set", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RevisionEventType(StrEnum):
    CREATED = "created"
    CLARIFIED = "clarified"
    CITATION_ADDED = "citation_added"
    PROOF_REPAIRED = "proof_repaired"
    STATEMENT_NARROWED = "statement_narrowed"
    STATEMENT_STRENGTHENED = "statement_strengthened"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"
    RESTORED = "restored"


class RevisionRecordKind(StrEnum):
    UPSTREAM_SOURCE = "upstream_source"
    RIGHTS_ASSESSMENT = "rights_assessment"
    PAGE_CAPTURE = "page_capture"
    TRANSCRIPTION = "transcription"
    NORMALIZED_TEXT = "normalized_text"
    SOURCE_ARTIFACT = "source_artifact"
    SOURCE_SPAN = "source_span"
    INTERPRETATION = "interpretation"
    CLAIM = "claim"
    FORMALIZATION_SCOPE = "formalization_scope"
    REVIEW_RECORD = "review_record"
    REPAIR_PROPOSAL = "repair_proposal"
    DOSSIER = "dossier"
    NOTEBOOK_PROJECTION = "notebook_projection"


class RevisionChange(FrozenModel):
    record_kind: RevisionRecordKind
    old_id: str | None = None
    new_id: str | None = None
    old_sha256: str | None = None
    new_sha256: str | None = None
    affected_fields: tuple[str, ...] = ()

    @field_validator("old_sha256", "new_sha256")
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("revision change hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _change(self) -> RevisionChange:
        if self.old_id is None and self.new_id is None:
            raise ValueError("revision change needs an old or new record")
        if (
            self.old_id is not None
            and self.new_id is not None
            and self.old_id == self.new_id
            and self.old_sha256 == self.new_sha256
        ):
            raise ValueError("revision change does not change the record")
        return self


class RevisionEvent(FrozenModel):
    schema_version: Literal["math-revision-event-v1"] = "math-revision-event-v1"
    event_id: str = ""
    sequence: int
    predecessor_event_id: str | None = None
    event_type: RevisionEventType
    rationale: str
    changes: tuple[RevisionChange, ...]
    affected_dependents: tuple[str, ...] = ()
    contributor_credit: tuple[str, ...] = ()
    review_ids: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    created_at: datetime

    @field_validator("sequence")
    @classmethod
    def _sequence(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("revision sequence must be positive")
        return value

    @field_validator("rationale")
    @classmethod
    def _rationale(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("revision rationale must be non-empty")
        return value

    @model_validator(mode="after")
    def _event(self) -> RevisionEvent:
        if not self.changes:
            raise ValueError("revision event needs at least one change")
        ids = [item.new_id or item.old_id for item in self.changes]
        if len(ids) != len(set(ids)):
            raise ValueError("revision event changes must be unique")
        expected = self.semantic_id
        if self.event_id and self.event_id != expected:
            raise ValueError("event_id does not match semantic identity")
        object.__setattr__(self, "event_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"event_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("revision-event", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RevisionLedger(FrozenModel):
    schema_version: Literal["math-revision-ledger-v1"] = "math-revision-ledger-v1"
    ledger_id: str = ""
    events: tuple[RevisionEvent, ...]
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _chain(self) -> RevisionLedger:
        if not self.events:
            raise ValueError("revision ledger needs events")
        previous_id: str | None = None
        active = False
        created_seen = False
        for index, event in enumerate(self.events, start=1):
            if event.sequence != index:
                raise ValueError("revision events must be consecutively sequenced")
            if event.predecessor_event_id != previous_id:
                raise ValueError("revision predecessor chain is broken")
            if event.event_type is RevisionEventType.CREATED:
                if created_seen or index != 1:
                    raise ValueError("created must be the first and only creation event")
                created_seen = True
                active = True
            elif event.event_type in {
                RevisionEventType.SUPERSEDED,
                RevisionEventType.WITHDRAWN,
            }:
                if not active:
                    raise ValueError("cannot withdraw or supersede an inactive source")
                active = False
            elif event.event_type is RevisionEventType.RESTORED:
                if active:
                    raise ValueError("cannot restore an active source")
                active = True
            elif not active:
                raise ValueError("inactive source needs a restoration event")
            previous_id = event.event_id
        expected = self.semantic_id
        if self.ledger_id and self.ledger_id != expected:
            raise ValueError("ledger_id does not match semantic identity")
        object.__setattr__(self, "ledger_id", expected)
        return self

    @property
    def current_status(self) -> str:
        last = self.events[-1].event_type
        if last in {RevisionEventType.WITHDRAWN, RevisionEventType.SUPERSEDED}:
            return "inactive"
        return "active"

    @property
    def is_active(self) -> bool:
        return self.current_status == "active"

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"ledger_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("revision-ledger", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairStatus(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED_BY_PROJECT = "accepted_by_project"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


class ClaimDelta(FrozenModel):
    changed_fields: tuple[str, ...] = ()
    statement_changed: bool = False
    domain_changed: bool = False
    conclusion_changed: bool = False
    quantifiers_added: tuple[str, ...] = ()
    quantifiers_removed: tuple[str, ...] = ()
    quantifiers_changed: tuple[str, ...] = ()
    assumptions_added: tuple[str, ...] = ()
    assumptions_removed: tuple[str, ...] = ()
    assumptions_changed: tuple[str, ...] = ()
    definitions_added: tuple[str, ...] = ()
    definitions_removed: tuple[str, ...] = ()
    definitions_changed: tuple[str, ...] = ()
    direction: Literal["narrowed", "strengthened", "equivalent_wording", "mixed", "unspecified"] = (
        "unspecified"
    )

    @model_validator(mode="after")
    def _declared(self) -> ClaimDelta:
        if self.changed_fields and self.direction == "equivalent_wording":
            raise ValueError("a changed claim cannot be declared equivalent wording")
        if self.changed_fields and self.direction == "unspecified":
            raise ValueError("a changed claim needs an explicit direction")
        if not self.changed_fields and self.direction != "equivalent_wording":
            raise ValueError("an unchanged claim can only be equivalent wording")
        return self


def _quantifier_key(item) -> tuple[str, str, str, tuple[str, ...]]:
    return (item.kind, item.variable, item.domain, tuple(item.restrictions))


def _assumption_key(item) -> tuple[str, str, str]:
    return (item.assumption_id, item.canonical_formulation, item.role.value)


def compute_claim_delta(original: Claim, proposed: Claim) -> ClaimDelta:
    """Compute the exact declared statement delta between two claims."""

    original_quantifiers = {_quantifier_key(item): item for item in original.quantifiers}
    proposed_quantifiers = {_quantifier_key(item): item for item in proposed.quantifiers}
    q_added = tuple(
        sorted(f"{k[1]}:{k[0]}" for k in proposed_quantifiers.keys() - original_quantifiers.keys())
    )
    q_removed = tuple(
        sorted(f"{k[1]}:{k[0]}" for k in original_quantifiers.keys() - proposed_quantifiers.keys())
    )
    q_changed = tuple(
        sorted(
            f"{key[1]}:{key[0]}"
            for key in original_quantifiers.keys() & proposed_quantifiers.keys()
            if original_quantifiers[key].model_dump(mode="json")
            != proposed_quantifiers[key].model_dump(mode="json")
        )
    )

    original_assumptions = {_assumption_key(item): item for item in original.assumptions}
    proposed_assumptions = {_assumption_key(item): item for item in proposed.assumptions}
    a_added = tuple(sorted(k[0] for k in proposed_assumptions.keys() - original_assumptions.keys()))
    a_removed = tuple(
        sorted(k[0] for k in original_assumptions.keys() - proposed_assumptions.keys())
    )
    a_changed = tuple(
        sorted(
            k[0]
            for k in original_assumptions.keys() & proposed_assumptions.keys()
            if original_assumptions[k].model_dump(mode="json")
            != proposed_assumptions[k].model_dump(mode="json")
        )
    )

    d_added = tuple(sorted(set(proposed.definitions) - set(original.definitions)))
    d_removed = tuple(sorted(set(original.definitions) - set(proposed.definitions)))
    d_changed = tuple(
        sorted(
            key
            for key in set(original.definitions) & set(proposed.definitions)
            if original.definitions[key] != proposed.definitions[key]
        )
    )
    statement_changed = (
        original.human_statement != proposed.human_statement
        or original.canonical_formulation != proposed.canonical_formulation
    )
    domain_changed = original.domain != proposed.domain
    conclusion_changed = (
        original.canonical_formulation != proposed.canonical_formulation
        or original.human_statement != proposed.human_statement
    )
    changed_fields = tuple(
        field
        for field, changed in (
            ("human_statement", original.human_statement != proposed.human_statement),
            (
                "canonical_formulation",
                original.canonical_formulation != proposed.canonical_formulation,
            ),
            ("domain", domain_changed),
            ("quantifiers", bool(q_added or q_removed or q_changed)),
            ("assumptions", bool(a_added or a_removed or a_changed)),
            ("definitions", bool(d_added or d_removed or d_changed)),
        )
        if changed
    )
    return ClaimDelta(
        changed_fields=changed_fields,
        statement_changed=statement_changed,
        domain_changed=domain_changed,
        conclusion_changed=conclusion_changed,
        quantifiers_added=q_added,
        quantifiers_removed=q_removed,
        quantifiers_changed=q_changed,
        assumptions_added=a_added,
        assumptions_removed=a_removed,
        assumptions_changed=a_changed,
        definitions_added=d_added,
        definitions_removed=d_removed,
        definitions_changed=d_changed,
        direction="mixed" if changed_fields else "equivalent_wording",
    )


class RepairProposal(FrozenModel):
    schema_version: Literal["math-repair-proposal-v1"] = "math-repair-proposal-v1"
    proposal_id: str = ""
    source_manifest_id: str
    source_span_id: str
    original_claim_id: str
    original_claim_version: str
    original_claim_fingerprint: str
    proposed_claim: Claim
    delta: ClaimDelta
    defect_classification: str
    rationale: str
    supporting_evidence_ids: tuple[str, ...] = ()
    new_verification_obligations: tuple[str, ...] = ()
    correspondence_obligations: tuple[str, ...] = ()
    review_standing: ReviewOutcome = ReviewOutcome.NOT_EVALUATED
    status: RepairStatus = RepairStatus.PROPOSED
    external_acceptance: Literal["not_claimed"] = "not_claimed"
    publisher_acceptance: Literal["not_claimed"] = "not_claimed"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    created_at: datetime

    @field_validator(
        "source_manifest_id",
        "source_span_id",
        "original_claim_id",
        "original_claim_version",
        "defect_classification",
        "rationale",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("repair proposal fields must be non-empty")
        return value

    @field_validator("original_claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("original claim fingerprint must be SHA-256")
        return value

    @model_validator(mode="after")
    def _repair(self) -> RepairProposal:
        if (
            self.proposed_claim.claim_id == self.original_claim_id
            and self.proposed_claim.version == self.original_claim_version
        ):
            raise ValueError("repair must be a separately versioned claim")
        if self.proposed_claim.fingerprint == self.original_claim_fingerprint:
            raise ValueError("repair must change the claim fingerprint")
        if not self.delta.changed_fields:
            raise ValueError("repair must declare a non-empty mathematical delta")
        if self.status is RepairStatus.ACCEPTED_BY_PROJECT and (
            self.review_standing is ReviewOutcome.NOT_EVALUATED
        ):
            raise ValueError("project acceptance needs a review standing")
        expected = self.semantic_id
        if self.proposal_id and self.proposal_id != expected:
            raise ValueError("proposal_id does not match semantic identity")
        object.__setattr__(self, "proposal_id", expected)
        return self

    def validate_against(self, original: Claim) -> None:
        if original.claim_id != self.original_claim_id or original.version != (
            self.original_claim_version
        ):
            raise ExternalSourceError("repair original claim identity mismatch")
        if original.fingerprint != self.original_claim_fingerprint:
            raise ExternalSourceError("repair original claim fingerprint mismatch")
        computed = compute_claim_delta(original, self.proposed_claim)
        for field in type(computed).model_fields:
            if field == "direction":
                continue
            if getattr(self.delta, field) != getattr(computed, field):
                raise ExternalSourceError("repair delta does not match the actual claim delta")

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"proposal_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("repair-proposal", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairPlan(FrozenModel):
    schema_version: Literal["math-repair-plan-v1"] = "math-repair-plan-v1"
    repair_plan_id: str = ""
    proposals: tuple[RepairProposal, ...] = ()
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _ids(self) -> RepairPlan:
        ids = [item.proposal_id for item in self.proposals]
        if len(ids) != len(set(ids)):
            raise ValueError("repair proposal IDs must be unique")
        expected = self.semantic_id
        if self.repair_plan_id and self.repair_plan_id != expected:
            raise ValueError("repair_plan_id does not match semantic identity")
        object.__setattr__(self, "repair_plan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"repair_plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("repair-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class SourceProcessingStatus(StrEnum):
    CAPTURED = "captured"
    SPAN_ANCHORED = "span_anchored"
    REVIEW_REQUIRED = "review_required"
    UNAVAILABLE = "unavailable"
    INVALID = "invalid"


class ExternalPilotPlan(FrozenModel):
    schema_version: Literal["math-external-pilot-plan-v2"] = "math-external-pilot-plan-v2"
    plan_id: str = ""
    investigation_id: str
    pilot_id: str
    source_manifest_path: str
    expected_source_manifest_id: str
    expected_parent_file_sha256: str
    expected_page_capture_sha256: str
    expected_transcription_sha256: str
    expected_statement_correspondence: StatementCorrespondenceStanding
    expected_semantic_equivalence: Literal["not_established"] = "not_established"
    source_span_path: str
    expected_external_span_id: str
    claim_path: str
    expected_claim_id: str
    expected_claim_version: str
    expected_claim_fingerprint: str
    communication_path: str
    expected_communication_id: str
    profile_path: str
    expected_profile_id: str
    formalization_scope_path: str
    expected_formalization_scope_id: str
    review_records_path: str
    expected_review_set_id: str
    revision_ledger_path: str
    expected_revision_ledger_id: str
    repair_plan_path: str
    expected_repair_plan_id: str
    notebook_plan_path: str
    expected_notebook_plan_id: str
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "investigation_id",
        "pilot_id",
        "expected_source_manifest_id",
        "expected_parent_file_sha256",
        "expected_page_capture_sha256",
        "expected_transcription_sha256",
        "expected_external_span_id",
        "expected_claim_id",
        "expected_claim_version",
        "expected_communication_id",
        "expected_profile_id",
        "expected_formalization_scope_id",
        "expected_review_set_id",
        "expected_revision_ledger_id",
        "expected_repair_plan_id",
        "expected_notebook_plan_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("external pilot plan identity fields must be non-empty")
        return value

    @field_validator(
        "source_manifest_path",
        "source_span_path",
        "claim_path",
        "communication_path",
        "profile_path",
        "formalization_scope_path",
        "review_records_path",
        "revision_ledger_path",
        "repair_plan_path",
        "notebook_plan_path",
    )
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "expected_parent_file_sha256",
        "expected_page_capture_sha256",
        "expected_transcription_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("expected source hashes must be lowercase SHA-256")
        return value

    @field_validator("expected_claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("expected claim fingerprint must be SHA-256")
        return value

    @model_validator(mode="after")
    def _plan(self) -> ExternalPilotPlan:
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        paths = (
            self.source_manifest_path,
            self.source_span_path,
            self.claim_path,
            self.communication_path,
            self.profile_path,
            self.formalization_scope_path,
            self.review_records_path,
            self.revision_ledger_path,
            self.repair_plan_path,
            self.notebook_plan_path,
        )
        if len(paths) != len(set(paths)):
            raise ValueError("external pilot plan paths must be unique")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-pilot-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ExternalNotebookPlan(FrozenModel):
    schema_version: Literal["math-external-notebook-plan-v1"] = "math-external-notebook-plan-v1"
    notebook_plan_id: str = ""
    investigation_id: str
    pilot_id: str
    title: str
    subtitle: str
    output_filename: str = "math-val01-p5.ipynb"
    execution_policy: NotebookExecutionPolicy = Field(default_factory=NotebookExecutionPolicy)
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("investigation_id", "pilot_id", "title", "subtitle")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("external notebook plan fields must be non-empty")
        return value

    @field_validator("output_filename")
    @classmethod
    def _filename(cls, value: str) -> str:
        if (
            not value
            or "/" in value
            or "\\" in value
            or value.startswith(".")
            or not value.endswith(".ipynb")
        ):
            raise ValueError("external notebook output must be a bare .ipynb filename")
        return value

    @model_validator(mode="after")
    def _id(self) -> ExternalNotebookPlan:
        expected = self.semantic_id
        if self.notebook_plan_id and self.notebook_plan_id != expected:
            raise ValueError("notebook_plan_id does not match semantic identity")
        object.__setattr__(self, "notebook_plan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"notebook_plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-notebook-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class DependencyKind(StrEnum):
    SOURCE_MANIFEST = "source_manifest"
    UPSTREAM_SOURCE = "upstream_source"
    PAGE_CAPTURE = "page_capture"
    TRANSCRIPTION = "transcription"
    SOURCE_ARTIFACT = "source_artifact"
    SOURCE_SPAN = "source_span"
    RECONSTRUCTION = "reconstruction"
    FORMAL_SOURCE = "formal_source"
    EXECUTION_RESULT = "execution_result"
    STATEMENT_AUDIT = "statement_audit"
    KERNEL_DEPENDENCIES = "kernel_dependencies"
    P6_REFERENCE = "p6_reference"
    REPAIR_TARGET = "repair_target"
    REPAIR_PROPOSAL = "repair_proposal"
    REPAIR_CONTROL = "repair_control"
    PREMISE_SATISFIABILITY = "premise_satisfiability"
    REPAIR_EVALUATION = "repair_evaluation"
    REPAIR_COMPARISON = "repair_comparison"
    REPAIR_DECISION = "repair_decision"
    INTERPRETATION = "interpretation"
    CLAIM = "claim"
    FORMALIZATION_SCOPE = "formalization_scope"
    REVIEW_RECORD = "review_record"
    REVISION_LEDGER = "revision_ledger"
    DOSSIER = "dossier"
    NOTEBOOK_PROJECTION = "notebook_projection"
    EXTERNAL_REPOSITORY = "external_repository"
    EXTERNAL_SOURCE_FILE = "external_source_file"
    EXTERNAL_TOOLCHAIN = "external_toolchain"
    EXTERNAL_CHALLENGE = "external_challenge"
    EXTERNAL_SOLUTION = "external_solution"
    EXTERNAL_KERNEL_RESULT = "external_kernel_result"
    EXTERNAL_COMPARATOR_CONFIG = "external_comparator_config"
    EXTERNAL_COMPARATOR_RESULT = "external_comparator_result"
    EXTERNAL_STATUS_RECORD = "external_status_record"
    EXTERNAL_CATALOGUE = "external_catalogue"
    EXTERNAL_DOCUMENTATION = "external_documentation"
    EXTERNAL_ASSESSMENT = "external_assessment"
    EXTERNAL_RECONCILIATION = "external_reconciliation"
    VALIDATION_VECTOR = "validation_vector"
    P8_DOSSIER = "p8_dossier"


class DependencyNode(FrozenModel):
    node_id: str
    kind: DependencyKind
    content_hash: str
    status: Literal["current", "stale", "inapplicable"] = "current"

    @field_validator("node_id", "content_hash")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("dependency node fields must be non-empty")
        return value


class DependencyEdge(FrozenModel):
    source_id: str
    target_id: str
    relation: str = "depends_on"

    @field_validator("source_id", "target_id", "relation")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("dependency edge fields must be non-empty")
        return value


class DependencyGraph(FrozenModel):
    schema_version: Literal["math-dependency-graph-v1"] = "math-dependency-graph-v1"
    graph_id: str = ""
    nodes: tuple[DependencyNode, ...]
    edges: tuple[DependencyEdge, ...]
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _graph(self) -> DependencyGraph:
        ids = [item.node_id for item in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("dependency node IDs must be unique")
        known = set(ids)
        for edge in self.edges:
            if edge.source_id not in known or edge.target_id not in known:
                raise ValueError("dependency edge references an unknown node")
        if len(self.edges) != len({(e.source_id, e.target_id, e.relation) for e in self.edges}):
            raise ValueError("dependency edges must be unique")
        expected = self.semantic_id
        if self.graph_id and self.graph_id != expected:
            raise ValueError("graph_id does not match semantic identity")
        object.__setattr__(self, "graph_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"graph_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("dependency-graph", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class Mutation(FrozenModel):
    node_id: str
    old_hash: str | None = None
    new_hash: str | None = None
    description: str

    @model_validator(mode="after")
    def _mutation(self) -> Mutation:
        if self.old_hash == self.new_hash:
            raise ValueError("mutation must change a hash")
        return self


class InvalidationProjection(FrozenModel):
    schema_version: Literal["math-invalidation-projection-v1"] = "math-invalidation-projection-v1"
    projection_id: str = ""
    graph_id: str
    mutations: tuple[Mutation, ...] = ()
    affected_node_ids: tuple[str, ...] = ()
    status: Literal["current", "stale"] = "current"
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _projection(self) -> InvalidationProjection:
        if self.mutations and self.status != "stale":
            raise ValueError("mutations require a stale invalidation status")
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"projection_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("invalidation", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ExternalNotebookProjection(FrozenModel):
    schema_version: Literal["math-external-notebook-projection-v2"] = (
        "math-external-notebook-projection-v2"
    )
    projection_id: str = ""
    classification: Literal["external-source-projection-not-new-evidence"] = (
        "external-source-projection-not-new-evidence"
    )
    plan_id: str
    pilot_id: str
    source: ExternalSourceRecord
    span: ExternalSourceSpan
    claim: Claim
    selected_interpretation: InterpretationCandidate | None = None
    normalizations: tuple[ClaimNormalization, ...] = ()
    profile: ValidationProfile
    formalization_scope: FormalizationScope
    review_records: ReviewRecords
    revision_ledger: RevisionLedger
    repair_plan: RepairPlan
    dossier_id: str
    dossier_content_hash: str
    conclusion: BoundedConclusion
    dependency_graph: DependencyGraph
    invalidation: InvalidationProjection
    source_processing_status: SourceProcessingStatus
    integrity: SourceIntegrityDimensions
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "plan_id",
        "pilot_id",
        "dossier_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("external notebook projection fields must be non-empty")
        return value

    @field_validator("dossier_content_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("dossier content hash must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _projection(self) -> ExternalNotebookProjection:
        if self.conclusion.claim_fingerprint != self.claim.fingerprint:
            raise ValueError("external notebook conclusion does not bind the claim")
        if self.span.source_manifest_id != self.source.source_manifest_id:
            raise ValueError("external span does not belong to the source manifest")
        if self.span.lineage_id != self.source.lineage.lineage_id:
            raise ValueError("external span does not bind the source lineage")
        if self.span.parent_file_sha256 != self.source.upstream.file_sha256:
            raise ValueError("external span does not bind the parent file")
        if self.span.page_capture_sha256 != self.source.capture.page_capture_sha256:
            raise ValueError("external span does not bind the page capture")
        if self.span.transcription_sha256 != self.source.transcription.transcription_sha256:
            raise ValueError("external span does not bind the transcription")
        if self.span.normalized_sha256 != self.source.normalized.normalized_sha256:
            raise ValueError("external span does not bind the normalized text")
        if self.integrity != self.source.fidelity:
            raise ValueError("external projection integrity does not match the source")
        if (
            self.integrity.statement_correspondence
            is StatementCorrespondenceStanding.PROJECT_AUTHORED_INTERPRETATION
            and not self.claim.unresolved_obligations
        ):
            raise ValueError("project-authored interpretation needs an unresolved obligation")
        if (
            not self.conclusion.supporting_result_ids
            and not self.conclusion.supporting_audit_ids
            and self.conclusion.status
            in {
                ConclusionStatus.FORMAL_STATEMENT_VERIFIED,
                ConclusionStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
                ConclusionStatus.SOURCE_CLAIM_QUALIFIED,
                ConclusionStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
            }
        ):
            raise ValueError("source integrity alone cannot support a mathematical conclusion")
        if self.formalization_scope.source_manifest_id != (self.source.source_manifest_id):
            raise ValueError("formalization scope does not belong to the source")
        if self.formalization_scope.source_span_id != self.span.external_span_id:
            raise ValueError("formalization scope does not bind the external span")
        if self.formalization_scope.claim_fingerprint != self.claim.fingerprint:
            raise ValueError("formalization scope does not bind the claim")
        for review in self.review_records.reviews:
            if review.source_manifest_id != self.source.source_manifest_id:
                raise ValueError("review record does not bind the source manifest")
            if review.claim_fingerprint != self.claim.fingerprint:
                raise ValueError("review record does not bind the claim")
            if review.normalized_sha256 != self.span.normalized_sha256:
                raise ValueError("review record does not bind the normalized text")
            if review.transcription_sha256 != self.span.transcription_sha256:
                raise ValueError("review record does not bind the transcription")
            if review.page_capture_sha256 != self.span.page_capture_sha256:
                raise ValueError("review record does not bind the page capture")
            if review.parent_file_sha256 != self.span.parent_file_sha256:
                raise ValueError("review record does not bind the parent file")
            if review.dimension is ReviewDimension.STATEMENT_CORRESPONDENCE and review.outcome in {
                ReviewOutcome.PASSED,
                ReviewOutcome.QUALIFIED,
            }:
                raise ValueError("project-authored statement correspondence cannot be qualified")
        if self.revision_ledger.current_status != "active":
            raise ValueError("external notebook requires an active source")
        if self.repair_plan.proposals:
            for proposal in self.repair_plan.proposals:
                proposal.validate_against(self.claim)
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"projection_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("external-notebook-projection", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def _json_bytes(value) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def load_model(path: Path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExternalSourceError(f"cannot load {label} {path}: {exc}") from exc


def load_external_pilot_plan(path: Path) -> ExternalPilotPlan:
    try:
        return ExternalPilotPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExternalSourceError(f"cannot load external pilot plan {path}: {exc}") from exc


def load_external_notebook_plan(path: Path) -> ExternalNotebookPlan:
    try:
        return ExternalNotebookPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExternalSourceError(f"cannot load external notebook plan {path}: {exc}") from exc


def build_external_notebook_projection(
    *,
    plan: ExternalPilotPlan,
    source: ExternalSourceRecord,
    span: ExternalSourceSpan,
    claim: Claim,
    selected_interpretation: InterpretationCandidate | None,
    normalizations: tuple[ClaimNormalization, ...],
    profile: ValidationProfile,
    formalization_scope: FormalizationScope,
    review_records: ReviewRecords,
    revision_ledger: RevisionLedger,
    repair_plan: RepairPlan,
    dossier: ValidationDossier,
    dependency_graph: DependencyGraph,
    invalidation: InvalidationProjection,
    source_processing_status: SourceProcessingStatus,
    integrity: SourceIntegrityDimensions,
    limitations: tuple[str, ...] = (),
    provenance: tuple[str, ...] = (),
) -> ExternalNotebookProjection:
    return ExternalNotebookProjection(
        projection_id="",
        plan_id=plan.plan_id,
        pilot_id=plan.pilot_id,
        source=source,
        span=span,
        claim=claim,
        selected_interpretation=selected_interpretation,
        normalizations=normalizations,
        profile=profile,
        formalization_scope=formalization_scope,
        review_records=review_records,
        revision_ledger=revision_ledger,
        repair_plan=repair_plan,
        dossier_id=dossier.dossier_id,
        dossier_content_hash=dossier.content_hash,
        conclusion=dossier.conclusion,
        dependency_graph=dependency_graph,
        invalidation=invalidation,
        source_processing_status=source_processing_status,
        integrity=integrity,
        limitations=limitations,
        provenance=provenance,
    )


def external_projection_bytes(projection: ExternalNotebookProjection) -> bytes:
    return _json_bytes(projection)


def compute_invalidation(
    graph: DependencyGraph, mutations: tuple[Mutation, ...]
) -> InvalidationProjection:
    if not mutations:
        return InvalidationProjection(
            projection_id="",
            graph_id=graph.graph_id,
            mutations=(),
            affected_node_ids=(),
            status="current",
            limitations=("No upstream mutation is recorded; all graph nodes are current.",),
        )
    mutated = {item.node_id for item in mutations}
    affected: set[str] = set(mutated)
    changed = True
    while changed:
        changed = False
        for edge in graph.edges:
            if edge.source_id in affected and edge.target_id not in affected:
                affected.add(edge.target_id)
                changed = True
    return InvalidationProjection(
        projection_id="",
        graph_id=graph.graph_id,
        mutations=mutations,
        affected_node_ids=tuple(sorted(affected)),
        status="stale",
        limitations=(
            "Invalidation is a deterministic dependency projection, not a new qualification.",
        ),
    )


def build_dependency_graph(
    *,
    source: ExternalSourceRecord,
    span: ExternalSourceSpan,
    selected_interpretation: InterpretationCandidate | None,
    claim: Claim,
    formalization_scope: FormalizationScope,
    review_records: ReviewRecords,
    revision_ledger: RevisionLedger,
    repair_plan: RepairPlan,
    dossier: ValidationDossier,
    notebook_id: str,
) -> DependencyGraph:
    interpretation_id = (
        selected_interpretation.interpretation_id
        if selected_interpretation is not None
        else f"interpretation-absent-{span.external_span_id}"
    )
    interpretation_hash = (
        content_hash(selected_interpretation)
        if selected_interpretation is not None
        else span.content_hash
    )
    nodes = [
        DependencyNode(
            node_id=source.upstream.upstream_id,
            kind=DependencyKind.UPSTREAM_SOURCE,
            content_hash=source.upstream.content_hash,
        ),
        DependencyNode(
            node_id=source.source_manifest_id,
            kind=DependencyKind.SOURCE_MANIFEST,
            content_hash=source.content_hash,
        ),
        DependencyNode(
            node_id=source.artifact.artifact_id,
            kind=DependencyKind.PAGE_CAPTURE,
            content_hash=source.capture.content_hash,
        ),
        DependencyNode(
            node_id=source.transcription.transcription_id,
            kind=DependencyKind.TRANSCRIPTION,
            content_hash=source.transcription.content_hash,
        ),
        DependencyNode(
            node_id=span.external_span_id,
            kind=DependencyKind.SOURCE_SPAN,
            content_hash=span.content_hash,
        ),
        DependencyNode(
            node_id=interpretation_id,
            kind=DependencyKind.INTERPRETATION,
            content_hash=interpretation_hash,
        ),
        DependencyNode(
            node_id=claim.fingerprint,
            kind=DependencyKind.CLAIM,
            content_hash=claim.fingerprint,
        ),
        DependencyNode(
            node_id=formalization_scope.formalization_scope_id,
            kind=DependencyKind.FORMALIZATION_SCOPE,
            content_hash=formalization_scope.content_hash,
        ),
        DependencyNode(
            node_id=review_records.review_set_id,
            kind=DependencyKind.REVIEW_RECORD,
            content_hash=review_records.content_hash,
        ),
        DependencyNode(
            node_id=revision_ledger.ledger_id,
            kind=DependencyKind.REVISION_LEDGER,
            content_hash=revision_ledger.content_hash,
        ),
        DependencyNode(
            node_id=repair_plan.repair_plan_id,
            kind=DependencyKind.REPAIR_PROPOSAL,
            content_hash=repair_plan.content_hash,
        ),
        DependencyNode(
            node_id=dossier.dossier_id,
            kind=DependencyKind.DOSSIER,
            content_hash=dossier.content_hash,
        ),
        DependencyNode(
            node_id=notebook_id,
            kind=DependencyKind.NOTEBOOK_PROJECTION,
            content_hash=notebook_id,
        ),
    ]
    edges = [
        DependencyEdge(
            source_id=source.upstream.upstream_id,
            target_id=source.source_manifest_id,
        ),
        DependencyEdge(
            source_id=source.upstream.upstream_id,
            target_id=source.artifact.artifact_id,
        ),
        DependencyEdge(
            source_id=source.artifact.artifact_id,
            target_id=source.transcription.transcription_id,
        ),
        DependencyEdge(
            source_id=source.transcription.transcription_id,
            target_id=span.external_span_id,
        ),
        DependencyEdge(
            source_id=span.external_span_id,
            target_id=interpretation_id,
        ),
        DependencyEdge(
            source_id=interpretation_id,
            target_id=claim.fingerprint,
        ),
        DependencyEdge(
            source_id=claim.fingerprint,
            target_id=formalization_scope.formalization_scope_id,
        ),
        DependencyEdge(
            source_id=claim.fingerprint,
            target_id=review_records.review_set_id,
        ),
        DependencyEdge(
            source_id=source.source_manifest_id,
            target_id=review_records.review_set_id,
        ),
        DependencyEdge(
            source_id=source.source_manifest_id,
            target_id=revision_ledger.ledger_id,
        ),
        DependencyEdge(
            source_id=claim.fingerprint,
            target_id=repair_plan.repair_plan_id,
        ),
        DependencyEdge(
            source_id=formalization_scope.formalization_scope_id,
            target_id=review_records.review_set_id,
        ),
        DependencyEdge(
            source_id=source.artifact.artifact_id,
            target_id=review_records.review_set_id,
        ),
        DependencyEdge(
            source_id=source.transcription.transcription_id,
            target_id=review_records.review_set_id,
        ),
        DependencyEdge(
            source_id=span.external_span_id,
            target_id=review_records.review_set_id,
        ),
        DependencyEdge(
            source_id=claim.fingerprint,
            target_id=dossier.dossier_id,
        ),
        DependencyEdge(
            source_id=review_records.review_set_id,
            target_id=dossier.dossier_id,
        ),
        DependencyEdge(
            source_id=revision_ledger.ledger_id,
            target_id=dossier.dossier_id,
        ),
        DependencyEdge(
            source_id=repair_plan.repair_plan_id,
            target_id=dossier.dossier_id,
        ),
        DependencyEdge(
            source_id=dossier.dossier_id,
            target_id=notebook_id,
        ),
    ]
    return DependencyGraph(graph_id="", nodes=tuple(nodes), edges=tuple(edges))
