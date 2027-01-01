"""Keep a received archive, a project revision and registered materials distinct."""


def project_reader(project_id, revision, **selection):
    return {
        "tool": "research.files",
        "arguments": {"project_id": project_id, "revision": revision, **selection},
    }


def project_location(project):
    """A small reader for the exact edition, even when no member was parsed as a table."""
    return {
        "filename": project["filename"],
        "generation": project["generation"],
        "file_count": project["file_count"],
        "original_archive_available": bool(project.get("sha256")),
        "read": project_reader(project["id"], project["revision"]),
    }


def project_reading(service, owner, research_id, args):
    """Page one frozen tree or read characters from one exact relative path."""
    from grammosaic.research import projects
    from grammosaic.research.code_inputs import project_mount
    from grammosaic.research.files import download_link

    address = (service, owner, research_id, args.project_id, args.revision)
    if args.path is not None:
        path = f"{args.directory}/{args.path}" if args.directory else args.path
        page = projects.content(
            *address, path, offset=args.offset, limit=args.limit, assistant=True,
        )
        project = page.project
        selection = {"path": page.member.path}
        value = page.model_dump(mode="json", exclude={"project"})
        if page.text is not None:
            value["complete_file"] = project_mount(project.id, project.revision, page.member.path)
        if page.member.file_id:
            value["material_read"] = {
                "tool": "research.files", "arguments": {"file_id": page.member.file_id},
            }
    else:
        tree = projects.tree(*address)
        project = tree.project
        selection = {}
        end = args.offset + args.limit
        value = {
            "members": [
                member.model_dump(mode="json", exclude_none=True)
                for member in tree.members[args.offset:end]
            ],
            "read": project_reader(project.id, project.revision),
            "registered_file_count": sum(m.file_id is not None for m in tree.members),
            "total": len(tree.members),
            "offset": args.offset,
            "next_offset": end if end < len(tree.members) else None,
        }
        if project.archive_id and value["registered_file_count"]:
            value["registered_originals_read"] = {
                "tool": "research.files", "arguments": {"archive_id": project.archive_id}
            }
    value["project"] = project.model_dump(
        mode="json", include={"id", "filename", "revision", "generation", "file_count"},
    )
    value["original_archive"] = {
        "download_url": download_link(research_id, project.id),
        "sha256": project.sha256,
        "size": project.size,
    } if project.sha256 else None
    if value["next_offset"] is not None:
        value["next_read"] = project_reader(
            project.id, project.revision, **selection, offset=value["next_offset"], limit=args.limit
        )
    return value


def directory_page(value):
    """Send each parent path once. The immutable receipt still lists every exact member."""
    groups = {}
    for item in value["members"]:
        parent, _, name = item["path"].rpartition("/")
        group = groups.setdefault(parent, {"directory": parent} if parent else {})
        if item["kind"] == "directory":
            kind = "directories"
        else:
            kind = "materials" if item.get("file_id") else "files"
        group.setdefault(kind, []).append(name)
    return {
        **value,
        "project": {k: v for k, v in value["project"].items() if k not in {"id", "revision"}},
        "members": list(groups.values()),
        "returned": len(value["members"]),
        "reading_note": (
            "For files or materials add the group's directory (omit at root) and one name as "
            "path to read.arguments. Materials also provide a separate preview on opening. "
            "This page may split a directory. Nested archives remain intact."
        ),
    }
