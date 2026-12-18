# Reference original artifacts from any R analysis. Keep array fields as lists.
save_results <- function(path, title, items, unassigned = list()) {
  if (!requireNamespace("jsonlite", quietly = TRUE)) stop("Install jsonlite to write JSON.")
  keys <- vapply(items, function(item) item$key, character(1))
  if (!length(keys) || any(!nzchar(keys)) || anyDuplicated(keys))
    stop("Use distinct nonempty result keys.")
  as_part <- function(source) {
    if (!is.null(source$rows)) source$rows <- as.list(unname(source$rows))
    source
  }
  diagnostic <- function(d) {
    if (!is.null(d$source)) d$source <- as_part(d$source)
    d
  }
  item <- function(x) {
    x$source <- as_part(x$source)
    if (length(x$fields)) x$fields <- as.list(x$fields)
    if (length(x$relations)) x$relations <- unname(lapply(x$relations, function(link) {
      link$source <- as_part(link$source)
      link
    }))
    if (length(x$diagnostics)) x$diagnostics <- unname(lapply(x$diagnostics, diagnostic))
    x
  }
  value <- list(title = title, items = unname(lapply(items, item)),
                unassigned = unname(lapply(unassigned, diagnostic)))
  jsonlite::write_json(value, path, auto_unbox = TRUE, null = "null", digits = NA)
  invisible(value)
}
