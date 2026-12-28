# Executed only in a single authorized sandbox. The entry may prepare shared data.
source(commandArgs(trailingOnly=TRUE)[1], local=.GlobalEnv)
local({
  failures <- 0L
  cases <- jsonlite::fromJSON("/work/cases.json", simplifyVector=FALSE)
  for (position in seq_along(cases)) {
    case <- cases[[position]]
    try({
      unlink("/work/.calculation-progress.json")
      jsonlite::write_json(c(position, length(cases), failures), "/work/.current-case.tmp")
      file.rename("/work/.current-case.tmp", "/work/.current-case.json")
    }, silent=TRUE)
    key <- case$key
    record <- file.path("/work/case-status", paste0(key, ".json"))
    output <- file.path("/work/outputs", key)
    message("[case ", key, "]")
    started <- proc.time()[["elapsed"]]
    jsonlite::write_json(list(key=key, status="interrupted"), record, auto_unbox=TRUE)
    ok <- tryCatch({
      if (!dir.create(output)) stop("Cannot create case directory")
      run_case(case$parameters, case$seed, output)
      TRUE
    }, error=function(e) {
      message(conditionMessage(e))
      FALSE
    }, finally=setwd("/work"))
    elapsed <- round(1000 * (proc.time()[["elapsed"]] - started))
    status <- if (ok) "succeeded" else "failed"
    jsonlite::write_json(list(key=key, status=status, elapsed_ms=elapsed),
                         record, auto_unbox=TRUE)
    if (!ok) failures <- failures + 1L
  }
  if (failures > 0L) quit(status=1)
})
