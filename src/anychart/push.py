"""Put a rendered chart onto an Anytype page: upload, update the image block, verify.

The page is read and patched through ``/v2``. The patch carries the etag from
the read (``If-Match``), so a page edited in between is refused rather than
overwritten, and the page is read again afterwards to confirm the new image
is on it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anychart.client import Client
from anychart.errors import ConfigError, VerifyError


def get_page_blocks(document: dict, expected_page_id: str) -> list[dict]:
    """Return a page's blocks after validating the page identity."""
    returned_page_id = document.get("id")
    if returned_page_id != expected_page_id:
        raise ValueError(
            f"Anytype returned object {returned_page_id!r}, expected {expected_page_id!r}"
        )

    blocks = document.get("blocks", [])
    if not isinstance(blocks, list):
        raise ValueError("Anytype page blocks must be a list")
    return blocks


def build_image_operation(
    blocks: list[dict], image_id: str, image_name: str, block_id: str | None = None
) -> tuple[dict, bool]:
    """Build the patch op that puts ``image_id`` on the page.

    With ``block_id``, that block is updated and must be an image block. Without
    it, the first image block is updated, or a new image block is inserted when
    the page has none. Returns ``(op, replaced_existing_block)``.
    """
    if block_id:
        target = next((b for b in blocks if b.get("id") == block_id), None)
        if target is None:
            raise ValueError(f"The page has no block with id {block_id!r}")
        if target.get("type") != "image":
            raise ValueError(
                f"Block {block_id!r} is a {target.get('type')!r} block, not an image block"
            )
        existing_image = target
    else:
        existing_image = next(
            (
                block
                for block in blocks
                if block.get("type") == "image" and block.get("id")
            ),
            None,
        )
    if existing_image:
        return (
            {
                "op": "update_block",
                "id": existing_image["id"],
                "set": {"object_id": image_id, "name": image_name},
            },
            True,
        )

    return (
        {
            "op": "insert_blocks",
            "blocks": [{"type": "image", "object_id": image_id, "name": image_name}],
        },
        False,
    )


def has_image_block(blocks: list[dict], image_id: str) -> bool:
    """Return whether the page includes the given uploaded image object ID."""
    return any(
        block.get("type") == "image" and block.get("object_id") == image_id
        for block in blocks
    )


@dataclass
class PushResult:
    space_id: str
    page_id: str
    file_id: str
    block_id: str | None
    replaced: bool
    verified: bool
    warnings: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "space_id": self.space_id,
            "page_id": self.page_id,
            "file_id": self.file_id,
            "block_id": self.block_id,
            "action": "replaced" if self.replaced else "inserted",
            "verified": self.verified,
            "warnings": self.warnings,
        }


def push_image(
    client: Client,
    space_id: str,
    page_id: str,
    image_path: Path,
    *,
    block_id: str | None = None,
) -> PushResult:
    """Upload ``image_path`` and show it on the page, then confirm it is there."""
    # The write-space guard runs before anything is read or uploaded.
    client.check_write("PATCH", f"/v2/spaces/{space_id}/objects/{page_id}")

    page = client.get_object(space_id, page_id)
    try:
        blocks = get_page_blocks(page.data or {}, page_id)
    except ValueError as error:
        raise ConfigError(f"Could not read the blocks of page {page_id!r}: {error}") from error

    # Check the target before uploading, so a bad block id leaves no stray file.
    try:
        build_image_operation(blocks, "-", image_path.name, block_id)
    except ValueError as error:
        raise ConfigError(str(error), hint="Run without --block to use the first image block.") from error

    uploaded = client.upload_file(space_id, image_path.read_bytes(), image_path.name, "image/png")
    file_id = uploaded["id"]
    operation, replaced = build_image_operation(blocks, file_id, image_path.name, block_id)

    result = client.patch_object(space_id, page_id, [operation], if_match=page.etag)
    warnings = result.warnings
    target_block = operation.get("id")
    if not replaced and isinstance(result.data, dict):
        created = result.data.get("created_blocks") or {}
        target_block = created.get("ops[0].blocks[0]") or next(iter(created.values()), None)

    verify = client.get_object(space_id, page_id)
    try:
        verified_blocks = get_page_blocks(verify.data or {}, page_id)
    except ValueError as error:
        raise VerifyError(f"Could not read page {page_id!r} back: {error}") from error
    if not has_image_block(verified_blocks, file_id):
        raise VerifyError(
            f"Anytype accepted the update, but image {file_id!r} is not on page {page_id!r}.",
            hint="Open the page in Anytype; if the old chart is still shown, report this with the warnings.",
        )

    return PushResult(
        space_id=space_id,
        page_id=page_id,
        file_id=file_id,
        block_id=target_block,
        replaced=replaced,
        verified=True,
        warnings=warnings,
    )
