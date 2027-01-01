"""Create a private image, grant a selected use and name a calculation input."""

import pymupdf

from grammosaic.research import page_images


def original(fmt):
    with pymupdf.open() as doc:
        page = doc.new_page(width=160, height=100)
        page.insert_text((10, 25), "gloss DEM")
        return doc.tobytes() if fmt == "pdf" else page.get_pixmap().tobytes(fmt)


def permit(f, item, scope, revision):
    return page_images.permit(
        f.service,
        f.owner,
        f.id,
        page_images.SetPagePermission(
            source={"kind": "upload", "id": item["id"]},
            version=item["sha256"],
            revision=revision,
            scope=scope,
            regions=[{"page": 1, "region": [0.0, 0.0, 1.0, 1.0]}] if scope == "regions" else [],
        ),
    )


def mount(item, name="raw"):
    return {"name": name, "kind": "upload", "file_id": item["id"]}
