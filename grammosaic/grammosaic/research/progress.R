# Optional progress for a single sandbox. No data or free text in the status file.
report_progress <- local({
  previous <- NULL
  since <- sent <- 0
  elapsed <- list()
  function(stage, completed=NULL, total=NULL) {
    now <- proc.time()[["elapsed"]]
    path <- "/work/.calculation-progress.json"
    if (!identical(stage, previous)) {
      if (!is.null(previous)) {
        last <- elapsed[[previous]]
        elapsed[[previous]] <<- (if (is.null(last)) 0 else last) + round(1000 * (now - since))
      }
      previous <<- stage
      since <<- now
    } else if ((is.null(total) || completed != total) && now - sent < 1 && file.exists(path)) {
      return(invisible(NULL))
    }
    try({
      tmp <- paste0(path, ".", Sys.getpid(), ".tmp")
      value <- list(stage=stage, completed=completed, total=total)
      value$elapsed_ms <- elapsed
      last <- elapsed[[stage]]
      value$elapsed_ms[[stage]] <- (if (is.null(last)) 0 else last) + round(1000 * (now - since))
      jsonlite::write_json(value, tmp, null="null", auto_unbox=TRUE)
      file.rename(tmp, path)
      sent <<- now
    }, silent=TRUE)
    invisible(NULL)
  }
})

# Publish one completed snapshot, separate from progress, logs and output files.
.snapshot <- function(path, kind, limit) {
  name <- enc2utf8(basename(path))
  size <- file.size(path)
  if (!isTRUE(file_test("-f", path)) || file_test("-L", path) ||
      is.na(size) || size < 1 || size > limit ||
      nchar(name, type="bytes") > 255 || grepl("[[:cntrl:]]", name) ||
      grepl("\\", name, fixed=TRUE))
    stop("Use a non-empty regular file within the ", kind, " limit of ", limit, " bytes.")
  data <- readBin(path, "raw", n=limit + 1L)
  if (length(data) != size) stop("File changed while being read.")
  if (kind == "preview" && (as.raw(0L) %in% data || !validUTF8(rawToChar(data))))
    stop("Supply a UTF-8 text preview.")
  tmp <- tempfile(tmpdir="/work")
  on.exit(unlink(tmp))
  header <- paste0(name, "\n", tools::sha256sum(bytes=data), "\n")
  if (kind == "checkpoint") {
    id <- Sys.getenv("WORKBENCH_CHECKPOINT_ID")
    if (nchar(id) != 64L) stop("No checkpoint identity.")
    header <- paste0(id, "\n", header)
  }
  writeBin(c(charToRaw(enc2utf8(header)), data), tmp)
  if (!file.rename(tmp, paste0("/work/.calculation-", kind)))
    stop("Unable to publish ", kind, ".")
  invisible(NULL)
}

preview <- function(path) .snapshot(path, "preview", 4096L)
checkpoint <- function(path) .snapshot(path, "checkpoint", 16L * 1024L * 1024L)
