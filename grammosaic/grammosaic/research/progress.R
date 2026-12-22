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
