"""Render native URL annotations for display while leaving replay items untouched."""

from urllib.parse import quote, urlsplit


def _link(annotation):
    url = annotation.get("url")
    if not isinstance(url, str) or any(char.isspace() or ord(char) < 32 for char in url):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
    except ValueError:
        return None
    title = annotation.get("title") or url
    if not isinstance(title, str):
        title = url
    title = " ".join(title.split()).replace("<", "&lt;").replace(">", "&gt;")
    for char in ("\\", "[", "]"):
        title = title.replace(char, "\\" + char)
    target = quote(url, safe=":/?#[]@!$&'*+,;=%~._-")
    return f"[{title}]({target})"


def visible_message(item):
    """Use Unicode character offsets; malformed offsets retain citations at the end."""
    rendered = []
    for part in item.get("content", []):
        if part.get("type") != "output_text":
            continue
        text = part.get("text", "")
        insertions = {}
        seen = set()
        for annotation in part.get("annotations") or []:
            if annotation.get("type") != "url_citation" or not (link := _link(annotation)):
                continue
            start, end = annotation.get("start_index"), annotation.get("end_index")
            valid = type(start) is int and type(end) is int and 0 <= start <= end <= len(text)
            position = end if valid else len(text)
            key = (position, annotation.get("url"))
            if key in seen:
                continue
            seen.add(key)
            insertions.setdefault(position, []).append(link)
        for position in sorted(insertions, reverse=True):
            links = " " + " ".join(insertions[position])
            text = text[:position] + links + text[position:]
        rendered.append(text)
    return "".join(rendered)


def final_message_text(output, *, annotated=True):
    """Only assistant answer blocks can supply a public turn result."""
    blocks = []
    for item in output:
        if (item.get("type") != "message" or item.get("role") != "assistant"
                or item.get("phase") not in {None, "final_answer"}):
            continue
        if annotated:
            text = visible_message(item)
        else:
            text = "".join(part.get("text", "") for part in item.get("content", [])
                           if part.get("type") == "output_text")
        if text.strip():
            blocks.append(text)
    return "\n\n".join(blocks)
