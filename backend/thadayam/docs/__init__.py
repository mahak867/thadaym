"""Document generation (FR-4, FR-12). See `generator.generate`."""
from .generator import (  # noqa: F401
    AUTO_FIELDS, DocError, MissingFields, discover_fields, docx_text, generate, slugify, template_fields,
)
