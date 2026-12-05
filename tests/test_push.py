import unittest

from anychart.push import build_image_operation, get_page_blocks, has_image_block

# These tests lock in the expected behavior for the page-block helper functions.
# They are intentionally small and direct, because the real Anytype API calls are
# managed separately in the integration script.


class ImageBlockOperationTests(unittest.TestCase):
    def test_reads_an_omitted_block_list_as_an_empty_page(self):
        # A page document may legitimately omit "blocks" when it is empty or the
        # response is partial; we treat that as an empty list, not a failure.
        self.assertEqual(
            get_page_blocks({"id": "page-id", "type": "page"}, "page-id"), []
        )

    def test_rejects_a_document_for_a_different_page_id(self):
        # Defensive check: if the server responds with a different page, we should
        # not trust that block list or patch it against the wrong document.
        with self.assertRaisesRegex(ValueError, "expected 'page-id'"):
            get_page_blocks({"id": "another-page-id"}, "page-id")

    def test_rejects_a_malformed_block_list(self):
        # The page payload shape is part of the contract; a None block list is not
        # a valid Anytype page structure and should be rejected early.
        with self.assertRaisesRegex(ValueError, "blocks must be a list"):
            get_page_blocks({"id": "page-id", "blocks": None}, "page-id")

    def test_replaces_first_image_block_in_place(self):
        # The helper is designed to keep the existing image block and update it in
        # place rather than duplicating a second image on the page.
        blocks = [
            {"id": "text-id", "type": "paragraph", "text": "Keep me"},
            {"id": "image-id", "type": "image", "object_id": "old-image"},
            {"id": "another-image-id", "type": "image", "object_id": "other-image"},
        ]

        operation, replaced = build_image_operation(blocks, "new-image", "chart.png")

        self.assertTrue(replaced)
        self.assertEqual(
            operation,
            {
                "op": "update_block",
                "id": "image-id",
                "set": {"object_id": "new-image", "name": "chart.png"},
            },
        )

    def test_inserts_an_image_block_when_page_has_none(self):
        # If the page contains no image blocks, we create the new image block by
        # inserting a fresh block rather than trying to mutate nothing.
        operation, replaced = build_image_operation(
            [{"id": "text-id", "type": "paragraph"}], "new-image", "chart.png"
        )

        self.assertFalse(replaced)
        self.assertEqual(
            operation,
            {
                "op": "insert_blocks",
                "blocks": [
                    {"type": "image", "object_id": "new-image", "name": "chart.png"}
                ],
            },
        )

    def test_detects_the_uploaded_image_by_file_object_id(self):
        # The verification step checks for the uploaded file/object ID, not just the
        # block type, so it can confirm the exact image is present after patching.
        blocks = [{"type": "image", "object_id": "new-image"}]

        self.assertTrue(has_image_block(blocks, "new-image"))
        self.assertFalse(has_image_block(blocks, "different-image"))



# ----------------------------------------------------- targeting one block

import pytest  # noqa: E402
from conftest import PAGE, PNG, SPACE, page_document  # noqa: E402

from anychart.client import Client  # noqa: E402
from anychart.errors import ConfigError, VerifyError, WriteRefused  # noqa: E402
from anychart.push import push_image  # noqa: E402

BLOCKS = [
    {"id": "text-id", "type": "paragraph"},
    {"id": "first-image", "type": "image", "object_id": "old-1"},
    {"id": "second-image", "type": "image", "object_id": "old-2"},
]


def test_a_named_block_is_updated_instead_of_the_first_image():
    operation, replaced = build_image_operation(BLOCKS, "new", "c.png", block_id="second-image")
    assert replaced is True
    assert operation["id"] == "second-image"


def test_a_named_block_must_exist():
    with pytest.raises(ValueError, match="no block with id 'missing'"):
        build_image_operation(BLOCKS, "new", "c.png", block_id="missing")


def test_a_named_block_must_be_an_image_block():
    with pytest.raises(ValueError, match="not an image block"):
        build_image_operation(BLOCKS, "new", "c.png", block_id="text-id")


# ------------------------------------------------------- full push flow


@pytest.fixture
def png_file(tmp_path):
    path = tmp_path / "chart.png"
    path.write_bytes(PNG)
    return path


def serve_page(fake, before, after):
    """First GET returns ``before``, later GETs return ``after``."""
    fake.on("GET", f"/v2/spaces/{SPACE}/objects/{PAGE}", before, headers={"ETag": "etag-1"}, times=1)
    fake.on("GET", f"/v2/spaces/{SPACE}/objects/{PAGE}", after)


def test_push_uploads_updates_the_block_and_verifies(fake, settings, png_file):
    serve_page(
        fake,
        page_document(BLOCKS),
        page_document([*BLOCKS[:1], {"id": "first-image", "type": "image", "object_id": "file-9"}]),
    )
    fake.on("POST", f"/v2/spaces/{SPACE}/files", {"id": "file-9"}, status=201)
    fake.on("PATCH", f"/v2/spaces/{SPACE}/objects/{PAGE}", {"etag": "etag-2", "warnings": [{"message": "note"}]})

    result = push_image(Client(settings, fake), SPACE, PAGE, png_file)

    (patch,) = fake.calls("PATCH")
    assert patch.headers["If-Match"] == "etag-1"
    assert fake.json_body(patch) == {
        "ops": [{"op": "update_block", "id": "first-image", "set": {"object_id": "file-9", "name": "chart.png"}}]
    }
    assert result.to_dict() == {
        "space_id": SPACE,
        "page_id": PAGE,
        "file_id": "file-9",
        "block_id": "first-image",
        "action": "replaced",
        "verified": True,
        "warnings": [{"message": "note"}],
    }


def test_push_inserts_a_block_on_a_page_without_images(fake, settings, png_file):
    serve_page(
        fake,
        page_document([{"id": "t", "type": "paragraph"}]),
        page_document([{"id": "t", "type": "paragraph"}, {"id": "new-block", "type": "image", "object_id": "file-9"}]),
    )
    fake.on("POST", f"/v2/spaces/{SPACE}/files", {"id": "file-9"}, status=201)
    fake.on("PATCH", f"/v2/spaces/{SPACE}/objects/{PAGE}", {"created_blocks": {"ops[0].blocks[0]": "new-block"}})

    result = push_image(Client(settings, fake), SPACE, PAGE, png_file)

    assert (result.replaced, result.block_id) == (False, "new-block")


def test_push_fails_verification_when_the_image_is_missing_afterwards(fake, settings, png_file):
    serve_page(fake, page_document(BLOCKS), page_document(BLOCKS))
    fake.on("POST", f"/v2/spaces/{SPACE}/files", {"id": "file-9"}, status=201)
    fake.on("PATCH", f"/v2/spaces/{SPACE}/objects/{PAGE}", {})

    with pytest.raises(VerifyError) as caught:
        push_image(Client(settings, fake), SPACE, PAGE, png_file)
    assert caught.value.exit_code == 5


def test_a_bad_block_id_is_refused_before_anything_is_uploaded(fake, settings, png_file):
    serve_page(fake, page_document(BLOCKS), page_document(BLOCKS))

    with pytest.raises(ConfigError, match="no block with id"):
        push_image(Client(settings, fake), SPACE, PAGE, png_file, block_id="missing")
    assert fake.calls("POST") == [] and fake.calls("PATCH") == []


def test_push_to_another_space_is_refused_before_any_request(fake, settings, png_file):
    with pytest.raises(WriteRefused):
        push_image(Client(settings, fake), "other1", PAGE, png_file)
    assert fake.requests == []
